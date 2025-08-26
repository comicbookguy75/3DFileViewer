#!/usr/bin/env python3
"""
3D Print File Viewer

This script provides a simple graphical application for Windows 11 that scans
specified folders for common 3D printing file formats (STL, OBJ and 3MF),
extracts basic information (such as title or description) from the files and
generates a thumbnail preview of each model.  The application presents a
clean, uncluttered interface built with Tkinter, allowing you to browse
through your collection of models and inspect the embedded descriptions.

Because STL and OBJ formats primarily describe the surface geometry of a
model and do not include metadata such as colour or textual descriptions
【353504846130304†L60-L70】, this application derives the description from the
file name for these formats.  The 3MF format, however, is a zipped package
that uses the Open Packaging Convention (ZIP) and XML to store model
geometry along with thumbnails and metadata【746013910179582†L1693-L1717】.  3MF
files often embed a thumbnail image and include `<metadata>` entries such as
`Title` or `Description`; these are extracted and displayed when
available【917290583353906†L69-L74】.

Thumbnail generation uses Matplotlib to render a 3D mesh into a PNG image.
Meshes are parsed internally for STL, OBJ and 3MF formats without external
dependencies.  The viewer caches thumbnails in a temporary directory to
avoid regenerating images on every scan.

Usage:
    python file_viewer_3d.py

The GUI will open allowing you to add folders, scan them and view your
models.  This script is written for Python 3 and requires Tkinter (which is
included with most Windows Python installations) and Matplotlib.
"""

import os
import sys
import threading
import time
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import List, Tuple, Optional, Dict

# Attempt to import Tkinter.  On some systems (e.g. minimal installs), Tkinter
# may be absent.  We don't exit immediately here to allow geometry functions
# to be used independently of the GUI; instead we set a flag.  The `main()`
# function checks this flag and informs the user when necessary.
try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    TK_AVAILABLE = True
except ImportError:
    tk = None
    ttk = None
    filedialog = None
    messagebox = None
    TK_AVAILABLE = False

# Matplotlib is used to render 3D previews.  It is part of the standard
# scientific Python stack and is generally available.  If unavailable, the
# script will run but will not generate thumbnails.
try:
    import matplotlib
    # Use a non-interactive backend for thumbnail generation.
    matplotlib.use('Agg')
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    import matplotlib.pyplot as plt
    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False

# Pillow is used only for loading 3MF thumbnails; fallback to Tkinter's
# PhotoImage from raw bytes if Pillow is unavailable.
try:
    from PIL import Image, ImageTk
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False


@dataclass
class ModelEntry:
    """Represents a single 3D model entry in the application."""
    path: str                      # Absolute path to the model file
    name: str                      # File name without extension
    ext: str                       # File extension (e.g. '.stl')
    description: str               # Extracted description or title
    thumbnail_path: Optional[str]  # Path to generated thumbnail PNG
    # Geometry for interactive previews.  For formats parsed during scanning
    # (STL, OBJ and 3MF), vertices and faces are stored so that the GUI can
    # render an interactive mesh directly in the preview panel.  When parsing
    # fails or is unavailable, these remain None.
    vertices: Optional[List[List[float]]] = field(default=None, repr=False)
    faces: Optional[List[Tuple[int, int, int]]] = field(default=None, repr=False)
    # The `image` attribute stores a Tkinter PhotoImage when available.  When
    # Tkinter is not present, it stores None.  Using `object` avoids
    # referencing tk.PhotoImage when Tk is unavailable.
    image: Optional[object] = field(default=None, repr=False)


def parse_binary_stl(path: str) -> Tuple[List[List[float]], List[Tuple[int, int, int]]]:
    """Parse a binary STL file and return vertices and faces.

    Returns a tuple (vertices, faces) where vertices is a list of [x, y, z]
    coordinates and faces is a list of triples of vertex indices.
    """
    vertices: List[List[float]] = []
    faces: List[Tuple[int, int, int]] = []
    with open(path, 'rb') as f:
        header = f.read(80)
        # Face count (unsigned 32-bit little endian)
        count_bytes = f.read(4)
        if len(count_bytes) < 4:
            return vertices, faces
        import struct
        (face_count,) = struct.unpack('<I', count_bytes)
        for _ in range(face_count):
            data = f.read(50)
            if len(data) < 50:
                break
            floats = struct.unpack('<12f', data[:48])
            v1 = floats[3:6]
            v2 = floats[6:9]
            v3 = floats[9:12]
            idx1 = len(vertices)
            vertices.append(list(v1))
            idx2 = len(vertices)
            vertices.append(list(v2))
            idx3 = len(vertices)
            vertices.append(list(v3))
            faces.append((idx1, idx2, idx3))
    return vertices, faces


