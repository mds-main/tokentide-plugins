# Model Strategy for Motion Graphics Studio (Tokentide)

`init_motion_project.py` resolves models live from Tokentide's daily Pareto frontier (`/v1/models/pareto`
across `image`, `image_edit`, `video_i2v`, `video_t2v`, `music`, and `tts`) filtered by motion-graphics
capabilities (multi-ref editing `>= 2` inputs and `>= 1080p` video capability), saving them to `P/project.json`
so `media_batch.py` always uses today's frontier leaders without hard-coding stale model IDs. The reference
entries below document the offline fallback lineup and key capability rules verified against live Tokentide
`/v1/models`, `/v1/video/quote`, and `/v1/audio/quote`.

## 1. Image Lineup — Live Pareto (Fallback: Muse Image 2)

| Model ID | Role | Constraints | List Price |
|---|---|---|---|
| `muse-image-2` | Generate backdrops, editorial card frames, secondary portraits, 3D props & diagrams | `1K`, `2K`, ratios `1:4` to `4:1` | `$0.02` (both `1K` and `2K`) |
| `muse-image-2-edit` | Strip baked text/UI chrome from flat mockups, restore 2K portraits from tiny crops, multi-ref compositing | `1K`, `2K`, `combineImages: true`, **up to 10 input images** | `$0.02` (both `1K` and `2K`) |
| `bria-bg-remover` (`/image/background-remove`) | Crisp alpha cutouts of subjects, avatars, physical devices/products | Single image (or encrypted LPL up to 25 MiB) | `$0.03` |
| `upscaler` (`/image/upscale`) | Sharp 2× or 4× pixel enlargement (`private`) | `scale: 2` or `4` | `$0.02` (2×) / `$0.08` (4×) |

*Optional user override:* If the user explicitly requests native `4K` image generation/editing or 11–14 reference images in one composite, `nano-banana-3` / `nano-banana-3-edit` (`1K`/`2K`/`4K`, up to 14 refs) is available on Tokentide.

## 2. Default Video Lineup — Kling 4.5 Preview (ALL Videos)

| Model ID | Role | Constraints | List Price (5 s) |
|---|---|---|---|
| `kling-v4-5-preview-image-to-video` | **Hero Living Screens (`1080p`), seamless `start == end` atmospheric loops (`1080p`), A→B scene transitions (`1080p`), background wall cards & living circular portraits (`480p` on Pro, `1080p` on Max)** | `480p` or `1080p`, **`3s–45s`**, supports **start frame + end frame** (`image_url` + `end_image_url`), `aspect_ratios: []` (inherits from input image, ratio `0.4–2.5`, min short side `300px`), **`audio: true`, `audio_configurable: false`** | `$0.31` (`480p`) · `$1.23` (`1080p`) |
| `kling-v4-5-preview-text-to-video` | Pure B-roll clips when no seed frame exists | `480p` or `1080p`, `3s–45s`, `16:9/9:16/1:1/4:3/3:4/21:9`, `audio_configurable: false` | `$0.31` (`480p`) · `$1.23` (`1080p`) |

*Optional user override:* If the user explicitly asks for multi-image reference-to-video (up to 20 images + 5 audio clips) or a lower-cost `720p` video tier, `muse-video-2-image-to-video` and `muse-video-2-reference-to-video` (`720p`, `4s–30s`, `$0.25` list for 5 s) are available on Tokentide.

### Engineering rules for `kling-v4-5-preview-*`
1. **Never send `"audio": false`**: `audio_configurable` is `false` (audio is always generated). Always mute background Living Screens in Remotion (`<OffthreadVideo muted />`) so the engineered SFX + score mix stays spotless.
2. **Never send `aspect_ratio` on `kling-v4-5-preview-image-to-video`**: its `aspect_ratios` array is empty; size the input keyframe to the target aspect ratio (`16:9` for widescreen cards/backdrops, `1:1` for circular portraits; short side ≥ 300 px).
3. **Smart `480p` vs `1080p` tiering (Pro default):**
   - Use **`1080p`** for full-screen volumetric backdrops (`start == end` seamless loop) and large foreground Hero Cards (`700+ px` wide).
   - Use **`480p`** (`~4×` less spend!) for small background wall cards (`≤370 px` wide, depth-blurred) and circular living portraits (`≤180 px` diameter) — visually indistinguishable inside small masked slots!
   - On **Max**, use **`1080p`** across every video shot.
4. **Seamless infinite loops (`start == end`):** pass the exact same image as both `image` (`image_url`) and `end_image` (`end_image_url`) with prompt phrasing like `"subtle slow continuous looping motion, seamless infinite loop returning smoothly to the exact opening frame, locked static camera, zero cuts"`. This works both for atmospheric backgrounds AND for living portraits/cards!
5. **Living Portraits prompt recipe:** seed from a sharp `1:1` `muse-image-2-edit` portrait (`≥768×768`), pass the same image as `end_image` for a seamless loop (or leave open for natural 5 s smile/nod): `"subtle living portrait: natural eye blink, warm confident slight smile and gentle nod, locked static studio camera, bright blurred office background, no zoom, no text"`.

## 3. Audio Lineup
- **Score:** `lyria-3-pro` (`$0.10` list flat per cue up to ~3 min) — always verify 0 leaked vocals with `audio.py check-instrumental`! Use `elevenlabs-music-v2-5` (`force_instrumental: true`) for single continuous tracks >3 min.
- **Tactile Motion SFX:** `elevenlabs-sound-effects-v2` (`$0.01` list for 2–3 s hits, prompts ≤450 chars, English, `"no music, no speech"`).

## 4. Rate Limits & Low Tide Batching
- Image requests pace at account RPM (`4/min` on new accounts).
- Spend velocity limit (list-$/min, counted even on free use): `media_batch.py` paces queues automatically via `Retry-After` and caps concurrent jobs at ≤5.
- For batch agency campaigns that can wait, pass `--lane lowtide` with automatic Standard fallback.
