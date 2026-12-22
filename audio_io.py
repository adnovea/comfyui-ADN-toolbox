"""
================================================================================
Module Name   : Audio Loader and Saver (ADN)
Author        : ADN
Version       : 1.0.0
Date          : December 2026
Environment   : ComfyUI (Custom Nodes)
Dependencies  : os, re, json, shutil, random, tempfile, subprocess, datetime,
                torch, numpy, soundfile, torchaudio, aiohttp, folder_paths,
                server, comfy.cli_args

Description :
    Set of Input/Output (I/O) nodes for ComfyUI allowing single audio loading
    and unified saving of audio files (WAV, FLAC, OGG, MP3) from/to subfolders
    within ComfyUI/input and ComfyUI/output, including dry-run preview mode
    with inline UI audio player, ComfyUI workflow embedding, and standard
    audio tags / custom JSON metadata handling.

Included Nodes :
    - Audio Loader (ADN) : Single audio loader with subfolder selection,
      duration/sample rate outputs, and embedded metadata extraction.
    - Audio Saver (ADN) : Unified audio saver supporting WAV, FLAC, OGG, and
      MP3 (via soundfile/torchaudio with automatic FFmpeg fallback), inline UI
      audio preview, dry-run toggle, workflow embedding, and metadata tags.
================================================================================
"""

import io                       # In-memory byte buffers for PyAV audio container encoding
import os                       # File path operations and directory scanning
import re                       # Regular expressions for date formatting and tag parsing
import base64                   # Base64 encoding for OGG METADATA_BLOCK_PICTURE tags
import shutil                   # Locating external executables such as ffmpeg/ffprobe
import random                   # Random ID generation for temporary dry-run preview files
import tempfile                 # Temporary WAV staging when transcoding via FFmpeg
import subprocess               # Invoking FFmpeg/FFprobe for MP3 encoding and tag reading

import av                       # Native PyAV audio encoding and container muxing (OGG/Vorbis)
import torch                    # PyTorch tensor creation for ComfyUI AUDIO outputs
import numpy as np              # Audio waveform array normalization and float32 conversions
import soundfile as sf          # Reading and writing WAV and FLAC audio files
import torchaudio               # Fallback audio loading and resampling utilities
from aiohttp import web         # HTTP JSON responses for custom ComfyUI API routes

import folder_paths             # ComfyUI directory resolution (input, output, temp)
from server import PromptServer # Registering custom API routes
from comfy.cli_args import args # Accessing ComfyUI startup flags (e.g., --disable-metadata)

from .audio_md import (
    _build_audio_tags,
    _extract_audio_metadata_json,
    _build_flac_picture_block,
    _inject_flac_picture_block,
    _inject_wav_id3_chunk,
    _inject_mp3_id3v2,
)


