#!/bin/sh
# One benchmark run: the first reel the app copied (DboTvwWBLWT) filled with Daxton's own clips, scored.
#   sh iterations/bench.sh NNN [CLIPS_DIR]
# Writes the heavy files to $BENCH_OUT/NNN (outside git) and the small evidence to iterations/NNN/.
# CLIPS_DIR (default ../bench_clips): Daxton's 11 camera clips, shrunk with the command in SCORING.md.
set -e
iter="$1"
here=$(cd "$(dirname "$0")/.." && pwd)
clips="${2:-$here/../bench_clips}"
out="${BENCH_OUT:-$here/../bench_out}/$iter"
dst="$here/iterations/$iter"
tid=DboTvwWBLWT
mkdir -p "$out" "$dst"
cd "$here/phase-16-cloud-1"
PY=$(sh setup_env.sh)
rm -rf "$out/auto"
# the originals gate (same template, the reel's own footage) runs next to the own-clips render
( "$PY" regress.py "$tid" --work "${BENCH_OUT:-$here/../bench_out}/regress_work" --no-ocr > "$out/regress.log" 2>&1;
  cp "${BENCH_OUT:-$here/../bench_out}/regress_work/$tid/regress.json" "$out/regress.json" ) &
gate=$!
t0=$(date +%s)
RC_NO_PUBLISH=1 "$PY" reelcopier16.py auto "$tid" "$clips" -o "$out/auto" > "$out/auto.log" 2>&1 || echo "auto exit status $? (a self-check failed or the render broke)" >> "$out/auto.log"
t1=$(date +%s)
wait $gate || true
echo "auto wall seconds: $((t1 - t0))" >> "$out/auto.log"
"$PY" "$here/iterations/score.py" --ref "$here/targets/$tid.mp4" --render "$out/auto/reel.mp4" \
  --template "templates/$tid" --report "$out/auto/report.json" --regress "$out/regress.json" \
  --out "$dst/scores.json"
# small evidence: the app's own contact sheet (original row over yours) and a short side-by-side clip
ffmpeg -nostdin -v error -y -i "$out/auto/contact.jpg" -q:v 5 "$dst/contact.jpg"
ffmpeg -nostdin -v error -y -i "$here/targets/$tid.mp4" -i "$out/auto/reel.mp4" -filter_complex \
  "[0:v]scale=-2:270,setsar=1,fps=24[a];[1:v]scale=-2:270,setsar=1,fps=24[b];[a][b]hstack=2[v]" \
  -map "[v]" -map 1:a? -c:v libx264 -crf 30 -preset medium -pix_fmt yuv420p -c:a aac -b:a 64k -shortest \
  "$dst/side_by_side.mp4"
cp "$out/auto/report.md" "$dst/app_report.md"
sed -i "s#$here#<repo>#g; s#$clips#<bench_clips>#g" "$dst/app_report.md"
