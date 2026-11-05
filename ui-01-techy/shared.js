// Shared client helpers for every UI variant. Talks only to the Layer 13 backend's
// existing endpoints: /api/reels, /api/upload, /api/template, /api/render, /media/...
const RC = {
  async reels() { return (await fetch("/api/reels")).json(); },
  async upload(file) {
    const r = await fetch("/api/upload?kind=reel", { method: "POST", body: file,
      headers: { "X-Filename": encodeURIComponent(file.name) } });
    const d = await r.json(); if (!r.ok) throw new Error(d.error || "upload failed"); return d;
  },
  async analyse(src, name) {
    const r = await fetch(`/api/template?src=${encodeURIComponent(src)}&name=${encodeURIComponent(name)}`);
    const d = await r.json(); if (!r.ok) throw new Error(d.error || "analysis failed");
    RC.T = d; RC.ref = { src, name }; RC._onTemplate.forEach(f => f(d)); return d;
  },
  _onTemplate: [],
  // ---- render (Layer 13 backend: POST /api/upload?kind=clip, POST /api/render) ----
  async uploadClip(file) {
    const r = await fetch("/api/upload?kind=clip", { method: "POST", body: file,
      headers: { "X-Filename": encodeURIComponent(file.name) } });
    const d = await r.json(); if (!r.ok) throw new Error(d.error || "upload failed"); return d;
  },
  async render(body) {
    const r = await fetch("/api/render", { method: "POST", body: JSON.stringify(body),
      headers: { "Content-Type": "application/json" } });
    const d = await r.json(); if (!r.ok) throw new Error(d.error || "render failed"); return d;
  },
  // slot -> file: photos go to photo/screen/very short slots, clips to the rest, in order, repeating
  assign(T, files) {
    const types = Object.fromEntries(((T.media_type || {}).slots || []).map(s => [s.index, s.type]));
    const ph = files.filter(f => f.kind === "photo"), vi = files.filter(f => f.kind !== "photo");
    const out = {}; let a = 0, b = 0;
    for (const s of T.template.slots) {
      const wantPhoto = ["photo", "screen"].includes(types[s.index]) || s.length < 0.6;
      const pool = (wantPhoto && ph.length) || !vi.length ? ph : vi;
      if (!pool.length) continue;
      out[s.index] = pool === ph ? ph[a++ % ph.length] : vi[b++ % vi.length];
    }
    return out;
  },
  // A self-contained "Render your version" panel; mounts into `el`, follows the analysed template.
  renderPanel(el, opts) {
    opts = opts || {};
    if (!document.getElementById("rc-render-css")) {
      const st = document.createElement("style"); st.id = "rc-render-css";
      st.textContent = `.rc-render{border:1px solid currentColor;border-radius:8px;padding:10px;margin:10px 0;font:inherit;color:inherit;text-align:left}
.rc-render h4{margin:0 0 6px;font-size:1em}.rc-render .rc-row{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin:4px 0}
.rc-render .rc-slots{max-height:180px;overflow:auto;font-size:.85em;margin:6px 0}.rc-render .rc-slots div{display:flex;gap:6px;justify-content:space-between;border-bottom:1px dotted #8886;padding:1px 0}
.rc-render input[type=text]{width:100%;box-sizing:border-box;font:inherit;padding:3px 5px;margin:2px 0}
.rc-render button.rc-go{font:inherit;font-weight:bold;padding:8px 14px;border-radius:6px;border:1px solid currentColor;background:transparent;color:inherit;cursor:pointer;width:100%}
.rc-render button.rc-go:disabled{opacity:.5;cursor:wait}.rc-render .rc-msg{font-size:.85em;margin:6px 0;opacity:.85}
.rc-render .rc-warn{font-size:.8em;opacity:.75}.rc-render video{width:100%;max-height:60vh;background:#000;border-radius:6px;margin-top:6px}
.rc-render a{color:inherit;margin-right:10px}`;
      document.head.append(st);
    }
    el.innerHTML = `<div class="rc-render"><h4>${opts.title || "▶ Render your version (1080×1920)"}</h4>
<div class="rc-msg rc-hint">Analyse a Reel first, then add your clips and photos.</div>
<div class="rc-row"><label>＋ Add clips &amp; photos <input type="file" class="rc-files" multiple accept="video/*,image/*"></label></div>
<div class="rc-slots"></div><div class="rc-caps"></div>
<div class="rc-row"><label><input type="checkbox" class="rc-song" checked> original audio (the song, from frame 0)</label>
<label><input type="checkbox" class="rc-sfx"> + sound effects</label>
<label><input type="checkbox" class="rc-card"> brand end card (2 s)</label></div>
<button class="rc-go" disabled>Render</button><div class="rc-msg rc-status"></div><div class="rc-out"></div></div>`;
    const q = c => el.querySelector(c);
    let files = [], slotMap = {};
    const draw = () => {
      const T = RC.T; if (!T) return;
      q(".rc-hint").textContent = `${T.template.slots.length} slots · ${(+T.template.duration).toFixed(1)} s. ` +
        "Your clips fill the whole frame (scaled + center-cropped).";
      slotMap = RC.assign(T, files);
      const types = Object.fromEntries(((T.media_type || {}).slots || []).map(s => [s.index, s.type]));
      q(".rc-slots").innerHTML = T.template.slots.map(s => `<div><span>${s.index} · ${(+s.length).toFixed(2)}s · ${(types[s.index] || "video").toUpperCase()}</span>` +
        `<select data-slot="${s.index}"><option value="">(placeholder)</option>${files.map((f, k) =>
          `<option value="${k}"${slotMap[s.index] === f ? " selected" : ""}>${f.name}</option>`).join("")}</select></div>`).join("");
      q(".rc-slots").querySelectorAll("select").forEach(sel => sel.onchange = () => {
        const k = sel.value; if (k === "") delete slotMap[sel.dataset.slot]; else slotMap[sel.dataset.slot] = files[+k]; });
      const items = ((T.onscreen_text || {}).items || []).slice(0, 8);
      q(".rc-caps").innerHTML = items.length ? `<div class="rc-msg">Captions (wrapped and shrunk to fit the safe area):</div>` +
        items.map(it => `<input type="text" data-id="${it.id}" placeholder="T${it.id} ${RC.fmt(it.start)}: ${it.placeholder || "your words"}" value="${(it.wording || "").replace(/"/g, "&quot;")}">`).join("") : "";
      q(".rc-go").disabled = false;
    };
    RC._onTemplate.push(draw);
    q(".rc-files").onchange = async e => {
      const add = [...e.target.files]; q(".rc-status").textContent = `uploading ${add.length} file(s)…`;
      try {
        for (const f of add) { const d = await RC.uploadClip(f);
          files.push({ name: d.name, kind: f.type.startsWith("image") ? "photo" : "video" }); }
        q(".rc-status").textContent = `${files.length} file(s) ready`; draw();
      } catch (x) { q(".rc-status").textContent = "upload failed: " + x.message; }
    };
    q(".rc-go").onclick = async () => {
      if (!RC.T || !RC.ref) return;
      const fills = {}; for (const [k, f] of Object.entries(slotMap)) if (f) fills[k] = { name: f.name, in: 0 };
      const items = [...el.querySelectorAll(".rc-caps input")].map(i => ({ id: +i.dataset.id, wording: i.value.trim() || null }));
      const body = { reference: RC.ref, fills, end_card: { enabled: q(".rc-card").checked },
        onscreen_text: { enabled: true, items },
        source_audio: { enabled: q(".rc-song").checked }, sfx: { enabled: q(".rc-sfx").checked } };
      q(".rc-go").disabled = true; q(".rc-status").textContent = "rendering… (a minute or more)"; q(".rc-out").innerHTML = "";
      try {
        const d = await RC.render(body);
        q(".rc-status").textContent = `done: ${d.frames} frames, ${(+d.duration).toFixed(2)} s`;
        const warn = [...(d.warnings || []), ...(d.layout_warnings || []).map(w => w.message || w),
                      ...(d.text_warnings || []).map(w => w.message || w)];
        q(".rc-out").innerHTML = `<video src="${d.url}" controls playsinline></video>
<div><a href="${d.url}" download>download MP4</a>${d.cover ? `<a href="${d.cover}" download>cover JPG</a>` : ""}</div>` +
          warn.slice(0, 12).map(w => `<div class="rc-warn">${String(w).replace(/</g, "&lt;")}</div>`).join("");
      } catch (x) { q(".rc-status").textContent = "render failed: " + x.message; }
      q(".rc-go").disabled = false;
    };
    if (RC.T) draw();
  },
  fmt(t) { return t == null || isNaN(t) ? "–" : (+t).toFixed(2) + "s"; },
  tc(t, fps) { fps = fps || 30; t = +t || 0; const f = Math.round(t * fps);
    const s = Math.floor(f / fps), ff = f % Math.round(fps);
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}:${String(ff).padStart(2, "0")}`; },
  LAYERS: [
    ["timing", "Cuts", "✂️"], ["beats", "Beat", "🥁"], ["hook", "Hook", "🪝"], ["loop", "Loop", "🔁"],
    ["media_type", "Media type", "🎞️"], ["onscreen_text", "On-screen text", "🔤"], ["voiceover", "Voiceover", "🎙️"],
    ["sfx", "Sound FX", "🔊"], ["zoom", "Zoom", "🔍"], ["layout", "Layout", "▦"],
    ["transitions", "Transitions", "🔀"], ["color", "Color", "🎨"], ["textanim", "Text animation", "✨"]],
  items(sec) {
    if (!sec || typeof sec !== "object") return [];
    for (const k of ["items", "moves", "hits", "sections", "boundaries", "events", "segments", "transitions", "clips", "hits", "shots", "takes"])
      if (Array.isArray(sec[k])) return sec[k];
    return [];
  },
  sec(T, key) {
    if (key === "transitions") return T.transitions || T.transition;
    if (key === "layout") return T.layout || T.layouts;
    return T[key];
  },
  summary(T, key) {
    const s = RC.sec(T, key);
    if (key === "timing") { const c = T.timing.cuts.length; return `${c} cuts · ${c + 1} shots · avg ${(T.timing.duration / (c + 1)).toFixed(2)}s`; }
    if (key === "beats") return s ? `~${s.bpm} BPM, song at ${RC.fmt(s.song_start)}` : "no music found";
    if (s == null) return "not found";
    if (typeof s.summary === "string") return s.summary;
    if (s.summary && typeof s.summary === "object")
      return Object.entries(s.summary).slice(0, 4).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ");
    const n = RC.items(s).length;
    if (n) return `${n} found`;
    for (const k of ["type", "kind", "style", "verdict", "label", "text", "wording"]) if (typeof s[k] === "string") return s[k];
    return "found";
  },
  // flat list of timed events across layers, for timelines: {layer,start,end,label}
  events(T) {
    const out = [];
    for (const [key, name] of RC.LAYERS) {
      if (key === "timing" || key === "beats") continue;
      for (const it of RC.items(RC.sec(T, key))) {
        const st = it.start ?? it.time ?? it.t ?? it.at; if (st == null) continue;
        const en = it.end ?? (it.duration != null ? st + it.duration : st + 0.15);
        out.push({ layer: key, name, start: +st, end: +en,
          label: it.text || it.label || it.type || it.kind || it.style || it.name || (it.entrance && it.entrance.type) || "" });
      }
    }
    return out;
  },
  shots(T) { return T.timing.clips; },
  recipe(T) {
    return { reel: T.source || (T.reference_ref || {}).name, duration: T.timing.duration, fps: T.timing.fps,
      layers: Object.fromEntries(RC.LAYERS.map(([k, n]) => [n, RC.summary(T, k)])),
      shots: T.timing.clips.map(c => ({ shot: c.index, start: c.start, end: c.end, length: c.length })) };
  },
  download(name, obj) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(obj, null, 2)], { type: "application/json" }));
    a.download = name; a.click();
  },
  // auto-load: ?reel=name&src=reel picks a reel without clicking (used for screenshots)
  autoRef() { const q = new URLSearchParams(location.search); return q.get("reel") ? { src: q.get("src") || "reel", name: q.get("reel") } : null; },
};
