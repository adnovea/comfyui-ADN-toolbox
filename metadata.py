"""
================================================================================
Module Name   : Metadata Builder & Helper (ADN)
Author        : ADN
Version       : 2.4.0
Date          : December 2026
Environment   : ComfyUI (Custom Nodes)
Dependencies  : io, json, base64, datetime, numpy, PIL (Pillow)

Description :
    Helper nodes for ComfyUI to add, override, or build standardized JSON
    metadata strings, including optional current ISO date injection, automatic
    500x500 JPEG Data URI thumbnail generation from IMAGE inputs, and up to 5
    dynamic extra key-value metadata pairs.

Included Nodes :
    - Metadata Builder (ADN) : Adds or updates a custom key-value pair in a
      metadata JSON string.
    - Metadata Helper (ADN) : Streamlined metadata editor with Current ISO
      date toggle, automatic 500x500 JPEG Data URI thumbnail from IMAGE input,
      and up to 5 dynamic key-value pairs.
================================================================================
"""

import io                       # In-memory byte buffer for JPEG thumbnail encoding
import json                     # JSON parsing and serialization for metadata payloads
import base64                   # Base64 encoding for Data URI thumbnails
from datetime import datetime   # Current ISO timestamp generation

import numpy as np              # Converting ComfyUI IMAGE tensor to uint8 array
from PIL import Image           # Resizing and encoding thumbnail images to JPEG

# ==============================================================================
# HELPER FUNCTIONS FOR IMAGE THUMBNAIL DATA URI
# ==============================================================================
def _image_tensor_to_jpeg_data_uri(image_tensor, max_size=500, quality=85):
    """Convert the first frame of a ComfyUI IMAGE tensor [B, H, W, C] into a <=500x500 JPEG Data URI."""
    if image_tensor is None:
        return ""

    # Take first image in batch [H, W, C] and convert float32 [0..1] to uint8 [0..255]
    img_np = image_tensor[0].detach().cpu().numpy()
    img_uint8 = np.clip(img_np * 255.0, 0, 255).astype(np.uint8)

    pil_img = Image.fromarray(img_uint8)
    if pil_img.mode != "RGB":
        pil_img = pil_img.convert("RGB")

    # Resize proportionally only if width or height exceeds max_size (500x500)
    if pil_img.width > max_size or pil_img.height > max_size:
        pil_img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    pil_img.save(buf, format="JPEG", quality=quality, optimize=True)
    b64_str = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64_str}"

