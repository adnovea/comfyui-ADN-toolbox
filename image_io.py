"""
================================================================================
Module Name   : Image Loader and Saver (ADN)
Author        : ADN
Version       : 2.2.0
Date          : December 2026
Environment   : ComfyUI (Custom Nodes)
Dependencies  : os, re, copy, json, random, threading, urllib, torch, numpy,
                Pillow (PIL), piexif, datetime, aiohttp, folder_paths, server,
                comfy.cli_args

Description :
    Set of Input/Output (I/O) nodes for ComfyUI allowing single or sequential
    batch loading and unified saving of images (PNG, JPEG, WebP) from/to
    subfolders within ComfyUI/input and ComfyUI/output, including dry-run
    preview mode with inline UI thumbnail preview, ComfyUI workflow embedding,
    and standard EXIF/XMP metadata.

Included Nodes :
    - Image Loader (ADN) : Single image loader with subfolder selection
      and thumbnail preview.
    - Batch Image Loader (ADN) : Sequential loader for an entire
      folder (image by image) with an index-based TEST mode.
    - Image Saver (ADN) : Unified single & batch image saver supporting
      PNG, JPEG, and WebP, inline UI preview, dry-run toggle, workflow
      embedding, and EXIF/XMP.
================================================================================
"""

import os                               # File path operations and directory scanning
import re                               # Regular expressions for parsing XMP metadata
import copy                             # Deep cloning of ComfyUI workflow dictionaries for batch queuing
import json                             # JSON parsing and serialization for metadata and API payloads
import random                           # Random ID generation for temporary dry-run preview files
import threading                        # Background thread execution for non-blocking API prompt queuing
import urllib.request                   # HTTP POST requests to ComfyUI's /prompt endpoint
from datetime import datetime           # ISO date parsing and EXIF timestamp formatting

import torch                            # PyTorch tensor creation for ComfyUI IMAGE outputs
import numpy as np                      # Pixel array normalization and uint8/float32 conversions
from PIL import Image, ImageOps         # Image loading, EXIF orientation transpose, and format encoding
from PIL.PngImagePlugin import PngInfo  # Embedding text and workflow chunks into PNG files
import piexif                           # Reading and writing binary EXIF metadata tags
from aiohttp import web                 # HTTP JSON responses for custom ComfyUI API routes

import folder_paths                     # ComfyUI directory resolution (input, output, temp)
from server import PromptServer         # Registering custom API routes and retrieving server port/client ID
from comfy.cli_args import args         # Accessing ComfyUI startup flags (e.g., --disable-metadata)


# ==============================================================================
# MODULE CONSTANTS
# ==============================================================================
SUPPORTED_EXT = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp")
DEFAULT_INPUT_SUBFOLDER = "input/"


# ==============================================================================
# DIRECTORY FILE LISTING UTILITY & API ROUTE
# ==============================================================================
def _list_images_in_dir(target_dir):
    """Return a sorted list of supported image filenames in target_dir."""
    if not os.path.isdir(target_dir):
        return []
    return sorted([
        f for f in os.listdir(target_dir)
        if os.path.isfile(os.path.join(target_dir, f)) and f.lower().endswith(SUPPORTED_EXT)
    ])


if getattr(PromptServer, "instance", None) is not None:
    @PromptServer.instance.routes.get("/adn/list_images")
    async def adn_list_images(request):
        """Return sorted image filenames for a requested subfolder (input, output, or temp)."""
        folder_spec = request.rel_url.query.get("folder", "input")
        try:
            root_type, ui_subfolder, target_dir = _resolve_target_dir(folder_spec)
            files = _list_images_in_dir(target_dir)
            return web.json_response({
                "files": files,
                "root_type": root_type,
                "subfolder": ui_subfolder,
            })
        except Exception as e:
            return web.json_response({"files": [], "error": str(e)}, status=400)


# ==============================================================================
# SCANNING AVAILABLE DIRECTORIES
# ==============================================================================
def list_all_target_folders(default_folder="output/"):
    """List subfolders across ComfyUI output/, input/, and temp/ directories."""
    default_folder = default_folder.replace("\\", "/").strip("/")
    roots = {
        "input": folder_paths.get_input_directory(),
        "output": folder_paths.get_output_directory(),
        "temp": folder_paths.get_temp_directory(),
    }
    all_folders = []

    for root_name, root_path in roots.items():
        subs = list_subfolders(root_path, default_folder="")
        for sub in subs:
            if sub == ".":
                all_folders.append(root_name)
            else:
                all_folders.append(f"{root_name}/{sub}")

    if default_folder in all_folders:
        all_folders.remove(default_folder)
        all_folders.insert(0, default_folder)
    elif "output" in all_folders:
        all_folders.remove("output")
        all_folders.insert(0, "output")

    return all_folders


