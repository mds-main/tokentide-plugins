# QA rubric and regenerate rules

QA runs at **four gates**: (0) visual anchors & captures before spec writing, (1) keyframes (cheap — fix
identity, subject, UI or aesthetic flaws here), (2) generated video takes (before editing), and (3) final
rendered master (before delivery). Visual inspection is always decisive: open contact sheets and
safe-zone frames side by side with the real references. `qa.py vision --mode <auto|general|people|product|app>`
provides a structured second opinion for batch runs.

## 1. Anchor & keyframe rubric (score 0–5; inspect side-by-side against references)

### 1A. Universal craft & subject fidelity (`qa.py vision --mode general` — applies to EVERY video)
| Criterion | 5 means | Reject if |
|---|---|---|
| Subject / style fidelity | faithfully matches reference photos, Style Master, or Character Sheet | < 4 |
| Visual craft & realism | intentional framing, coherent light direction & color palette, zero cheap "AI sheen" | < 4 |
| Anatomy & geometry | natural hands, faces, architecture, perspective and proportions | < 4 (people) / < 3 (background) |
| Artifacts & stray text | zero melting, duplicates, warped edges, floating objects or invented text | < 4 |
| Composition & safe area | clear focal hierarchy, room for titles/captions, nothing clipped | < 3 |

### 1B. Additional checks for identifiable real beings (`qa.py vision --mode people`)
- **Facial / subject likeness (≥4 required):** unmistakable match to each reference photo (eyes, nose,
  jawline, hair, age, skin tone, or pet markings).
- **Human naturalism & emotional restraint (≥4 required — zero AI slop):** relaxed everyday micro-expressions,
  restrained "holding it back" emotion (dry natural cheeks, zero thick glossy tear streaks or swollen red
  crying faces — remember `@i2v` amplifies frame-1 intensity!), and natural asymmetric spacing; reject
  cartoon pouts, wide-open stock-photo screaming laughs, scrunched-nose caricatures, dramatic ceiling gazes,
  or sardine-packed collage framing BEFORE animating!
- **Group proportions & rapport (≥4):** relative height, build, 180° seating continuity, and natural posture
  match real photos.
- **Unmistakable props (≥4):** every handheld or featured prop reads instantaneously at mobile cut speed
  (0.6–2 s) without misreading (e.g., no plain blank white cylinders/jars that look like a glass of milk).
- **Naturalism:** realistic skin texture and eye-line; zero plastic airbrushing.

### 1C. Additional checks for readable interfaces, documents & data (`qa.py vision --mode app`)
- **Pixel-accurate UI/text fidelity (5/5 required):** zero AI-warped buttons, labels, code or numbers.
- **Mobile legibility (≥4):** focal controls and numbers remain readable at 50% scale (or paired with a
  tight zoomed crop).
- **Clean viewport & zero privacy leaks (5/5 required):** zero loading spinners, cookie popups, dev
  toolbars, real personal emails, API keys, tokens or private records.
- **Flow continuity (≥4):** consecutive captures progress logically without missing steps.

### 1D. Additional checks for physical products & brands (`qa.py vision --mode product`)
- **Shape, proportions, materials & color match (≥4):** indistinguishable from the real product photos.
- **Label & logo accuracy (≥4):** exact text/logo placement (or composite the real logo cleanly in post).

### 1E. Cross-Cut Continuity Strip Audit (MANDATORY before Phase 7 video spend!)
After selecting per-shot winners, visually compare **all selected keyframes belonging to the same location or
arc side-by-side** and verify all 5 continuity locks:
1. **Lead & supporting cast likeness:** every recurring person (including background/secondary friends) keeps
   the same face, hair, beard/glasses, and approximate age across every cut.
2. **Wardrobe & accessories:** zero spontaneous sweater, shirt, hat, jewelry, or earbud swaps within a scene.
3. **Hero prop identity:** every recurring object (cup, gift, device, vehicle, tool) keeps identical color,
   pattern, material, scale, and handle/silhouette across every shot where it appears.
4. **180° seating axis & zero background clones:** characters stay on their consistent left/right sides with
   zero accidental duplicate copies of the same person peeking in the background.
5. **Unified lighting & set landmarks:** same light direction, color temperature (e.g. cold night vs. warm
   tungsten), and recognizable room landmarks across consecutive shots.

Pass → `image.py select` and proceed to Phase 7. Fail → fix the drifting keyframe via Two-Wave `multi-edit`
chaining (`[original_ref, wave1_winner]`) BEFORE spending on video animation! After two failed rounds, change
strategy (different edit model, better reference photo, simpler scene, or real photo/footage).

## 2. Generated clip rubric (`qa.py frames clip.mp4 --every 0.5` + mandatory watch-and-listen gate)
Same criteria per frame, plus:
| Criterion | Reject if |
|---|---|
| Temporal & identity stability | face/character drifts, product/architecture morphs, flicker or popping |
| Human naturalism (**Cynical Viewer Test**) | overacted faces, cartoon pouts, wide-open stock laughs, theatrical gestures, or anything a skeptical viewer scrolling a feed would spot as "AI slop" in 1 second |
| Living motion & post-line behavior | stiff talking-head puppet jaw, blank staring eyes, or **post-line mannequin freeze** once the character finishes speaking |
| Vocal humanity & room acoustics *(dialogue clips)* | robotic/monotone TTS-like cadence, choppy slow syllables, wrong regional accent, dry studio tone mismatched to the room, or a **hallucinated disembodied canned laugh track** |
| Motion matches direction | awkward gesture, wrong camera move, or unnatural speed |
| Physics & naturalism | impossible hair/liquid/hand/cloth motion or stiff uncanny animation |
| Usable clean window | fewer than ~1.8–2 clean seconds to cut from |

