---
name: professional-video
description: Plan, direct and produce complete videos — cinematic films, personal stories, commercials, product campaigns, app and software walkthroughs, tutorials, explainers, trailers, documentaries, music videos, YouTube long-form, Shorts, TikToks, Instagram Reels, X and LinkedIn — in 16:9, 9:16 or 1:1 through the Tokentide API (a Venice-compatible API) and FFmpeg. Grounds every visual anchor first to prevent hallucination by intelligently combining autonomous browser or computer-use capture (pausing cleanly at login screens when gated), user-supplied reference photos for max consistency, and locked style or character sheets. Users name the models or pick Essential, Pro or Max with the total price up front; handles right-sized research or creative treatment, storyboarding, keyframes, video takes, voice-over, original music and SFX, captions, visual QA and delivery. For direct prompt-plus-assets R2V requests, see reference-video.
license: Proprietary (Tokentide Plugin License, see LICENSE in the plugin root). Use only with the Tokentide service.
metadata:
  internal: true
  version: 1.8.5
---

# Professional Video Studio (Tokentide)

Universal studio-grade video production for **any kind of video** — cinematic stories, personal and
event films, commercials, product launches, software and web walkthroughs, tutorials, documentaries,
explainers, trailers, music videos, real estate or venue showcases, and high-performing social content —
in `16:9`, `9:16` or `1:1`, using Tokentide's image, video, voice and music models (a Venice-compatible
API) and FFmpeg. Tokentide specifics live in `references/tokentide-api.md`.

`SKILL_DIR` below means the folder containing this file, and `P` the project folder created in phase 0
(e.g. `projects/my-video`); write both out in full in every command, since shell state may not persist
between calls. Scripts are stdlib-only Python: run `python3 SKILL_DIR/scripts/<script>.py -h` for
options and treat them as tools — read their source only when debugging. Paths inside a spec are
relative to `P`. Open each phase's reference file when you reach it.

This skill ships in the Tokentide plugin next to the **Tokentide connector**. The user signs in to
Tokentide once, when the connector asks; everything else is your job. Use the connector's tools for
quick answers in the conversation: `explain_pricing` (tide prices, Low Tide, quotes, job cutoffs),
`get_market` (live multipliers and the tide table), `estimate_cost`, `price_video_job` /
`price_music_job` (free quotes) and `get_account` (balance, caps, limits). The scripts do the generation
steps with their own key, which you link through the connector in phase 0 (`link_local_scripts`), so the
user never creates, copies or pastes a key. Never ask for one, and never print it.

**What each app can run** (the connector the plugin installs serves the media tools too):
| App | Phases | How |
|---|---|---|
| Claude Code, Codex, Grok Build, Antigravity (shell on the user's computer) | 0–12 | scripts + interactive **Tokentide Cinema Studio** HTML UI (`studio.py`, `references/studio-ui.md`); link scripts in phase 0, `doctor.py --fix` sets up FFmpeg; use browser/computer use to capture live websites or apps |
| Claude / ChatGPT with code execution that allows api.tokentide.app | 0–12 | scripts, as above (link again in each new sandbox) |
| Claude / ChatGPT without a usable shell | 0 (models), 1–5, 6–7 via tools, 11 | connector tools: `list_models`/`get_model` for options, `price_video_job` quotes, `generate_image`/`edit_image`/`compose_images` for keyframes, `start_video_job` + `check_video_job` and `start_music_job` + `check_music_job` for clips and music (finished files come back as download links: one complete download each, within 6 hours). No assembly, captions, voice-over mix or QA renders: hand over the clips, music and the spec, and say the edit needs Claude Code, Codex, Grok Build or an editor |

## Core principles (why every video comes out extraordinary)
- **Zero hallucination — ground every visual anchor first (`references/visual-grounding.md`).** Before
  writing a spec or generating a frame, run a **Reality Inventory** of every real-world or recurring
  subject (people/beings, readable interfaces/data, physical products/brands, real places/events, or
  invented worlds/characters) and gather the exact visual anchors via the smartest path:
  - **Capture autonomously whenever possible** (agentic browser, Playwright, Chrome DevTools, Computer
    Use, local scripts/workspace). If a live web app or resource is gated behind login/SSO/2FA/paywall,
    open the login screen in the agent's interactive browser, pause cleanly for the user to sign in
    (never ask for passwords/tokens in chat), then resume in that same session and capture everything.
  - **Ask the user once, specifically, for references only they hold** (multi-angle photos of real people
    or groups, high-res product/location originals, logos, licensed fonts, personal footage).
  - **Lock Style Masters & Character Sheets** for purely creative/stylized worlds so every cut shares one
    cohesive visual DNA.
- **Pick the highest-craft visual modality per shot.** Mix real footage (`shots[].clip`), razor-sharp
  still captures/photos/diagrams animated with smooth focal Ken Burns motion (`shots[].image` +
  `edit.zoom` / `edit.fit`, `$0` gen cost — NEVER run `@i2v` on readable UI text!), and reference-locked
  generative cinema (`multi-edit` → side-by-side QA → `@i2v`/`@r2v` + `end_image`).
- **Direct believable motion and sound.** Before prompting and before selection, read
  [performance and motion checks](references/performance.md), §6 and §9 of `references/prompting.md` and §2
  of `references/qa-rubric.md`. Describe the cause, contact, weight and outcome of the action. Match the brief's
  emotional intensity, cast, camera and audio. For everyday scenes use restrained, individual reactions and
  grounded physical tasks. Keep solo shots solo. Judge intent, movement and sound with direct playback.
- **Match pacing to the brief.** For short campaigns, consider a strong opening in 0–2 s, clear emotional or narrative arc, deliberate
  shot-size choreography (wide → medium → close-up → detail), consistent lighting/color world, purposeful
  pacing (visual change every 1.5–4 s), layered audio (clear narration or deliberate music-only space,
  custom ducked score, tactile SFX, −14 LUFS mastering), and typography that matches the genre and canvas.
- **Right-size pre-production to the request.** Full market/VOC/competitor research for growth campaigns;
  verified workflow/fact storyboard for tutorials, explainers and documentaries; creative treatment and
  visual bible for personal, narrative, artistic, event or commercial films. Never force irrelevant steps.
- **100% live Pareto-driven tiers (never hard-coded models).** Always run `models.py tiers` (or
  connector `get_pareto_models` when headless without a shell) BEFORE proposing models so every tier
  uses today's live Tokentide Pareto frontier (`/v1/models/pareto`, combining Artificial Analysis +
  Arena Elo across `video_i2v`, `image`, `image_edit`, `tts`, and `music` against live Tokentide
  prices, with automatic Arena HF fallback):
  - **Essential:** highest-rated model in the lowest-cost band of the live Pareto frontier.
  - **Pro (Recommended default):** best quality-per-dollar sweet spot in the middle band of the live
    Pareto frontier across video, images, voice, music and SFX.
  - **Max (Flagship `1080p` / `4K`):** highest Pareto Elo overall, **strictly requiring `>= 1080p` / `4K`
    capability for video**, paired with live SOTA video/music/SFX pickers and white-glove creative checkpoints.
  - **🆕 Newly released (pending benchmark):** always mention recent catalog launches (<30 days old, not
    yet on AA/Arena) surfaced by `models.py tiers` as optional picks so users can try brand-new releases
    immediately without waiting for leaderboards.
  Never recite stale model names from memory; specs use aliases (`@i2v`, `@tts`, `@music`, `@sfx`), never hard-coded ids.
