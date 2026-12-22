# Shot plan

Keep one `plan.json` per project folder. Use a unique `id` for each film, keep it stable across revisions, and keep
original files under that folder outside `output/`. The agent writes the plan. Start from [this example](../templates/plan.json).
For a single take the minimal form is:

```json
{
  "id": "turn",
  "prompt": "The blue kettle turns once on a plinth. No sound.",
  "canvas": {"width": 1280, "height": 720, "fps": 24},
  "model": "muse-video-2-reference-to-video",
  "resolution": "720p",
  "assets": {"kettle": {"image": "refs/kettle.jpg", "role": "the blue kettle including its brass handle"}},
  "anchors": ["kettle"],
  "shots": [{"id": "one", "duration": "5s", "native_audio": false,
             "direction": "Fixed camera. One clockwise rotation.", "end_state": "Spout points left as at the start."}]
}
```

## From words to shots

- Keep `prompt` verbatim. With one shot and no rules it goes directly into the shot prompt. For sequences
  write `rules` as an ID → instruction map. Split the whole brief into independently checkable instructions,
  keeping exact wording for dialogue, counts, timing and negative constraints. Put IDs in `always` or
  `shots[].beats`. Only assigned instructions go to a given shot, avoiding future beats leaking into earlier shots.
  Preflight detects missing IDs and unused assets. Compare the mapping against the original yourself for omissions.
- Use letters, digits, hyphens and underscores for IDs. Every asset needs `role` and exactly one of `image`,
  `audio` or `source`. Keep role descriptions consistent, short and identifiable in the shot directions.
  List asset IDs in `anchors` for every shot, then `refs` for a particular shot. These lists determine reference
  order. The compiler labels each role with its model's reference tag. Write directions using the stable names
  in the roles so changing an array never swaps named speakers. See [input routing](inputs.md).
- Each shot has a unique `id`, a model-supported `duration` such as `"5s"`, `direction` and `end_state`.
  Optional `model` and `resolution` override global values. Set resolution to null on a fixed-size model with
  an empty resolutions list. Use the exact catalog casing. Set `takes` to the number to quote, default 1.
- `carry: true` adds the last retained frame of the previous winner. For R2V it follows the original references.
  For first-frame or Kling element models it supplies the starting frame. Check it for blink, smear, bad lighting,
  occlusion and mouth position. Change the trim or omit carry if the frame is unsuitable. Leave room in the input
  count and body. Actual frame size is checked after selection. For a time or location jump set `opening`
  to the new starting state. This replaces the previous exit description and cannot be combined with carry.
- For a source with no images, choose a text-to-video model with the required audio input or use the supplied
  original recording locally. Use written directions and extracted notes for a purely textual brief.

## Timeline

- `canvas` gives even pixel dimensions and integer fps. Match the desired ratio and native cadence. Avoid scaling
  up just to advertise a larger file. The editor fits the entire image without cropping. Recompose a mismatched
  reference before generation if padding would be objectionable.
- `in` and `out` (exclusive) are seconds in the generated clip, defaulting to its full requested length. Put both
  and any incoming `dissolve` on frame boundaries. A 0.25 s dissolve at 24 fps overlaps six frames and shortens
  the final duration by 0.25 s. Prefer clean cuts on movement. Use dissolves only when a blend is intended.
- `tracks` plays whole local recordings. Each entry takes an audio `asset`, absolute start `at` in seconds and
  linear `gain` (defaults 0 and 1). The recording never loops or changes speed. Trim a copy only when authorized.
  The editor rejects tracks that overrun the picture. A single supplied track bypasses loudness mastering when
  all native audio is muted. Audio is resampled and encoded in the MP4. Keep the original file for lossless delivery.
- Keep a recording out of `anchors` and `refs` if it is only for playback. With tracks present, generated audio is
  muted unless the shot explicitly sets `native_audio: true`. Without tracks, available native sound is kept by
  default. A donor can guide the action with the generated audio muted. When mixing, the editor applies short
  edge fades or equal-power overlaps to clip audio and masters the complete mix once.
- `overlays` composites an original image after the cuts. Each entry has `asset`, integer `x`, `y`, pixel `width`
  and optional absolute `start` and `end` times. Use a transparent PNG for an exact logo or line of text.
  Example: `{"asset":"mark","x":60,"y":50,"width":120,"start":2,"end":5}`.

## Revisions and recovery

All outputs live under `P/output/ID/`. `logs/jobs.json` records queue IDs, charges, take numbers and selections.
Keep it. Use a single running process per project. Polling is free. A job marked `submitting` got no answer. Run
the same shot and take again before any other paid work. Its saved key is sent again, so it is never paid twice.
A `lost` take was charged but its ID never arrived, or is too old to ask again. It can't be collected. Check
account usage. A `failed` or `lost` take consumes its slot, as the local total conservatively counts charges.
For an approved replacement, increase `takes`, recheck and requote, then use the next unused take number.
After any plan change recheck the prompt map and totals. A changed request or handoff makes older takes ineligible.
Changes to the cut alone can reuse matching takes after checking the new boundaries and running `select` again. Local check accepts
`--catalog PATH` for a saved models response or `--public` for an unfiltered preview. Paid work uses the linked catalog.
