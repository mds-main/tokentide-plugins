---
name: motion-graphics
description: Agency-grade hybrid motion graphics studio combining Tokentide's API (Muse Image 2 for images/clean plates/restoration, Kling 4.5 Preview for video Living Screens and seamless start/end loops, Bria BG Remover, Upscaler, Lyria 3 Pro, ElevenLabs SFX v2) with deterministic 60 fps Remotion 3D/SVG compositing. Turns flat UI mockups, slides, diagrams, or campaign briefs into animated 3D perspective feed walls, multi-device ecosystems, animated persona/network clusters, and diagonal reveal plates with real video playing inside every UI card and device, living portraits awakened on signal arrival, frame-exact tactile SFX, and agency delivery packs (clean text-free plates, preview with text, transparent alpha overlays, separated audio stems, and multi-language props.json) in 16:9, 9:16, or 1:1.
license: Proprietary (Tokentide Plugin License, see LICENSE in the plugin root). Use only with the Tokentide service.
compatibility: Needs a shell with Python 3.8+, Node.js 20+, npm/npx, Chromium/Chrome (for Remotion rendering), FFmpeg (auto-installed by scripts/doctor.py --fix), and network access to api.tokentide.app. Scripts link their own Tokentide key through the connector (link_local_scripts) so the user never creates or pastes a key.
metadata:
  internal: true
  version: 1.8.5
---

# Motion Graphics Studio (Tokentide + Remotion)

Agency-grade **hybrid motion graphics** for UI mockups, B2B/SaaS ad campaigns, 3D scrolling social feeds,
multi-device ecosystems, animated network/audience diagrams, data stories, and localized clean plates — in
`16:9` (1920×1080 @ 60 fps), `9:16` (1080×1920 @ 60 fps), or `1:1` (1080×1080 @ 60 fps).

**Why hybrid (and never pure diffusion video on UI):**
- **Remotion (React + CSS 3D + SVG + spring physics)** owns every crisp pixel: UI bezels, logos, typography,
  3D tilted scrolling feeds, animated dotted Bezier signal beams, glow halos, diagonal clip-path wipes, and
  deterministic `showText: false` / transparent alpha exports. Zero melted buttons, zero garbled text.
- **Tokentide API** turns static slide layouts into agency-caliber motion cinema across 6 layers:
  1. **Auto-Deconstruct & Clean Plates (`muse-image-2` / `muse-image-2-edit` 2K + `bria-bg-remover` + `upscaler`):** strip baked UI chrome or text from uploaded flat mockups, restore crisp 2K portraits/thumbnails, isolate subjects/devices cleanly, and generate cohesive campaign frames.
  2. **Living Screens™ (`kling-v4-5-preview-image-to-video`):** every card, phone, laptop, tablet, and TV screen plays **real synchronized moving footage** seeded directly from the client's mockups — and in persona clusters, target portraits snap from B&W into color **and come alive** on the exact frame a glowing signal beam arrives.
  3. **Seamless Atmospheric Backdrops & A→B Transitions (`kling-v4-5-preview-image-to-video` 1080p start + end frame):** `start_frame == end_frame` generates mathematically seamless looping volumetric plates behind crisp 3D UI, and `start_frame -> end_frame` bridges two states smoothly.
  4. **Campaign Brand DNA (`muse-image-2-edit` up to 10 refs):** lock lighting, color temperature, and art direction across every generated portrait and B-roll frame.
  5. **Frame-Exact Motion Sound Design (`elevenlabs-sound-effects-v2` + `lyria-3-pro` / `elevenlabs-music-v2-5`):** tactile glassy swooshes, data-pulse pings, and node-ignition chimes placed on the exact Remotion frame, mastered to −14 LUFS with separated audio stems.
  6. **Agency Delivery Pack:** one render command outputs `master_clean_no_text.mp4`, `master_preview_with_text.mp4`, optional transparent `overlay_alpha.webm`, `audio_stems/`, and `props.json` for instant $0 multi-language re-renders.

