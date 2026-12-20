# Direct the action and check the result

Use this guide in both video skills before writing prompts, choosing takes and delivering an edit. Judge the
requested style on its own terms. Preserve direct address, an intense performance, held poses, unusual framing,
intentional silence or stylized movement when the brief calls for them. Do not quietly change an original to
fit a default. Never paste this checklist into a model prompt.

## Before generation

1. **Name what the viewer must actually see or hear.** Turn each instruction into a verifiable moment. Identify
   the highest risk in the shot and the instant to check it. Assign who does what, with which hand, to which
   object, in what order. Preserve the exact words, count, timing and deliberate negative space.
2. **Direct one cause and its consequence.** Specify the starting pose, cue, contact and final state. A cup
   stays put until fingers close around the handle. The arm takes its weight, the base leaves the table and
   the contact shadow separates. Let fabric, reflections and hair respond to actual movement. Keep weight
   on planted feet. Split a complicated action at a natural boundary when the edit allows.
3. **Choose the camera for a reason.** If the subject moves and framing already reads clearly, keep the camera
   still. For a move, give it one path, a motivation and an endpoint. Check horizon, perspective, focal plane
   and background parallax. Remove unrequested push-ins, drifting zooms, focus pulses, orange rim light, glossy
   grading or speed ramps. Match the reference's skin texture, grain, light source and optical imperfections.
4. **Give performers a task.** Direct a glance toward a specific sound or person, a change of grip or the
   moment a thought lands. Choose the smallest motion that tells the story. Let expressions develop at
   different times. Preserve real asymmetry and individual mannerisms. Avoid identical head bobs, repeated
   eyebrow lifts, rhythmic blinking and simultaneous crowd reactions. A quiet person can stay quiet.
5. **Direct the sound separately.** Assign the line to one speaker and specify who stays silent. Identify the
   listening position, vocal effort, pacing, distance and room sound from the sample. Leave a breath before or
   after a line when the timing allows. If a speaker is alone, keep them alone. A close-up can end on their
   attention shifting back to the task. Avoid extra listeners, laughter, narration, doubled ambience and
   music the brief never requested. Use the original local audio when an exact performance is required.

For example, replace “cinematic emotional reveal, stunning detail” with “Locked side view. Her right hand
keeps the lamp at shoulder height. Her left hand eases the shutter shut. Only after the latch settles does
she whisper ‘Home’ once, eyes still on the latch. Her hand rests there as the sound fades.” In the adjacent
shot, start from that hand position without replaying the action.

## Before selecting a take

- **Play once at normal speed with sound**, without reading the transcript. Can you tell what happened, who
  spoke, and why the camera moved? Compare to the prompt. Any invented line, missing interaction, unrequested
  cut, switched identity or changed product is a failed take even if a single frame is beautiful.
- **Watch muted**, beside the originals and another shot of the same subject. Inspect the face, hairline,
  hands, labels, reflections and background after occlusion. Look for finger changes, object duplication,
  sliding feet, breathing walls, texture shimmer, repeated motion or a frozen pose after dialogue.
- **Step through contact, the last syllable and release.** Run the shared `qa.py motion CLIP --at 1.25,2.4`
  with actual seconds from this take. Open the strips listed in `motion.json`. Read left to right, top to
  bottom. A full strip shows three frames before the event, then the event and the next two frames.
  At clip edges use `frame_times` to identify real frames. Inspect the source at full resolution for detail.
- **Listen without picture.** Compare against the original sample and first accepted line at similar volume.
  Check voice identity, accent, consonants, breath, pacing and consistent room sound through the tail. Listen
  for synthetic pauses, buzzing, clipped endings, repeated words, stray voices and music restarts. Then replay
  with picture to check mouth closures, speaker changes and the exact moment each sound-producing object moves.
  A transcript helps check words. It cannot certify delivery, speaker identity or sync.
- **Record evidence** in the project review notes. Include a time, observed action and sound, match against the
  originals and state at the cut. For example, “2.08 s latch meets the frame, left thumb stays visible. 2.4 s
  one whisper after contact, same breathy voice. Right hand holds lamp through exit.” Record intentional holds
  or flashes. If playback is unavailable, state which checks remain open and seek review before calling it
  verified. Do not invent observations.

## Across the edit

Inspect the motion report for the master. `brief_changes` marks sudden changes in brightness differences on two
adjacent frame boundaries. `near_still` lists ranges with little overall change for about half a second or more.
Both are leads for inspection. A cut, strobe or held title can be intentional. Small local defects can go unflagged.
If the FFmpeg filters are unavailable, step through each event manually. The report never approves or rejects a take.

Play from before each transition through the next movement. Check direction, speed and pose on both sides,
double exposures in blends, duplicated gestures, room tone, speaker changes and beats. Compare first, middle
and last appearances against the originals. Vary shot size only to reveal something useful. Watch once end to
end at delivery size and speed. Remove repeated filler, arbitrary transitions and automatic sound accents.

Repair the smallest failing part. Trim an edge only if all required beats and words survive. Reuse an approved
recording, composite supplied artwork, or correct a single prompt or reference role before a paid retry. After
two failures with one approach, change the staging or method within the brief and approved budget. Changing
the end of a shot requires reviewing its successor again.
