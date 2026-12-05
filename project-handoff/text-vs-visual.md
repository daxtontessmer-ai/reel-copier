# Text vs visual: the same information two ways

The rubric asks to keep a **text** version and a **visual / interactive** version of the same information, and compare them.

| | Text version | Visual / interactive version |
|---|---|---|
| Files | [guide.pdf](guide.pdf) ([guide.html](guide.html), [guide.md](guide.md)), [test-report.md](test-report.md), [changelog.md](changelog.md) | [overview.html](overview.html) (tabs, expand/collapse lists, a saved checklist, a theme switch), [infographic.png](infographic.png), [how-it-copies.html](how-it-copies.html) (to-scale reel timeline), [progress.html](evidence/before-after-reel1/progress.html) (score chart, before/after slider) |
| Size | guide: about 1,400 words, 11 PDF pages, 8 screenshots | overview: about 1,850 words (most folded away until opened); infographic: about 300 words on one image |

## Lookup check: where each answer is

Claude checked where each answer sits in each version (searching the files, and opening the overview in a browser).

| Question a new user asks | Text (guide) | Visual (overview / infographic) |
|---|---|---|
| What address do I open? | Step 3, as a sentence with the command | Infographic "Under the hood" strip; overview "Get started" |
| How do I install it? | Step 2, exact command (`./setup_env.sh`) | Overview "Get started" (same command); infographic: not shown |
| What does Auto-make actually do? | Step 8, one paragraph | Infographic box 2 lists all 5 rules at a glance |
| Does it copy someone else's footage or words? | FAQ, first question | Infographic box 4 shows the PASS checks; overview "What" |
| What doesn't work yet? | Scattered (Troubleshooting, FAQ notes) | Overview "Not yet" list, one place, expandable |
| Does it run on Windows? | "Before you start": not tested | Not stated anywhere (omission) |
| What do I do when the page won't load? | Troubleshooting, expandable answer | Not covered (omission) |
| How good is the copy, in numbers? | [before-after.md](before-after.md) table | progress.html chart and slider show the climb 5.96 -> 7.92 faster |

## What this shows

- **Speed of finding:** the visual versions answer "what is it, does it work, what's missing" fastest (one image, one "Not yet" list). The text guide is faster for "what exactly do I type", because the commands sit in order.
- **Clarity:** the infographic makes the 4-stage flow clear in one look; the guide is clearer for anything with a sequence of steps or an error to fix.
- **Omissions:** the visual versions leave out troubleshooting and platform limits; the guide leaves out a single summary of what is not working yet.
- **Best context:** overview + infographic for a first look or a pitch; the guide (PDF) when sitting at the computer doing it; progress.html for showing improvement.

## Your own comparison [DAXTON INPUT]

The reflection asks you to compare them yourself. Suggested quick test: pick 3 questions above, time how long each takes you in the PDF vs the overview, and write the times here.

| Question | Seconds in guide.pdf | Seconds in overview.html | Which was clearer |
|---|---|---|---|
| [DAXTON INPUT] | | | |
| [DAXTON INPUT] | | | |
| [DAXTON INPUT] | | | |