`SKILL_DIR` below is the folder containing this file; `P` is the project folder created in Phase 0.

## Live Pareto Model Lineup (`references/model-strategy.md`)

`init_motion_project.py` queries Tokentide's live daily **Pareto frontier** (`/v1/models/pareto` across
`image`, `image_edit`, `video_i2v`, `video_t2v`, `music`, and `tts`) filtered by motion-graphics capabilities
(multi-ref editing `>= 2` inputs; `>= 1080p` video capability for Living Screens & seamless loops) and saves
the live winners into `P/project.json` — so **Pro** and **Max** stay current automatically whenever newer
frontier models ship (falling back cleanly to the offline defaults below only when unauthenticated/offline).
`media_batch.py` reads those picks from `P/project.json` and ALWAYS shows the complete itemized live quote
(Standard & Low Tide USD) via `media_batch.py --dry-run` before starting any paid generation:

| Role | **Pro (Pareto sweet spot, default)** | **Max (Pareto flagship `>= 1080p` everywhere)** | Capability / fallback notes |
|---|---|---|---|
| **Images (generate, clean-plate edit, portrait restore, multi-ref)** | Live Pareto Pro `image` + `image_edit` (`>= 2` inputs; e.g. `muse-image-2` / `muse-image-2-edit`) | Live Pareto Max `image` + `image_edit` (`2K`) | Always check `maxInputImages` when compositing multiple refs |
| **Videos (Hero screens, loops, A→B transitions, wall cards, living portraits)** | Live Pareto Pro `video_i2v` (`>= 1080p` for hero screens & seamless `start==end` loops; `480p`/`720p` for small background wall cards & circular portraits; e.g. `kling-v4-5-preview-image-to-video`) | Live Pareto Max `video_i2v` (`>= 1080p` on every shot, native `start + end` frame) | Check live `audio_configurable` & `aspect_ratios` constraints |
| **Cutout / Upscale** | `bria-bg-remover` (`/image/background-remove`) + `upscaler` (`private` 2×/4×) | Same | Crisp alpha cutouts and 2×/4× sharpening |
| **Voice-Over (if used), Music & Frame-Exact SFX** | Live Pareto `tts` + `music` (e.g. `lyria-3-pro`) + `elevenlabs-sound-effects-v2` | Live Pareto Max `tts` + `music` (or `elevenlabs-music-v2-5` for >3 min tracks) + `elevenlabs-sound-effects-v2` | Verify 0 vocals with `audio.py check-instrumental`; **confirm voice dialect/accent before TTS!** |

