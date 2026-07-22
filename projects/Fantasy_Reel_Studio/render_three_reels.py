#!/usr/bin/env python3
"""Queue and monitor Fantasy Reel Studio stages through ComfyUI's local HTTP API.

This file intentionally uses only the Python standard library.  It builds API-format
graphs for the exact models and custom nodes installed with Fantasy Reel Studio.
Nothing is queued until a stage subcommand is supplied without ``--dry-run``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping, Sequence


SCRIPT_PATH = Path(__file__).resolve()
COMFY_ROOT = SCRIPT_PATH.parents[2]
INPUT_DIR = COMFY_ROOT / "input"
OUTPUT_DIR = COMFY_ROOT / "output"
TEMP_DIR = COMFY_ROOT / "temp"
FONT_DIR = COMFY_ROOT / "custom_nodes" / "ComfyUI-FantasyReelStudio" / "fonts"

UINT64_MAX = 18_446_744_073_709_551_615
DEFAULT_SERVER = "http://127.0.0.1:8188"
DEFAULT_CANONICAL = "Fantasy_Reel_Studio/Quality_Qwen2512_Canonical.png"

QWEN_EDIT_NEGATIVE = (
    "text, typography, letters, numbers, captions, signs, logos, watermarks, borders, UI, "
    "split screen, collage, changed identity, changed age, changed facial structure, changed "
    "hairstyle, changed wardrobe, duplicate person, extra limbs, deformed hands, distorted face, "
    "unstable architecture, inconsistent perspective, fisheye distortion, camera shake, flat "
    "lighting, muddy shadows, clipped highlights, low detail, blur, noise, oversharpening"
)

MODEL_PATHS = {
    "qwen_edit_unet": Path("models/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors"),
    "qwen_image_clip": Path("models/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors"),
    "qwen_image_vae": Path("models/vae/qwen_image_vae.safetensors"),
    "flux_unet": Path("models/diffusion_models/flux-2-klein-4b.safetensors"),
    "flux_clip": Path("models/text_encoders/qwen_3_4b.safetensors"),
    "flux_vae": Path("models/vae/flux2-vae.safetensors"),
    "ace_unet": Path("models/diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors"),
    "ace_clip_small": Path("models/text_encoders/qwen_0.6b_ace15.safetensors"),
    "ace_clip_large": Path("models/text_encoders/qwen_4b_ace15.safetensors"),
    "ace_vae": Path("models/vae/ace_1.5_vae.safetensors"),
}

FONT_CHOICES = (
    "ArchivoBlack-Regular.ttf",
    "CinzelDecorative-Bold.ttf",
    "GrenzeGotisch-wght.ttf",
    "MedievalSharp-Regular.ttf",
    "NotoSerifTC-wght.ttf",
    "PirataOne-Regular.ttf",
    "PressStart2P-Regular.ttf",
    "UnifrakturCook-Bold.ttf",
)

STORAGE_ROOTS = {
    "input": INPUT_DIR,
    "output": OUTPUT_DIR,
    "temp": TEMP_DIR,
}


class PipelineError(RuntimeError):
    """An expected validation, API, or execution failure."""


@dataclass(frozen=True)
class StageJob:
    stage: str
    graph: dict[str, dict[str, Any]]
    expected_suffixes: tuple[str, ...]
    summary: tuple[str, ...]


class GraphBuilder:
    """Small helper for constructing ComfyUI API-format prompt graphs."""

    def __init__(self) -> None:
        self.graph: dict[str, dict[str, Any]] = {}
        self._next_id = 1

    def add(self, class_type: str, inputs: Mapping[str, Any], title: str | None = None) -> str:
        node_id = str(self._next_id)
        self._next_id += 1
        node: dict[str, Any] = {"class_type": class_type, "inputs": dict(inputs)}
        if title:
            node["_meta"] = {"title": title}
        self.graph[node_id] = node
        return node_id

    @staticmethod
    def link(node_id: str, output_index: int = 0) -> list[Any]:
        return [node_id, output_index]


def log(message: str) -> None:
    print(message, flush=True)


def format_bytes(byte_count: int | float | None) -> str:
    if byte_count is None:
        return "unknown"
    value = float(byte_count)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024.0 or unit == "TiB":
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TiB"


def seed_value(raw: str) -> int:
    try:
        value = int(raw, 0)
    except ValueError as error:
        raise argparse.ArgumentTypeError("seed must be a decimal or 0x-prefixed integer") from error
    if not 0 <= value <= UINT64_MAX:
        raise argparse.ArgumentTypeError(f"seed must be between 0 and {UINT64_MAX}")
    return value


def positive_float(raw: str) -> float:
    try:
        value = float(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError("value must be a number") from error
    if not value > 0.0:
        raise argparse.ArgumentTypeError("value must be greater than zero")
    return value


def nonnegative_float(raw: str) -> float:
    try:
        value = float(raw)
    except ValueError as error:
        raise argparse.ArgumentTypeError("value must be a number") from error
    if value < 0.0:
        raise argparse.ArgumentTypeError("value must be zero or greater")
    return value


def require_nonempty(value: str, label: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise PipelineError(f"{label} must not be empty")
    return cleaned


def read_text_argument(inline: str | None, filename: str | None, label: str) -> str:
    if inline is not None and filename is not None:
        raise PipelineError(f"use only --{label} or --{label}-file, not both")
    if filename is not None:
        path = Path(filename).expanduser().resolve()
        if not path.is_file():
            raise PipelineError(f"{label} file does not exist: {path}")
        try:
            value = path.read_text(encoding="utf-8")
        except UnicodeError as error:
            raise PipelineError(f"{label} file must be UTF-8: {path}") from error
    else:
        value = inline or ""
    return require_nonempty(value, label)


def read_json_argument(raw: str, label: str) -> Any:
    source = raw.strip()
    if source.startswith("@"):
        path = Path(source[1:]).expanduser().resolve()
        if not path.is_file():
            raise PipelineError(f"{label} JSON file does not exist: {path}")
        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeError as error:
            raise PipelineError(f"{label} JSON file must be UTF-8: {path}") from error
    try:
        return json.loads(source)
    except json.JSONDecodeError as error:
        raise PipelineError(
            f"invalid {label} JSON at line {error.lineno}, column {error.colno}: {error.msg}"
        ) from error


def parse_titles(raw: str, expected_count: int) -> list[str]:
    value = read_json_argument(raw, "titles")
    if isinstance(value, dict) and isinstance(value.get("cards"), list):
        value = [
            card.get("overlay_text") or card.get("choice_name") or ""
            for card in value["cards"]
            if isinstance(card, dict)
        ]
    elif isinstance(value, dict) and isinstance(value.get("titles"), list):
        value = value["titles"]
    elif isinstance(value, dict) and isinstance(value.get("titles_json"), list):
        value = value["titles_json"]
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise PipelineError("titles must be a JSON array of strings or a storyboard object with cards")
    if len(value) != expected_count:
        raise PipelineError(
            f"titles count ({len(value)}) must match image count ({expected_count})"
        )
    return value


def parse_captions(raw: str, maximum_duration: float | None) -> list[dict[str, Any]]:
    value = read_json_argument(raw, "captions")
    if isinstance(value, dict) and isinstance(value.get("captions"), list):
        value = value["captions"]
    elif isinstance(value, dict) and isinstance(value.get("shots"), list):
        converted_shots = []
        for index, shot in enumerate(value["shots"], start=1):
            if not isinstance(shot, dict):
                raise PipelineError(f"storyboard shot {index} must be an object")
            overlay = shot.get("overlay")
            if not isinstance(overlay, dict) or not overlay.get("enabled", False):
                continue
            placement = str(overlay.get("placement", "upper safe third")).lower()
            if "lower" in placement or "bottom" in placement:
                anchor, y_percent = "bottom", 83.0
            elif "center" in placement and "upper" not in placement:
                anchor, y_percent = "center", 50.0
            else:
                anchor, y_percent = "top", 14.5
            converted_shots.append(
                {
                    "text": overlay.get("text"),
                    "start_seconds": overlay.get("in_seconds"),
                    "end_seconds": overlay.get("out_seconds"),
                    "anchor": overlay.get("anchor", anchor),
                    "y_percent": overlay.get("y_percent", y_percent),
                }
            )
        value = converted_shots
    elif isinstance(value, dict) and isinstance(value.get("cards"), list):
        editor = value.get("editor") if isinstance(value.get("editor"), dict) else {}
        default_anchor = editor.get("caption_anchor", "top")
        default_y = editor.get("caption_y_percent", 14.0)
        timeline = 0.0
        converted = []
        for index, card in enumerate(value["cards"], start=1):
            if not isinstance(card, dict):
                raise PipelineError(f"storyboard card {index} must be an object")
            duration = card.get("duration_seconds")
            if not isinstance(duration, (int, float)) or duration <= 0:
                raise PipelineError(f"storyboard card {index} needs a positive duration_seconds")
            text = card.get("overlay_text") or card.get("choice_name") or ""
            if not isinstance(text, str):
                raise PipelineError(f"storyboard card {index} caption must be a string")
            if text.strip():
                converted.append(
                    {
                        "text": text.strip(),
                        "start_seconds": timeline,
                        "end_seconds": timeline + float(duration),
                        "anchor": default_anchor,
                        "y_percent": default_y,
                    }
                )
            timeline += float(duration)
        value = converted
    if not isinstance(value, list):
        raise PipelineError(
            "captions must be a JSON array or a storyboard object with cards/shots"
        )

    captions: list[dict[str, Any]] = []
    for index, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            raise PipelineError(f"caption {index} must be an object")
        text = item.get("text")
        start = item.get("start_seconds")
        end = item.get("end_seconds")
        anchor = item.get("anchor", "top")
        y_percent = item.get("y_percent", 14.0)
        if not isinstance(text, str) or not text.strip():
            raise PipelineError(f"caption {index} text must be a non-empty string")
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            raise PipelineError(f"caption {index} needs numeric start_seconds and end_seconds")
        if start < 0 or end <= start:
            raise PipelineError(f"caption {index} must satisfy 0 <= start_seconds < end_seconds")
        if anchor not in ("top", "center", "bottom"):
            raise PipelineError(f"caption {index} anchor must be top, center, or bottom")
        if not isinstance(y_percent, (int, float)) or not 0 <= y_percent <= 100:
            raise PipelineError(f"caption {index} y_percent must be between 0 and 100")
        if maximum_duration is not None and end > maximum_duration + 1e-6:
            raise PipelineError(
                f"caption {index} ends at {end:.3f}s, after the {maximum_duration:.3f}s reel"
            )
        captions.append(
            {
                "text": text.strip(),
                "start_seconds": float(start),
                "end_seconds": float(end),
                "anchor": anchor,
                "y_percent": float(y_percent),
            }
        )
    return captions


def normalize_asset_reference(reference: str, label: str) -> tuple[str, Path]:
    """Validate a ComfyUI asset reference and return normalized reference/local path."""
    raw = require_nonempty(reference, label)
    match = re.fullmatch(r"(.*?)(?:\s+\[(input|output|temp)\])?", raw, flags=re.IGNORECASE)
    if not match:
        raise PipelineError(f"invalid {label} reference: {reference!r}")
    relative_text = match.group(1).strip().replace("\\", "/")
    storage_type = (match.group(2) or "input").lower()
    if relative_text.startswith("/") or re.match(r"^[A-Za-z]:", relative_text):
        raise PipelineError(
            f"{label} must be relative to ComfyUI input/output/temp, not an absolute path"
        )
    relative = PurePosixPath(relative_text)
    if not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
        raise PipelineError(f"{label} contains an unsafe path: {reference!r}")
    base = STORAGE_ROOTS[storage_type].resolve()
    local_path = base.joinpath(*relative.parts).resolve()
    try:
        local_path.relative_to(base)
    except ValueError as error:
        raise PipelineError(f"{label} escapes the ComfyUI {storage_type} directory") from error
    if not local_path.is_file():
        suffix = "" if storage_type == "input" else f" [{storage_type}]"
        raise PipelineError(f"{label} does not exist: {relative.as_posix()}{suffix} ({local_path})")
    normalized = relative.as_posix()
    if storage_type != "input":
        normalized += f" [{storage_type}]"
    return normalized, local_path


def normalize_output_prefix(prefix: str) -> str:
    cleaned = require_nonempty(prefix, "prefix").replace("\\", "/").rstrip("/")
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise PipelineError("prefix must be relative to the ComfyUI output directory")
    parts = PurePosixPath(cleaned).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise PipelineError("prefix contains an unsafe path")
    if "[input]" in cleaned.lower() or "[output]" in cleaned.lower() or "[temp]" in cleaned.lower():
        raise PipelineError("prefix must not contain an annotated storage suffix")
    return PurePosixPath(*parts).as_posix()


def require_models(*names: str) -> None:
    missing = []
    for name in names:
        relative = MODEL_PATHS[name]
        path = COMFY_ROOT / relative
        if not path.is_file() or path.stat().st_size <= 0:
            missing.append(str(path))
    if missing:
        raise PipelineError("required model file(s) are missing:\n  " + "\n  ".join(missing))


def require_font(font: str) -> None:
    if font not in FONT_CHOICES:
        raise PipelineError(f"unsupported bundled font: {font}")
    path = FONT_DIR / font
    if not path.is_file() or path.stat().st_size <= 0:
        raise PipelineError(f"bundled font file is missing: {path}")


def validate_dimensions(width: int, height: int, *, multiple: int = 2) -> None:
    if not 64 <= width <= 4096 or not 64 <= height <= 4096:
        raise PipelineError("width and height must each be between 64 and 4096")
    if width % multiple or height % multiple:
        raise PipelineError(f"width and height must be divisible by {multiple}")


def broadcast_numbers(
    values: Sequence[float] | None,
    count: int,
    default: float,
    label: str,
) -> list[float]:
    if not values:
        return [default] * count
    if len(values) == 1:
        return [float(values[0])] * count
    if len(values) != count:
        raise PipelineError(f"{label} needs either one value or exactly {count} values")
    return [float(value) for value in values]


def calculate_still_reel_duration(
    image_count: int,
    seconds_per_image: float,
    fps: int,
    intro_seconds: float,
    outro_seconds: float,
    transition: str,
    transition_seconds: float,
) -> tuple[float, int]:
    frame_counts: list[int] = []
    if intro_seconds > 0:
        frame_counts.append(max(1, round(intro_seconds * fps)))
    frame_counts.extend([max(1, round(seconds_per_image * fps))] * image_count)
    if outro_seconds > 0:
        frame_counts.append(max(1, round(outro_seconds * fps)))
    overlap_total = 0
    if transition == "fade" and transition_seconds > 0:
        requested = max(1, round(transition_seconds * fps))
        for left, right in zip(frame_counts, frame_counts[1:]):
            overlap_total += min(requested, max(0, (left - 1) // 2), max(0, (right - 1) // 2))
    total_frames = sum(frame_counts) - overlap_total
    return total_frames / fps, total_frames


def build_qwen_edit(args: argparse.Namespace) -> StageJob:
    require_models("qwen_edit_unet", "qwen_image_clip", "qwen_image_vae")
    canonical, canonical_path = normalize_asset_reference(args.canonical, "canonical image")
    prompt = read_text_argument(args.prompt, args.prompt_file, "prompt")
    if args.negative_prompt_file:
        negative = read_text_argument(None, args.negative_prompt_file, "negative-prompt")
    else:
        negative = require_nonempty(args.negative_prompt, "negative-prompt")
    prefix = normalize_output_prefix(args.prefix)

    graph = GraphBuilder()
    composition = graph.add("LoadImage", {"image": canonical}, "Canonical composition")
    identity = graph.add("LoadImage", {"image": canonical}, "Canonical identity and style")
    model = graph.add(
        "UNETLoader",
        {"unet_name": "qwen_image_edit_2511_fp8mixed.safetensors", "weight_dtype": "default"},
        "Qwen Image Edit 2511 FP8mixed",
    )
    sampled_model = graph.add(
        "ModelSamplingAuraFlow", {"model": graph.link(model), "shift": 3.1}, "Shift 3.1"
    )
    normalized_model = graph.add(
        "CFGNorm",
        {"model": graph.link(sampled_model), "strength": 1.0, "pre_cfg": False},
        "CFG normalization",
    )
    clip = graph.add(
        "CLIPLoader",
        {
            "clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors",
            "type": "qwen_image",
            "device": "default",
        },
        "Qwen 2.5 VL 7B FP8",
    )
    vae = graph.add("VAELoader", {"vae_name": "qwen_image_vae.safetensors"}, "Qwen image VAE")
    scaled = graph.add(
        "FluxKontextImageScale", {"image": graph.link(composition)}, "Official Kontext image scale"
    )
    positive = graph.add(
        "TextEncodeQwenImageEditPlus",
        {
            "clip": graph.link(clip),
            "vae": graph.link(vae),
            "image1": graph.link(scaled),
            "image2": graph.link(identity),
            "prompt": prompt,
        },
        "Positive edit conditioning",
    )
    negative_conditioning = graph.add(
        "TextEncodeQwenImageEditPlus",
        {
            "clip": graph.link(clip),
            "vae": graph.link(vae),
            "image1": graph.link(scaled),
            "image2": graph.link(identity),
            "prompt": negative,
        },
        "Negative edit conditioning",
    )
    positive_method = graph.add(
        "FluxKontextMultiReferenceLatentMethod",
        {
            "conditioning": graph.link(positive),
            "reference_latents_method": "index_timestep_zero",
        },
    )
    negative_method = graph.add(
        "FluxKontextMultiReferenceLatentMethod",
        {
            "conditioning": graph.link(negative_conditioning),
            "reference_latents_method": "index_timestep_zero",
        },
    )
    latent = graph.add("VAEEncode", {"pixels": graph.link(scaled), "vae": graph.link(vae)})
    sampled = graph.add(
        "KSampler",
        {
            "model": graph.link(normalized_model),
            "seed": args.seed,
            "steps": 40,
            "cfg": 4.0,
            "sampler_name": "euler",
            "scheduler": "simple",
            "positive": graph.link(positive_method),
            "negative": graph.link(negative_method),
            "latent_image": graph.link(latent),
            "denoise": 1.0,
        },
        "40 steps / CFG 4 / Euler simple",
    )
    decoded = graph.add("VAEDecode", {"samples": graph.link(sampled), "vae": graph.link(vae)})
    graph.add("SaveImage", {"images": graph.link(decoded), "filename_prefix": prefix}, "Save edited still")

    return StageJob(
        stage="qwen-edit",
        graph=graph.graph,
        expected_suffixes=(".png",),
        summary=(
            f"canonical: {canonical_path}",
            "model: qwen_image_edit_2511_fp8mixed.safetensors",
            f"seed: {args.seed}; 40 steps; CFG 4.0; Euler/simple",
            f"output prefix: output/{prefix}",
        ),
    )


def build_flux_still(args: argparse.Namespace) -> StageJob:
    require_models("flux_unet", "flux_clip", "flux_vae")
    validate_dimensions(args.width, args.height, multiple=16)
    prompt = read_text_argument(args.prompt, args.prompt_file, "prompt")
    prefix = normalize_output_prefix(args.prefix)

    graph = GraphBuilder()
    model = graph.add(
        "UNETLoader",
        {"unet_name": "flux-2-klein-4b.safetensors", "weight_dtype": "default"},
        "FLUX.2 Klein 4B distilled",
    )
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen_3_4b.safetensors", "type": "flux2", "device": "default"},
        "Qwen3 4B text encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "flux2-vae.safetensors"}, "FLUX.2 VAE")
    positive = graph.add("CLIPTextEncode", {"text": prompt, "clip": graph.link(clip)})
    negative = graph.add("ConditioningZeroOut", {"conditioning": graph.link(positive)})
    latent = graph.add(
        "EmptyFlux2LatentImage",
        {"width": args.width, "height": args.height, "batch_size": 1},
    )
    noise = graph.add("RandomNoise", {"noise_seed": args.seed})
    guider = graph.add(
        "CFGGuider",
        {
            "model": graph.link(model),
            "positive": graph.link(positive),
            "negative": graph.link(negative),
            "cfg": 1.0,
        },
    )
    sampler = graph.add("KSamplerSelect", {"sampler_name": "euler"})
    sigmas = graph.add(
        "Flux2Scheduler", {"steps": 4, "width": args.width, "height": args.height}
    )
    sampled = graph.add(
        "SamplerCustomAdvanced",
        {
            "noise": graph.link(noise),
            "guider": graph.link(guider),
            "sampler": graph.link(sampler),
            "sigmas": graph.link(sigmas),
            "latent_image": graph.link(latent),
        },
        "Distilled 4-step sampler",
    )
    decoded = graph.add("VAEDecode", {"samples": graph.link(sampled, 0), "vae": graph.link(vae)})
    graph.add("SaveImage", {"images": graph.link(decoded), "filename_prefix": prefix})

    return StageJob(
        stage="flux-still",
        graph=graph.graph,
        expected_suffixes=(".png",),
        summary=(
            "model: flux-2-klein-4b.safetensors",
            f"canvas: {args.width}x{args.height}; batch 1",
            f"seed: {args.seed}; 4 distilled steps; CFG 1.0; Euler",
            f"output prefix: output/{prefix}",
        ),
    )


def build_ace_music(args: argparse.Namespace) -> StageJob:
    require_models("ace_unet", "ace_clip_small", "ace_clip_large", "ace_vae")
    prompt = read_text_argument(args.prompt, args.prompt_file, "prompt")
    prefix = normalize_output_prefix(args.prefix)
    if not 1.0 <= args.duration <= 1000.0:
        raise PipelineError("duration must be between 1 and 1000 seconds")
    if not 10 <= args.bpm <= 300:
        raise PipelineError("bpm must be between 10 and 300")

    graph = GraphBuilder()
    model = graph.add(
        "UNETLoader",
        {"unet_name": "acestep_v1.5_xl_turbo_bf16.safetensors", "weight_dtype": "default"},
        "ACE-Step 1.5 XL Turbo BF16",
    )
    sampled_model = graph.add(
        "ModelSamplingAuraFlow", {"model": graph.link(model), "shift": 3.0}, "Shift 3.0"
    )
    clip = graph.add(
        "DualCLIPLoader",
        {
            "clip_name1": "qwen_0.6b_ace15.safetensors",
            "clip_name2": "qwen_4b_ace15.safetensors",
            "type": "ace",
            "device": "default",
        },
        "ACE dual Qwen encoders",
    )
    positive = graph.add(
        "TextEncodeAceStepAudio1.5",
        {
            "clip": graph.link(clip),
            "tags": prompt,
            "lyrics": args.lyrics,
            "seed": args.seed,
            "bpm": args.bpm,
            "duration": args.duration,
            "timesignature": args.time_signature,
            "language": args.language,
            "keyscale": args.keyscale,
            "generate_audio_codes": True,
            "cfg_scale": 2.0,
            "temperature": 0.85,
            "top_p": 0.9,
            "top_k": 0,
            "min_p": 0.0,
        },
        "Original instrumental conditioning",
    )
    negative = graph.add("ConditioningZeroOut", {"conditioning": graph.link(positive)})
    latent = graph.add(
        "EmptyAceStep1.5LatentAudio", {"seconds": args.duration, "batch_size": 1}
    )
    sampled = graph.add(
        "KSampler",
        {
            "model": graph.link(sampled_model),
            "seed": args.seed,
            "steps": 8,
            "cfg": 1.0,
            "sampler_name": "euler",
            "scheduler": "simple",
            "positive": graph.link(positive),
            "negative": graph.link(negative),
            "latent_image": graph.link(latent),
            "denoise": 1.0,
        },
        "XL Turbo 8-step sampler",
    )
    vae = graph.add("VAELoader", {"vae_name": "ace_1.5_vae.safetensors"}, "ACE 1.5 VAE")
    audio = graph.add("VAEDecodeAudio", {"samples": graph.link(sampled), "vae": graph.link(vae)})
    graph.add(
        "SaveAudioMP3",
        {"audio": graph.link(audio), "filename_prefix": prefix, "quality": "V0"},
        "Save original MP3",
    )

    return StageJob(
        stage="ace-music",
        graph=graph.graph,
        expected_suffixes=(".mp3",),
        summary=(
            "model: acestep_v1.5_xl_turbo_bf16.safetensors",
            f"duration: {args.duration:.2f}s; {args.bpm} BPM; {args.time_signature}/4; {args.keyscale}",
            f"seed: {args.seed}; 8 steps; CFG 1.0; Euler/simple",
            f"output prefix: output/{prefix}",
        ),
    )


def build_still_reel(args: argparse.Namespace) -> StageJob:
    validate_dimensions(args.width, args.height, multiple=2)
    require_font(args.font)
    if not 1 <= args.fps <= 120:
        raise PipelineError("fps must be between 1 and 120")
    if not 0 <= args.motion_amount <= 0.5:
        raise PipelineError("motion-amount must be between 0 and 0.5")
    if bool(args.intro_text.strip()) != (args.intro_seconds > 0):
        raise PipelineError("intro-text and a positive intro-seconds must be supplied together")
    if bool(args.outro_text.strip()) != (args.outro_seconds > 0):
        raise PipelineError("outro-text and a positive outro-seconds must be supplied together")

    images = [normalize_asset_reference(item, f"image {index}") for index, item in enumerate(args.images, 1)]
    titles = parse_titles(args.titles_json, len(images))
    audio, audio_path = normalize_asset_reference(args.audio, "audio")
    prefix = normalize_output_prefix(args.prefix)
    duration, total_frames = calculate_still_reel_duration(
        len(images),
        args.seconds_per_image,
        args.fps,
        args.intro_seconds,
        args.outro_seconds,
        args.transition,
        args.transition_seconds,
    )

    graph = GraphBuilder()
    image_nodes = [
        graph.add("LoadImage", {"image": reference}, f"Card {index:02d}")
        for index, (reference, _path) in enumerate(images, 1)
    ]
    batch_inputs = {
        f"images.image{index}": graph.link(node_id)
        for index, node_id in enumerate(image_nodes)
    }
    batch = graph.add("BatchImagesNode", batch_inputs, "Batch cards in story order")
    frames = graph.add(
        "FantasyReelFrames",
        {
            "images": graph.link(batch),
            "titles_json": json.dumps(titles, ensure_ascii=False),
            "width": args.width,
            "height": args.height,
            "fps": args.fps,
            "seconds_per_image": args.seconds_per_image,
            "motion_preset": args.motion_preset,
            "motion_amount": args.motion_amount,
            "font": args.font,
            "font_size_px": args.font_size,
            "fill_color": args.fill_color,
            "stroke_color": args.stroke_color,
            "shadow_color": args.shadow_color,
            "stroke_width": args.stroke_width,
            "shadow_x": args.shadow_x,
            "shadow_y": args.shadow_y,
            "shadow_blur": args.shadow_blur,
            "anchor": args.anchor,
            "y_percent": args.y_percent,
            "intro_text": args.intro_text,
            "intro_seconds": args.intro_seconds,
            "outro_text": args.outro_text,
            "outro_seconds": args.outro_seconds,
            "transition": args.transition,
            "transition_seconds": args.transition_seconds,
        },
        "Deterministic captions and Ken Burns",
    )
    loaded_audio = graph.add("LoadAudio", {"audio": audio}, "Original soundtrack")
    trimmed_audio = graph.add(
        "TrimAudioDuration",
        {"audio": graph.link(loaded_audio), "start_index": 0.0, "duration": duration},
        "Trim music to picture",
    )
    adjusted_audio = graph.add(
        "AudioAdjustVolume",
        {"audio": graph.link(trimmed_audio), "volume": args.audio_gain_db},
        f"Audio gain {args.audio_gain_db:+d} dB",
    )
    video = graph.add(
        "CreateVideo",
        {
            "images": graph.link(frames, 0),
            "audio": graph.link(adjusted_audio),
            # CreateVideo declares FLOAT while FantasyReelFrames returns INT.
            # Keep the two values identical without creating an invalid INT -> FLOAT link.
            "fps": float(args.fps),
            "bit_depth": 8,
        },
        "Create 8-bit social video",
    )
    graph.add(
        "SaveVideo",
        {"video": graph.link(video), "filename_prefix": prefix, "format": "mp4", "codec": "h264"},
        "Save H.264 MP4",
    )

    return StageJob(
        stage="still-reel",
        graph=graph.graph,
        expected_suffixes=(".mp4",),
        summary=(
            f"cards: {len(images)}; picture: {duration:.3f}s / {total_frames} frames",
            f"canvas: {args.width}x{args.height} at {args.fps} fps",
            f"font: {args.font} {args.font_size}px; motion: {args.motion_preset} {args.motion_amount:.3f}",
            f"audio: {audio_path}; gain {args.audio_gain_db:+d} dB",
            f"output prefix: output/{prefix}",
        ),
    )


def build_motion_reel(args: argparse.Namespace) -> StageJob:
    validate_dimensions(args.width, args.height, multiple=2)
    require_font(args.font)
    if not 1 <= args.fps <= 120:
        raise PipelineError("fps must be between 1 and 120")

    clips = [normalize_asset_reference(item, f"clip {index}") for index, item in enumerate(args.clips, 1)]
    starts = broadcast_numbers(args.clip_starts, len(clips), 0.0, "clip-starts")
    durations = broadcast_numbers(args.clip_durations, len(clips), 0.0, "clip-durations")
    if any(value < 0 for value in starts + durations):
        raise PipelineError("clip starts and durations must be zero or greater")
    if args.audio_duration is None:
        if any(duration <= 0 for duration in durations):
            raise PipelineError(
                "audio-duration is required when any clip-duration is 0 (unlimited)"
            )
        audio_duration = sum(durations)
    else:
        audio_duration = args.audio_duration
    if audio_duration <= 0:
        raise PipelineError("audio-duration must be greater than zero")

    captions = parse_captions(args.captions_json, audio_duration)
    audio, audio_path = normalize_asset_reference(args.audio, "audio")
    prefix = normalize_output_prefix(args.prefix)

    graph = GraphBuilder()
    scaled_nodes: list[str] = []
    for index, ((reference, _path), start, duration) in enumerate(
        zip(clips, starts, durations), start=1
    ):
        loaded = graph.add("LoadVideo", {"file": reference}, f"Motion clip {index:02d}")
        sliced = graph.add(
            "Video Slice",
            {
                "video": graph.link(loaded),
                "start_time": start,
                "duration": duration,
                "strict_duration": args.strict_duration,
            },
            f"Trim clip {index:02d}",
        )
        components = graph.add("GetVideoComponents", {"video": graph.link(sliced)})
        scaled = graph.add(
            "ImageScale",
            {
                "image": graph.link(components, 0),
                "upscale_method": "lanczos",
                "width": args.width,
                "height": args.height,
                "crop": "center",
            },
            f"Scale clip {index:02d}",
        )
        scaled_nodes.append(scaled)

    batch = graph.add(
        "BatchImagesNode",
        {
            f"images.image{index}": graph.link(node_id)
            for index, node_id in enumerate(scaled_nodes)
        },
        "Concatenate motion clips",
    )
    captioned = graph.add(
        "FantasyReelVideoCaptions",
        {
            "images": graph.link(batch),
            "fps": args.fps,
            "captions_json": json.dumps(captions, ensure_ascii=False),
            "font": args.font,
            "font_size_px": args.font_size,
            "fill_color": args.fill_color,
            "stroke_color": args.stroke_color,
            "shadow_color": args.shadow_color,
            "stroke_width": args.stroke_width,
            "shadow_x": args.shadow_x,
            "shadow_y": args.shadow_y,
            "shadow_blur": args.shadow_blur,
            "fade_seconds": args.caption_fade_seconds,
        },
        "Screen-locked motion captions",
    )
    loaded_audio = graph.add("LoadAudio", {"audio": audio}, "Original soundtrack")
    trimmed_audio = graph.add(
        "TrimAudioDuration",
        {"audio": graph.link(loaded_audio), "start_index": 0.0, "duration": audio_duration},
        "Trim music to motion timeline",
    )
    adjusted_audio = graph.add(
        "AudioAdjustVolume",
        {"audio": graph.link(trimmed_audio), "volume": args.audio_gain_db},
        f"Audio gain {args.audio_gain_db:+d} dB",
    )
    video = graph.add(
        "CreateVideo",
        {
            "images": graph.link(captioned),
            "audio": graph.link(adjusted_audio),
            "fps": float(args.fps),
            "bit_depth": 8,
        },
        "Create 8-bit social video",
    )
    graph.add(
        "SaveVideo",
        {"video": graph.link(video), "filename_prefix": prefix, "format": "mp4", "codec": "h264"},
        "Save H.264 MP4",
    )

    return StageJob(
        stage="motion-reel",
        graph=graph.graph,
        expected_suffixes=(".mp4",),
        summary=(
            f"clips: {len(clips)}; declared timeline/audio: {audio_duration:.3f}s",
            f"canvas: {args.width}x{args.height} at {args.fps} fps; Lanczos center crop",
            f"captions: {len(captions)}; font: {args.font} {args.font_size}px",
            f"audio: {audio_path}; gain {args.audio_gain_db:+d} dB",
            f"output prefix: output/{prefix}",
        ),
    )


class ComfyClient:
    def __init__(self, base_url: str, request_timeout: float) -> None:
        parsed = urllib.parse.urlsplit(base_url)
        if parsed.scheme not in ("http", "https"):
            raise PipelineError("server URL must use http or https")
        if parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise PipelineError("this orchestrator only permits a local ComfyUI server")
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise PipelineError("server URL must not include a path, query, or fragment")
        self.base_url = base_url.rstrip("/")
        self.request_timeout = request_timeout
        self.client_id = f"fantasy-reel-{uuid.uuid4()}"

    def request_json(self, method: str, path: str, payload: Any | None = None) -> Any:
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.request_timeout) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")
            try:
                details = json.dumps(json.loads(body), ensure_ascii=False, indent=2)
            except (json.JSONDecodeError, TypeError):
                details = body.strip() or error.reason
            raise PipelineError(f"ComfyUI HTTP {error.code} for {path}:\n{details}") from error
        except urllib.error.URLError as error:
            raise PipelineError(f"cannot reach ComfyUI at {self.base_url}: {error.reason}") from error
        except TimeoutError as error:
            raise PipelineError(f"ComfyUI request timed out: {method} {path}") from error
        if not body:
            return {}
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as error:
            raise PipelineError(f"ComfyUI returned invalid JSON for {path}") from error

    def system_stats(self) -> Mapping[str, Any]:
        value = self.request_json("GET", "/system_stats")
        if not isinstance(value, dict):
            raise PipelineError("unexpected /system_stats response")
        return value

    def ensure_node_types(self, graph: Mapping[str, Mapping[str, Any]]) -> None:
        value = self.request_json("GET", "/object_info")
        if not isinstance(value, dict):
            raise PipelineError("unexpected /object_info response")
        required = sorted({str(node["class_type"]) for node in graph.values()})
        missing = [node_type for node_type in required if node_type not in value]
        if missing:
            raise PipelineError(
                "ComfyUI is missing required node type(s): " + ", ".join(missing)
                + ". Restart ComfyUI after installing/updating Fantasy Reel Studio."
            )

        errors: list[str] = []
        for node_id, node in graph.items():
            class_type = str(node.get("class_type", ""))
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                errors.append(f"node {node_id} ({class_type}) has no inputs object")
                continue
            definition = value[class_type]
            schema = definition.get("input") if isinstance(definition, dict) else {}
            schema = schema if isinstance(schema, dict) else {}
            required_inputs = set(
                schema.get("required", {}) if isinstance(schema.get("required"), dict) else {}
            )
            optional_inputs = set(
                schema.get("optional", {}) if isinstance(schema.get("optional"), dict) else {}
            )
            dynamic_prefixes: list[tuple[str, str, int]] = []
            required_schema = schema.get("required", {})
            if isinstance(required_schema, dict):
                for base_name, specification in required_schema.items():
                    if not (
                        isinstance(specification, list)
                        and specification
                        and specification[0] == "COMFY_AUTOGROW_V3"
                        and len(specification) > 1
                        and isinstance(specification[1], dict)
                    ):
                        continue
                    template = specification[1].get("template", {})
                    if not isinstance(template, dict):
                        continue
                    prefix = str(template.get("prefix", ""))
                    minimum = int(template.get("min", 0))
                    dynamic_prefixes.append((base_name, prefix, minimum))
                    required_inputs.discard(base_name)

            missing_inputs = sorted(required_inputs - set(inputs))
            if missing_inputs:
                errors.append(
                    f"node {node_id} ({class_type}) is missing: {', '.join(missing_inputs)}"
                )

            allowed_inputs = required_inputs | optional_inputs
            for key in inputs:
                if key in allowed_inputs:
                    continue
                if any(key.startswith(f"{base}.{prefix}") for base, prefix, _ in dynamic_prefixes):
                    continue
                errors.append(f"node {node_id} ({class_type}) has unknown input: {key}")

            for base, prefix, minimum in dynamic_prefixes:
                found = [key for key in inputs if key.startswith(f"{base}.{prefix}")]
                if len(found) < minimum:
                    errors.append(
                        f"node {node_id} ({class_type}) needs at least {minimum} {base} input(s)"
                    )

            for input_name, input_value in inputs.items():
                if not (
                    isinstance(input_value, list)
                    and len(input_value) == 2
                    and isinstance(input_value[0], str)
                    and isinstance(input_value[1], int)
                ):
                    continue
                source_id, output_index = input_value
                source = graph.get(source_id)
                if source is None:
                    errors.append(
                        f"node {node_id} input {input_name} links to missing node {source_id}"
                    )
                    continue
                source_type = str(source.get("class_type", ""))
                source_definition = value.get(source_type, {})
                outputs = (
                    source_definition.get("output", [])
                    if isinstance(source_definition, dict)
                    else []
                )
                if not isinstance(outputs, list) or not 0 <= output_index < len(outputs):
                    errors.append(
                        f"node {node_id} input {input_name} links to invalid output "
                        f"{source_id}:{output_index}"
                    )

        if errors:
            raise PipelineError("generated graph failed schema preflight:\n  " + "\n  ".join(errors))

    def queue_prompt(self, job: StageJob) -> str:
        payload = {
            "client_id": self.client_id,
            "prompt": job.graph,
            "extra_data": {
                "extra_pnginfo": {
                    "project": "Fantasy Reel Studio",
                    "stage": job.stage,
                    "orchestrator": SCRIPT_PATH.name,
                }
            },
        }
        response = self.request_json("POST", "/prompt", payload)
        if not isinstance(response, dict):
            raise PipelineError("unexpected response while queueing prompt")
        if response.get("error") or response.get("node_errors"):
            raise PipelineError(
                "ComfyUI rejected the graph:\n" + json.dumps(response, ensure_ascii=False, indent=2)
            )
        prompt_id = response.get("prompt_id")
        if not isinstance(prompt_id, str) or not prompt_id:
            raise PipelineError(
                "ComfyUI did not return a prompt_id:\n"
                + json.dumps(response, ensure_ascii=False, indent=2)
            )
        return prompt_id

    def prompt_history(self, prompt_id: str) -> Mapping[str, Any] | None:
        encoded = urllib.parse.quote(prompt_id, safe="")
        response = self.request_json("GET", f"/history/{encoded}")
        if not isinstance(response, dict):
            raise PipelineError("unexpected history response")
        entry = response.get(prompt_id)
        return entry if isinstance(entry, dict) else None

    def queue_state(self, prompt_id: str) -> str:
        response = self.request_json("GET", "/queue")
        if not isinstance(response, dict):
            return "waiting"
        for item in response.get("queue_running", []):
            if isinstance(item, (list, tuple)) and len(item) > 1 and item[1] == prompt_id:
                return "running"
            if isinstance(item, dict) and item.get("prompt_id") == prompt_id:
                return "running"
        for position, item in enumerate(response.get("queue_pending", []), start=1):
            if isinstance(item, (list, tuple)) and len(item) > 1 and item[1] == prompt_id:
                return f"queued (position {position})"
            if isinstance(item, dict) and item.get("prompt_id") == prompt_id:
                return f"queued (position {position})"
        return "waiting for history"

    def wait_for_prompt(
        self,
        prompt_id: str,
        poll_seconds: float,
        execution_timeout: float,
    ) -> Mapping[str, Any]:
        start = time.monotonic()
        last_state = ""
        last_report = 0.0
        while True:
            elapsed = time.monotonic() - start
            if elapsed > execution_timeout:
                raise PipelineError(
                    f"timed out after {execution_timeout:.0f}s waiting for {prompt_id}; "
                    "the ComfyUI job may still be running"
                )
            history = self.prompt_history(prompt_id)
            if history is not None:
                log(f"[{elapsed:7.1f}s] ComfyUI returned prompt history")
                return history
            state = self.queue_state(prompt_id)
            if state != last_state or elapsed - last_report >= 10.0:
                log(f"[{elapsed:7.1f}s] {state}")
                last_state = state
                last_report = elapsed
            time.sleep(poll_seconds)


def describe_server(stats: Mapping[str, Any]) -> str:
    system = stats.get("system") if isinstance(stats.get("system"), dict) else {}
    version = system.get("comfyui_version") or system.get("version") or "unknown version"
    devices = stats.get("devices") if isinstance(stats.get("devices"), list) else []
    if not devices:
        return f"ComfyUI {version}"
    device = devices[0] if isinstance(devices[0], dict) else {}
    name = device.get("name") or device.get("type") or "unknown device"
    total = device.get("vram_total")
    free = device.get("vram_free")
    return f"ComfyUI {version}; {name}; VRAM {format_bytes(free)} free / {format_bytes(total)} total"


def execution_error_text(history: Mapping[str, Any]) -> str:
    status = history.get("status") if isinstance(history.get("status"), dict) else {}
    messages = status.get("messages") if isinstance(status.get("messages"), list) else []
    details: list[str] = []
    for message in messages:
        if not isinstance(message, (list, tuple)) or len(message) < 2:
            continue
        kind, payload = message[0], message[1]
        if kind != "execution_error" or not isinstance(payload, dict):
            continue
        node_id = payload.get("node_id", "?")
        node_type = payload.get("node_type", "unknown")
        exception = payload.get("exception_message") or payload.get("exception_type") or "unknown error"
        details.append(f"node {node_id} ({node_type}): {exception}")
        trace = payload.get("traceback")
        if isinstance(trace, list) and trace:
            details.extend(str(line).rstrip() for line in trace[-12:])
    if details:
        return "\n".join(details)
    return json.dumps(status, ensure_ascii=False, indent=2)


def inspect_history(history: Mapping[str, Any], expected_suffixes: Iterable[str]) -> list[Path]:
    status = history.get("status") if isinstance(history.get("status"), dict) else {}
    status_str = str(status.get("status_str", "")).lower()
    completed = status.get("completed")
    if status_str != "success" or completed is not True:
        raise PipelineError("ComfyUI execution failed:\n" + execution_error_text(history))

    outputs = history.get("outputs")
    if not isinstance(outputs, dict):
        raise PipelineError("successful history entry has no outputs object")

    records: list[dict[str, Any]] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if isinstance(value.get("filename"), str) and isinstance(value.get("type"), str):
                records.append(value)
            for nested in value.values():
                walk(nested)
        elif isinstance(value, list):
            for nested in value:
                walk(nested)

    walk(outputs)
    paths: list[Path] = []
    seen: set[Path] = set()
    for record in records:
        storage_type = str(record.get("type", "output")).lower()
        base = STORAGE_ROOTS.get(storage_type)
        if base is None:
            continue
        subfolder = str(record.get("subfolder", "")).replace("\\", "/")
        filename = str(record["filename"]).replace("\\", "/")
        relative = PurePosixPath(subfolder) / PurePosixPath(filename)
        if any(part == ".." for part in relative.parts):
            continue
        path = base.joinpath(*relative.parts).resolve()
        if path not in seen:
            seen.add(path)
            paths.append(path)

    expected = {suffix.lower() for suffix in expected_suffixes}
    matching = [path for path in paths if path.suffix.lower() in expected]
    if not matching:
        output_nodes = ", ".join(sorted(outputs)) or "none"
        raise PipelineError(
            f"execution succeeded but no expected {sorted(expected)} file was reported; "
            f"history output nodes: {output_nodes}"
        )
    missing = [path for path in matching if not path.is_file()]
    if missing:
        raise PipelineError(
            "ComfyUI reported output file(s) that are absent on disk:\n  "
            + "\n  ".join(str(path) for path in missing)
        )
    return matching


def execute_job(job: StageJob, args: argparse.Namespace) -> int:
    log(f"Stage: {job.stage}")
    for line in job.summary:
        log(f"  {line}")
    log(f"Graph: {len(job.graph)} nodes")
    if args.show_prompt:
        log(json.dumps(job.graph, ensure_ascii=False, indent=2))

    client = ComfyClient(args.server, args.request_timeout)
    stats = client.system_stats()
    log("Server: " + describe_server(stats))
    client.ensure_node_types(job.graph)
    log("Preflight: required files and node types are present")

    if args.dry_run:
        log("DRY RUN: graph validated locally and against ComfyUI; nothing was queued")
        return 0

    prompt_id = client.queue_prompt(job)
    log(f"Queued prompt: {prompt_id}")
    history = client.wait_for_prompt(prompt_id, args.poll_seconds, args.timeout)
    paths = inspect_history(history, job.expected_suffixes)
    log("Completed successfully. Verified output file(s):")
    for path in paths:
        log(f"  {path} ({format_bytes(path.stat().st_size)})")
    return 0


def add_prompt_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--prompt", help="prompt text")
    group.add_argument("--prompt-file", help="UTF-8 text file containing the prompt")
    parser.add_argument("--seed", type=seed_value, required=True, help="fixed unsigned 64-bit seed")
    parser.add_argument(
        "--prefix",
        required=True,
        help="output-relative filename prefix, without an extension",
    )


def add_canvas_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--width", type=int, default=720, help="delivery width (default: 720)")
    parser.add_argument("--height", type=int, default=1280, help="delivery height (default: 1280)")
    parser.add_argument("--fps", type=int, default=24, help="delivery FPS (default: 24)")


def add_font_arguments(parser: argparse.ArgumentParser, *, motion: bool = False) -> None:
    parser.add_argument(
        "--font",
        choices=FONT_CHOICES,
        default="CinzelDecorative-Bold.ttf",
        help="bundled deterministic font",
    )
    parser.add_argument("--font-size", type=int, default=60 if motion else 68)
    parser.add_argument("--fill-color", default="#F4E8C1")
    parser.add_argument("--stroke-color", default="#111827")
    parser.add_argument("--shadow-color", default="#000000B8")
    parser.add_argument("--stroke-width", type=int, default=3 if motion else 4)
    parser.add_argument("--shadow-x", type=int, default=3 if motion else 4)
    parser.add_argument("--shadow-y", type=int, default=6 if motion else 7)
    parser.add_argument("--shadow-blur", type=int, default=8)


def create_parser() -> argparse.ArgumentParser:
    examples = f"""
