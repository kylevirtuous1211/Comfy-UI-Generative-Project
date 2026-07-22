# Fantasy Reel Studio — Start Here

This is a local, modular ComfyUI pipeline for original vertical fantasy reels: plan a sequence, generate clean keyframes, optionally animate them, create an original score, add dependable typography, and export a social-ready MP4.

The Instagram posts in `reference/` were used only to study pacing, framing, motion, and typography. Their pictures, captions, names, and licensed music are not pipeline assets and should not be copied or redistributed.

## Quick start

1. Start ComfyUI with `Start ComfyUI.bat` and open `http://127.0.0.1:8188`.
2. In ComfyUI, load workflows from `user/default/workflows/Fantasy Reel Studio/`.
3. For final work, run **10** for the storyboard, **11** for the canonical keyframe, **12** for consistent follow-up views, **13** for final music, and optionally **14** for final motion. Use **16** when a keyframe needs candidate selection plus separate character and world/style references.
4. Finish a still-based reel in **04**, concatenate plain motion clips in **05**, or use **15** to add timed captions and music to motion clips.
5. For rapid iteration, substitute Preview workflows **00**, **01**, **02**, and **03** for their Quality counterparts.

For configurable four-choice videos, open **17 Choose One - Production Controller** and use the launcher in `projects/Fantasy_Reel_Studio/choose_one/`. It enforces the exact 22-second hook/choice/CTA timeline, dynamic four-choice planning, candidate QC and regeneration, separate per-choice motion, optional cleanup/interpolation/upscale/audio, a looped 1080×1920 H.264 export, and a separate dynamic cover. The included `local_installed` profile is wired to the Qwen Image 2512, Wan 2.2 TI2V 5B, Qwen3.5, and ACE-Step 1.5 XL models already installed in the main ComfyUI model directory. Alternate models remain configurable through API-workflow adapters; the launcher does not download models.

The starter editor opens with six original placeholder images and the locally generated Quality cue `input/Fantasy_Reel_Studio/ACE_Step_XL_Original_Mystical_32s.mp3`, so you can inspect timing and typography before replacing anything. Its default +5 dB editor gain was measured against this included cue; re-check levels after generating a replacement.

## Three finished example reels

The installed pipeline has produced three original, ready-to-review exports in `output/Final_Videos/`:

| Reel | Models and edit path | Delivery | Measured audio |
| --- | --- | --- | --- |
| `Reel_01_Gothic_Realms_00001_.mp4` | Qwen Image 2512/Edit 2511, ACE-Step 1.5 XL, Cinzel, editor **04** | 30.000 s, 720 frames | -14.88 LUFS, -3.70 dBTP |
| `Reel_02_Pixel_Night_Shifts_00001_.mp4` | FLUX.2 Klein 4B, ACE-Step 1.5 XL, Press Start 2P, editor **04** | 15.000 s, 360 frames | -15.53 LUFS, -1.31 dBTP |
| `Reel_03_Moonglass_Rail_00001_.mp4` | Wan 2.2 A14B opener plus chained Wan 2.2 5B continuations, ACE-Step 1.5 XL, Cinzel, editor **15** | 11.1667 s, 268 frames | -13.46 LUFS, -1.30 dBTP |

All three are 720 × 1280, 24 fps, H.264 High/yuv420p with 48 kHz stereo AAC. Contact sheets and seam checks beginning with `QC_` sit beside the exports. The source plans and the reusable local renderer are in `projects/Fantasy_Reel_Studio/`; run `render_three_reels.py --help` for its guarded command-line stages.

## Quality tier and Preview tier

### Quality tier — installed and recommended for finals

This is the default production path selected for the RTX 6000 Ada 48 GB. It uses permissively licensed Qwen and Wan weights, the upstream MIT-licensed ACE-Step project, and deterministic local typography. The complete model set occupies **116.76 GiB on disk**, including the UMT5 encoder shared with Preview motion. Models run sequentially and can offload; that disk total is not a simultaneous VRAM requirement.

| Stage | Workflow | Installed model | Final-use setting |
| --- | --- | --- | --- |
| Storyboard and optional reference analysis | **10** | Qwen3.5-9B BF16 | Strict 12-card JSON plan; optional IMAGE input |
| Canonical keyframe | **11** | Qwen Image 2512 FP8 | 928 × 1664, 50 steps, CFG 4; Lightning disabled |
| Character/style consistency | **12** | Qwen Image Edit 2511 FP8mixed | Two references, 40 steps, CFG 4; Lightning disabled |
| Sophisticated candidate + reference image | **16** | Qwen Image 2512 FP8 + Qwen Image Edit 2511 FP8mixed | Two candidates, selector, character reference, world/style reference; sequential passes |
| Original music | **13** | ACE-Step 1.5 XL Turbo BF16 + Qwen 4B | 32-second instrumental, 8 steps, batch 1 |
| Generated motion | **14** | Wan 2.2 A14B dual FP8 | 720 × 1280, 49 frames, 24 fps, 20 steps; no acceleration LoRA |
| Type and delivery | **04**, **05**, or **15** | Fantasy Reel Studio + native ComfyUI nodes | Deterministic fonts, timed captions, score, H.264/AAC export |

