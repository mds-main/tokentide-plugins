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

## 1. Default Pro tier, flagship Max concierge & the first question
Unless the user explicitly states different models or another tier in their request, **ALWAYS propose the
`Pro` tier by default**:
- **Video (Pro):** **Seedance 2.5 Flash** (`seedance-2-5-flash-image-to-video-basic`, native `720p` clips
  with optional native sound, assembled into a crisp `1080p` master; `seedance-2-5-flash-reference-to-video-basic`
  for R2V)
- **Video (Max flagship):** **Seedance 2.5** (`seedance-2-5-image-to-video-basic`, higher-resolution native
  **`1080p` / `4K`** clips by default) — **PLUS** a live, dynamically fetched menu of state-of-the-art
  `1080p`/`4K` video models from Tokentide's catalog (`model_tiers.md` → *Max — State-of-the-art
  high-resolution video options*) so the user can pick their favorite SOTA model and resolution.
- **Voice-over (Pro & Max):** **ElevenLabs TTS v4 Turbo** (`elevenlabs-tts-v4-turbo`)
- **Music (Pro & Max):** **Lyria 3 Pro** (`lyria-3-pro`, SOTA cinematic composition up to ~3 min/cue at a
  flat per-track price; chain per-act cues via `audio.py score` for longer videos) — **PLUS** a live SOTA
  music menu in `model_tiers.md` featuring **ElevenLabs Music v2.5** (`elevenlabs-music-v2-5`, exact 3–600 s
  continuous tracks + native `force_instrumental: true`), **MiniMax Music 2.6** (`minimax-music-v26`, vocal
  songs or instrumental), and **Sonilo V1.1 Music** (`sonilo-v1-1-music`, commercial-use-safe 1–600 s).
- **Sound effects (Pro & Max):** **ElevenLabs Sound Effects v2** (`elevenlabs-sound-effects-v2`, SOTA foley,
  impacts & native `loop: true` ambient beds, 1–22 s, pennies per video; pair with `sonilo-v1-1-sound-effects`
  only if a single non-looped bed > 22 s is needed).
- **Images:** live Tokentide Pareto frontier (Artificial Analysis + Arena) Pro-level or Max-level picks from `models.py tiers`.

Ask in the user's language, with the multiple-choice question tool when the app has one (plain words, no
model jargon):

> Before we generate anything: by default I recommend our **Pro** tier — **Seedance 2.5 Flash** (`720p`
> clips mastered to `1080p`) for video, **ElevenLabs TTS v4 Turbo** for voice-over, **Lyria 3 Pro** for
> original music, and **ElevenLabs Sound Effects v2** for FX, paired with the best-value live Pro image
> models on Tokentide — and I'll show you the full itemized estimated quote for the whole video (video,
> images, voice-over, music and SFX) before spending anything. How would you like to choose the models?
> 1. **Pro (Recommended).** Seedance 2.5 Flash (`720p` clips → `1080p` master) + ElevenLabs v4 Turbo +
>    Lyria 3 Pro music + ElevenLabs Sound Effects v2 + live Pro image models.
> 2. **Max (Flagship 1080p / 4K studio experience).** Higher-resolution **Seedance 2.5** (`1080p` / `4K`) by
>    default — or pick from live state-of-the-art `1080p`/`4K` video and SOTA music models (Lyria 3 Pro /
>    ElevenLabs Music v2.5) — plus top flagship image, voice & SFX models with concierge creative checkpoints.
> 3. **Compare Essential / Pro / Max levels.** Show all three price/quality tiers side by side from
>    Tokentide's live catalog (powered by Tokentide's daily Pareto frontier across image, video, voice and music, with Arena fallback).
> 4. **I'll choose my own models.** Tell me which models you'd like; I'll check Tokentide availability and
>    give you the full itemized quote first.

- For a new batch in a project that already has models, add: **keep the same models as last time**
  (then re-price the whole video with `models.py cost`, §5).
- Skip the question when the user already explicitly named models or a level in the request (follow their
  exact choice, filling any unnamed jobs from the Pro default stack), or when the request is research/strategy
  only (ask and quote before production starts).
- User away (said to proceed without them): use `--tier pro` (Seedance 2.5 Flash + ElevenLabs v4 Turbo)
  if its total fits the budget cap, else Essential, and say so in one line.
