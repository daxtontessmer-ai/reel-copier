# Auto render: DboTvwWBLWT Template

Clips: `/workspace/rc-loop/user_clips`  
Reel: `reel.mp4` (17.18 MB, made in 81.8 s, no one touched it)

## What went where

- audio: the template's own copy of the original song
- slot 1 (video, needs 4.96 s): C0133.mp4 14.75-19.71 s (score 0.84), motion rank 0.72 in the original
- slot 2 (video, needs 0.67 s): C0128.mp4 2.75-3.42 s (score 0.93), motion rank 0.83 in the original
- slot 3 (video, needs 0.34 s): C0131.mp4 3.75-4.09 s (score 0.99), motion rank 0.94 in the original
- slot 4 (video, needs 0.96 s): C0132.mp4 10.50-11.46 s (score 0.60), motion rank 1.00 in the original
- slot 5 (video, needs 0.44 s): C0133.mp4 11.50-11.94 s (score 0.98), a person at the start for the cut-out (subject box match 0.28 IoU with the original's), motion rank 0.22 in the original
- slot 6 (video, needs 0.37 s): C0130.mp4 19.00-19.37 s (score 0.93), motion rank 0.44 in the original
- slot 7 (video, needs 0.54 s): photo DAX09042.jpg reframed so its person lands on the original's subject (box match 0.53; the best video window, C0133.mp4 11.50 s, matches 0.15), slow push-in
- slot 8 (video, needs 1.08 s): scenery photo DAX09571.jpg for the object reveal (the best video window, C0130.mp4 18.25 s, is 0.00 person, 12 darker and 35 off in colour from the original's shot; a photo with 0.00 person in view), slow push-in
- slot 9 (video, needs 0.46 s): photo DAX09309.jpg reframed so its person lands on the original's subject (box match 0.56; the best video window, C0133.mp4 9.25 s, matches 0.00), slow push-in
- slot 10 (video, needs 0.83 s): C0129.mp4 0.25-1.08 s (score 0.81), motion rank 0.50 in the original
- slot 11 (video, needs 0.67 s): C0128.mp4 17.25-17.92 s (score 0.97), a person at the start for the cut-out (subject box match 0.69 IoU with the original's), motion rank 0.11 in the original
- slot 12 (video, needs 0.75 s): C0131.mp4 2.75-3.50 s (score 0.83), motion rank 0.56 in the original
- slot 13 (photo, 0.38 s): DAX09630.jpg
- slot 14 (video, needs 1.00 s): scenery photo DAX09418.jpg for the object reveal (the best video window, C0129.mp4 16.25 s, is 0.00 person, 76 darker and 24 off in colour from the original's shot; a photo with 0.00 person in view), slow push-in
- slot 15 (photo, 0.50 s): DAX09042.jpg
- slot 16 (video, needs 0.50 s): scenery photo DAX09571.jpg for the object reveal (the best video window, C0131.mp4 6.25 s, is 0.78 person, 10 darker and 8 off in colour from the original's shot; a photo with 0.00 person in view), slow push-in
- slot 17 (video, needs 0.54 s): photo DAX09268.jpg reframed so its person lands on the original's subject (box match 0.94; the best video window, C0133.mp4 16.00 s, matches 0.12), slow push-in
- slot 18 (photo, 0.46 s): DAX09630.jpg
- slot 19 (video, needs 1.58 s): C0128.mp4 14.75-16.33 s (score 0.60), motion rank 0.61 in the original
- cut-out transitions: #4 your subject cut out (person area 0.079 vs 0.116, box IoU 0.38), #6 your subject cut out (person area 0.120 vs 0.068, box IoU 0.70), #7 your shot's own object cut out (your shot's own object traced (area 0.102 vs the original's 0.018)), #8 your subject cut out (person area 0.068 vs 0.035, box IoU 0.25), #10 your subject cut out (person area 0.272 vs 0.329, box IoU 0.76), #13 the original's subject shape snapped to your shot (object subject: the original's silhouette (cleaned) on your shot, which has no object of its own), #15 your shot's own object cut out (your shot's own object traced (area 0.102 vs the original's 0.175)), #16 your subject cut out (person area 0.050 vs 0.055, box IoU 0.35)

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
- panels_pane_count: PASS
- in_all_videos: PASS
  (cut-out matte vs person model IoU, needs 0.6: #4 0.861, #6 0.901, #8 0.912, #10 0.864, #16 0.894)

## Subject transitions (cut-out / layered / carry)

- #4 cutout frames [177, 183]: subject on 4 frames, edge soft share 0.0, hand-off IoU 0.849, box match 0.323 -> PASS
- #6 cutout frames [228, 233]: subject on 5 frames, edge soft share 0.0, hand-off IoU 0.898, box match 0.733 -> PASS
- #7 layered frames [246, 252]: subject on 6 frames, edge soft share 0.0, band cover 1.0, hand-off IoU 0.896, box match 0.0 -> PASS
- #8 layered frames [278, 285]: subject on 7 frames, edge soft share 0.0, band cover 1.0, hand-off IoU 0.907, box match 0.543 -> PASS
- #10 cutout frames [328, 332]: subject on 4 frames, edge soft share 0.0, hand-off IoU 0.811, box match 0.734 -> PASS
- #13 cutout frames [375, 381]: subject on 6 frames, edge soft share 0.0, box match 1.0 -> PASS
- #15 cutout frames [426, 432]: subject on 6 frames, edge soft share 0.0, hand-off IoU 0.894, box match 0.272 -> PASS
- #16 layered frames [444, 450]: subject on 6 frames, edge soft share 0.0, band cover 1.0, hand-off IoU 0.895, box match 0.386 -> PASS

Files: reel.mp4, cover.jpg, compare.mp4 (original | this), contact.jpg, plan.json, report.json