- **Honest, lawful craft.** Disclose realistic AI when publishing, confirm consent for real people, prove
  factual claims, never leak secrets/PII in captures (`references/compliance.md`).
- **Interactive Tokentide Cinema Studio UI (`references/studio-ui.md`).** On any local machine with a
  browser (Claude Code, Codex, Grok Build, Antigravity), launch **`scripts/studio.py`** right after `models.py tiers`
  so the user gets a visual, Tokentide-branded HTML Studio guiding them through Brief & Canvas, reference
  drag-and-drop, Essential / Pro / Max tier + live SOTA pickers, and the up-front whole-video
  quote — then stay continuously synced via SSE (`studio.py update` + live file watcher) through every
  production phase and interactive checkpoint, culminating in a Cinema Premiere & Asset Vault that explains
  every produced file, opens the output folder natively, and hands control cleanly back to the coding agent
  UI when the user closes Studio. (Fall back cleanly to chat if headless, away, or user prefers CLI-only.)
- **Never guess the spoken voice dialect/accent from text.** Written conversation tells you the base
  language (`es`, `en`, `pt`, `fr`), rarely the regional dialect (`es-ES` vs `es-MX` vs `es-AR`, `en-US`
  vs `en-GB` vs `en-AU`, `pt-BR` vs `pt-PT`, `fr-FR` vs `fr-CA`) — and the wrong accent ruins every
  generated audio take. Whenever the video includes voice-over (TTS) or spoken on-camera dialogue without
  a user-supplied voice recording, **ALWAYS ask the user to confirm the exact regional dialect/accent**
  in Phase 0 (unless they already stated it), store `voice_locale` in `project.json` and `voiceover.locale`
  in the spec, write the script in that regional lexicon, pass `--locale` to `audio.py tts`, and verify
  accent accuracy with a short 1-sentence audition clip (~100 chars) before synthesizing long narration.
- **Spend deliberately.** Paid steps wait for an approved price (*Spending approval*, next). Respect budget
  caps and batch non-urgent generation late in the UTC day or with `--lane lowtide`.

## Spending approval
Images, video clips, voice-over, music, sound effects, cut-outs, transcription and vision checks cost the
user money. Captures, research, writing, specs, quotes and FFmpeg edits don't. This section decides when paid
steps may start; the phases and reference files only point here.

1. **Quote:** show the itemized total for the whole video from `models.py cost` (`references/models.md` §5).
2. **Approval:** wait for a clear yes in chat, or for **Approve & Start Production** in Studio. A Studio
   timeout, closed tab or error is not an approval: ask in chat instead.
3. **Limit:** the approval covers this plan up to the total you showed. Ask again before going over it, for
   example when the final shot list costs more or a shot needs extra retakes.

**When the user is away,** silence is not an approval, and neither is the project's budget cap (it is only a
ceiling). Spend only if they told you beforehand to go ahead without them **and** named the most they want to
spend:
- **They did both:** use the models or level they chose; if they chose none, Pro when its quote fits that
  amount, else Essential. Tell them the choice and the quoted total in one line. This also covers the plan
  approval in Phase 4 and the creative checkpoints: decide those yourself and list what you decided.
- **They didn't, or nothing fits the amount:** finish the free work (captures, research, treatment or
  storyboard, specs, quote), stop before the first paid step, and leave the plan and its price ready to approve.

## Choose the workflow depth (universal router)

For a supplied prompt and references whose identity, voices or timing must carry across generated shots,
use the dedicated [reference-video workflow](../reference-video/SKILL.md).

| Goal / Request | Canvas default | Pre-production (Phases 1–4) | Production (Phases 5–12) |
|---|---|---|---|
| **Creative / narrative / personal / event / commercial / music / artistic film** | Match destination (`16:9`, `9:16`, or `1:1`; ask if unclear) | Phase 1 **Visual Grounding** (gather any real photos/clips + lock Visual Bible / Style Master) → concise **Creative Treatment & Shot List** → approval gate | 5–11 |
| **Walkthrough / video guide / tutorial / explainer / documentary / data story** | `16:9` (YouTube/web) and/or `9:16` (Shorts/Reels) | Phase 1 **Visual Grounding** (autonomous browser/computer-use capture with login handoff if gated, or crisp diagrams/real references) → **Storyboard & Accuracy Sheet** → approval gate | 5–11 |
| **Product / brand growth campaign ("make it go viral", "grow our channel")** | Platform-matched (`9:16`, `16:9`, or both) | Phase 1 **Visual Grounding** (product/brand kit) + **Full Market Research, VOC, Competitors & Virality Strategy** (`research-methodology.md`) → approval gate | 5–11, then 12 after posting |
| **New video / batch in an existing project** | Project default | Phase 0 (add "keep same models") → confirm/capture any new visual anchors | 5–11 |
| **Research, strategy, or storyboard only** | — | Phase 0 (skip model question) → Phases 1–4 | Deliver documents |
| **Post-publish analytics / iteration** | — | — | 12 → 5–11 |