- **Hard gate:** NEVER run any paid image, video, voice-over, or music generation until you have shown the
  user the full itemized estimated quote for the whole video (§5) and received confirmation!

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
3. Jobs the user didn't name: fill them from the **Pro default stack** (`models.py tiers` → `--tier pro`:
   **Seedance 2.5 Flash** for video, **ElevenLabs TTS v4 Turbo** for voice-over, **Lyria 3 Pro** for music,
   **ElevenLabs Sound Effects v2** for SFX, and Pro-level images) and state every model you filled in, so
   the user can change any of them.
4. `python3 SKILL_DIR/scripts/models.py choose --project P --tier pro <user_overrides...>`
   (`--tier default` is an exact alias; `i2v_audio`, for shots with real sound, defaults to the video model
   when it makes sound — Seedance 2.5 Flash includes native audio).
5. Show the **complete itemized estimated quote for the whole video** (§5: video + images + voice-over +
   music + SFX = total) and wait for an OK before the first paid step.

## 3. Path B: recommended levels: Arena ratings and the skill's estimate
```bash
python3 SKILL_DIR/scripts/models.py tiers --project P --videos <n>
```
- **Video and images** are rated by the **Arena leaderboard** (arena.ai): Bradley-Terry scores from blind,
  pairwise votes by real people. Arena publishes its leaderboards as an open dataset under **CC BY 4.0**
  (https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset), which allows commercial reuse with credit.
  The script reads it through Hugging Face's dataset viewer (plain JSON, no website scraping) and keeps it a day
  in `P/arena.json`. Boards: image to video (video clips), multi-image editing (product images: a real product
  placed into a scene; image editing overall when that category can't be read), text to image (backgrounds).
- **Voice and music** have no open leaderboard the skill may use, so their levels come from **the skill's own
  estimate**: a rough prior per maker or model family, adjusted for recency (newest version first, 🆕) and
  tier words (HD/Max vs Turbo/Flash). Present those as "our recommendation", never as independent ratings.
- It takes the **30 most recent models** per job from the live catalog, prices them (free quotes for video and
  music, catalog prices for images and voices) and writes `P/model_tiers.md` (read it) and `.json`: per job the
  Essential, Pro and Max model, and per level the cost per video and for the batch, marked quote or estimate.
- **Not rated by Arena** lists recent video and image models Arena doesn't rate yet (new, or not on its
  leaderboard): they are not offered as levels. Offer a brand-new one as a test take instead (§8).
- **Credit Arena** whenever you show its ratings, with the credit line at the top of `model_tiers.md` (or in
  short: "Quality ratings: Arena leaderboard (arena.ai), CC BY 4.0; combined with Tokentide prices; Arena doesn't
  endorse these recommendations"). Don't use Arena's logo.
- Arena's dataset unreachable (no network, or a sandbox that allows only api.tokentide.app: allow
  `datasets-server.huggingface.co`): the script uses an older `arena.json` if there is one (it says so), else
  every level rests on the estimate and `model_tiers.md` says "No leaderboard ratings this time"; tell the user
  the levels are "estimated, without independent ratings". `--ratings none` does the same on purpose;
  `--refresh-ratings` reads the dataset again; `--ranks FILE` uses a hand-made ratings file instead.
- Then ask the user to pick a level (§4) and `python3 SKILL_DIR/scripts/models.py choose --project P --tier <level>`.

## 4. Presenting the levels and announcing the models
Ask in the user's language, in plain words: no scores, no frontier, no per-second prices. Use the batch totals
from `model_tiers.md`:

> Here are three levels for your 3 videos. Video and image models are rated by the Arena leaderboard
> (arena.ai, blind votes by real people); for voice and music it's our own recommendation. Prices are Tokentide's
> prices right now.
> - **Essential**: the best-rated models among the most affordable ones. Ideal for testing ideas and posting
>   often. Quote: $5.80.
> - **Pro (Recommended default)**: **Seedance 2.5 Flash** (`720p` clips → `1080p` master) for video,
>   **ElevenLabs TTS v4 Turbo** for voice-over, **Lyria 3 Pro** for music, and **ElevenLabs Sound Effects v2**
>   for FX, paired with the best-value Pro image models. Ideal for main videos, walkthroughs and campaigns. Quote: $18.
> - **Max (Flagship 1080p / 4K)**: **Seedance 2.5** at native `1080p` (or `4K`) by default — plus a curated
>   live menu of state-of-the-art `1080p`/`4K` video and SOTA music models (Lyria 3 Pro / ElevenLabs Music v2.5)
>   to choose from — paired with the highest-rated image, voice and SFX models and white-glove creative sign-offs.
>   For launches and hero films. Quote: $38.