# ==============================================================================
# METADATA JSON BUILDER NODE CLASS
# ==============================================================================
class Image_Metadata_Builder_Node:

    """Generic helper node to add or override a key-value pair in a metadata JSON string."""

    DESCRIPTION = "Adds or updates a custom key-value pair inside an existing or new JSON metadata string."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "metadata_key": ("STRING", {"default": "", "multiline": False}),
                "metadata_value": ("STRING", {"default": "", "multiline": False}),
            },
            "optional": {
                "metadata_json": ("STRING", {"forceInput": True}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("metadata_json",)
    FUNCTION = "build_metadata_json"
    CATEGORY = "ADN/Image data"

    def build_metadata_json(
        self,
        metadata_key,
        metadata_value,
        metadata_json=None,
    ):
        metadata = {}

        # Load base metadata from optional JSON input if provided
        if metadata_json and isinstance(metadata_json, str) and metadata_json.strip():
            try:
                parsed = json.loads(metadata_json)
                if isinstance(parsed, dict):
                    metadata.update(parsed)
            except Exception as e:
                print(f"[Image_Metadata_Builder_Node] Error parsing input metadata_json: {e}")

        # Add or update the key-value pair if both key and value are non-empty
        clean_key = metadata_key.strip()
        clean_value = metadata_value.strip()

        if clean_key and clean_value:
            metadata[clean_key] = clean_value

        if not metadata:
            return ("",)

        return (json.dumps(metadata, ensure_ascii=False),)


# ==============================================================================
# METADATA HELPER NODE CLASS
# ==============================================================================
class Image_Metadata_Helper_Node:

    """Streamlined metadata helper node with Current date toggle, 500x500 JPEG thumbnail, and up to 5 extra pairs."""

    DESCRIPTION = "Builds or updates a JSON metadata string with optional Current ISO date, 500x500 JPEG Data URI thumbnail from image input, and up to 5 extra key-value pairs."

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "current_date": ("BOOLEAN", {"default": False, "label_on": "Current date", "label_off": ""}),
                "extra_key_1": ("STRING", {"default": "", "multiline": False}),
                "extra_value_1": ("STRING", {"default": "", "multiline": False}),
                "extra_key_2": ("STRING", {"default": "", "multiline": False}),
                "extra_value_2": ("STRING", {"default": "", "multiline": False}),
                "extra_key_3": ("STRING", {"default": "", "multiline": False}),
                "extra_value_3": ("STRING", {"default": "", "multiline": False}),
                "extra_key_4": ("STRING", {"default": "", "multiline": False}),
                "extra_value_4": ("STRING", {"default": "", "multiline": False}),
                "extra_key_5": ("STRING", {"default": "", "multiline": False}),
                "extra_value_5": ("STRING", {"default": "", "multiline": False}),
            },
            "optional": {
                "metadata_json": ("STRING", {"forceInput": True}),
                "image": ("IMAGE",),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("metadata_json",)
    FUNCTION = "build_helper_metadata"
    CATEGORY = "ADN/Image data"

    def build_helper_metadata(
        self,
        current_date,
        extra_key_1="",
        extra_value_1="",
        extra_key_2="",
        extra_value_2="",
        extra_key_3="",
        extra_value_3="",
        extra_key_4="",
        extra_value_4="",
        extra_key_5="",
        extra_value_5="",
        metadata_json=None,
        image=None,
    ):
        metadata = {}

        # 1. Copy input metadata_json if provided
        if metadata_json and isinstance(metadata_json, str) and metadata_json.strip():
            try:
                parsed = json.loads(metadata_json)
                if isinstance(parsed, dict):
                    metadata.update(parsed)
            except Exception as e:
                print(f"[Image_Metadata_Helper_Node] Error parsing input metadata_json: {e}")

        # 2. Current ISO date (overrides 'date' in input metadata_json when active)
        if current_date:
            metadata["date"] = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")

        # 3. Thumbnail from IMAGE input (resized <= 500x500 JPEG Data URI, overrides 'thumbnail')
        if image is not None:
            thumb_uri = _image_tensor_to_jpeg_data_uri(image, max_size=500, quality=85)
            if thumb_uri:
                metadata["thumbnail"] = thumb_uri

        # 4. Up to 5 dynamic extra metadata pairs
        extra_pairs = [
            (extra_key_1, extra_value_1),
            (extra_key_2, extra_value_2),
            (extra_key_3, extra_value_3),
            (extra_key_4, extra_value_4),
            (extra_key_5, extra_value_5),
        ]
        for raw_k, raw_v in extra_pairs:
            ck = raw_k.strip()
            cv = raw_v.strip()
            if ck and cv:
                metadata[ck] = cv

        if not metadata:
            return ("",)

        return (json.dumps(metadata, ensure_ascii=False),)

# ==============================================================================
# COMFYUI NODE REGISTRATION MAPPINGS
# ==============================================================================
NODE_CLASS_MAPPINGS = {
    "ADN_Image_Metadata_Builder_Node": Image_Metadata_Builder_Node,
    "ADN_Image_Metadata_Helper_Node": Image_Metadata_Helper_Node,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "ADN_Image_Metadata_Builder_Node": "Metadata Builder (ADN)",
    "ADN_Image_Metadata_Helper_Node": "Metadata Helper (ADN)",
}
