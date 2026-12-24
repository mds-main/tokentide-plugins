# Choosing models (always from the live catalog)

New image, video, voice and music models land on Venice almost every week, and Tokentide's prices move
through the UTC day. So the skill never hard-codes a model: every new request starts by asking the user how
to choose them, checks the live catalog, prices the choice, and tells the user the total before anything is
made. Specs then refer to the choice by alias (`@i2v`, `@keyframe`, …).

## Contents
1. The first question
2. Path A: the user names the models
3. Path B: recommended levels (Essential / Pro / Max): Tokentide Pareto frontier, Arena ratings and fallback estimate
4. Presenting the levels and announcing the models
5. The total price: quote or estimate
6. How the levels are picked
7. Apps without a shell
8. Detailed options per job and switching later
9. Capability rules that override ratings
10. Cost model
11. Fallback snapshot (Nov 2026) — only if the API is unreachable

## 1. Live Pareto tiers, flagship Max concierge & the first question
**Always run `models.py tiers --project P --videos <n>` BEFORE proposing models** (or call connector
`get_pareto_models` across `video_i2v`, `image`, `image_edit`, `tts`, `music` + `list_models` when
shell-less) so every recommendation reflects **today's live Tokentide Pareto frontier** — never recite
hard-coded model names from memory!

All three tiers are computed dynamically from `/v1/models/pareto` (combining Artificial Analysis + Arena
open leaderboards against live Tokentide prices, with Arena HF fallback):
- **Essential:** highest-rated model in the lowest-cost third of the live Pareto frontier for every job.
- **Pro (Recommended default):** best quality-per-dollar sweet spot in the middle band of the live Pareto
  frontier across video, images, voice-over, music and SFX.
- **Max (Flagship `>= 1080p` / `4K`):** highest Pareto Elo overall for every job — **strictly requiring
  `>= 1080p` / `4K` capability for video** — paired with live dynamically fetched menus of SOTA
  `>= 1080p`/`4K` video and SOTA music/SFX models (`model_tiers.md`) and concierge creative checkpoints.
- **🆕 Newly released (pending benchmark):** `models.py tiers` also spotlights models launched on Tokentide
  within the last 30 days that are not scored on Artificial Analysis / Arena yet, with live quoted prices,
  so you can offer brand-new releases as optional picks without distorting the Elo-backed tiers.

Read the actual winners from `P/model_tiers.md` and ask in the user's language, with the multiple-choice
question tool when available (plain words, plugging in the real live names and totals from `model_tiers.md`):

> Before we generate anything, I checked today's live Tokentide Pareto frontier and prices. By default I
> recommend **Pro** (`<live Pro video>`, `<live Pro image/edit>`, `<live Pro TTS>`, `<live Pro music>`,
> `<live Pro SFX>`), and I'll show the full itemized quote before spending anything. How would you like
> to choose the models?
> 1. **Pro (Recommended).** Today's live Pareto sweet spot across video, images, voice, music and SFX (`<Pro quote>`).
> 2. **Max (Flagship `>= 1080p` / `4K`).** Today's highest Pareto Elo `>= 1080p`/`4K` video leader (`<live Max video>`)
>    + top Pareto image, voice, music and SFX models, with SOTA pickers and concierge checkpoints (`<Max quote>`).
> 3. **Essential.** Best-rated low-cost Pareto models (`<Essential quote>`).
> 4. **I'll choose my own models** *(or try a 🆕 newly launched model from Tokentide, e.g. `<live 🆕 model>` if any)*.

- For a new batch in a project that already has models, add: **keep the same models as last time**
  (then re-price the whole video with `models.py cost`, §5).
- Skip the question when the user already explicitly named models or a level in the request (follow their
  exact choice, filling any unnamed jobs from the Pro default stack), or when the request is research/strategy
  only (ask and quote before production starts).
- User away: *Spending approval* in `SKILL.md` says whether you may spend and which level to use.

