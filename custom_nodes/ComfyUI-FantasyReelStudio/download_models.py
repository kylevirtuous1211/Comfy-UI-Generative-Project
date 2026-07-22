"""Verified model downloader for the Fantasy Reel Studio workflows.

Run this file explicitly; importing the custom node never performs network I/O.
Downloads go through Hugging Face's cache, are checked against the repository's
LFS size and SHA-256, and only then replace the corresponding ComfyUI model.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download


COMFY_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class ModelSpec:
    key: str
    tiers: frozenset[str]
    repo: str
    filename: str
    target: str


MODELS = (
    # Fast preview tier.
    ModelSpec(
        "flux2-klein-4b",
        frozenset({"preview"}),
        "Comfy-Org/flux2-klein",
        "split_files/diffusion_models/flux-2-klein-4b.safetensors",
        "models/diffusion_models/flux-2-klein-4b.safetensors",
    ),
    ModelSpec(
        "qwen3-4b",
        frozenset({"preview"}),
        "Comfy-Org/flux2-klein",
        "split_files/text_encoders/qwen_3_4b.safetensors",
        "models/text_encoders/qwen_3_4b.safetensors",
    ),
    ModelSpec(
        "flux2-klein-vae",
        frozenset({"preview"}),
        "Comfy-Org/flux2-klein",
        "split_files/vae/flux2-vae.safetensors",
        "models/vae/flux2-vae.safetensors",
    ),
    ModelSpec(
        "ace-step-aio-preview",
        frozenset({"preview"}),
        "Comfy-Org/ace_step_1.5_ComfyUI_files",
        "checkpoints/ace_step_1.5_turbo_aio.safetensors",
        "models/checkpoints/ace_step_1.5_turbo_aio.safetensors",
    ),
    ModelSpec(
        "wan22-ti2v-5b",
        frozenset({"preview"}),
        "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
        "split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors",
        "models/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors",
    ),
    ModelSpec(
        "wan-umt5",
        frozenset({"preview", "quality"}),
        "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
        "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        "models/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
    ),
    ModelSpec(
        "wan22-5b-vae",
        frozenset({"preview"}),
        "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
        "split_files/vae/wan2.2_vae.safetensors",
        "models/vae/wan2.2_vae.safetensors",
    ),
    # 48 GB quality tier.
    ModelSpec(
        "qwen-image-2512-fp8",
        frozenset({"quality"}),
        "Comfy-Org/Qwen-Image_ComfyUI",
        "split_files/diffusion_models/qwen_image_2512_fp8_e4m3fn.safetensors",
        "models/diffusion_models/qwen_image_2512_fp8_e4m3fn.safetensors",
    ),
    ModelSpec(
        "qwen-image-encoder",
        frozenset({"quality"}),
        "Comfy-Org/Qwen-Image_ComfyUI",
        "split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors",
        "models/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors",
    ),
    ModelSpec(
        "qwen-image-vae",
        frozenset({"quality"}),
        "Comfy-Org/Qwen-Image_ComfyUI",
        "split_files/vae/qwen_image_vae.safetensors",
        "models/vae/qwen_image_vae.safetensors",
    ),
    ModelSpec(
        "qwen-image-edit-2511-fp8mixed",
        frozenset({"quality"}),
        "Comfy-Org/Qwen-Image-Edit_ComfyUI",
        "split_files/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors",
        "models/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors",
    ),
    ModelSpec(
        "qwen35-9b-bf16",
        frozenset({"quality"}),
        "Comfy-Org/Qwen3.5",
        "text_encoders/qwen3.5_9b_bf16.safetensors",
        "models/text_encoders/qwen3.5_9b_bf16.safetensors",
    ),
    ModelSpec(
        "wan22-i2v-high-14b-fp8",
        frozenset({"quality"}),
        "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
        "split_files/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
        "models/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
    ),
    ModelSpec(
        "wan22-i2v-low-14b-fp8",
        frozenset({"quality"}),
        "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
        "split_files/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
        "models/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
    ),
    ModelSpec(
        "wan21-vae",
        frozenset({"quality"}),
        "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
        "split_files/vae/wan_2.1_vae.safetensors",
        "models/vae/wan_2.1_vae.safetensors",
    ),
    ModelSpec(
        "ace-step-xl-turbo",
        frozenset({"quality"}),
        "Comfy-Org/ace_step_1.5_ComfyUI_files",
        "split_files/diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors",
        "models/diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors",
    ),
    ModelSpec(
        "ace-step-qwen-4b",
        frozenset({"quality"}),
        "Comfy-Org/ace_step_1.5_ComfyUI_files",
        "split_files/text_encoders/qwen_4b_ace15.safetensors",
        "models/text_encoders/qwen_4b_ace15.safetensors",
    ),
    ModelSpec(
        "ace-step-qwen-06b",
        frozenset({"quality"}),
        "Comfy-Org/ace_step_1.5_ComfyUI_files",
        "split_files/text_encoders/qwen_0.6b_ace15.safetensors",
        "models/text_encoders/qwen_0.6b_ace15.safetensors",
    ),
    ModelSpec(
        "ace-step-vae",
        frozenset({"quality"}),
        "Comfy-Org/ace_step_1.5_ComfyUI_files",
        "split_files/vae/ace_1.5_vae.safetensors",
        "models/vae/ace_1.5_vae.safetensors",
    ),
    # Optional newer LTX branch. Review the LTX-2 Community License before use.
    ModelSpec(
        "ltx23-dev-fp8",
        frozenset({"ltx"}),
        "Lightricks/LTX-2.3-fp8",
        "ltx-2.3-22b-dev-fp8.safetensors",
        "models/checkpoints/ltx-2.3-22b-dev-fp8.safetensors",
    ),
    ModelSpec(
        "ltx23-gemma-fp4",
        frozenset({"ltx"}),
        "Comfy-Org/ltx-2",
        "split_files/text_encoders/gemma_3_12B_it_fp4_mixed.safetensors",
        "models/text_encoders/gemma_3_12B_it_fp4_mixed.safetensors",
    ),
    ModelSpec(
        "ltx23-distilled-lora",
        frozenset({"ltx"}),
        "Comfy-Org/ltx-2.3",
        "split_files/loras/ltx_2.3_22b_distilled_1.1_lora_dynamic_fro09_avg_rank_111_bf16.safetensors",
        "models/loras/ltx_2.3_22b_distilled_1.1_lora_dynamic_fro09_avg_rank_111_bf16.safetensors",
    ),
    ModelSpec(
        "ltx23-x2-upscaler",
        frozenset({"ltx"}),
        "Lightricks/LTX-2.3",
        "ltx-2.3-spatial-upscaler-x2-1.1.safetensors",
        "models/latent_upscale_models/ltx-2.3-spatial-upscaler-x2-1.1.safetensors",
    ),
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(16 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def remote_metadata(api: HfApi, spec: ModelSpec) -> tuple[int, str]:
    info = api.model_info(spec.repo, files_metadata=True)
    sibling = next((item for item in info.siblings if item.rfilename == spec.filename), None)
    if sibling is None or sibling.size is None or sibling.lfs is None:
        raise RuntimeError(f"Missing LFS metadata for {spec.repo}/{spec.filename}")
    if isinstance(sibling.lfs, dict):
        expected_sha = sibling.lfs["sha256"]
    else:
        expected_sha = sibling.lfs.sha256
    return int(sibling.size), str(expected_sha).lower()


def install(api: HfApi, spec: ModelSpec) -> None:
    target = (COMFY_ROOT / spec.target).resolve()
    expected_size, expected_sha = remote_metadata(api, spec)
    if target.is_file() and target.stat().st_size == expected_size:
        current_sha = sha256(target)
        if current_sha == expected_sha:
            print(f"VERIFIED {spec.key}: {target}", flush=True)
            return
        print(f"REPLACING {spec.key}: SHA mismatch at {target}", flush=True)
    elif target.exists():
        print(f"REPLACING {spec.key}: size/type mismatch at {target}", flush=True)

    print(
        f"DOWNLOADING {spec.key}: {expected_size / 1024**3:.2f} GiB from {spec.repo}",
        flush=True,
    )
    cached = Path(hf_hub_download(repo_id=spec.repo, filename=spec.filename)).resolve()
    if cached.stat().st_size != expected_size:
        raise RuntimeError(
            f"Downloaded size mismatch for {spec.key}: {cached.stat().st_size} != {expected_size}"
        )
    downloaded_sha = sha256(cached)
    if downloaded_sha != expected_sha:
        raise RuntimeError(
            f"Downloaded SHA mismatch for {spec.key}: {downloaded_sha} != {expected_sha}"
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.verified")
    if temporary.exists():
        temporary.unlink()
    try:
        os.link(cached, temporary)
    except OSError:
        shutil.copy2(cached, temporary)
    os.replace(temporary, target)
    print(f"INSTALLED {spec.key}: {target}", flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tier",
        action="append",
        choices=("preview", "quality", "ltx"),
        help="Install one or more tiers. Defaults to quality.",
    )
    parser.add_argument(
        "--only",
        nargs="*",
        help="Install only the named model keys; this overrides --tier.",
    )
    parser.add_argument("--list", action="store_true", help="List model keys and exit.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.list:
        for spec in MODELS:
            print(f"{spec.key:32} {','.join(sorted(spec.tiers)):16} {spec.target}")
        return

    if args.only:
        requested = set(args.only)
        selected = [spec for spec in MODELS if spec.key in requested]
        missing = requested - {spec.key for spec in selected}
        if missing:
            raise SystemExit(f"Unknown model key(s): {', '.join(sorted(missing))}")
    else:
        tiers = set(args.tier or ("quality",))
        selected = [spec for spec in MODELS if spec.tiers & tiers]

    api = HfApi()
    for index, spec in enumerate(selected, start=1):
        print(f"[{index}/{len(selected)}] {spec.key}", flush=True)
        install(api, spec)


if __name__ == "__main__":
    main()