def parse_ascii_stl(path: str) -> Tuple[List[List[float]], List[Tuple[int, int, int]]]:
    """Parse an ASCII STL file and return vertices and faces.

    ASCII STL files are structured with 'facet' and 'vertex' lines.  This parser
    reads all vertex lines and groups every set of three vertices into a face.
    For simplicity it does not deduplicate vertices; each face refers to its
    own three vertices.
    """
    vertices: List[List[float]] = []
    faces: List[Tuple[int, int, int]] = []
    with open(path, 'r', errors='ignore') as f:
        current_verts: List[List[float]] = []
        for line in f:
            line = line.strip()
            if line.lower().startswith('vertex'):
                parts = line.split()
                try:
                    x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
                    current_verts.append([x, y, z])
                    if len(current_verts) == 3:
                        idxs = []
                        for v in current_verts:
                            idxs.append(len(vertices))
                            vertices.append(v)
                        faces.append(tuple(idxs))
                        current_verts = []
                except (ValueError, IndexError):
                    continue
    return vertices, faces


def parse_stl(path: str) -> Tuple[List[List[float]], List[Tuple[int, int, int]]]:
    """Detect whether an STL file is binary or ASCII and parse accordingly."""
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as f:
            header = f.read(80)
            count_bytes = f.read(4)
            if len(count_bytes) == 4:
                import struct
                (face_count,) = struct.unpack('<I', count_bytes)
                expected_size = 84 + face_count * 50
                if expected_size == size:
                    return parse_binary_stl(path)
    except Exception:
        pass
    return parse_ascii_stl(path)


def parse_obj(path: str) -> Tuple[List[List[float]], List[Tuple[int, int, int]]]:
    """Parse a Wavefront OBJ file and return vertices and triangular faces.

    Only 'v' (vertex) and 'f' (face) records are processed.  Faces with more
    than three vertices are triangulated fan-wise.
    """
    vertices: List[List[float]] = []
    faces: List[Tuple[int, int, int]] = []
    with open(path, 'r', errors='ignore') as f:
        for line in f:
            if line.startswith('#'):
                continue
            parts = line.strip().split()
            if not parts:
                continue
            if parts[0] == 'v':
                try:
                    x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
                    vertices.append([x, y, z])
                except (ValueError, IndexError):
                    continue
            elif parts[0] == 'f':
                indices = []
                for part in parts[1:]:
                    try:
                        idx = part.split('/')[0]
                        if idx:
                            vi = int(idx) - 1
                            indices.append(vi)
                    except ValueError:
                        continue
                if len(indices) >= 3:
                    v0 = indices[0]
                    for i in range(1, len(indices) - 1):
                        faces.append((v0, indices[i], indices[i + 1]))
    return vertices, faces


def parse_3mf_geometry(xml_data: str) -> Tuple[List[List[float]], List[Tuple[int, int, int]]]:
    """Parse mesh geometry from the <mesh> element inside a 3MF model."""
    vertices: List[List[float]] = []
    faces: List[Tuple[int, int, int]] = []
    try:
        root = ET.fromstring(xml_data)
    except ET.ParseError:
        return vertices, faces
    for elem in root.iter():
        tag = elem.tag.rsplit('}', 1)[-1]
        if tag == 'vertex':
            try:
                x = float(elem.attrib.get('x', '0'))
                y = float(elem.attrib.get('y', '0'))
                z = float(elem.attrib.get('z', '0'))
                vertices.append([x, y, z])
            except ValueError:
                continue
        elif tag == 'triangle':
            try:
                v1 = int(elem.attrib.get('v1', '0'))
                v2 = int(elem.attrib.get('v2', '0'))
                v3 = int(elem.attrib.get('v3', '0'))
                faces.append((v1, v2, v3))
            except ValueError:
                continue
    return vertices, faces