### Flagship Max concierge interaction (when the user chooses Max)
Make **Max** feel like working with a boutique creative director — elevated, tailored, zero guesswork:
1. **Present the live SOTA video & music/SFX pickers** from `P/model_tiers.md` (using the multiple-choice
   question tool when available):
   - **Video:** lead with **Seedance 2.5 (`1080p` / `4K`, Max default)** alongside the top dynamically fetched
     `1080p`/`4K` SOTA alternatives currently live on Tokentide (with Arena rank when rated, supported
     resolutions, audio/end-frame strengths, and live 5 s price), and confirm **`1080p`** vs **`4K`**.
   - **Music & SFX:** default to **Lyria 3 Pro** (richest cinematic musicality up to ~3 min/cue; chain per-act
     with `audio.py score` for longer stories) + **ElevenLabs Sound Effects v2** (SOTA foley & native looping
     ambience), and offer **ElevenLabs Music v2.5** (`music=elevenlabs-music-v2-5`) whenever the user wants a
     single continuous track > 3 min (up to 10 min) with strict native `force_instrumental: true`, or
     **MiniMax Music 2.6** (`music=minimax-music-v26`) for structured vocal songs.
   - Run `models.py choose --project P --tier max` plus any `i2v=<id>` / `music=<id>` / `sfx=<id>` overrides.
2. **White-glove creative checkpoints:** Before animating video clips, briefly confirm the Visual Bible /
   Style Master look, voice tone & language, music mood/key/BPM & soundscape plan, and show the keyframe
   contact sheets side by side so the user approves the exact look of every hero frame before paying for
   `1080p`/`4K` video generation.
3. Always show the exact updated itemized quote (`models.py cost --project P --resolution <1080p|4k> ...`)
   before running any paid generation.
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

## 5. Mandatory whole-video estimated quote (ALWAYS before any generation!)
**NEVER start paid generation (keyframes, video clips, voice-over, music, or SFX) without first showing
the user the itemized estimated quote for the WHOLE video and getting confirmation.** Run:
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
- Per job: the 30 most recent models of that kind in the live catalog (image-to-video models for video, image
  editors with ≥ 2 input images for product shots, image generators for backgrounds, voices from both
  `/audio/speech` and the queued audio route, music models excluding lyrics-required-only models, and SFX models).
- Only rated (Arena, or the estimate for voice, music and SFX) and priced models count. They form a
  **price/quality frontier**: the models no other model beats on both price and quality. Its price range is
  split in three equal steps (on a log scale): **Essential** = the best rated in the cheapest third; **Pro**
  *(recommended default)* = pinned to **Seedance 2.5 Flash** (`720p`) for video, **ElevenLabs TTS v4 Turbo**
  for voice, **Lyria 3 Pro** for music, and **ElevenLabs Sound Effects v2** for SFX when available in the live
  catalog, plus the best rated up to the second third for images; **Max** = pinned to **Seedance 2.5**
  (`1080p`/`4K`) + **ElevenLabs TTS v4 Turbo** + **Lyria 3 Pro** + **ElevenLabs Sound Effects v2** (with live
  SOTA video & music/SFX pickers) plus the best rated at any price for images. With three or more frontier
  models the levels are three different models; with fewer, levels share a model (§4 says how to explain it).
  A model off the frontier is never offered as a level: some other model is both cheaper and better rated.
- Unit prices: per second of video (at the planned resolution, or the nearest one the model offers), per image,
  per 1,000 characters of voice, per music track/cue, per sound effect.
- Some models are never picked by default (ElevenLabs TTS v4: the skill uses ElevenLabs TTS v4 Turbo instead), so
  they never appear as a level or an option.
