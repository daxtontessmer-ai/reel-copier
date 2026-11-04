# ORGANIZE_OUTPUTS (Daxton, Nov 3 2026) - standing rule

Daxton wants every video in ONE easy-to-click folder at the top level.

From now on, every finished render, every compare/side-by-side, and every original target
must ALSO be copied into a top-level `ALL VIDEOS/` folder in this repo (flat, no subfolders
except carousel slides). Keep the originals where tools expect them; ALL VIDEOS holds copies.

Naming scheme:
- `ORIGINAL - <reelId>.mp4`
- `REMAKE - <reelId> - <phase/short label>.mp4`
- `SIDE BY SIDE - <reelId> - <phase/short label>.mp4`
- Newest version of each Reel: prefix `NEWEST - ` (remove the prefix from the older one when superseded).
- Carousel slides: `ALL VIDEOS/Carousel <reelId> slides/slide NN.jpg`

Rules: skip temp/intermediate/cache clips (plates, renders/tmp, .venv, __pycache__); skip exact
duplicates by hash; keep `ALL VIDEOS/README.txt` with one line per file describing it.
Backfill: copy all older existing renders/compares/originals into ALL VIDEOS now.
Make it permanent: have the one-command pipeline (auto-proof) write into ALL VIDEOS automatically,
and add a check that fails if a finished render is missing from ALL VIDEOS.
