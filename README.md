# Yodeck Photo Prep

A clean, user-friendly Windows desktop application for non-technical marketing staff to batch-resize photos for digital signage (Yodeck) and split them into upload-ready batch folders.

## Features
- **Native iPhone `.heic` / `.heif` support** via `pillow-heif` (no ImageMagick required)
- **Exact Yodeck default pipeline**:
  - Auto-orient sideways phone photos via EXIF
  - Convert embedded color profiles (Display P3, Adobe RGB) to sRGB
  - Proportional Lanczos resize to `1920 × 1080` (never upscales smaller images)
  - Flatten transparency onto solid black (or white) for JPEG
  - Strip EXIF/GPS metadata and save as optimized `.jpg` (quality 85%)
  - Split sequentially into `Batch_01`, `Batch_02`, … (100 files per folder by default)
- **Safe & fast**: Multi-threaded processing, never modifies original files, handles filename collisions safely, and remembers last-used preferences in `%APPDATA%\YodeckPhotoPrep\config.json`.

## Building the Standalone `.exe`
Run the included PowerShell build script on Windows with Python 3.11+:

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

This creates a virtual environment, runs the `pytest` suite, and compiles `dist\YodeckPhotoPrep.exe` using PyInstaller (`--onefile --windowed`).