## 2. Path A: the user names the models
1. Find each name in the live catalog (names as the user wrote them, any spelling):
   ```bash
   python3 SKILL_DIR/scripts/models.py match "Kling 3 Pro" "nano banana 2.1" "ElevenLabs v4 Turbo" --project P
   ```
   It answers AVAILABLE (with the model ids and the jobs each can do: `i2v` video, `keyframe` product images,
   `scene` backgrounds, `tts` voice, `music`, `sfx`) or NOT AVAILABLE on Tokentide, with the closest models.
2. Use only models Tokentide offers. For one that isn't available, say so plainly ("Sora 2 isn't available on
   Tokentide") and offer the closest available models, or the recommended level for that part (path B).
   One name can cover several jobs (Kling makes video and images): use it only for the jobs the user meant.
   **ElevenLabs TTS v4 is never a default:** when the user says "ElevenLabs v4", use ElevenLabs TTS v4 Turbo
   (`match` suggests it); choose `elevenlabs-tts-v4` only if they explicitly want that exact, non-Turbo model.
3. Jobs the user didn't name: fill them from today's live Pareto **Pro** tier (`models.py tiers` →
   `--tier pro`) and state every model you filled in, so the user can change any of them.
4. `python3 SKILL_DIR/scripts/models.py choose --project P --tier pro <user_overrides...>`
   (`--tier default` is an exact alias; `i2v_audio`, for shots with real sound, defaults to the video model
   when it makes sound — Seedance 2.5 Flash includes native audio).
5. Show the itemized quote for the whole video (§5) and get it approved.

## 3. Path B: recommended levels — Tokentide Pareto frontier, Arena ratings & new releases
```bash
python3 SKILL_DIR/scripts/models.py tiers --project P --videos <n>
```
- **Primary quality source — Tokentide daily Pareto API (`/v1/models/pareto`):** combines **Artificial
  Analysis** and **Arena** (CC BY 4.0) Elo ratings across `video_i2v`, `video_t2v`, `image`, `image_edit`,
  `tts` and `music`, calibrated and priced against Tokentide's live catalog. Cached 24 h in `P/arena.json`.
- **Automatic fallback:** if any board is unavailable from `/v1/models/pareto`, `models.py` falls back
  per-board to **Arena's open Hugging Face dataset** (`lmarena-ai/leaderboard-dataset`, CC BY 4.0) for video
  and images, and to the skill's estimate (`AUDIO_PRIOR`, always used for SFX where no public Elo board exists).
- It considers the **30 most recent models plus all Pareto-frontier models** per job from the live catalog,
  quotes them live (HD `>= 720p` baseline for Essential/Pro video, `>= 1080p` for Max video; default `1K`
  resolution for images matching `/v1/models/pareto`), and writes `P/model_tiers.md` and `.json`.
- **🆕 Newly released (pending benchmark):** models added in the last 30 days that aren't on Artificial
  Analysis / Arena yet are quoted live and highlighted in their own table in `model_tiers.md` so you can
  offer them as optional picks without distorting the Pareto levels.
- **Credit the sources** whenever you show ratings, using the credit line at the top of `model_tiers.md`.
- Then ask the user to pick a level (§4) and `python3 SKILL_DIR/scripts/models.py choose --project P --tier <level>`.

## 4. Presenting the levels and announcing the models
Ask in the user's language, in plain words, plugging in the real model names and batch totals from `model_tiers.md`:

> Here are three levels for your N videos, ranked on today's Tokentide Pareto frontier (Artificial Analysis +
> Arena quality ratings against live Tokentide prices):
> - **Essential**: `<live Essential models>` — best rated among the lowest-cost models. Quote: `$X`.
> - **Pro (Recommended)**: `<live Pro models>` — best quality-per-dollar balance on the frontier. Quote: `$Y`.
> - **Max (Flagship `>= 1080p` / `4K`)**: `<live Max models>` — highest-rated flagship models (`>= 1080p`/`4K`
>   video) plus live SOTA video/music pickers and creative sign-offs. Quote: `$Z`.
> - *(If `model_tiers.md` lists 🆕 newly released models pending benchmark, mention them in one line as an optional pick.)*

