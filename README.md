# ComfyUI ADN Toolbox

A modular suite of custom nodes for **ComfyUI** designed for image and audio loading/saving, image tonal and color correction and batch processing, EXIF/IPTC/GPS & audio metadata injection.

---

## Overview

**ComfyUI ADN Toolbox** extends ComfyUI with practical utilities for end-to-end image and audio preparation and asset management:

* **Single/Batch Image I/O & Metadata**: Load individual images or traverse directories sequentially while preserving filenames, metadata, and folder structures.
* **Audio I/O & Metadata**: Load and export audio files (`WAV`, `FLAC`, `OGG`, `MP3`) with inline UI playback, dry-run previewing, ComfyUI workflow embedding, and standard/custom JSON metadata tags.
* **Image Correction**: Apply non-destructive exposure, contrast, gamma, saturation, sharpness, and color balance adjustments directly within your workflow.
* **Metadata & Geotagging**: Build structured EXIF/IPTC metadata payloads and resolve geographic coordinates via OpenStreetMap.

<br>

<p align="center">
<img src="./docs/batch%20image%20processing.jpg?raw=true" width="500" />
</p>

*General [workflow](./workflows/ADN_Batch_Image_Processing.json) for old **slide restoration** combining batch loading, image correction, image description, geolocation, metadata tagging, and saving.*

<br>

<p align="center">
<img src="./docs/image%20colorisation.jpg?raw=true" width="500" />
</p>

*General [workflow](./workflows/ADN_Slide_Restoration_Krea.json) for Black & White **photo colorization** combining AI color regeneration with Krea2 Edit, batch loading, image correction, image description, location, metadata tagging, and saving.*

---

## Feature Workflows

### 1. Basic Image Loading & Correction

**Nodes:** `Image Loader (ADN)`, `Image Processing (ADN)`

Load single images from `input`, `output`, or custom directories\* with automatic EXIF orientation handling, and perform standard tonal and color adjustments (*brightness, contrast, gamma, saturation, sharpness, and RGB balance*) directly inside ComfyUI.

*\*Use a primitive `STRING` node to select an unlisted folder. The defined folder must be accessible by ComfyUI.*
<br>

<p align="center">
<img src="./docs/basic%20image%20correction.jpg?raw=true" width="500" />
</p>

---

### 2. Batch Image Processing & Saving

**Nodes:** `Batch Image Loader (ADN)`, `Image Saver (ADN)`

Iterate through folders of images sequentially or in batches, apply consistent processing pipelines across all files, and export results in PNG, JPEG, or WebP formats with customizable naming tokens, subfolder routing, and optional dry-run previewing. 

The `Image Saver` node can also store the ComfyUI workflow inside the image file for later drag-and-drop retrieval in the ComfyUI interface (*warning: subject to format metadata size limitations*).
<br>

<p align="center">
<img src="./docs/batch%20image%20correction.jpg?raw=true" width="500" />
</p>

---

### 3. Automated Image Correction & Restoration

**Nodes:** `Image Correction Calculator (ADN)`, `Image Processing (ADN)`

Fuse objective pixel statistics (*radiometric luminance, percentile levels, RGB balance, Laplacian sharpness, and saturation*) with optional Vision-Language Model (VLM) scene diagnostics to compute 13 clamped restoration parameters in JSON format—covering exposure, 6-axis color balance, CLAHE local contrast, denoising, and black/white clipping thresholds with semantic safeguards for skin tones, sky, and water.

---

### 4. Audio Loading & Saving

**Nodes:** `Audio Loader (ADN)`, `Audio Saver (ADN)`

Load single audio files (`.wav`, `.flac`, `.ogg`, `.mp3`) from ComfyUI `input`, `output`, or `temp` subfolders along with their duration, sample rate, and embedded container/ID3v2 metadata. Export processed or generated audio in `WAV`, `FLAC`, `OGG` (Opus/Vorbis), or `MP3` formats with an inline UI audio player, a non-destructive dry-run preview toggle, automatic filename collision handling, ComfyUI workflow embedding (for drag-and-drop workflow restoration), and custom JSON metadata tagging.
<br>

<p align="center">
<img src="./docs/audio%20io.jpg?raw=true" width="500" />
</p>

This workflow example demonstrates how to use **Metadata Builder** (to add a *single metadata entry*) and **Metadata Helper** (to add *up to 5 metadata entries, the current date, and a thumbnail*).

---

### 5. Metadata & Geotagging

**Nodes:** `Metadata Builder (ADN)`, `GetOSM Coordinate (ADN)`

Query OpenStreetMap (`Nominatim`) to retrieve latitude and longitude coordinates from a place name or address, and embed clean EXIF/IPTC tags (author, copyright, description, keywords, and GPS coordinates) directly into saved media files.
<br>