> **Critical API rules for `kling-v4-5-preview-*` and `muse-image-2-*`:**
> - `kling-v4-5-preview-*` sets `audio: true` with `audio_configurable: false` (audio is generated with every clip). Never send `"audio": false` in `/video/quote` or `/video/queue`. In Remotion, set `muted` on every `<OffthreadVideo>` inside UI cards/devices so background clips never clash with the engineered SFX + score mix.
> - `kling-v4-5-preview-image-to-video` inherits aspect ratio from the input image (`aspect_ratios: []`); omit `aspect_ratio` on its queue body and size the input image cleanly (`16:9` for widescreen cards/backdrops, `1:1` for circular portraits; ratio must lie in `0.4..2.5`, min short side `300px`).
> - Always use `media_batch.py` (which enforces 4 image req/min, ≤5 concurrent video jobs, `Retry-After` pacing on spend-velocity 429s, `Idempotency-Key`, `X-Tokentide-Max-Cost-USD`, the project's `budget_usd` when `project.json` has one, and resumable `logs/media_jobs.json`). Pass `--lane lowtide` for batch agency campaigns that can wait.

## Master Workflow (Phases 0–6)

```
[ ] 0  Setup & Quote Gate: doctor.py --fix -> init_motion_project.py -> inspect uploaded mockups -> write media_plan.json -> media_batch.py --dry-run -> present Motion Plan + itemized quote -> wait for explicit OK!
[ ] 1  Mockup Deconstruction: inspect every mockup visually -> map each scene to Remotion primitives (PerspectiveFeedWall, SignalPathNetwork, PersonaCluster, DeviceEcosystem, DiagonalWipePlate) -> crop thumbnails & portraits with extract_assets.py
[ ] 2  Tokentide Asset Synthesis: run media_batch.py -> clean plates & coherent portraits (muse-image-2 / muse-image-2-edit) + cutouts (bg-remove) + Living Screens™ & seamless start==end loops (kling-v4-5-preview) -> inspect every image & clip visually!
[ ] 3  Frame-Exact Audio Design: score (lyria-3-pro + check-instrumental!) + tactile motion SFX (elevenlabs-sound-effects-v2) -> map exact Remotion frame cues in props.json
[ ] 4  Remotion Composition: sync verified assets into P/remotion/public/assets/ + author P/props.json (showText toggleable!) -> verify npm run typecheck
[ ] 5  Agency Pack Render: export_pack.py -> master_clean_no_text.mp4 (60 fps), master_preview_with_text.mp4 (60 fps), optional overlay_alpha.webm, audio_stems/, props.json
[ ] 6  Visual & Audio QA Gate: qa_filmstrip.py -> visually inspect BOTH clean & preview contact sheets side-by-side against client mockups -> fix any overlap, gap, clipping, contrast or timing issue before handoff!
```

## Phase 0 — Environment, Project Scaffold & Mandatory Quote Gate
1. Verify environment (never ask for or print an API key):
   ```bash
   python3 SKILL_DIR/scripts/doctor.py --fix
   ```
   - Checks Python, Node.js ≥20, npm, Chrome/Chromium, plugin-managed FFmpeg, and linked Tokentide key (`link_local_scripts` → `auth.py exchange --code <code>` if missing).
   - If `doctor.py` prints an `[UPDATE]` line, inform the user once in one short line with the update command, then carry on and finish this project on the installed version.
2. Scaffold project (live Pareto lookup runs automatically; pass `--voice-locale` if the video includes voice-over):
   ```bash
   python3 SKILL_DIR/scripts/init_motion_project.py "<Project Title>" --dir <P> --canvas 16:9 --fps 60 --tier pro [--voice-locale es-ES] --install
   ```
   Copies the Remotion 4 TypeScript workspace + Studio Primitives into `P/remotion/` and creates `P/assets/{mockups,crops,images,cutouts,videos,audio}/`, `P/renders/`, `P/qa/`, and `P/logs/`.
   - **Mandatory Voice Dialect Gate (whenever TTS voice-over is used):** never guess the regional accent from written conversation text (`es-ES` vs `es-MX` vs `es-AR`, `en-US` vs `en-GB` vs `en-AU`, `pt-BR` vs `pt-PT`, `fr-FR` vs `fr-CA`). Unless the user explicitly stated the dialect/accent, ALWAYS ask them to confirm it before writing the script or calling `audio.py tts --locale <BCP-47>`, save `--voice-locale` in `P/project.json`, match script vocabulary to that dialect, and audition a 1-sentence sample before generating full narration on models without a native `language_code` lock.
3. Inspect every uploaded mockup visually, identify:
   - Exact hex brand palette (navy/dark base, primary accent, highlight color, card surface).
   - Editable text zones (`showText: false` in the clean plate; stored in `props.json` for preview/localization).
   - Which screens & portraits become **Living Screens™** (seed frames cropped or cleanly generated).
   - Which Remotion primitive(s) drive each scene (`references/motion-primitives.md`).
4. Author `P/media_plan.json` and run a **free live quote** before spending anything:
   ```bash
   python3 SKILL_DIR/scripts/media_batch.py --project P --plan P/media_plan.json --dry-run
   ```
   Present the scene plan + itemized Standard and Low Tide USD totals and **wait for explicit user approval** before running paid generation.

## Phase 1–2 — Asset Extraction & Tokentide Hybrid Generation
1. Crop real regions from flat mockups (thumbnails, portraits, hero frames):
   ```bash
   python3 SKILL_DIR/scripts/extract_assets.py --project P --plan P/assets_plan.json
   ```
   Inspect every crop visually before passing it to image-edit.
2. Run the approved Tokentide image + video + audio batch:
   ```bash
   python3 SKILL_DIR/scripts/media_batch.py --project P --plan P/media_plan.json [--lane lowtide]
   ```
   - Runs images (`muse-image-2` / `muse-image-2-edit`) first so every clean plate, restored portrait, and card keyframe is saved before video seeding.
   - Visually inspect generated images before running `--only videos` (or inspect after images with `--only images`, then run `--only videos,audio`).
   - Runs videos (`kling-v4-5-preview-image-to-video`, supporting `end_image` for seamless `start==end` loops and A→B
     transitions) and audio (`lyria-3-pro` + `elevenlabs-sound-effects-v2`) with automatic spend-velocity pacing and
     full resumability via `P/logs/media_jobs.json` and `P/logs/audio_jobs.json`.
   - After a stop, a network failure or a failed item, run the same command again: it keeps and collects what is
     generated or paid, and tries failed items again. An item marked `lost` was charged but can't be collected; ask the
     user before paying for it again with `--retry-lost`.
   - The model decides an image's format, so `bg.png` may be saved as `bg.jpg`; later items of the plan find it by its
     planned name. Use the real file name in `props.json`.
3. Verify 0 leaked vocals on any `lyria-3-pro` score:
   ```bash
   python3 SKILL_DIR/scripts/audio.py check-instrumental --file P/assets/audio/score_raw.mp3
   ```

## Phase 3–5 — Remotion Composition & Agency Delivery Pack
1. Copy verified assets into `P/remotion/public/assets/{images,videos,audio}/`, write `P/props.json` (with exact `sfxCues[].frame` synced to entrances, beam launches, and node ignitions), and confirm `npm run typecheck` inside `P/remotion/`.
2. Render the complete **Agency Delivery Pack** in one command:
   ```bash
   python3 SKILL_DIR/scripts/export_pack.py --project P --composition MainReel [--alpha]
   ```
   Produces inside `P/renders/`:
   - `master_clean_no_text.mp4` (`showText: false` — 1080p 60 fps H.264 High CRF 16, −14 LUFS)
   - `master_preview_with_text.mp4` (`showText: true` — 1080p 60 fps for client sign-off)
   - `overlay_alpha.webm` (with `--alpha`: VP9 `yuva420p` transparent overlay for Premiere/AE)
   - `audio_stems/` (`music_stem.wav`, `sfx_stem.wav`, `master_mix.wav`)
   - `props.json` (swap text/language and re-render via `--props P/props_es.json` at $0 API cost)

## Phase 6 — Mandatory Visual & Audio QA Gate
```bash
python3 SKILL_DIR/scripts/qa_filmstrip.py --project P
```
Generates 12-frame contact sheets (`P/qa/clean_filmstrip.jpg`, `P/qa/preview_filmstrip.jpg`) and verifies resolution, 60 fps, stream integrity, and loudness (LUFS / true peak). **Open and visually inspect BOTH contact sheets side-by-side against the original client mockups** before handoff:
- Zero distorted logos, zero garbled UI text, zero clipped bezels, zero bottom gaps on scrolling walls.
- Living Screens visibly playing crisp motion inside cards/devices (never frozen or black frames).
- Clean plate has 0% unintended baked text and high-contrast breathing room in the editable copy zone.
- Signal pulses land cleanly on target portraits as color + living video ignites.
