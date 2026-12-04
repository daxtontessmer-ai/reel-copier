#!/usr/bin/env python3
"""Write iterations/NNN/notes.md from scores.json plus the words given here.

  python3 iterations/notes.py NNN PREV "title" "what changed" "why" COMMIT kept|reverted ["extra notes"]
PREV is the iteration the change is compared with (the best kept one before it).
"""
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))


def load(i):
    return json.load(open(os.path.join(HERE, i, "scores.json")))


def row(name, a, b, fmt="{:.3f}"):
    return f"| {name} | {fmt.format(a)} | {fmt.format(b)} |\n"


def main():
    it, prev, title, what, why, commit, result = sys.argv[1:8]
    extra = sys.argv[8] if len(sys.argv) > 8 else ""
    s, p = load(it), load(prev)
    now = datetime.now(ZoneInfo("America/Chicago")).strftime("%b %d, %Y %H:%M CT")
    t = f"# Iteration {it}: {title}\n\n"
    t += f"- **Result:** {result.upper()}. Copy Fidelity {p['copy_fidelity']:.2f} -> **{s['copy_fidelity']:.2f}** (vs iteration {prev}).\n"
    t += f"- **Judge (AI opinion):** {p.get('judge', {}).get('score', '-')} -> **{s.get('judge', {}).get('score', '-')}** / 10. {s.get('judge', {}).get('reason', '')}\n"
    t += f"- **Code commit:** `{commit}` (the benchmark ran on this code). Logged {now}.\n\n"
    t += f"## What changed\n\n{what}\n\n## Why\n\n{why}\n\n"
    if extra:
        t += f"## Notes\n\n{extra}\n\n"
    t += f"## Measurements (iteration {prev} -> {it})\n\n| part | {prev} | {it} |\n|---|---|---|\n"
    t += row("Copy Fidelity /10", p["copy_fidelity"], s["copy_fidelity"], "{:.2f}")
    for k in ("cuts", "events", "audio", "layout", "colour", "motion", "clean", "checks", "variety"):
        t += row(f"sub-score: {k}", p["subscores"][k], s["subscores"][k])
    t += f"| cuts matched / missing / extra | {p['cuts']['matched_1fr']} / {len(p['cuts']['missing'])} / {len(p['cuts']['extra'])} | {s['cuts']['matched_1fr']} / {len(s['cuts']['missing'])} / {len(s['cuts']['extra'])} |\n"
    t += row("layout SSIM mean", p["layout_ssim"]["mean"], s["layout_ssim"]["mean"])
    t += row("full SSIM mean (not scored)", p["ssim_full"]["mean"], s["ssim_full"]["mean"])
    t += row("colour Delta E (lower is better)", p["colour"]["mean_deltaE"], s["colour"]["mean_deltaE"], "{:.2f}")
    t += row("motion rank corr", p["motion"]["spearman"], s["motion"]["spearman"])
    t += row("motion log2 gap (lower is better)", p["motion"]["mean_abs_log2_ratio"], s["motion"]["mean_abs_log2_ratio"])
    t += f"| black / frozen frames | {p['clean']['black_frames']} / {p['clean']['frozen_frames']} | {s['clean']['black_frames']} / {s['clean']['frozen_frames']} |\n"
    t += f"| self-checks | {p['checks']['passed']}/{p['checks']['total']} | {s['checks']['passed']}/{s['checks']['total']} |\n"
    t += f"| audio lag ms / corr | {p['audio']['lag_ms']} / {p['audio']['corr']} | {s['audio']['lag_ms']} / {s['audio']['corr']} |\n"
    t += f"| render seconds (not scored) | {p.get('render_seconds')} | {s.get('render_seconds')} |\n"
    g = s.get("originals_gate", {})
    t += f"| originals gate | {'PASS' if p.get('originals_gate', {}).get('pass') else 'FAIL'} | {'PASS' if g.get('pass') else 'FAIL'} (SSIM {g.get('ssim_mean')}) |\n\n"
    t += ("## Evidence\n\n- [contact.jpg](contact.jpg): original row over the copy row (the app's contact sheet).\n"
          "- [side_by_side.mp4](side_by_side.mp4): original | copy, with sound.\n"
          "- [app_report.md](app_report.md): what the app put where. [scores.json](scores.json): every number.\n")
    if os.path.isfile(os.path.join(HERE, it, "ui.jpg")):
        t += "- [ui.jpg](ui.jpg): screenshot of the app after this change.\n"
    open(os.path.join(HERE, it, "notes.md"), "w").write(t)


if __name__ == "__main__":
    main()
