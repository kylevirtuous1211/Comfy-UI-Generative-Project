# Choose One API workflows

These files are executable ComfyUI API-format graphs used by the `local_installed` backend profile:

- `planning.api.json`: Qwen3.5 structured planning
- `qwen_image_2512.api.json`: keyframes and covers
- `qwen35_image_qc.api.json`: single-image QC
- `qwen35_comparison_qc.api.json`: four-choice comparison QC
- `wan22_5b_i2v.api.json`: per-choice Wan 2.2 TI2V animation
- `qwen35_video_qc.api.json`: bounded timestamp-contact-sheet motion QC
- `lanczos_video_upscale.api.json`: per-clip 1080 x 1920 scaling
- `ace15_audio.api.json`: music and best-effort sound effects
- `qwen35_final_qc.api.json`: bounded timestamp-contact-sheet final visual QC

The launcher deep-copies each graph, patches only bindings declared in the backend profile, validates node classes and model combo values through `/object_info`, and stores the exact queued graph and hash in the run directory.

To use different local models or custom nodes, export replacement graphs with ComfyUI's **Save (API Format)** command and map their semantic bindings in a copy of `backends.example.json`. Optional cleanup and interpolation stages have no local graph because the required model weights are not installed.
