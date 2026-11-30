// Headless check of a UI variant's Render button (phase 15). No npm packages: Chrome's DevTools
// protocol over Node's built-in WebSocket.
//
//   node ui_headless.mjs <page url> <file1> [<file2> ...]
//
// Opens the page (with ?reel=...&src=reel so it analyses that reel), puts the files into the Render
// panel's file input like a user would, types a caption, clicks Render and waits for the result.
// Prints one JSON line: {status, video, warnings, files, error?}. Needs google-chrome (or $CHROME).
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [url, ...files] = process.argv.slice(2);
const chrome = process.env.CHROME || "google-chrome";
const port = 9300 + Math.floor(Math.random() * 500);
const profile = mkdtempSync(join(tmpdir(), "rc-chrome-"));
const proc = spawn(chrome, ["--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run",
  `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "about:blank"], { stdio: "ignore" });
const log = (...a) => { if (process.env.RC_DEBUG) console.error(...a); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const done = (o, code = 0) => { console.log(JSON.stringify(o)); proc.kill("SIGKILL");
  try { rmSync(profile, { recursive: true, force: true }); } catch {} process.exit(code); };

let target;
for (let i = 0; i < 100 && !target; i++) {
  await sleep(200);
  try { target = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(t => t.type === "page"); } catch {}
}
if (!target) done({ error: "chrome did not start" }, 2);
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
let seq = 0; const pending = new Map();
ws.onmessage = ev => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } };
const send = (method, params = {}) => new Promise(res => { const id = ++seq; pending.set(id, res); ws.send(JSON.stringify({ id, method, params })); });
const evaluate = async expr => (await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true })).result?.result?.value;
const waitFor = async (expr, ms, what) => {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { const v = await evaluate(expr); if (v) return v; await sleep(500); }
  done({ error: `timed out waiting for ${what}`, status: await evaluate("(document.querySelector('.rc-status')||{}).textContent") }, 3);
};

await send("Page.enable"); await send("Runtime.enable"); await send("DOM.enable");
await send("Page.navigate", { url });
await waitFor("!!(typeof RC !== 'undefined' && RC.T && document.querySelector('.rc-go') && !document.querySelector('.rc-go').disabled)", 600000, "analysis");
log("analysed");
const doc = await send("DOM.getDocument", { depth: -1, pierce: true });
const node = await send("DOM.querySelector", { nodeId: doc.result.root.nodeId, selector: ".rc-files" });
const set = await send("DOM.setFileInputFiles", { nodeId: node.result.nodeId, files });
log("setFileInputFiles", JSON.stringify(node.result), JSON.stringify(set).slice(0, 300));
log("files in input:", await evaluate("document.querySelector('.rc-files').files.length"),
    "status:", await evaluate("document.querySelector('.rc-status').textContent"));
await waitFor(`/${files.length} file\\(s\\) ready/.test(document.querySelector('.rc-status').textContent)`, 300000, "uploads");
await evaluate(`(() => { const i = document.querySelector('.rc-caps input'); if (i) i.value = 'POV: the whole crew finally made it to the coast after six hours in the car'; return 1; })()`);
const assigned = await evaluate(`[...document.querySelectorAll('.rc-slots select')].map(s => s.selectedOptions[0] && s.selectedOptions[0].textContent)`);
const song = await evaluate("document.querySelector('.rc-song').checked");
const sfx = await evaluate("document.querySelector('.rc-sfx').checked");
await evaluate("document.querySelector('.rc-go').click(), 1");
const status = await waitFor(`(() => { const t = document.querySelector('.rc-status').textContent; return /^(done|render failed)/.test(t) ? t : ''; })()`, 900000, "render");
const video = await evaluate("(document.querySelector('.rc-out video')||{}).src || ''");
const warnings = await evaluate("[...document.querySelectorAll('.rc-out .rc-warn')].map(d => d.textContent)");
done({ status, video, warnings, assigned, song_box: song, sfx_box: sfx }, status.startsWith("done") ? 0 : 1);
