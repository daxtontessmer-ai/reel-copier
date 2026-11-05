# Daxton feedback Nov 5, 7:35 AM CT (TOP PRIORITY, replaces earlier order)
Work ONLY on branch `claude`. Never commit/push/merge to main, never open/merge PRs, never force-push. ChatGPT checks your work (REVIEW_PROTOCOL.md, reviews/).

1. TOP PRIORITY: CARRIED-OVER SUBJECT TRANSITIONS. Master the effect where a person/subject from the previous clip stays overlaid (cut-out with outline/stroke) on top of the next clip as it comes in, then hands off, so transitions are smooth. Learn it from the template Reels; fix in underlying detection + rendering so every template benefits (FIX_GENERALLY.md). Test case: DboTvwWBLWT review (layered reveals missing at 10.27, 13.67, 18.53 s; cut-outs wrong size/shape at 7.37, 9.50, 17.77 s). Iterate render -> frame compare -> fix; permanent regress checks + LESSONS.md entries; answer the review.
2. SECOND: OVERLAY LAYOUTS. Overlay clips in various formats: the 3-pane layout we had before, a rectangle covering 1/3 of the screen, plus other layouts found in the templates. Detect them in templates and render them from Daxton's clips.
3. ONLY AFTER 1 and 2 ARE DONE: a simpler upload/replace-clips page (pick template, see slots, upload videos, auto-assign with manual swap, Render); desktop + phone; UI 3 and /classic keep working; tests pass.

Commit and push to `claude` after each improvement.

Cloud sessions: read this file first; it replaces earlier priorities.
