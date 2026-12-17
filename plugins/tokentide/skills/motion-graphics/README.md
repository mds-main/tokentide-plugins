# Motion Graphics Studio Skill (Tokentide + Remotion)

Agency-grade hybrid motion graphics skill for turning flat UI mockups, slides, diagrams, and campaign briefs into 60 fps broadcast motion graphics using **Remotion** and the **Tokentide API**.

## What it does

- **Deterministic 60 fps UI geometry (Remotion):** pixel-sharp 3D tilted scrolling social walls, multi-device ecosystems, animated dotted Bezier signal beams, glowing persona clusters, and diagonal reveal wipes — with zero AI text distortion.
- **Tokentide Hybrid Quality Engine:**
  - **All images (`muse-image-2` & `muse-image-2-edit`):** clean-plate text/UI removal, sharp 2K portrait restoration, multi-reference compositing (up to 10 refs), and cohesive editorial card stills, plus `bria-bg-remover` and `upscaler`.
  - **All videos (`kling-v4-5-preview-image-to-video` & `kling-v4-5-preview-text-to-video`):** real moving *Living Screens™* inside every UI card and device, living portraits awakened when signal pulses arrive, and native `start == end` seamless 1080p looping volumetric backdrops (up to 45 s).
  - **Frame-exact motion sound design (`lyria-3-pro` & `elevenlabs-sound-effects-v2`):** rights-safe instrumental score plus tactile UI/signal SFX locked to exact animation frames.
- **Agency Delivery Pack:** exports `master_clean_no_text.mp4` (for editable copy in Premiere/AE/CapCut), `master_preview_with_text.mp4`, optional transparent `overlay_alpha.webm`, separated `audio_stems/`, and `props.json` for $0 multi-language renders.

## Requirements

- Python 3.8+
- Node.js 20+ and `npm`
- Google Chrome or Chromium (Remotion headless rendering)
- FFmpeg (auto-installed by `scripts/doctor.py --fix`)
- Tokentide API key linked once through the Tokentide connector (`auth.py`, privacy mode `all` or `private_text`)