### Flagship Max concierge interaction (when the user chooses Max)
Make **Max** feel like working with a boutique creative director — elevated, tailored, zero guesswork:
1. **Present the live SOTA video & music/SFX pickers** from `P/model_tiers.md` (using the multiple-choice
   question tool when available):
   - **Video:** lead with today's live Pareto **Max** winner (`>= 1080p`/`4K`) alongside the top dynamically
     fetched `>= 1080p`/`4K` SOTA alternatives and any 🆕 brand-new high-res releases live on Tokentide
     (with Pareto Elo, supported resolutions, audio/end-frame strengths, and live 5 s price), and confirm
     **`1080p`** vs **`4K`**.
   - **Music & SFX:** lead with today's live Pareto **Max** music and SFX picks from `model_tiers.md`, and
     highlight capability-specific alternatives (e.g. a continuous 3–600 s engine with native
     `force_instrumental: true` when the track exceeds 3 min, or a vocal-lyrics engine for songs).
   - Run `models.py choose --project P --tier max` plus any `i2v=<id>` / `music=<id>` / `sfx=<id>` overrides.
2. **White-glove creative checkpoints:** Before animating video clips, briefly confirm the Visual Bible /
   Style Master look, voice tone & language, music mood/key/BPM & soundscape plan, and show the keyframe
   contact sheets side by side so the user approves the exact look of every hero frame before paying for
   `1080p`/`4K` video generation.
3. Re-quote with the chosen models and resolution (`models.py cost --project P --resolution <1080p|4k> ...`).
> Which level would you like?

- Write "Quote: $X" when the table says quote, and "About $X (estimate)" when it says estimate (§5).
- When two levels use the same model for a job, say it in one line: "For music, all three levels use the same
  model: it is both the best rated and the most affordable." That is accurate, not a gap.
- Name the levels like this, and keep them the same throughout the conversation:

| Language | Essential | Pro | Max |
|---|---|---|---|
| English, German | Essential | Pro | Max |
| Spanish | Esencial | Pro | Max |
| French | Essentiel | Pro | Max |
| Portuguese | Essencial | Pro | Max |
| Italian | Essenziale | Pro | Max |
| Japanese | エッセンシャル | プロ | マックス |
| Chinese | 基础版 | 专业版 | 旗舰版 |
Other languages: translate "Essential" naturally and keep "Pro" and "Max".

Once the user picks (and after `choose`), tell them the models in plain words, one line per part, saying only
what the data supports (its rating, sound included, price), then the total from `models.py cost` (§5):

> Pro it is. These are the models that will make your videos:
> - **Video:** Seedance 2.5 Flash (our Pro default for turning images into video; sound included)
> - **Product images:** Grok Imagine 2.0 (rated #7 on Arena for editing with several images: it places your real
>   product in new scenes)
> - **Backgrounds:** Grok Imagine 2.0
> - **Voice:** ElevenLabs TTS v4 Turbo (our Pro default voice model)
> - **Music:** Lyria 3 Pro (our Pro & Max default original score model)
> - **Sound effects:** ElevenLabs Sound Effects v2 (our Pro & Max default foley & looping ambience model)
>
> Quality ratings: Arena leaderboard (arena.ai), CC BY 4.0.
>
> **Quote: $18.40 for 3 videos** at today's prices. Extra retakes would cost more. Shall I start?

(The models and prices in these examples are illustrative; use the ones in `model_tiers.md` and `cost`.)

