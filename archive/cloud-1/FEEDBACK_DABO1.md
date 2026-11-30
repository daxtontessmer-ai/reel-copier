DAXTON'S FEEDBACK (Daxton, Nov 3 2:28 PM CT) on auto-proof/DboTvwWBLWT/reel.mp4 (cloud-2 commit ef152d8). TOP PRIORITY.
Daxton LIKES this render overall. One fix:
- Around 9-10 s before the end (~11.3-12.4 s into the 21.35 s reel), the ORIGINAL shows THREE panes of the SAME video overlaid on top of the main playing video, then on the beat drop that overlay expands to fill the whole frame.
- The remake only shows ONE pane, then cuts to a single straight horizontal clip overlaying the main video. Wrong: it must show all three panes (same clip in each, matching the original's positions, sizes, timing and any motion/stagger), as in the original.
- KEEP: the expand-to-full-frame on the beat drop is executed well. Don't change that.
Steps: measure the original's panel section frame by frame (pane count, boxes, entry timing), make the template layer represent 3 panes fed by one slot clip, re-render the auto-proof with user_clips, check the side-by-side at that moment, add a regression check that counts the panes, push.
