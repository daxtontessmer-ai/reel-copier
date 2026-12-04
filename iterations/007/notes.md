# Iteration 007: word hint in the editor tells the truth

- **Code commit measured:** `c889025` (scored 2026-12-04 07:34:08 UTC = 01:34 CT, Dec 4 2026)
- **Copy Fidelity:** 8.79 (iteration 006) → **8.79**
- **Judge (AI opinion, not measured):** 6.8 → **6.8**. Copies are the same as 006 (the change is in the editor page only). The word hint is now correct and easier to act on (ui_word_hint_before_after.jpg), but the Judge score rates the copies, so it does not move.
- **Kept or reverted:** kept

## What changed

web/ui3.html (the main editor at /): the hint under 'Your words' now lists the original's words in reading order (same rule as remake/auto.py reading_order), shows a live count of the words typed, and says 'more words are spread over its N lines' when the caption has 2 or more lines with more than one word on some line (iteration 002 made that true). 'extra words may be dropped' is only shown when it can still happen.

## Why

The old hint read 'with bro Loremaxxing before nerfes marriage us:' for DeDAuufgn2C (storage order, not reading order) and still warned that extra words may be dropped, which stopped being true at iteration 002. Both were known issues in portfolio/CHANGELOG.md. Tested in the running app (local, port 8616) with Playwright: old and new hint text read from the page, screenshots taken, no template file changed (git status clean). The benchmark does not use the editor page, so the scores are identical to 006, which also shows the scoring is repeatable. App tests: tests/test_editing_skills.py 38/39 pass; the one failure is its browser test, which needs Python Playwright (not installed in this environment).

## Measured parts (0 to 1)

| Part | Weight | 006 | 007 |
|---|---|---|---|
| Rebuild: cuts | 7 | 1.000 | 1.000 |
| Rebuild: SSIM | 8 | 0.916 | 0.916 |
| Rebuild: text (OCR) | 5 | 0.892 | 0.892 |
| Rebuild: audio | 5 | 1.000 | 1.000 |
| Own clips: cuts | 15 | 0.976 | 0.976 |
| Own clips: motion | 15 | 0.773 | 0.773 |
| Own clips: look (colour) | 10 | 0.722 | 0.722 |
| Own clips: caption place | 10 | 0.688 | 0.688 |
| Own clips: words readable | 10 | 1.000 | 1.000 |
| Own clips: audio | 5 | 1.000 | 1.000 |
| Own clips: self-checks | 5 | 1.000 | 1.000 |
| Own clips: SSIM | 5 | 0.746 | 0.746 |

## Key numbers

DeDA own: cuts 7/7 (+0 extra), motion 0.76, dE 12.6, caption IoU 0.65, words 1.00, checks 11/11  
Ddtt own: cuts 10/10 (+1 extra), motion 0.78, dE 6.7, caption IoU 0.72, words 1.00, checks 11/11  
DeDA rebuild: SSIM 0.9931/0.9913, text F1 1.0  
Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846

Job times (s): own_DeDAuufgn2C 250.1, rebuild_DeDAuufgn2C 278.1, own_DdttsZCqYA5 310.1, rebuild_DdttsZCqYA5 374.1

## Files

- `scores.json`: every measured number.
- `compare.jpg`: the app's contact sheets for both own-clip reels (original on top, copy below, one frame per shot).
- `ui_word_hint_before_after.jpg`: real screenshots of the editor page (local app, headless Chrome): the old hint, then the new hint on both templates after typing the benchmark words.
