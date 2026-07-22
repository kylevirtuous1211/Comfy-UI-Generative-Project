# Local 3D Studio pipeline

This branch contains two local-first ComfyUI prototypes inspired by the image-first workflow in 3D AI Studio. The first turns one front reference into a Hunyuan3D mesh. The second selects multiple subjects from one image and exports a separate GLB for each one.

```text
front image
  -> Stable Zero123 turnaround (left / back / right)
  -> Hunyuan3D 2.0 multiview shape generation
  -> voxel decode
  -> surface mesh
  -> GLB preview and export
```

Everything runs locally, with no added dependency, telemetry, upload, or background network request. The multi-subject workflow adds one small crop node; every model and generation stage remains on existing ComfyUI nodes.

## Run the workflow

1. Start ComfyUI:

   ```powershell
   .\.venv\Scripts\python.exe main.py --preview-method auto
   ```

2. Open <http://127.0.0.1:8188>.
3. In **Workflows**, open **3D Studio Local / 01 Image to 3D - Stable Zero123 + Hunyuan3D**.
4. The bundled sample is Sylveon. Replace the image in **Front reference - replace this image** when generating another subject.
5. Click **Run**.

Generated views are saved under `output/3d_studio`. The bundled sample writes `sylveon_multiview_*.png` and `sylveon_*.glb`; change the two filename prefixes when generating another subject. The final mesh also appears in the Save GLB node's interactive preview.

The bundled `input/sylveon_reference.png` is the Pokédex 700 HOME sprite from the [PokeAPI sprite repository](https://github.com/PokeAPI/sprites/blob/master/sprites/pokemon/other/home/700.png), used here as a local reconstruction sample.

To iterate on the turnaround before spending time on geometry, temporarily mute the **Preview and save Blender-ready GLB** node. ComfyUI will then execute only the Save Image branch. Unmute Save GLB when the three generated views look coherent.

On the installed RTX 6000 Ada, the validated Sylveon sample completed the full uncached graph in about 43 seconds.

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

[`api_payloads/3D_Studio/01_image_to_3d_hunyuan.json`](api_payloads/3D_Studio/01_image_to_3d_hunyuan.json) is the same graph in ComfyUI's `/prompt` format. It uses `input/sylveon_reference.png` by default. Put another reference in `input`, update node `1` and the output prefixes if needed, then POST the JSON body to `http://127.0.0.1:8188/prompt`.

The API payload uses fixed seeds for reproducible validation. Change the `seed` values on nodes `4` and `18` when you want new views or geometry.

## Multiple subjects to separate GLBs

Open **3D Studio Local / 02 Image to Subject GLBs - Multi-Subject Multiview Hunyuan3D** for the batch pipeline:

```text
source image
  -> draw one box around each subject
  -> square subject crop batch
  -> Stable Zero123 left / back / right views for every subject
  -> regroup the generated images by view direction
  -> batched Hunyuan3D geometry generation
  -> one GLB per subject
```

Replace the source image, then use **Draw one box per subject** to remove the sample box and mark every object you want to generate. To inspect the inexpensive crop and turnaround previews first, temporarily mute **Save one GLB per subject**, run the workflow, then unmute it when the views look coherent. The workflow saves subject crops and generated views under `output/3d_studio/subjects`, then exports `subject_*.glb` in the same directory.

The workflow uses the small local **Crop Subjects** extension in `custom_nodes/ComfyUI-3DStudio`. It only crops local tensors and adds no dependency or network request. It also accepts foreground mask batches, so a local detector or segmentation workflow can replace the manual boxes later. SAM3 and RT-DETR weights are not installed in this workspace and are not downloaded automatically.

[`api_payloads/3D_Studio/02_image_to_subject_glbs_hunyuan.json`](api_payloads/3D_Studio/02_image_to_subject_glbs_hunyuan.json) is the matching automation graph. Put the source image in `input`, update node `1`, and set node `5`'s `bboxes` to one `{x, y, width, height}` object per subject. The subject count flows through the graph automatically.

Start with no more than two subjects per run; the distinct two-subject path was validated on the installed 48 GB GPU and produced two crops, six different novel views, and two valid GLB 2.0 files in one queue execution. This is a safe starting point, not a hard model limit. For larger scenes or smaller GPUs, run subsets of boxes or lower the Hunyuan decode settings.

GLB counters follow box order when every generated voxel grid produces a non-empty mesh. Core `SaveGLB` skips empty meshes, so verify the crop, view, and GLB counts before assigning filenames to subject identities.

Here, a "part" means one selected subject exported as its own centered GLB. This does not semantically split a single subject into named mesh components, retain the subjects' original scene placement, or assemble every subject into one multi-node GLB.

## Current boundary

This milestone produces raw geometry, not a production-ready asset. The Hunyuan3D path does not currently create UVs, textures, PBR maps, clean quad topology, rigging, or animation. Expect to clean the mesh in Blender before final use.

The next useful milestones are deliberately separate:

1. Add optional local background removal and text-to-reference-image preparation.
2. Add mesh cleanup, target face count, UV unwrap, and texture baking.
3. Add local texture projection and optional base-color, roughness, metalness, and normal maps.
4. Add GLB/OBJ/STL export presets and before/after mesh comparison.

This ordering follows 3D AI Studio's own image-first guidance while keeping each ComfyUI stage replaceable. Their public references are the [recommended workflow](https://docs.3daistudio.com/3d-generation/recommended-workflow), [Flow overview](https://docs.3daistudio.com/flow/overview), [remesh stage](https://docs.3daistudio.com/processing/remesh), and [texture stage](https://docs.3daistudio.com/textures/texture-generator).

## Blender import

In Blender, choose **File > Import > glTF 2.0 (.glb/.gltf)** and select the generated GLB. Scale it as needed, then apply scale with **Ctrl+A > Scale** before remeshing or sculpt cleanup.
