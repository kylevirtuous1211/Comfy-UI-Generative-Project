# ComfyUI Fantasy Reel Studio

Six dependency-light nodes for planning and turning image batches into captioned vertical reels:

- **Fantasy Choose One Prompt** builds the strict topic-driven contract for a four-choice, 22-second production plan.
- **Fantasy Choose One Plan Parser** validates the rich plan and exposes prompts, names, captions, audio directions, cover data, and loop instructions without collapsing metadata.

- **Fantasy Reel LLM Prompt** builds a strict-JSON planning prompt for ComfyUI's native text-generation node.
- **Fantasy Reel Plan Parser** accepts plain JSON or a JSON Markdown fence and emits image prompts, matching titles, a music prompt, and video-motion prompts.
- **Fantasy Reel Frames** preserves every source image in the batch, applies deterministic Ken Burns motion, renders screen-locked wrapped captions, adds optional intro/outro cards, and joins scenes with cuts or fades.
- **Fantasy Reel Video Captions** renders deterministic, screen-locked timed captions over an existing IMAGE frame batch without changing frame count, resolution, or timing.

## Typical graph

1. Send **Fantasy Reel LLM Prompt** to your native `TextGenerate` node, then pass its text to **Fantasy Reel Plan Parser**.
2. Generate one image for each item in `prompts_json` and combine them into one IMAGE batch in story order.
3. Connect that batch and `titles_json` to **Fantasy Reel Frames**.
4. Connect `frames` and its `fps` output to ComfyUI's native `CreateVideo`, then use `SaveVideo`. Feed `music_prompt` to the soundtrack model in the larger workflow.

An empty `titles_json` array (`[]`) intentionally disables per-image captions. Otherwise it must contain exactly one string per input image. Intro and outro scenes reuse the first and last image, respectively. The 16 GiB frame-tensor safety limit catches settings that would likely exhaust memory before rendering.

## Timed video captions

Use **Fantasy Reel Video Captions** after decoding, scaling, and batching motion clips, and before `CreateVideo`. Set `fps` to the actual frame-batch rate. `captions_json` must be a JSON array; each object requires non-empty `text`, numeric `start_seconds`, and numeric `end_seconds`, and may set `anchor` to `top`, `center`, or `bottom` plus `y_percent` from 0 to 100.

```json
[
  {
    "text": "THE MOONGLASS LINE",
    "start_seconds": 0.18,
    "end_seconds": 1.5,
    "anchor": "top",
    "y_percent": 14.5
  }
]
```

Caption intervals are start-inclusive and end-exclusive, and `end_seconds` cannot exceed the decoded batch duration. Text wraps automatically within 88 percent of the frame width. Font, size, fill, stroke, shadow, and fade controls apply to every caption in one node. Chain multiple caption nodes when different timed elements need different typography—for example, a Cinzel Decorative title followed by an Archivo Black CTA, as demonstrated in workflow 15. An empty JSON array passes the input frames through unchanged. The node keeps the original frame count and uses the same 16 GiB output-tensor safety limit as the reel renderer.

## Fonts

The `fonts/` directory includes eight SIL Open Font License 1.1 families and a family-specific license file for each binary. The set covers decorative fantasy, blackletter, bold block, pixel, and Traditional Chinese typography. Restart ComfyUI after adding or removing a direct `.ttf` child; **Pillow Default** is always available. `.otf`, font collections, and paths outside this package are intentionally ignored.

## Verified model downloader

`download_models.py` is an explicit command-line helper for the preview, 48 GB quality, and optional LTX tiers. It queries the model repository's LFS metadata, verifies byte count and SHA-256, and only then atomically installs the file into the matching ComfyUI model directory. It never runs when ComfyUI imports this custom node.

```powershell
.\.venv\Scripts\python.exe custom_nodes\ComfyUI-FantasyReelStudio\download_models.py --tier quality
```

The optional `--tier ltx` models use the LTX-2 Community License; review that license before downloading or using them commercially. Use `--list` to inspect every model key and target.

The runtime nodes require no packages beyond ComfyUI's existing PyTorch, NumPy, and Pillow stack. The standalone downloader uses the `huggingface_hub` package already included with this ComfyUI installation.
