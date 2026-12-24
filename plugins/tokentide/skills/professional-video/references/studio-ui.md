# Tokentide Cinema Studio — Interactive HTML UI & Live Bridge

When running on a local machine with a shell (Claude Code, Codex, Grok Build, Antigravity, etc.), the skill ships a
Tokentide-branded, zero-dependency interactive Studio UI (`templates/studio.html`) driven by
`scripts/studio.py` (stdlib-only Python `127.0.0.1` HTTP + Server-Sent Events bridge).

Use it by default for every interactive local production so the user gets a visual, intuitive studio
experience instead of reading dense markdown tables in the terminal — while staying continuously synced
with your agent loop until the user closes Studio and hands control back to the coding agent UI.

## Contents
1. End-to-end communication loop
2. Launching Studio (Phase 0 — Guided Setup, Tiers & Live Quote)
3. Continuous updates & interactive checkpoints (Phases 1–10)
4. Grand Premiere, Asset Vault, Folder Opener & Clean Handoff (Phase 11)
5. When to skip or fall back to chat
6. Security & privacy guarantees

## 1. End-to-end communication loop

```
Agent (SKILL.md)                            Browser (Tokentide Cinema Studio)
────────────────                            ─────────────────────────────────
1. doctor --fix · init_project · models tiers
2. studio.py start --project P --step brief ──► Opens http://127.0.0.1:<port>/?t=<tok>
3. studio.py wait --project P --for selection   User configures Act 01 Brief & Drops Refs
                                                User compares Act 02 Essential/Pro/Max (+ SOTA)
                                                User reviews Act 03 Live Quote & clicks Approve
       ◄── JSON {selections, models, quote} ─── POST /studio/select (updates project.json)
                                                UI morphs smoothly → Act 04 Live Production
4. Phases 1–10: studio.py update --phase N  ──► SSE pushes live progress, shots, keyframes,
   (+ automatic filesystem & ledger watcher)    video takes, audio stems & live tide savings
   (Optional) --checkpoint-json + wait          User picks keyframes / approves → resumes agent
5. Phase 11: studio.py complete --wait-close ──► SSE morphs UI → Act 05 Cinema Premiere & Vault
                                                User watches master, inspects every explained
                                                asset, clicks "Open Project Folder" (Finder/Exp),
                                                then clicks "Close Studio & Return to Agent"
       ◄── JSON {closed, folder_opened, ...} ── POST /studio/close (exports offline HTML & stops)
6. Agent delivers crisp final wrap-up in chat
```

## 2. Launching Studio (Phase 0)

Run these once you have `P` and the live tier catalog (`P/model_tiers.json`):

```bash
python3 SKILL_DIR/scripts/init_project.py "<Title>" --type <type> --canvas <16:9|9:16|1:1> --platforms <...> --budget-usd 50 --languages <lang>
python3 SKILL_DIR/scripts/models.py tiers --project P --videos <n>
python3 SKILL_DIR/scripts/studio.py start --project P --step brief
```

1. `studio.py start` launches the detached localhost server, opens the user's default browser automatically,
   and prints JSON with `"url"`. Always share that clickable `"url"` in a short message to the user in case
   their OS blocked auto-open or they want to view it side-by-side.
2. Immediately wait for the user's approved selections and up-front quote confirmation:

```bash
python3 SKILL_DIR/scripts/studio.py wait --project P --for selection --timeout 1800
```

- While waiting, the user can:
  - Choose to skip the guided UI via the prominent first-page plain-language notice (closing the browser window
    or clicking **Close & Return to Agent**, which immediately returns `fallback_to_agent: true` with
    `reason: "plain_language_handoff"` so the agent continues directly in chat).
  - Adjust canvas (`16:9` / `9:16` / `1:1`), genre, target platforms, shot blueprint presets, voice/music/caption
    toggles, live **Estimated Final Video Duration** (with one-click score length matching), budget cap, and
    Standard vs Low Tide lane — with contextual hover `?` help tooltips across all five stages explaining every
    setting and Low Tide's best-effort trade-offs (queue priority, closure at 90% capacity / 2 min pre-reset,
    account caps, model exclusions, and automatic fallback to Standard rates).
  - Enable **Let my agent capture screenshots automatically** (`auto_capture: {enabled, target, instructions}`)
    to delegate all live app/website screenshot collection to the coding agent on the local device — with optional
    URL/app target and screen flow notes (auto-enabled when picking the **App / Screen Guide** preset, and freely
    combinable with uploaded logos/photos).
  - Drag-and-drop visual grounding references straight into `P/assets/{people,product,brand,captures,references,footage}/`.
  - Compare **Essential**, **Pro (Recommended)**, and **Max (Flagship 1080p/4K)** side by side, and customize
    live SOTA `1080p`/`4K` video, music, SFX, image, and voice engines with instant real-time re-quoting.
  - Review the itemized whole-video quote + Tokentide Tide savings and click **Approve Quote & Start Production**.
