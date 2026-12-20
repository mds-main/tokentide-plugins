# Reference routing

Select a live model with the required inputs. `models` lists reference models and other audio-input variants.
Read the full description and constraints. An `audio` switch controls generated sound. `audio_input` describes
single audio input on some models. The separate reference arrays can be supported even if that flag is false.
Use the [queue schema](https://docs.venice.ai/api-reference/endpoint/video/queue) and model guides to resolve
differences. Check availability again if an ID, parameter or capability changes. Never guess a price from a name.

## Stills and voices

| Need | Plan and route |
|---|---|
| A cast, setting, visual style, music or voice samples | `muse-video-2-reference-to-video` takes ordered image references. The [live catalog](https://api.tokentide.app/v1/models?type=video) describes 20 stills and 5 audio references of up to 30 seconds each. It generates sound with every take. Keep `audio` out of the request. Use short, isolated samples and verify the first result before continuing. |
| Higher native resolution and audio references | Check [Seedance](https://docs.venice.ai/guides/media/seedance-2-0) R2V and [Wan 3.0](https://docs.venice.ai/guides/media/wan-3-0) R2V. Seedance uses `<Image 1>` and `<Audio 1>`. Wan uses `@Image1` and `@Audio1`. The compiler binds roles in order and requests high bitrate on Seedance 2.0/2.5. Seedance may reject detectable people. Respect the refusal and confirm an alternative plan. |
| Bind one voice to a particular face | On a model advertising `per_reference_audio` such as `wan-2-7-reference-to-video`, give each image asset a `voice` pointing to an audio asset ID. Example: `{"image":"refs/nia.jpg","role":"Nia on the left","voice":"nia_voice"}`. Include the image ID in refs, omit the paired voice ID from refs. The compiler sends `image_references` with paired `image_url` and `audio_url`. Up to five images on Wan 2.7. |
| Multi-angle subject and separate set | On [Kling O3 Pro or Standard R2V](https://docs.venice.ai/guides/media/reference-to-video) give the image asset an `angles` array of 0–3 additional local paths. The front plus angles form an `@ElementN`. Plain images become scene references (`@ImageN`). Up to four of each. Reuse the same frontal view and order. |
| Exact framing | For compatible frame models use `start` and optionally `end` on the shot, pointing to still IDs. Leave those IDs out of flat refs. Check the specific model supports end frames. For an audio-driven single-frame shot, use a compatible Wan image-to-video variant and a single audio reference in `refs`. |
| Timed poses | For a model explicitly advertising keyframes use `keyframes: [{"image":"pose","frame":24}]` on a shot. The API uses a 24 fps clock, up to 10 distinct positions. If no model advertises this, split the action at those times, reusing each pose as the adjacent end/start still on a compatible model. Allow handles and verify the actual pin time. |
| Sound across the edit | Use `tracks` for the actual narration, song, ambience or sound effect. A sample in `refs` guides synthesis. It cannot guarantee the original words, voice, beat grid or waveform. For both functions use a separate short donor excerpt and the full local track. |

Prepare PNG, JPEG or static WebP stills. Convert other still formats locally at full quality, checking orientation
and color. Use WAV or MP3 for conditioning, with one clear speaker or sound per clip. Keep timing references clean.
For example, Seedance 2.0 accepts up to 3 samples and 15 seconds combined, 2.5 up to 10 and 30 seconds combined,
and Wan 3.0 up to 5 and 15 seconds combined. Check variant limits and leave space for the handoff still.
No model receives input footage, video URLs, video elements, motion control or edit/extension jobs.

`check` packs requests locally, reserving room for audio first. Tokentide's 4.5 MB direct limit includes base64 and
the prompt. Prefer tight crops and clean audio excerpts. When reduction would erase detail, separate the action
into shots or simplify the reference set with the user's agreement. Never send a local path as a URL.
Model descriptions and flags sometimes disagree. Treat successful submission as insufficient evidence of fidelity.

## Documents and pages

Read a supplied brief, PDF, slide deck or page with the host's document/browser tools. Take relevant still captures
of layouts, art, typography and color samples. Keep page/slide numbers or URL and the precise, verified constraints
in the plan, e.g. `{"source":"lookbook.pdf p. 6","role":"Use only matte midnight blue and warm brass."}`.
Include that ID in `anchors` or shot `refs`. The role text enters the prompt. Attach the stills separately,
or composite readable originals via overlays. Keep source locations, unrelated material and credentials out of
requests. The queue lists `reference_document_urls`, but the [Wan guide](https://docs.venice.ai/guides/media/wan-3-0)
reports ignored or rejected documents. Never count an unexamined URL as a successfully applied reference.

## Connector only

Use `list_models` / `get_model` and `price_video_job`. After approval, use `start_video_job` with first/end frame
inputs or supported URL arrays in `extra_parameters`, then `check_video_job`. Use only approved accessible URLs.
If the host cannot bind the references, stop at the plan. Do not substitute text-only generation. The connector
alone cannot mix, join or run the local checks. Hand off the plan and any available clips with those limits stated.
