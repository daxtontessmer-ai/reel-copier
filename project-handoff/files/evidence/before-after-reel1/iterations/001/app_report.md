# Auto render: DboTvwWBLWT Template

Clips: `/home/user/bench_clips`  
Reel: `reel.mp4` (30.78 MB, made in 268.1 s, no one touched it)

## What went where

- audio: the template's own copy of the original song
- grade: each shot pulled 70 % toward the original shot's light and colour
- slot 1 (video, needs 4.96 s): C0192.mp4 0.50-5.46 s (score 0.88), motion rank 0.72 in the original
- slot 2 (video, needs 0.67 s): C0124.mp4 3.75-4.42 s (score 0.84), motion rank 0.83 in the original
- slot 3 (video, needs 0.34 s): C0103.mp4 1.50-1.84 s (score 0.84), motion rank 0.94 in the original
- slot 4 (video, needs 0.96 s): C0297.mp4 0.25-1.21 s (score 0.64), motion rank 1.00 in the original
- slot 5 (video, needs 0.44 s): C0364.mp4 0.50-0.94 s (score 1.14), a person at the start for the cut-out (subject box match 0.54 IoU with the original's), motion rank 0.22 in the original
- slot 6 (video, needs 0.37 s): C0260.mp4 2.75-3.12 s (score 0.97), motion rank 0.44 in the original
- slot 7 (video, needs 0.54 s): C0260.mp4 1.25-1.79 s (score 1.12), a person at the start for the cut-out (subject box match 0.31 IoU with the original's), motion rank 0.78 in the original
- slot 8 (video, needs 1.08 s): C0414.mp4 0.25-1.33 s (score 0.96), motion rank 0.33 in the original
- slot 9 (video, needs 0.46 s): C0172.mp4 0.50-0.96 s (score 1.20), a person at the start for the cut-out (subject box match 0.14 IoU with the original's), motion rank 0.06 in the original
- slot 10 (video, needs 0.83 s): C0172.mp4 3.25-4.08 s (score 0.88), motion rank 0.50 in the original
- slot 11 (video, needs 0.67 s): C0364.mp4 2.25-2.92 s (score 1.35), a person at the start for the cut-out (subject box match 0.77 IoU with the original's), motion rank 0.11 in the original
- slot 12 (video, needs 0.75 s): C0191.mp4 3.75-4.50 s (score 0.87), motion rank 0.56 in the original
- slot 13 (photo, needs 0.38 s): C0124.mp4 5.50-5.88 s (score 0.75), motion rank 0.28 in the original
- slot 14 (video, needs 1.00 s): C0177.mp4 6.50-7.50 s (score 0.80), motion rank 0.00 in the original
- slot 15 (photo, needs 0.50 s): C0172.mp4 4.25-4.75 s (score 0.93), motion rank 0.17 in the original
- slot 16 (video, needs 0.50 s): C0141.mp4 3.75-4.25 s (score 0.77), motion rank 0.89 in the original
- slot 17 (video, needs 0.54 s): C0260.mp4 0.50-1.04 s (score 1.25), a person at the start for the cut-out (subject box match 0.57 IoU with the original's), motion rank 0.67 in the original
- slot 18 (photo, needs 0.46 s): C0260.mp4 4.75-5.21 s (score 0.75), motion rank 0.39 in the original
- slot 19 (video, needs 1.58 s): C0177.mp4 0.50-2.08 s (score 0.71), motion rank 0.61 in the original
- cut-out transitions: #4 your subject cut out (person area 0.104 vs 0.115, box IoU 0.59), #6 your subject cut out (person area 0.062 vs 0.068, box IoU 0.39), #7 the original's subject shape snapped to your shot (object subject: the original's silhouette (cleaned) on your shot, which has no object of its own), #8 the original's subject shape snapped to your shot (person 0.102 of the frame vs the original's 0.035), #10 your subject cut out (person area 0.375 vs 0.329, box IoU 0.78), #13 the original's subject shape snapped to your shot (object subject: the original's silhouette (cleaned) on your shot, which has no object of its own), #15 the original's subject shape snapped to your shot (object subject: the original's silhouette (cleaned) on your shot, which has no object of its own), #16 your subject cut out (person area 0.031 vs 0.055, box IoU 0.32)

## Checks

- all_slots_filled: PASS
- all_layers_filled: PASS
- no_original_footage: PASS
- no_original_words: PASS
- captions_filled: PASS
- frames_ok: PASS
- cutouts_trace_person: PASS
- subject_layers: PASS
- no_invented_mattes: PASS
- layers_as_template: PASS
- under_45mb: PASS
- panels_pane_count: FAIL
  (cut-out matte vs person model IoU, needs 0.6: #4 0.66, #6 0.881, #10 0.925, #16 0.902)

## Subject transitions (cut-out / layered / carry)

- #4 cutout frames [177, 183]: subject on 6 frames, edge soft share 0.0, hand-off IoU 0.646, box match 0.537 -> PASS
- #6 cutout frames [228, 233]: subject on 5 frames, edge soft share 0.0, hand-off IoU 0.861, box match 0.369 -> PASS
- #7 layered frames [246, 252]: subject on 6 frames, edge soft share 0.0, band cover 1.0, box match 0.978 -> PASS
- #8 layered frames [278, 285]: subject on 7 frames, edge soft share 0.0, band cover 1.0, box match 0.993 -> PASS
- #10 cutout frames [328, 332]: subject on 4 frames, edge soft share 0.0, hand-off IoU 0.809, box match 0.776 -> PASS
- #13 cutout frames [375, 381]: subject on 6 frames, edge soft share 0.0, box match 1.0 -> PASS
- #15 cutout frames [426, 432]: subject on 6 frames, edge soft share 0.0, box match 0.997 -> PASS
- #16 layered frames [444, 450]: subject on 6 frames, edge soft share 0.0, band cover 1.0, hand-off IoU 0.812, box match 0.36 -> PASS

Files: reel.mp4, cover.jpg, compare.mp4 (original | this), contact.jpg, plan.json, report.json
