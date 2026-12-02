# Branches

Audited 2026-11-29, then updated 2026-11-30 after six retired branches were archived and their remote names removed. `origin/HEAD` is `main`. The live app is `claude`: `start.sh` fast-forwards that branch and serves `phase-16-cloud-1` at http://127.0.0.1:8616/. The Mac auto-pulls `claude` every 5 minutes. No history was rewritten.

Status was checked with `git merge-base --is-ancestor`, `git rev-list --count`, `git cherry` (patch-id, skips merge commits), and `gh pr list --state all`. "Merged into claude" means the tip is an ancestor of `origin/claude`, so the branch has no commit that `claude` does not already have.

## Keep

| Branch | Tip | Status | Recommendation |
| --- | --- | --- | --- |
| `claude` | `8013dba` (2026-11-25) | Live branch. 282 commits. | **Keep.** This is the served app. |
| `main` | `ca3f809` (2026-11-06) | Default branch. 7 commits ahead of `claude`, 114 behind. | **Keep.** Do not delete. A separate PR brings `claude` in. |
| `chatgpt` | `9ded3a4` (2026-11-07) | Merged into `claude` (ancestor, 0 ahead, 38 behind). Not an ancestor of `main` (76 ahead of `main`); those commits are already on `claude`. | **Keep for now.** See below. |
| `cursor/codespaces-reel-ui-97a2` | `3fb57e8` (2026-11-04) | Open PR. Not merged. | **Keep** while the PR is open. |
| `cursor/phone-remote-access-e126` | `c6eba8e` (2026-11-29) | Open PR #5. Not merged. | **Keep.** Not part of the archive. |
| `claude-sharp-ramanujan-lwrnzy` | `5807c07` (2026-11-13) | Unmerged portfolio package. | **Keep.** |

### `main`

`main` is not the live app. Its 7 commits that are not on `claude` are only the warehouse launcher from 2026-11-06 (`warehouse.py`, `index.html`, `README.md`, and the Creator page replaced by the two-pill landing). The app files under that launcher are the tree from `dd4b859` (2026-11-04, "Merge current app-latest build into main") plus those launcher edits. `claude` has moved on through 2026-11-25.

[Pull request #4](https://github.com/daxtontessmer-ai/reel-copier/pull/4) merges this history without rewriting it and leaves the warehouse launcher out of the resulting tree. The warehouse commits stay reachable from the `main` parent of that merge. Until that PR is merged, `main` stays the warehouse.

### `chatgpt`

Merged into `claude` at `3cba6a1` ("Merge origin/chatgpt into claude"), and the later tip `9ded3a4` is also an ancestor of `claude`. There is no unique commit left on the branch.

`AGENTS.md` still tells ChatGPT sessions to push `origin/chatgpt`, and the Mac can serve `chatgpt` instead of `claude`. Deleting the branch loses no commits, but it removes the name that workflow still uses. Delete it only after that workflow is retired.

### `cursor/codespaces-reel-ui-97a2`

Open pull request [#1](https://github.com/daxtontessmer-ai/reel-copier/pull/1), "Serve the Reel Copier UI from GitHub Codespaces", base `main`. One commit, `3fb57e8`. `git cherry origin/claude` marks it `+` (the patch is not in `claude`). GitHub reports the PR as conflicting, so it does not merge cleanly into current `main`. The commit adds a Codespaces devcontainer and serves the old pill UI.

Keep the branch while PR #1 is open. It is stale (2026-11-04). Close the PR before deleting the branch.

### `cursor/phone-remote-access-e126`

Open pull request [#5](https://github.com/daxtontessmer-ai/reel-copier/pull/5), "Open the app to the iPhone only when asked, with a password". Tip `c6eba8e` (2026-11-29). Not an ancestor of `claude`. Left untouched by the archive.

### `claude-sharp-ramanujan-lwrnzy`

Contains every commit on `main` (0 behind `main`) plus 3 commits that are on neither `main` nor `claude`:

- `132f29c` Add portfolio handoff package (diagram, site, how-to, test report, changelog)
- `3cd4463` Add 68 s captioned demo video
- `5807c07` Portfolio loop 1: setup check, rendering-progress frame, platform note

Those three commits add a `portfolio/` tree only. The other 7 commits ahead of `claude` are the warehouse commits already on `main`. This is unmerged work. Keep it until someone merges or deliberately drops the portfolio package.

## Archived on 2026-11-30

These six remote branches were deleted after their tips were recorded on [`Archive`](https://github.com/daxtontessmer-ai/reel-copier/tree/Archive) (`2f1ac9c`) and on lightweight tags. `git merge-base --is-ancestor <tip> origin/Archive` passed for every tip before the names were removed. None of them was the default branch (`main`) or protected.

`Archive` starts at `claude-loop`, so the root of that branch is still that tip. `master`, `cloud-snapshot`, and `ui3-creator` were already inside `claude-loop`. `cloud-1` and `claude-merged-main` were not. Each of the six tips is a parent of the commit that copied it under `archive/<branch>/`, and each folder is the full tip tree. The tips had no `node_modules`, `__pycache__`, `.cache`, `browser-previews`, or `.venv` paths, so nothing was dropped from those folders. See `archive/README.md` on `Archive`.

| Former branch | Tag | Tip | Folder |
| --- | --- | --- | --- |
| `master` | `archive/master` | `59cd4d05e873e45066beca3e56515136fc830630` | `archive/master/` |
| `cloud-snapshot` | `archive/cloud-snapshot` | `8c7b71c7068b4b899aa33e156d41183e56e57982` | `archive/cloud-snapshot/` |
| `cloud-1` | `archive/cloud-1` | `7fa6ece398a22d12a8598a43c065eadd8a4e9faa` | `archive/cloud-1/` |
| `ui3-creator` | `archive/ui3-creator` | `94c354a337f34155f2f8cdc3685c25df9a1beb2b` | `archive/ui3-creator/` |
| `claude-loop` | `archive/claude-loop` | `dc0ecd79ec92f09ff6d0ac87c9030473c86af655` | `archive/claude-loop/` |
| `claude-merged-main` | `archive/claude-merged-main` | `adad9ceb8349ec0e14bd9d40c965ae1692df5083` | `archive/claude-merged-main/` |

`claude`, `main`, `chatgpt`, `claude-sharp-ramanujan-lwrnzy`, and every `cursor/*` branch (open PRs #1, #3, #4, and #5) were left as they were.
