# Branches

Audited 2026-11-29 from `origin` after `git fetch`. Nothing here was deleted, and no history was rewritten. `origin/HEAD` is `main`. The live app is `claude`: `start.sh` fast-forwards that branch and serves `phase-16-cloud-1` at http://127.0.0.1:8616/. The Mac auto-pulls `claude` every 5 minutes.

Status was checked with `git merge-base --is-ancestor`, `git rev-list --count`, `git cherry` (patch-id, skips merge commits), and `gh pr list --state all`. "Merged into claude" means the tip is an ancestor of `origin/claude`, so the branch has no commit that `claude` does not already have.

## Keep

| Branch | Tip | Status | Recommendation |
| --- | --- | --- | --- |
| `claude` | `8013dba` (2026-11-25) | Live branch. 282 commits. | **Keep.** This is the served app. |
| `main` | `ca3f809` (2026-11-06) | Default branch. 7 commits ahead of `claude`, 114 behind. | **Keep.** Do not delete. A separate PR brings `claude` in. |
| `chatgpt` | `9ded3a4` (2026-11-07) | Merged into `claude` (ancestor, 0 ahead, 38 behind). Not an ancestor of `main` (76 ahead of `main`); those commits are already on `claude`. | **Keep for now.** See below. |
| `cursor/codespaces-reel-ui-97a2` | `3fb57e8` (2026-11-04) | Open PR. Not merged. | **Keep** while the PR is open. |
| `claude-sharp-ramanujan-lwrnzy` | `5807c07` (2026-11-13) | Unmerged portfolio package. | **Keep.** Only branch with unique unmerged work. |

### `main`

`main` is not the live app. Its 7 commits that are not on `claude` are only the warehouse launcher from 2026-11-06 (`warehouse.py`, `index.html`, `README.md`, and the Creator page replaced by the two-pill landing). The app files under that launcher are the tree from `dd4b859` (2026-11-04, "Merge current app-latest build into main") plus those launcher edits. `claude` has moved on through 2026-11-25.

[Pull request #4](https://github.com/daxtontessmer-ai/reel-copier/pull/4) merges this history without rewriting it and leaves the warehouse launcher out of the resulting tree. The warehouse commits stay reachable from the `main` parent of that merge. Until that PR is merged, `main` stays the warehouse.

### `chatgpt`

Merged into `claude` at `3cba6a1` ("Merge origin/chatgpt into claude"), and the later tip `9ded3a4` is also an ancestor of `claude`. There is no unique commit left on the branch.

`AGENTS.md` still tells ChatGPT sessions to push `origin/chatgpt`, and the Mac can serve `chatgpt` instead of `claude`. Deleting the branch loses no commits, but it removes the name that workflow still uses. Delete it only after that workflow is retired.

### `cursor/codespaces-reel-ui-97a2`

Open pull request [#1](https://github.com/daxtontessmer-ai/reel-copier/pull/1), "Serve the Reel Copier UI from GitHub Codespaces", base `main`. One commit, `3fb57e8`. `git cherry origin/claude` marks it `+` (the patch is not in `claude`). GitHub reports the PR as conflicting, so it does not merge cleanly into current `main`. The commit adds a Codespaces devcontainer and serves the old pill UI.

Keep the branch while PR #1 is open. It is stale (2026-11-04). Close the PR before deleting the branch.

### `claude-sharp-ramanujan-lwrnzy`

Contains every commit on `main` (0 behind `main`) plus 3 commits that are on neither `main` nor `claude`:

- `132f29c` Add portfolio handoff package (diagram, site, how-to, test report, changelog)
- `3cd4463` Add 68 s captioned demo video
- `5807c07` Portfolio loop 1: setup check, rendering-progress frame, platform note

Those three commits add a `portfolio/` tree only. The other 7 commits ahead of `claude` are the warehouse commits already on `main`. This is unmerged work. Keep it until someone merges or deliberately drops the portfolio package.

## Delete — merged into `claude`

The tip of each branch below is an ancestor of `origin/claude`. Deleting the branch name does not lose commits. `cloud-1` and `claude-loop` are not ancestors of `main` yet; their commits stay reachable from `claude`, and they reach `main` when the sync PR merges.

| Branch | Tip | Ahead of `claude` | Also in `main`? | Why it is safe to delete |
| --- | --- | --- | --- | --- |
| `master` | `59cd4d0` (2026-10-30) "Log Layer 13 session" | 0 (235 behind) | Yes | Old line. `origin/HEAD` is `main`, not `master`. |
| `cloud-snapshot` | `8c7b71c` (2026-11-02) "UI: pill per template with dropdown sections" | 0 (229 behind) | Yes | Ancestor of both `claude` and `main`. |
| `cloud-1` | `7fa6ece` (2026-11-04) DZ0du caption-band OCR | 0 (121 behind) | No (1 commit not in `main`) | That commit is in `claude`. Merged by `de801e0` ("Merge cloud-1 into claude", claude's side kept). |
| `ui3-creator` | `94c354a` (2026-11-04) "UI 3 Creator is the main page" | 0 (117 behind) | Yes | Merged to `main` as pull request #2 (`3a406cb`). |
| `claude-loop` | `dc0ecd7` (2026-11-05) "leftover local changes before switching to claude" | 0 (112 behind) | No (2 commits not in `main`) | Both of those commits are in `claude`. |

## Delete — orphaned

### `claude-merged-main`

Not an ancestor of `claude` or of `main`. One commit is not in `claude`: merge `adad9ce` (2026-11-04), "Merge cloud-1 into claude". Its parents are `3a406cb` (already in both histories) and `7fa6ece` (`cloud-1`, already in `claude`). `git cherry` reports no unique non-merge patch.

`claude` already has its own merge of the same `cloud-1` tip, `de801e0`, which kept `claude`'s conflict resolution (generated DZ0du glyph PNGs stay removed). `adad9ce` is an earlier, superseded resolution of that same merge. Delete the branch. The two parent commits remain on `claude` and `main`.