Finish or close one heavy generation job before starting another so ComfyUI can unload its models. Keep batch size at 1 for Quality image, music, and video workflows.

### Why the absolute leaderboard leader is not installed

A [July 2026 image-arena comparison](https://arena.ai/leaderboard/text-to-image/cartoon) placed Ideogram 4 above Qwen Image for overall and fantasy-oriented image preference. Its roughly 28 GiB local stack fits this GPU, but its [weight license is explicitly non-commercial](https://huggingface.co/ideogram-ai/ideogram-4-fp8/blob/main/LICENSE.md), including use that generates assets for revenue-producing products or advertising. It was therefore not auto-installed.

Krea 2 Turbo was also not installed because its community license limits ordinary commercial model/output use by company revenue and imposes content-review obligations. LTX-2.3 fits 48 GB and offers a newer joint audio/video branch, but it remains opt-in because the [LTX community license](https://huggingface.co/Lightricks/LTX-2/blob/main/LICENSE) adds a US$10 million annual-revenue threshold and competitive-use restrictions. These options are not needed for the installed, permissive Quality path.

### Preview tier — installed for iteration

Use this tier for story exploration, prompt iteration, typography, timing, and quick motion tests. It occupies approximately **42.7 GiB on disk**.

| Stage | Workflow | Installed model | Why use it |
| --- | --- | --- | --- |
| Storyboard | **00** | Qwen3-4B | Fast local JSON planning |
| Keyframes | **01** | FLUX.2 Klein 4B distilled | Fast 9:16 concepts and keyframes |
| Music | **02** | ACE-Step 1.5 Turbo AIO | Fast original instrumental cues |
| Optional motion | **03** | Wan 2.2 TI2V 5B | Short image-to-video tests and restrained camera motion |
| Edit and type | **04** or **05** | Fantasy Reel Studio + native ComfyUI nodes | Same final typography and export controls |

### Reproduce or repair the model installation

The custom-node folder includes an explicit downloader. It checks each Hugging Face artifact against the repository's LFS byte count and SHA-256 before replacing the corresponding ComfyUI model. Importing the node never starts a download.

Run these commands from the ComfyUI root only when you intentionally want network downloads:

```powershell
# Show every known artifact and destination.
.\.venv\Scripts\python.exe .\custom_nodes\ComfyUI-FantasyReelStudio\download_models.py --list

# Install or verify the production quality tier.
.\.venv\Scripts\python.exe .\custom_nodes\ComfyUI-FantasyReelStudio\download_models.py --tier quality

# Install or verify the fast Preview tier.
.\.venv\Scripts\python.exe .\custom_nodes\ComfyUI-FantasyReelStudio\download_models.py --tier preview
```

The optional `--tier ltx` branch is deliberately separate because LTX-2.3 uses a community license rather than Apache-2.0. Review that license before downloading or using it.

## What the five references teach us

These are reusable format observations, not scripts to duplicate.

| Pattern | Useful structure | Recommended treatment |
| --- | --- | --- |
| Fantasy academy choice | A question card, paired views of several destinations, then a response prompt; roughly 2.5 seconds per still | Painterly or cinematic architecture, blackletter/editorial titles, hard cuts or short fades |
| Cozy pixel night shift | About seven pixel-art choices at roughly 2.2 seconds each | Large block type, limited palette, crisp pixels, little or no motion |
| Painterly paths | About six moody routes at roughly 3.3 seconds each | Smaller serif labels, slow zooms, atmospheric continuity |
| Pixel destinations | About seven named locations at roughly 2 seconds each | Bold outlined titles, clean silhouettes, quick cuts |
| Continuous fantasy ride | One first-person moving journey of roughly 11 seconds, with little or no text | Use generated video motion; preserve direction, geometry, and camera continuity |

For an original reel, change the world, route names, hook, palette, props, and music. Preserve only the high-level grammar: immediate premise, visually distinct options, consistent style, readable text, and a clean ending.

## Workflow 00 — LLM Storyboard: Qwen3

File: `user/default/workflows/Fantasy Reel Studio/00 LLM Storyboard - Qwen3.json`

1. Open the large prompt inside **TextGenerate**.
2. Replace the text after `PREMISE:` with your own concept. Keep the strict JSON instructions unless you deliberately change the schema.
3. Adjust the fixed scene timing if needed, making sure the durations still total the requested reel length.
4. Queue the workflow and inspect the result in **Preview Any**.
5. Save the response. Each scene supplies an `image_prompt`, `motion_prompt`, and `on_screen_text`; the top level supplies the original `music_prompt`.

The installed **Fantasy Reel LLM Prompt** and **Fantasy Reel Plan Parser** custom nodes provide a shorter alternative schema for graphs you build later. The parser accepts plain JSON or a fenced JSON response and emits four strings: image prompts, titles, music prompt, and video prompts.

Planning tips:

- Use only original mystical non-human creatures or clearly stylized cute anime-style characters. Do not use realistic, photorealistic, or live-action humans.
- Repeat the hero, wardrobe, palette, and key architecture in every image prompt.
- Tell the image model to leave negative space for later type.
- End every image prompt with `no letters, no words, no logo, no watermark`.
- Keep titles to 2–7 words. Add them in workflow 04, not inside the generated image.
- Ask motion prompts for one camera move and one or two environmental movements only.

## Workflow 01 — Keyframe: FLUX.2 Klein 4B

File: `user/default/workflows/Fantasy Reel Studio/01 Keyframe - Flux2 Klein 4B.json`

1. Paste one `image_prompt` into the **Prompt** node.
2. Leave the distilled FLUX.2 Klein subgraph active. The base-model subgraph is intentionally muted because its checkpoint is not part of the installed Preview tier.
3. Keep **720 × 1280** for ordinary reels.
4. Queue once per scene, preserving the same character and visual-bible wording.
5. Rename or copy the chosen outputs into `input/Fantasy_Reel_Studio/` in story order so workflow 04 can load them.

Outputs are saved below `output/Fantasy_Reel_Studio/` with the `01_Keyframe_Flux2_Klein_4B` prefix.

Diffusion-generated lettering is not reliable enough for final titles. Keep the art text-free and use the deterministic font node in workflow 04.

## Workflow 02 — Music: ACE-Step 1.5

File: `user/default/workflows/Fantasy Reel Studio/02 Music - ACE Step 1.5.json`

1. Replace the style description in **TextEncodeAceStepAudio1.5** with the storyboard's `music_prompt`.
2. Keep the lyrics field as `[Instrumental]` and explicitly request no singing, speech, named song, artist imitation, or recognizable melody.
3. The starter is set to **32 seconds**, **72 BPM**, **E minor**, 4/4, and eight sampling steps. Adjust mood, tempo, key, and instruments to your reel.
4. Generate several seeds, listen all the way through, and choose one with a clean ending.
5. In workflow 04, choose the saved track in **Load Audio** and trim it to the picture length.

The MP3 is saved below `output/audio/` with the `Fantasy_Reel_Studio_02_Music` prefix.

Prompt example:

```text
Original instrumental fantasy travel cue, 32 seconds, 76 BPM, D minor,
glass harmonics, low strings, wooden flute and soft frame drum,
quiet mysterious opening, one gentle rise, decisive clean ending,
spacious natural reverb, no vocals, no spoken words, no existing melody
```

## Workflow 03 — Optional Motion: Wan 2.2 5B

File: `user/default/workflows/Fantasy Reel Studio/03 Optional Motion - Wan 2.2 5B.json`

This branch is optional. The editor's deterministic zooms and pans are usually better for rapid choice reels. Use Wan for shots where mist, flames, cloth, a vehicle, or a first-person camera must really move.

1. Select a finished keyframe in **Load Image**.
2. Change that node from bypassed to active.
3. Replace both prompts. The positive prompt should preserve the exact subject, composition, architecture, palette, and style before describing restrained motion.
4. The starter renders **121 frames at 24 fps**, approximately **5.04 seconds**, at Wan's portrait canvas of **704 × 1280**.
5. Queue and reject clips with morphing, new objects, broken anatomy, flicker, or camera jumps.

The workflow saves a separate MP4 below `output/video/`. Scale or pad it to **720 × 1280** during assembly; do not stretch it disproportionately.

Motion prompt example for a continuous ride:

```text
Steady first-person glide along an elevated fantasy rail through a luminous canyon;
forward camera direction remains continuous, rails and horizon stay geometrically stable,
subtle wind in banners and drifting mist, restrained speed, no cuts, no teleporting,
no newly appearing structures, no text, no morphing, no camera shake
```

## Workflow 04 — Edit Reel: Fonts and Music

File: `user/default/workflows/Fantasy Reel Studio/04 Edit Reel - Fonts and Music.json`

1. Replace the six **Load Image** placeholders with chosen keyframes in story order.
2. Use the `+` input on **Batch Images** to add scenes, or remove unused inputs.
3. Edit `titles_json` in **Fantasy Reel Frames**. It must be a valid JSON array with exactly one string per connected image. Use `[]` to disable scene titles.
4. Choose the font, colors, stroke, shadow, vertical anchor, timing, and motion preset.
5. Choose the generated soundtrack in **Load Audio**.
6. Match **Trim Audio Duration** to the exact reel length.
7. Keep the `fps` value in **Fantasy Reel Frames** equal to the frame rate in **Create Video**.
8. Queue the workflow. **Save Video** writes the final file below `output/video/`.

The current editor preset contains six 2.5-second images, a 2.5-second intro, a 2.5-second outro, and seven 0.25-second fade overlaps:

```text
2.5 + (6 × 2.5) + 2.5 − (7 × 0.25) = 18.25 seconds
```

For cuts, there is no overlap to subtract. For fades, subtract one transition overlap per boundary. The node automatically limits impossible overlaps, so check the result whenever a scene is shorter than the requested fade.

To conform workflow 10's twelve-card plan to exactly **30 seconds**, connect twelve images, paste its twelve normalized titles, keep 2.5 seconds per image, clear both intro/outro texts and set both durations to zero, choose `cut`, and trim the soundtrack to 30.0 seconds. The hook and CTA are already cards 1 and 12; adding separate intro/outro cards would duplicate them and extend the reel. If you choose fades, either accept a shorter result or lengthen card timing to compensate.

Available motion presets are `static`, `zoom_in`, `zoom_out`, `pan_left`, `pan_right`, and `alternate`. Intro and outro cards remain static. Captions stay screen-locked while motion is applied only to the art.

Important: workflow 04 consumes an **IMAGE batch**, not finished video clips. Use workflow 05 for MP4 clips from Wan, LTX, or another video generator.

## Workflow 05 — Assemble Motion Clips: H.264

File: `user/default/workflows/Fantasy Reel Studio/05 Assemble Motion Clips - H264.json`

This core-only workflow joins completed motion clips. Its starter project contains three original, silent, 2-second, 24 fps placeholders in `input/Fantasy_Reel_Studio/`: `motion_clip_01_approach.mp4`, `motion_clip_02_crossing.mp4`, and `motion_clip_03_arrival.mp4`.

1. Replace the three **Load Video** placeholders with generated MP4 clips.
2. Use each **Video Slice** to remove unstable heads or tails. A duration of zero keeps the rest of that source clip.
3. **Image Scale** normalizes each decoded clip to **720 × 1280** with a centered crop.
4. **Batch Images** concatenates branches in socket order. Add another Load → Slice → Components → Scale branch and a batch socket for each extra clip.
5. Use clips with the same frame rate. Clip 01 supplies the output fps; later clips are not retimed.
6. Load the ACE-Step music, trim it to the final picture duration, adjust gain, and queue. Disconnect audio from **Create Video** for a silent export.

The joins are frame-accurate hard cuts; this graph does not synthesize crossfades or optical-flow transitions. For a continuous ride, feed the last frame of one generated clip into the next image-to-video shot and preserve seed/style, lens, horizon, travel direction, subject placement, fps, and motion strength.

Every clip is decoded into one in-memory IMAGE batch. At 720 × 1280, a float frame is roughly 10.5 MiB before temporary copies: about 1.5 GiB for 6 seconds, 3.7 GiB for 15 seconds, and 7.4 GiB for 30 seconds at 24 fps. Assemble long projects in sections if system RAM pressure rises.

The supplied validation render at `output/video/Fantasy_Reel_Studio_05_Motion_Assembly_Validation_00001_.mp4` is 6.00 seconds, 720 × 1280 at 24 fps, H.264 High/yuv420p with AAC-LC 44.1 kHz stereo audio.

## Workflow 10 — Quality Storyboard: Qwen3.5 9B

File: `user/default/workflows/Fantasy Reel Studio/10 Quality Storyboard - Qwen3.5 9B.json`

1. Replace only the `CONCEPT TO DEVELOP:` sentence for a normal run.
2. Queue **TextGenerate**. The prompt requests strict JSON for twelve 2.5-second cards: a hook, two views of each of five choices, and a CTA.
3. **Fantasy Reel Plan Parser** normalizes the rich card plan into `prompts_json`, `titles_json`, `music_prompt`, and `video_prompts_json`; copy them from the four labeled previews into workflows 11/12, 04, 13, and 14 respectively.
4. Check that all image prompts repeat the visual continuity lock and reserve clean caption space.
5. The **Load Image** node is disabled by default. To analyze an intentional visual reference, enable it and connect its IMAGE output to the optional `image` socket on **TextGenerate**.

The plan uses a 928 × 1664 image-generation canvas, 720 × 1280 delivery, 24 fps, and 30 seconds total. Visual references guide analysis only; the system prompt explicitly forbids copying their names, captions, characters, compositions, or music.

## Workflow 11 — Quality Keyframe: Qwen Image 2512

File: `user/default/workflows/Fantasy Reel Studio/11 Quality Keyframe - Qwen Image 2512.json`

1. Open the Quality Qwen subgraph and replace the positive prompt with one `image_prompt` from workflow 10.
2. Keep the native portrait canvas at **928 × 1664**.
3. Keep **Enable 4 Steps LoRA?** set to `false`. Final keyframes use the standard **50 steps / CFG 4** path; the Lightning node is bypassed and its LoRA is not installed.
4. Generate several seeds for the first shot and choose the strongest canonical traveler, costume, palette, and world design.
5. Keep the output free of lettering. Workflow 04 adds the exact title later.

Outputs are saved below `output/FantasyReel/` with the `Quality_Keyframe_Qwen2512` prefix. The final editor center-crops/scales the slight working-canvas difference to 720 × 1280.

## Workflow 12 — Quality Consistency Edit: Qwen Image Edit 2511

File: `user/default/workflows/Fantasy Reel Studio/12 Quality Consistency Edit - Qwen Image Edit 2511.json`

Use this for cards two onward when continuity matters more than unconstrained variation.

1. Put the closest prior 928 × 1664 composition in **image 1 — PRIOR / TARGET**.
2. Put the strongest canonical character-and-style frame in **image 2 — CHARACTER + STYLE ANCHOR**.
3. Inside the edit subgraph, rewrite only the `NEW SHOT` instruction. State what changes and explicitly lock identity, wardrobe, palette, material language, and architecture.
4. Keep Turbo/Lightning off and use the standard **40-step / CFG 4** final path.
5. Reject edits that inherit unwanted text, duplicate subjects, or drift from the visual bible.

The image loaders initially point to the included original Luma environment and moon-moth character anchors, so the workflow opens without a realistic-human default or missing files. Replace image 1 as the sequence advances; keep image 2 on the strongest approved mystical-creature or cute-anime identity/style anchor.

Outputs are saved below `output/FantasyReel/` with the `Quality_Consistency_Edit_Qwen2511` prefix.

## Workflow 16 — Sophisticated Image Pipeline: Qwen Image 2512 + Edit 2511

File: `user/default/workflows/Fantasy Reel Studio/16 Sophisticated Image Pipeline - Qwen 2512 + Edit 2511.json`

Use this for hero frames that need more visual development than a single text-to-image pass.

1. Edit the candidate-generation prompt while keeping the project character rule and caption-safe area.
2. Queue the default batch of two candidates, then set **Select Candidate** to index `0` or `1`.
3. Load a compliant mystical-creature or cute-anime character sheet in **image 2**.
4. Load the strongest approved palette, lighting, and material reference in **image 3**.
5. Edit only the scene description in the refinement prompt. Keep each reference's role explicit.
6. Keep both Lightning branches disabled. If memory is tight, change the candidate batch from two to one.

The first pass saves both candidates below `output/FantasyReel/` with the `Sophisticated_Candidates_Qwen2512` prefix. The second pass saves the selected and refined image with the `Sophisticated_Final_Qwen2511` prefix. The models run sequentially; do not queue another heavy workflow at the same time.

A full local validation completed the default two-candidate generation and 40-step refinement in **10 minutes 48 seconds**. It saved two 928 × 1664 candidates and `output/FantasyReel/Sophisticated_Final_Qwen2511_00001_.png` at 752 × 1392, with both prompt and workflow metadata embedded.

## Workflow 13 — Quality Music: ACE-Step 1.5 XL

File: `user/default/workflows/Fantasy Reel Studio/13 Quality Music - ACE Step 1.5 XL.json`

1. Edit the tags in **Original 32s mystical instrumental** to match workflow 10's `music_prompt`.
2. Keep lyrics as `[Instrumental]`, batch size 1, eight steps, CFG 1, and no artist or existing-song references.
3. Change the shared seed for a new composition.
4. Change duration only at the **Duration** primitive; it drives both conditioning and the latent timeline.
5. Listen through the ending and regenerate if the cue clips, resembles a known melody, or leaves an awkward tail.

The XL graph uses both `models/text_encoders/qwen_0.6b_ace15.safetensors` and the quality `models/text_encoders/qwen_4b_ace15.safetensors` through **Dual CLIP Loader**. A local final-settings validation produced a **32.04-second, 48 kHz stereo MP3** in about **26 seconds**. Outputs are saved below `output/audio/` with the `Fantasy_Reel_Studio_13_Quality_Music_ACE_XL` prefix.

## Workflow 14 — Quality Motion: Wan 2.2 A14B

File: `user/default/workflows/Fantasy Reel Studio/14 Quality Motion - Wan 2.2 A14B.json`

1. Replace **START IMAGE** with a finished Quality keyframe.
2. Open the Quality Wan subgraph and paste that card's restrained `motion_prompt`.
3. Keep the final preset at **720 × 1280**, **49 frames**, **24 fps**, batch 1, **20 steps**, CFG 3.5, and split step 10.
4. The graph uses both FP8 14B experts. The four-step acceleration LoRAs were deliberately removed for final motion.
5. Inspect every frame for warping, character drift, or new objects. If memory pressure appears, render at 704 × 1280 and normalize in workflow 05.
6. For a continuous ride, use the last frame as the next shot's starting image and preserve lens, direction, horizon, palette, and motion strength.

Each default shot is about **2.04 seconds**. The H.264 clips are saved below `output/video/` with the `Fantasy_Reel_Studio_14_Quality_Motion_Wan_A14B` prefix; assemble them in workflow 05.

## Workflow 15 — Caption Motion Clips: Fonts and Music

File: `user/default/workflows/Fantasy Reel Studio/15 Caption Motion Clips - Fonts and Music.json`

This production example loads four completed rail clips, normalizes them to 720 × 1280, preserves all 268 source frames, concatenates them, and applies two time-ranged caption passes before adding the original ACE-Step soundtrack. Edit each caption as JSON with `text`, `start_seconds`, `end_seconds`, `anchor`, and `y_percent`; styling remains deterministic through the bundled font controls. A duration of zero on **Video Slice** keeps a source clip's complete frame sequence.

The supplied defaults reproduce the 11.1667-second Moonglass edit. Replace the four clips, caption JSON, music, and output prefix for a new project. For continuous motion, feed each generated clip's final frame into the next Wan generation and inspect the assembled seam frames before release.

## Style and prompt presets

Use these as ingredients, then add a concrete subject, place, action, palette, continuity description, and negative-space instruction.

### Gothic academy choice

```text
vertical 9:16 cinematic dark-fantasy academy, monumental weathered stone,
moonlit mist, jewel-tone stained glass, warm window embers, one cute mystical creature,
symmetrical editorial composition, layered depth, painterly storybook illustration,
clean lower negative space for a title, no letters, no words, no logo, no watermark
```

Suggested edit: 2.5 seconds per still, `alternate` at 0.06–0.09, a 0.20–0.30 second fade, Cinzel Decorative or Grenze Gotisch.

### Cozy pixel night shift

```text
vertical 16-bit pixel-art night scene, compact cozy workplace, readable silhouette,
limited navy amber and moss palette, crisp square pixel clusters, simple lighting,
no antialiasing look, uncluttered title area, no letters, no words, no logo, no watermark
```

Suggested edit: 2.0–2.25 seconds per still, `static` or motion at 0.02, hard cuts, Press Start 2P or Archivo Black. For a stricter pixel grid, generate at **360 × 640** and upscale 2× with nearest-neighbor scaling before editing.

### Painterly branching paths

```text
vertical dark-fantasy landscape painting, one traveler facing a distinct branching route,
gouache and oil texture, deep atmospheric perspective, muted earth and moonlit blue palette,
small mystical-creature scale against a vast environment, quiet upper negative space,
no letters, no words, no logo, no watermark
```

Suggested edit: 3.0–3.3 seconds per still, slow `zoom_in` at 0.04–0.07, short fades, MedievalSharp or Cinzel Decorative at a restrained size.

### Bold pixel destinations

```text
vertical fantasy destination in crisp pixel art, iconic foreground landmark,
strong color-block silhouette, deep parallax layers, limited high-contrast palette,
clear lower title zone, no antialiasing look, no letters, no words, no logo, no watermark
```

Suggested edit: about 2 seconds per still, hard cuts, Archivo Black or Press Start 2P with a heavy black stroke.

### Continuous fantasy ride

Start with one clean forward-facing keyframe. In workflow 03, emphasize a stable horizon, continuous travel direction, persistent landmarks, a single speed, and no cuts. Use little or no on-screen text. This format depends on actual image-to-video motion and is substantially slower than the still formats.

## Font presets

All eight included fonts are licensed under the SIL Open Font License 1.1. Their individual `OFL-*.txt` files are beside the fonts in `custom_nodes/ComfyUI-FantasyReelStudio/fonts/`.

| Look | Font | Starting settings |
| --- | --- | --- |
| Fantasy editorial | `CinzelDecorative-Bold.ttf` | 64–76 px, cream `#F6E7C1`, near-black stroke 3–5 px, soft dark shadow |
| Gothic blackletter | `GrenzeGotisch-wght.ttf` | 70–90 px, ivory or white, stroke 4–6 px |
| Ornate blackletter | `PirataOne-Regular.ttf` | 68–88 px, cream, stroke 4–6 px |
| Historic display | `UnifrakturCook-Bold.ttf` | 66–84 px; keep titles short because capitals are dense |
| Storybook | `MedievalSharp-Regular.ttf` | 54–72 px, restrained stroke and shadow |
| Bold choice cards | `ArchivoBlack-Regular.ttf` | 60–82 px, white, black stroke 5–7 px |
| Pixel UI | `PressStart2P-Regular.ttf` | 34–48 px, white, black stroke 4–6 px, shadow blur 0 |
| Traditional Chinese / multilingual serif | `NotoSerifTC-wght.ttf` | 56–76 px; test wrapping for each language |

Typography rules:

- Use the font dropdown, never a generated text layer.
- Keep titles short and visually centered, even if their character counts differ.
- Leave roughly 8–10% side margins.
- For bottom titles, begin around `y_percent` 72–80 and preview platform UI clearance.
- Use a stroke on detailed art; use an opaque or translucent shadow only when needed.
- Test one full-size frame on a phone before rendering a long reel.

## Output specification

Workflow 04 is configured for:

- Canvas: **720 × 1280**, vertical **9:16**
- Frame rate: **24 fps**
- Container: **MP4**
- Video: **H.264**, 8-bit **yuv420p**
- Audio: **AAC**, stereo; sample rate follows the loaded source (**48 kHz** for the included ACE-Step MP3)
- Delivery location: `output/video/`

Preview workflow 03 uses Wan's **704 × 1280** portrait canvas and must be scaled or padded for delivery. Quality workflow 14 is already configured at **720 × 1280**. If a platform recompresses aggressively, keep fine texture and film grain subtle.

## Installed model and asset licenses

This is a practical inventory, not legal advice. Review the linked upstream terms before commercial release, and review the terms of any additional checkpoint, LoRA, sample, texture, or voice you add.

### Quality models

| Asset | Installed paths | Size | Published license / note |
| --- | --- | ---: | --- |
| Qwen3.5-9B BF16 | `models/text_encoders/qwen3.5_9b_bf16.safetensors` | 17.98 GiB | [Apache-2.0 Qwen/Comfy model family](https://huggingface.co/Comfy-Org/Qwen3.5) |
| Qwen Image 2512 FP8 stack | `models/diffusion_models/qwen_image_2512_fp8_e4m3fn.safetensors`<br>`models/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors`<br>`models/vae/qwen_image_vae.safetensors` | 28.01 GiB | [Apache-2.0 model card](https://huggingface.co/Qwen/Qwen-Image-2512) |
| Qwen Image Edit 2511 FP8mixed | `models/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors` | 19.12 GiB | Shares the encoder/VAE above; [Apache-2.0 model card](https://huggingface.co/Qwen/Qwen-Image-Edit-2511) |
| Wan 2.2 A14B dual-FP8 stack | `models/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors`<br>`models/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors`<br>`models/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors`<br>`models/vae/wan_2.1_vae.safetensors` | 33.13 GiB | [Apache-2.0 Wan model family](https://huggingface.co/Wan-AI/Wan2.2-I2V-A14B) |
| ACE-Step 1.5 XL quality stack | `models/diffusion_models/acestep_v1.5_xl_turbo_bf16.safetensors`<br>`models/text_encoders/qwen_0.6b_ace15.safetensors`<br>`models/text_encoders/qwen_4b_ace15.safetensors`<br>`models/vae/ace_1.5_vae.safetensors` | 18.51 GiB | Upstream project is [MIT licensed](https://github.com/ace-step/ACE-Step-1.5/blob/main/LICENSE); review the Comfy repack/model card and responsible-use notice |

### Preview models and fonts

| Asset | Installed path | Size | Published license / note |
| --- | --- | ---: | --- |
| FLUX.2 Klein 4B distilled | `models/diffusion_models/flux-2-klein-4b.safetensors` | 7.22 GiB | [Apache-2.0 model card](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) |
| Qwen3-4B | `models/text_encoders/qwen_3_4b.safetensors` | 8.89 GiB | [Apache-2.0 model card](https://huggingface.co/Qwen/Qwen3-4B) |
| FLUX.2 VAE | `models/vae/flux2-vae.safetensors` | 0.31 GiB | Distributed with the Comfy FLUX.2 model files; review the corresponding model card |
| ACE-Step 1.5 Turbo AIO | `models/checkpoints/ace_step_1.5_turbo_aio.safetensors` | 9.37 GiB | Upstream ACE-Step 1.5 project is [MIT licensed](https://github.com/ace-step/ACE-Step-1.5/blob/main/LICENSE); review the checkpoint card and responsible-use notice |
| Wan 2.2 TI2V 5B | `models/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors` | 9.31 GiB | [Apache-2.0 model card](https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B) |
| UMT5 XXL FP8 text encoder, shared with Quality | `models/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors` | 6.27 GiB | Comfy Wan repack component; review its source model and repack terms |
| Wan 2.2 5B VAE | `models/vae/wan2.2_vae.safetensors` | 1.31 GiB | Comfy Wan repack component; review the Wan model card |
| Eight installed font families | `custom_nodes/ComfyUI-FantasyReelStudio/fonts/` | 16.8 MiB | SIL Open Font License 1.1; local per-family license texts included |

Open-model licenses do not grant rights to third-party characters, trademarks, reference photos, songs, samples, voices, or personal likenesses. Generated output can also resemble protected material unintentionally; review every release.

## Music and reference-use policy

The downloaded Instagram reels live under `reference/instagram_*` for analysis only. Their platform-licensed tracks are copyrighted and are not fed into the soundtrack workflow, included as samples, or exported with the final reel.

ACE-Step is prompted to create a new instrumental cue. That is not an automatic non-infringement guarantee. Avoid song titles, artist names, lyric fragments, melody descriptions from known works, and imported commercial samples. Listen for suspicious similarity, regenerate when in doubt, and retain the seed/prompt with your project notes.

## GPU and runtime expectations

The installed workstation has an RTX 6000 Ada with 48 GB VRAM and enough system RAM for the editor's large frame batches. First runs are slower because models must load from disk.

The following are planning ranges, not benchmark guarantees for this exact card:

| Stage | Quality tier | Preview tier |
| --- | --- | --- |
| Storyboard | Qwen3.5 9B: usually tens of seconds, plus first load | Qwen3 4B: usually seconds to tens of seconds |
| Keyframe | Qwen Image 50-step portrait: tens of seconds to a few minutes per image | FLUX.2 Klein: usually seconds to tens of seconds per image |
| Consistency edit | Qwen Image Edit 40-step portrait: tens of seconds to a few minutes per image | Not included; regenerate with FLUX or use Quality edit |
| 32-second music | ACE-Step XL + 4B encoder: usually tens of seconds after load | ACE-Step AIO: usually tens of seconds, plus first load |
| Generated motion | Wan A14B 49-frame portrait: several minutes per approximately 2-second clip, potentially longer on first execution | Wan 5B 121-frame portrait: usually minutes per clip |
| Assemble and encode | Usually under a few minutes for a short reel; decoded-frame RAM grows with resolution × fps × duration | Same editor and encoder |

One local Quality-keyframe validation completed the full 50-step 928 × 1664 Qwen Image graph in about **179 seconds**, including the first model load, peaked at approximately **35.3 GiB VRAM**, and saved `output/Fantasy_Reel_Studio/Quality_Qwen2512_50step_Validated_00001_.png`. Treat that as one measured reference, not a guaranteed average.

The full Qwen Image Edit 2511 validation completed **40 steps / CFG 4** in **415.60 seconds** and saved `output/Fantasy_Reel_Studio/Validation_Qwen2511_FP8mixed_40step_00001_.png`. When it began immediately after Wan, cached models caused a brief observed high-water mark of about **47,705 MiB used out of 49,140 MiB**. Keep batch size 1 and use ComfyUI's **Unload Models** control between heavy stages if other GPU applications are open.

The full Wan 2.2 A14B validation completed both ten-step experts, VAE decode, and H.264 export in about **974 seconds (16 minutes 14 seconds)**. The 720 × 1280, 49-frame output is `output/video/Fantasy_Reel_Studio_14_Quality_Motion_Wan_A14B_RuntimeValidation_00001_.mp4`; its observed standalone high-water mark was about **44,190 MiB**. The result is 2.04 seconds at 24 fps, H.264 High/yuv420p.

The final editor validation using the included ACE-Step XL cue and +5 dB gain completed in **27.77 seconds**. `output/video/Fantasy_Reel_Studio_04_XL_Music_Final_Validated_00001_.mp4` is 18.25 seconds, 720 × 1280 at 24 fps, H.264 High/yuv420p with AAC-LC 48 kHz stereo audio.

The custom editor refuses an IMAGE-frame result estimated above **16 GiB**. That guard concerns the uncompressed frame tensor in system memory, not only GPU VRAM.

## Folder map

```text
ComfyUI/
├─ user/default/workflows/Fantasy Reel Studio/   # Preview 00–05; Quality 10–15
├─ custom_nodes/ComfyUI-FantasyReelStudio/       # planner, parser, editor node
│  ├─ download_models.py                         # explicit verified downloader
│  └─ fonts/                                     # TTF files and OFL license texts
├─ input/Fantasy_Reel_Studio/                    # editor keyframes and soundtrack
├─ output/Fantasy_Reel_Studio/                   # FLUX keyframes
├─ output/FantasyReel/                           # Qwen Image keyframes and edits
├─ output/audio/                                 # ACE-Step tracks
├─ output/video/                                 # Wan clips and final MP4 files
├─ output/Final_Videos/                          # three finished reels and QC sheets
├─ projects/Fantasy_Reel_Studio/                 # storyboards and reusable renderer
├─ models/checkpoints/                           # ACE-Step AIO
├─ models/diffusion_models/                      # image, video, and ACE XL models
├─ models/text_encoders/                         # Qwen, ACE Qwen, and UMT5
├─ models/vae/                                   # image, video, and audio VAEs
└─ reference/instagram_*/                        # analysis-only source downloads
```

## Troubleshooting

### Fantasy Reel nodes are red or missing

Restart ComfyUI after installing the custom node. Confirm this folder exists:

```text
custom_nodes/ComfyUI-FantasyReelStudio/
```

The package uses only PyTorch, NumPy, and Pillow already present in ComfyUI.

### A model dropdown is empty

Confirm the exact filename and folder in the license table, then restart ComfyUI. Do not rename model files unless you also update the corresponding workflow widget.

### A font is absent from the dropdown

Fonts must be direct `.ttf` children of `custom_nodes/ComfyUI-FantasyReelStudio/fonts/`. Restart ComfyUI after adding one. `.otf`, collections, nested folders, and external file paths are intentionally ignored.

### `titles_json` fails

Use valid JSON with double quotes. Supply exactly one string per source image, in batch order:

```json
["Moon Gate", "Ember Hall", "Glass Harbor"]
```

Use `[]` to disable all scene titles.

### Intro or outro validation fails

Text and duration must be set together. Either provide non-empty intro text and a duration above zero, or clear the text and set duration to zero. The same rule applies to the outro.

### Audio ends too early or keeps playing

Recalculate the picture duration and set **Trim Audio Duration** to the same number. Remember that fades overlap adjacent scenes and shorten the timeline; cuts do not.

### Text wraps badly or touches platform controls

Shorten the title first. Then reduce font size, move `y_percent`, or switch typefaces. Preview both the intro/outro and the longest scene title at full resolution.

### Editor reports a frame-memory limit or Windows starts paging

Reduce duration, fps, or resolution; use cuts instead of long fades; or render the reel in sections. A 720 × 1280 float IMAGE sequence is much larger in memory than its final compressed MP4.

### Wan clip flickers or morphs

Lower motion ambition. Restate what must remain unchanged, use one camera movement, remove new events or objects, and test a shorter clip before a full-resolution run.

### Pixel art looks soft

Generate at a lower logical 9:16 resolution such as 360 × 640, avoid painterly words, and upscale 2× with nearest-neighbor scaling. Keep workflow 04 motion very low or static so resampling does not blur the pixel grid.

## Final release checklist

- The world, captions, destination names, and music are original.
- Image prompts request no embedded text or watermark.
- Character, costume, palette, and geography remain continuous.
- Every generated-motion clip has been checked frame by frame for morphing.
- Titles are readable on a phone and clear of app UI.
- Music is trimmed to picture and does not clip.
- The final file is 720 × 1280, 24 fps, H.264 MP4 with AAC audio.
- No downloaded Instagram image, caption, or licensed song is present in the export.
- Prompts, seeds, model names, and relevant licenses are archived with the project.
