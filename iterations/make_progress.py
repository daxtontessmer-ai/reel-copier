#!/usr/bin/env python3
"""Build iterations/progress.html from what is already in iterations/ (PROGRESS.md + every NNN/scores.json).

  python3 iterations/make_progress.py

Self-contained: the chart is inline SVG and the before/after images are embedded, so the file opens offline.
Nothing here measures anything; every number is read from files score.py wrote.
"""
import base64
import html
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))

PART_NAMES = {
    "rebuild_cuts": "Rebuild: cuts on the same frames", "rebuild_ssim": "Rebuild: picture match (SSIM)",
    "rebuild_text": "Rebuild: words read back (OCR)", "rebuild_audio": "Rebuild: audio lined up",
    "own_cuts": "Own clips: cuts on the beat", "own_motion": "Own clips: motion feel",
    "own_look": "Own clips: light and colour", "own_caption_place": "Own clips: caption in the same place",
    "own_words": "Own clips: typed words readable", "own_audio": "Own clips: audio lined up",
    "own_checks": "Own clips: app's own checks pass", "own_ssim": "Own clips: overall picture match",
}


def rows():
    out = []
    for line in open(os.path.join(HERE, "PROGRESS.md"), encoding="utf-8"):
        m = re.match(r"\|\s*\[(\d{3})\]\([^)]*\)\s*\|(.*)\|\s*$", line)
        if not m:
            continue
        cells = [c.strip() for c in m.group(2).split("|")]
        n = m.group(1)
        sc_path = os.path.join(HERE, n, "scores.json")
        sc = json.load(open(sc_path)) if os.path.exists(sc_path) else {}
        out.append({"n": n, "time": cells[0], "change": cells[1], "fidelity": float(cells[2]),
                    "judge": float(cells[3]) if cells[3] not in ("", "-") else None, "metrics": cells[4],
                    "kept": cells[5], "scores": sc})
    return out


def best_of(rs):
    kept = [r for r in rs if r["kept"].startswith("kept") or r["n"] == "000"]
    return max(kept, key=lambda r: (r["fidelity"], r["n"]))


