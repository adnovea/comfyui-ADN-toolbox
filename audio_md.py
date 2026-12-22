import os                       # File path operations and directory scanning
import json                     # JSON parsing and serialization for metadata payloads
import shutil                   # Locating external executables such as ffmpeg/ffprobe
import struct                   # Binary packing/unpacking for image dimensions and OGG headers
import subprocess               # Invoking FFmpeg/FFprobe for MP3 encoding and tag reading
from datetime import datetime   # ISO date parsing and timestamp normalization

import soundfile as sf          # Reading and writing WAV and FLAC audio files
import base64                   # Convert image to base64 string (for thumbnails)

from comfy.cli_args import args # Accessing ComfyUI startup flags (e.g., --disable-metadata)

# ==============================================================================
# HELPER FUNCTIONS FOR AUDIO METADATA & WORKFLOW SERIALIZATION
# ==============================================================================
def _normalize_date_str(date_str):
    """Normalize an ISO or partial date string into a clean YYYY-MM-DD or ISO-8601 string."""
    if not date_str:
        return None
    clean_str = str(date_str).strip()
    if len(clean_str) == 19 and clean_str[4] == ":" and clean_str[7] == ":":
        return f"{clean_str[:4]}-{clean_str[5:7]}-{clean_str[8:10]}T{clean_str[11:19]}"
    try:
        dt = datetime.fromisoformat(clean_str.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        try:
            dt = datetime.strptime(clean_str[:10], "%Y-%m-%d")
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            return clean_str

def _clean_json_values(obj):
    """Recursively replace non-standard JSON floats (NaN, Infinity, -Infinity) with None (null)."""
    if isinstance(obj, float):
        return None if (obj != obj or obj == float("inf") or obj == float("-inf")) else obj
    if isinstance(obj, dict):
        return {k: _clean_json_values(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean_json_values(v) for v in obj]
    return obj

def _build_audio_tags(metadata_json, save_workflow, prompt, extra_pnginfo):
    """Build a flat dictionary of standard audio tags and separate ComfyUI workflow/prompt tags."""
    tags = {}

    # 1. Process user-provided JSON metadata (standard keys + arbitrary custom keys)
    if metadata_json and isinstance(metadata_json, str) and metadata_json.strip():
        try:
            raw_meta = json.loads(metadata_json)
            if isinstance(raw_meta, dict):
                key_aliases = {
                    "title": "title",
                    "author": "artist",
                    "date": "date",
                    "country": "country",
                    "style": "genre",
                }
                for raw_key, raw_val in raw_meta.items():
                    if raw_val is None or str(raw_val).strip() == "":
                        continue
                    clean_key = str(raw_key).strip().lower()
                    clean_val = str(raw_val).strip()

                    if clean_key == "date":
                        clean_val = _normalize_date_str(clean_val)

                    mapped_tag = key_aliases.get(clean_key, clean_key)
                    tags[mapped_tag] = clean_val

                    if clean_key in ("author", "style"):
                        tags[clean_key] = clean_val

        except Exception as e:
            print(f"[Audio_Saver_Node] Error parsing metadata_json: {e}")

    # 2. Process ComfyUI Workflow & Prompt metadata as separate tags (required for ComfyUI drag-and-drop)
    if save_workflow and not args.disable_metadata:
        if prompt is not None:
            if isinstance(prompt, str):
                tags["prompt"] = prompt
            else:
                clean_prompt = _clean_json_values(prompt)
                tags["prompt"] = json.dumps(clean_prompt, ensure_ascii=True, separators=(",", ":"))

        if extra_pnginfo is not None:
            for key, value in extra_pnginfo.items():
                if isinstance(value, str):
                    tags[str(key).lower()] = value
                else:
                    clean_value = _clean_json_values(value)
                    tags[str(key).lower()] = json.dumps(clean_value, ensure_ascii=True, separators=(",", ":"))

    return tags

def _parse_data_uri(data_uri: str):
    """Parse a 'data:<mime>;base64,<payload>' URI into (mime_type, raw_bytes)."""
    if not data_uri or not isinstance(data_uri, str):
        return None, None
    s = data_uri.strip()
    if not s.startswith("data:") or ";base64," not in s:
        return None, None
    try:
        header, b64_data = s[5:].split(";base64,", 1)
        mime_type = header.strip() or "image/jpeg"
        img_bytes = base64.b64decode(b64_data.strip())
        return mime_type, img_bytes
    except Exception:
        return None, None

def _get_image_dimensions(img_bytes: bytes):
    """Extract (width, height, color_depth) from PNG, JPEG, or WEBP binary headers."""
    if not img_bytes or len(img_bytes) < 24:
        return 0, 0, 24

    # PNG signature
    if img_bytes[:8] == b"\x89PNG\r\n\x1a\n" and len(img_bytes) >= 26:
        width, height = struct.unpack(">II", img_bytes[16:24])
        bit_depth = img_bytes[24]
        color_type = img_bytes[25]
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type, 3)
        return int(width), int(height), int(bit_depth * channels)

    # JPEG SOI marker
    if img_bytes[:2] == b"\xff\xd8":
        pos = 2
        n = len(img_bytes)
        while pos + 4 <= n:
            if img_bytes[pos] != 0xFF:
                pos += 1
                continue
            marker = img_bytes[pos + 1]
            pos += 2
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if pos + 2 > n:
                break
            seg_len = struct.unpack(">H", img_bytes[pos : pos + 2])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if pos + 7 <= n:
                    precision = img_bytes[pos + 2]
                    height, width = struct.unpack(">HH", img_bytes[pos + 3 : pos + 7])
                    components = img_bytes[pos + 7] if pos + 8 <= n else 3
                    return int(width), int(height), int(precision * components)
                break
            pos += seg_len

    # WEBP RIFF header
    if img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP" and len(img_bytes) >= 30:
        chunk = img_bytes[12:16]
        if chunk == b"VP8X" and len(img_bytes) >= 30:
            w = 1 + int.from_bytes(img_bytes[24:27], "little")
            h = 1 + int.from_bytes(img_bytes[27:30], "little")
            return w, h, 32
        if chunk == b"VP8 " and len(img_bytes) >= 30:
            w, h = struct.unpack("<HH", img_bytes[26:30])
            return int(w & 0x3FFF), int(h & 0x3FFF), 24
        if chunk == b"VP8L" and len(img_bytes) >= 25:
            bits = struct.unpack("<I", img_bytes[21:25])[0]
            w = 1 + (bits & 0x3FFF)
            h = 1 + ((bits >> 14) & 0x3FFF)
            return int(w), int(h), 32

    return 0, 0, 24

def _split_id3_encoded_text(data: bytes, enc_byte: int):
    """Split an ID3v2 encoded string from remaining bytes respecting 1-byte or 2-byte null terminators."""
    if enc_byte in (1, 2):  # UTF-16 / UTF-16BE (2-byte aligned terminator)
        for i in range(0, len(data) - 1, 2):
            if data[i : i + 2] == b"\x00\x00":
                return data[:i], data[i + 2 :]
        return data, b""
    else:  # Latin-1 / UTF-8 (1-byte terminator)
        if b"\x00" in data:
            return data.split(b"\x00", 1)
        return data, b""

def _probe_ffmpeg_tags(audio_path):
    """Extract container metadata tags via ffprobe if available (useful for MP3/OGG/WAV)."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return {}
    try:
        cmd = [
            ffprobe_bin,
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            audio_path,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        if res.returncode == 0 and res.stdout:
            data = json.loads(res.stdout)
            return data.get("format", {}).get("tags", {}) or {}
    except Exception as e:
        print(f"[Audio_Loader_Node] ffprobe metadata read warning: {e}")
    return {}

def _read_id3v2_tags(audio_path: str) -> dict:
    """
    Extract standard tags, custom TXXX tags, and APIC cover image (as Data URI)
    from an MP3 ID3v2 header or a WAV RIFF 'id3 ' chunk.
    """
    tags = {}
    id3_data = None
    try:
        with open(audio_path, "rb") as f:
            head = f.read(12)
            # Direct ID3v2 header (MP3)
            if len(head) >= 10 and head[:3] == b"ID3":
                f.seek(0)
                id3_data = f.read()
            # RIFF WAVE container with 'id3 ' or 'ID3 ' chunk (WAV)
            elif len(head) == 12 and head[:4] == b"RIFF" and head[8:12] == b"WAVE":
                while True:
                    chunk_hdr = f.read(8)
                    if len(chunk_hdr) < 8:
                        break
                    chunk_id = chunk_hdr[:4]
                    chunk_size = int.from_bytes(chunk_hdr[4:8], "little")
                    if chunk_id.lower() == b"id3 ":
                        id3_data = f.read(chunk_size)
                        break
                    # Advance to next chunk (padded to even byte boundary)
                    f.seek(chunk_size + (chunk_size % 2), os.SEEK_CUR)
    except Exception:
        return tags

    if not id3_data or len(id3_data) < 10 or id3_data[:3] != b"ID3":
        return tags

    # Parse synchsafe tag size
    version = id3_data[3]
    s0, s1, s2, s3 = id3_data[6], id3_data[7], id3_data[8], id3_data[9]
    tag_size = ((s0 & 0x7F) << 21) | ((s1 & 0x7F) << 14) | ((s2 & 0x7F) << 7) | (s3 & 0x7F)
    pos = 10
    end = min(len(id3_data), 10 + tag_size)

    frame_map = {
        b"TIT2": "title",
        b"TPE1": "artist",
        b"TDRC": "date",
        b"TYER": "date",
        b"TCON": "genre",
    }
    encodings = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}

    while pos + 10 <= end:
        frame_id = id3_data[pos : pos + 4]
        if frame_id == b"\x00\x00\x00\x00":
            break

        raw_sz = id3_data[pos + 4 : pos + 8]
        if version == 4:
            f_size = (
                ((raw_sz[0] & 0x7F) << 21)
                | ((raw_sz[1] & 0x7F) << 14)
                | ((raw_sz[2] & 0x7F) << 7)
                | (raw_sz[3] & 0x7F)
            )
        else:
            f_size = int.from_bytes(raw_sz, "big")

        pos += 10
        if f_size <= 0 or pos + f_size > end:
            break

        payload = id3_data[pos : pos + f_size]
        pos += f_size
        if len(payload) < 2:
            continue

        enc_byte = payload[0]
        enc = encodings.get(enc_byte, "utf-8")
        body = payload[1:]
        try:
            if frame_id in frame_map:
                val = body.decode(enc, errors="ignore").strip("\x00").strip()
                if val:
                    tags[frame_map[frame_id]] = val
            elif frame_id == b"TXXX":
                k_bytes, v_bytes = _split_id3_encoded_text(body, enc_byte)
                k_str = k_bytes.decode(enc, errors="ignore").strip("\x00").strip().lower()
                v_str = v_bytes.decode(enc, errors="ignore").strip("\x00").strip()
                if k_str and v_str:
                    tags[k_str] = v_str
            elif frame_id == b"APIC" and "thumbnail" not in tags:
                # APIC layout: [mime\x00][pic_type(1B)][desc\x00(\x00)][image_bytes]
                if b"\x00" in body:
                    mime_bytes, rest = body.split(b"\x00", 1)
                    mime_type = mime_bytes.decode("latin-1", errors="ignore").strip() or "image/jpeg"
                    if len(rest) > 2:
                        desc_and_img = rest[1:]
                        _, img_bytes = _split_id3_encoded_text(desc_and_img, enc_byte)
                        if img_bytes:
                            b64_str = base64.b64encode(img_bytes).decode("ascii")
                            tags["thumbnail"] = f"data:{mime_type};base64,{b64_str}"
        except Exception:
            continue

    return tags

def _parse_flac_picture_block(block: bytes) -> str:
    """
    Parse a binary FLAC PICTURE metadata block and return a base64 Data URI string.
    """
    try:
        if len(block) < 32:
            return ""
        offset = 4  # Skip picture type (4 bytes)
        mime_len = int.from_bytes(block[offset : offset + 4], "big")
        offset += 4
        if offset + mime_len + 4 > len(block):
            return ""
        mime_type = block[offset : offset + mime_len].decode("ascii", errors="ignore").strip() or "image/jpeg"
        offset += mime_len

        desc_len = int.from_bytes(block[offset : offset + 4], "big")
        offset += 4 + desc_len + 16  # Skip description + width, height, depth, colors (4*4 bytes)
        if offset + 4 > len(block):
            return ""
        data_len = int.from_bytes(block[offset : offset + 4], "big")
        offset += 4
        if data_len <= 0 or offset + data_len > len(block):
            return ""
        img_bytes = block[offset : offset + data_len]
        b64_str = base64.b64encode(img_bytes).decode("ascii")
        return f"data:{mime_type};base64,{b64_str}"
    except Exception:
        return ""

def _parse_vorbis_comment_bytes(vc_bytes: bytes) -> dict:
    """Parse raw Vorbis Comment block bytes into a lowercase key -> string dictionary."""
    tags = {}
    try:
        if len(vc_bytes) < 8:
            return tags
        vendor_len = int.from_bytes(vc_bytes[0:4], "little")
        pos = 4 + vendor_len
        if pos + 4 > len(vc_bytes):
            return tags
        num_comments = int.from_bytes(vc_bytes[pos : pos + 4], "little")
        pos += 4
        for _ in range(num_comments):
            if pos + 4 > len(vc_bytes):
                break
            c_len = int.from_bytes(vc_bytes[pos : pos + 4], "little")
            pos += 4
            if pos + c_len > len(vc_bytes):
                break
            entry = vc_bytes[pos : pos + c_len].decode("utf-8", errors="ignore")
            pos += c_len
            if "=" in entry:
                k, v = entry.split("=", 1)
                k_low = k.strip().lower()
                if k_low == "metadata_block_picture":
                    pic_uri = _parse_flac_picture_block(base64.b64decode(v.strip()))
                    if pic_uri:
                        tags["thumbnail"] = pic_uri
                elif k_low and v.strip():
                    tags[k_low] = v.strip()
    except Exception:
        pass
    return tags

def _read_ogg_packets(raw: bytes, max_packets: int = 4) -> list:
    """Reassemble logical OGG packets across OggS pages from raw header bytes."""
    packets = []
    current = bytearray()
    pos = 0
    n = len(raw)

    while pos + 27 <= n and len(packets) < max_packets:
        if raw[pos : pos + 4] != b"OggS":
            nxt = raw.find(b"OggS", pos + 1)
            if nxt == -1:
                break
            pos = nxt
            continue
        num_segs = raw[pos + 26]
        if pos + 27 + num_segs > n:
            break
        seg_table = raw[pos + 27 : pos + 27 + num_segs]
        data_pos = pos + 27 + num_segs
        page_data_len = sum(seg_table)
        if data_pos + page_data_len > n:
            break

        for seg_len in seg_table:
            current.extend(raw[data_pos : data_pos + seg_len])
            data_pos += seg_len
            if seg_len < 255:
                packets.append(bytes(current))
                current.clear()
                if len(packets) >= max_packets:
                    break
        pos = data_pos

    return packets

def _read_vorbis_flac_tags(audio_path: str) -> dict:
    """
    Directly extract Vorbis comments and cover art (as base64 Data URI)
    from native FLAC metadata blocks or OGG (Vorbis / Opus) comment headers.
    """
    tags = {}
    try:
        with open(audio_path, "rb") as f:
            head = f.read(4)
            # 1. Native FLAC metadata blocks (4 = VORBIS_COMMENT, 6 = PICTURE)
            if head == b"fLaC":
                while True:
                    hdr = f.read(4)
                    if len(hdr) < 4:
                        break
                    is_last = (hdr[0] & 0x80) != 0
                    block_type = hdr[0] & 0x7F
                    block_len = int.from_bytes(hdr[1:4], "big")
                    if block_type == 4:
                        vc_data = f.read(block_len)
                        tags.update(_parse_vorbis_comment_bytes(vc_data))
                    elif block_type == 6 and "thumbnail" not in tags:
                        block_data = f.read(block_len)
                        pic_uri = _parse_flac_picture_block(block_data)
                        if pic_uri:
                            tags["thumbnail"] = pic_uri
                    else:
                        f.seek(block_len, os.SEEK_CUR)
                    if is_last:
                        break
            # 2. OGG container (OpusTags or Vorbis \x03vorbis header packet, up to 256 KB)
            elif head == b"OggS":
                f.seek(0)
                raw = f.read(262144)
                for pkt in _read_ogg_packets(raw, max_packets=4):
                    if pkt.startswith(b"OpusTags"):
                        tags.update(_parse_vorbis_comment_bytes(pkt[8:]))
                        break
                    elif pkt.startswith(b"\x03vorbis"):
                        tags.update(_parse_vorbis_comment_bytes(pkt[7:]))
                        break
    except Exception:
        pass
    return tags

def _extract_audio_metadata_json(audio_path: str) -> str:
    """
    Extract standard and custom tags (including embedded thumbnail as Data URI)
    from an audio file and return a standardized JSON string.
    """
    raw_tags = {}

    # 1. Read standard tags via soundfile (FLAC, OGG, WAV LIST/INFO)
    try:
        with sf.SoundFile(audio_path) as f:
            sf_dict = f.copy_metadata()
            if sf_dict:
                raw_tags.update(sf_dict)
    except Exception:
        pass

    # 2. Read ID3v2 tags and APIC cover directly from WAV ('id3 ' chunk) or MP3
    id3_tags = _read_id3v2_tags(audio_path)
    for k, v in id3_tags.items():
        if k not in raw_tags or not str(raw_tags[k]).strip():
            raw_tags[k] = v

    # 3. Read FLAC/OGG Vorbis comments & PICTURE blocks directly
    vf_tags = _read_vorbis_flac_tags(audio_path)
    for k, v in vf_tags.items():
        if k not in raw_tags or not str(raw_tags[k]).strip():
            raw_tags[k] = v

    # 4. Fallback with ffprobe if no tags were extracted
    if not raw_tags:
        raw_tags.update(_probe_ffmpeg_tags(audio_path))

    if not raw_tags:
        return ""

    # Normalize tag keys back to ADN schema (title, author, date, country, style, thumbnail + custom keys)
    reverse_aliases = {
        "title": "title",
        "artist": "author",
        "author": "author",
        "date": "date",
        "year": "date",
        "country": "country",
        "genre": "style",
        "style": "style",
        "thumbnail": "thumbnail",
    }
    ignored_technical_tags = {
        "encoder", "encoded_by", "comment", "description",
        "major_brand", "minor_version", "compatible_brands",
        "prompt", "workflow", "metadata_block_picture",
    }

    metadata = {}
    for k, v in raw_tags.items():
        if v is None or str(v).strip() == "":
            continue
        norm_k = str(k).strip().lower()
        if norm_k in ignored_technical_tags:
            continue
        target_k = reverse_aliases.get(norm_k, norm_k)
        if target_k not in metadata:
            metadata[target_k] = str(v).strip()

    if not metadata:
        return ""

    return json.dumps(metadata, ensure_ascii=False)

def _build_flac_picture_block(data_uri: str) -> bytes:
    """Build a binary FLAC PICTURE metadata block (type 3: Cover Front) from a Data URI."""
    mime_type, img_bytes = _parse_data_uri(data_uri)
    if not img_bytes:
        return b""
    width, height, depth = _get_image_dimensions(img_bytes)
    mime_bytes = mime_type.encode("ascii", errors="ignore")
    return (
        struct.pack(">I", 3)
        + struct.pack(">I", len(mime_bytes))
        + mime_bytes
        + struct.pack(">I", 0)  # Description length = 0
        + struct.pack(">IIII", width, height, depth, 0)
        + struct.pack(">I", len(img_bytes))
        + img_bytes
    )

def _inject_flac_picture_block(flac_path: str, tags: dict):
    """Inject a native FLAC PICTURE metadata block (type 6) into a FLAC file if 'thumbnail' is present."""
    thumb_uri = tags.get("thumbnail") if tags else None
    if not thumb_uri:
        return
    pic_block = _build_flac_picture_block(thumb_uri)
    if not pic_block:
        return

    with open(flac_path, "rb") as f:
        data = f.read()

    if len(data) < 8 or data[:4] != b"fLaC":
        return

    # Walk existing metadata blocks to clear the 'is_last' bit on the current last block
    pos = 4
    blocks = bytearray()
    while pos + 4 <= len(data):
        hdr = data[pos : pos + 4]
        is_last = (hdr[0] & 0x80) != 0
        b_type = hdr[0] & 0x7F
        b_len = int.from_bytes(hdr[1:4], "big")
        if pos + 4 + b_len > len(data):
            return
        b_body = data[pos + 4 : pos + 4 + b_len]
        pos += 4 + b_len
        # Skip existing PICTURE blocks (type 6) to replace cleanly
        if b_type != 6:
            blocks += bytes([b_type]) + b_len.to_bytes(3, "big") + b_body
        if is_last:
            break

    # Append new PICTURE block marked as last metadata block (0x80 | 6)
    blocks += bytes([0x80 | 6]) + len(pic_block).to_bytes(3, "big") + pic_block

    with open(flac_path, "wb") as f:
        f.write(b"fLaC" + bytes(blocks) + data[pos:])

def _build_id3v2_bytes(tags):
    """Serialize a dictionary of tags into an ID3v2.3 binary payload (UTF-8 TXXX, standard & APIC frames)."""
    std_frames = {"title": b"TIT2", "artist": b"TPE1", "date": b"TDRC", "genre": b"TCON"}
    frames_data = bytearray()

    for k, v in tags.items():
        if v is None or str(v) == "":
            continue
        clean_k = str(k).strip().lower()

        if clean_k == "thumbnail":
            mime_type, img_bytes = _parse_data_uri(str(v))
            if img_bytes:
                # APIC: [enc=0x00][mime\x00][pic_type=0x03][desc=\x00][img_bytes]
                payload = b"\x00" + mime_type.encode("latin-1", errors="ignore") + b"\x00\x03\x00" + img_bytes
                frames_data += b"APIC" + len(payload).to_bytes(4, "big") + b"\x00\x00" + payload
            continue

        val_bytes = str(v).encode("utf-8")

        if clean_k in std_frames:
            # Encoding 0x03 (UTF-8) + text bytes
            payload = b"\x03" + val_bytes
            frame_id = std_frames[clean_k]
        else:
            # User-defined TXXX frame: Encoding 0x03 + key + \x00 + value
            payload = b"\x03" + clean_k.encode("utf-8") + b"\x00" + val_bytes
            frame_id = b"TXXX"

        frames_data += frame_id + len(payload).to_bytes(4, "big") + b"\x00\x00" + payload

    # Synchsafe 28-bit size encoding for ID3v2 header
    size = len(frames_data)
    synchsafe = bytes([
        (size >> 21) & 0x7F,
        (size >> 14) & 0x7F,
        (size >> 7) & 0x7F,
        size & 0x7F,
    ])
    return b"ID3\x03\x00\x00" + synchsafe + bytes(frames_data)

def _inject_wav_id3_chunk(wav_path, tags):
    """Append a standard RIFF 'id3 ' chunk containing ID3v2.3 metadata and ComfyUI workflow to a WAV file."""
    if not tags:
        return
    id3_bytes = _build_id3v2_bytes(tags)
    chunk_size = len(id3_bytes)
    pad = b"\x00" if (chunk_size % 2 == 1) else b""

    with open(wav_path, "r+b") as f:
        header = f.read(12)
        if len(header) < 12 or header[:4] not in (b"RIFF", b"RF64") or header[8:12] != b"WAVE":
            return
        f.seek(0, os.SEEK_END)
        f.write(b"id3 " + chunk_size.to_bytes(4, "little") + id3_bytes + pad)
        if header[:4] == b"RIFF":
            total_size = f.tell() - 8
            f.seek(4)
            f.write(total_size.to_bytes(4, "little"))
        
def _inject_mp3_id3v2(mp3_path, tags):
    """Prepend (or replace) an ID3v2.3 header containing standard, TXXX, and APIC tags on an MP3 file."""
    if not tags:
        return
    id3_bytes = _build_id3v2_bytes(tags)
    with open(mp3_path, "rb") as f:
        audio_data = f.read()

    # Strip any existing ID3v2 tag at the start of the MP3 file before prepending ours
    if len(audio_data) >= 10 and audio_data[:3] == b"ID3":
        s0, s1, s2, s3 = audio_data[6], audio_data[7], audio_data[8], audio_data[9]
        existing_size = ((s0 & 0x7F) << 21) | ((s1 & 0x7F) << 14) | ((s2 & 0x7F) << 7) | (s3 & 0x7F)
        audio_data = audio_data[10 + existing_size :]

    with open(mp3_path, "wb") as f:
        f.write(id3_bytes + audio_data)