def parse_3mf(path: str) -> Tuple[List[List[float]], List[Tuple[int, int, int]], Dict[str, str], Optional[bytes]]:
    """Parse a 3MF file; return geometry, metadata and thumbnail bytes."""
    vertices: List[List[float]] = []
    faces: List[Tuple[int, int, int]] = []
    metadata: Dict[str, str] = {}
    thumbnail: Optional[bytes] = None
    try:
        with zipfile.ZipFile(path, 'r') as zf:
            for name in zf.namelist():
                lower = name.lower()
                if 'thumbnail' in lower and (lower.endswith('.png') or lower.endswith('.jpg')):
                    with zf.open(name) as tf:
                        thumbnail = tf.read()
                        break
            model_xml = None
            for name in zf.namelist():
                if name.lower().endswith('3dmodel.model'):
                    with zf.open(name) as mf:
                        model_xml = mf.read().decode('utf-8', errors='ignore')
                    break
            if model_xml:
                vertices, faces = parse_3mf_geometry(model_xml)
                try:
                    root = ET.fromstring(model_xml)
                    for meta in root.iter():
                        tag = meta.tag.rsplit('}', 1)[-1]
                        if tag.lower() == 'metadata':
                            name_attr = meta.attrib.get('name', '')
                            text = (meta.text or '').strip()
                            if name_attr:
                                metadata[name_attr] = text
                except ET.ParseError:
                    pass
    except Exception:
        pass
    return vertices, faces, metadata, thumbnail


def render_mesh_to_thumbnail(vertices: List[List[float]], faces: List[Tuple[int, int, int]], output_path: str, size: Tuple[int, int] = (300, 300)) -> None:
    """Render a triangular mesh into a PNG thumbnail using Matplotlib."""
    if not MATPLOTLIB_AVAILABLE:
        return
    if not vertices or not faces:
        return
    fig = plt.figure(figsize=(size[0] / 100, size[1] / 100), dpi=100)
    ax = fig.add_subplot(111, projection='3d')
    ax.axis('off')
    import numpy as np
    verts = np.array(vertices)
    face_vertices = []
    for f in faces:
        try:
            face_vertices.append([verts[f[0]], verts[f[1]], verts[f[2]]])
        except IndexError:
            continue
    poly = Poly3DCollection(face_vertices, facecolor=(0.6, 0.6, 0.8), edgecolor='k', linewidths=0.05)
    ax.add_collection3d(poly)
    x_vals = verts[:, 0]
    y_vals = verts[:, 1]
    z_vals = verts[:, 2]
    max_range = max(x_vals.max() - x_vals.min(), y_vals.max() - y_vals.min(), z_vals.max() - z_vals.min())
    mid_x = (x_vals.max() + x_vals.min()) * 0.5
    mid_y = (y_vals.max() + y_vals.min()) * 0.5
    mid_z = (z_vals.max() + z_vals.min()) * 0.5
    ax.set_xlim(mid_x - max_range / 2, mid_x + max_range / 2)
    ax.set_ylim(mid_y - max_range / 2, mid_y + max_range / 2)
    ax.set_zlim(mid_z - max_range / 2, mid_z + max_range / 2)
    ax.view_init(elev=20, azim=30)
    fig.tight_layout(pad=0)
    plt.savefig(output_path, dpi=100, transparent=True)
    plt.close(fig)


