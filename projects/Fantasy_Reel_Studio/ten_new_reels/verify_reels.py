#!/usr/bin/env python3
"""Verify the ten final MP4s and create release/QC artifacts."""

from __future__ import annotations

import hashlib
import json
from itertools import combinations
from pathlib import Path

import av
from PIL import Image, ImageDraw, ImageFont


PROJECT_DIR = Path(__file__).resolve().parent
COMFY_ROOT = PROJECT_DIR.parents[2]
VIDEO_DIR = COMFY_ROOT / "output" / "Final_Videos" / "Ten_New_Reels"
MANIFEST_PATH = PROJECT_DIR / "production.json"
RELEASE_PATH = PROJECT_DIR / "release_manifest.json"
FONT_PATH = COMFY_ROOT / "custom_nodes" / "ComfyUI-FantasyReelStudio" / "fonts" / "ArchivoBlack-Regular.ttf"
SAMPLE_FRAMES = (24, 120, 216)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def difference_hash(image: Image.Image) -> int:
    gray = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = gray.tobytes()
    value = 0
    for row in range(8):
        for column in range(8):
            value = (value << 1) | (pixels[row * 9 + column] > pixels[row * 9 + column + 1])
    return value


def inspect_video(path: Path) -> tuple[dict, list[Image.Image]]:
    with av.open(str(path)) as container:
        video = container.streams.video[0]
        audio = container.streams.audio[0]
        duration = float(container.duration / av.time_base)
        samples: dict[int, Image.Image] = {}
        frame_count = 0
        for frame_count, frame in enumerate(container.decode(video=0), start=1):
            index = frame_count - 1
            if index in SAMPLE_FRAMES:
                samples[index] = frame.to_image().convert("RGB")

        metadata = {
            "duration_seconds": round(duration, 6),
            "video_codec": video.codec_context.name,
            "video_profile": video.codec_context.profile,
            "pixel_format": video.codec_context.format.name,
            "width": video.codec_context.width,
            "height": video.codec_context.height,
            "fps": float(video.average_rate),
            "decoded_frames": frame_count,
            "audio_codec": audio.codec_context.name,
            "audio_sample_rate": audio.codec_context.sample_rate,
            "audio_channels": audio.codec_context.channels,
        }

    with av.open(str(path)) as container:
        decoded_audio_samples = sum(frame.samples for frame in container.decode(audio=0))
    metadata["decoded_audio_seconds"] = round(
        decoded_audio_samples / metadata["audio_sample_rate"], 6
    )

    expected = {
        "video_codec": "h264",
        "pixel_format": "yuv420p",
        "width": 720,
        "height": 1280,
        "fps": 24.0,
        "decoded_frames": 288,
        "audio_codec": "aac",
        "audio_sample_rate": 48000,
        "audio_channels": 2,
    }
    for key, value in expected.items():
        if metadata[key] != value:
            raise ValueError(f"{path.name}: expected {key}={value!r}, got {metadata[key]!r}")
    if abs(metadata["duration_seconds"] - 12.0) > 0.02:
        raise ValueError(f"{path.name}: expected 12 seconds, got {metadata['duration_seconds']}")
    if metadata["decoded_audio_seconds"] < 11.95:
        raise ValueError(f"{path.name}: audio ends early at {metadata['decoded_audio_seconds']} seconds")
    if len(samples) != len(SAMPLE_FRAMES):
        raise ValueError(f"{path.name}: could not decode all three QC sample frames")
    return metadata, [samples[index] for index in SAMPLE_FRAMES]


def save_reel_contact(reel_id: str, samples: list[Image.Image]) -> None:
    size = (270, 480)
    contact = Image.new("RGB", (size[0] * 3, size[1]), "#101522")
    for index, sample in enumerate(samples):
        contact.paste(sample.resize(size, Image.Resampling.LANCZOS), (index * size[0], 0))
    contact.save(VIDEO_DIR / f"QC_Reel_{reel_id}_Final.png", compress_level=6)


def save_overview(reels: list[dict], middle_frames: list[Image.Image]) -> None:
    cell = (180, 320)
    label_height = 32
    overview = Image.new("RGB", (cell[0] * 5, (cell[1] + label_height) * 2), "#0C1220")
    draw = ImageDraw.Draw(overview)
    font = ImageFont.truetype(str(FONT_PATH), 13)
    for index, (reel, frame) in enumerate(zip(reels, middle_frames)):
        x = index % 5 * cell[0]
        y = index // 5 * (cell[1] + label_height)
        overview.paste(frame.resize(cell, Image.Resampling.LANCZOS), (x, y))
        draw.text((x + 6, y + cell[1] + 8), f"REEL {reel['id']}", font=font, fill="#F4E8C1")
    overview.save(VIDEO_DIR / "QC_Ten_Reels_Final_Overview.jpg", quality=94)


def main() -> int:
    production = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    reels = production["reels"]
    if len(reels) != 10:
        raise ValueError("production manifest must contain exactly ten reels")

    release_entries = []
    middle_frames = []
    hashes = []
    for reel in reels:
        matches = sorted(VIDEO_DIR.glob(f"Reel_{reel['id']}_{reel['slug']}_*.mp4"))
        if not matches:
            raise FileNotFoundError(f"missing final MP4 for reel {reel['id']}")
        path = matches[-1]
        metadata, samples = inspect_video(path)
        save_reel_contact(reel["id"], samples)
        middle_frames.append(samples[1])
        hashes.append(difference_hash(samples[1]))
        release_entries.append(
            {
                "id": reel["id"],
                "title": reel["title"],
                "style": reel["style"],
                "subject": reel["subject"],
                "file": path.relative_to(COMFY_ROOT).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
                **metadata,
            }
        )

    save_overview(reels, middle_frames)
    distances = [(left ^ right).bit_count() for left, right in combinations(hashes, 2)]
    release = {
        "project": production["project"],
        "creative_rule": production["creative_rule"],
        "reel_count": len(release_entries),
        "minimum_middle_frame_dhash_distance": min(distances),
        "reels": release_entries,
    }
    RELEASE_PATH.write_text(json.dumps(release, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Verified {len(release_entries)} reels; minimum middle-frame dHash distance: {min(distances)}")
    for entry in release_entries:
        print(f"{entry['id']}  {entry['duration_seconds']:.3f}s  {entry['decoded_frames']}f  {entry['file']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
