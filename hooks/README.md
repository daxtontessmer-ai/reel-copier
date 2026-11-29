# Hook library

The first 1–3 seconds decide whether someone keeps watching. This folder is the library of hooks the copier can
put on any reel. Two kinds:

- **Word hooks** (`words.json`): lines that go on screen from the first frame. There are three sources:
  - *starter* lines written for travel, discomfort and real-connection content
  - lines you add yourself
  - each copied reel's own opening words, kept as *reference* (look at what they do, then write your own version)
- **Video hooks** (`video/index.json`): the opening of every copied template, measured. That's its cuts, pace,
  whether it starts on words or on the picture, and any subject reveals, speed ramps, whips or picture-in-picture.
  Each one has labels and tips. Any of them can be rendered with your clips and put in front of another reel.

The library grows by itself. Every time a new reel is copied into a template, `hooks build` measures its opening
and files its words.

## Hook styles (word hooks)

| style | what it does | example |
|---|---|---|
| curiosity | opens a question the viewer needs answered | "Nobody told me this part about traveling alone" |
| story | drops them into the middle of something | "Day 3 with no plan and no phone signal" |
| stakes | says why this matters | "If I'd stayed in the car I'd have missed all of it" |
| contrarian | pushes against what they believe | "Comfort is ruining your travel" |
| pov | puts the viewer in it | "POV: you have no idea where you're sleeping tonight" |
| question | asks something they can't help answering | "Would you sleep here?" |
| challenge | dares them | "Say yes to the next weird invite. I dare you" |
| list | promises a count, so they stay to the end | "3 things I learned sleeping in a truck" |
| confession | honest first | "I almost turned around here" |

How the line goes on screen (`remake/hooks.py add_text_hook`):
- **Timing:** from frame 0, for as long as it takes to read (3.3 words/s, between 1.5 and 4 s).
- **Look:** white with a solid black outline, so it reads over sky, snow or a dark car alike. The size is about
  8.5 % of the frame's short side, wrapped to at most 3 lines.
- **Place:** in the top band, or the middle when the template's own words already use the top. On vertical reels
  it stays out of the top 12 % and bottom 22 % (the app's header, caption and buttons).

## Commands (from `phase-16-cloud-1/`)

```sh
python3 reelcopier16.py hooks list                                    # every word hook + video hook
python3 reelcopier16.py hooks add "Would you sleep here?" --style question --why "place + yes/no"
python3 reelcopier16.py hooks remove would-you-sleep-here
python3 reelcopier16.py hooks build                                   # re-measure every template's opening
python3 reelcopier16.py hooks analyze DZ-InDltsgq                      # one template's hook, as JSON
python3 reelcopier16.py hooks extract DZ-InDltsgq -o renders/dzin_hook # its opening as its own template

# a reel with a hook
python3 reelcopier16.py auto DboTvwWBLWT ../user_clips --hook "Would you sleep here?"
python3 reelcopier16.py auto DboTvwWBLWT ../user_clips --hook would-you-sleep-here      # by id
python3 reelcopier16.py auto DboTvwWBLWT ../user_clips --hook-video DZ-InDltsgq        # DZ-In's opening in front
python3 reelcopier16.py auto DboTvwWBLWT ../user_clips --hook-video DZ-InDltsgq --hook "Wait for the view"
```

With `--hook-video`, the other template's opening is rendered with the same clips and joined in front. It's
scaled to fill the reel's frame (cropped, never stretched), and the two audio tracks crossfade over 0.12 s. Any
`--hook` line goes on that opening, so it is on screen from the very first frame.

## Checks (in every render's report)

- `hook_drawn`: the line is on screen while it should be and gone after. It measures white letters against a black rim in the hook's box.
- `hook_readable`: the line is up long enough to read, at 3.3 words/s plus a little slack.
- `hook_joined`: the joined file is as long as the hook plus the reel, and the hook's own render passed its checks.

`tests/test_hooks.py` (28 expectations) also feeds the checks bad inputs that must fail: a missing hook, a hook
left on screen too long, an unreadably fast line, and a caption under a forced top hook.
