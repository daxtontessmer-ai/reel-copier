// Shared client helpers for every UI variant. Talks only to the Layer 13 backend's
// existing endpoints: /api/reels, /api/upload, /api/template, /media/...
const RC = {
  async reels() { return (await fetch("/api/reels")).json(); },
  async upload(file) {
    const r = await fetch("/api/upload?kind=reel", { method: "POST", body: file,
      headers: { "X-Filename": encodeURIComponent(file.name) } });
    const d = await r.json(); if (!r.ok) throw new Error(d.error || "upload failed"); return d;
  },
  async analyse(src, name) {
    const r = await fetch(`/api/template?src=${encodeURIComponent(src)}&name=${encodeURIComponent(name)}`);
    const d = await r.json(); if (!r.ok) throw new Error(d.error || "analysis failed"); return d;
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