**Mandatory Watch-and-Listen Gate (NEVER skip for human-acting or native-dialogue takes!):**
Still contact sheets (`qa.py frames`) and ASR word transcripts (`audio.py transcribe`) alone are **NOT
sufficient**: a dialogue clip can score 100% verbatim in ASR and look fine in 6 stills while sounding
robotic, freezing like a mannequin after its line, or injecting a fake laugh track.
1. Run `audio.py transcribe` on every native-dialogue take to verify exact spoken words, accent fidelity, and
   exact millisecond word timestamps (for synced dialogue subtitles).
2. **Directly watch AND listen to the candidate MP4(s)** (using multimodal video/audio reading on the clip
   file when your environment supports it) before locking any winner. Compare all takes on vocal warmth,
   conversational pace, matching room acoustics across cuts of the same scene, natural breathing/blinking,
   and authentic in-frame listener reactions.
3. Pick the take with the cleanest, most human 1.8–4.5 s window (`video.py select --shot sN --take K`) and
   trim `edit.in/out` tightly to cut off opening settle and any late drift.

## 3. Final render checks (mandatory gate before delivery)
1. `qa.py check renders/<vid>_master.mp4 --spec briefs/<vid>.json` → **zero FAIL**: exact target canvas
   (`1920×1080`, `1080×1920`, or `1080×1080`), 30 fps, H.264/yuv420p, audio present, duration near target,
   zero black frames at 0 s, loudness within ±2 LU of target (−14 LUFS), true peak ≤ −1 dBTP. Check any
   frozen-frame warnings (ensure still shots have subtle smooth Ken Burns motion!).
2. `qa.py frames renders/<vid>_master.mp4 --every 1` → watch the entire story across the contact sheet:
   compelling frame 1 at 0.3 s, real subjects unmistakable, readable screens razor-sharp, coherent palette
   and pacing across cuts, captions synced to speech (when enabled), zero PII/watermark leaks.
3. `qa.py safezone renders/<vid>_master.mp4 --spec briefs/<vid>.json --t 1.0` (plus a captioned frame and
   ending frame) → zero text, faces or logos trapped inside red/orange UI margins.
4. Audio check: clear VO above ducked music (or balanced standalone score), zero `atempo` stutters, clean
   cuts, smooth fade-out.
5. Compliance check: realistic AI disclosed when publishing, consent confirmed for real people, factual
   claims documented in `claims[]`.

## 4. Regenerate decision tree
```
problem in reference / capture? ── yes ─▶ re-capture cleanly (fix zoom/crop/chrome) or request clearer photo
        │ no
problem in keyframe? ── yes ─▶ fix keyframe first (cheapest: refine prompt, add reference angle, switch edit model)
        │ no
overacted faces / exaggerated tears / ─▶ tone down frame-1 intensity in keyframe edit FIRST (dry cheeks, no shiny
"AI slop" look                           tear streaks; @i2v amplifies frame 1), then direct restrained "holding it
                                         back" micro-expressions + anti-overacting negative prompt (prompting.md §6);
                                         trim to cleanest 1.8–4.5 s window
robotic dialogue / mannequin freeze / ─▶ NEVER blindly re-roll a tight solo close-up! Widen to candid medium /
canned laugh track                       two-shot with live in-frame listeners, add a grounded physical beat,
                                         direct warm conversational regional cadence (never "flat/monotone"),
                                         and watch+listen to 2–4 takes directly before selecting (prompting.md §9)
ambiguous prop misreads at fast cut ──▶ swap generic blank white object for distinct color/silhouette/handle
                                        with zero text; chain winning prior keyframe into multi-edit for continuity
identity / subject / prop drifts ───▶ chain [original_ref, wave1_winner] in Two-Wave multi-edit (explicit image
across cuts                           numbers + canonical prop descriptor + zero background clones); pass §1E
                                      Continuity Strip Audit; split big body transitions into two 2–5 s anchored
                                      cuts and use @r2v (elements/reference_images) + end_image + per-location grade
UI / readable text warps ─▶ STOP using @i2v on UI/text! Use shots[].image + targeted focal edit.zoom / edit.fit
product / object morphs ─▶ shorten to 4–5 s, slower/locked camera, single action, hands off label ─▶ Alt premium model
wrong motion ─▶ rewrite motion prompt with timed beats (0–2s / 2–4s); add end_image for landing pose
422 content violation ─▶ remove third-party brands or celebrity references; describe neutrally
409 needs_consent (Seedance -basic) ─▶ tell the user and offer switching those person-bearing shots to Kling V3/O3 or Veo 3.1
2 failed takes with same approach ─▶ change strategy, never blindly re-roll
```

## 5. Cost guardrails
- Quote first (`video.py run --dry-run`); aborts above `budget_usd` or project cap.
- Real captures, authentic photos and crisp custom graphics animated with `assemble.py` cost **$0** in
  visual generation — invest budget where generative cinema genuinely adds magic!
- Spend per generative shot ≤ 3× its quoted price; beyond that, change strategy or ask the user.
- Batch non-urgent work late in the UTC day or with `--lane lowtide`; always finish polling retrieved jobs.
- `budget.py --project P` reports exact spend vs. cap.