# ==============================================================================
# API ROUTE FOR DYNAMIC SUBFOLDER AUDIO FILE LISTING
# ==============================================================================
@PromptServer.instance.routes.get("/adn/list_audio")
async def adn_list_audio(request):
    """Return sorted audio filenames for a requested subfolder (input, output, or temp)."""
    folder_spec = request.rel_url.query.get("folder", "input")
    try:
        root_type, ui_subfolder, target_dir = _resolve_target_dir(folder_spec)
        files = []
        if os.path.isdir(target_dir):
            for f in sorted(os.listdir(target_dir)):
                if os.path.isfile(os.path.join(target_dir, f)) and f.lower().endswith(Audio_Loader_Node.SUPPORTED_EXT):
                    files.append(f)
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
def list_all_target_folders(default_folder="input/"):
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
    elif "input" in all_folders:
        all_folders.remove("input")
        all_folders.insert(0, "input")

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

    folders = sorted(list(set(folders)))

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
# AUDIO DECODING & ENCODING BACKEND HELPERS (SOUNDFILE / TORCHAUDIO / FFMPEG)
# ==============================================================================
def _load_audio_waveform(audio_path):
    """Load an audio file into a ComfyUI-compatible tensor [1, C, T] and integer sample_rate."""
    # Primary backend: soundfile (fast, accurate float32 decoding for WAV, FLAC, OGG, MP3)
    try:
        data, sample_rate = sf.read(audio_path, dtype="float32", always_2d=True)
        # Transpose from [T, C] to [1, C, T]
        waveform = torch.from_numpy(data.T).unsqueeze(0)
        return waveform, int(sample_rate)
    except Exception:
        pass

    # Secondary backend: torchaudio
    try:
        waveform, sample_rate = torchaudio.load(audio_path)
        if waveform.ndim == 2:
            waveform = waveform.unsqueeze(0)
        return waveform.to(torch.float32), int(sample_rate)
    except Exception:
        pass

    # Tertiary backend: FFmpeg subprocess decoding to temporary 32-bit float WAV
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError(f"Unable to decode '{audio_path}': neither soundfile, torchaudio, nor ffmpeg succeeded.")

    tmp_wav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    tmp_wav.close()
    try:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-v", "error",
            "-i", audio_path,
            "-f", "wav",
            "-acodec", "pcm_f32le",
            tmp_wav.name,
        ]
        subprocess.run(cmd, check=True)
        data, sample_rate = sf.read(tmp_wav.name, dtype="float32", always_2d=True)
        waveform = torch.from_numpy(data.T).unsqueeze(0)
        return waveform, int(sample_rate)
    finally:
        if os.path.exists(tmp_wav.name):
            os.remove(tmp_wav.name)

