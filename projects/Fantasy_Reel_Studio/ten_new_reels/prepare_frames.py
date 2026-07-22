#!/usr/bin/env python3
"""Split the ten generated storyboard sheets into delivery-ready reel cards."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps


PROJECT_DIR = Path(__file__).resolve().parent
COMFY_ROOT = PROJECT_DIR.parents[2]
DEFAULT_MANIFEST = PROJECT_DIR / "production.json"
DEFAULT_SHEETS = PROJECT_DIR / "sheets"
DEFAULT_INPUT = COMFY_ROOT / "input" / "Fantasy_Reel_Studio" / "Ten_New_Reels"
DEFAULT_QC = COMFY_ROOT / "output" / "Final_Videos" / "Ten_New_Reels"
TARGET_SIZE = (720, 1280)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--sheets", type=Path, default=DEFAULT_SHEETS)
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--qc-dir", type=Path, default=DEFAULT_QC)
    return parser.parse_args()


def load_reels(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    reels = data.get("reels")
    if not isinstance(reels, list) or len(reels) != 10:
        raise ValueError("production manifest must contain exactly ten reels")
    return reels


def panel_ranges(image: Image.Image) -> list[tuple[int, int]]:
    pixels = np.asarray(image)
    neutral_bright = (pixels.min(axis=2) >= 220) & (np.ptp(pixels, axis=2) <= 20)
    divider_columns = np.flatnonzero(neutral_bright.mean(axis=0) > 0.75)
    groups: list[list[int]] = []
    for column in divider_columns:
        if not groups or column > groups[-1][-1] + 1:
            groups.append([int(column)])
        else:
            groups[-1].append(int(column))

    width = image.width
    groups = [
        group
        for group in groups
        if width * 0.2 < sum(group) / len(group) < width * 0.8
    ]
    if len(groups) >= 2:
        first = min(groups, key=lambda group: abs(sum(group) / len(group) - width / 3))
        second = min(groups, key=lambda group: abs(sum(group) / len(group) - 2 * width / 3))
        if first[-1] < second[0]:
            return [(0, first[0]), (first[-1] + 1, second[0]), (second[-1] + 1, width)]

    return [(round(index * width / 3), round((index + 1) * width / 3)) for index in range(3)]


def split_sheet(path: Path) -> list[Image.Image]:
    with Image.open(path) as source:
        image = source.convert("RGB")
    width, height = image.size
    if width / height < 1.25:
        raise ValueError(f"storyboard sheet is not landscape: {path} ({width}x{height})")

    cards = []
    for left, right in panel_ranges(image):
        panel = image.crop((left, 0, right, height))
        cards.append(ImageOps.fit(panel, TARGET_SIZE, Image.Resampling.LANCZOS))
    return cards


def save_contact_sheet(cards: list[Image.Image], path: Path) -> None:
    preview_size = (270, 480)
    contact = Image.new("RGB", (preview_size[0] * 3, preview_size[1]), "#101522")
    for index, card in enumerate(cards):
        contact.paste(card.resize(preview_size, Image.Resampling.LANCZOS), (index * preview_size[0], 0))
    contact.save(path, quality=95)


def main() -> int:
    args = parse_args()
    reels = load_reels(args.manifest.resolve())
    args.input_dir.mkdir(parents=True, exist_ok=True)
    args.qc_dir.mkdir(parents=True, exist_ok=True)

    for reel in reels:
        reel_id = str(reel["id"])
        sheet_path = args.sheets.resolve() / str(reel["sheet_file"])
        if not sheet_path.is_file():
            raise FileNotFoundError(f"missing storyboard sheet for reel {reel_id}: {sheet_path}")
        cards = split_sheet(sheet_path)
        for index, card in enumerate(cards, start=1):
            output = args.input_dir.resolve() / f"Reel_{reel_id}_Card_{index:02d}.png"
            card.save(output, compress_level=6)
        save_contact_sheet(cards, args.qc_dir.resolve() / f"QC_Reel_{reel_id}_Storyboard.png")
        print(f"Prepared reel {reel_id}: {sheet_path.name} -> 3 cards")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
