# Reel Copier: project handoff package

**Reel Copier** copies the *edit* of a finished reel (every cut, caption position, zoom and the song) into a template, then rebuilds that same edit from your own clips and words. It runs locally, with no cloud AI calls.

Everything below is real: screenshots and footage were captured from the running app, and the test results are copied exactly from the app's output (Nov 13, 2026, branch `claude` @ `5f3a46e`).

| # | Deliverable | Open it |
|---|---|---|
| 1 | **Visual:** how-it-works diagram | [diagram/how-it-works.png](diagram/how-it-works.png) · [SVG](diagram/how-it-works.svg) |
| 2 | **One-page interactive website** (single HTML file: audience tabs, expandable status lists, saved checklist, theme toggle) | [website/index.html](website/index.html) |
| 3 | **How-to guide** (8 real screenshots, troubleshooting, FAQ) | [guide/HOW_TO.md](guide/HOW_TO.md) |
| 4 | **Demo video** (captions, animated transitions) | [video/reel-copier-demo.mp4](video/reel-copier-demo.mp4) · [captions .srt](video/reel-copier-demo.srt) · [what's in it](video/README.md) |
| 5 | **Proof it works:** 2 real tasks with steps, expected, actual, pass/fail and screenshots | [tests/TEST_REPORT.md](tests/TEST_REPORT.md) |
| 5b | **Changelog:** added / fixed / still broken | [CHANGELOG.md](CHANGELOG.md) |
| 6 | **AI tools log:** 3 tried, 2 used, what was fixed by hand | [AI_TOOLS_LOG.md](AI_TOOLS_LOG.md) |
| 7 | **Reflection** (282 words) | [REFLECTION.md](REFLECTION.md) |
| – | Raw evidence: output files from the test runs | [evidence/](evidence/) |
| 8 | **5-hour iteration run:** chart of both scores, table, before/after viewer | [../iterations/progress.html](../iterations/progress.html) |
| 9 | **Before and after** on the first reel with Daxton's own clips (real numbers, frames, app screenshots) | [../iterations/BEFORE_AFTER.md](../iterations/BEFORE_AFTER.md) · [every row](../iterations/PROGRESS.md) |

Items 1 to 7 are **documented at `5f3a46e`** (Nov 13). They were not re-run on the iteration-run code, so they do not show its
changes. Items 8 and 9 come from the 5-hour iteration run on branch `iterate-dec4-claude`.

![How Reel Copier works](diagram/how-it-works.png)

## Results at a glance

| Test | Result | Key numbers |
|---|---|---|
| 1 · Auto-make a reel from my clips and words | ✅ PASS (1 defect found) | 109.8 s render, 12/12 self-checks PASS, 1 extra word dropped |
| 2 · Rebuild from original clips, then Verify | ✅ PASS | 10/10 cuts at 0-frame error, SSIM 0.989 mean, audio lag 0 ms |

## Viewing tips
- On GitHub, the Markdown files render with their images. To use the interactive website, download `website/index.html` and open it in a browser. It's fully self-contained, with images embedded.
- The website is also a local `index.html` hub: open [index.html](index.html) after cloning.

## Daxton's notes on the 5-hour iteration run

- What I thought of the run and the result: [DAXTON INPUT]
- How useful each AI tool was this time (rating and why): [DAXTON INPUT]
- What I fixed or changed by hand: [DAXTON INPUT]
