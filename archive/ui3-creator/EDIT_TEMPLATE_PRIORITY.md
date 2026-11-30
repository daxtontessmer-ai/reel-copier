# NEW TOP PRIORITY (from Daxton, Nov 2 7:28 PM CT)

Cut TIMING is already good. Keep it. What failed is the actual EDIT.

Daxton's words: "when I say edit, I mean the splicing together of images, and having a picture overlay a video etc. making it to where I can just put the clips into the ui and the software overlays, plays etc. the clips at the right time in the right way."

Build an **edit-template system**:
1. **Analyze** a target Reel into an edit timeline (JSON), not just cut times. For every moment, record:
   - which layers are on screen: the base video, any overlay or PiP image or video, and graphics or text;
   - each layer's position, size, crop, rotation, corner radius or border, and opacity, plus keyframed motion (slide, zoom, scale-in);
   - whether each layer is a still image or a moving video;
   - transitions between shots (hard cut, whip pan, flash, fade, zoom, slide), speed ramps, slow motion, and freeze frames.
   Measure these from frames: diff the regions, track the inset boxes, and do motion analysis. Verify by overlaying the analysis on the original frames.
2. **Template** = that timeline with numbered **slots** ("Slot 3: video, PiP top-right, 354x628, 15.40-16.07 s"). Each slot records what kind of clip it expects (photo or video, landscape or portrait, and roughly how long).
3. **UI**: load a template, show the slots on a timeline with a thumbnail of the original for each one, and let him drag or drop his own clips and photos into each slot. Auto-fill is optional. Then Render. The render places, overlays, crops, animates and transitions every clip exactly like the original. His own audio stays swappable, and the original song is optional.
4. **Verify** against the originals: render with the original's own frames or similar test media, then compare layer boxes and transitions frame by frame. Write a report showing any mismatch.

Targets, in order:
- targets/DboTvwWBLWT (the edit: whip pan at about 5.6 s, overlay flash at about 13.7 s, speed changes)
- targets/De_AqYOTedK (picture-in-picture: two inset videos over a talking head, plus graphic overlays)
- targets/DfBga-4xuEQ (word-by-word captions, which is lower priority now)

Commit to branch cloud-1. Don't merge to master. Log progress in CLOUD_LOG.md.

## UI layout requirement (Daxton, Nov 2 7:34 PM CT)
- Every Reel that gets copied becomes a **pill** in the UI. Its title is the Reel's template name, e.g. "DboTvwWBLWT Template", and the name can be edited.
- Each pill has a **dropdown** with these sections:
  1. **Audio**: the audio extracted from the original, with play, replace with my own song, and offset controls.
  2. **Words & font**: every on-screen word with its timing, position, font, size, color, and animation, all editable.
  3. **Clip timing**: the exact in and out times of each clip or slot, with a drop zone for my clip in each slot.
  4. **Edit**: the overlays and PiP layers, with each one's position, size, crop, movement or keyframes, transitions, and speed changes.
  5. Claude picks any other useful sections, e.g. color grade or filters, aspect ratio and export settings, and a preview or verify report.
- Pick a pill, fill the slots, hit Render.