def _write_audio_file(waveform_2d, sample_rate, out_path, file_type, compression_quality, tags):
    """Encode and write a 2D waveform tensor [C, T] to WAV, FLAC, OGG, or MP3 with metadata tags."""
    # Ensure CPU float32 numpy array shaped [T, C]
    audio_np = np.clip(waveform_2d.detach().cpu().numpy().T, -1.0, 1.0).astype(np.float32)

    # Map quality slider (1..10) to normalized 0.0..1.0 scale for OGG/MP3
    norm_quality = max(0.0, min(1.0, (compression_quality - 1) / 9.0))
    mp3_bitrate_kbps = 64 + int(round(norm_quality * (320 - 64)))  # 64 kbps to 320 kbps
    sf_native_keys = {"title", "artist", "date", "genre", "comment", "album", "copyright", "software"}

    # 1. Direct writing for WAV (soundfile + ID3v2 chunk)
    if file_type == "wav":
        with sf.SoundFile(
            out_path,
            mode="w",
            samplerate=sample_rate,
            channels=audio_np.shape[1],
            format="WAV",
            subtype="PCM_16",
        ) as f:
            for tag_key, tag_val in tags.items():
                if tag_key != "thumbnail" and hasattr(f, tag_key):
                    try:
                        setattr(f, tag_key, str(tag_val))
                    except Exception:
                        pass
            f.write(audio_np)

        _inject_wav_id3_chunk(out_path, tags)
        return

    # 2. FLAC (native PyAV)
    if file_type == "flac":
        wav_tensor = waveform_2d.detach().cpu().to(torch.float32).clamp(-1.0, 1.0)
        layout = "mono" if wav_tensor.shape[0] == 1 else "stereo"

        output_buffer = io.BytesIO()
        output_container = av.open(output_buffer, mode="w", format="flac")

        for k, v in tags.items():
            if v is not None and str(v) != "":
                output_container.metadata[str(k)] = str(v)

        out_stream = output_container.add_stream("flac", rate=sample_rate)

        frame = av.AudioFrame.from_ndarray(
            wav_tensor.movedim(0, 1).reshape(1, -1).contiguous().numpy(),
            format="flt",
            layout=layout,
        )
        frame.sample_rate = sample_rate
        frame.pts = 0

        output_container.mux(out_stream.encode(frame))
        output_container.mux(out_stream.encode(None))
        output_container.close()

        with open(out_path, "wb") as f:
            f.write(output_buffer.getbuffer())

        _inject_flac_picture_block(out_path, tags)
        return

    # 3. OGG encoding via PyAV (libopus with fallback to native vorbis)
    if file_type == "ogg":
        wav_tensor = waveform_2d.detach().cpu().to(torch.float32).clamp(-1.0, 1.0)
        num_channels = wav_tensor.shape[0]
        layout = "mono" if num_channels == 1 else "stereo"
        ogg_bitrate = 64000 + int(round(norm_quality * (320000 - 64000)))  # 64 kbps to 320 kbps

        opus_valid_rates = (8000, 12000, 16000, 24000, 48000)
        target_sr = sample_rate
        codec_name = "libopus"

        try:
            av.codec.Codec(codec_name, "w")
            if target_sr not in opus_valid_rates:
                wav_tensor = torchaudio.functional.resample(wav_tensor, target_sr, 48000)
                target_sr = 48000
        except Exception:
            codec_name = "vorbis"

        output_buffer = io.BytesIO()
        with av.open(output_buffer, mode="w", format="ogg") as output_container:
            for k, v in tags.items():
                if str(k).lower() == "thumbnail":
                    pic_block = _build_flac_picture_block(str(v))
                    if pic_block:
                        output_container.metadata["METADATA_BLOCK_PICTURE"] = base64.b64encode(pic_block).decode("ascii")
                    continue
                if v is not None and str(v) != "":
                    output_container.metadata[str(k)] = str(v)

            out_stream = output_container.add_stream(codec_name, rate=target_sr, layout=layout)
            out_stream.bit_rate = ogg_bitrate
            if codec_name == "vorbis":
                out_stream.options = {"strict": "-2"}

            frame = av.AudioFrame.from_ndarray(
                wav_tensor.movedim(0, 1).reshape(1, -1).contiguous().numpy(),
                format="flt",
                layout=layout,
            )
            frame.sample_rate = target_sr
            frame.pts = 0

            for packet in out_stream.encode(frame):
                output_container.mux(packet)
            for packet in out_stream.encode(None):
                output_container.mux(packet)

        with open(out_path, "wb") as f:
            f.write(output_buffer.getvalue())

        return

    # 4. MP3 encoding: try soundfile + pure-Python ID3v2 injection, fallback to FFmpeg
    if file_type == "mp3":
        try:
            with sf.SoundFile(
                out_path,
                mode="w",
                samplerate=sample_rate,
                channels=audio_np.shape[1],
                format="MP3",
                subtype="MPEG_LAYER_III",
                compression_level=norm_quality,
            ) as f:
                f.write(audio_np)

            _inject_mp3_id3v2(out_path, tags)
            return
        except Exception:
            pass

        # FFmpeg fallback for MP3 encoding with full ID3v2 metadata tags
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError(
                "MP3 export failed: libsndfile lacks MP3 support and 'ffmpeg' was not found in system PATH."
            )

        tmp_wav = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        tmp_wav.close()
        try:
            sf.write(tmp_wav.name, audio_np, sample_rate, format="WAV", subtype="PCM_24")
            cmd = [
                ffmpeg_bin,
                "-y",
                "-v", "error",
                "-i", tmp_wav.name,
                "-codec:a", "libmp3lame",
                "-b:a", f"{mp3_bitrate_kbps}k",
                "-id3v2_version", "3",
            ]
            cmd = [ffmpeg_bin, "-y", "-v", "error", "-i", file_path, "-c", "copy"]
            for k, v in tags.items():
                if str(k).lower() != "thumbnail":
                    cmd.extend(["-metadata", f"{k}={v}"])
            cmd.append(tmp_out.name)
            subprocess.run(cmd, check=True)
        finally:
            if os.path.exists(tmp_wav.name):
                os.remove(tmp_wav.name)


