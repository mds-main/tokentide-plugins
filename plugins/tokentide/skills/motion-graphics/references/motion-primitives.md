# Studio Motion Primitives & Craft Standards

Every scene in **Motion Graphics Studio** combines deterministic Remotion 60 fps geometry with Tokentide-generated media plates so the final output matches €5k agency After Effects craft.

## 1. Visual Craft Rules (No "PowerPoint with React")
- **60 fps always** (`fps = 60`): smooth sub-pixel CSS 3D perspective scrolling and Bezier signal travel look noticeably silkier at 60 fps than 30 fps.
- **Physical spring easing, never linear pops:** use `spring({ frame, fps, config: { damping: 18, stiffness: 120, mass: 0.9 } })` for hero card entrances and node ignitions; use smooth `Easing.bezier(0.22, 1, 0.36, 1)` for camera drifts and wipes.
- **Layered atmospheric depth:** never place crisp cards on a flat `#000` or solid hex canvas. Always stack:
  1. `AmbientBackdrop`: seamless looping Tokentide volumetric video (`kling-v4-5-preview` `start==end`) or multi-layered radial ambient glow + subtle film grain.
  2. Depth-blurred background layer (`filter: blur(4px)` + reduced opacity + parallax scroll).
  3. Sharp foreground hero layer with realistic multi-stop soft shadows + thin 1 px glass specular border (`rgba(255,255,255,0.14)`).
  4. Left/top dark vignette gradient so the client's editable text zone ALWAYS has WCAG AAA contrast.
- **Living Screens™ rule:** NEVER animate a static screenshot inside a hero card when it represents video content. Embed a Tokentide `<OffthreadVideo muted loop />` inside the card viewport with an animated playback scrub bar + crisp vector icons around it!

## 2. The 5 Core Primitives (`templates/remotion/src/primitives/`)

1. **`AmbientBackdrop.tsx`**
   - Supports `transparentBg: true` (for alpha overlay exports!) OR a seamless looping Tokentide video plate (`backdropVideo`) blended with brand gradient & directional dark copy-zone vignette.
2. **`PerspectiveFeedWall.tsx`**
   - Renders a 3D tilted multi-column scrolling wall (`perspective: 1400px`, `rotateY`, `rotateX`, `rotateZ`) of crisp social video cards (LinkedIn, X, Instagram, or generic UI cards).
   - Each column scrolls upward continuously at slightly staggered speeds for parallax depth.
   - Optional **Hero Floating Card** entering with spring physics in foreground sharp focus, playing a 1080p Living Screen (`kling-v4-5-preview` or `muse-video-2`) with live progress bar and reaction counter tick-up!
3. **`SignalPathNetwork.tsx`**
   - Draws glowing cyan/brand-colored dotted SVG cubic Bezier paths (`strokeDasharray` + animated `strokeDashoffset`) from a source hub/logo to multiple target `(x, y)` coordinates.
   - Sends a glowing comet pulse orb along the exact mathematical cubic Bezier curve `B(t)`, computing exact frame arrival (`igniteAtFrame`) to trigger downstream node animations and SFX!
4. **`PersonaCluster.tsx`**
   - Renders translucent glassmorphic circular audience container(s) with orbiting grayscale portraits around target decision-makers.
   - At `igniteAtFrame`, each target portrait snaps from `grayscale(100%)` to vivid color, pops a glowing blue ring halo + optional role pill with spring physics, and crossfades smoothly from a sharp portrait still into a **Tokentide Living Portrait video loop**!
5. **`DeviceEcosystem.tsx` & `DiagonalWipePlate.tsx`**
   - `DeviceEcosystem`: CTV, MacBook, iPad, and iPhone vector bezels playing one frame-synchronized hero Living Screen across every screen simultaneously, linked by animated dotted lines.
   - `DiagonalWipePlate`: Animated diagonal arrow sweeping across the frame synced to a CSS `clip-path` polygon unveiling a live scrolling UI wall underneath while keeping a clean dark copy region above.

## 3. Clean-Plate & Agency Localization Contract
Every composition MUST accept `showText: boolean` and `transparentBg?: boolean` via Remotion `inputProps` (`props.json`):
- `master_clean_no_text.mp4` renders with `showText: false` so editors drop editable localized text in Premiere / After Effects / CapCut.
- `master_preview_with_text.mp4` renders with `showText: true` so stakeholders approve layout, hierarchy, and pacing immediately.
- Re-rendering another language requires ONLY editing `props.json` (`$0` Tokentide spend, ~30 s local render).