# ==============================================================================
# DIRECTORY SCANNING UTILITY FUNCTION
# ==============================================================================
def list_subfolders(base_dir, default_folder="."):
    """Recursively list all non-hidden subfolders inside a base directory."""
    folders = ["."]
    if os.path.isdir(base_dir):
        for root, dirs, _ in os.walk(base_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for d in dirs:
                rel = os.path.relpath(os.path.join(root, d), base_dir).replace("\\", "/")
                folders.append(rel)

    folders = sorted(set(folders))

    if default_folder in folders:
        folders.remove(default_folder)
        folders.insert(0, default_folder)
    return folders

def _resolve_target_dir(folder_spec):
    """Resolve a target folder string (e.g., 'input/sub', 'output', 'temp') into (root_type, ui_subfolder, full_path)."""
    root_dirs = {
        "input": folder_paths.get_input_directory(),
        "output": folder_paths.get_output_directory(),
        "temp": folder_paths.get_temp_directory(),
    }
    clean_target = folder_spec.replace("\\", "/").strip("/")
    parts = clean_target.split("/", 1)
    root_type = parts[0] if parts[0] in root_dirs else "input"
    ui_subfolder = parts[1] if len(parts) > 1 else ""

    base_dir = os.path.normpath(root_dirs[root_type])
    full_dir = os.path.normpath(os.path.join(base_dir, ui_subfolder))

    # Security check to prevent directory traversal outside ComfyUI/{root_type}
    if os.path.commonpath([base_dir, full_dir]) != base_dir:
        raise ValueError(f"The subfolder must remain in ComfyUI/{root_type}.")

    return root_type, ui_subfolder, full_dir


# ==============================================================================
# HELPER FUNCTIONS FOR EXIF, XMP & PNG METADATA
# ==============================================================================
def _deg_to_dms_rational(deg_float):
    """Convert decimal degrees to EXIF rational tuples ((deg, 1), (min, 1), (sec, 10000))."""
    abs_deg = abs(float(deg_float))
    degrees = int(abs_deg)
    minutes_float = (abs_deg - degrees) * 60
    minutes = int(minutes_float)
    seconds = round((minutes_float - minutes) * 60 * 10000)
    return ((degrees, 1), (minutes, 1), (seconds, 10000))


def _dms_rational_to_deg(dms_tuple, ref_bytes):
    """Convert EXIF DMS rational tuples ((deg, 1), (min, 1), (sec, 10000)) and N/S/E/W ref to decimal degrees."""
    try:
        degrees = dms_tuple[0][0] / dms_tuple[0][1]
        minutes = dms_tuple[1][0] / dms_tuple[1][1]
        seconds = dms_tuple[2][0] / dms_tuple[2][1]
        dec = degrees + (minutes / 60.0) + (seconds / 3600.0)
        ref = ref_bytes.decode("ascii", errors="ignore").strip() if isinstance(ref_bytes, bytes) else str(ref_bytes).strip()
        if ref in ("S", "W"):
            dec = -dec
        return round(dec, 6)
    except Exception:
        return None


def _decode_xp_tag(raw_bytes):
    """Decode Windows XP UTF-16LE EXIF byte sequences."""
    if not raw_bytes:
        return ""
    if isinstance(raw_bytes, (tuple, list)):
        raw_bytes = bytes(raw_bytes)
    if isinstance(raw_bytes, bytes):
        return raw_bytes.decode("utf-16le", errors="ignore").rstrip("\x00").strip()
    return str(raw_bytes).strip()


def _escape_xml(text):
    """Escape special XML characters for safe XMP packet embedding."""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _format_exif_date(date_str):
    """Convert an ISO date string (e.g., 2026-12-08T10:30:00) to EXIF format (2026:12:08 10:30:00)."""
    if not date_str:
        return None
    clean_str = str(date_str).strip()
    if len(clean_str) == 19 and clean_str[4] == ":" and clean_str[7] == ":":
        return clean_str
    try:
        dt = datetime.fromisoformat(clean_str.replace("Z", "+00:00"))
        return dt.strftime("%Y:%m:%d %H:%M:%S")
    except ValueError:
        try:
            dt = datetime.strptime(clean_str[:10], "%Y-%m-%d")
            return dt.strftime("%Y:%m:%d 00:00:00")
        except ValueError:
            print(f"[Image_Saver_Node] Unrecognized date format: {date_str}")
            return None


def _deg_to_xmp_gps(deg_float, is_lat=True):
    """Convert decimal degrees to XMP GPS coordinate string (e.g., '48,51.3960N')."""
    abs_deg = abs(float(deg_float))
    degrees = int(abs_deg)
    minutes = (abs_deg - degrees) * 60.0
    hemi = ("N" if deg_float >= 0 else "S") if is_lat else ("E" if deg_float >= 0 else "W")
    return f"{degrees},{minutes:.6f}{hemi}"


def _xmp_gps_to_deg(xmp_coord_str):
    """Convert XMP GPS coordinate string (e.g., '48,51.3960N') back to decimal degrees."""
    try:
        clean = str(xmp_coord_str).strip()
        hemi = clean[-1].upper()
        body = clean[:-1]
        deg_str, min_str = body.split(",", 1)
        dec = float(deg_str) + (float(min_str) / 60.0)
        if hemi in ("S", "W"):
            dec = -dec
        return round(dec, 6)
    except Exception:
        return None

def _build_metadata_payloads(metadata_json, save_workflow, prompt, extra_pnginfo):
    """Build EXIF bytes, XMP bytes, and PNG PngInfo object from user JSON and ComfyUI workflow."""
    exif_dict = {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "thumbnail": None}
    has_exif_data = False
    xmp_bytes = None
    png_info = PngInfo()
    has_png_info = False

    # 1. Process user-provided JSON metadata
    if metadata_json and isinstance(metadata_json, str) and metadata_json.strip():
        try:
            raw_meta = json.loads(metadata_json)
            if isinstance(raw_meta, dict):
                # Normalize keys to lowercase for case-insensitive lookup
                user_meta = {str(k).strip().lower(): v for k, v in raw_meta.items()}

                xmp_dc_tags = []
                xmp_ps_tags = []
                xmp_basic_tags = []
                xmp_exif_tags = []

                # Date (EXIF + XMP + PNG)
                raw_date = user_meta.get("date")
                exif_date = _format_exif_date(raw_date)
                if exif_date:
                    date_bytes = exif_date.encode("ascii")
                    exif_dict["Exif"][piexif.ExifIFD.DateTimeOriginal] = date_bytes
                    exif_dict["Exif"][piexif.ExifIFD.DateTimeDigitized] = date_bytes
                    exif_dict["0th"][piexif.ImageIFD.DateTime] = date_bytes
                    png_info.add_text("Creation Time", exif_date)
                    has_exif_data = True
                    has_png_info = True

                    # ISO 8601 format for XMP (YYYY-MM-DDTHH:MM:SS)
                    iso_date = f"{exif_date[:4]}-{exif_date[5:7]}-{exif_date[8:10]}T{exif_date[11:19]}"
                    xmp_basic_tags.append(f"      <xmp:CreateDate>{_escape_xml(iso_date)}</xmp:CreateDate>")
                    xmp_basic_tags.append(f"      <xmp:ModifyDate>{_escape_xml(iso_date)}</xmp:ModifyDate>")
                    xmp_ps_tags.append(f"      <photoshop:DateCreated>{_escape_xml(iso_date)}</photoshop:DateCreated>")

                # Title (EXIF + XMP dc:title + PNG)
                title = user_meta.get("title")
                if title is not None and str(title).strip():
                    title_str = str(title).strip()
                    exif_dict["0th"][piexif.ImageIFD.XPTitle] = title_str.encode("utf-16le") + b"\x00\x00"
                    png_info.add_text("Title", title_str)
                    has_exif_data = True
                    has_png_info = True

                    xmp_dc_tags.append(
                        f'      <dc:title><rdf:Alt><rdf:li xml:lang="x-default">{_escape_xml(title_str)}</rdf:li></rdf:Alt></dc:title>'
                    )

                # Description (EXIF + XMP dc:description + PNG)
                description = user_meta.get("description")
                if description is not None and str(description).strip():
                    desc_str = str(description).strip()
                    exif_dict["0th"][piexif.ImageIFD.ImageDescription] = desc_str.encode("utf-8")
                    exif_dict["0th"][piexif.ImageIFD.XPComment] = desc_str.encode("utf-16le") + b"\x00\x00"
                    png_info.add_text("Description", desc_str)
                    has_exif_data = True
                    has_png_info = True

                    xmp_dc_tags.append(
                        f'      <dc:description><rdf:Alt><rdf:li xml:lang="x-default">{_escape_xml(desc_str)}</rdf:li></rdf:Alt></dc:description>'
                    )

                # Address, City & Country (EXIF + XMP + PNG)
                address_str = str(user_meta.get("address") or "").strip()
                city_str = str(user_meta.get("city") or "").strip()
                country_str = str(user_meta.get("country") or "").strip()

                if city_str:
                    exif_dict["0th"][piexif.ImageIFD.XPSubject] = city_str.encode("utf-16le") + b"\x00\x00"
                    png_info.add_text("City", city_str)
                    xmp_ps_tags.append(f"      <photoshop:City>{_escape_xml(city_str)}</photoshop:City>")
                    has_exif_data = True
                    has_png_info = True

                if country_str:
                    png_info.add_text("Country", country_str)
                    xmp_ps_tags.append(f"      <photoshop:Country>{_escape_xml(country_str)}</photoshop:Country>")
                    has_png_info = True

                if address_str:
                    png_info.add_text("Address", address_str)
                    xmp_ps_tags.append(
                        f"      <photoshop:SupplementalCategories><rdf:Bag><rdf:li>{_escape_xml(address_str)}</rdf:li></rdf:Bag></photoshop:SupplementalCategories>"
                    )
                    has_png_info = True

                if address_str or city_str or country_str:
                    area_parts = [p for p in (address_str, city_str, country_str) if p]
                    area_str = ", ".join(area_parts)
                    exif_dict["GPS"][piexif.GPSIFD.GPSVersionID] = (2, 3, 0, 0)
                    exif_dict["GPS"][piexif.GPSIFD.GPSAreaInformation] = b"ASCII\x00\x00\x00" + area_str.encode("utf-8")
                    has_exif_data = True

                # GPS Coordinates (EXIF + XMP + PNG)
                lat = user_meta.get("latitude")
                lon = user_meta.get("longitude")
                if lat is not None and lon is not None and str(lat).strip() != "" and str(lon).strip() != "":
                    lat_f = float(lat)
                    lon_f = float(lon)
                    exif_dict["GPS"][piexif.GPSIFD.GPSVersionID] = (2, 3, 0, 0)
                    exif_dict["GPS"][piexif.GPSIFD.GPSLatitudeRef] = b"N" if lat_f >= 0 else b"S"
                    exif_dict["GPS"][piexif.GPSIFD.GPSLatitude] = _deg_to_dms_rational(lat_f)
                    exif_dict["GPS"][piexif.GPSIFD.GPSLongitudeRef] = b"E" if lon_f >= 0 else b"W"
                    exif_dict["GPS"][piexif.GPSIFD.GPSLongitude] = _deg_to_dms_rational(lon_f)
                    png_info.add_text("GPS", f"{lat_f}, {lon_f}")
                    has_exif_data = True
                    has_png_info = True

                    xmp_exif_tags.append(f"      <exif:GPSLatitude>{_deg_to_xmp_gps(lat_f, is_lat=True)}</exif:GPSLatitude>")
                    xmp_exif_tags.append(f"      <exif:GPSLongitude>{_deg_to_xmp_gps(lon_f, is_lat=False)}</exif:GPSLongitude>")

                # Assemble full XMP packet if any XMP tag was generated
                all_xmp_tags = xmp_dc_tags + xmp_ps_tags + xmp_basic_tags + xmp_exif_tags
                if all_xmp_tags:
                    xmp_body = "\n".join(all_xmp_tags)
                    rdf_ns = "http://w3.org" + "/1999/02/22-rdf-syntax-ns#"
                    dc_ns = "http://purl.org" + "/dc/elements/1.1/"
                    ps_ns = "http://adobe.com" + "/photoshop/1.0/"
                    xmp_ns = "http://adobe.com" + "/xap/1.0/"
                    exif_ns = "http://adobe.com" + "/exif/1.0/"

                    xmp_packet = f"""<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
  <rdf:RDF xmlns:rdf="{rdf_ns}">
    <rdf:Description rdf:about=""
        xmlns:dc="{dc_ns}"
        xmlns:photoshop="{ps_ns}"
        xmlns:xmp="{xmp_ns}"
        xmlns:exif="{exif_ns}">
{xmp_body}
    </rdf:Description>
  </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""
                    xmp_bytes = xmp_packet.encode("utf-8")
                    png_info.add_text("XML:com.adobe.xmp", xmp_packet)
                    has_png_info = True

        except Exception as e:
            print(f"[Image_Saver_Node] Error parsing metadata_json: {e}")

    # 2. Process ComfyUI Workflow & Prompt metadata
    if save_workflow and not args.disable_metadata:
        def _clean_json_values(obj):
            """Recursively replace non-standard JSON floats (NaN, Infinity, -Infinity) with None (null)."""
            # Check for float values that are invalid in strict RFC 8259 JSON (NaN != NaN)
            if isinstance(obj, float):
                return None if (obj != obj or obj == float("inf") or obj == float("-inf")) else obj
            # Recursively sanitize dictionary values
            if isinstance(obj, dict):
                return {k: _clean_json_values(v) for k, v in obj.items()}
            # Recursively sanitize list or tuple elements
            if isinstance(obj, (list, tuple)):
                return [_clean_json_values(v) for v in obj]
            return obj

        workflow_meta = {}

        # Sanitize and embed the ComfyUI execution prompt dictionary
        if prompt is not None:
            clean_prompt = _clean_json_values(prompt)
            workflow_meta["prompt"] = clean_prompt
            png_info.add_text("prompt", json.dumps(clean_prompt))
            has_png_info = True

        # Sanitize and embed extra PNG/workflow metadata entries (e.g., visual graph "workflow")
        if extra_pnginfo is not None:
            for key, value in extra_pnginfo.items():
                clean_value = _clean_json_values(value)
                workflow_meta[key] = clean_value
                png_info.add_text(key, json.dumps(clean_value))
                has_png_info = True

        # Serialize combined workflow metadata into EXIF UserComment (tag 0x9286) for JPEG/WebP
        if workflow_meta:
            # Compact JSON serialization (no extra whitespace) to maximize space inside the 64 KB EXIF limit
            json_dump = json.dumps(workflow_meta, ensure_ascii=True, separators=(",", ":"))
            user_comment = b"ASCII\x00\x00\x00" + json_dump.encode("ascii")

            # Fallback to visual workflow only if combined prompt + workflow exceeds 64,000 bytes
            if len(user_comment) > 64000 and "workflow" in workflow_meta:
                print("[Image_Saver_Node] Combined metadata > 64 KB, falling back to workflow-only.")
                json_dump = json.dumps({"workflow": workflow_meta["workflow"]}, ensure_ascii=True, separators=(",", ":"))
                user_comment = b"ASCII\x00\x00\x00" + json_dump.encode("ascii")

            # Store in Exif.UserComment if within the 64 KB APP1 segment budget
            if len(user_comment) <= 64000:
                exif_dict["Exif"][piexif.ExifIFD.UserComment] = user_comment
                has_exif_data = True
            else:
                print(
                    f"[Image_Saver_Node] Warning: workflow metadata too large for EXIF ({len(user_comment)} bytes > 64000)."
                )

    exif_bytes = None
    if has_exif_data:
        try:
            exif_bytes = piexif.dump(exif_dict)
        except Exception as e:
            print(f"[Image_Saver_Node] Error generating EXIF bytes: {e}")

    return exif_bytes, xmp_bytes, (png_info if has_png_info else None)


def _extract_metadata_json(pil_img):
    """Extract standard EXIF/XMP/PNG metadata from a PIL Image and return a standardized JSON string."""
    metadata = {}

    # 1. Extract EXIF data (JPEG, WebP, TIFF)
    raw_exif = pil_img.info.get("exif")
    if raw_exif:
        try:
            exif_dict = piexif.load(raw_exif)
            zeroth = exif_dict.get("0th", {})
            exif_ifd = exif_dict.get("Exif", {})
            gps_ifd = exif_dict.get("GPS", {})

            # Date
            raw_date = (
                exif_ifd.get(piexif.ExifIFD.DateTimeOriginal)
                or exif_ifd.get(piexif.ExifIFD.DateTimeDigitized)
                or zeroth.get(piexif.ImageIFD.DateTime)
            )
            if raw_date:
                date_str = raw_date.decode("ascii", errors="ignore").strip() if isinstance(raw_date, bytes) else str(raw_date).strip()
                if len(date_str) >= 19 and date_str[4] == ":" and date_str[7] == ":":
                    date_str = f"{date_str[:4]}-{date_str[5:7]}-{date_str[8:10]}T{date_str[11:19]}"
                if date_str:
                    metadata["date"] = date_str

            # Title
            title = _decode_xp_tag(zeroth.get(piexif.ImageIFD.XPTitle))
            if title:
                metadata["title"] = title

            # Description
            desc = ""
            if piexif.ImageIFD.ImageDescription in zeroth:
                raw_desc = zeroth[piexif.ImageIFD.ImageDescription]
                desc = raw_desc.decode("utf-8", errors="ignore").strip() if isinstance(raw_desc, bytes) else str(raw_desc).strip()
            if not desc:
                desc = _decode_xp_tag(zeroth.get(piexif.ImageIFD.XPComment))
            if desc:
                metadata["description"] = desc

            # Address, City & Country from EXIF
            city = _decode_xp_tag(zeroth.get(piexif.ImageIFD.XPSubject))
            area_str = ""
            if piexif.GPSIFD.GPSAreaInformation in gps_ifd:
                raw_area = gps_ifd[piexif.GPSIFD.GPSAreaInformation]
                if isinstance(raw_area, bytes):
                    if raw_area.startswith(b"ASCII\x00\x00\x00"):
                        raw_area = raw_area[8:]
                    area_str = raw_area.decode("utf-8", errors="ignore").rstrip("\x00").strip()

            if area_str:
                parts = [p.strip() for p in area_str.split(",") if p.strip()]
                if len(parts) >= 3:
                    metadata["address"] = ", ".join(parts[:-2])
                    if not city:
                        city = parts[-2]
                    metadata["country"] = parts[-1]
                elif len(parts) == 2:
                    if not city:
                        city = parts[0]
                    metadata["country"] = parts[1]
                elif len(parts) == 1 and not city:
                    city = parts[0]

            if city:
                metadata["city"] = city

            # GPS Coordinates
            if (
                piexif.GPSIFD.GPSLatitude in gps_ifd
                and piexif.GPSIFD.GPSLatitudeRef in gps_ifd
                and piexif.GPSIFD.GPSLongitude in gps_ifd
                and piexif.GPSIFD.GPSLongitudeRef in gps_ifd
            ):
                lat = _dms_rational_to_deg(gps_ifd[piexif.GPSIFD.GPSLatitude], gps_ifd[piexif.GPSIFD.GPSLatitudeRef])
                lon = _dms_rational_to_deg(gps_ifd[piexif.GPSIFD.GPSLongitude], gps_ifd[piexif.GPSIFD.GPSLongitudeRef])
                if lat is not None and lon is not None:
                    metadata["latitude"] = lat
                    metadata["longitude"] = lon

        except Exception as e:
            print(f"[Image_Loader_Node] Error reading EXIF metadata: {e}")

    # 2. Extract XMP data if present (JPEG, WebP, or PNG XML chunk)
    raw_xmp = pil_img.info.get("xmp") or pil_img.info.get("XML:com.adobe.xmp")
    if raw_xmp:
        try:
            xmp_str = raw_xmp.decode("utf-8", errors="ignore") if isinstance(raw_xmp, bytes) else str(raw_xmp)

            date_match = re.search(r"<(?:xmp:CreateDate|photoshop:DateCreated)>(.*?)</(?:xmp:CreateDate|photoshop:DateCreated)>", xmp_str, re.DOTALL)
            if "date" not in metadata and date_match and date_match.group(1).strip():
                metadata["date"] = date_match.group(1).strip()

            title_match = re.search(r"<dc:title>.*?<rdf:li[^>]*>(.*?)</rdf:li>.*?</dc:title>", xmp_str, re.DOTALL)
            if "title" not in metadata and title_match and title_match.group(1).strip():
                metadata["title"] = title_match.group(1).strip()

            desc_match = re.search(r"<dc:description>.*?<rdf:li[^>]*>(.*?)</rdf:li>.*?</dc:description>", xmp_str, re.DOTALL)
            if "description" not in metadata and desc_match and desc_match.group(1).strip():
                metadata["description"] = desc_match.group(1).strip()

            addr_match = re.search(r"<photoshop:SupplementalCategories>.*?<rdf:li[^>]*>(.*?)</rdf:li>.*?</photoshop:SupplementalCategories>", xmp_str, re.DOTALL)
            if "address" not in metadata and addr_match and addr_match.group(1).strip():
                metadata["address"] = addr_match.group(1).strip()

            city_match = re.search(r"<photoshop:City>(.*?)</photoshop:City>", xmp_str, re.DOTALL)
            if city_match and city_match.group(1).strip():
                metadata["city"] = city_match.group(1).strip()

            country_match = re.search(r"<photoshop:Country>(.*?)</photoshop:Country>", xmp_str, re.DOTALL)
            if country_match and country_match.group(1).strip():
                metadata["country"] = country_match.group(1).strip()

            lat_match = re.search(r"<exif:GPSLatitude>(.*?)</exif:GPSLatitude>", xmp_str, re.DOTALL)
            lon_match = re.search(r"<exif:GPSLongitude>(.*?)</exif:GPSLongitude>", xmp_str, re.DOTALL)
            if ("latitude" not in metadata or "longitude" not in metadata) and lat_match and lon_match:
                lat_val = _xmp_gps_to_deg(lat_match.group(1))
                lon_val = _xmp_gps_to_deg(lon_match.group(1))
                if lat_val is not None and lon_val is not None:
                    metadata["latitude"] = lat_val
                    metadata["longitude"] = lon_val

        except Exception as e:
            print(f"[Image_Loader_Node] Error reading XMP metadata: {e}")

    # 3. Fallback / supplement from PNG text chunks if present
    if pil_img.info:
        if "date" not in metadata and "Creation Time" in pil_img.info:
            ct = str(pil_img.info["Creation Time"]).strip()
            if len(ct) >= 19 and ct[4] == ":" and ct[7] == ":":
                ct = f"{ct[:4]}-{ct[5:7]}-{ct[8:10]}T{ct[11:19]}"
            if ct:
                metadata["date"] = ct
        if "title" not in metadata and "Title" in pil_img.info:
            metadata["title"] = str(pil_img.info["Title"]).strip()
        if "description" not in metadata and "Description" in pil_img.info:
            metadata["description"] = str(pil_img.info["Description"]).strip()
        if "address" not in metadata and "Address" in pil_img.info:
            metadata["address"] = str(pil_img.info["Address"]).strip()
        if "city" not in metadata and "City" in pil_img.info:
            metadata["city"] = str(pil_img.info["City"]).strip()
        if "country" not in metadata and "Country" in pil_img.info:
            metadata["country"] = str(pil_img.info["Country"]).strip()
        if "latitude" not in metadata and "GPS" in pil_img.info:
            try:
                lat_str, lon_str = str(pil_img.info["GPS"]).split(",")
                metadata["latitude"] = round(float(lat_str.strip()), 6)
                metadata["longitude"] = round(float(lon_str.strip()), 6)
            except Exception:
                pass

    if not metadata:
        return ""

    return json.dumps(metadata, ensure_ascii=False)


# ==============================================================================
# SINGLE IMAGE LOADER NODE CLASS
# ==============================================================================
class Image_Loader_Node:
    """Node for loading a single image from ComfyUI/input, output, or temp subfolders."""

    DESCRIPTION = "Loads a single image from ComfyUI input, output, or temp subfolders along with its filename and embedded EXIF/XMP metadata."

    @classmethod
    def _resolve_image_path(cls, sub_folder, image_file):
        """Resolve full image path from sub_folder and image_file (supporting annotated ComfyUI uploads)."""
        _, _, target_dir = _resolve_target_dir(sub_folder)
        candidate_in_folder = os.path.normpath(os.path.join(target_dir, image_file))
        if os.path.commonpath([target_dir, candidate_in_folder]) == target_dir and os.path.isfile(candidate_in_folder):
            return candidate_in_folder

        # Fallback if image_file includes a relative path from input/ or an upload annotation [input]/[output]/[temp]
        if folder_paths.exists_annotated_filepath(image_file):
            return folder_paths.get_annotated_filepath(image_file)

        return candidate_in_folder

    @classmethod
    def INPUT_TYPES(cls):
        in_folders = list_all_target_folders(DEFAULT_INPUT_SUBFOLDER)
        files = []

        for folder_spec in in_folders:
            _, _, target_dir = _resolve_target_dir(folder_spec)
            files.extend(_list_images_in_dir(target_dir))

        files = sorted(set(files))
        if not files:
            files = ["no_image.jpg"]

        return {
            "required": {
                "sub_folder": (in_folders,),
                "image_file": (files, {"image_upload": True}),
            }
        }

    RETURN_TYPES = ("IMAGE", "STRING", "STRING")
    RETURN_NAMES = ("image", "file_name", "metadata_json")
    FUNCTION = "load_selected_image"
    CATEGORY = "ADN/Image io"

    def load_selected_image(self, sub_folder, image_file):
        image_path = self._resolve_image_path(sub_folder, image_file)
        if not os.path.isfile(image_path):
            raise FileNotFoundError(f"File not found: {image_path}")

        raw_img = Image.open(image_path)
        metadata_json = _extract_metadata_json(raw_img)

        img = ImageOps.exif_transpose(raw_img).convert("RGB")
        img_np = np.array(img, dtype=np.float32) / 255.0
        return (torch.from_numpy(img_np).unsqueeze(0), os.path.basename(image_file), metadata_json)

    @classmethod
    def IS_CHANGED(cls, sub_folder, image_file):
        image_path = cls._resolve_image_path(sub_folder, image_file)
        return os.path.getmtime(image_path) if os.path.isfile(image_path) else float("nan")

    @classmethod
    def VALIDATE_INPUTS(cls, sub_folder, image_file):
        image_path = cls._resolve_image_path(sub_folder, image_file)
        if os.path.isfile(image_path):
            return True
        return f"Invalid image file: {image_file} in {sub_folder}"


# ==============================================================================
# SEQUENTIAL BATCH IMAGE LOADER NODE CLASS
# ==============================================================================
class Image_Loader_Batch_Node:
    """Node for sequential batch loading of images within a specified subfolder (1-based indexing)."""

    DESCRIPTION = "Sequentially loads images from a subfolder one by one using auto-queued batch execution or single-index test mode."

    @classmethod
    def INPUT_TYPES(cls):
        in_folders = list_all_target_folders(DEFAULT_INPUT_SUBFOLDER)
        return {
            "required": {
                "sub_folder": (in_folders,),
                "process_batch": ("BOOLEAN", {"default": False, "label_on": "BATCH (Auto-chain)", "label_off": "TEST (image_start only)"}),
                "image_start": ("INT", {"default": 1, "min": 1, "max": 999999, "step": 1}),
                "image_number": ("INT", {"default": -1, "min": -1, "max": 999999, "step": 1}),
            },
            "hidden": {
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
                "unique_id": "UNIQUE_ID",
                "_step_index": ("INT", {"default": -1}),
            },
        }

    RETURN_TYPES = ("IMAGE", "STRING", "STRING", "BOOLEAN")
    RETURN_NAMES = ("image", "file_name", "metadata_json", "switch")
    FUNCTION = "load_batch_sequential"
    CATEGORY = "ADN/Image io"

    def _queue_next_image(self, prompt, extra_pnginfo, unique_id, next_step):
        """Clone the current workflow prompt and enqueue the next 0-based image index via ComfyUI API."""
        if prompt is None:
            return
        next_prompt = copy.deepcopy(prompt)
        node_key = str(unique_id)

        if node_key in next_prompt and "inputs" in next_prompt[node_key]:
            next_prompt[node_key]["inputs"]["_step_index"] = next_step

        payload = {"prompt": next_prompt}
        if PromptServer.instance.client_id:
            payload["client_id"] = PromptServer.instance.client_id
        if extra_pnginfo is not None:
            payload["extra_data"] = {"extra_pnginfo": copy.deepcopy(extra_pnginfo)}

        def send_request():
            try:
                port = PromptServer.instance.port
                url = f"http://127.0.0.1:{port}/prompt"
                data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=5)
            except Exception as e:
                print(f"[ADN Batch] Failed to queue next image: {e}")

        threading.Thread(target=send_request, daemon=True).start()

    def load_batch_sequential(
        self,
        sub_folder,
        process_batch,
        image_start,
        image_number=-1,
        prompt=None,
        extra_pnginfo=None,
        unique_id=None,
        _step_index=-1,
    ):
        _, _, in_dir = _resolve_target_dir(sub_folder)

        if not os.path.isdir(in_dir):
            raise FileNotFoundError(f"Folder not found: {in_dir}")

        files = _list_images_in_dir(in_dir)
        if not files:
            raise ValueError(f"No supported image found in: {in_dir}")

        total_files = len(files)
        start_zero_idx = int(image_start) - 1
        max_count = int(image_number)

        if not process_batch:
            if start_zero_idx < 0 or start_zero_idx >= total_files:
                raise ValueError(f"Index {image_start} out of bounds (1 to {total_files} available in '{sub_folder}').")
            filename = files[start_zero_idx]
        else:
            if max_count == 0:
                return (torch.zeros((1, 64, 64, 3), dtype=torch.float32), "", "", False)

            if start_zero_idx < 0 or start_zero_idx >= total_files:
                raise ValueError(f"Start index {image_start} out of bounds (1 to {total_files} in '{sub_folder}').")

            # Compute exclusive end index (0-based) based on image_number
            end_zero_idx = total_files if max_count < 0 else min(total_files, start_zero_idx + max_count)

            current_idx = start_zero_idx if int(_step_index) < 0 else int(_step_index)
            if current_idx >= end_zero_idx:
                return (torch.zeros((1, 64, 64, 3), dtype=torch.float32), "", "", False)

            filename = files[current_idx]
            next_idx = current_idx + 1

            if next_idx < end_zero_idx:
                self._queue_next_image(prompt, extra_pnginfo, unique_id, next_idx)

        img_path = os.path.join(in_dir, filename)
        raw_img = Image.open(img_path)
        metadata_json = _extract_metadata_json(raw_img)

        img = ImageOps.exif_transpose(raw_img).convert("RGB")
        img_np = np.array(img, dtype=np.float32) / 255.0
        return (torch.from_numpy(img_np).unsqueeze(0), filename, metadata_json, process_batch)

    @classmethod
    def IS_CHANGED(
        cls,
        sub_folder,
        process_batch,
        image_start,
        image_number=-1,
        prompt=None,
        extra_pnginfo=None,
        unique_id=None,
        _step_index=-1,
    ):
        return f"{sub_folder}_{process_batch}_{image_start}_{image_number}_{_step_index}"


# ==============================================================================
# UNIFIED IMAGE SAVER NODE CLASS (SINGLE, BATCH, MULTI-FORMAT, PREVIEW & METADATA)
# ==============================================================================
class Image_Saver_Node:
    """Unified node for saving single or batch images (PNG, JPEG, WebP) with inline UI preview, dry-run mode, workflow, and EXIF/XMP metadata."""

    DESCRIPTION = "Saves single or batch images in PNG, JPEG, or WebP format with inline UI preview, dry-run mode, workflow embedding, and EXIF/XMP metadata."

    @classmethod
    def INPUT_TYPES(cls):
        out_folders = list_all_target_folders("output/")
        return {
            "required": {
                "image": ("IMAGE",),
                "file_name": ("STRING", {"default": "image", "multiline": False}),
                "output_subfolder": (out_folders,),
                "file_prefix": ("STRING", {"default": "", "multiline": False}),
                "file_type": (["png", "jpeg", "webp"], {"default": "jpeg"}),
                "compression_quality": ("INT", {"default": 95, "min": 50, "max": 100, "step": 1}),
                "enable_save": ("BOOLEAN", {"default": True, "label_on": "ACTIVE (Save to disk)", "label_off": "INACTIVE (Preview only)"}),
                "save_workflow": ("BOOLEAN", {"default": True}),
            },
            "optional": {
                "metadata_json": ("STRING", {"forceInput": True}),
            },
            "hidden": {
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("file_path",)
    FUNCTION = "save_images"
    OUTPUT_NODE = True
    CATEGORY = "ADN/Image io"

    @staticmethod
    def _tensor_to_pil(img_tensor):
        """Convert a single image tensor [H, W, C] in [0, 1] range to a uint8 PIL Image."""
        img_array = np.clip(255.0 * img_tensor.cpu().numpy(), 0, 255).astype(np.uint8)
        return Image.fromarray(img_array)

    def _write_single_file(self, img_tensor, out_path, file_type, quality, exif_bytes, xmp_bytes, png_info):
        """Convert a single image tensor [H, W, C] and save it to disk with format-specific options and metadata."""
        pil_img = self._tensor_to_pil(img_tensor)

        if file_type == "png":
            save_kwargs = {"optimize": True}
            if png_info is not None:
                save_kwargs["pnginfo"] = png_info
            if exif_bytes is not None:
                save_kwargs["exif"] = exif_bytes
            pil_img.save(out_path, format="PNG", **save_kwargs)

        elif file_type == "jpeg":
            save_kwargs = {"quality": quality, "subsampling": 0, "optimize": True}
            if exif_bytes is not None:
                save_kwargs["exif"] = exif_bytes
            if xmp_bytes is not None:
                save_kwargs["xmp"] = xmp_bytes
            pil_img.save(out_path, format="JPEG", **save_kwargs)

        elif file_type == "webp":
            save_kwargs = {"quality": quality, "method": 4}
            if exif_bytes is not None:
                save_kwargs["exif"] = exif_bytes
            if xmp_bytes is not None:
                save_kwargs["xmp"] = xmp_bytes
            pil_img.save(out_path, format="WEBP", **save_kwargs)

    def save_images(
        self,
        image,
        file_name,
        output_subfolder,
        file_prefix,
        file_type,
        compression_quality,
        enable_save,
        save_workflow=True,
        metadata_json=None,
        prompt=None,
        extra_pnginfo=None,
    ):
        root_type, ui_subfolder, out_dir = _resolve_target_dir(output_subfolder)

        # Strip any existing extension from file_name and enforce the selected file_type extension
        raw_basename = os.path.basename(file_name)
        stem, _ = os.path.splitext(raw_basename)
        if not stem:
            stem = "image"

        ext_map = {"png": ".png", "jpeg": ".jpg", "webp": ".webp"}
        base_ext = ext_map.get(file_type, ".jpg")
        base_root = f"{file_prefix}{stem}"

        batch_size = image.shape[0]
        ui_images = []
        first_stem = base_root if batch_size == 1 else f"{base_root}_0"
        final_out_path = os.path.join(out_dir, f"{first_stem}{base_ext}")

        if enable_save:
            os.makedirs(out_dir, exist_ok=True)
            exif_bytes, xmp_bytes, png_info = _build_metadata_payloads(
                metadata_json, save_workflow, prompt, extra_pnginfo
            )

            for idx in range(batch_size):
                candidate_stem = base_root if batch_size == 1 else f"{base_root}_{idx}"
                current_filename = f"{candidate_stem}{base_ext}"
                current_path = os.path.join(out_dir, current_filename)

                # Resolve filename collision by appending an incremental _[x] suffix
                counter = 1
                while os.path.exists(current_path):
                    current_filename = f"{candidate_stem}_[{counter}]{base_ext}"
                    current_path = os.path.join(out_dir, current_filename)
                    counter += 1

                if idx == 0:
                    final_out_path = current_path

                self._write_single_file(
                    image[idx],
                    current_path,
                    file_type,
                    compression_quality,
                    exif_bytes,
                    xmp_bytes,
                    png_info,
                )
                ui_images.append({
                    "filename": current_filename,
                    "subfolder": ui_subfolder,
                    "type": root_type,
                })
        else:
            # Dry-run mode: save temporary files in ComfyUI/temp with workflow ALWAYS embedded
            temp_dir = folder_paths.get_temp_directory()
            os.makedirs(temp_dir, exist_ok=True)
            rand_id = random.randint(100000, 999999)

            _, _, temp_png_info = _build_metadata_payloads(
                None, True, prompt, extra_pnginfo
            )

            # Compute the target path that would be used if saving were active
            counter = 1
            while os.path.exists(final_out_path):
                final_out_path = os.path.join(out_dir, f"{first_stem}_[{counter}]{base_ext}")
                counter += 1

            for idx in range(batch_size):
                temp_filename = f"adn_preview_{rand_id}_{idx}.png"
                temp_path = os.path.join(temp_dir, temp_filename)
                save_kwargs = {"compress_level": 1}
                if temp_png_info is not None:
                    save_kwargs["pnginfo"] = temp_png_info
                self._tensor_to_pil(image[idx]).save(temp_path, format="PNG", **save_kwargs)
                ui_images.append({
                    "filename": temp_filename,
                    "subfolder": "",
                    "type": "temp",
                })

            final_out_path = f"[NOT SAVED] {final_out_path}"

        return {
            "ui": {"images": ui_images},
            "result": (final_out_path,),
        }


# ==============================================================================
# COMFYUI NODE REGISTRATION MAPPINGS
# ==============================================================================
NODE_CLASS_MAPPINGS = {
    "ADN_Image_Loader_Node": Image_Loader_Node,
    "ADN_Image_Loader_Batch_Node": Image_Loader_Batch_Node,
    "ADN_Image_Saver_Node": Image_Saver_Node,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "ADN_Image_Loader_Node": "Image Loader (ADN)",
    "ADN_Image_Loader_Batch_Node": "Batch Image Loader (ADN)",
    "ADN_Image_Saver_Node": "Image Saver (ADN)",
}
