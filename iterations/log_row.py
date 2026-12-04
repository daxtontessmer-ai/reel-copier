#!/usr/bin/env python3
"""Append one row to iterations/PROGRESS.md from iterations/NNN/scores.json.

  python3 iterations/log_row.py NNN "change in plain words" kept|reverted|baseline
"""
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
HEAD = ("| Iter | Time (CT) | Change | Copy Fidelity /10 | Judge /10 (AI opinion) | Cuts F1 | Events F1 | "
        "Layout SSIM | Colour dE | Motion rho | Checks | Render s | Gate | Result |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")


def main():
    it, change, result = sys.argv[1], sys.argv[2], sys.argv[3]
    s = json.load(open(os.path.join(HERE, it, "scores.json")))
    t = datetime.now(ZoneInfo("America/Chicago")).strftime("%b %d %H:%M")
    g = s.get("originals_gate", {})
    row = (f"| {it} | {t} | {change} | **{s['copy_fidelity']:.2f}** | {s.get('judge', {}).get('score', '-')} | "
           f"{s['cuts']['f1']:.3f} | {s['events']['f1']:.3f} | {s['layout_ssim']['mean']:.3f} | "
           f"{s['colour']['mean_deltaE']:.1f} | {s['motion']['spearman']:.2f} | "
           f"{s['checks']['passed']}/{s['checks']['total']} | {s.get('render_seconds')} | "
           f"{'PASS' if g.get('pass') else 'FAIL'} | {result} |\n")
    s["iteration"], s["change"], s["result"], s["logged_ct"] = it, change, result, t
    json.dump(s, open(os.path.join(HERE, it, "scores.json"), "w"), indent=1)
    p = os.path.join(HERE, "PROGRESS.md")
    if not os.path.isfile(p):
        with open(p, "w") as f:
            f.write("# Progress: Reel Copier copy fidelity, Dec 4 run\n\n"
                    "Benchmark and formula: [SCORING.md](SCORING.md). Each row links to its folder. "
                    "Copy Fidelity is measured by `score.py`; Judge is Claude's own opinion from the frames.\n\n" + HEAD)
    with open(p, "a") as f:
        f.write(row.replace(f"| {it} |", f"| [{it}]({it}/notes.md) |", 1))
    print(row)


if __name__ == "__main__":
    main()