## 5. The total price: quote or estimate
The user approves this price before any paid step (*Spending approval* in `SKILL.md`). Run:
```bash
python3 SKILL_DIR/scripts/models.py cost --project P --videos <n>          # the chosen models
python3 SKILL_DIR/scripts/models.py cost --project P --tier default --videos <n>   # default stack before choosing
```
Pass the **real planned numbers** for this specific video (`--shots`, `--takes`, `--clip-seconds`,
`--resolution`, `--audio-shots`, `--keyframes`, `--scenes`, `--vo-chars`, `--music-seconds`, `--music-cues`,
`--sfx`, `--sfx-seconds`, `--cutouts` — set any unused part to `0`, e.g. `--vo-chars 0` for a music-only
film or `--shots 0` for a pure real-screenshot guide; for >180 s videos on Lyria 3 Pro, `models.py cost`
automatically counts multiple cues unless you pass `--music-cues <k>`). Show the user every cost component cleanly:
- **Video clips** (model, count × length, subtotal)
- **Images / keyframes & scenes** (model, count, subtotal — or `$0` if using real captures/photos)
- **Voice-over** (model, approximate character count, subtotal — or `$0` if none)
- **Music & SFX** (model, duration/count, subtotal — or `$0` if none)
- **Total estimated quote** (`QUOTE` vs `ESTIMATE`, plus Low Tide price when cheaper)
It prints **QUOTE** or **ESTIMATE**:
- **QUOTE**: every line is a live Tokentide price: a free quote for video, music, sound effects and queued
  voices, the catalog price × today's multiplier for images and other voices. Tell the user "Quote: $X for N
  videos at today's prices", and that retakes beyond the plan cost extra. Prices change through the UTC day (they
  fall towards 00:00 UTC) and are locked when each job is queued.
- **ESTIMATE**: a price couldn't be fetched live (a quote failed, a model has no price; the output says which),
  so an earlier price stands in or the line is missing. Say it plainly: "About $X. This is an estimate: the final
  price may vary."
- It also compares the total with the project's budget cap (ask before raising it) and, when cheaper, shows the
  Low Tide price (slower, best-effort: offer it for batches that can wait).
- Once the specs exist, `video.py run --spec … --dry-run` quotes each video exactly; re-quote before a big batch.

## 6. How the levels are picked
- Per job: the 30 most recent models of that kind in the live catalog plus every model on Tokentide's live
  Pareto frontier (image-to-video models for video, image editors with ≥ 2 input images for product shots,
  image generators for backgrounds, voices from both `/audio/speech` and the queued audio route, music models
  excluding lyrics-required-only models, and SFX models).
- Only rated (`/v1/models/pareto`, Arena HF fallback, or the estimate for SFX / offline) and priced models
  count. They form a **price/quality Pareto frontier**: the models no other model beats on both price and
  quality. Its price range is split in three equal steps (on a log scale):
  - **Essential** = best rated in the cheapest third;
  - **Pro** *(recommended default)* = best rated up to the second third (the price/quality sweet spot);
  - **Max** *(flagship)* = highest rated at any price — and for **video (`i2v`)**, strictly filtered to
    models supporting **`>= 1080p`** (quoted at `>= 1080p`) so Max is always the flagship HD/4K leader.
  No model is hard-coded to any tier: as soon as a newer model enters the Pareto frontier, Essential, Pro
  and Max update automatically. With three or more frontier models the levels are three different models;
  with fewer (for example when one model dominates both price and quality, as often happens on `tts` or
  `music`), levels share that winner (§4 says how to explain it).
- Unit prices: per second of video (HD `>= 720p` baseline for Essential/Pro, `>= 1080p` for Max), per image
  (default resolution matching `/v1/models/pareto`), per 1,000 characters of voice, per music track/cue, per
  sound effect.
- Policy exclusions: models in `NOT_DEFAULT` (`elevenlabs-tts-v4` -> `elevenlabs-tts-v4-turbo`) are never
  picked by default unless explicitly requested by the user.
- `@i2v_audio` uses the level's video model when it makes sound, else the best-rated one with sound that costs
  no more. `@r2v` automatically picks the `-reference-to-video` sibling of the level's `@i2v` model when
  available, else the highest-rated compatible R2V model.