- The moment they click Approve, `studio.py` automatically writes their chosen `@model` aliases, resolution,
  canvas, platforms, budget cap, and `cost_quote.json` into `P/`, switches the browser UI to **Act 04 · Live
  Production**, and unblocks `studio.py wait` with the structured JSON selections!
- Check the returned `"event"`:
  - `"selection_submitted"`: proceed directly into Phase 1 using the returned `"selections"` (respecting
    `"creative_notes"`, `"uploaded_references"`, and `"auto_capture"`!).
    - **When `"auto_capture.enabled": true`**: immediately run autonomous screenshot collection in Phase 1
      (`references/visual-grounding.md`) on the user's local device using your browser subagent, Playwright,
      Chrome DevTools MCP, or Computer Use against `auto_capture.target` (or the app described in the brief)
      covering `auto_capture.instructions`, pausing cleanly at login/2FA screens if gated, saving sequential
      retina PNGs + `INDEX.md` into `P/assets/captures/`, and visually inspecting every capture before Phase 5.
      Do **not** ask the user to manually upload screenshots they just asked you to capture!
  - `"fallback_to_agent"` (or `"fallback_to_agent": true`, e.g., user closed the browser tab, a UI error occurred,
    no browser connected within `--connect-timeout`, or the local server exited): **immediately take back session
    control in the coding agent UI**, tell the user briefly you're continuing right in chat, and carry on with
    the remaining workflow (Phases 0–11) there instead of aborting the video. If the quote wasn't approved
    in Studio yet, get it approved in chat before any paid step (*Spending approval* in `SKILL.md`).

## 3. Continuous updates & interactive checkpoints (Phases 1–10)

Keep the user informed in real time at each phase boundary:

```bash
python3 SKILL_DIR/scripts/studio.py update --project P \
  --phase 6 --phase-status active --progress 35 \
  --headline "Generating reference-locked hero keyframes" \
  --detail "Rendering 3 variants per shot with multi-edit..."
```

- `studio.py`'s background file watcher ALSO automatically detects new files in `assets/`, `briefs/`,
  `keyframes/`, `clips/`, `audio/`, `captions/`, `renders/`, `qa/`, `post/`, `logs/*_jobs.json`, and
  `logs/ledger.jsonl` and streams them live to the browser via Server-Sent Events (SSE).
- Check `"fallback_to_agent"` / `"close_requested"` in the JSON returned by `studio.py update` (or `studio.py status --project P --json`).
  If `"fallback_to_agent": true` or `"close_requested": true`, stop calling `studio.py` and continue the rest
  of the video production seamlessly in the coding agent UI until final delivery!
- **Interactive checkpoints (e.g., Max Concierge keyframe picks or Phase 4 plan/re-quote sign-off):**

```bash
python3 SKILL_DIR/scripts/studio.py update --project P --phase 6 --phase-status needs_input \
  --checkpoint-json '{"type":"keyframe_select","title":"Pick your hero keyframes","prompt":"Select the sharpest variant for each shot before animating 1080p clips.","shots":["s1","s2"]}'
python3 SKILL_DIR/scripts/studio.py wait --project P --for checkpoint --timeout 1800
```

Supported checkpoint types: `"keyframe_select"` (clickable image variants per shot), `"take_select"` (hover-play
video takes per shot), `"plan_approval"`, or `"review"`. The user's `"picks"` (`{"s1": 2, ...}`), `"approved"`
boolean, and `"note"` return immediately as JSON when they click **Confirm & Resume Agent**.

