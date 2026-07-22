# Local 3D Studio pipeline

This branch contains a local-first ComfyUI prototype inspired by the image-first workflow in 3D AI Studio. The current milestone turns one front reference image into generated left, back, and right views, uses all four views to create a Hunyuan3D mesh, previews it, and saves a Blender-readable GLB.

```text
front image
  -> Stable Zero123 turnaround (left / back / right)
  -> Hunyuan3D 2.0 multiview shape generation
  -> voxel decode
  -> surface mesh
  -> GLB preview and export
```

Everything runs locally. The workflow adds no custom nodes, dependencies, telemetry, uploads, or background network requests.

## Run the workflow

1. Start ComfyUI:

   ```powershell
   .\.venv\Scripts\python.exe main.py --preview-method auto
   ```

2. Open <http://127.0.0.1:8188>.
3. In **Workflows**, open **3D Studio Local / 01 Image to 3D - Stable Zero123 + Hunyuan3D**.
4. Replace the image in **Front reference — replace this image**.
5. Click **Run**.

Generated views are saved under `output/3d_studio`. The final mesh is saved there as `asset_*.glb` and appears in the Save GLB node's interactive preview.

To iterate on the turnaround before spending time on geometry, temporarily mute the **Preview and save Blender-ready GLB** node. ComfyUI will then execute only the Save Image branch. Unmute Save GLB when the three generated views look coherent.

On the installed RTX 6000 Ada, the validated sample completed the uncached multiview stage in about 23 seconds and the complete geometry/export graph in roughly two minutes.

## Choose a good input

- Use one centered object with a clean silhouette.
- Prefer a square image and a plain or transparent background.
- Use a straight-on front view when possible.
- Avoid cropped parts, busy scenery, and heavy perspective distortion.

Stable Zero123 invents surfaces it cannot see. Inspect the saved turnaround before trusting the mesh. If the object's sides are reversed, swap the left and right `ImageFromBatch` connections before rerunning Hunyuan3D.

## Installed models

The validated workflow uses:

- [`stable_zero123.ckpt`](https://huggingface.co/stabilityai/stable-zero123/blob/main/stable_zero123.ckpt) at `models/checkpoints/stable_zero123.ckpt`
- [`hunyuan3d-dit-v2-mv_fp16.safetensors`](https://huggingface.co/Comfy-Org/hunyuan3D_2.0_repackaged/blob/main/split_files/hunyuan3d-dit-v2-mv_fp16.safetensors) at `models/checkpoints/hunyuan3d-dit-v2-mv_fp16.safetensors`

Both checkpoints are already installed in this workspace and are intentionally not committed to Git. On a clean setup, review their model licenses and download them manually to the paths above.

## API automation

[`api_payloads/3D_Studio/01_image_to_3d_hunyuan.json`](api_payloads/3D_Studio/01_image_to_3d_hunyuan.json) is the same graph in ComfyUI's `/prompt` format. Put the referenced image in `input`, update node `1` if its filename differs, and POST the JSON body to `http://127.0.0.1:8188/prompt`.

The API payload uses fixed seeds for reproducible validation. Change the `seed` values on nodes `4` and `18` when you want new views or geometry.

## Current boundary

This milestone produces raw geometry, not a production-ready asset. The Hunyuan3D path does not currently create UVs, textures, PBR maps, clean quad topology, rigging, or animation. Expect to clean the mesh in Blender before final use.

The next useful milestones are deliberately separate:

1. Add optional local background removal and text-to-reference-image preparation.
2. Add mesh cleanup, target face count, UV unwrap, and texture baking.
3. Add local texture projection and optional base-color, roughness, metalness, and normal maps.
4. Add GLB/OBJ/STL export presets and before/after mesh comparison.

This ordering follows 3D AI Studio's own image-first guidance while keeping each ComfyUI stage replaceable. Their public references are the [recommended workflow](https://docs.3daistudio.com/3d-generation/recommended-workflow), [Flow overview](https://docs.3daistudio.com/flow/overview), [remesh stage](https://docs.3daistudio.com/processing/remesh), and [texture stage](https://docs.3daistudio.com/textures/texture-generator).

## Blender import

In Blender, choose **File → Import → glTF 2.0 (.glb/.gltf)** and select the generated GLB. Scale it as needed, then apply scale with **Ctrl+A → Scale** before remeshing or sculpt cleanup.