- Clips with real sound use the level's video model when it makes sound, else the best-rated one with sound that
  costs no more. Sound effects are ranked on their own frontier (Essential = low-cost SFX; Pro & Max = SOTA
  ElevenLabs Sound Effects v2, falling back to the top frontier SFX model when unavailable).

## 7. Apps without a shell
Same flow with the connector's tools: `list_models` (types `video`, `inpaint`, `image`, `tts`, `music`) for the
available models and their prices, `get_model` for a model's release date and details, `price_video_job` /
`price_music_job` for free quotes. For ratings, read Arena's dataset with your web tool as JSON, e.g.
`https://datasets-server.huggingface.co/first-rows?dataset=lmarena-ai/leaderboard-dataset&config=image_to_video&split=latest`
(configs `image_to_video`, `image_edit`, `text_to_image`; use the `overall` rows, or `multi_image_edit` for product
images), and judge voice and music yourself (say it's your recommendation). Pick the three levels by the same rules
(§6) among recent models, add up the plan (§10) by hand, credit Arena, and call the total a quote only if every
line came from a quote or a listed price; otherwise an estimate.

## 8. Detailed options per job and switching later
`models.py recommend --project P` lists Premium / Alt premium / Balanced / Budget / Newest
🆕 / Private options per job (including `r2v` and `t2v`) with max duration, resolution, sound, end frame, privacy
and price. Use it to switch one job, to find a Private model for a confidential product, or when a 🆕 model
appears: offer one test take next to the current pick. Switch with `models.py choose --project P <job>=<id>`;
never switch silently mid-batch. Re-run `tiers` (or `recommend`) before each new batch.

## 9. Capability rules & defaults
- **Required defaults (always propose first unless the user specifies otherwise):** **Seedance 2.5 Flash**
  (`seedance-2-5-flash-image-to-video-basic`) for video, **ElevenLabs TTS v4 Turbo**
  (`elevenlabs-tts-v4-turbo`) for voice-overs, **Lyria 3 Pro** (`lyria-3-pro`) for music, and **ElevenLabs
  Sound Effects v2** (`elevenlabs-sound-effects-v2`) for sound effects.
- **Music model routing (getting the best score per use case):**
  - **Lyria 3 Pro (`lyria-3-pro`, Pro & Max default, $0.10 list flat/cue):** richest cinematic musicality and
    structure up to ~3 min/cue. Accepts no `duration_seconds` or `force_instrumental` API param (`audio.py`
    automatically embeds a duration hint `+3 s` and anti-vocal guard in the prompt). Always run
    `audio.py check-instrumental` to verify 0 leaked vocals; for >2.5–3 min or multi-act arcs, generate
    per-act cues in one shared key/BPM/palette and chain with `audio.py score --cues ...`.
  - **ElevenLabs Music v2.5 (`elevenlabs-music-v2-5`, SOTA Max alternative, $0.69 list/60 s bucket):** pick
    when you want exact `duration_seconds` from **3 s to 600 s (10 min)** in a single continuous track AND
    strict native `force_instrumental: true` (zero vocal-leak risk).
  - **MiniMax Music 2.6 (`minimax-music-v26`, $0.18 list flat):** best for structured songs with custom
    lyrics (`[Verse]`/`[Chorus]` via `lyrics_prompt`) or native `force_instrumental: true` (300-char prompt limit).
  - **Sonilo V1.1 Music (`sonilo-v1-1-music`, $0.002875/s list):** commercial-use-safe, exact 1–600 s duration.
- **SFX model routing:**
  - **ElevenLabs Sound Effects v2 (`elevenlabs-sound-effects-v2`, Pro & Max default, $0.0023/s list):**
    SOTA foley, impacts, tactile UI and **native `loop: true`** seamless ambient beds (`1–22 s`, ≤450-char
    prompt). Pair with `audio.py sfx-prep` to calibrate loudness directly to VO p95 and shape J/L-cut beds.
  - **Sonilo V1.1 Sound Effects (`sonilo-v1-1-sound-effects`, $0.00207/s list):** switch when you need a
    single non-looped ambient bed longer than 22 s (up to **180 s**) or commercial-use-safe SFX.
  - **MMAudio V2 (`mmaudio-v2-text-to-audio`, $0.00092/s list):** low-cost Essential drafts (1–30 s).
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