## Master checklist (copy into your task list and adapt to the chosen workflow)
```
[ ] 0  Setup & Studio UI: doctor --fix · link scripts · init project (--canvas, --type) · models.py tiers → launch interactive Tokentide Studio (`studio.py start` + `studio.py wait --for selection`) OR confirm tier & whole-video quote in chat (Spending approval)
[ ] 1  Visual Grounding: complete Reality Inventory → capture autonomously (browser/computer use, pausing at login if gated) AND/OR gather user references (or use Studio dropzone uploads) AND/OR lock Style Master → inspect every anchor! (`studio.py update --phase 1`)
[ ] 2  Direction / Research: Creative Treatment & Storyboard (OR Full Research & Virality Strategy for marketing campaigns) → approval gate (plan + cost)
[ ] 5  Video specs (briefs/vNN.json — best visual modality per shot)
[ ] 6  Keyframes (subject/identity/style-locked stills, or verified real captures) → inspect side-by-side → select (or push visual picker via Studio checkpoint)
[ ] 7  Video takes (quote → queue → poll for generative shots; skip for crisp real-still/clip shots) → inspect → select
[ ] 8  Audio: voice-over (if used) + word timings + original score & SFX
[ ] 9  Captions / overlays + assembly (focal Ken Burns, fit modes, loudness-normalized mix)
[ ] 10 Final QA (automated checks + frame sheet + visual fidelity & safe-zone gate)
[ ] 11 Packaging & Premiere handoff: package.py → `studio.py complete --spec ... --wait-close` (Premiere player, explained Asset Vault, native folder opener, clean return to agent UI)
[ ] 12 After posting (campaigns/channels): metrics → decisions → next batch
```

## Phase 0 — Setup

For full production use Python 3.8+, FFmpeg and a shell with access to `api.tokentide.app` and
`datasets-server.huggingface.co` for model ratings. Use web search and browser or computer tools when capturing
a site or app. The connector links the scripts at sign-in. Without a shell, use its image, video and music tools
for planning and generation. Local editing and frame inspection require the full plugin.
0. **Live Pareto model proposal** (`references/models.md` §1): **run `models.py tiers` first** (or call
   connector `get_pareto_models` across `video_i2v`, `image`, `image_edit`, `tts`, `music` + `list_models`
   when shell-less) so you read **today's exact live winners** from `P/model_tiers.md` — never quote model
   names from memory! Then, in the user's language, propose **Pro (Recommended)** by default alongside
   **Essential**, **Max (Flagship `>= 1080p` / `4K`)**, and any **🆕 newly released (pending benchmark)**
   models from `P/model_tiers.md`:
   - **"Pro (Recommended)"**: today's live Pareto sweet-spot picks from `model_tiers.md` (video, images,
     voice-over, music and SFX) with their live itemized quote.
   - **"Max (Flagship `>= 1080p` / `4K` studio experience)"**: today's highest Pareto Elo `>= 1080p`/`4K`
     video leader + highest Pareto Elo image, voice, music and SFX models, PLUS live SOTA `1080p`/`4K`
     video and SOTA music/SFX menus with concierge creative & keyframe sign-offs.
   - **"Essential"**: today's best-rated models in the lowest-cost band of the live Pareto frontier.
   - **"I'll choose my own models"** (or try a **🆕 newly launched** unbenchmarked model listed in `model_tiers.md`):
     verify availability with `models.py match` and fill unnamed jobs from live Pareto `--tier pro`.
   For a new batch in an existing project, add "keep the same models as last time". Skip when the request
   is research/strategy only. If the user is away, *Spending approval* says which level to use and whether
   you may spend. (When a video uses mostly real captures/footage with zero or few AI clips, note plainly
   that real visuals cost `$0` to generate and only audio plus any generative shots incur model spend.)
1. **Environment — sign in once, fix everything yourself** (user approves in browser at most once):
   - `python3 SKILL_DIR/scripts/doctor.py --fix`: verifies Python, FFmpeg filters, fonts, key and network,
     and installs a pinned, checksum-verified FFmpeg (libass, freetype, fontconfig, libx264) automatically
     with no admin rights. Re-run `doctor.py --project P` once `P` exists to cache account limits.
    - **`[UPDATE]` line from doctor**: a newer Tokentide plugin is published. Tell the user once, in one short
      line, with the update steps doctor prints, then carry on: finish this video on the installed version and
      never update mid-production. This skill ships inside the plugin, so updating the plugin is the only step
      (there is no separate skill update); after it, a new session picks up the new `SKILL_DIR`, and the next
      `studio.py start` replaces any Studio server an older version left running.
   - **No key linked yet**: call connector tool `link_local_scripts`, then immediately run
     `python3 SKILL_DIR/scripts/auth.py exchange --code <code>` (one use, 5 min). Never ask for or print a key.
   - **No connector tools**: guide the user to connect Tokentide once (Claude desktop: Customize >
     Connectors; Claude Code: `/mcp` → tokentide; Codex: `codex mcp login tokentide`;
     Grok Build terminal: `/mcps`, select tokentide, press `i`; its account tools fail with "Auth required"
     until then) or run
     `python3 SKILL_DIR/scripts/auth.py login` (device flow; resume with `--resume`).
   - **Revoked key (401)**: call `link_local_scripts` again (reconnect connector first if its tools fail)
     and run `auth.py exchange`. Manage with `auth.py status|rotate|logout --revoke`.
   - Key lookup order: `TOKENTIDE_API_KEY`, `TOKENTIDE_API_KEY_FILE`, `~/.config/tokentide/api_key`
     (Windows `%APPDATA%\tokentide\api_key`), `./.tokentide_api_key`. Privacy mode **`all`** (or
     `private_text`) unlocks premium edit, video, cutout and music models (`private` hides them).
     Host: `https://api.tokentide.app/v1`.
   - First time in an environment, `python3 SKILL_DIR/scripts/selftest.py` verifies the full pipeline
     against a local mock API (no key, no cost).
