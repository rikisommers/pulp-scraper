"""Local review page: click crops to reject/accept; writes back to manifest."""

from __future__ import annotations

import io
import json
import mimetypes
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .manifest import Manifest
from .pages import is_image_dir, is_image_zip, parse_page_spec

PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>pulpscrape review</title>
<style>
 body{font:14px system-ui,sans-serif;margin:0;background:#16161a;color:#ddd}
 header{position:sticky;top:0;background:#16161a;padding:10px 16px;border-bottom:1px solid #333;display:flex;gap:8px;align-items:center;z-index:1}
 button{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 10px;cursor:pointer}
 button.on{background:#4a5cff;border-color:#4a5cff;color:#fff}
 #count{margin-left:auto;color:#999}
 h2{font-size:15px;margin:18px 16px 8px;color:#aaa;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
 h2 .issue{margin-right:4px}
 h2 button{font-size:12px;padding:3px 8px}
 h2.done .issue::before{content:"★ ";color:#f5c542}
 h2 button.danger:hover{background:#5a1f22;border-color:#e5484d}
 .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px;padding:0 16px}
 .card{background:#222228;border:2px solid transparent;border-radius:8px;overflow:hidden;cursor:pointer}
 .card img{width:100%;height:220px;object-fit:contain;background:#fff;display:block}
 .card .m{padding:6px 8px;font-size:12px;color:#999;display:flex;justify-content:space-between}
 .card.accepted{border-color:#2fbf71}.card.rejected{border-color:#e5484d;opacity:.45}
 #scrape{display:none;padding:12px 16px;border-bottom:1px solid #333;background:#1c1c21}
 #scrape.open{display:block}
 #scrape .row{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:10px}
 #scrape select,#scrape input[type=text],#scrape input[type=search]{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 8px}
 #srcwrap{flex:1 1 420px;min-width:280px}
 #srclist{max-height:190px;overflow:auto;background:#2a2a31;border:1px solid #444;border-radius:6px;padding:4px 0}
 #srclist label{display:flex;gap:8px;padding:3px 10px;cursor:pointer;white-space:nowrap}
 #srclist label:hover{background:#34343d}
 #srclist .st{width:14px;color:#f5c542}
 #srcfilter{width:100%;box-sizing:border-box;margin-bottom:6px}
 .srcbtns{display:flex;gap:6px;margin-top:6px;flex-wrap:wrap}
 .srcbtns button{font-size:12px;padding:3px 8px}
 #opts{display:flex;flex-direction:column;gap:8px;min-width:240px}
 #queue{flex:1 1 300px;min-width:240px}
 #queue h3{font-size:12px;color:#888;margin:0 0 6px;font-weight:600;text-transform:uppercase;letter-spacing:.05em}
 #qlist{max-height:190px;overflow:auto}
 #qlist div{display:flex;gap:8px;align-items:center;padding:3px 0;font-size:13px}
 #qlist .nm{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 #qlist .s-running .nm{color:#fff}#qlist .s-done{color:#7fd9a6}#qlist .s-failed,#qlist .s-stopped{color:#f08a8d}#qlist .s-queued{color:#aaa}
 #qlist button{font-size:11px;padding:1px 6px}
 #qlist:empty::after{content:"Nothing queued";color:#666;font-size:13px}
 #log{background:#0e0e11;color:#aab;font:12px ui-monospace,monospace;padding:8px;border-radius:6px;max-height:180px;overflow:auto;white-space:pre-wrap;margin:0}
 #log:empty{display:none}
 #jobstate{color:#999}
 header{flex-wrap:wrap}
 input.t{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 8px}
 #tagbar{padding:8px 16px;border-bottom:1px solid #333;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
 #tagbar:empty{display:none}
 .chip{display:inline-flex;align-items:center;gap:4px;background:#30304a;color:#cfd2ff;border-radius:999px;padding:2px 8px;font-size:12px;cursor:pointer;border:1px solid transparent}
 .chip.on{border-color:#8f9bff;background:#3d4380}
 .chip .n{color:#8a8db0}
 .chip .x{color:#9a9ab5;padding-left:2px}.chip .x:hover{color:#fff}
 .card .tags{padding:0 8px 8px;display:flex;flex-wrap:wrap;gap:4px;cursor:default}
 .card .tags input{flex:1;min-width:70px;background:transparent;border:0;border-bottom:1px solid #3a3a44;color:#ddd;font-size:12px;padding:2px 0;outline:none}
 .card .tags input:focus{border-color:#8f9bff}
 .card{position:relative}
 .card .del{position:absolute;top:6px;right:6px;width:26px;height:26px;padding:0;border-radius:50%;background:#000a;border:1px solid #555;color:#eee;font-size:14px;line-height:1;opacity:0;transition:opacity .1s}
 .card:hover .del,.card .del:focus{opacity:1}
 .card .del:hover{background:#b3262b;border-color:#e5484d}
 h2 .caret{display:inline-block;width:14px;color:#777;transition:transform .1s}
 h2.collapsed .caret{transform:rotate(-90deg)}
 h2 .issue{cursor:pointer;user-select:none}
 h2 .issue:hover{color:#fff}
 #viewbar{padding:10px 16px 0;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
 #crumb{color:#aaa}
 .tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:14px;padding:12px 16px}
 .tile{background:#222228;border:1px solid #2e2e36;border-radius:10px;overflow:hidden;cursor:pointer;display:flex;flex-direction:column}
 .tile:hover{border-color:#8f9bff}
 .tile img{width:100%;aspect-ratio:3/4;object-fit:cover;object-position:top;background:#fff;display:block}
 .tile .tt{padding:8px 10px 4px;font-size:13px;color:#ddd;line-height:1.3;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
 .tile.done .tt::before{content:"★ ";color:#f5c542}
 .tile .ts{padding:0 10px 8px;font-size:12px;color:#999}
 .tile .bar{display:flex;height:4px;background:#333;margin-top:auto}
 .tile .bar span{display:block;height:100%}
</style></head><body>
<header>
 <button data-f="all" class="on">All</button><button data-f="pending">Pending</button>
 <button data-f="accepted">Accepted</button><button data-f="rejected">Rejected</button>
 <span style="width:12px"></span>
 <button data-k="all" class="on">Any kind</button><button data-k="illustration">Art</button><button data-k="title">Titles</button><button data-k="dropcap">Drop caps</button><button data-k="ornament">Ornaments</button>
 <button id="hideDone" title="Hide issues marked done">Hide done</button>
 <button id="acceptAll">Accept all pending shown</button>
 <span style="width:12px"></span>
 <input class="t" id="q" type="search" placeholder="Search tags, issue, label…" size="22">
 <input class="t" id="bulkTags" placeholder="tags, comma separated" size="18">
 <button id="bulkAdd" title="Add these tags to every crop shown">Tag shown</button>
 <button id="bulkRemove" title="Remove these tags from every crop shown">Untag shown</button>
 <span id="count"></span>
 <button id="scrapeToggle">Scrape…</button>
</header>
<section id="scrape">
 <div class="row" style="align-items:flex-start">
  <div id="srcwrap">
   <input type="search" id="srcfilter" placeholder="Filter sources…">
   <div id="srclist"></div>
   <div class="srcbtns">
    <button id="selNew">Select unscraped</button><button id="selNone">Select none</button>
    <span id="selcount" style="color:#888;font-size:12px;align-self:center"></span>
   </div>
  </div>
  <div id="opts">
   <label>Detector <select id="det"><option>auto</option><option>cv</option><option>yolo</option><option>both</option></select></label>
   <label>Pages <input type="text" id="pages" placeholder="all, or 1-20,25" size="12"></label>
   <label><input type="checkbox" id="dc"> Drop caps</label>
   <label><input type="checkbox" id="orn"> Ornaments &amp; spot art <span style="color:#888">(includes drop caps)</span></label>
   <label><input type="checkbox" id="dbg"> Debug previews</label>
   <label><input type="checkbox" id="force"> Re-extract if done</label>
   <div style="display:flex;gap:6px;flex-wrap:wrap">
    <button id="run">Add to queue</button><button id="stop" disabled>Stop all</button>
    <button id="prune" title="Move rejected crops to _rejected/">Prune rejected</button>
   </div>
  </div>
  <div id="queue">
   <h3>Queue <button id="clearDone" style="font-size:11px;padding:1px 6px;float:right">Clear finished</button></h3>
   <div id="qlist"></div>
  </div>
 </div>
 <div id="jobstate" style="margin-bottom:6px"></div>
 <pre id="log"></pre>
</section>
<div id="tagbar"></div>
<div id="viewbar">
 <button data-v="issues">Issues</button><button data-v="wall" class="on">Wall</button>
 <span id="crumb"></span>
 <span style="flex:1"></span>
 <button id="expandAll">Expand all</button><button id="collapseAll">Collapse all</button>
</div>
<main id="main"></main>
<script>
let recs = __RECORDS__;
let done = new Set(__DONE__), hideDone = false;
let view = "wall", focus = null;  // focus: one source drilled into from the Issues view
const store = {
  get(k, d){ try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v){ try { localStorage.setItem(k, JSON.stringify(v)); } catch {} },
};
let collapsed = new Set(store.get("collapsed", []));
let filter = "all", kind = "all", query = "";
const esc = t => String(t).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const normTags = str => str.split(",").map(t => t.trim().toLowerCase().replace(/\s+/g, " ")).filter(Boolean);
// every search term must match a tag exactly, or appear in the issue name / label / page
function matches(r){
  if (!query) return true;
  const tags = r.tags || [], hay = `${r.pdf} ${r.label} p${r.page}`.toLowerCase();
  return query.split(",").map(t => t.trim()).filter(Boolean)
    .every(t => tags.includes(t) || hay.includes(t));
}
const shown = r => (!focus || r.source === focus) && !(hideDone && done.has(r.source)) && (filter==="all"||r.status===filter) && (kind==="all"||kindOf(r)===kind) && matches(r);
// older manifests stored drop caps as kind "ornament"; the label is authoritative
const kindOf = r => r.label === "dropcap" ? "dropcap" : r.label === "title" ? "title" : (r.kind || "illustration");
const next = {pending:"rejected", rejected:"accepted", accepted:"pending"};

function card(r){
  const c = document.createElement("div"); c.className = "card " + r.status;
  c.innerHTML = `<button class="del" title="Delete this image from the output folder (Shift-click: no confirm)">🗑</button><img loading="lazy" title="Click: pending -> rejected -> accepted" src="/img/${encodeURI(r.file)}">
    <div class="m"><span>p${r.page} · ${esc(r.label)}</span><span>${esc(r.detector)} ${r.score}</span></div>
    <div class="tags">${(r.tags||[]).map(t => `<span class="chip" data-t="${esc(t)}">${esc(t)}<span class="x" title="Remove tag">×</span></span>`).join("")}
      <input placeholder="+ tag" title="Enter to add; commas for several"></div>`;
  c.querySelector(".del").onclick = e => { e.stopPropagation(); deleteImages([r], e.shiftKey); };
  c.querySelector("img").onclick = () => setStatus([r], next[r.status] || "pending");
  c.querySelector(".m").onclick = () => setStatus([r], next[r.status] || "pending");
  for (const ch of c.querySelectorAll(".chip")) {
    ch.querySelector(".x").onclick = e => { e.stopPropagation(); setTags([r], [], [ch.dataset.t]); };
    ch.onclick = () => setQuery(ch.dataset.t);
  }
  const inp = c.querySelector("input");
  inp.onkeydown = async e => {
    if (e.key !== "Enter") return;
    const add = normTags(inp.value); if (!add.length) return;
    await setTags([r], add, []);
    document.querySelector(`.card[data-id="${CSS.escape(r.id)}"] .tags input`)?.focus();
  };
  c.dataset.id = r.id;
  return c;
}
function renderTagbar(){
  const counts = {};
  for (const r of recs) for (const t of r.tags || []) counts[t] = (counts[t] || 0) + 1;
  const active = query.split(",").map(t => t.trim());
  const bar = document.getElementById("tagbar");
  bar.innerHTML = Object.entries(counts).sort((x, y) => y[1] - x[1] || x[0].localeCompare(y[0]))
    .map(([t, n]) => `<span class="chip${active.includes(t) ? " on" : ""}" data-t="${esc(t)}">${esc(t)} <span class="n">${n}</span></span>`).join("");
  for (const ch of bar.querySelectorAll(".chip")) ch.onclick = () => toggleQueryTag(ch.dataset.t);
}
function updateCount(){
  const n = s => recs.filter(r=>r.status===s).length;
  document.getElementById("count").textContent = `${recs.filter(shown).length} shown · ${recs.length} crops · ${n("accepted")} accepted · ${n("rejected")} rejected · ${n("pending")} pending`;
}
function render(){
  for (const b of document.querySelectorAll("#viewbar button[data-v]")) b.classList.toggle("on", b.dataset.v === view && !(view === "wall" && focus));
  const crumb = document.getElementById("crumb");
  crumb.innerHTML = focus ? `› ${esc(recs.find(r => r.source === focus)?.pdf || "")} <button id="unfocus">← Back to issues</button>` : "";
  if (focus) document.getElementById("unfocus").onclick = () => { focus = null; view = "issues"; render(); };
  for (const id of ["expandAll", "collapseAll"]) document.getElementById(id).style.display = view === "wall" && !focus ? "" : "none";
  view === "issues" ? renderIssues() : renderWall();
  updateCount(); renderTagbar();
}
function groupShown(){
  const groups = {};
  for (const r of recs) if (shown(r)) (groups[r.source] ??= []).push(r);
  return groups;
}
function renderWall(){
  const main = document.getElementById("main"); main.innerHTML = "";
  for (const [source, rs] of Object.entries(groupShown())) {
    const total = recs.filter(r => r.source === source).length;
    const isCollapsed = !focus && collapsed.has(source);
    const h = document.createElement("h2");
    h.className = (done.has(source) ? "done " : "") + (isCollapsed ? "collapsed" : "");
    h.innerHTML = `<span class="issue" title="Expand / collapse"><span class="caret">▾</span> ${esc(rs[0].pdf)} (${rs.length}${rs.length !== total ? " of " + total : ""})</span>
      <button class="mark">${done.has(source) ? "Mark not done" : "Mark done"}</button>
      <button class="danger remove" title="Delete this issue's crops and review work">Remove scrape</button>`;
    h.querySelector(".issue").onclick = () => {
      if (focus) return;
      collapsed.has(source) ? collapsed.delete(source) : collapsed.add(source);
      store.set("collapsed", [...collapsed]); render();
    };
    h.querySelector(".mark").onclick = () => markDone(source, !done.has(source));
    h.querySelector(".remove").onclick = () => removeScrape(source, rs[0].pdf, total);
    main.append(h);
    if (isCollapsed) continue;  // don't build cards for collapsed issues
    const g = document.createElement("div"); g.className = "grid"; main.append(g);
    for (const r of rs) g.append(card(r));
  }
  if (!main.children.length) main.innerHTML = `<p style="padding:16px;color:#888">Nothing matches the current filters.</p>`;
}
function renderIssues(){
  const main = document.getElementById("main"); main.innerHTML = "";
  const wrap = document.createElement("div"); wrap.className = "tiles"; main.append(wrap);
  for (const [source, rs] of Object.entries(groupShown())) {
    const all = recs.filter(r => r.source === source);
    const cnt = s => all.filter(r => r.status === s).length;
    const cover = all.find(r => r.label === "cover") || all[0];
    const pct = s => (100 * cnt(s) / all.length).toFixed(1) + "%";
    const t = document.createElement("div"); t.className = "tile" + (done.has(source) ? " done" : "");
    t.title = "Open this issue";
    t.innerHTML = `<img loading="lazy" src="/img/${encodeURI(cover.file)}">
      <div class="tt">${esc(all[0].pdf)}</div>
      <div class="ts">${rs.length !== all.length ? rs.length + " of " : ""}${all.length} crops · ${cnt("accepted")} ✓ · ${cnt("rejected")} ✗ · ${cnt("pending")} pending</div>
      <div class="bar"><span style="width:${pct("accepted")};background:#2fbf71"></span><span style="width:${pct("rejected")};background:#e5484d"></span></div>`;
    t.onclick = () => { focus = source; view = "wall"; render(); window.scrollTo(0, 0); };
    wrap.append(t);
  }
  if (!wrap.children.length) main.innerHTML = `<p style="padding:16px;color:#888">Nothing matches the current filters.</p>`;
}
document.querySelectorAll("#viewbar button[data-v]").forEach(b => b.onclick = () => { view = b.dataset.v; focus = null; render(); });
document.getElementById("expandAll").onclick = () => { collapsed.clear(); store.set("collapsed", []); render(); };
document.getElementById("collapseAll").onclick = () => {
  collapsed = new Set(recs.map(r => r.source)); store.set("collapsed", [...collapsed]); render();
};
async function deleteImages(rs, noConfirm){
  if (!noConfirm && !confirm(`Delete ${rs.length === 1 ? "this image" : rs.length + " images"} from the output folder? This can't be undone.`)) return;
  if (!await post("/api/delete", {ids: rs.map(r => r.id)})) return;
  const ids = new Set(rs.map(r => r.id));
  recs = recs.filter(r => !ids.has(r.id));
  if (rs.length === 1) { document.querySelector(`.card[data-id="${CSS.escape(rs[0].id)}"]`)?.remove(); updateCount(); renderTagbar(); }
  else render();
}
// re-render one card in place (keeps scroll position and focus elsewhere)
function refresh(rs){
  if (rs.length > 1) return render();
  const old = document.querySelector(`.card[data-id="${CSS.escape(rs[0].id)}"]`);
  if (!old || !shown(rs[0])) return render();
  old.replaceWith(card(rs[0])); renderTagbar(); updateCount();
}
async function post(url, body){
  const res = await fetch(url, {method:"POST", headers:{"content-type":"application/json"}, body: JSON.stringify(body)});
  if (!res.ok) { alert("save failed: " + await res.text()); return null; }
  return res.json();
}
async function setStatus(rs, status){
  if (!await post("/api/status", {ids: rs.map(r=>r.id), status})) return;
  for (const r of rs) r.status = status;
  refresh(rs);
}
async function setTags(rs, add, remove){
  const d = await post("/api/tags", {ids: rs.map(r=>r.id), add, remove});
  if (!d) return;
  for (const r of rs) r.tags = d.tags[r.id] || [];
  refresh(rs);
}
async function markDone(source, isDone){
  if (!await post("/api/done", {source, done: isDone})) return;
  isDone ? done.add(source) : done.delete(source);
  render(); if (document.getElementById("scrape").classList.contains("open")) loadSources();
}
async function removeScrape(source, name, n){
  const tagged = recs.filter(r => r.source === source && (r.tags||[]).length).length;
  if (!confirm(`Remove the scrape of ${name}?\n\nDeletes ${n} crop files and their records` +
               (tagged ? `, including tags on ${tagged} crops` : "") + `. The source PDF is not touched.`)) return;
  const d = await post("/api/remove", {source});
  if (!d) return;
  recs = recs.filter(r => r.source !== source); done.delete(source);
  if (focus === source) focus = null;
  render(); loadSources();
}
document.getElementById("hideDone").onclick = e => { hideDone = !hideDone; e.target.classList.toggle("on", hideDone); render(); };
function setQuery(q){ query = q; document.getElementById("q").value = q; render(); }
function toggleQueryTag(t){
  const terms = query.split(",").map(x => x.trim()).filter(Boolean);
  setQuery((terms.includes(t) ? terms.filter(x => x !== t) : [...terms, t]).join(", "));
}
document.getElementById("q").oninput = e => { query = e.target.value.toLowerCase(); render(); };
for (const [id, isAdd] of [["bulkAdd", true], ["bulkRemove", false]]) document.getElementById(id).onclick = async () => {
  const tags = normTags(document.getElementById("bulkTags").value);
  const rs = recs.filter(shown);
  if (!tags.length || !rs.length) return;
  if (!confirm(`${isAdd ? "Add" : "Remove"} "${tags.join(", ")}" ${isAdd ? "to" : "from"} ${rs.length} crops shown?`)) return;
  await setTags(rs, isAdd ? tags : [], isAdd ? [] : tags);
};
document.querySelectorAll("header button[data-f]").forEach(b => b.onclick = () => {
  filter = b.dataset.f; document.querySelectorAll("header button[data-f]").forEach(x=>x.classList.toggle("on", x===b)); render();
});
document.querySelectorAll("header button[data-k]").forEach(b => b.onclick = () => {
  kind = b.dataset.k; document.querySelectorAll("header button[data-k]").forEach(x=>x.classList.toggle("on", x===b)); render();
});
document.getElementById("acceptAll").onclick = () => {
  const rs = recs.filter(r => r.status==="pending" && shown(r));
  if (rs.length) setStatus(rs, "accepted");
};
render();

// ---- scrape panel
const $ = id => document.getElementById(id);
let sources = [], picked = new Set();
$("scrapeToggle").onclick = () => { $("scrape").classList.toggle("open"); loadSources(); };
async function loadSources(){
  const d = await (await fetch("/api/sources")).json();
  done = new Set(d.done_sources);
  sources = d.sources;
  for (const n of [...picked]) if (!sources.some(x => x.name === n)) picked.delete(n);
  if (!d.yolo) for (const o of $("det").options) o.disabled = o.value==="yolo"||o.value==="both";
  renderSources(d.dir);
}
function renderSources(dir){
  const f = $("srcfilter").value.toLowerCase(), list = $("srclist");
  list.innerHTML = sources.length ? "" : `<div style="padding:6px 10px;color:#888">No PDFs/ZIPs in ${esc(dir || "the sources folder")}</div>`;
  for (const x of sources) {
    if (f && !x.name.toLowerCase().includes(f)) continue;
    const l = document.createElement("label");
    l.title = x.reviewed ? "Marked done" : x.done ? "Already scraped" : "Not scraped yet";
    l.innerHTML = `<input type="checkbox"${picked.has(x.name) ? " checked" : ""}><span class="st">${x.reviewed ? "★" : x.done ? "✓" : ""}</span><span>${esc(x.name)}</span>`;
    l.querySelector("input").onchange = e => { e.target.checked ? picked.add(x.name) : picked.delete(x.name); selCount(); };
    list.append(l);
  }
  selCount();
}
function selCount(){ $("selcount").textContent = picked.size ? `${picked.size} selected` : ""; }
$("srcfilter").oninput = () => renderSources();
$("selNew").onclick = () => { for (const x of sources) if (!x.done) picked.add(x.name); renderSources(); };
$("selNone").onclick = () => { picked.clear(); renderSources(); };
$("orn").onchange = () => { if ($("orn").checked) $("dc").checked = true; };

let polling = null, finishedSeen = -1;
const icon = {queued:"…", running:"▶", done:"✓", failed:"✗", stopped:"■"};
async function poll(){
  const d = await (await fetch("/api/job")).json();
  $("log").textContent = d.log; $("log").scrollTop = $("log").scrollHeight;
  $("stop").disabled = !d.busy; $("prune").disabled = d.busy;
  const q = d.items, cur = q.find(i => i.state === "running");
  const left = q.filter(i => i.state === "queued").length;
  $("jobstate").textContent = cur ? `Running ${cur.name}${left ? ` · ${left} more queued` : ""}` : "";
  const ql = $("qlist"); ql.innerHTML = "";
  for (const i of q) {
    const row = document.createElement("div"); row.className = "s-" + i.state;
    row.innerHTML = `<span>${icon[i.state]}</span><span class="nm" title="${esc(i.name)}">${esc(i.name)}</span>` +
      (i.state === "queued" ? `<button title="Remove from queue">×</button>` : i.state === "failed" ? `<span>exit ${i.returncode}</span>` : "");
    row.querySelector("button")?.addEventListener("click", () => post("/api/queue/remove", {id: i.id}).then(poll));
    ql.append(row);
  }
  // pull in new crops each time an issue finishes, not just at the end
  const finished = q.filter(i => ["done", "failed", "stopped"].includes(i.state)).length;
  if (finished !== finishedSeen) { if (finishedSeen >= 0) { await reloadRecords(); loadSources(); } finishedSeen = finished; }
  if (!d.busy && polling) { clearInterval(polling); polling = null; }
}
async function reloadRecords(){ recs = await (await fetch("/api/records")).json(); render(); }
function startPolling(){ if (!polling) polling = setInterval(poll, 1000); poll(); }
$("run").onclick = async () => {
  if (!picked.size) return alert("Tick one or more sources first.");
  const d = await post("/api/extract", {
    sources: [...picked], detector: $("det").value, pages: $("pages").value.trim(),
    dropcaps: $("dc").checked, ornaments: $("orn").checked, debug: $("dbg").checked, force: $("force").checked});
  if (!d) return;
  if (d.skipped.length) alert(`Already queued, skipped:\\n${d.skipped.join("\\n")}`);
  picked.clear(); renderSources(); startPolling();
};
$("stop").onclick = () => { if (confirm("Stop the running scrape and clear the queue?")) post("/api/stop", {}).then(poll); };
$("clearDone").onclick = () => post("/api/queue/clear", {}).then(poll);
$("prune").onclick = async () => {
  if (!confirm("Move all rejected crops to _rejected/?")) return;
  const res = await fetch("/api/prune", {method:"POST"});
  if (!res.ok) return alert(await res.text());
  $("log").textContent = await res.text(); reloadRecords();
};
fetch("/api/job").then(r=>r.json()).then(d => {
  if (d.items.length) poll();
  if (d.busy) { $("scrape").classList.add("open"); loadSources(); startPolling(); }
});
if (!recs.length) { $("scrape").classList.add("open"); loadSources(); }
</script></body></html>
"""


class JobQueue:
    """Runs queued `pulpscrape extract` jobs one at a time in a worker thread."""

    def __init__(self) -> None:
        self.items: list[dict] = []  # {id, name, source, args, state, returncode}
        self.lines: list[str] = [""]
        self.proc: subprocess.Popen | None = None
        self.cond = threading.Condition()
        self._next_id = 1
        self._halt = False  # set by stop(): the running job was cancelled
        threading.Thread(target=self._worker, daemon=True).start()

    @property
    def busy(self) -> bool:
        return any(i["state"] in ("queued", "running") for i in self.items)

    def add(self, name: str, source: str, args: list[str]) -> bool:
        with self.cond:
            if any(i["source"] == source and i["state"] in ("queued", "running") for i in self.items):
                return False
            self.items.append({"id": self._next_id, "name": name, "source": source, "args": args,
                               "state": "queued", "returncode": None})
            self._next_id += 1
            self.cond.notify()
            return True

    def remove(self, item_id: int) -> None:
        with self.cond:
            self.items = [i for i in self.items if not (i["id"] == item_id and i["state"] == "queued")]

    def clear_finished(self) -> None:
        with self.cond:
            self.items = [i for i in self.items if i["state"] in ("queued", "running")]

    def stop(self) -> None:
        """Cancel the running job and drop everything queued."""
        with self.cond:
            self.items = [i for i in self.items if i["state"] != "queued"]
            if self.proc and self.proc.poll() is None:
                self._halt = True
                self.proc.terminate()

    def _worker(self) -> None:
        while True:
            with self.cond:
                while not (item := next((i for i in self.items if i["state"] == "queued"), None)):
                    self.cond.wait()
                item["state"] = "running"
                self._halt = False
                self._log_line(f"== {item['name']} ==")
                self.proc = subprocess.Popen(
                    [sys.executable, "-u", "-m", "pulpscrape.cli", *item["args"]],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                )
            self._pump(self.proc)
            rc = self.proc.wait()
            with self.cond:
                item["returncode"] = rc
                item["state"] = "stopped" if self._halt else ("done" if rc == 0 else "failed")
                self._log_line("")

    def _log_line(self, text: str) -> None:
        if self.lines[-1]:
            self.lines.append("")
        self.lines[-1] = text
        self.lines.append("")
        del self.lines[:-400]

    def _pump(self, proc: subprocess.Popen) -> None:
        # behave like a terminal: \r returns to the start of the current line so
        # the next text overwrites it (progress counters), \n starts a new line
        stream = io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace", newline="")
        cr = False
        while ch := stream.read(1):
            with self.cond:
                if ch == "\n":
                    self.lines.append("")
                    cr = False
                elif ch == "\r":
                    cr = True
                else:
                    if cr:
                        self.lines[-1], cr = "", False
                    self.lines[-1] += ch
                if len(self.lines) > 500:
                    del self.lines[:-400]

    def state(self) -> dict:
        with self.cond:
            return {
                "busy": self.busy,
                "items": [{k: i[k] for k in ("id", "name", "state", "returncode")} for i in self.items[-50:]],
                "log": "\n".join(self.lines[-200:]).strip("\n"),
            }


def norm_tags(tags) -> list[str]:
    """Lowercase, trim and collapse whitespace; drop empties and duplicates, keep order."""
    out: list[str] = []
    for t in tags if isinstance(tags, list) else []:
        t = " ".join(str(t).lower().split())
        if t and t not in out:
            out.append(t)
    return out


def _done_path(out_dir: Path) -> Path:
    return out_dir / "done.json"


def load_done(out_dir: Path) -> set[str]:
    """Sources (absolute paths, as in the manifest) marked as finished reviewing."""
    try:
        return set(json.loads(_done_path(out_dir).read_text()))
    except (FileNotFoundError, ValueError):
        return set()


def save_done(out_dir: Path, done: set[str]) -> None:
    _done_path(out_dir).write_text(json.dumps(sorted(done), indent=1))


def remove_source(out_dir: Path, source: str) -> int:
    """Delete one source's crops, debug previews and manifest records. Returns crops removed."""
    man = Manifest(out_dir)
    dropped = man.drop_source(source)
    if not dropped:
        return 0
    dirs = set()
    for r in dropped:
        f = (out_dir / r["file"]).resolve()
        if out_dir in f.parents:
            f.unlink(missing_ok=True)
            dirs.add(f.parent)
    man.save()
    # debug previews are named <issue-folder>_p###.jpg
    stems = {Path(r["id"]).parts[0] for r in dropped}
    for stem in stems:
        for f in (out_dir / "_debug").glob(f"{stem}_p[0-9][0-9][0-9].jpg"):
            f.unlink()
    # tidy now-empty folders (deepest first), never out_dir itself
    for d in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        while d != out_dir and out_dir in d.parents and d.is_dir() and not any(d.iterdir()):
            d.rmdir()
            d = d.parent
    d = load_done(out_dir)
    if source in d:
        d.discard(source)
        save_done(out_dir, d)
    return len(dropped)


def list_sources(src_dir: Path, scraped: set[str], reviewed: set[str]) -> list[dict]:
    if not src_dir.is_dir():
        return []
    out = []
    for f in sorted(src_dir.iterdir(), key=lambda p: p.name.lower()):
        if f.name.startswith("."):
            continue
        if (f.is_file() and (f.suffix.lower() == ".pdf" or is_image_zip(f))) or is_image_dir(f):
            key = str(f.resolve())
            out.append({"name": f.name, "done": key in scraped, "reviewed": key in reviewed})
    return out


def serve(out_dir: Path, port: int = 8765, src_dir: Path = Path("samples")) -> None:
    out_dir = out_dir.resolve()
    src_dir = src_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    job = JobQueue()
    save_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _text(self, msg: str, code: int = 200) -> None:
            self._send(code, msg.encode(), "text/plain; charset=utf-8")

        def _body(self) -> dict:
            n = int(self.headers.get("content-length", 0))
            return json.loads(self.rfile.read(n)) if n else {}

        def do_GET(self):
            path = unquote(urlparse(self.path).path)
            if path == "/":
                # read fresh each time: an extract job may have added records
                data = json.dumps(Manifest(out_dir).records).replace("</", "<\\/")
                page = PAGE.replace("__RECORDS__", data).replace("__DONE__", json.dumps(sorted(load_done(out_dir))))
                return self._send(200, page.encode(), "text/html; charset=utf-8")
            if path == "/api/records":
                return self._json(Manifest(out_dir).records)
            if path == "/api/sources":
                from . import detect_yolo

                return self._json({
                    "dir": str(src_dir),
                    "sources": list_sources(src_dir, Manifest(out_dir).sources(), load_done(out_dir)),
                    "done_sources": sorted(load_done(out_dir)),
                    "yolo": detect_yolo.available(),
                })
            if path == "/api/job":
                return self._json(job.state())
            if path.startswith("/img/"):
                f = (out_dir / path[5:]).resolve()
                if out_dir in f.parents and f.is_file():
                    ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                    return self._send(200, f.read_bytes(), ctype)
            self._text("not found", 404)

        def do_POST(self):
            path = urlparse(self.path).path
            if path == "/api/status":
                body = self._body()
                status = body.get("status")
                if status not in ("pending", "accepted", "rejected"):
                    return self._text("bad status", 400)
                with save_lock:
                    # re-read so we don't clobber records a running extract appended
                    man = Manifest(out_dir)
                    for rid in body.get("ids", []):
                        rec = man.by_id(rid)
                        if rec:
                            rec["status"] = status
                    man.save()
                return self._json({})

            if path == "/api/tags":
                body = self._body()
                add, remove = norm_tags(body.get("add", [])), set(norm_tags(body.get("remove", [])))
                out = {}
                with save_lock:
                    man = Manifest(out_dir)
                    for rid in body.get("ids", []):
                        rec = man.by_id(rid)
                        if rec:
                            tags = [t for t in rec.get("tags", []) if t not in remove]
                            tags += [t for t in add if t not in tags]
                            rec["tags"] = tags
                            out[rid] = tags
                    man.save()
                return self._json({"tags": out})

            if path == "/api/done":
                body = self._body()
                source = str(body.get("source", ""))
                with save_lock:
                    d = load_done(out_dir)
                    d.add(source) if body.get("done") else d.discard(source)
                    save_done(out_dir, d)
                return self._json({})

            if path == "/api/delete":
                ids = set(self._body().get("ids", []))
                with save_lock:
                    man = Manifest(out_dir)
                    gone = [r for r in man.records if r["id"] in ids]
                    man.records = [r for r in man.records if r["id"] not in ids]
                    for r in gone:
                        f = (out_dir / r["file"]).resolve()
                        if out_dir in f.parents:
                            f.unlink(missing_ok=True)
                    man.save()
                return self._json({"deleted": len(gone)})

            if path == "/api/remove":
                if job.busy:
                    return self._text("Wait for the scrape queue to finish", 409)
                with save_lock:
                    n = remove_source(out_dir, str(self._body().get("source", "")))
                return self._json({"removed": n})

            if path == "/api/extract":
                body = self._body()
                names = body.get("sources") or ([body["source"]] if body.get("source") else [])
                srcs = []
                for name in names:
                    src = (src_dir / str(name)).resolve()
                    if src.parent != src_dir or not src.exists():
                        return self._text(f"Unknown source: {name}", 400)
                    srcs.append(src)
                if not srcs:
                    return self._text("No sources selected", 400)
                detector = body.get("detector", "auto")
                if detector not in ("auto", "cv", "yolo", "both"):
                    return self._text("Bad detector", 400)
                pages = str(body.get("pages") or "").strip()
                try:
                    parse_page_spec(pages)
                except ValueError:
                    return self._text(f"Bad page selection: {pages}", 400)
                opts = ["-o", str(out_dir), "-d", detector] + (["--pages", pages] if pages else [])
                opts += [f"--{f}" for f in ("dropcaps", "ornaments", "debug", "force") if body.get(f)]
                skipped = [s.name for s in srcs if not job.add(s.name, str(s), ["extract", str(s), *opts])]
                return self._json({"queued": len(srcs) - len(skipped), "skipped": skipped})

            if path == "/api/stop":
                job.stop()
                return self._json({})

            if path == "/api/queue/remove":
                job.remove(int(self._body().get("id", 0)))
                return self._json({})

            if path == "/api/queue/clear":
                job.clear_finished()
                return self._json({})

            if path == "/api/prune":
                if job.busy:
                    return self._text("Wait for the scrape queue to finish", 409)
                with save_lock:
                    moved = prune(out_dir)
                return self._text(f"Moved {moved} rejected crops to {out_dir / '_rejected'}")

            self._text("not found", 404)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    n = len(Manifest(out_dir).records)
    print(f"Reviewing {n} crops in {out_dir} (sources: {src_dir}) at http://127.0.0.1:{port}  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        job.stop()


def prune(out_dir: Path) -> int:
    """Move rejected crops into _rejected/ (kept in the manifest, marked)."""
    man = Manifest(out_dir)
    moved = 0
    for r in man.records:
        if r["status"] != "rejected" or r["file"].startswith("_rejected/"):
            continue
        src = out_dir / r["file"]
        dst = out_dir / "_rejected" / r["file"]
        if src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(src, dst)
            r["file"] = f"_rejected/{r['file']}"
            moved += 1
    man.save()
    return moved
