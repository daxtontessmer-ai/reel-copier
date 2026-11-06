# Auto render: DboTvwWBLWT Template

Clips: `/home/user/reel-copier/user_clips`  
Reel: `reel.mp4` (17.35 MB, made in 197.5 s, no one touched it)

## What went where

- audio: the template's own copy of the original song
- slot 1 (video, needs 4.96 s): C0133.mp4 14.75-19.71 s (score 0.88), motion rank 0.72 in the original
- slot 2 (video, needs 0.67 s): C0128.mp4 2.75-3.42 s (score 0.97), motion rank 0.83 in the original
- slot 3 (video, needs 0.34 s): C0131.mp4 3.75-4.09 s (score 0.99), motion rank 0.94 in the original
- slot 4 (video, needs 0.96 s): C0132.mp4 10.50-11.46 s (score 0.60), motion rank 1.00 in the original
- slot 5 (video, needs 0.44 s): C0131.mp4 3.00-3.44 s (score 1.13), a person at the start for the cut-out (subject box match 0.39 IoU with the original's), motion rank 0.22 in the original
- slot 6 (video, needs 0.37 s): C0130.mp4 19.00-19.37 s (score 0.93), motion rank 0.44 in the original
- slot 7 (video, needs 0.54 s): C0128.mp4 4.00-4.54 s (score 0.99), a person at the start for the cut-out (subject box match 0.18 IoU with the original's), motion rank 0.78 in the original
- slot 8 (video, needs 1.08 s): scenery photo DAX09571.jpg for the object reveal (the best video window, C0132.mp4 7.75 s, is 1.00 person; a photo with 0.00), slow push-in
- slot 9 (video, needs 0.46 s): C0129.mp4 1.50-1.96 s (score 1.13), a person at the start for the cut-out (subject box match 0.55 IoU with the original's), motion rank 0.06 in the original
- slot 10 (video, needs 0.83 s): C0133.mp4 8.00-8.83 s (score 0.83), motion rank 0.50 in the original
- slot 11 (video, needs 0.67 s): C0128.mp4 15.50-16.17 s (score 1.04), a person at the start for the cut-out (subject box match 0.58 IoU with the original's), motion rank 0.11 in the original
- slot 12 (video, needs 0.75 s): C0129.mp4 0.25-1.00 s (score 0.82), motion rank 0.56 in the original
- slot 13 (photo, 0.38 s): DAX09630.jpg
- slot 14 (video, needs 1.00 s): scenery photo DAX09418.jpg for the object reveal (the best video window, C0132.mp4 7.75 s, is 1.00 person; a photo with 0.00), slow push-in
- slot 15 (photo, 0.50 s): DAX09042.jpg
- slot 16 (video, needs 0.50 s): scenery photo DAX09268.jpg for the object reveal (the best video window, C0131.mp4 6.25 s, is 0.78 person; a photo with 0.03), slow push-in
- slot 17 (video, needs 0.54 s): C0130.mp4 14.50-15.04 s (score 0.91), a person at the start for the cut-out (subject box match 0.02 IoU with the original's), motion rank 0.67 in the original
- slot 18 (photo, 0.46 s): DAX09309.jpg
- slot 19 (video, needs 1.58 s): C0132.mp4 4.50-6.08 s (score 0.60), motion rank 0.61 in the original
- cut-out transitions: #4 your subject cut out (person area 0.438 vs 0.115, box IoU 0.38), #6 the original's subject shape snapped to your shot (person box IoU 0.12 with the original's subject), #7 the original's subject shape snapped to your shot (object subject: the original's silhouette on the user's frame), #8 the original's subject shape snapped to your shot (person 0.099 of the frame vs the original's 0.035), #10 your subject cut out (person area 0.553 vs 0.329, box IoU 0.69), #13 the original's subject shape snapped to your shot (object subject: the original's silhouette on the user's frame), #15 the original's subject shape snapped to your shot (object subject: the original's silhouette on the user's frame), #16 the original's subject shape snapped to your shot (person 0.572 of the frame vs the original's 0.057)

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

## Subject transitions (cut-out / layered / carry)

- #4 cutout frames [177, 183]: subject on 6 frames, edge soft share 0.0, hand-off IoU 0.923, box match 0.393 -> PASS
- #6 cutout frames [228, 233]: subject on 5 frames, edge soft share 0.0, box match 0.791 -> PASS
- #7 layered frames [246, 252]: subject on 6 frames, edge soft share 0.0, band cover 1.0, box match 0.978 -> PASS
- #8 layered frames [278, 285]: subject on 7 frames, edge soft share 0.0, band cover 1.0, box match 0.902 -> PASS
- #10 cutout frames [328, 332]: subject on 4 frames, edge soft share 0.0, hand-off IoU 0.856, box match 0.595 -> PASS
- #13 cutout frames [375, 381]: subject on 6 frames, edge soft share 0.0, box match 1.0 -> PASS
- #15 cutout frames [426, 432]: subject on 6 frames, edge soft share 0.0, box match 0.778 -> PASS
- #16 layered frames [444, 450]: subject on 5 frames, edge soft share 0.0, band cover 1.0, box match 0.867 -> PASS

Files: reel.mp4, cover.jpg, compare.mp4 (original | this), contact.jpg, plan.json, report.json
