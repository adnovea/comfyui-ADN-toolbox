# Image Correction Calculator (ADN)

**Node ID:** `ADN_Image_Optimization_Node`  
**Category:** `ADN/Image color`

## Overview

**Image Correction Calculator (ADN)** (`ADN_Image_Optimization_Node`) fuses objective pixel statistics (from `ADN_Image_Analysis_Node`) with semantic scene diagnostics from a Vision-Language Model (such as Ollama or Llama.cpp) to compute clamped image restoration parameters formatted as JSON for **Image Processing (ADN)** (`ADN_Image_Processing_Node`).

---

## Inputs & Outputs

| Direction          | Port Name         | Type     | Description                                                                                                               |
|:------------------ |:----------------- |:-------- |:------------------------------------------------------------------------------------------------------------------------- |
| **Required Input** | `metrics_in`      | `STRING` | JSON string containing raw radiometric metrics (`mean_luma`, `std_luma`, `p01`, `p99`, RGB means, `lap_std`, `mean_sat`). |
| **Optional Input** | `ollama_result`   | `STRING` | JSON diagnostic returned by a VLM describing scene type, exposure, contrast, color cast, haze, grain, and sharpness.      |
| **Output**         | `corrections_out` | `STRING` | Formatted JSON payload containing the 13 clamped correction parameters ready for `ADN_ImageProcessing`.                   |

---

## Computed Output Parameters (`corrections_out`)

### Tonality & Exposure

* **`brightness`** (`-0.50` to `+0.50`, default `0.00`): Shifts global luminance toward the scene target (`0.22` for night scenes, `0.62` for bright snow, `0.48` for standard daylight).
* **`contrast`** (`0.50` to `2.00`, default `1.00`): Expands or compresses midtone contrast based on measured luminance standard deviation (`std_luma`) and VLM contrast assessment.
* **`gamma`** (`0.20` to `3.00`, default `1.00`): Adjusts the midtone power curve (`> 1.0` lifts shadows/midtones; `< 1.0` deepens midtones).

### 6-Axis Color Balance

* **`cyan_red_balance`** (`-0.80` to `+1.50`, default `0.00`): Neutralizes red or cyan dye casts (`-` adds Cyan, `+` adds Red).
* **`magenta_green_balance`** (`-0.80` to `+1.50`, default `0.00`): Neutralizes green or magenta dye casts (`-` adds Magenta, `+` adds Green).
* **`yellow_blue_balance`** (`-0.80` to `+1.50`, default `0.00`): Neutralizes blue or yellow color casts (`-` adds Yellow/warmth, `+` adds Blue/coolness).
* *Semantic Safeguards:* Automatically preserves natural blue/cyan tones when `sky_or_water_dominant` is `true`, and attenuates green/blue shifts when `has_skin_tones` is `true`.

### Noise, Sharpness & Local Contrast

* **`noise_reduction`** (`0` to `10`, default `0`): Blends VLM grain evaluation (`70%`) with Laplacian edge variance (`30%`) to set chroma/luma denoising strength.
* **`edge_sharpening`** (`0.00` to `2.50`, default `0.00`): Sets unsharp-mask acutance, automatically reduced when heavy denoising is applied (`>= 6`) or human skin tones are detected.
* **`local_contrast_clahe`** (`0.00` to `5.00`, default `0.00`): Sets adaptive local contrast enhancement (CLAHE), softened by `30%` on portraits/skin tones.

### Levels & Saturation

* **`black_level_offset`** (`-0.30` to `+0.30`, default `0.00`): Shifts the black floor (`+` removes film haze/veil based on `p01`; `-` deepens shadows on underexposed images).
* **`black_threshold_pct`** (`0.00` to `10.00`, default `1.00`): Lower percentile clipping threshold (`0.2%` for night scenes, `1.5%` for heavy haze, `1.0%` standard).
* **`white_threshold_pct`** (`90.00` to `100.00`, default `99.00`): Upper percentile clipping threshold (`99.8%` for snow, `98.5%` for very faded prints, `99.0%` standard).
* **`global_saturation`** (`0.00` to `2.00`, default `1.00`): Scales CIE LAB color saturation toward a balanced target (`0.32`–`0.36`), capped at `1.18` when skin tones are present.

<br>

## Vision-Language Model configuration

Please refer to the example file `workflow/ADN_Batch_Image_Processing.json`. The VLM is configured to analyze the image and output a structured result compatible with the current node. Additionally, predefined keywords will automatically adjust the image correction parameters:



| Properties              | Values                                                                                         |
|:----------------------- |:---------------------------------------------------------------------------------------------- |
| `visual_subject`        | `Free text`<br/>can be extrated using a Regex Node with: <br/>`(?<="visual_subject": ")[^"]*`  |
| `environment`           | `outdoor`, `indoor`                                                                            |
| `scene_type`            | `daylight`, `overcast_outdoor`, `indoor`, `night`, `sunset_sunrise`, `snow_bright`, `portrait` |
| `has_skin_tones`        | `true`, `false`                                                                                |
| `sky_or_water_dominant` | `true`, `false`                                                                                |
| `exposure`              | `severely_underexposed`, `underexposed`, `normal`, `overexposed`, `severely_overexposed`       |
| `contrast`              | `very_flat_faded`, `low`, `normal`, `high`                                                     |
| `color_cast`            | `none`, `magenta`, `red`, `yellow`, `green`, `cyan`, `blue`                                    |
| `cast_severity`         | `none`, `mild`, `moderate`, `severe`                                                           |
| `haze_veil`             | `none`, `light`, `heavy`                                                                       |
| `grain_noise`           | `low`, `medium`, `high`                                                                        |
| `sharpness`             | `soft_blurry`, `normal`, `sharp`                                                               |