def chart(rs, W=900, H=320):
    pl, pr, pt, pb = 46, 16, 18, 40
    n = len(rs)
    xs = [pl + (W - pl - pr) * (i / max(1, n - 1)) for i in range(n)]
    y = lambda v: pt + (H - pt - pb) * (1 - v / 10.0)
    g = []
    for v in range(0, 11, 2):
        g.append(f'<line x1="{pl}" x2="{W - pr}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="#ffffff14"/>'
                 f'<text x="{pl - 8}" y="{y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    step = max(1, n // 14)
    for i, r in enumerate(rs):
        if i % step == 0 or i == n - 1:
            g.append(f'<text x="{xs[i]:.1f}" y="{H - pb + 18}" text-anchor="middle">{r["n"]}</text>')
    for key, col in (("fidelity", "#f58529"), ("judge", "#a78bfa")):
        pts = [(xs[i], y(r[key])) for i, r in enumerate(rs) if r[key] is not None]
        g.append('<polyline fill="none" stroke="%s" stroke-width="2.5" points="%s"/>'
                 % (col, " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)))
        for i, r in enumerate(rs):
            if r[key] is None:
                continue
            rev = r["kept"].startswith("reverted")
            g.append(f'<circle cx="{xs[i]:.1f}" cy="{y(r[key]):.1f}" r="4.5" fill="{"#000" if rev else col}" '
                     f'stroke="{col}" stroke-width="2"><title>{r["n"]} {key}: {r[key]}'
                     f'{" (reverted)" if rev else ""}</title></circle>')
    g.append(f'<text x="{W / 2}" y="{H - 4}" text-anchor="middle">iteration</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Copy Fidelity and Judge score per '
            f'iteration">{"".join(g)}</svg>')


def img64(path):
    if not os.path.exists(path):
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(open(path, "rb").read()).decode()


def fmt1(v):
    return "-" if v is None else f"{v:.1f}"


def build():
    rs = rows()
    best = best_of(rs)
    first = next((r for r in rs if os.path.exists(os.path.join(HERE, r["n"], "compare.jpg"))), None)
    base = rs[0]
    e = html.escape
    n_kept = sum(r["kept"].startswith("kept") for r in rs)
    n_rev = sum(r["kept"].startswith("reverted") for r in rs)

    table = "".join(
        f'<tr class="{"rev" if r["kept"].startswith("reverted") else ""}"><td><a href="{r["n"]}/notes.md">{r["n"]}</a>'
        f'</td><td>{e(r["time"])}</td><td>{e(r["change"])}</td><td class="num">{r["fidelity"]:.2f}</td>'
        f'<td class="num">{fmt1(r["judge"])}</td>'
        f'<td><span class="tag {"ok" if r["kept"].startswith("kept") else "bad" if r["kept"].startswith("reverted") else ""}">'
        f'{e(r["kept"])}</span></td></tr>' for r in rs)

    bp, fp = best["scores"].get("parts", {}), base["scores"].get("parts", {})
    parts = "".join(
        f'<tr><td>{e(PART_NAMES.get(k, k))}</td><td class="num">{fp.get(k, 0):.2f}</td>'
        f'<td class="num">{(first or base)["scores"].get("parts", {}).get(k, 0):.2f}</td>'
        f'<td class="num">{bp.get(k, 0):.2f}</td>'
        f'<td><div class="bar"><i style="width:{100 * bp.get(k, 0):.0f}%"></i></div></td></tr>' for k in PART_NAMES)

    before_img = img64(os.path.join(HERE, first["n"], "compare.jpg")) if first else ""
    after_img = img64(os.path.join(HERE, best["n"], "compare.jpg"))

    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Reel Copier: iteration progress</title>
<style>
:root{{--ink:#fff;--panel:#121212;--grad:linear-gradient(90deg,#f58529,#dd2a7b,#8134af);--tag:linear-gradient(135deg,#dd2a7b33,#8134af33);--tagb:#dd2a7b66}}
*{{box-sizing:border-box}}
body{{margin:0;background:radial-gradient(circle at 30% 0%,#3b0764,#000 60%) fixed;font:15px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text",system-ui,sans-serif;color:var(--ink)}}
.top{{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:12px;padding:12px 20px;background:#000a;backdrop-filter:blur(14px);border-bottom:1px solid #ffffff10}}
.logo{{font-weight:800;font-size:21px;background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent}}
.top span{{color:#aaa;font-size:14px}}
main{{max-width:1100px;margin:0 auto;padding:22px 18px 60px}}
h1{{font-size:28px;margin:6px 0 4px}} h2{{font-size:19px;margin:0 0 12px}}
.sub{{color:#bbb;margin:0 0 18px}}
.sheet{{background:#151515;border-radius:22px;padding:18px 20px 22px;border:1px solid #ffffff0d;margin:16px 0}}
.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}}
.stat{{background:var(--tag);border:1px solid var(--tagb);border-radius:16px;padding:12px 14px}}
.stat b{{display:block;font-size:26px}} .stat small{{color:#ddd}}
svg text{{fill:#aaa;font-size:12px}}
.legend{{display:flex;gap:18px;font-size:13px;color:#ccc;margin-top:6px}}
.legend i{{display:inline-block;width:14px;height:4px;border-radius:2px;margin-right:6px;vertical-align:middle}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid #ffffff10;vertical-align:top}}
th{{color:#aaa;font-weight:600}} td.num{{text-align:right;font-variant-numeric:tabular-nums}}
tr.rev td{{color:#999}}
a{{color:#f9a8d4}}
.tag{{background:var(--tag);border:1px solid var(--tagb);border-radius:14px;padding:3px 9px;font-size:12px;white-space:nowrap}}
.tag.ok{{border-color:#4ade8066;background:#4ade801a;color:#bbf7d0}}.tag.bad{{border-color:#f8717166;background:#f871711a;color:#fecaca}}
.bar{{background:#262626;border-radius:6px;height:8px;width:120px;overflow:hidden}}.bar i{{display:block;height:100%;background:var(--grad)}}
.seg{{display:flex;background:#1c1c1c;border-radius:14px;padding:3px;gap:2px;width:max-content;max-width:100%;margin-bottom:12px}}
.seg button{{border:0;background:transparent;color:#bbb;padding:7px 14px;border-radius:11px;cursor:pointer;font-size:13.5px;font-weight:600}}
.seg button.on{{background:#fff;color:#000}}
.viewer img{{width:100%;border-radius:14px;display:block;background:#000}}.viewer img[hidden]{{display:none}}
.note{{color:#aaa;font-size:13px;margin-top:8px}}
</style></head><body>
<div class="top"><div class="logo">reelcopier ✦</div><span>iteration run, Dec 4 2026, branch iterate-dec4</span></div>
<main>
<h1>Copy Fidelity, iteration by iteration</h1>
<p class="sub">Copy Fidelity is measured by <code>iterations/score.py</code> on the same benchmark every time
(formula in <a href="SCORING.md">SCORING.md</a>). The Judge score is Claude's own visual opinion of the copies,
not a measurement. Hollow dots are changes that were tried and reverted.</p>

<div class="stats">
<div class="stat"><small>Baseline (iteration {base["n"]})</small><b>{base["fidelity"]:.2f}</b><small>Judge {base["judge"] if base["judge"] is not None else "-"}</small></div>
<div class="stat"><small>Best (iteration {best["n"]})</small><b>{best["fidelity"]:.2f}</b><small>Judge {best["judge"] if best["judge"] is not None else "-"}</small></div>
<div class="stat"><small>Iterations logged</small><b>{len(rs)}</b><small>{n_kept} kept, {n_rev} reverted</small></div>
</div>

<div class="sheet"><h2>Both scores over time</h2>{chart(rs)}
<div class="legend"><span><i style="background:#f58529"></i>Copy Fidelity /10 (measured)</span><span><i style="background:#a78bfa"></i>Judge /10 (opinion)</span></div></div>

<div class="sheet viewer"><h2>Before and after</h2>
<div class="seg"><button class="on" data-k="a">best: iteration {best["n"]}</button>{f'<button data-k="b">first working copy: iteration {first["n"]}</button>' if first else ""}</div>
<img data-k="a" src="{after_img}" alt="Contact sheets at the best iteration: original frames on top, the copy below">
{f'<img data-k="b" src="{before_img}" alt="Contact sheets at the first working iteration" hidden>' if first else ""}
<p class="note">Each sheet is the app's own contact sheet: one frame per shot, original on top and the copy made
from Daxton's clips below (DeDAuufgn2C first, then DdttsZCqYA5). Iteration {base["n"]} has no sheet: both own-clip
jobs crashed (missing fonts), so iteration 001 is the first copy there is to show.</p></div>

<div class="sheet"><h2>What each part scored (0 to 1)</h2>
<table><tr><th>Part</th><th class="num">{base["n"]}</th><th class="num">{first["n"] if first else base["n"]}</th><th class="num">best ({best["n"]})</th><th></th></tr>{parts}</table></div>

<div class="sheet"><h2>Every iteration</h2>
<table><tr><th>Iter</th><th>Time (CT)</th><th>Change</th><th class="num">Fidelity</th><th class="num">Judge</th><th>Result</th></tr>{table}</table>
<p class="note">Full rows with key metrics: <a href="PROGRESS.md">PROGRESS.md</a>. Each iteration's folder has notes, scores and a comparison image.</p></div>
</main>
<script>
document.querySelectorAll('.seg button').forEach(b=>b.onclick=()=>{{
  document.querySelectorAll('.seg button').forEach(x=>x.classList.toggle('on',x===b));
  document.querySelectorAll('.viewer img').forEach(i=>i.hidden=i.dataset.k!==b.dataset.k);}});
</script>
</body></html>
"""
    open(os.path.join(HERE, "progress.html"), "w", encoding="utf-8").write(page)
    print("progress.html:", len(rs), "rows, best", best["n"], best["fidelity"])


if __name__ == "__main__":
    build()