class FileScanner(threading.Thread):
    """Background thread that scans directories for 3D files and generates previews."""
    def __init__(self, folders: List[str], callback):
        super().__init__(daemon=True)
        self.folders = folders
        self.callback = callback
        self._stop_event = threading.Event()
        self.cache_dir = os.path.join(os.path.expanduser('~'), '.3d_file_viewer_cache')
        os.makedirs(self.cache_dir, exist_ok=True)

    def stop(self):
        self._stop_event.set()

    def run(self):
        entries: List[ModelEntry] = []
        for folder in self.folders:
            if self._stop_event.is_set():
                break
            for root_dir, _, files in os.walk(folder):
                for fname in files:
                    if self._stop_event.is_set():
                        break
                    ext = os.path.splitext(fname)[1].lower()
                    if ext not in ('.stl', '.obj', '.3mf'):
                        continue
                    full_path = os.path.join(root_dir, fname)
                    name = os.path.splitext(fname)[0]
                    description = name
                    thumbnail_path = None
                    # Default geometry values for this file.  These will be
                    # updated when parsing succeeds.  Storing None indicates
                    # that the model could not be parsed for interactive
                    # preview.
                    verts: Optional[List[List[float]]] = None
                    facs: Optional[List[Tuple[int, int, int]]] = None
                    if ext == '.stl':
                        try:
                            vertices, faces = parse_stl(full_path)
                            if MATPLOTLIB_AVAILABLE and vertices and faces:
                                mtime = int(os.path.getmtime(full_path))
                                thumb_file = f"{name}_{mtime}.png"
                                thumb_path = os.path.join(self.cache_dir, thumb_file)
                                if not os.path.exists(thumb_path):
                                    render_mesh_to_thumbnail(vertices, faces, thumb_path)
                                thumbnail_path = thumb_path
                            # store geometry for interactive preview
                            verts = vertices if vertices else None
                            facs = faces if faces else None
                        except Exception:
                            pass
                    elif ext == '.obj':
                        try:
                            vertices, faces = parse_obj(full_path)
                            if MATPLOTLIB_AVAILABLE and vertices and faces:
                                mtime = int(os.path.getmtime(full_path))
                                thumb_file = f"{name}_{mtime}.png"
                                thumb_path = os.path.join(self.cache_dir, thumb_file)
                                if not os.path.exists(thumb_path):
                                    render_mesh_to_thumbnail(vertices, faces, thumb_path)
                                thumbnail_path = thumb_path
                            verts = vertices if vertices else None
                            facs = faces if faces else None
                        except Exception:
                            pass
                    elif ext == '.3mf':
                        try:
                            vertices, faces, metadata, thumbnail_data = parse_3mf(full_path)
                            for key in ('Description', 'description', 'Title', 'title'):
                                if key in metadata and metadata[key]:
                                    description = metadata[key]
                                    break
                            if thumbnail_data is not None:
                                mtime = int(os.path.getmtime(full_path))
                                thumb_file = f"{name}_{mtime}_embedded.png"
                                thumb_path = os.path.join(self.cache_dir, thumb_file)
                                if not os.path.exists(thumb_path):
                                    try:
                                        with open(thumb_path, 'wb') as tf:
                                            tf.write(thumbnail_data)
                                    except Exception:
                                        thumb_path = None
                                thumbnail_path = thumb_path
                            if thumbnail_path is None and MATPLOTLIB_AVAILABLE and vertices and faces:
                                mtime = int(os.path.getmtime(full_path))
                                thumb_file = f"{name}_{mtime}.png"
                                thumb_path = os.path.join(self.cache_dir, thumb_file)
                                if not os.path.exists(thumb_path):
                                    render_mesh_to_thumbnail(vertices, faces, thumb_path)
                                thumbnail_path = thumb_path
                            # For 3MF files we rely on the embedded or generated
                            # thumbnail for previews rather than an interactive
                            # mesh.  Parsing complex 3MF geometry can be slow and
                            # may result in overly large meshes.  Therefore we
                            # avoid storing the geometry and leave verts/facs as
                            # None so that the GUI will display a static image.
                            verts = None
                            facs = None
                        except Exception:
                            pass
                    else:
                        verts = None
                        facs = None
                    entry = ModelEntry(
                        path=full_path,
                        name=name,
                        ext=ext,
                        description=description,
                        thumbnail_path=thumbnail_path,
                        vertices=verts,
                        faces=facs,
                    )
                    entries.append(entry)
        if not self._stop_event.is_set():
            self.callback(entries)


