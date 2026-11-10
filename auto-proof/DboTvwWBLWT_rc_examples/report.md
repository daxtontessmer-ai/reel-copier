# Auto render: DboTvwWBLWT Template

Clips: `/workspace/rc-examples/media`  
Reel: `reel.mp4` (22.02 MB, made in 248.6 s, no one touched it)

## What went where

- audio: the template's own copy of the original song
- slot 1 (video, needs 4.96 s): C0130.MP4 22.50-27.46 s (score 1.00), motion rank 0.72 in the original
- slot 2 (video, needs 0.67 s): C0131.MP4 3.75-4.42 s (score 1.02), motion rank 0.83 in the original
- slot 3 (video, needs 0.34 s): C0133.MP4 17.25-17.59 s (score 0.98), motion rank 0.94 in the original
- slot 4 (video, needs 0.96 s): C0128.MP4 2.50-3.46 s (score 0.72), motion rank 1.00 in the original
- slot 5 (video, needs 0.44 s): C0129.MP4 74.00-74.44 s (score 1.21), a person at the start for the cut-out (subject box match 0.41 IoU with the original's), motion rank 0.22 in the original
- slot 6 (video, needs 0.37 s): C0133.MP4 16.00-16.37 s (score 0.90), motion rank 0.44 in the original
- slot 7 (video, needs 0.54 s): photo DAX09659.JPG reframed so its person lands on the original's subject (box match 0.84; the best video window, C0129.MP4 80.00 s, matches 0.14), slow push-in
- slot 8 (video, needs 1.08 s): scenery photo DAX09571.JPG for the object reveal (the best video window, C0130.MP4 23.50 s, is 0.00 person, 5 darker and 35 off in colour from the original's shot; a photo with 0.00 person in view), slow push-in
- slot 9 (video, needs 0.46 s): C0133.MP4 8.75-9.21 s (score 1.08), a person at the start for the cut-out (subject box match 0.46 IoU with the original's), motion rank 0.06 in the original
- slot 10 (video, needs 0.83 s): C0128.MP4 14.25-15.08 s (score 0.82), motion rank 0.50 in the original
- slot 11 (video, needs 0.67 s): C0129.MP4 50.50-51.17 s (score 0.99), a person at the start for the cut-out (subject box match 0.46 IoU with the original's), motion rank 0.11 in the original
- slot 12 (video, needs 0.75 s): C0131.MP4 40.75-41.50 s (score 0.85), motion rank 0.56 in the original
- slot 13 (photo, 0.38 s): DAX09630.JPG
- slot 14 (video, needs 1.00 s): scenery photo DAX09573.JPG for the object reveal (the best video window, C0131.MP4 20.50 s, is 1.00 person, 77 darker and 24 off in colour from the original's shot; a photo with 0.00 person in view), slow push-in
- slot 15 (photo, 0.50 s): drive_04_strawhat_landscape.jpg
- slot 16 (video, needs 0.50 s): scenery photo DAX09646.JPG for the object reveal (the best video window, C0131.MP4 3.75 s, is 0.97 person, 18 darker and 2 off in colour from the original's shot; a photo with 0.00 person in view), slow push-in
- slot 17 (video, needs 0.54 s): photo DAX09268.JPG reframed so its person lands on the original's subject (box match 0.91; the best video window, C0129.MP4 80.00 s, matches 0.12), slow push-in
- slot 18 (photo, 0.46 s): drive_07_car_selfie.jpg
- slot 19 (video, needs 1.58 s): C0132.MP4 5.25-6.83 s (score 0.61), motion rank 0.61 in the original
- cut-out transitions: #4 your subject cut out (person area 0.176 vs 0.115, box IoU 0.25), #6 your subject cut out (person area 0.056 vs 0.068, box IoU 0.66), #7 your shot's own object cut out (your shot's own object traced (area 0.102 vs the original's 0.018)), #8 your subject cut out (person area 0.075 vs 0.035, box IoU 0.28), #10 your subject cut out (person area 0.320 vs 0.329, box IoU 0.50), #13 your shot's own object cut out (your shot's own object traced (area 0.151 vs the original's 0.470)), #15 the original's subject shape snapped to your shot (object subject: the original's silhouette (cleaned) on your shot, which has no object of its own), #16 your subject cut out (person area 0.050 vs 0.055, box IoU 0.36)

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
  (cut-out matte vs person model IoU, needs 0.6: #4 0.722, #6 0.854, #8 0.923, #10 0.938, #16 0.895)

## Subject transitions (cut-out / layered / carry)

- #4 cutout frames [177, 183]: subject on 6 frames, edge soft share 0.0, hand-off IoU 0.736, box match 0.317 -> PASS
- #6 cutout frames [228, 233]: subject on 5 frames, edge soft share 0.0, hand-off IoU 0.881, box match 0.554 -> PASS
- #7 layered frames [246, 252]: subject on 6 frames, edge soft share 0.0, band cover 1.0, hand-off IoU 0.896, box match 0.0 -> PASS
- #8 layered frames [278, 285]: subject on 7 frames, edge soft share 0.0, band cover 1.0, hand-off IoU 0.847, box match 0.474 -> PASS
- #10 cutout frames [328, 332]: subject on 4 frames, edge soft share 0.0, hand-off IoU 0.889, box match 0.488 -> PASS
- #13 cutout frames [375, 381]: subject on 6 frames, edge soft share 0.0, hand-off IoU 0.966, box match 0.208 -> PASS
- #15 cutout frames [426, 432]: subject on 6 frames, edge soft share 0.0, box match 0.997 -> PASS
- #16 layered frames [444, 450]: subject on 6 frames, edge soft share 0.0, band cover 1.0, hand-off IoU 0.901, box match 0.394 -> PASS

Files: reel.mp4, cover.jpg, compare.mp4 (original | this), contact.jpg, plan.json, report.json