def _remux_tags_with_ffmpeg(file_path, tags):
    """Losslessly copy audio stream while writing arbitrary metadata tags via FFmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return
    _, ext = os.path.splitext(file_path)
    tmp_out = tempfile.NamedTemporaryFile(suffix=ext, delete=False)
    tmp_out.close()
    try:
        cmd = [ffmpeg_bin, "-y", "-v", "error", "-i", file_path, "-c", "copy"]
        for k, v in tags.items():
            cmd.extend(["-metadata", f"{k}={v}"])
        cmd.append(tmp_out.name)
        subprocess.run(cmd, check=True)
        shutil.move(tmp_out.name, file_path)
    except Exception as e:
        print(f"[Audio_Saver_Node] FFmpeg tag remux warning: {e}")
        if os.path.exists(tmp_out.name):
            os.remove(tmp_out.name)

# ==============================================================================
# SINGLE AUDIO LOADER NODE CLASS
# ==============================================================================
class Audio_Loader_Node:

    """Node for loading a single audio file from ComfyUI/input, output, or temp subfolders."""

    DESCRIPTION = "Loads a single audio file (WAV, FLAC, OGG, MP3) from ComfyUI input, output, or temp subfolders along with its filename, duration, sample rate, and embedded metadata."

    DEFAULT_SUBFOLDER = "input/"
    SUPPORTED_EXT = (".wav", ".flac", ".ogg", ".mp3")

    @classmethod
    def _resolve_audio_path(cls, sub_folder, audio_file):
        """Resolve full audio path from sub_folder and audio_file (supporting annotated ComfyUI uploads)."""
        _, _, target_dir = _resolve_target_dir(sub_folder)
        candidate_in_folder = os.path.normpath(os.path.join(target_dir, audio_file))
        if candidate_in_folder.startswith(target_dir) and os.path.isfile(candidate_in_folder):
            return candidate_in_folder

        # Fallback if audio_file includes an upload annotation [input]/[output]/[temp]
        if folder_paths.exists_annotated_filepath(audio_file):
            return folder_paths.get_annotated_filepath(audio_file)

        return candidate_in_folder

    @classmethod
    def INPUT_TYPES(cls):
        in_folders = list_all_target_folders(cls.DEFAULT_SUBFOLDER)
        files = []

        for folder_spec in in_folders:
            _, _, target_dir = _resolve_target_dir(folder_spec)
            if os.path.isdir(target_dir):
                for f in sorted(os.listdir(target_dir)):
                    if os.path.isfile(os.path.join(target_dir, f)) and f.lower().endswith(cls.SUPPORTED_EXT):
                        files.append(f)

        files = sorted(list(set(files)))
        if not files:
            files = ["no_audio.wav"]

        return {
            "required": {
                "sub_folder": (in_folders,),
                "audio_file": (files, {"audio_upload": True}),
            }
        }

    RETURN_TYPES = ("AUDIO", "STRING", "STRING", "FLOAT", "INT")
    RETURN_NAMES = ("audio", "metadata_json", "file_name", "duration_sec", "sample_rate")
    FUNCTION = "load_selected_audio"
    CATEGORY = "ADN/Audio io"

    def load_selected_audio(self, sub_folder, audio_file):
        audio_path = self._resolve_audio_path(sub_folder, audio_file)
        if not os.path.isfile(audio_path):
            raise FileNotFoundError(f"Audio file not found: {audio_path}")

        waveform, sample_rate = _load_audio_waveform(audio_path)
        metadata_json = _extract_audio_metadata_json(audio_path)

        num_samples = waveform.shape[-1]
        duration_sec = round(float(num_samples) / float(sample_rate), 3) if sample_rate > 0 else 0.0

        audio_dict = {
            "waveform": waveform,
            "sample_rate": sample_rate,
        }
        return (audio_dict, metadata_json, os.path.basename(audio_file), duration_sec, sample_rate)


# ==============================================================================
# UNIFIED AUDIO SAVER NODE CLASS (MULTI-FORMAT, UI PREVIEW & METADATA)
# ==============================================================================
class Audio_Saver_Node:

    """Unified node for saving audio (WAV, FLAC, OGG, MP3) with inline UI player, dry-run mode, workflow, and metadata."""

    DESCRIPTION = "Saves audio in WAV, FLAC, OGG, or MP3 format with inline UI audio preview, dry-run mode, workflow embedding, and custom JSON metadata."

    @classmethod
    def INPUT_TYPES(cls):
        out_folders = list_all_target_folders("output/")
        return {
            "required": {
                "audio": ("AUDIO",),
                "file_name": ("STRING", {"default": "audio", "multiline": False}),
                "output_subfolder": (out_folders,),
                "file_prefix": ("STRING", {"default": "", "multiline": False}),
                "file_type": (["wav", "flac", "ogg", "mp3"], {"default": "flac"}),
                "compression_quality": ("INT", {"default": 8, "min": 1, "max": 10, "step": 1}),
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
    FUNCTION = "save_audio"
    OUTPUT_NODE = True
    CATEGORY = "ADN/Audio io"

    def save_audio(
        self,
        audio,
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
            stem = "audio"

        ext_map = {"wav": ".wav", "flac": ".flac", "ogg": ".ogg", "mp3": ".mp3"}
        base_ext = ext_map.get(file_type, ".flac")
        base_root = f"{file_prefix}{stem}"

        waveform = audio["waveform"]
        sample_rate = int(audio["sample_rate"])

        # Normalize tensor dimensions to [B, C, T]
        if waveform.ndim == 1:
            waveform = waveform.unsqueeze(0).unsqueeze(0)
        elif waveform.ndim == 2:
            waveform = waveform.unsqueeze(0)

        batch_size = waveform.shape[0]
        ui_audio = []
        first_stem = base_root if batch_size == 1 else f"{base_root}_0"
        final_out_path = os.path.join(out_dir, f"{first_stem}{base_ext}")

        if enable_save:
            os.makedirs(out_dir, exist_ok=True)

            print("[ADN DEBUG]", save_workflow, args.disable_metadata, prompt is None, type(extra_pnginfo), list(extra_pnginfo.keys()) if isinstance(extra_pnginfo, dict) else extra_pnginfo)
            tags = _build_audio_tags(metadata_json, save_workflow, prompt, extra_pnginfo)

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

                _write_audio_file(
                    waveform[idx],
                    sample_rate,
                    current_path,
                    file_type,
                    compression_quality,
                    tags,
                )
                ui_audio.append({
                    "filename": current_filename,
                    "subfolder": ui_subfolder,
                    "type": root_type,
                })
        else:
            # Dry-run mode: save temporary FLAC files in ComfyUI/temp with workflow ALWAYS embedded
            temp_dir = folder_paths.get_temp_directory()
            os.makedirs(temp_dir, exist_ok=True)
            rand_id = random.randint(100000, 999999)

            temp_tags = _build_audio_tags(None, True, prompt, extra_pnginfo)

            # Compute the target path that would be used if saving were active
            counter = 1
            while os.path.exists(final_out_path):
                final_out_path = os.path.join(out_dir, f"{first_stem}_[{counter}]{base_ext}")
                counter += 1

            for idx in range(batch_size):
                temp_filename = f"adn_preview_{rand_id}_{idx}.flac"
                temp_path = os.path.join(temp_dir, temp_filename)
                _write_audio_file(
                    waveform[idx],
                    sample_rate,
                    temp_path,
                    "flac",
                    8,
                    temp_tags,
                )
                ui_audio.append({
                    "filename": temp_filename,
                    "subfolder": "",
                    "type": "temp",
                })

            final_out_path = f"[NOT SAVED] {final_out_path}"

        return {
            "ui": {"audio": ui_audio},
            "result": (final_out_path,),
        }


# ==============================================================================
# COMFYUI NODE REGISTRATION MAPPINGS
# ==============================================================================
NODE_CLASS_MAPPINGS = {
    "ADN_Audio_Loader_Node": Audio_Loader_Node,
    "ADN_Audio_Saver_Node": Audio_Saver_Node,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "ADN_Audio_Loader_Node": "Audio Loader (ADN)",
    "ADN_Audio_Saver_Node": "Audio Saver (ADN)",
}
