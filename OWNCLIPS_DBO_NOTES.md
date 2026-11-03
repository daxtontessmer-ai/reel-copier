# DboTvwWBLWT template with Daxton's own clips (phase 17, Nov 3 2026)

Render: `reelcopier16.py fill` per slot + `render` on a copy of the template (/workspace/p17tpl), original Reel audio from frame 0, no SFX. No code changes, no Claude, $0.
Fix needed: the template copy lacked `audio/original.m4a` (extracted from /workspace/reel-targets/DboTvwWBLWT.mp4); renderer needs the venv at /workspace/venv-rc16 (system python has no cv2).

Source: /workspace/rc-examples/media (Daxton's Sony C01xx videos + DAX photos). Only 6 videos, so they're reused at random in-points (seed 17).

| slot | clip | in (s) |
|---|---|---|
| 1 | C0128.MP4 | 1.57 |
| 2 | C0133.MP4 | 5.23 |
| 3 | C0129.MP4 | 76.0 |
| 4 | C0130.MP4 | 10.94 |
| 5 | C0131.MP4 | 41.79 |
| 6 | C0132.MP4 | 31.8 |
| 7 | C0128.MP4 | 8.85 |
| 8 | C0133.MP4 | 13.06 |
| 9 | C0129.MP4 | 70.18 |
| 10 | C0130.MP4 | 4.16 |
| 11 | C0131.MP4 | 26.49 |
| 12 | DAX09309.JPG | 0 |
| 13 | C0128.MP4 | 2.75 |
| 14 | DAX09571.JPG | 0 |
| 15 | C0129.MP4 | 77.39 |
| 16 | C0130.MP4 | 5.6 |
| 17 | DAX09042.JPG | 0 |
| 18 | C0132.MP4 | 32.13 |

## What transferred
- Cuts: same frame numbers (template timing; 512 frames @ 23.976).
- Whip pan (slot 1->2), speed ramps (slot 4 ramp-up, slot 5 ramp-down), end fade: applied to his clips.
- Band reveal (f246), inset box (f278), tilted/flat panels (f296), inset at f405 (bison over car): show HIS clips on both sides, no original pixels leak.
- Photo slots 12/14/17 hold his stills.

## What doesn't transfer well
- Raster mattes (matte_* PNGs, e.g. f248, f328-332, f375-381) are silhouettes of the ORIGINAL Reel's subjects (cowboy, two people). They apply cleanly to his clips, but the reveal is shaped like someone who isn't in his footage, so it looks like a random blob cut-out. Fix would be re-segmenting his subject per clip (not a quick fix).
- Clip choice is naive (fixed in-point, no best-part pick); most of his 6 clips are inside a car, so transitions between similar shots read weaker than in the original.
- No on-screen text in this Reel, so nothing to check there.