## 7. Apps without a shell
Same flow with the connector's tools: call `get_pareto_models` for `video_i2v`, `image`, `image_edit`, `tts`
and `music` (with `include_dominated: true` when comparing tiers) plus `list_models` (`video`, `inpaint`,
`image`, `tts`, `music`) to spot **🆕 newly released** models (<30 days) and SFX models, and
`price_video_job` / `price_music_job` for free live quotes. Pick Essential / Pro / Max by the exact same rules
(§6, with Max video requiring `>= 1080p`), add up the plan (§10) by hand, credit Artificial Analysis + Arena,
and call the total a quote only if every line came from a live quote or listed price; otherwise an estimate.

## 8. Detailed options per job and switching later
`models.py recommend --project P` lists Premium / Alt premium / Balanced / Budget / Newest
🆕 / Private options per job (including `r2v` and `t2v`) with max duration, resolution, sound, end frame, privacy
and price. Use it to switch one job, to find a Private model for a confidential product, or when a 🆕 model
appears: offer one test take next to the current pick. Switch with `models.py choose --project P <job>=<id>`;
never switch silently mid-batch. Re-run `tiers` (or `recommend`) before each new batch.

## 9. Capability rules & routing
- **Always start from live Pareto (`models.py tiers`):** never hard-code model IDs in specs or proposals;
  only override the live Pareto pick when a shot requires a specific capability below or the user names a model.
- **Music capability overrides:**
  - Flat-rate cinematic engines (e.g. `lyria-3-pro`, ~3 min/cue): richest musicality; accept no
    `duration_seconds` or `force_instrumental` API param (`audio.py` injects duration + anti-vocal guards;
    always run `audio.py check-instrumental` and chain per-act cues with `audio.py score --cues ...`).
  - Continuous long-track engines (e.g. `elevenlabs-music-v2-5`, 3–600 s): override when you need a single
    continuous track > 3 min AND strict native `force_instrumental: true`.
  - Structured vocal songs (e.g. `minimax-music-v26`): override when custom `[Verse]`/`[Chorus]` lyrics are wanted.
  - Commercial-safe duration-exact engines (e.g. `sonilo-v1-1-music`, 1–600 s): override when required.
- **SFX capability overrides:**
  - Native looping engines (e.g. `elevenlabs-sound-effects-v2`, 1–22 s, `loop: true`, ≤450-char prompt):
    pair with `audio.py sfx-prep` to calibrate loudness to VO p95 and shape J/L-cut beds.
  - Long single-pass ambient beds > 22 s (up to 180 s): switch to `sonilo-v1-1-sound-effects`.
- **If Seedance `-basic` returns `409 needs_consent` on a person-bearing shot** → explain plainly to the
  user and offer switching those shots to **Kling (V3 / O3)** or **Veo (3.x)** (and `@r2v` with `elements`
  for multi-shot facial continuity). Never silently override the user's model choice without telling them.
- **Web apps / SaaS / software video guides** → real captured UI screenshots animated by `assemble.py`
  (`shots[].image` + focal zoom/pan) cost **$0** in image/video generation. Pass the actual number of
  generative shots to `models.py cost` (e.g. `--shots 0` or `--shots 1` if only adding a conceptual intro,
  plus `--music-seconds` and `--vo-chars`) so the quote reflects real spend accurately!
- **Multi-person / multi-reference compositing** → check `maxInputImages` (`models.py show <id>`):
  compositing a scene + two people needs an edit model supporting ≥3 input images (some support up to 8).
- Diegetic sound needed (pour, ocean, footsteps, ambience) → an `i2v_audio` pick with sound; otherwise
  silent clips (cheaper) and voice/music in post.
