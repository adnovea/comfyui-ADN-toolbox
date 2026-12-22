# Metadata Helper (ADN)

**Node ID:** `ADN_Image_Metadata_Helper_Node`  
**Category:** `ADN/Image data`

## Overview

A streamlined utility node that builds or enriches a JSON metadata string with automatic ISO timestamping, proportional JPEG Data URI thumbnail generation from an image input, and up to 5 dynamic custom key-value pairs. Connect its output directly to **Image Saver (ADN)** or **Audio Saver (ADN)**.

## Inputs

### Required

| Parameter                          | Type      | Description                                                                                                                                                                                                   |
|:---------------------------------- |:--------- |:------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `current_date`                     | `BOOLEAN` | When active (`Current date`), automatically injects the current system timestamp into the `date` key in ISO-8601 format (`YYYY-MM-DDTHH:MM:SS`), overriding any existing `date` entry from the input payload. |
| `extra_key_1` .. `extra_key_5`     | `STRING`  | Custom JSON key names revealed dynamically via the **Add metadata** button (up to 5 pairs).                                                                                                                   |
| `extra_value_1` .. `extra_value_5` | `STRING`  | Text values assigned to their corresponding `extra_key_N`. Pairs with an empty key or value are ignored.                                                                                                      |

### Optional

| Parameter       | Type     | Description                                                                                                                                                                                   |
|:--------------- |:-------- |:--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `metadata_json` | `STRING` | Existing JSON metadata string (e.g., from **Image Loader (ADN)**, **Audio Loader (ADN)**, or **Metadata Builder (ADN)**) whose entries are preserved unless overridden.                       |
| `image`         | `IMAGE`  | Optional image input automatically resized proportionally to a maximum of **500x500px**, encoded as a **JPEG** Data URI (`data:image/jpeg;base64,...`), and stored under the `thumbnail` key. |

## Outputs

| Output          | Type     | Description                                                                                                                   |
|:--------------- |:-------- |:----------------------------------------------------------------------------------------------------------------------------- |
| `metadata_json` | `STRING` | The updated JSON string containing the merged key-value pairs, automatic `date`, and `thumbnail` Data URI (or `""` if empty). |

## UI Controls & Behavior

* **Dynamic Pairs (`Add metadata` / `✕ Remove`):** Click **Add metadata** at the bottom of the node to reveal up to 5 custom key-value pairs. Click **✕ Remove** next to a pair to clear its fields and shift remaining entries up.
* **Override & Pass-through:** All entries from the optional `metadata_json` input are copied to the output. Any active automatic field (`current_date`, `image`) or non-empty custom pair overrides matching keys from the input.
* **Cross-Media Compatibility:** Produces standardized JSON payloads compatible with both **Image Saver (ADN)** (EXIF/XMP/PNG) and **Audio Saver (ADN)** (WAV, FLAC, OGG, and MP3 ID3v2/Vorbis cover art).