2. **Smart brief & mandatory voice dialect gate** — ask once, in one concise message, ONLY for what isn't
   stated and cannot be discovered yourself: core intent/tone, canvas (`16:9` / `9:16` / `1:1`), target
   length, **spoken language & exact regional dialect/accent** whenever voice-over or spoken dialogue is
   used without a supplied voice recording (e.g. if Spanish: `es-ES` Spain vs `es-MX` Mexico vs `es-AR`
   Argentina vs `es-CO` Colombia vs neutral LatAm; if English: `en-US` vs `en-GB` vs `en-AU`; if Portuguese:
   `pt-BR` vs `pt-PT`; if French: `fr-FR` vs `fr-CA` — **never assume the dialect from text alone**),
   music preference, destination(s), budget cap (default $50), and any **real visual references only the
   user possesses** (from your Reality Inventory in Phase 1). If the user is away, choose sensible defaults
   for the brief and list them; paid steps still follow *Spending approval*.
3. **Project:** `python3 SKILL_DIR/scripts/init_project.py "<Title>" --type <general|campaign|guide|personal|commercial|explainer|story> --canvas <16:9|9:16|1:1> --platforms <...> --budget-usd 50 --languages <lang> [--voice-locale <BCP-47, e.g. es-ES|en-GB>]`
   creates `P = projects/<slug>/` with `assets/{people,captures,product,brand,fonts,references,footage,scenes,music,sfx}/`.
