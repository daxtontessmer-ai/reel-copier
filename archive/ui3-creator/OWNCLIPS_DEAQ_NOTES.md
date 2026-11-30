# De_AqYOTedK (PiP) template with Daxton's own clips (Nov 3 2026)

This was rendered on a template copy (/workspace/p17pip) with `reelcopier16.py fill` and `render`, using /workspace/venv-rc16. The original Reel's audio plays from frame 0, with no sound effects. I didn't change any repo code, didn't use Claude, and spent $0. I didn't touch /workspace/rc-loop.

Before it would render, I had to make these changes to the copy:
- extracted audio/original.m4a from the original Reel, because it was missing
- installed the free Inter Display fonts to ~/.fonts, because the text renderer needs InterDisplay-*
- dropped overlay layer 9, a graphic PNG cut from the original Reel. Its file wasn't present, and it would have been original pixels.

## Slots and overlays
Each A-roll slot's in-point equals its timeline start, so his main clip stays in sync.
- A-roll (slots 1, 3, 6, 7, 8): C0129.MP4. It's the shared main shot, filmed from the driver's seat with a person in it.
- B-roll: slot 2 is C0131 from 20 s, slot 4 is C0132 from 10 s, and slot 5 is C0133 from 5 s.
- Overlays:
  - layer 1 (top-left): DAX09309.JPG
  - layer 2 (top-right, moves at 27.2 s): C0130.MP4 from 3 s
  - layers 3 and 4: DAX09571 and DAX09042
  - layers 5 and 6: DAX09630 and drive_04_strawhat_landscape
  - layer 7: DAX09268
  - layer 8: DAX09418

## What carried over
- Cut timing is identical: 8 base slots, with the shared main clip continuous across the 5 A-roll slots.
- The top-left and top-right overlays sit in the same positions and sizes, with his media in them. The top-right one is his video, and it moves toward the top-center at 27.2 s like the original.
- Overlays 3 to 8 appear at the original times, positions, and sizes, filled with his photos.
- The contact sheet shows no leftover pixels from the original Reel.

## What didn't carry over
- The outlined captions, red arrow, and "For eyes / For sales" labels are missing (already known). Overlay layer 9 (a graphic) was dropped.
- Some text items still render in the template font from the original's word list (for example "content" and "first"). These are the original Reel's words, not his.
- Each overlay layer is a still photo or plain video. The original's overlays were phone-screen/UI images, so the placement carries over but the look depends on what he drops in.
- The main clip isn't a talking head. His footage is in-car, so it doesn't feel like the original's direct-to-camera shot. The first ~2 s of C0129 is also dark.