<p align="center">
<img src="./docs/geo%20tagging.jpg?raw=true" width="500" />
</p>

---

**<span style="color:#e64340"><u>IMPORTANT</u></span>**: *The total metadata size, including the workflow, cannot exceed 64 KB. Workflows are often large and may exceed 64 KB on their own. Therefore, verify the workflow size before enabling the `save_workflow` switch. If you encounter errors, check this limit first to ensure both custom data and the workflow can be stored; otherwise, disable workflow saving*.

<br>

### 6. Workflow Utilities

**Nodes:** `Delay (ADN)`

Pause workflow execution for a configurable duration (`0.0` to `99.0` seconds) before passing any connected data type (`*`) through to downstream nodes. The node checks for ComfyUI interruption requests every `0.1` seconds so active runs remain responsive to cancellation, and forces re-evaluation on every workflow execution.

---

## Node Reference

### Image I/O & Processing

| Node Name                             | Category       | Description                                                                                              |
|:------------------------------------- |:-------------- |:-------------------------------------------------------------------------------------------------------- |
| **Image Loader (ADN)**                | `ADN/Image io` | Loads a single image from disk and extracts its embedded metadata.                                       |
| **Batch Image Loader (ADN)**          | `ADN/Image io` | Iterates over image directories with filtering, sorting, and index tracking.                             |
| **Image Saver (ADN)**                 | `ADN/Image io` | Saves images with dynamic path templates, format options, and metadata injection.                        |
| **Image Processing (ADN)**            | `ADN/color`    | Adjusts exposure, contrast, saturation, sharpness, and color channels.                                   |
| **Image Correction Calculator (ADN)** | `ADN/color`    | Computes 13 clamped restoration parameters (JSON) from pixel metrics and optional VLM scene diagnostics. |

### Audio I/O

| Node Name              | Category       | Description                                                                                             |
|:---------------------- |:-------------- |:------------------------------------------------------------------------------------------------------- |
| **Audio Loader (ADN)** | `ADN/Audio io` | Loads a single audio file (`.wav`, `.flac`, `.ogg`, `.mp3`) with duration, sample rate, and metadata.   |
| **Audio Saver (ADN)**  | `ADN/Audio io` | Saves audio in WAV, FLAC, OGG, or MP3 with inline UI player, dry-run mode, workflow, and JSON metadata. |

### Metadata & Utilities

| Node Name                   | Category        | Description                                                                                        |
|:--------------------------- |:--------------- |:-------------------------------------------------------------------------------------------------- |
| **Metadata Builder (ADN)**  | `ADN/data`      | Adds or updates a single metadata entry. Can be chained in series..                                |
| **Metadata Helper(ADN)**    | `ADN/data`      | Adds up to 5 custom metadata entries, an optional current ISO date, and a JPEG thumbnail           |
| **GetOSM Coordinate (ADN)** | `ADN/data`      | Geocodes location strings into GPS coordinates using OpenStreetMap.                                |
| **Delay (ADN)**             | `ADN/Utilities` | Pauses workflow execution (`0.0`–`99.0` s) on any data type while supporting ComfyUI cancellation. |

---

## Installation

### Via ComfyUI-Manager (Recommended)

1. Open **ComfyUI-Manager** from the main ComfyUI menu.
2. Click **Install via Git URL** (*if enabled in your Manager configuration*).
3. Paste `https://github.com`, install it, and restart ComfyUI.

### Manual Installation

1. Navigate to your ComfyUI `custom_nodes` directory:
   ```bash
   cd ComfyUI/custom_nodes
   ```
2. Clone this repository:
   ```bash
   git clone https://github.com
   ```
3. Install Python dependencies (*if required*):
   ```bash
   cd comfyui-ADN-image-toolbox
   pip install -r requirements.txt
   ```
4. Restart ComfyUI.

<br>

### Upgrade

Updating is not supported. Please delete the existing folder first, then perform a fresh installation..
<br>

---

## Repository Structure

```text
+-- __init__.py            # Node mappings and WEB_DIRECTORY registration
+-- audio_io.py            # Audio loader & saver nodes
+-- image_analysis.py      # Image analysis nodes
+-- image_io.py            # Image loader & saver nodes
+-- image_processing.py    # Image processing nodes
+-- LICENSE                # Applicable License 
+-- metadata.py            # Meta data tags insertion
+-- osm_locator.py         # Geo-tagging node
+-- utilities.py           # Utility nodes
+-- README.md              # This file
+-- pyproject.toml         # Comfy Registry metadata
+-- requirements.txt       # Python package dependencies
+-- docs/                  # Workflow screenshots and node documentation
+-- web/                   # ComfyUI frontend extensions (node buttons & UI hooks)
+-- workflows/             # JSON workflow examples
```

---

## License

This project is released under the [GNU General Public License v3.0 (GPL-3.0)](LICENSE).