4. **Interactive Tokentide Studio UI (RECOMMENDED on local machines — `references/studio-ui.md`) OR chat quote gate:**
   - **Local interactive path (default when a local browser is available and the user isn't away / CLI-only):**
     1. Run `models.py tiers --project P --videos <n>` so the live Essential / Pro / Max catalog + SOTA menus are cached.
     2. Launch Studio: `python3 SKILL_DIR/scripts/studio.py start --project P --step brief` (opens the Tokentide-branded
        HTML Studio in the user's browser; share the printed `http://127.0.0.1:...` link in chat too).
     3. Wait cleanly for the user's visual configuration, tier/model selection, optional reference uploads (or
        **Agent Auto-Capture** toggle), and whole-video quote approval:
        `python3 SKILL_DIR/scripts/studio.py wait --project P --for selection --timeout 1800`
        The moment the user clicks **Approve & Start Production**, `studio.py` writes their chosen models,
        canvas, platforms, budget cap, `auto_capture`, and `cost_quote.json` to `P/`, transitions the browser
        UI into **Live Production**, and returns structured JSON selections to you! If `"auto_capture": {"enabled": true, ...}`
        is set, immediately take full responsibility in Phase 1 for autonomously capturing every needed retina
        screenshot from the user's local device/browser/app (using `"target"` and `"instructions"` when given,
        and pausing cleanly at login/SSO/2FA screens if gated — never asking the user to upload those screenshots
        manually).
     4. Throughout Phases 1–10, push crisp milestone updates (`studio.py update --project P --phase <N> --phase-status active|done --headline "..." --detail "..."`) and use
        `--checkpoint-json` + `studio.py wait --for checkpoint` for any visual keyframe/take selection or concierge review.
     5. **Automatic fallback to coding agent UI (never block or abort):** if `studio.py start`, `wait`, or `update`
        fails or returns `"fallback_to_agent": true` / `"event": "fallback_to_agent"` (for example, the user closed
        the browser tab on any step, a browser failed to connect, or the HTML hit an error), stop calling `studio.py`,
        immediately resume session control in the coding agent UI, and carry the production on in chat through
        Phase 11. If the quote wasn't approved in Studio yet, get it approved in chat first.
   - **Chat-native / headless / user-away path (`references/models.md`):**
     - **Pro default (unless the user specifies otherwise):** run
       `models.py tiers --project P --videos <n>` then `models.py choose --project P --tier pro` (`--tier default`
       is an exact alias; selects today's live Pareto Pro winners across `@i2v`, `@i2v_audio`, `@r2v`,
       `@keyframe`, `@scene`, `@tts`, `@music` and `@sfx` — never hard-coded).
     - **User's custom models** (§2): `models.py match "<name>" ... --project P` → fill any unnamed jobs
       from live Pareto `--tier pro` → `models.py choose --project P --tier pro <overrides...>`.
     - **Compare levels & flagship Max concierge** (§3–4): present **Essential**, **Pro** (recommended
       default), **Max** (`>= 1080p` / `4K` flagship) and any **🆕 newly released (pending benchmark)** models
       from `P/model_tiers.md` in plain words in the user's language → `models.py choose --project P --tier <level>`.
       **When the user picks Max**, show the live dynamically fetched **SOTA `>= 1080p`/`4K` video** and
       **SOTA music/SFX** tables from `P/model_tiers.md` (led by today's live Pareto Max winners), let
       them pick their preferred video model, resolution (`1080p` vs `4K`), and score engine, and include
       concierge creative checkpoints (Visual Bible / Style Master preview, voice & score mood confirmation,
       and side-by-side keyframe review) before animating clips.
     - **Whole-video quote (§5):** run `models.py cost --project P --videos <n> ...` with the real counts for
       the planned video(s) and show the user the itemized breakdown (video clips, keyframes & scenes,
       voice-over, music if any, SFX, and total: `"Quote: $X"` or `"Estimated total: ~$X"` plus Low Tide
       price if cheaper), crediting Arena for image/video ratings. Then follow *Spending approval*, and
       re-quote in Phase 4 once shot counts and script/music length are final.
   - **Capability notes (`references/models.md` §9):**
     - **Multi-reference compositing:** verify `maxInputImages` (`models.py show <id>`) when combining ≥3 inputs.
     - **Upstream 409 on person-bearing Seedance `-basic` shots:** if a specific shot with real faces
       triggers `409 needs_consent`, tell the user plainly and offer switching those shots to Kling V3/O3
       or Veo 3.1.
     - **Capture/footage-heavy & multi-cue long-form videos:** pass the real count of generative shots and
       score cues (`--shots`, `--takes`, `--clip-seconds`, `--keyframes`, `--scenes`, `--vo-chars`,
       `--music-seconds`, `--music-cues`, `--sfx`, `--sfx-seconds`, `--cutouts`) to `models.py cost` so the
       quote matches the actual video plan!
5. Mention once for commercial/public releases: Tokentide's terms (draft 1 Nov 2026) grant output
   ownership *subject to upstream terms*, and Venice's public terms (Jun 2026) restrict their licence to
   personal, non-commercial use — advise getting written commercial terms before publishing brand content.
   Anonymized models pass media to third-party providers (use Private models for confidential material).

## Phase 1 — Visual Grounding & Reference Gathering (MANDATORY)
**Open `references/visual-grounding.md` now.** Run a **Reality Inventory** of every real or recurring
element in the video, then gather every anchor intelligently:
1. **Autonomous capture first** (websites, live apps, dashboards, docs, desktop apps, terminals, local
   code/data): use your environment's browser subagent, Playwright, Chrome DevTools MCP, Computer Use, or
   programmatic graphic rendering.
   - **Gated / login-protected apps or sites:** open the login screen in the agent's interactive browser →
     **pause and ask the user to log in there** (never request passwords/tokens in chat; never bypass
     auth/CAPTCHAs) → resume in that same authenticated browser session and capture the complete workflow!
   - Capture dense cause-and-effect states at sharp, legible retina dimensions (`1280×720 @ 1.5x` for
     `16:9`; `540×960 @ 2x` for `9:16`), clean of popups, spinners, dev overlays, secrets or PII. Save
     sequential PNGs + `INDEX.md` (with focal `(x, y)` coordinates) in `P/assets/captures/` and inspect
     every capture visually.
2. **Missing-References Pause Gate (MANDATORY when visual references are missing or insufficient):**
   If your Reality Inventory detects that you do **not** have the visual references needed to produce a
   high-quality, visually consistent video faithfully adapted to the user's request — e.g. real people,
   presenters, groups or pets; physical products or packaging; brand logos or custom typography; real
   venues/places/events; inaccessible private apps; or a specific aesthetic/character reference the user
   described — **STOP before Phase 5 and ask the user once, clearly and specifically, for those images**
   (explaining *why* each reference keeps consistency high and what angles/lighting work best: 2–4 sharp,
   well-lit photos per person/product + together shots if multi-person, transparent logos in `P/assets/brand/`,
   licensed fonts in `P/assets/fonts/`, or authentic clips in `P/assets/footage/`). Never silently guess or
   hallucinate missing real-world subjects; only proceed with purely generated visuals (locking a Style Master
   + Character Sheet first) if the user explicitly confirms they have no reference images to provide.
3. **Visual Bible for creative/stylized worlds:** lock 1–2 **Style Master** images + any **Character /
   Asset Sheets** in `P/assets/references/` (plus `STYLE_BIBLE.md`) so every generated shot shares one
   unmistakable aesthetic.

Pass the **Grounding Readiness Gate** (`visual-grounding.md` §9) before Phase 5.

## Phases 2–4 — Direction, Research & Storyboard (right-sized!)
- **Growth / product / brand campaign:** open `references/research-methodology.md` and complete the 4
  templates (`01-product-brand-dossier.md`, `02-audience-voc.md`, `03-competitors-trends.md`,
  `04-virality-strategy.md`; run 1–3 in parallel via subagents when available).
- **Walkthrough / tutorial / explainer / documentary:** write `P/strategy/storyboard.md` mapping every
  beat to its verified capture/visual/fact, focal zoom `(x, y)` coordinates, spoken script (2.3–2.6 w/s),
  text overlays (≤8 words), optional non-UI generative shots, and verified `claims[]`.
- **Film / commercial / personal / narrative / artistic / event video:** write `P/strategy/treatment.md`
  with the emotional/visual arc, shot-by-shot cinematography (shot size, camera move, lighting/palette,
  visual anchor per shot), optional narration or minimal title cards, and musical energy curve.

**Approval gate:** present one concise screen with the creative
direction/storyboard, visual anchor map, script/beat outline, chosen models (from today's live Pareto
`models.py tiers` unless the user picked specific models), and the final itemized quote from
`models.py cost`. Continue once the user approves the plan and its price (*Spending approval*).

## Phase 5 — Video specs (`P/briefs/vNN.json`)
Copy `P/briefs/_example_spec.json` (`references/post-production.md` §1; storycraft & formats:
`references/hooks-formats.md`; cinematography & prompts: `references/prompting.md`).
- Set `canvas` / `aspect_ratio` (`16:9`, `9:16`, or `1:1`). Open strong at 0–2 s; vary shot sizes and
  visual rhythm every 1.5–4 s.
- **Real footage / screen recordings:** `shots[].clip`.
- **Crisp still captures, real photos & custom diagrams (`$0` gen cost, zero distortion):** `shots[].image`
  (or `keyframe.mode: "file"`/`"frame"` with no `video` block) + targeted Ken Burns `edit.zoom` (`push`,
  `pull`, `punch`, `pan-left|right|up|down`, or `{"type":"push","amount":0.22,"x":0.78,"y":0.30}`) +
  `edit.fit` (`"cover"`, `"contain"` with `bg`, or `"blur"` blurred-backdrop framing).
- **Generative cinema shots:** aliases (`@keyframe`, `@scene`, `@i2v`, `@i2v_audio`, `@r2v`, `@tts`);
  `keyframe.fidelity`: `"person"` (auto for `assets/people/`), `"product"` (auto for `assets/product/`),
  `"subject"` (places, pets, objects, characters), or `"none"` (pure backgrounds). Pass multi-shot
  continuity anchors via `video.reference_images`, `video.elements` (`@r2v`), and/or `video.end_image`
  (`video.py` auto-encodes local files within 4.5 MB).
- Record factual claims in `claims[]` with evidence/source and set honest `disclosure`.

## Phase 6 — Keyframes (cheap; lock likeness, subject, props & cross-shot continuity HERE)
1. Product cutouts: `image.py bg-remove --image P/assets/product/<photo> --out P/assets/product/<name>_cutout.png`.
2. Subject-free scenes / Style Masters: `image.py generate --model @scene --prompt "..." --aspect-ratio <canvas> --n 2 --out P/assets/scenes/<name>`.
3. **Two-Wave Keyframe Chaining (`visual-grounding.md` §4, `prompting.md` §5):** generate **Wave 1** hero/establishing
   keyframes first (`image.py keyframes --spec P/briefs/vNN.json`, default 2–3 variants; `multi-edit` takes 2–16
   inputs depending on model `maxInputImages`), lock the winners, then pass **`[original_ref, wave1_winner]`** into
   **Wave 2** reverse angles, close-ups, and follow-up scenes with explicit image-number mapping — preserving
   original facial fidelity (zero generational drift) while locking secondary cast, wardrobe, hero props, seating,
   and room lighting across every cut. (New accounts allow 4 image requests/min — scripts pace automatically.)
4. **Side-by-side & Cross-Cut Continuity Strip QA (`qa-rubric.md` §1 & §1E):** inspect candidates against
   originals AND review all winning keyframes of the same location side-by-side in one strip (lead & secondary
   faces, wardrobe, hero props, 180° seating axis, zero duplicate background people, unified light direction;
   reject overacted faces or ambiguous blank props). Select winners:
   `image.py select --spec P/briefs/vNN.json --shot s1 --k 2`. Fix EVERY visual/continuity flaw here before animating!

## Phase 7 — Video takes (generative shots only; skipped for real still/clip shots)
1. `python3 SKILL_DIR/scripts/video.py run --spec P/briefs/vNN.json --dry-run` → live quote & budget check.
2. `video.py run --spec P/briefs/vNN.json` → queues up to 6 takes (≤8 unfinished jobs/account; rest wait
   as "planned") and polls up to 240 s. Resume safely with `video.py poll --jobs P/logs/vNN_video_jobs.json`,
   also after a stopped command, a network failure or a new key: it never pays for a take twice. A take marked
   `lost` was charged but can't be collected; ask the user before replacing it with `run --force`.
   Add `--lane lowtide` for cheaper non-urgent batches. Daily cutoff ~23:14 UTC until 00:00 UTC (music
   ~23:39 UTC); failed jobs refund automatically.
3. **Inspect AND listen to** every take: run `qa.py frames P/clips/<take>.mp4 --every 0.5`, AND for every
   **native-dialogue take**, verify exact words and timing (use `audio.py transcribe` within the approved
   scope). Run `qa.py motion P/clips/<take>.mp4 --at 1.25,2.4` using real contact and speech times for
   this take. Inspect `motion.json` and the consecutive frames. For all generated takes,
   directly watch & listen to the MP4 (via multimodal video/audio inspection when available) to catch
   identity/prop drift, overacting, robotic/monotone voices, post-line mannequin freezes, or fake off-camera
   laugh tracks before locking (`references/qa-rubric.md` §2). Split large multi-beat body transitions
   (e.g., sitting → standing → embracing) into two separately keyframe-anchored 2–5 s cuts rather than letting
   one long clip morph faces. Record observed action, reference match, sound and cut state with timestamps in
   `P/qa/vNN_review.md`. Keep the cleanest window that preserves the requested timing and complete beats:
   `video.py select --spec P/briefs/vNN.json --shot s1 --take 2` and set `edit.in`/`out`.
4. Problems → decision tree in `references/qa-rubric.md` §4 (`409` on Seedance `-basic` = switch to Kling/Veo).

## Phase 8 — Voice-over, original score & sound design (broadcast craft)
- **Voice-over, dialect fidelity & hybrid live dialogue** (omit or set `voiceover.enabled: false` when pure music + visuals/titles hit harder):
  confirm `voiceover.locale` (BCP-47 dialect such as `es-ES`, `es-MX`, `en-US`, `en-GB` — never assumed from
  text alone) and write the script in that exact regional lexicon before calling
  `audio.py tts --spec P/briefs/vNN.json --locale <BCP-47>` (2.3–3.0 w/s; `audio.py voices`; custom Voice
  IDs where supported; `audio.py` automatically forwards `language_code` when supported and matches
  dialect-encoded voices like Kokoro `af_`/`bf_`/`ef_`/`pf_`). For non-English regional dialects on models
  without an API `language_code` lock (such as ElevenLabs stock voices, where Spanish can drift between
  `es-ES` and LatAm), generate and listen to a **1-sentence dialect audition (~100 chars)** first — or let
  the user provide a regional ElevenLabs custom Voice ID — before generating the full narration. Never pick
  ElevenLabs TTS v4 by default (`elevenlabs-tts-v4-turbo` instead, unless v4 is
  explicitly requested). Never re-run queued TTS for the same take. When blending narration with live
  on-camera dialogue or featured song lyrics, generate short per-beat VO clips, trim silence cleanly, and
  keep VO completely off live dialogue beats; audit per-stem LUFS across native dialogue clips and VO beats
  before mixing (normalize speech stems to a matched target like −15.5 LUFS) and glue consecutive shots in
  the same room with a continuous low room-tone bed (−30 LUFS) instead of stacking canned SFX over real live
  reactions.
- **Never time-stretch speech (`atempo`):** adjust script length, use native speed control, or lengthen
  silent pauses only with `audio.py pace --spec P/briefs/vNN.json --target-wps 2.4`.
- **Word timings:** `audio.py transcribe --spec P/briefs/vNN.json` (defaults to `elevenlabs/scribe-v2`,
  fallback `nvidia/parakeet-tdt-0.6b-v3` on `private` keys; offline `audio.py align`). Snap any speech
  edits to real silence (`audio.py split` / `trim`).
- **Original SOTA music (rights-safe, `references/prompting.md` §9):**
  - **Pro & Max default — Lyria 3 Pro (`lyria-3-pro`, ~3 min max/cue, ~$0.06/cue):** takes no API
    `duration_seconds` or `force_instrumental` parameter (`audio.py music` automatically injects an
    anti-vocal guard and prompt duration cue `+3 s`). Direct tempo (BPM), musical key, a 3–4 instrument
    palette, immediate start, and `"sparse midrange"` when under VO; **verify 0 leaked vocals** with
    `audio.py check-instrumental --spec P/briefs/vNN.json`!
  - **Multi-act / >2.5 min videos & cinematic dynamics:** generate per-act Lyria 3 Pro cues sharing one
    key, BPM and palette, then assemble with `audio.py score --spec P/briefs/vNN.json --cues "c1:s1,c2:s5:+1.5" --silence-hit <turn_shot>`
    (applies Vocal-Pocket EQ, equal-power `qsin` crossfades, seamless short-cue looping, and a
    `silencedetect`-verified dramatic silence hit before the climax/turn). For a single continuous track
    over 3 min (up to 10 min) with native `force_instrumental: true`, use **ElevenLabs Music v2.5**
    (`elevenlabs-music-v2-5`) — and polish with `audio.py score --spec ... --in <raw> [--silence-hit ...]`.
- **Cinematic SFX (`elevenlabs-sound-effects-v2` Pro & Max default, `references/prompting.md` §10):**
  - Design sound in 4 purposeful layers (`sfx[].layer`: `"ambience"` beds spanning `at`→`until` with J/L-cut
    `offset`/`trail_out` and automatic native `loop: true` on ElevenLabs SFX v2; `"accent"` hits timed to
    exact visual impact frames; subtle `"editorial"` UI/data/page foley; `"signature"` hero reveal/turn
    sting). Keep prompts ≤ 450 chars in English (`<source> + <action> + <space> + <texture>, no music, no speech`).
    Use `sonilo-v1-1-sound-effects` if you need a single non-looped bed > 22 s (up to 180 s).
  - Queue with `audio.py sfx --spec P/briefs/vNN.json` (batches ≤ 8, not concurrently with music), then
    run **`audio.py sfx-prep --spec P/briefs/vNN.json`** to calibrate every SFX directly to VO p95 loudness,
    apply ambient Vocal-Pocket EQ + seamless crossfade looping + anti-click micro-fades + silence-hit guard,
    and verify 0 errors!
  - (Music & SFX require privacy mode `all` or `private_text`.) Voice cloning isn't offered through Tokentide.

## Phase 9 — Captions, overlays & assembly
1. `captions.py --spec P/briefs/vNN.json` → ASS + `.srt` auto-scaled to `16:9`, `9:16` or `1:1` (uses
   `P/assets/fonts/` first, then bundled SIL OFL fonts; set `captions.enabled: false` for clean cinema
   while keeping title/label `overlays[]` and `.srt`). Keep typography minimalist and destination-native
   (avoid clunky bordered SaaS boxes, loud speaker-badge pills, or cheesy fake HUD icons over human scenes;
   when color emojis are required, composite transparent RGBA PNG overlays since libass strips emoji).
2. `assemble.py --spec P/briefs/vNN.json --draft` to review pacing, then `assemble.py --spec P/briefs/vNN.json`
   → `P/renders/vNN_master.mp4` (H.264 High, 30 fps, −14 LUFS linear loudnorm or fixed gain + true-peak
   limiter), `_nomusic.mp4`, cover (+ 3:4 grid crop for `9:16`). Apply one consistent color/contrast grade
   per location across cuts so generative shots and real footage match like one camera sensor.

## Phase 10 — Final QA (mandatory gate)
1. `qa.py check P/renders/vNN_master.mp4 --spec P/briefs/vNN.json` — zero FAIL allowed. Open the strips listed in
   `P/qa/vNN_master_motion/motion.json`. Check every cut, dissolve, flash and apparent freeze against the intended
   action. Play the entire master with sound and compare the first, middle and last appearances to the originals.
2. `qa.py frames P/renders/vNN_master.mp4 --every 1` and `qa.py safezone P/renders/vNN_master.mp4 --spec P/briefs/vNN.json --t 1` —
   **open and inspect visually**: compelling opening at 0.3 s, real subjects match references, UI/text is
   razor-sharp, visual craft and lighting stay coherent, zero text/faces trapped in red/orange UI margins,
   zero PII/secrets leaked, honest disclosure present.
3. Optional second opinion: `qa.py vision --mode <auto|people|product|app|general> --images <frames> --reference <refs>`.
   Iterate until it passes `references/qa-rubric.md` §3.

## Phase 11 — Packaging, Premiere & Studio Handoff
Populate `packaging` for the target destinations (`youtube`, `youtube-shorts`, `tiktok`, `instagram`, `x`,
`linkedin`, or `general`/`personal`/`web` for direct delivery — `references/platforms.md`), then run
`package.py --spec P/briefs/vNN.json`.
- **When Tokentide Studio is running (`references/studio-ui.md` §4):** run
  `python3 SKILL_DIR/scripts/studio.py complete --project P --spec P/briefs/vNN.json --summary "<concise summary>" --wait-close`.
  Studio immediately shifts into the **Cinema Premiere & Asset Vault** — letting the user watch the master
  video, inspect plain-English explanations of every produced asset and folder, click **Open Project Folder**
  (opens Finder/Explorer natively), and click **Close Studio & Return to Agent**. When `studio.py complete`
  exits, Studio has cleanly saved an offline `P/studio_premiere.html` copy, shut down its localhost server,
  and returned structured final results so you deliver your concise closing summary in the coding agent UI.
- **Headless / chat-only:** run `studio.py export --project P` (optional portable `P/studio_premiere.html`)
  and deliver directly in chat: master video(s), `_nomusic` if applicable, cover/thumbnail, `.srt` subtitles,
  platform/delivery files, and exact spend (`budget.py --project P`).

## Phase 12 — Learn and iterate (for channels & campaigns)
After 48–72 h: update `P/logs/performance.csv` from analytics, run `metrics.py analyze`, refine hooks and
plan the next batch (`references/growth-loop.md`), re-ask the model question (`models.py tiers`), and
offer a 🆕 model test take.

## Project layout
```
projects/<slug>/
  project.json          type, canvas, budget cap, platforms, languages, chosen models (@aliases)
  models.json           live catalog cache        arena.json          Arena ratings (CC BY 4.0)
  model_tiers.md        Essential / Pro / Max     cost_quote.json     total quoted to the user
  research/  strategy/  treatment.md / storyboard.md OR full dossier/VOC/competitors/virality strategy
  briefs/vNN.json       one spec per video (source of truth for every script)
  assets/{people,captures,product,brand,fonts,references,footage,scenes,music,sfx}/
  keyframes/ clips/ audio/ captions/ renders/ qa/ post/
  logs/ledger.jsonl     every API call + spend    logs/vNN_video_jobs.json   queue ids
  studio/state.json     live Studio UI bridge     studio_premiere.html       offline Premiere & Asset Vault
```
Every generated file gets a `.json` sidecar with model, prompt and request id (provenance).

## When things go wrong
| Symptom | Do |
|---|---|
| "No Tokentide key is linked" | `link_local_scripts` → `auth.py exchange --code <code>` (phase 0); without connector, `auth.py login` |
| 401 invalid_api_key | key/connection revoked: link again (reconnect connector first if its tools fail) |
| ffmpeg missing / filter missing | `doctor.py --fix` |
| 403 model_not_allowed | privacy mode too strict → user sets mode `all` (or `private_text`) on the connection's key |
| Resource behind login / 2FA / paywall | Open login page in the agent's browser, pause for user to sign in, resume capture in that same session |
| Identity / subject drifts | Ground from multi-angle references in `multi-edit` (`fidelity: "person"`/`"subject"`), chain winning prior keyframes for person+prop continuity, QA side-by-side, animate with Kling/Veo/`@r2v` + `end_image` |
| Unintended overacting or synthetic texture | Match the original’s expression, skin, lighting and style. Describe a specific action and a restrained reaction when appropriate. Keep every requested beat when trimming. |
| Robotic dialogue, frozen face or invented sound | Direct the breath, task and eyeline through the line ending. Match the voice and acoustics to the sample. Keep the requested cast and framing. Inspect the audio and mouth closures at actual speed. |
| UI or readable text warps | Never pass readable UI/text to `@i2v`; use real captures (`shots[].image` + focal `edit.zoom` / `edit.fit`) |
| 409 needs_consent (Seedance) | Seedance `-basic` rejects people: switch video model to Kling or Veo |
| 400 on a parameter | Error names parameter & case-sensitive accepted values (`models.py show <id>`); fix spec |
| 429 spend velocity / running limit | Not a daily limit: scripts wait & retry automatically (large jobs start ~1/min) |
| 402 insufficient_balance / spend cap | Tell user: top up or raise cap; offer Essential / `--lane lowtide` / real-still shots |
| 503 epoch_rollover / queue closed | Daily reset: queue after 00:00 UTC (quotes still work) |
| 422 content violation | Remove third-party brand names or celebrity references; describe neutrally |
| Captions off-sync | Re-run `audio.py transcribe` (or `align`), then `captions.py` + `assemble.py` |

## Reference map
| File | Open when |
|---|---|
| `references/studio-ui.md` | **phase 0 & 11 (local interactive runs)** — Tokentide Cinema Studio HTML artifact, continuous SSE bridge, checkpoints, native folder opener & clean return to coding agent |
| `references/visual-grounding.md` | **phase 1 (ALWAYS)** — Reality Inventory, autonomous browser/computer-use capture + login handoff, multi-angle references, Visual Bible & hybrid directing |
| `references/models.md` | phase 0: first question, user's models, Essential/Pro/Max levels, total price, capability overrides |
| `references/prompting.md` | cinematography, keyframe grounding (`fidelity`), motion prompts, consistency & voice scripts (phases 5–7) |
| `references/post-production.md` | spec fields, still-image focal Ken Burns & pan, fit modes, transitions, captions, audio & export (phases 5, 9) |
| `references/qa-rubric.md` | visual look-and-select rubrics (identity, UI sharpness, subject accuracy, cinematic craft) & final gate (phases 6, 7, 10) |
| `references/hooks-formats.md` | universal directing, hooks, visual pacing & format beat sheets across genres (phases 2–5) |
| `references/platforms.md` | YouTube (long-form & Shorts), TikTok, Instagram Reels, X, LinkedIn & direct delivery specs (phases 4, 11) |
| `references/research-methodology.md` | phases 1–4 for product/brand marketing & viral growth campaigns |
| `references/compliance.md` | AI labels, EU AI Act, consent/likeness, claims, music rights, Tokentide/Venice terms |
| `references/growth-loop.md` | posting cadence, A/B testing, metrics & iteration (phase 12) |
| `references/tokentide-api.md` | hosts, privacy modes, limits, lanes, errors, jobs, payload caps, raw API calls |