if TK_AVAILABLE:
    class Application(tk.Tk):
        """Main Tkinter application for viewing 3D print files."""
        def __init__(self):
            super().__init__()
            self.title("3D Print File Viewer")
            self.geometry("900x600")
            self.folders: List[str] = []
            self.entries: List[ModelEntry] = []
            self.create_widgets()
            self.scanner: Optional[FileScanner] = None

        def create_widgets(self):
            top_frame = ttk.Frame(self)
            top_frame.pack(side=tk.TOP, fill=tk.X, padx=5, pady=5)
            add_btn = ttk.Button(top_frame, text="Add Folder", command=self.add_folder)
            add_btn.pack(side=tk.LEFT, padx=2)
            scan_btn = ttk.Button(top_frame, text="Scan", command=self.start_scan)
            scan_btn.pack(side=tk.LEFT, padx=2)
            self.folder_label = ttk.Label(top_frame, text="No folders selected")
            self.folder_label.pack(side=tk.LEFT, padx=10)
            main_frame = ttk.Frame(self)
            main_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
            list_frame = ttk.Frame(main_frame)
            list_frame.pack(side=tk.LEFT, fill=tk.Y)
            self.listbox = tk.Listbox(list_frame, width=40, activestyle='none')
            self.listbox.pack(side=tk.LEFT, fill=tk.Y, expand=False)
            scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.listbox.yview)
            scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
            self.listbox.config(yscrollcommand=scrollbar.set)
            self.listbox.bind('<<ListboxSelect>>', self.on_select)
            preview_frame = ttk.Frame(main_frame)
            preview_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=10)
            # Create a label for static image previews.  This widget will be
            # visible when an embedded thumbnail exists (e.g. in 3MF files) or
            # when the environment lacks Matplotlib support.
            self.image_label = ttk.Label(preview_frame)
            self.image_label.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            # If Matplotlib is available, prepare an interactive 3D canvas for
            # rendering meshes.  The canvas is initially hidden and will be
            # shown when a model with geometry is selected.
            if MATPLOTLIB_AVAILABLE:
                from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
                self.fig = plt.figure(figsize=(4, 4), dpi=100)
                self.ax = self.fig.add_subplot(111, projection='3d')
                self.ax.axis('off')
                self.canvas = FigureCanvasTkAgg(self.fig, master=preview_frame)
                self.canvas_widget = self.canvas.get_tk_widget()
                # Hide the canvas initially; it will be packed when needed
                self.canvas_widget.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
                self.canvas_widget.pack_forget()
            else:
                self.fig = None
                self.ax = None
                self.canvas = None
                self.canvas_widget = None
            # Description text box below the preview
            self.desc_text = tk.Text(preview_frame, height=5, wrap=tk.WORD)
            self.desc_text.pack(side=tk.BOTTOM, fill=tk.X, pady=5)
            self.desc_text.configure(state=tk.DISABLED)

        def add_folder(self):
            folder = filedialog.askdirectory(title="Select a folder containing 3D files")
            if folder:
                if folder not in self.folders:
                    self.folders.append(folder)
                self.update_folder_label()

        def update_folder_label(self):
            if self.folders:
                self.folder_label.config(text="; ".join(self.folders))
            else:
                self.folder_label.config(text="No folders selected")

        def start_scan(self):
            if not self.folders:
                messagebox.showinfo("No folders", "Please add at least one folder before scanning.")
                return
            if self.scanner and self.scanner.is_alive():
                self.scanner.stop()
            self.entries = []
            self.listbox.delete(0, tk.END)
            self.image_label.config(image='')
            self.desc_text.configure(state=tk.NORMAL)
            self.desc_text.delete('1.0', tk.END)
            self.desc_text.configure(state=tk.DISABLED)
            self.scanner = FileScanner(self.folders, self.on_scan_complete)
            self.scanner.start()

        def on_scan_complete(self, entries: List[ModelEntry]):
            def update_ui():
                self.entries = entries
                self.listbox.delete(0, tk.END)
                for entry in entries:
                    display_name = f"{entry.name}{entry.ext}"
                    self.listbox.insert(tk.END, display_name)
            self.after(0, update_ui)

        def on_select(self, event):
            if not self.entries:
                return
            selection = self.listbox.curselection()
            if not selection:
                return
            idx = selection[0]
            if idx >= len(self.entries):
                return
            entry = self.entries[idx]
            # Decide whether to display an interactive 3D preview or a static
            # thumbnail.  If geometry is available and Matplotlib is present,
            # render the mesh onto the embedded canvas.  Otherwise show a
            # pre-rendered or embedded thumbnail when available.
            show_static = True
            if MATPLOTLIB_AVAILABLE and entry.vertices and entry.faces:
                try:
                    # Hide the static image label and show the interactive canvas
                    if self.image_label.winfo_ismapped():
                        self.image_label.pack_forget()
                    if self.canvas_widget and not self.canvas_widget.winfo_ismapped():
                        self.canvas_widget.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
                    self.ax.clear()
                    # Build face vertices for Poly3DCollection
                    import numpy as np
                    verts_arr = np.array(entry.vertices)
                    face_vertices = []
                    for f in entry.faces:
                        try:
                            face_vertices.append([verts_arr[f[0]], verts_arr[f[1]], verts_arr[f[2]]])
                        except Exception:
                            continue
                    poly = Poly3DCollection(face_vertices, facecolor=(0.6, 0.6, 0.8), edgecolor='k', linewidths=0.05)
                    self.ax.add_collection3d(poly)
                    # Compute bounds
                    x_vals = verts_arr[:, 0]
                    y_vals = verts_arr[:, 1]
                    z_vals = verts_arr[:, 2]
                    max_range = max(x_vals.max() - x_vals.min(), y_vals.max() - y_vals.min(), z_vals.max() - z_vals.min())
                    mid_x = (x_vals.max() + x_vals.min()) * 0.5
                    mid_y = (y_vals.max() + y_vals.min()) * 0.5
                    mid_z = (z_vals.max() + z_vals.min()) * 0.5
                    self.ax.set_xlim(mid_x - max_range / 2, mid_x + max_range / 2)
                    self.ax.set_ylim(mid_y - max_range / 2, mid_y + max_range / 2)
                    self.ax.set_zlim(mid_z - max_range / 2, mid_z + max_range / 2)
                    self.ax.view_init(elev=20, azim=30)
                    self.ax.axis('off')
                    self.canvas.draw()
                    show_static = False
                except Exception:
                    show_static = True
            if show_static:
                # Hide the interactive canvas if it's shown
                if self.canvas_widget and self.canvas_widget.winfo_ismapped():
                    self.canvas_widget.pack_forget()
                # Attempt to display a static thumbnail if one exists
                if entry.thumbnail_path and os.path.exists(entry.thumbnail_path):
                    try:
                        if PIL_AVAILABLE:
                            img = Image.open(entry.thumbnail_path)
                            # Update geometry before querying size
                            self.image_label.update_idletasks()
                            label_width = self.image_label.winfo_width()
                            label_height = self.image_label.winfo_height()
                            if label_width < 50 or label_height < 50:
                                label_width = 300
                                label_height = 300
                            img.thumbnail((label_width, label_height), Image.ANTIALIAS)
                            entry.image = ImageTk.PhotoImage(img)
                        else:
                            entry.image = tk.PhotoImage(file=entry.thumbnail_path)
                        self.image_label.config(image=entry.image)
                    except Exception:
                        self.image_label.config(image='')
                else:
                    self.image_label.config(image='')
                # Show the static label
                if not self.image_label.winfo_ismapped():
                    self.image_label.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            # Update the description text
            self.desc_text.configure(state=tk.NORMAL)
            self.desc_text.delete('1.0', tk.END)
            self.desc_text.insert(tk.END, entry.description or '(no description)')
            self.desc_text.configure(state=tk.DISABLED)


def main():
    """Entry point for the script.  Launches the GUI if available."""
    if not TK_AVAILABLE:
        # Notify the user that Tkinter is missing.  Geometry functions may still
        # be used by importing this module, but the GUI cannot run.
        sys.stderr.write(
            "Tkinter is not available on this system. The graphical viewer cannot run.\n"
            "You can still import file_viewer_3d to use the parsing and rendering functions.\n"
        )
        return
    app = Application()
    app.mainloop()


if __name__ == '__main__':
    main()