## 4. Grand Premiere, Asset Vault, Folder Opener & Clean Handoff (Phase 11)

Right after `package.py --spec P/briefs/vNN.json` succeeds, transition Studio to the grand finale and wait
for the user to watch, explore their folder, and return cleanly to your coding agent UI:

```bash
python3 SKILL_DIR/scripts/studio.py complete --project P \
  --spec P/briefs/v01.json \
  --summary "16:9 broadcast master ready with −14 LUFS mix, SRT subtitles, cover thumbnail, and YouTube upload kit." \
  --wait-close
```

- What the user experiences in **Act 05 · Premiere & Vault**:
  1. **Cinema Screening Room**: streams `renders/vNN_master.mp4` with instant Range scrubbing, plus 1-click
     switchers for No-Music Cut, Cover / Thumbnail, 3:4 Grid Crop, QA Frame Sheet, and Safe-Zone Check, alongside
     their exact Tokentide Spend & Tide Savings receipt.
  2. **Interactive Asset Vault**: explains in plain human language what every produced asset and every project
     folder is (`renders/`, `post/`, `captions/`, `audio/`, `clips/`, `keyframes/`, `assets/`, `qa/`, `strategy/`,
     `briefs/`, `logs/`), with inline cinema previews (video, image, audio, Markdown upload kits with 1-click Copy,
     SRT subtitles, JSON specs) and per-file **Reveal** buttons.
  3. **Open Project Folder**: opens `P/` natively in Finder (macOS), File Explorer (Windows), or the Linux file manager.
  4. **Close Studio & Return to Agent**: saves a permanent offline copy (`P/studio_premiere.html`) so the user
     can reopen the Premiere Vault anytime later, cleanly shuts down the localhost server, and returns structured
     handoff JSON (`folder_opened`, `master_videos`, `assets_count`, `total_spent_usd`, `tide_saved_usd`) so you
     immediately present a crisp closing summary in the coding agent UI!
- **Automatic handoff & failure resilience (NEVER get stuck):**
  - If the user closes the Studio browser tab on **any** step (Brief, Tier, Quote, Production, or Premiere),
    a 6-second reload-safe timer detects the closed tab, shuts down the local server cleanly, and immediately
    unblocks `studio.py wait` with `{"event": "fallback_to_agent", "fallback_to_agent": true, "reason": "tab_closed"}`.
  - If a frontend JS error occurs, `studio.html` automatically reports `/studio/client-error`, shuts down the
    server, and returns `{"event": "fallback_to_agent", "reason": "ui_error"}`.
  - If the browser never opens/connects within `--connect-timeout` (default 90 s) or the local server stops
    unexpectedly, `studio.py wait` exits cleanly with `{"event": "fallback_to_agent", "reason": "browser_not_connected" | "server_unavailable"}`.
  - Whenever ANY `studio.py` command returns `"fallback_to_agent": true` or fails to start, simply take back
    session control in the coding agent UI and carry the production on in chat until Phase 11 delivery (with
    the quote approved in chat first, if it wasn't in Studio).

## 5. When to skip or fall back to chat

- **User away / autonomous run** ("make it while I'm away"), **explicit CLI-only preference** ("skip the browser UI"),
  **research/strategy-only requests**, or **headless / no-shell environments** (claude.ai, ChatGPT without local
  browser): use the standard chat-native flow in `SKILL.md` and `references/models.md`. For the user-away case,
  *Spending approval* in `SKILL.md` says whether you may spend.
- Even in headless sandboxes where a local browser can't open automatically, you can still run
  `studio.py export --project P` at Phase 11 to generate the standalone offline `P/studio_premiere.html` guide!

## 6. Security & privacy guarantees

- Binds strictly to `127.0.0.1` (never `0.0.0.0`) with `Host` header validation (`127.0.0.1` / `localhost`).
- Every mutating endpoint (`POST /studio/*`) and file stream requires a per-session 32-char random token
  (`X-Studio-Token` / `?t=`).
- All file serving (`/studio/file`) and native folder opens (`/studio/open-folder`) enforce strict canonical path
  containment inside `P.resolve()` and explicitly block dotfiles and secret filenames (`.env*`, `*api_key*`,
  `studio/server.json`).
- Zero external CDN dependencies, zero telemetry, zero API keys ever sent to the browser.
