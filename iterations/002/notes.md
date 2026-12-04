# Iteration 002: split extra words into the caption's rows instead of dropping them

- **Code commit measured:** `3793394` (scored 2026-12-04 06:49:10 UTC = 00:49 CT, Dec 4 2026)
- **Copy Fidelity:** 8.19 (iteration 001) → **8.27**
- **Judge (AI opinion, not measured):** 6.0 → **6.2**. Same as 001, but the caption now shows all 8 words on two lines about as wide as the original's two lines, same font and size. The footage is still much darker than the bright outdoor originals.
- **Kept or reverted:** kept

## What changed

When the words file has more words than the caption has word boxes, `auto.apply_words` now splits the words into the caption's rows (new `_balance_lines`), each row about as long as the original row, and lays each row out as one line (the existing `_fill_by_lines`). The row-grouping code was moved into one helper (`_caption_rows`) that both use. Fewer words than boxes still go one word per box, as before.

## Why

Portfolio Test 1 (Nov 13) found that typing 8 words into DeDAuufgn2C's 7 word boxes silently dropped the 8th word ("hit"). In 001 the scorer saw the same: words readable 0.875 on DeDAu, missing ['hit']. It was the clearest single defect in the copy that a code change could fix.

## Measured parts (0 to 1)

| Part | Weight | 001 | 002 |
|---|---|---|---|
| Rebuild: cuts | 7 | 1.000 | 1.000 |
| Rebuild: SSIM | 8 | 0.764 | 0.764 |
| Rebuild: text (OCR) | 5 | 0.892 | 0.892 |
| Rebuild: audio | 5 | 1.000 | 1.000 |
| Own clips: cuts | 15 | 1.000 | 1.000 |
| Own clips: motion | 15 | 0.765 | 0.765 |
| Own clips: look (colour) | 10 | 0.315 | 0.315 |
| Own clips: caption place | 10 | 0.679 | 0.690 ▲ |
| Own clips: words readable | 10 | 0.938 | 1.000 ▲ |
| Own clips: audio | 5 | 1.000 | 1.000 |
| Own clips: self-checks | 5 | 1.000 | 1.000 |
| Own clips: SSIM | 5 | 0.713 | 0.713 |

## Key numbers

DeDA own: cuts 7/7 (+0 extra), motion 0.75, dE 31.9, caption IoU 0.66, words 1.00, checks 11/11  
Ddtt own: cuts 10/10 (+0 extra), motion 0.78, dE 18.8, caption IoU 0.71, words 1.00, checks 11/11  
DeDA rebuild: SSIM 0.9641/0.9434, text F1 1.0  
Ddtt rebuild: SSIM 0.9892/0.985, text F1 0.7846

Job times (s): own_DeDAuufgn2C 262.1, own_DdttsZCqYA5 304.1, rebuild_DeDAuufgn2C 320.1, rebuild_DdttsZCqYA5 402.1

## Files

- `scores.json`: every measured number.
- `compare.jpg`: the app's contact sheets for both own-clip reels (original on top, copy below, one frame per shot).
