# Local 3D Studio pipeline

This branch contains a local-first, review-gated image-to-3D workflow for ComfyUI:

```text
source image
  -> SAM 3.1 central-subject mask
  -> Stable Zero123 front / left / back / right review sheet
  -> optional Qwen Image Edit text feedback on the front reference
  -> regenerate and approve the multiview sheet
  -> Hunyuan3D 2.0 multiview shape
  -> local four-view color bake
  -> colored GLB
```

The pipeline adds no telemetry, upload, API call, or background network request. All inference and color projection run on this machine.

## Open ComfyUI

Start the local server:

```powershell
.\.venv\Scripts\python.exe main.py --listen 127.0.0.1 --port 8188 --preview-method auto
```

Open <http://127.0.0.1:8188>, select **Workflows**, and open the **3D Studio Local** folder.

## Review and feedback loop

Run these workflows in order:

1. **03 SAM Subject to Multiview Review**
   - Replace the source image.
   - Change **SAM subject description** to a short noun such as `character`, `animal`, `shoe`, or the subject name.
   - Run the graph and inspect the saved SAM mask, clean front reference, and 2x2 multiview sheet.
   - The final node saves the reference and sheet as one exact pair, then atomically publishes `output/3d_studio/review/latest_review_pair.json` for stage 04.
   - The sheet order is front / left / back / right: top-left / top-right / bottom-left / bottom-right.
2. **04 Text Feedback - Correct Front and Rerun Multiview**
   - **Load Latest Stage 03 Review Pair** automatically reads the last fully published reference and review sheet. There are no filenames to refresh or match.
   - Type concrete feedback in **TYPE FEEDBACK HERE**. Describe visible geometry errors: extra limbs, wrong markings, inconsistent proportions, raised appendages, or a bad silhouette.
   - Run the graph. It saves one corrected front reference using local Qwen Image Edit 2511.
   - Load that corrected front back into stage 03 and regenerate the review sheet. Repeat until the four views are acceptable.
3. **05 Approved Multiview to Colored GLB**
   - Select the approved stage 03 sheet in **Load Image (from Outputs)**.
   - Run only after reviewing all four quadrants.
   - Hunyuan creates the mesh, and **Bake Four-View Vertex Colors** projects the approved colors onto it before **Save GLB**.

Stage 05 intentionally remains a separate workflow. A generated sheet can look attractive while containing incompatible geometry; the pause prevents spending time on a predictably bad mesh.

Outputs are written below:

```text
output/3d_studio/review
output/3d_studio/feedback
output/3d_studio/approved
```

Durable copies of the current workflows, API payloads, guide, generator, and approved Sylveon sample are archived at:

```text
N:\2603056\ComfyUI\3D\2026-07-22
```

## Sylveon sample

The original reference is `input/sylveon_reference.png`. It is the Pokédex 700 HOME sprite from the [PokeAPI sprite repository](https://github.com/PokeAPI/sprites/blob/master/sprites/pokemon/other/home/700.png), used here as a local reconstruction sample.

Hunyuan can interpret Sylveon's raised feelers as duplicate ears. Failed duplicate-appendage experiments are kept outside the approved folder under `output/3d_studio/rejected`; the clean hand-authored fallback is:

```text
output/3d_studio/approved/sylveon_stylized.glb
output/3d_studio/approved/sylveon_stylized_preview.png
```

Regenerate it with Blender 5.1:

```powershell
& 'C:\Program Files\Blender Foundation\Blender 5.1\blender.exe' --background --python scripts\3d_studio\generate_sylveon.py
```

The stylized GLB is a colored quadruped with named parts: exactly two ears, four legs, one tail, two chest-level ribbon feelers, 36 mesh objects, and nine materials. It is provided so the branch has a clean Blender-ready Sylveon even when the local image-to-3D model produces duplicate appendages.

## Installed local models

- `models/checkpoints/sam3.1_multiplex_fp16.safetensors`
- `models/checkpoints/stable_zero123.ckpt`
- `models/checkpoints/hunyuan3d-dit-v2-mv_fp16.safetensors`
- `models/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors`
- `models/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors`
- `models/vae/qwen_image_vae.safetensors`

Model files are intentionally ignored by Git. Review each model license before copying this setup elsewhere.

## API automation

Matching `/prompt` payloads are under `api_payloads/3D_Studio`:

- `03_sam_to_multiview_review.json`
- `04_multiview_text_feedback.json`
- `05_approved_multiview_to_colored_glb.json`

The payloads use fixed seeds so feedback comparisons are meaningful. Update input filenames, subject description, feedback text, and output prefixes before automation. Run payload 03 before payload 04; the exact image pair flows through the local review manifest rather than numbered filename inputs.

The earlier one-pass and multi-subject prototypes remain only as API payloads 01 and 02 for automation compatibility. Their UI workflows were removed so **3D Studio Local** contains only the current review-gated pipeline. The multi-subject payload creates one centered GLB per selected subject; it does not semantically split one character into rig-ready components.

## Color and texture boundary

The local Hunyuan checkpoint produces geometry. Stage 05 adds Blender-visible, linear RGB `COLOR_0` vertex colors by projecting the approved four views onto the mesh. Qwen Image Edit is the local appearance and color-feedback model.

This is a color bake, not UV/PBR texture synthesis. The generated Hunyuan GLB does not include UV unwrapping, base-color texture images, roughness, metalness, normal maps, clean quad topology, rigging, or animation. Use the stylized Sylveon fallback when named material parts matter more than AI reconstruction.

## TripoAI v3.1

The installed ComfyUI build exposes Tripo v3.1 as `v3.1-20260211`, but it is hosted inference rather than a local checkpoint. It uploads references, requires Comfy/Tripo authentication and credits, and returns a downloaded GLB. It is not wired into this local pipeline because this repository's policy prohibits adding upload paths to the core workflow.

If a separate cloud comparison is desired later, review the [official Tripo v3.1 model page](https://developers.tripo3d.ai/en/models/v3-1), [image-to-model API](https://developers.tripo3d.ai/en/docs/generation-image-to-model/standard), costs, and data handling before explicitly authorizing an upload.

## Blender import

You can drag a `.glb` into Blender's 3D viewport. Blender may show an import confirmation depending on version. The menu path is **File > Import > glTF 2.0 (.glb/.gltf)**.

After import, apply scale with **Ctrl+A > Scale** before remeshing, sculpting, or rigging. Vertex-colored Hunyuan outputs display through the imported glTF color attribute; the stylized Sylveon uses ordinary named materials.
