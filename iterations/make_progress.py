#!/usr/bin/env python3
"""Build iterations/progress.html (one self-contained file) from every iterations/NNN/scores.json.

  python3 iterations/make_progress.py

The page: both scores over the iterations (line chart, hover for details, series on/off), a table of every
iteration (filter kept / reverted), and a before/after viewer (iteration 000 vs the best kept one: drag
slider over the contact sheets, plus the side-by-side clips). Images are embedded, so it opens offline.
"""
import base64
import glob
import html
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FID, JUD = "#e8711a", "#9b6ff0"      # validated (dataviz validate_palette.js, dark surface): orange, violet


def load():
    rows = []
    for p in sorted(glob.glob(os.path.join(HERE, "[0-9][0-9][0-9]", "scores.json"))):
        s = json.load(open(p))
        s["iteration"] = os.path.basename(os.path.dirname(p))
        rows.append(s)
    return rows


def b64(path):
    with open(path, "rb") as f:
        return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()


def chart(rows):
    W, H, L, R, T, B = 760, 300, 44, 20, 16, 40
    n = len(rows)
    xs = [L + (W - L - R) * (i / max(1, n - 1)) for i in range(n)]
    y = lambda v: T + (H - T - B) * (1 - v / 10.0)  # noqa: E731
    g = []
    for v in range(0, 11, 2):
        g.append(f'<line x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="grid"/>'
                 f'<text x="{L - 8}" y="{y(v) + 4:.1f}" class="ax" text-anchor="end">{v}</text>')
    step = max(1, n // 12)
    for i, r in enumerate(rows):
        if i % step == 0 or i == n - 1:
            g.append(f'<text x="{xs[i]:.1f}" y="{H - B + 18}" class="ax" text-anchor="middle">{r["iteration"]}</text>')
    g.append(f'<text x="{(L + W - R) / 2}" y="{H - 4}" class="ax" text-anchor="middle">iteration</text>')

    def series(key, col, cls, dash):
        pts = [(xs[i], y(v)) for i, v in enumerate(key(r) for r in rows) if v is not None]
        d = " ".join(f"{'M' if j == 0 else 'L'}{x:.1f},{yy:.1f}" for j, (x, yy) in enumerate(pts))
        out = [f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2" stroke-dasharray="{dash}" class="{cls}"/>']
        for i, r in enumerate(rows):
            v = key(r)
            if v is None:
                continue
            kept = r.get("result") != "reverted"
            out.append(f'<circle cx="{xs[i]:.1f}" cy="{y(v):.1f}" r="4.5" class="{cls}" stroke="{col}" stroke-width="2" '
                       f'fill="{col if kept else "#141414"}"/>')
        return "".join(out)

    g.append(series(lambda r: r["copy_fidelity"], FID, "s-fid", "0"))
    g.append(series(lambda r: (r.get("judge") or {}).get("score"), JUD, "s-jud", "6 4"))
    # direct labels at the last point
    last = rows[-1]
    g.append(f'<text x="{xs[-1] - 6:.1f}" y="{y(last["copy_fidelity"]) - 10:.1f}" class="lab s-fid" text-anchor="end">Copy Fidelity</text>')
    if (last.get("judge") or {}).get("score") is not None:
        g.append(f'<text x="{xs[-1] - 6:.1f}" y="{y(last["judge"]["score"]) + 18:.1f}" class="lab s-jud" text-anchor="end">Judge (AI opinion)</text>')
    # hover targets: one column per iteration
    cw = (W - L - R) / max(1, n - 1)
    for i, r in enumerate(rows):
        j = (r.get("judge") or {}).get("score")
        tip = (f'<b>{r["iteration"]}</b> · {html.escape(r.get("result", ""))}<br>{html.escape(r.get("change", ""))}'
               f'<br>Copy Fidelity <b>{r["copy_fidelity"]:.2f}</b> · Judge <b>{j if j is not None else "-"}</b>')
        g.append(f'<rect x="{xs[i] - cw / 2:.1f}" y="{T}" width="{cw:.1f}" height="{H - T - B}" class="hit" '
                 f'data-x="{xs[i]:.1f}" data-tip="{html.escape(tip)}"/>')
    g.append(f'<line id="xh" x1="0" x2="0" y1="{T}" y2="{H - B}" class="xh" visibility="hidden"/>')
    return f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Copy Fidelity and Judge score per iteration">{"".join(g)}</svg>'


def table(rows):
    out = ["<table id='tbl'><thead><tr><th>Iter</th><th>Time (CT)</th><th>Change</th><th>Copy Fidelity</th>"
           "<th>Judge (AI)</th><th>Cuts F1</th><th>Events F1</th><th>Layout SSIM</th><th>Colour ΔE</th>"
           "<th>Motion ρ</th><th>Checks</th><th>Render s</th><th>Gate</th><th>Result</th></tr></thead><tbody>"]
    for r in rows:
        res = r.get("result", "")
        cls = "rev" if res == "reverted" else "kept"
        g = r.get("originals_gate", {})
        j = (r.get("judge") or {}).get("score")
        out.append(
            f"<tr data-r='{cls}'><td><a href='{r['iteration']}/notes.md'>{r['iteration']}</a></td>"
            f"<td>{html.escape(r.get('logged_ct', ''))}</td><td>{html.escape(r.get('change', ''))}</td>"
            f"<td><b>{r['copy_fidelity']:.2f}</b></td><td>{j if j is not None else '-'}</td>"
            f"<td>{r['cuts']['f1']:.3f}</td><td>{r['events']['f1']:.3f}</td><td>{r['layout_ssim']['mean']:.3f}</td>"
            f"<td>{r['colour']['mean_deltaE']:.1f}</td><td>{r['motion']['spearman']:.2f}</td>"
            f"<td>{r['checks']['passed']}/{r['checks']['total']}</td><td>{r.get('render_seconds')}</td>"
            f"<td>{'PASS' if g.get('pass') else 'FAIL'}</td><td><span class='tag {cls}'>{html.escape(res)}</span></td></tr>")
    out.append("</tbody></table>")
    return "".join(out)


def main():
    rows = load()
    base = rows[0]
    kept = [r for r in rows if r.get("result") != "reverted"]
    best = max(kept, key=lambda r: (r["copy_fidelity"], r["iteration"]))   # a tie goes to the later one
    n_kept = sum(1 for r in rows[1:] if r.get("result") == "kept")
    n_rev = sum(1 for r in rows[1:] if r.get("result") == "reverted")
    bj, wj = (base.get("judge") or {}).get("score"), (best.get("judge") or {}).get("score")
    img0 = b64(os.path.join(HERE, base["iteration"], "contact.jpg"))
    img1 = b64(os.path.join(HERE, best["iteration"], "contact.jpg"))
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Reel Copier progress</title>
<style>
:root{{--panel:#141414;--line:#2a2a2a;--ink:#fff;--mute:#a3a3a3;--ok:#4ade80;--bad:#f87171;
  --grad:linear-gradient(90deg,#f58529,#dd2a7b,#8134af);--fid:{FID};--jud:{JUD}}}
*{{box-sizing:border-box}} html,body{{margin:0}}
body{{background:radial-gradient(circle at 30% 0%,#3b0764,#000 60%) fixed #000;color:var(--ink);
  font:15px/1.45 -apple-system,BlinkMacSystemFont,system-ui,sans-serif}}
a{{color:#f9a8d4}}
.top{{position:sticky;top:0;z-index:5;display:flex;gap:10px;align-items:center;padding:10px 16px;background:#000b;
  backdrop-filter:blur(14px);border-bottom:1px solid #ffffff10}}
.logo{{font-weight:800;font-size:20px;background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent}}
main{{max-width:1100px;margin:0 auto;padding:16px}}
h1{{font-size:26px;margin:6px 0 4px;letter-spacing:-.02em}} h2{{font-size:17px;margin:26px 0 8px}}
.mute{{color:var(--mute)}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-top:14px}}
.tile{{background:var(--panel);border:1px solid #ffffff14;border-radius:16px;padding:12px 14px}}
.tile b{{display:block;font-size:26px;font-variant-numeric:tabular-nums}} .tile span{{font-size:13px;color:var(--mute)}}
.card{{background:var(--panel);border:1px solid #ffffff14;border-radius:16px;padding:14px;position:relative}}
.pills{{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px}}
.pill{{background:#222;border:1px solid #ffffff18;border-radius:20px;padding:6px 12px;font:inherit;font-size:13.5px;color:#fff;cursor:pointer}}
.pill[aria-pressed=false]{{opacity:.45}} .pill.on{{background:#dd2a7b33;border-color:#dd2a7b}}
.sw{{display:inline-block;width:18px;height:0;border-top:2px solid;vertical-align:middle;margin-right:6px}}
svg{{width:100%;height:auto;display:block}}
.grid{{stroke:#ffffff14}} .ax{{fill:var(--mute);font-size:11px}} .lab{{font-size:12px;fill:var(--ink)}}
.xh{{stroke:#ffffff55}} .hit{{fill:transparent;cursor:crosshair}} .off{{display:none}}
#tip{{position:absolute;pointer-events:none;background:#000e;border:1px solid #ffffff22;border-radius:10px;padding:8px 10px;
  font-size:12.5px;max-width:280px;display:none}}
.tw{{overflow-x:auto}} table{{border-collapse:collapse;width:100%;font-size:13px;font-variant-numeric:tabular-nums}}
th,td{{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}} th{{color:var(--mute);font-weight:600}}
.tag{{border-radius:10px;padding:1px 8px;font-size:12px}} .tag.kept{{background:#4ade8022;color:var(--ok)}} .tag.rev{{background:#f8717122;color:var(--bad)}}
.ba{{position:relative;overflow:hidden;border-radius:10px;background:#0b0b0b}} .ba img{{display:block;width:100%}}
.ba .after{{position:absolute;inset:0;clip-path:inset(0 0 0 50%)}} .ba .bar{{position:absolute;top:0;bottom:0;left:50%;width:2px;background:#fff}}
.ba .t{{position:absolute;top:6px;font-size:12px;background:#000c;padding:2px 8px;border-radius:8px}}
input[type=range]{{width:100%;accent-color:#dd2a7b}}
.note{{font-size:13px;color:var(--mute)}}
@media (max-width:600px){{h1{{font-size:21px}} .tile b{{font-size:22px}}}}
</style></head><body>
<div class="top"><span class="logo">reelcopier ✦</span><span class="mute">progress · Dec 4, 2026 iteration run</span></div>
<main>
<h1>Copy fidelity, iteration by iteration</h1>
<p class="mute">Benchmark: the first reel Reel Copier copied (DboTvwWBLWT, 21.4 s, 19 shots) rebuilt from Daxton's own 11 camera clips.
Copy Fidelity is measured by <code>iterations/score.py</code> (<a href="SCORING.md">formula</a>). The Judge score is Claude's own
opinion from the frames, not a measurement.</p>
<div class="tiles">
 <div class="tile"><span>Copy Fidelity, baseline → best</span><b>{base['copy_fidelity']:.2f} → {best['copy_fidelity']:.2f}</b><span>iteration {best['iteration']}</span></div>
 <div class="tile"><span>Judge (AI opinion), baseline → best</span><b>{bj} → {wj}</b><span>out of 10</span></div>
 <div class="tile"><span>Iterations after the baseline</span><b>{len(rows) - 1}</b><span>{n_kept} kept · {n_rev} reverted</span></div>
 <div class="tile"><span>Self-checks, baseline → best</span><b>{base['checks']['passed']}/{base['checks']['total']} → {best['checks']['passed']}/{best['checks']['total']}</b><span>the app's own checks</span></div>
</div>

<h2>Both scores over time</h2>
<div class="card" id="chartcard">
 <div class="pills" role="group" aria-label="series">
  <button class="pill" aria-pressed="true" data-s="s-fid"><span class="sw" style="border-color:var(--fid)"></span>Copy Fidelity (measured)</button>
  <button class="pill" aria-pressed="true" data-s="s-jud"><span class="sw" style="border-color:var(--jud);border-top-style:dashed"></span>Judge (AI opinion)</button>
  <span class="note" style="align-self:center">filled dot = kept · hollow dot = reverted</span>
 </div>
 {chart(rows)}
 <div id="tip"></div>
</div>

<h2>Before / after</h2>
<div class="card">
 <p class="note" style="margin-top:0">The app's own contact sheet: in each picture the top row is the original reel and the bottom row is the copy, at the middle of 12 shots.
 Drag the slider: left of the line is iteration {base['iteration']} (baseline), right of it is iteration {best['iteration']} (best).</p>
 <div class="ba" id="ba"><img src="{img0}" alt="iteration {base['iteration']} contact sheet">
  <img class="after" id="after" src="{img1}" alt="iteration {best['iteration']} contact sheet"><div class="bar" id="bar"></div>
  <span class="t" style="left:6px">{base['iteration']} · {base['copy_fidelity']:.2f}</span><span class="t" style="right:6px">{best['iteration']} · {best['copy_fidelity']:.2f}</span></div>
 <input type="range" id="slide" min="0" max="100" value="50" aria-label="before / after split">
 <p class="note">Video, original | copy, with sound: <a href="{base['iteration']}/side_by_side.mp4">iteration {base['iteration']}</a> ·
 <a href="{best['iteration']}/side_by_side.mp4">iteration {best['iteration']}</a> · the full write-up: <a href="BEFORE_AFTER.md">BEFORE_AFTER.md</a></p>
</div>

<h2>Every iteration</h2>
<div class="card">
 <div class="pills" role="group" aria-label="filter">
  <button class="pill on" data-f="all">All</button><button class="pill" data-f="kept">Kept</button><button class="pill" data-f="rev">Reverted</button>
 </div>
 <div class="tw">{table(rows)}</div>
</div>
<p class="note">Generated by <code>iterations/make_progress.py</code> from the scores.json files. Every number comes from a real run.</p>
</main>
<script>
const card=document.getElementById('chartcard'),tip=document.getElementById('tip'),xh=document.getElementById('xh');
document.querySelectorAll('[data-s]').forEach(b=>b.onclick=()=>{{const on=b.getAttribute('aria-pressed')!=='false';
 b.setAttribute('aria-pressed',on?'false':'true');document.querySelectorAll('svg .'+b.dataset.s).forEach(e=>e.classList.toggle('off',on))}});
document.querySelectorAll('.hit').forEach(h=>{{
 h.addEventListener('mouseenter',()=>{{tip.innerHTML=h.dataset.tip;tip.style.display='block';xh.setAttribute('x1',h.dataset.x);xh.setAttribute('x2',h.dataset.x);xh.setAttribute('visibility','visible')}});
 h.addEventListener('mousemove',e=>{{const r=card.getBoundingClientRect();let x=e.clientX-r.left+14;if(x+290>r.width)x=e.clientX-r.left-290;tip.style.left=Math.max(4,x)+'px';tip.style.top=(e.clientY-r.top+12)+'px'}});
 h.addEventListener('mouseleave',()=>{{tip.style.display='none';xh.setAttribute('visibility','hidden')}});
 h.addEventListener('click',()=>{{tip.innerHTML=h.dataset.tip;tip.style.display='block';tip.style.left='12px';tip.style.top='48px'}});
}});
const sl=document.getElementById('slide'),af=document.getElementById('after'),bar=document.getElementById('bar');
sl.oninput=()=>{{af.style.clipPath='inset(0 0 0 '+sl.value+'%)';bar.style.left=sl.value+'%'}};
document.querySelectorAll('[data-f]').forEach(b=>b.onclick=()=>{{document.querySelectorAll('[data-f]').forEach(x=>x.classList.toggle('on',x===b));
 document.querySelectorAll('#tbl tbody tr').forEach(tr=>tr.style.display=(b.dataset.f==='all'||tr.dataset.r===b.dataset.f)?'':'none')}});
</script></body></html>
"""
    open(os.path.join(HERE, "progress.html"), "w").write(page)
    print(f"progress.html: {len(rows)} iterations, best {best['iteration']} {best['copy_fidelity']}")


if __name__ == "__main__":
    main()
