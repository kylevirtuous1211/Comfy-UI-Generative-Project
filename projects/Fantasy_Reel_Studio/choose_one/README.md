# Fantasy Choose One pipeline

This package generates original four-choice fantasy reels from a configurable topic. It is fixed to a 22-second, 9:16 delivery at 1080 x 1920. There is no dialogue, recap, final grid, `A, B, C, or D?`, or spoken outro.

Every run asks the planner for four new, balanced choices. Bedrooms and other choice lists are not hard-coded. Characters must be original mystical non-humans or clearly stylized cute anime characters; photorealistic or live-action humans are rejected.

## Timeline

| Time | Content |
| --- | --- |
| 0.0-1.2s | Topic-specific hook over the strongest moving visual |
| 1.2-5.5s | Choice 1 |
| 5.5-9.8s | Choice 2 |
| 9.8-14.1s | Choice 3 |
| 14.1-18.4s | Choice 4 |
| 18.4-22.0s | Three- or four-word comment CTA and loop transition |

The planner produces both hook forms and selects the configured style:

- Identity: `Which [topic] fits you?`
- Commitment: `Choose your forever [topic].`

## Included files

```text
projects/Fantasy_Reel_Studio/choose_one/
  choose_one.py
  config.example.json
  backends.local.example.json
  backends.example.json
  prompts/
  schemas/plan.schema.json
  workflows/api/
  tests/test_choose_one.py

user/default/workflows/Fantasy Reel Studio/
  17 Choose One - Production Controller.json
```

`17 Choose One - Production Controller.json` is the importable UI controller for editing and inspecting the planner contract and labeled stages. Generation and regeneration loops run through the included API graphs and Python launcher. `backends.local.example.json` is a complete profile for the models already installed under `C:\Users\2603056\Desktop\ComfyUI\models`. `backends.example.json` is a portable adapter template for different models or custom nodes. The launcher does not download models or add telemetry.

## Local setup

The video project lives in `C:\Users\2603056\Desktop\ComfyUI-video` on `devel/video`. Its model placeholders are intentionally not duplicated. Start that worktree against the shared model directory:

```powershell
Set-Location C:\Users\2603056\Desktop\ComfyUI-video
C:\Users\2603056\Desktop\ComfyUI\.venv\Scripts\python.exe .\main.py --listen 127.0.0.1 --port 8190 --disable-auto-launch --models-directory C:\Users\2603056\Desktop\ComfyUI\models
```

Set `server.url` in the launcher config to `http://127.0.0.1:8190`. This keeps the video worktree separate from a main ComfyUI instance on port 8188.

In a second terminal, copy the creative configuration if you want to edit it:

```powershell
Copy-Item .\projects\Fantasy_Reel_Studio\choose_one\config.example.json .\projects\Fantasy_Reel_Studio\choose_one\config.json
```

The example config already selects `local_installed`. Change `project.topic` for concepts such as `fantasy worlds`, `magical swords`, `fantasy jobs`, `magical hobbies`, `superpowers`, `fantasy companions`, or `magical homes`.

## Commands

Check configuration and workflow files without contacting ComfyUI:

```powershell
C:\Users\2603056\Desktop\ComfyUI\.venv\Scripts\python.exe .\projects\Fantasy_Reel_Studio\choose_one\choose_one.py --config .\projects\Fantasy_Reel_Studio\choose_one\config.json --dry-run
```

Check the running server, custom nodes, workflow inputs, and model filenames without queuing generation:

```powershell
C:\Users\2603056\Desktop\ComfyUI\.venv\Scripts\python.exe .\projects\Fantasy_Reel_Studio\choose_one\choose_one.py --config .\projects\Fantasy_Reel_Studio\choose_one\config.json --validate-only
```

Generate one complete video with a topic override:

```powershell
C:\Users\2603056\Desktop\ComfyUI\.venv\Scripts\python.exe .\projects\Fantasy_Reel_Studio\choose_one\choose_one.py --config .\projects\Fantasy_Reel_Studio\choose_one\config.json --topic "magical swords"
```

Use `--base-seed 12345` to reproduce a seed family. `--plan path\to\plan.json` reuses only an already validated plan. To resume its approved keyframes as well, provide both the plan and source run:

```powershell
C:\Users\2603056\Desktop\ComfyUI\.venv\Scripts\python.exe .\projects\Fantasy_Reel_Studio\choose_one\choose_one.py --config .\projects\Fantasy_Reel_Studio\choose_one\config.json --topic "magical swords" --base-seed 12345 --plan .\output\ChooseOne\Runs\<source-run>\plan.json --resume-images-from .\output\ChooseOne\Runs\<source-run>
```

Image resume requires the same topic, base seed, and parsed plan, plus accepted source QC and matching artifact checksums.

Generated deliverables are written to:

```text
output/ChooseOne/Runs/<run-id>/deliverables/choose_one.mp4
output/ChooseOne/Runs/<run-id>/deliverables/cover.png
```

## Installed local profile

| Stage | Local implementation |
| --- | --- |
| Planning and QC | Qwen3.5 9B |
| Keyframes and cover | Qwen Image 2512 |
| Image-to-video | Wan 2.2 TI2V 5B |
| Music and best-effort effects | ACE-Step 1.5 XL |
| Upscale | ComfyUI Lanczos scale |
| Final edit | Local FFmpeg H.264/AAC assembly |

The installed profile disables interpolation and temporal cleanup because no local RIFE/FILM or cleanup weights are installed. The portable adapter contract supports those stages when a suitable API workflow is supplied. Upscaling uses a deterministic Lanczos fallback rather than pretending a learned upscale model is present. ACE-Step is optimized for music, so its per-choice sound effects are best-effort; replace the `sound_effect` adapter with a dedicated local SFX workflow when available.

## Backend adapter contract

Each stage maps semantic values to an immutable ComfyUI API-format graph. The launcher patches only declared bindings and preserves the exact queued graph and its hash. Required runtime bindings are:

| Stage | Required bindings |
| --- | --- |
| `planning` | `prompt`, `seed` |
| `image`, `cover` | `prompt`, `negative_prompt`, `seed`, `width`, `height`, `filename_prefix` |
| `image_qc` | `prompt`, `image`, `seed` |
| `comparison_qc` | `prompt`, `image_1` through `image_4`, `seed` |
| `video` | `prompt`, `negative_prompt`, `image`, `seed`, `width`, `height`, `fps`, `duration_seconds`, `frame_count`, `filename_prefix` |
| `video_qc`, `final_qc` | `prompt`, bounded contact-sheet `image`, `seed` |
| `temporal_cleanup` | `video`, `seed`, source and target fps, target size, `filename_prefix` |
| `interpolation` | cleanup bindings plus `target_fps` |
| `upscale` | `video`, source fps, target size, `filename_prefix` |
| `music`, `sound_effect` | `prompt`, `seed`, `duration_seconds`, `filename_prefix` |

Preflight checks all enabled node classes, node ids, input names, and model combo values against `/object_info` before a job is queued. Missing requirements are reported together. Pending and running prompts are cancelled if the launcher is interrupted.

## Quality control

The default run creates four deterministic image candidates per choice and two motion candidates per accepted keyframe. Image, cross-choice, motion, cover, and final-video checks use strict JSON score contracts from `prompts/`. Video checks use small, timestamped contact sheets extracted locally instead of decoding an entire clip into a ComfyUI image tensor. A malformed QC response is retried with a deterministic new evaluator seed before the run fails. Hard failures include unstable geometry, deformation, flicker, camera jumps, unintended text, duplicated objects, excessive motion, unclear subjects, similar choices, uncontrolled morphing, scene changes, photorealistic humans, and copyrighted characters.

Rejected candidates remain in the run manifest. Corrective feedback is applied to the next seed round, while accepted choices are preserved. A failed final QC result is retained as failed and is not silently presented as approved.

## Editing and preservation

The final editor enforces the six timeline boundaries, overlays the selected hook, four choice names, and comment CTA, mixes an instrumental track and per-choice effects, and creates the configured loop transition. It exports H.264/yuv420p with AAC, verifies the video stream is exactly 22 seconds and 1080 x 1920, and checks that audio spans the reel.

Each run preserves the source and resolved configuration, backend profile, validated plan, prompt attempts, seeds, candidates, QC decisions, Comfy prompt/history ids, queued API graphs, workflow hashes, captions, FFmpeg command and log, media probe, checksums, final MP4, and cover.