- Exact first and last frames (loops, match cuts, facial anchoring) → a model with end-frame support.
- Consistent character/person/mascot across shots → `r2v` pick (e.g. Kling O3 `elements`).
- Confidential or unreleased material → Private option, or the user's explicit OK for Anonymized models.
- Long single takes (10–30 s) → check the max duration (`models.py show <id>`).
- Voice-over in another language → check the voice model speaks it (`audio.py voices`): the voice levels are
  an estimate and don't check languages.
- A key in privacy mode `private` hides background removal, most premium edit and video models and every music
  model (the reports warn at the top): the user sets mode `all` or `private_text` in the dashboard.

## 10. Cost model
The plan `cost` and `tiers` price, per video: 3 shots × 2 takes of 5 s at 1080p (1 shot with real sound), 3
product images per shot, 3 backgrounds, ~260 characters of voice-over (~15 s), a 20 s music track and 2 sound
effects of 2 s; plus 2 product cut-outs for the project. Pass the brief's numbers (`--videos`, `--clip-seconds`,
…). At Venice list prices (Nov 2026) budget levels cost ≈ $1–3 per video and top video models ≈ $10–25;
Tokentide's multiplier (0.50–0.90× through the UTC day, Low Tide down to 0.20×) takes 10–50% off list.
`budget.py --live` shows real charges and savings afterwards.

## 11. Fallback snapshot (Nov 2026) — use only if the API is unreachable
Image edit (keyframes): nano-banana-pro-edit (1K $0.18 · 2K $0.23 · 4K $0.35), seedream-v5-pro-edit
($0.06 + $0.00345/extra image), gpt-image-2-edit (high 1K $0.34), qwen-image-3-pro-edit ($0.05),
flux-2-max-edit ($0.12), firered-image-edit ($0.04, Private, single input).
Image generation: seedream-v5-pro (1K $0.06 · 2K $0.11), nano-banana-2 (1K $0.10), nano-banana-pro
(1K $0.18), gpt-image-2 (1K high $0.26), qwen-image-2-1-turbo ($0.02), z-image-turbo ($0.01).
Video: veo3.1-full-image-to-video (from $1.76 per 4 s at 720p/1080p, $2.64 at 4K), veo3.1-fast
(from $0.66), kling-v3-pro/standard-image-to-video (end frame, ≤15 s), kling-o3-pro-reference-to-video
($0.112/s silent, $0.140/s with audio), seedance-2-0/2-5 image-to-video (first+last frame, native
audio, 4–15 s / 4–30 s), wan-2.6–3.0, ltx-2.3/2.5, grok-imagine-*-private (R2V ≈ $0.063/s 480p,
$0.088/s 720p), runway-gen4-5, gemini-omni-flash-1-1, topaz-video-upscale (≈ $0.013/s 720p,
$0.025/s 1080p, $0.10/s 4K). Sora 2 is not on Venice (OpenAI removed its Sora 2 API on 24 Sep 2026).
Audio: elevenlabs-tts-v4-turbo ($0.046/1k chars, Pro & Max default), tts-kokoro (Essential default),
tts-chatterbox-hd / tts-minimax-speech-02-hd, elevenlabs/scribe-v2 (ASR default; fallback nvidia/parakeet-tdt-0.6b-v3).
Music: lyria-3-pro ($0.10 flat/cue up to ~3 min, Pro & Max default), elevenlabs-music-v2-5 ($0.69/60s bucket,
3–600s + native force_instrumental), minimax-music-v26 ($0.18 flat, lyrics or instrumental), sonilo-v1-1-music
($0.002875/s, 1–600s, commercial-safe), ace-step-15 ($0.03/60s, Essential).
SFX: elevenlabs-sound-effects-v2 ($0.0023/s, 1–22s, native loop: true, ≤450-char prompt, Pro & Max default),
sonilo-v1-1-sound-effects ($0.00207/s, 1–180s), mmaudio-v2-text-to-audio ($0.00092/s, 1–30s, Essential).
Any total from this snapshot is an **estimate** (§5).
