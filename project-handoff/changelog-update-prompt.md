# Changelog update prompt (repeatable)

Paste this into Claude Code on the repo when there is new work to log:

> Update `portfolio/CHANGELOG.md`. Read `git log --date=short` on branch `claude` and on `iterate-dec4-claude` (and
> any newer `iterate-*` branch) since the newest entry here, plus `CLOUD_LOG.md` and `iterations/PROGRESS.md`. Add one
> dated entry per day with Added / Fixed / Tried and reverted, each line with its short commit hash. Only use numbers
> from real output in the repo (scores.json, test logs). Mark anything not re-run as "in repo, not re-tested". Add new
> problems to "Still broken" with where they were found. Plain, simple words. Do not touch REFLECTION.md or the AI tool
> ratings.

## The workflow around the prompt

1. Pull the latest branches: `git fetch origin`.
2. Paste the prompt above into Claude Code in the repo folder.
3. Check every new line against its commit (`git show <hash>`) and the numbers against the files they cite. Remove anything you cannot point to.
4. Commit as "changelog: <what changed>" on your working branch (never `main`).

Used for real: the iteration-run entry in [changelog.md](changelog.md) was added this way, with the short commit hash on every line.