Examples (global options such as --dry-run go before the stage):
  {Path(sys.argv[0]).name} --dry-run flux-still --prompt "text-free fantasy station" --seed 42 --prefix Fantasy_Reel_Studio/test
  {Path(sys.argv[0]).name} qwen-edit --prompt-file next_card.txt --seed 43 --prefix Fantasy_Reel_Studio/reel_01/card_02
  {Path(sys.argv[0]).name} ace-music --prompt-file music.txt --duration 18 --seed 44 --prefix audio/Fantasy_Reel_Studio/reel_02_score
  {Path(sys.argv[0]).name} still-reel --images card1.png card2.png --titles-json '["ONE","TWO"]' --audio score.mp3 --prefix video/Fantasy_Reel_Studio/reel
  {Path(sys.argv[0]).name} motion-reel --clips 'clip1.mp4 [output]' 'clip2.mp4 [output]' --clip-durations 2 2 --captions-json @storyboard.json --audio score.mp3 --prefix video/Fantasy_Reel_Studio/motion

Asset references are relative to ComfyUI/input by default. Append [output] or [temp]
to load an existing generated asset, for example "video/scene.mp4 [output]".
"""
    parser = argparse.ArgumentParser(
        description="Render Fantasy Reel Studio stages through a local ComfyUI server.",
        epilog=examples,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--server", default=DEFAULT_SERVER, help=f"local ComfyUI URL (default: {DEFAULT_SERVER})")
    parser.add_argument("--poll-seconds", type=positive_float, default=2.0, help="history poll interval")
    parser.add_argument("--timeout", type=positive_float, default=3600.0, help="stage timeout in seconds")
    parser.add_argument("--request-timeout", type=positive_float, default=60.0, help="individual HTTP timeout")
    parser.add_argument("--dry-run", action="store_true", help="preflight only; never submit the graph")
    parser.add_argument("--show-prompt", action="store_true", help="print the generated API graph")
    parser.add_argument("--verbose", action="store_true", help="show a traceback for unexpected failures")

    subparsers = parser.add_subparsers(dest="stage", required=True, metavar="STAGE")

    qwen = subparsers.add_parser(
        "qwen-edit",
        help="generate one consistency still with Qwen Image Edit 2511",
        description="Edit the canonical keyframe with Qwen Image Edit 2511 FP8mixed at 40 steps / CFG 4.",
    )
    add_prompt_arguments(qwen)
    qwen.add_argument(
        "--canonical",
        default=DEFAULT_CANONICAL,
        help=f"canonical image asset (default: {DEFAULT_CANONICAL})",
    )
    qwen.add_argument("--negative-prompt", default=QWEN_EDIT_NEGATIVE)
    qwen.add_argument("--negative-prompt-file")
    qwen.set_defaults(builder=build_qwen_edit)

    flux = subparsers.add_parser(
        "flux-still",
        help="generate one fast still with FLUX.2 Klein 4B",
        description="Generate a portrait still with the installed distilled Klein graph (4 steps / CFG 1).",
    )
    add_prompt_arguments(flux)
    flux.add_argument("--width", type=int, default=720)
    flux.add_argument("--height", type=int, default=1280)
    flux.set_defaults(builder=build_flux_still)

    ace = subparsers.add_parser(
        "ace-music",
        help="generate original music with ACE-Step 1.5 XL Turbo",
        description="Generate an original MP3 with the installed XL model and dual Qwen encoders.",
    )
    add_prompt_arguments(ace)
    ace.add_argument("--duration", type=positive_float, required=True, help="music duration in seconds")
    ace.add_argument("--bpm", type=int, default=72)
    ace.add_argument("--time-signature", choices=("2", "3", "4", "6"), default="4")
    ace.add_argument("--keyscale", default="D minor")
    ace.add_argument("--language", default="en")
    ace.add_argument("--lyrics", default="[Instrumental]")
    ace.set_defaults(builder=build_ace_music)

    still = subparsers.add_parser(
        "still-reel",
        help="assemble captioned still cards with music",
        description="Create an H.264 MP4 using FantasyReelFrames, deterministic fonts, and audio.",
    )
    still.add_argument("--images", nargs="+", required=True, help="ordered ComfyUI image assets")
    still.add_argument(
        "--titles-json",
        required=True,
        help="JSON array, rich storyboard JSON, or @path/to/storyboard.json",
    )
    still.add_argument("--audio", required=True, help="ComfyUI audio asset")
    still.add_argument("--prefix", required=True, help="output-relative MP4 prefix")
    add_canvas_arguments(still)
    add_font_arguments(still)
    still.add_argument("--seconds-per-image", type=positive_float, default=2.5)
    still.add_argument(
        "--motion-preset",
        choices=("static", "zoom_in", "zoom_out", "pan_left", "pan_right", "alternate"),
        default="alternate",
    )
    still.add_argument("--motion-amount", type=float, default=0.08)
    still.add_argument("--anchor", choices=("top", "center", "bottom"), default="top")
    still.add_argument("--y-percent", type=float, default=12.0)
    still.add_argument("--intro-text", default="")
    still.add_argument("--intro-seconds", type=nonnegative_float, default=0.0)
    still.add_argument("--outro-text", default="")
    still.add_argument("--outro-seconds", type=nonnegative_float, default=0.0)
    still.add_argument("--transition", choices=("cut", "fade"), default="cut")
    still.add_argument("--transition-seconds", type=nonnegative_float, default=0.0)
    still.add_argument("--audio-gain-db", type=int, default=-3)
    still.set_defaults(builder=build_still_reel)

    motion = subparsers.add_parser(
        "motion-reel",
        help="assemble and caption motion clips with music",
        description="Create an H.264 MP4 using FantasyReelVideoCaptions and an external soundtrack.",
    )
    motion.add_argument("--clips", nargs="+", required=True, help="ordered ComfyUI video assets")
    motion.add_argument(
        "--clip-starts",
        nargs="*",
        type=nonnegative_float,
        help="one shared start or one start per clip (default: 0)",
    )
    motion.add_argument(
        "--clip-durations",
        nargs="*",
        type=nonnegative_float,
        help="one shared duration or one per clip; 0 keeps the whole clip",
    )
    motion.add_argument("--strict-duration", action="store_true")
    motion.add_argument(
        "--captions-json",
        required=True,
        help="caption array, rich storyboard JSON, or @path/to/storyboard.json",
    )
    motion.add_argument("--audio", required=True, help="ComfyUI audio asset")
    motion.add_argument(
        "--audio-duration",
        type=positive_float,
        help="trim length; inferred only when every clip has a positive declared duration",
    )
    motion.add_argument("--audio-gain-db", type=int, default=-3)
    motion.add_argument("--prefix", required=True, help="output-relative MP4 prefix")
    add_canvas_arguments(motion)
    add_font_arguments(motion, motion=True)
    motion.add_argument("--caption-fade-seconds", type=nonnegative_float, default=0.2)
    motion.set_defaults(builder=build_motion_reel)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    try:
        job = args.builder(args)
        return execute_job(job, args)
    except KeyboardInterrupt:
        print("ERROR: interrupted; a submitted ComfyUI job may continue running", file=sys.stderr)
        return 130
    except PipelineError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"ERROR: unexpected {type(error).__name__}: {error}", file=sys.stderr)
        if getattr(args, "verbose", False):
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
