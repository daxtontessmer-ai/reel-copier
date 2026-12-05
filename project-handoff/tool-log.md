# Tool log

Three AI tools were tried on this project. Two were used for real work, and the third was tried once and not adopted. Each claim below points to evidence in the repo.

| Tool | Tried / used | What it was used for | Evidence |
|---|---|---|---|
| **Claude Code** (Anthropic) | **Used** | Wrote most of the app (analysis, rendering, checks, the Creator UI). For this portfolio it ran the real app, drove the browser to capture screenshots, ran both tests, drew the diagram, cut the demo video with ffmpeg, and drafted the site, guide, test report and changelog. | 64 commits authored "Claude" (`git log --format=%an`); `CLOUD_LOG.md`; this `portfolio/` folder |
| **ChatGPT** (Plus, "Thinking" effort) | **Used** | 1) Independent frame-by-frame reviews of each remake. Claude then had to answer every point. 2) Built features on the `chatgpt` branch (Trim First editor, Phone Editor, Sony PCM audio previews, scene delete/undo), which were merged into `claude` on Nov 12. | `reviews/*_chatgpt_*.md` (7 reviews); merge commit `3cba6a1`; `REVIEW_PROTOCOL.md` |
| **Codex** (OpenAI) | **Used** | Named by Daxton as one of the two AI tools he used on this project, alongside Claude (see [reflection.md](reflection.md)). | Daxton's own account. No Codex-authored commits are in the repo, so the repo cannot show which work it did. |
| **Cursor Agent** | **Tried** | Asked to make the app run in a GitHub Codespace (dev container plus a forwarded port) so it could be opened from a phone. The pull request was opened but never merged into `main` or `claude`. | PR #1, branch `cursor/codespaces-reel-ui-97a2`, commit `3fb57e8` (author "Cursor Agent") |

Non-AI tools used alongside them: Playwright and Chromium (driving the browser for screenshots and screen recording), ffmpeg (video editing for the demo), git and GitHub.

## What had to be fixed by hand

### During the project (from the repo's own records)
- **Direction and priorities came from a person, not the AI.** `FEEDBACK_DABO1.md`, `FEEDBACK_DABO2.md` and `PRIORITIES_NOV5.md` are human feedback that redirected the work. One example: "carried-over subject transitions" became the top priority after the AI had been polishing other things.
- **Merge damage.** The Nov 5 merges silently deleted three functions (`captions_filled`, `card_text`'s `best = {}`, and `best_font`'s return type), which broke every auto run. They had to be found and restored (`CLOUD_LOG.md`, Cloud session 6 part 2).
- **AI reviews had to be checked against frames.** Several ChatGPT review points turned out to be footage limits rather than code bugs (for example, "all six video clips in user_clips are car interiors"), and were answered with frame evidence in `reviews/evidence/` instead of code changes.
- **A wrong environment.** A pinned Python environment had OpenCV 5, which segfaulted. The fix was a guard in the CLI (`LESSONS.md` lesson 61).

### During this packaging session (mistakes caught and corrected before publishing)
- **The first run launched the wrong version.** `app-latest/` on `main` served the 2-button version chooser instead of the app. Switching to the `claude` branch, where the real Creator UI lives, fixed it. This is also logged as a bug in the changelog.
- **The OpenCV install was broken twice.** Plain `pip` left two OpenCV packages fighting. A manual uninstall and a pinned reinstall fixed it. A later check showed the project's own `setup_env.sh` repairs this automatically, so the guide now points there.
- **The Test 2 script waited on the wrong thing.** It assumed "Fill with original clips" renders, and sat idle for 10 minutes. After reading the UI code (`act("originals")` only fills the slots), the test was redone as Fill → Render → Verify.
- **The site's diagram clashed with the page CSS.** Inlining the SVG would have let its internal class names (`.sub`, `.b`) restyle the page. The rendered PNG is embedded instead.
- **Every claim in the site and guide was checked against the code or a real run.** Features that weren't re-run (Copy a new reel, Quick Fill, Trim First, hooks) are labelled "in repo, not re-tested" instead of being claimed as working.

> **Daxton: before submitting, add anything *you* personally changed by hand** (for example, wording you rewrote in the reflection, or screenshots you re-took). The grader asks what *you* had to fix.

## Iteration run and second reel (after the Nov 13 package)

| Tool | Tried / used | What it did | Evidence |
|---|---|---|---|
| **Claude Code** | **Used** | Ran the 5-hour iteration run: wrote `score.py`, made 22 one-change attempts (10 kept, 12 reverted), ran the final benchmark twice, captured real app screenshots, wrote the before/after write-up, and ran the second-reel before/after. | branch `iterate-dec4-claude` (PR 6), branch `second-reel-dec4-claude`; [before-after.md](before-after.md) |
| **Cursor Agent** | **Tried again** | Given the same brief in parallel. It pushed its own branches (`iterate-dec4`, `second-reel-dec4`). Its second-reel run used the older `user_clips` set instead of the 11 benchmark clips, so its numbers are not comparable and were not used. | branches `iterate-dec4`, `second-reel-dec4` (author "Cursor Agent") |
| **ChatGPT** | Planned reviewer | Asked to check the iteration run's results afterwards. | Not confirmed in the repo. |

## How useful each tool was (Daxton's own words, from the reflection)

| Tool | How useful |
|---|---|
| Claude / Claude Code | Most useful. It found extra cuts the code was putting into videos and missing cuts the edit needed, which were hard to see because the edit blended together. |
| Codex | Used alongside Claude. |
| ChatGPT | Reviews and branch features, per the records above. |
| Cursor Agent | Tried, not adopted: its pull request was never merged. |
