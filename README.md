# 3DFileViewer

A Windows 11 GUI application for browsing and previewing 3D printing files (.STL, .OBJ and .3MF). It scans user‑selected folders, generates thumbnails, extracts metadata (including titles/descriptions from 3MF files), and displays a clean, uncluttered interface built with Tkinter.

## Features

- **Supports popular 3D printing formats:** STL, OBJ and 3MF.
- **Folder scanning:** Recursively scans specified directories for supported 3D files.
- **Thumbnail preview:** Generates thumbnails of STL/OBJ models using Matplotlib. For 3MF files the viewer extracts the embedded thumbnail if present, or renders one.
- **Metadata extraction:** Reads titles/descriptions from 3MF metadata when available; falls back to file name for STL/OBJ files.
- **Clean UI:** Built with Tkinter for a simple, uncluttered browsing experience.
- **Caching:** Generated thumbnails are cached in your user directory to improve performance on subsequent scans.

## Requirements

- Python 3.8 or later.
- [Matplotlib](https://matplotlib.org/) and [Pillow](https://python-pillow.org/) (for image handling). Install them via pip:

  ```sh
  pip install matplotlib pillow
  ```

No external 3D parsing libraries are required; the application includes simple parsers for STL and OBJ meshes and reads 3MF packages using Python’s built‑in `zipfile` module.

## Usage

1. Clone this repository or download `file_viewer_3d.py`.
2. Install the required Python packages.
3. Run the script:

   ```sh
   python file_viewer_3d.py
   ```

4. In the GUI, click **Add Folder** and select one or more directories containing your 3D printing files.
5. Click **Scan** to populate the file list. Selecting a file displays its thumbnail and description.

On first run, thumbnails will be generated and stored in `~/.3d_file_viewer_cache`. Subsequent runs will re‑use cached images.

## How it works

STL and OBJ files describe only the surface geometry of a 3D model and do not contain metadata like colour or textual descriptions【353504846130304†L60-L70】. For these formats the viewer uses the file name as the description. The 3MF format, however, is a zipped package that contains XML describing the model along with thumbnails and metadata such as titles and descriptions【746013910179582†L1693-L1717】. The application extracts this metadata when available and displays it alongside the thumbnail.

## Contributing

This project is intended for personal use, but feel free to fork and adapt it. Pull requests are welcome if you have improvements or bug fixes.

## License

This project is released under the MIT License.