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

from PIL import Image

from .filters import load_aliases, load_filters, save_filter
from .manifest import Manifest
from .pages import is_image_dir, is_image_zip, parse_page_spec
from .phash import phash, to_hex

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
 .card{content-visibility:auto;contain-intrinsic-size:auto 290px;background:#222228;border:2px solid transparent;border-radius:8px;overflow:hidden;cursor:pointer}
 .card img{width:100%;height:220px;object-fit:contain;background:#fff;display:block}
 #lb .card{content-visibility:visible}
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
 #fb{display:none;padding:12px 16px;border-bottom:1px solid #333;background:#1c1c21}
 #fb.open{display:block}
 #fb .row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:8px}
 #fb select,#fb input[type=text]{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 8px}
 #fb .hint{color:#888;font-size:12px}
 #fb button.danger,#export button.danger{background:#5a1f22;border-color:#e5484d}
 .fbrow{display:flex;gap:6px;align-items:center;margin-bottom:6px}
 .fbrow .f{width:120px}.fbrow .o{width:130px}.fbrow .v{min-width:220px}
 #fbRows:empty::after{content:"No rules: everything passes. Add a rule, e.g. Style is crosshatch.";color:#666;font-size:13px;display:block;margin-bottom:8px}
 #rankbar{padding:8px 16px;display:none;gap:8px;align-items:center;flex-wrap:wrap;background:#1d2030;border-bottom:1px solid #333}
 #rankbar.on{display:flex}
 #rankbar select{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:4px 6px}
 #clipnote{color:#888;font-size:12px}
 .card .score{position:absolute;top:6px;right:38px;background:#000a;color:#cfd2ff;font-size:11px;border-radius:4px;padding:1px 5px}
 #export{display:none;padding:12px 16px;border-bottom:1px solid #333;background:#1c1c21}
 #export.open{display:block}
 #export .row{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:10px}
 #export input[type=text],#export select{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 8px}
 #export .hint{color:#888;font-size:12px}
 #xsum{margin:4px 0 10px;font-size:13px}
 #xsum .ok{color:#7fd9a6}#xsum .warn{color:#f5c542}#xsum .error{color:#f08a8d}
 #xsum .note{color:#999}
 #xsamples{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px;margin-bottom:10px}
 #xsamples div{background:#222228;border-radius:8px;overflow:hidden;font-size:12px;color:#bbb}
 #xsamples img{width:100%;height:120px;object-fit:contain;background:#fff;display:block}
 #xsamples p{margin:0;padding:6px 8px;line-height:1.35}
 #xlog{background:#0e0e11;color:#aab;font:12px ui-monospace,monospace;padding:8px;border-radius:6px;max-height:140px;overflow:auto;white-space:pre-wrap;margin:0}
 #xlog:empty{display:none}
 .chip.style{background:#4a3a24;color:#f3d9a8}
 .chip.not{border-color:#e5484d;background:#4a1f24;text-decoration:line-through}
 select.t{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 8px;max-width:200px}
 .chip.set{background:#1f4038;color:#a8f0d6}
 .sz.small{color:#ff8a8a}.sz.fair{color:#f3c96a}.sz.good{color:#7fd39b}
 .chip.archive{background:#3a2626;color:#e8b0b0}
 .card.archived img{opacity:.45}
 #lb select.arch{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 8px}
 #tagbar .sep{width:1px;align-self:stretch;background:#333;margin:0 4px}
 #selbar select{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 8px}
 .chip.subject{background:#243a4a;color:#a8d8f3}
 #selbar input{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 8px;width:150px}
 header{flex-wrap:wrap}
 input.t{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 8px}
 #tagbar{padding:8px 16px;border-bottom:1px solid #333;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
 #tagbar:empty{display:none}
 .chip{display:inline-flex;align-items:center;gap:4px;background:#30304a;color:#cfd2ff;border-radius:999px;padding:2px 8px;font-size:12px;cursor:pointer;border:1px solid transparent}
 .chip.on{border-color:#8f9bff;background:#3d4380}
 .chip .n{color:#8a8db0}
 .chip .x{color:#9a9ab5;padding-left:2px}.chip .x:hover{color:#fff}
 .chip .sug{color:#9a9ab5}.chip .sug:hover{color:#ffd76a}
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
 .card img.zoom{cursor:zoom-in}
 .card .pick{position:absolute;top:6px;left:6px;width:20px;height:20px;margin:0;opacity:0;accent-color:#4a5cff;cursor:pointer;z-index:1}
 .card:hover .pick,body.selecting .card .pick{opacity:1}
 .card.picked{outline:3px solid #4a5cff;outline-offset:1px}
 #selbar{position:fixed;bottom:16px;left:50%;transform:translateX(-50%);background:#222228;border:1px solid #4a5cff;border-radius:10px;padding:8px 12px;display:none;gap:8px;align-items:center;z-index:5;box-shadow:0 6px 24px #000a}
 body.selecting #selbar{display:flex}
 #selbar .n{color:#fff;margin-right:4px;white-space:nowrap}
 #selbar button{white-space:nowrap}
 #selbar button.danger{background:#5a1f22;border-color:#e5484d}
 dialog#lb{border:0;padding:0;margin:0;background:transparent;width:100vw;height:100vh;max-width:none;max-height:none;color:#ddd}
 dialog#lb::backdrop{background:#000e}
 #lb .wrap{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;padding:10px;box-sizing:border-box}
 #lb .top{width:min(94vw,1200px);display:flex;gap:8px;align-items:center}
 #lb .top .pos{color:#aaa;margin-right:auto}
 #lb .top .hint{color:#777;font-size:12px}
 #lb .body{width:min(94vw,1200px)}
 #lb .card{cursor:default}
 #lb .card img{height:calc(100vh - 170px);cursor:default}
 #lb .card .del{opacity:1}
 #lb .nav{position:fixed;top:50%;transform:translateY(-50%);width:46px;height:70px;font-size:26px;background:#0008;border-color:#444}
 #lb .nav:disabled{opacity:.25;cursor:default}
 #lb .prev{left:8px}#lb .next{right:8px}
 #lb .crophint,#lb .cropsave,#lb .cropreset,#lb .cropcancel{display:none}
 #lb.cropping .crophint,#lb.cropping .cropsave,#lb.cropping .cropcancel,#lb.cropping.hasorig .cropreset{display:inline-block}
 #lb.cropping .top .hint:not(.crophint),#lb.cropping .top button[data-s],#lb.cropping .cropbtn,#lb.cropping .nav{display:none}
 #lb .cropsave{background:#2fbf71;border-color:#2fbf71;color:#fff}
 .cropov{position:absolute;cursor:crosshair;touch-action:none}
 .cropov .sel{position:absolute;display:none;border:1px dashed #fff;box-shadow:0 0 0 9999px #000a;outline:1px solid #000}
</style></head><body>
<header>
 <button data-f="all" class="on">All</button><button data-f="pending">Pending</button>
 <button data-f="accepted">Accepted</button><button data-f="rejected">Rejected</button>
 <span style="width:12px"></span>
 <button data-k="all" class="on">Any type</button><button data-k="illustration">Image</button><button data-k="title">Text</button><button data-k="mixed">Text + image</button><button data-k="logo">Logo</button><button data-k="dropcap">Drop cap</button><button data-k="ornament">Ornament</button>
 <button id="hideDone" title="Hide issues marked done">Hide done</button>
 <button id="archMode" title="Archived crops (archive: tags) stay in the manifest but are hidden from views and never exported. Click: hidden → shown → only archived">Archived: hidden</button>
 <button id="acceptAll">Accept all pending shown</button>
 <span style="width:12px"></span>
 <select class="t" id="magSel" title="Magazine (from the issue name; rename codes in OUT/magazines.json)"><option value="all">All magazines</option></select>
 <select class="t" id="decSel" title="Decade (from the year in the issue name)"><option value="all">All decades</option></select>
 <button id="fbToggle" title="Build a filter from rules (type, style, subject, collection, magazine, decade…) and save it">Filters…</button>
 <select class="t" id="fbSaved" title="Show a saved filter"><option value="">Saved filters</option></select>
 <input class="t" id="vq" type="search" placeholder="Find in images: robot with ray gun" title="Search by what's in the picture (CLIP image index). Enter to search. Type a tag (subject:robot, optionally = a tin robot) to get crops to add it to; or click ✦ on a tag." size="24">
 <input class="t" id="q" type="search" placeholder="Search tags, issue… !tag excludes" title="Comma separated; every term must match. !term leaves matches out. Tag bar: click includes, Shift-click excludes." size="24">
 <input class="t" id="bulkTags" placeholder="tags, comma separated" size="18">
 <button id="bulkAdd" title="Add these tags to every crop shown">Tag shown</button>
 <button id="bulkRemove" title="Remove these tags from every crop shown">Untag shown</button>
 <span id="count"></span>
 <button id="scrapeToggle">Scrape…</button>
 <button id="exportToggle" title="Build a LoRA training set from reviewed crops">Export…</button>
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
<section id="fb">
 <div class="row">Show crops matching <select id="fbMatch"><option value="all">all</option><option value="any">any</option></select> of these rules
  <span id="fbState" class="hint"></span></div>
 <div id="fbRows"></div>
 <div class="row">
  <button id="fbAdd">+ Add rule</button><button id="fbClear">Clear rules</button>
  <span style="flex:1"></span>
  <input type="text" id="fbName" placeholder="name, e.g. crosshatch robots" size="24">
  <button id="fbSave" title="Save these rules under this name (same name overwrites)">Save filter</button>
  <button id="fbDelete" class="danger" title="Delete the saved filter with this name">Delete</button>
 </div>
 <div class="hint">Rules combine with the quick filters above (status, type buttons, magazine, decade, search). A saved filter can be exported from Export… → Crops, and re-running that export re-applies it.</div>
</section>
<section id="export">
 <div class="row">
  <label>Crops <select id="xscope">
   <option value="all">All accepted art</option><option value="shown">Shown now</option><option value="selected">Selected</option>
   <optgroup label="Collections" id="xsets"></optgroup>
   <optgroup label="Saved filters" id="xfilters"></optgroup>
  </select></label>
  <span id="xfrom" class="hint"></span>
 </div>
 <div class="row">
  <label>Name <input type="text" id="xname" list="xnames" placeholder="e.g. astounding37" size="16"></label>
  <datalist id="xnames"></datalist>
  <label>Trains <select id="xfocus"><option value="style">a style</option><option value="subject">a subject</option></select></label>
  <label>Trigger <input type="text" id="xtrig" placeholder="e.g. pulpart" size="12"></label>
  <label id="xsubjwrap">Subject tags <input type="text" id="xsubj" placeholder="e.g. robot" size="14"></label>
  <label>Style phrase <input type="text" id="xstyle" placeholder="e.g. pulp magazine (optional)" size="22"></label>
 </div>
 <div class="row">
  <label>Format <select id="xpreset">
   <option value="replicate">Replicate Flux (zip)</option><option value="flat">Plain folder</option><option value="kohya">kohya_ss</option>
  </select></label>
  <label>Captions <select id="xcap">
   <option value="natural">Sentence (Flux)</option><option value="tags">Tag list</option><option value="none">None (trainer autocaptions)</option>
  </select></label>
  <label>Min side <select id="xmin"><option>1024</option><option>768</option><option>512</option></select></label>
  <button id="xrun">Export</button><button id="xstop" class="danger" style="display:none" title="Stop the export; the folder is left unfinished until you export again">Stop export</button>
 </div>
 <div class="hint" id="xhint"></div>
 <div id="xsum"></div>
 <div id="xsamples"></div>
 <pre id="xlog"></pre>
</section>
<div id="tagbar"></div>
<div id="viewbar">
 <button data-v="issues">Issues</button><button data-v="wall" class="on">Wall</button>
 <span id="crumb"></span>
 <span style="flex:1"></span>
 <button id="viewSelAll" title="Select every crop shown (⌘A)">Select all</button><button id="viewSelNone" title="Unselect everything (Esc or ⇧⌘A)">Unselect all</button>
 <button id="expandAll">Expand all</button><button id="collapseAll">Collapse all</button>
</div>
<div id="rankbar"><span id="ranklabel"></span>
 <label>Show top <select id="rankTop"><option>50</option><option selected>100</option><option>200</option><option>500</option><option value="0">all</option></select></label>
 <button id="rankSelAll" title="Select every crop shown (⌘A), then untick the misses">Select all</button><button id="rankSelNone" title="Unselect everything (Esc or ⇧⌘A)">Unselect all</button>
 <button id="rankClear">Clear ranking</button>
 <span style="flex:1"></span><span id="clipnote"></span></div>
<main id="main"></main>
<div id="selbar">
 <span class="n"></span>
 <button id="selAccept">Accept</button><button id="selReject">Reject</button>
 <input id="selTags" placeholder="e.g. set:robots, subject:robot" title="Comma separated. set:name = collection · style:word = the look · subject:word = what's shown">
 <button id="selTag" title="Add these tags to the selected crops (Enter)">Tag</button><button id="selUntag" title="Remove these tags from the selected crops">Untag</button>
 <select id="selType" title="Set the type of the selected crops">
  <option value="">Set type…</option><option value="illustration">Image</option><option value="title">Text</option><option value="mixed">Text + image</option>
  <option value="logo">Logo</option><option value="dropcap">Drop cap</option><option value="ornament">Ornament</option><option value="auto">Detector's guess</option>
 </select>
 <select id="selArchive" title="Archive the selected crops with a reason: kept in the manifest, hidden from views, never exported"><option value="">Archive…</option><option value="text">Printed text</option><option value="faded">Faded / low contrast</option><option value="yellow">Yellow paper</option><option value="halftone">Halftone / moiré / folds</option><option value="cutoff">Cut-off crop</option><option value="duplicate">Duplicate</option><option value="lowres">Too small</option><option value="-">Unarchive</option></select>
 <button id="selExport" title="Export the selected crops as a LoRA training set">Export…</button>
 <button id="selLike" title="Rank every crop by how much it looks like the selected ones">More like these</button>
 <button id="selAll" title="Select every crop shown">Select all shown</button>
 <button id="selClear" title="Unselect everything (Esc or ⇧⌘A)">Unselect all</button>
 <button id="selDelete" class="danger" title="Delete the selected images from the output folder (Del)">Delete</button>
</div>
<dialog id="lb" tabindex="-1">
 <div class="wrap">
  <div class="top">
   <span class="pos"></span>
   <span class="hint">← → navigate · A accept · X reject · P pending · Space cycle · T tag · Z archive · C crop · Del delete · Esc close</span>
   <span class="hint crophint">Drag over the image to select what to keep · Enter save · Esc cancel</span>
   <button data-s="accepted">Accept</button><button data-s="rejected">Reject</button><button data-s="pending">Pending</button>
   <select class="arch" title="Archive this crop with a reason (Z), then go to the next"><option value="">Archive…</option><option value="text">Printed text</option><option value="faded">Faded / low contrast</option><option value="yellow">Yellow paper</option><option value="halftone">Halftone / moiré / folds</option><option value="cutoff">Cut-off crop</option><option value="duplicate">Duplicate</option><option value="lowres">Too small</option><option value="-">Unarchive</option></select>
   <button class="cropbtn" title="Trim this crop (C)">Crop</button>
   <button class="cropsave">Save crop</button><button class="cropreset" title="Undo all manual crops">Restore original</button><button class="cropcancel">Cancel</button>
   <button class="close" title="Close (Esc)">✕</button>
  </div>
  <div class="body"></div>
 </div>
 <button class="nav prev" title="Previous (←)">‹</button><button class="nav next" title="Next (→)">›</button>
</dialog>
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
const thumbUrl = r => "/thumb/" + encodeURI(r.file) + (r.v ? "?v=" + r.v : "");
const imgUrl = r => "/img/" + encodeURI(r.file) + (r.v ? "?v=" + r.v : "");
const esc = t => String(t).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const normTags = str => str.split(",").map(t => t.trim().toLowerCase().replace(/\s+/g, " ")).filter(Boolean);
// every search term must match a tag exactly, or appear in the issue name / label / page;
// a term starting with ! must not match
function matches(r){
  if (!query) return true;
  const tags = r.tags || [], hay = `${r.pdf} ${r.label} p${r.page} size:${sizeOf(r)}`.toLowerCase();
  return query.split(",").map(t => t.trim()).filter(Boolean).every(t => {
    const neg = t.startsWith("!"), w = neg ? t.slice(1).trim() : t;
    if (!w) return true;
    const hit = tags.includes(w) || hay.includes(w);
    return neg ? !hit : hit;
  });
}
// magazine and decade come from the issue name: "AN_1960_06.pdf" -> AN / 1960s,
// "Astounding Science Fiction 1937 No 18#5.pdf" -> Astounding Science Fiction / 1930s
const MAGS = __MAGS__, magCache = new Map();
// cut the name at the first year, volume, number, month or digit: everything before it is the magazine
const MAG_CUT = /(^|\s)(1[89]\d\d|20\d\d|v\s?\d|vol|no\s|january|february|march|april|may|june|july|august|september|october|november|december|\d)|[#\[(]/i;
function magOf(pdf){
  if (magCache.has(pdf)) return magCache.get(pdf);
  let s = String(pdf || "").replace(/\.(pdf|zip|cbz|cbr)$/i, "").replace(/_jp2$/i, "").replace(/[_-]+/g, " ");
  const cut = s.search(MAG_CUT);
  if (cut >= 0) s = s.slice(0, cut);
  s = s.replace(/\s+/g, " ").trim() || "Unknown";
  if (s === s.toLowerCase()) s = s.replace(/(^|\s)\S/g, c => c.toUpperCase());
  const m = MAGS[s] || s; magCache.set(pdf, m); return m;
}
function decOf(pdf){
  const y = String(pdf || "").match(/(?<!\d)(18[89]\d|19\d\d|20[0-4]\d)(?!\d)/);
  return y ? Math.floor(+y[1] / 10) * 10 + "s" : "Unknown";
}
let mag = "all", dec = "all";
// archive: tags mark crops kept in the manifest but out of the way: hidden unless asked for, never exported
// training size from the crop box (kept in step with manual crops): short side >= 1024 good, 768-1023 fair, below small
const SIZE_NAMES = {small: "small (<768)", fair: "fair (768–1023)", good: "good (≥1024)"};
const cropWH = r => { const b = r.bbox || [0, 0, 0, 0]; return [b[2] - b[0], b[3] - b[1]]; };
const sizeOf = r => { const s = Math.min(...cropWH(r)); return s >= 1024 ? "good" : s >= 768 ? "fair" : "small"; };
const isArchived = r => (r.tags || []).some(t => t.startsWith("archive:"));
const ARCH_MODES = ["hidden", "shown", "only"];
let archMode = store.get("archMode", "hidden");
// clicking an archive: chip (or a filter rule on it) shows those crops even while archived ones are hidden
const asksArchived = () => query.split(",").some(t => t.trim().startsWith("archive:")) ||
  fb.rules.some(x => x.value && x.op === "is" && (x.field === "archive" || (x.field === "tag" && x.value.startsWith("archive:"))));
const archOk = r => archMode === "shown" || (archMode === "only" ? isArchived(r) : !isArchived(r) || asksArchived());
// filter builder state; filters.py evaluates the same rules for exports, keep the two in step
let fb = store.get("fb", {match: "all", rules: []}), fbActive = store.get("fbName", "");
function fbTest(r, f, v){
  const tags = r.tags || [], lv = v.toLowerCase();
  switch (f) {
    case "type": return kindOf(r) === v;
    case "style": return tags.includes("style:" + lv);
    case "subject": return tags.includes(lv) || tags.includes("subject:" + lv);
    case "collection": return tags.includes("set:" + lv);
    case "archive": return tags.includes("archive:" + lv);
    case "size": return sizeOf(r) === v;
    case "tag": return tags.includes(lv);
    case "magazine": return magOf(r.pdf) === v;
    case "decade": return decOf(r.pdf) === v;
    case "status": return r.status === v;
    case "issue": return String(r.pdf || "").toLowerCase().includes(lv);
  }
  return false;
}
function fbOk(r){
  const rules = fb.rules.filter(x => x.value);
  if (!rules.length) return true;
  const hit = x => fbTest(r, x.field, x.value) !== (x.op === "not");
  return fb.match === "any" ? rules.some(hit) : rules.every(hit);
}
// CLIP ranking: when active, only the best-scoring N of the otherwise-shown crops are shown, in score order
let xJobs = [];  // export jobs queued or running, from poll()
let clipState = null;  // CLIP index status from /api/clip; declared early because the first render reads it
let rank = null, rankTop = new Set(), rankN = 100;  // rank: {label, order: [ids best first], score: Map}
const shownBase = r => (!focus || r.source === focus) && !(hideDone && done.has(r.source)) && (filter==="all"||r.status===filter) && (kind==="all"||kindOf(r)===kind) && (mag==="all"||magOf(r.pdf)===mag) && (dec==="all"||decOf(r.pdf)===dec) && archOk(r) && matches(r) && fbOk(r);
const shown = r => shownBase(r) && (!rank || rankTop.has(r.id));
function computeRankTop(){
  rankTop = new Set();
  if (!rank) return;
  const byId = new Map(recs.map(r => [r.id, r]));
  for (const id of rank.order) {
    const r = byId.get(id);
    if (r && shownBase(r)) { rankTop.add(id); if (rankN && rankTop.size >= rankN) break; }
  }
}
// fill the magazine / decade pickers with counts over all crops, keeping the current choice
function renderPickers(){
  for (const [id, fn, cur, label] of [["magSel", magOf, mag, "All magazines"], ["decSel", decOf, dec, "All decades"]]) {
    const counts = {};
    for (const r of recs) { const k = fn(r.pdf); counts[k] = (counts[k] || 0) + 1; }
    const keys = Object.keys(counts).sort((a, b) => (a === "Unknown") - (b === "Unknown") || a.localeCompare(b));
    document.getElementById(id).innerHTML = `<option value="all">${label}</option>` +
      keys.map(k => `<option value="${esc(k)}"${k === cur ? " selected" : ""}>${esc(k)} (${counts[k]})</option>`).join("");
  }
}
// older manifests stored drop caps as kind "ornament"; the label is authoritative
const KIND_NAMES = {illustration: "image", title: "text", mixed: "text + image", logo: "logo", dropcap: "drop cap", ornament: "ornament"};
const kindOf = r => KIND_NAMES[r.type] ? r.type : r.label === "dropcap" ? "dropcap" : r.label === "title" ? "title" : (r.kind || "illustration");
const next = {pending:"rejected", rejected:"accepted", accepted:"pending"};

function card(r, inLb){
  const c = document.createElement("div"); c.className = "card " + r.status + (isArchived(r) ? " archived" : "");
  c.innerHTML = `${inLb ? "" : `<input type="checkbox" class="pick" title="Select (Shift-click: select a range)"${picks.has(r.id) ? " checked" : ""}>`}<button class="del" title="Delete this image from the output folder (Shift-click: no confirm)">🗑</button><img loading="lazy"${inLb ? "" : ` class="zoom" title="Open in gallery"`} src="${inLb ? imgUrl(r) : thumbUrl(r)}" ${inLb ? "" : `onerror="this.onerror=null;this.src='${imgUrl(r)}'"`}>
    <div class="m" title="Click: pending -> rejected -> accepted"><span>p${r.page} · ${esc(KIND_NAMES[kindOf(r)] || r.label)}${r.label === "cover" ? " · cover" : ""}${r.type ? " ✎" : ""}</span><span class="sz ${sizeOf(r)}" title="Short side ${Math.min(...cropWH(r))}px: ${SIZE_NAMES[sizeOf(r)]}. Training wants ≥1024, 768 at least. Search size:small / size:fair / size:good">${cropWH(r).join("×")}</span></div>
    <div class="tags">${(r.tags||[]).map(t => `<span class="chip${chipKind(t)}" data-t="${esc(t)}">${esc(t)}<span class="x" title="Remove tag">×</span></span>`).join("")}
      <input placeholder="+ tag" title="Enter to add; commas for several"></div>`;
  c.querySelector(".del").onclick = e => { e.stopPropagation(); deleteImages([r], e.shiftKey); };
  if (!inLb) c.querySelector("img").onclick = () => openLightbox(r);
  c.querySelector(".m").onclick = () => setStatus([r], next[r.status] || "pending");
  for (const ch of c.querySelectorAll(".chip")) {
    ch.querySelector(".x").onclick = e => { e.stopPropagation(); setTags([r], [], [ch.dataset.t]); };
    ch.onclick = () => { if (inLb) lb.close(); setQuery(ch.dataset.t); };
  }
  const inp = c.querySelector(".tags input");
  inp.onkeydown = async e => {
    if (e.key !== "Enter") return;
    const add = normTags(inp.value); if (!add.length) return;
    await setTags([r], add, []);
    (inLb ? lb.querySelector(".tags input") : cardEl(r.id)?.querySelector(".tags input"))?.focus();
  };
  if (!inLb) {
    c.dataset.id = r.id;
    if (picks.has(r.id)) c.classList.add("picked");
    c.querySelector(".pick").onclick = e => { e.stopPropagation(); pickClick(r.id, e.target.checked, e.shiftKey); };
  }
  return c;
}
function renderTagbar(){
  const counts = {};
  for (const r of recs) for (const t of r.tags || []) counts[t] = (counts[t] || 0) + 1;
  const active = query.split(",").map(t => t.trim());
  const bar = document.getElementById("tagbar");
  // collections first, then the rest by count
  const chip = ([t, n]) => `<span class="chip${active.includes(t) ? " on" : ""}${active.includes("!" + t) ? " not" : ""}${chipKind(t)}" data-t="${esc(t)}" title="Click: only crops with this tag · Shift-click: hide crops with it">${esc(t)} <span class="n">${n}</span>${clipState?.available ? `<span class="sug" title="Suggest more crops for this tag (CLIP)">✦</span>` : ""}<span class="x" title="Delete this tag from all ${n} crops">×</span></span>`;
  const all = Object.entries(counts).sort((x, y) => y[1] - x[1] || x[0].localeCompare(y[0]));
  // groups: collections, styles, subjects, everything else
  const ns = t => ["set:", "style:", "subject:", "archive:"].findIndex(p => t.startsWith(p));
  const groups = [0, 1, 2, -1, 3].map(i => all.filter(([t]) => ns(t) === i)).filter(g => g.length);
  bar.innerHTML = groups.map(g => g.map(chip).join("")).join(`<span class="sep"></span>`);
  for (const ch of bar.querySelectorAll(".chip")) ch.onclick = e => toggleQueryTag(ch.dataset.t, e.shiftKey);
  for (const x of bar.querySelectorAll(".chip .sug")) x.onclick = e => { e.stopPropagation(); suggestTag(x.parentElement.dataset.t); };
  for (const x of bar.querySelectorAll(".chip .x")) x.onclick = e => { e.stopPropagation(); deleteTag(x.parentElement.dataset.t); };
  if (typeof xCollections === "function") xCollections();
}
function chipKind(t){ return t.startsWith("archive:") ? " archive" : t.startsWith("set:") ? " set" : t.startsWith("style:") ? " style" : t.startsWith("subject:") ? " subject" : ""; }
function updateCount(){
  const n = s => recs.filter(r=>r.status===s).length;
  document.getElementById("count").textContent = `${recs.filter(shown).length} shown · ${recs.length} crops · ${n("accepted")} accepted · ${n("rejected")} rejected · ${n("pending")} pending · ${recs.filter(isArchived).length} archived`;
}
function render(){
  computeRankTop();
  for (const b of document.querySelectorAll("#viewbar button[data-v]")) b.classList.toggle("on", b.dataset.v === view && !(view === "wall" && focus));
  const crumb = document.getElementById("crumb");
  crumb.innerHTML = focus ? `› ${esc(recs.find(r => r.source === focus)?.pdf || "")} <button id="unfocus">← Back to issues</button>` : "";
  if (focus) document.getElementById("unfocus").onclick = () => { focus = null; view = "issues"; render(); };
  for (const id of ["expandAll", "collapseAll"]) document.getElementById(id).style.display = view === "wall" && !focus ? "" : "none";
  view === "issues" ? renderIssues() : renderWall();
  updateCount(); renderTagbar(); renderPickers(); syncPicks();
}
function groupShown(){
  const groups = {};
  for (const r of recs) if (shown(r)) (groups[r.source] ??= []).push(r);
  return groups;
}
function renderWall(){
  const main = document.getElementById("main"); main.innerHTML = "";
  if (rank) {
    const byId = new Map(recs.map(r => [r.id, r]));
    const g = document.createElement("div"); g.className = "grid"; g.style.paddingTop = "12px"; main.append(g);
    for (const id of rankTop) {
      const r = byId.get(id), c = card(r);
      const b = document.createElement("span"); b.className = "score"; b.textContent = rank.score.get(id).toFixed(2);
      b.title = "Similarity (higher = closer)"; c.append(b); g.append(c);
    }
    if (!rankTop.size) main.innerHTML = `<p style="padding:16px;color:#888">Nothing matches the current filters.</p>`;
    return;
  }
  for (const [source, rs] of Object.entries(groupShown())) {
    const total = recs.filter(r => r.source === source).length;
    const isCollapsed = !focus && collapsed.has(source);
    const h = document.createElement("h2");
    h.className = (done.has(source) ? "done " : "") + (isCollapsed ? "collapsed" : "");
    h.innerHTML = `<span class="issue" title="Expand / collapse"><span class="caret">▾</span> ${esc(rs[0].pdf)} (${rs.length}${rs.length !== total ? " of " + total : ""})</span>
      <button class="selissue" title="Select / unselect every crop shown in this issue">Select</button>
      <button class="mark">${done.has(source) ? "Mark not done" : "Mark done"}</button>
      <button class="danger remove" title="Delete this issue's crops and review work">Remove scrape</button>`;
    h.querySelector(".issue").onclick = () => {
      if (focus) return;
      collapsed.has(source) ? collapsed.delete(source) : collapsed.add(source);
      store.set("collapsed", [...collapsed]); render();
    };
    h.querySelector(".mark").onclick = () => markDone(source, !done.has(source));
    h.querySelector(".selissue").onclick = () => {
      const all = rs.every(r => picks.has(r.id));
      for (const r of rs) all ? picks.delete(r.id) : picks.add(r.id);
      if (isCollapsed && !all) { collapsed.delete(source); store.set("collapsed", [...collapsed]); render(); } else syncPicks();
    };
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
    t.innerHTML = `<img loading="lazy" src="${thumbUrl(cover)}">
      <div class="tt">${esc(all[0].pdf)}</div>
      <div class="ts">${rs.length !== all.length ? rs.length + " of " : ""}${all.length} crops · ${cnt("accepted")} ✓ · ${cnt("rejected")} ✗ · ${cnt("pending")} pending</div>
      <div class="bar"><span style="width:${pct("accepted")};background:#2fbf71"></span><span style="width:${pct("rejected")};background:#e5484d"></span></div>`;
    t.onclick = () => { focus = source; view = "wall"; render(); window.scrollTo(0, 0); };
    wrap.append(t);
  }
  if (!wrap.children.length) main.innerHTML = `<p style="padding:16px;color:#888">Nothing matches the current filters.</p>`;
}
// ---- multi-select: checkbox per card, Shift-click for ranges, bar at the bottom for bulk actions
let picks = new Set(), lastPick = null;
function syncPicks(){
  const live = new Set(recs.map(r => r.id));
  for (const id of [...picks]) if (!live.has(id)) picks.delete(id);
  for (const c of document.querySelectorAll("#main .card")) {
    const on = picks.has(c.dataset.id);
    c.classList.toggle("picked", on); c.querySelector(".pick").checked = on;
  }
  document.body.classList.toggle("selecting", picks.size > 0);
  document.querySelector("#selbar .n").textContent = `${picks.size} selected`;
  if (typeof xSchedule === "function") xSchedule();
}
function pickClick(id, on, range){
  if (range && lastPick) {
    const ids = [...document.querySelectorAll("#main .card")].map(c => c.dataset.id);
    const a = ids.indexOf(lastPick), b = ids.indexOf(id);
    if (a >= 0 && b >= 0) for (const x of ids.slice(Math.min(a, b), Math.max(a, b) + 1)) on ? picks.add(x) : picks.delete(x);
  }
  on ? picks.add(id) : picks.delete(id);
  lastPick = id; syncPicks();
}
const pickedRecs = () => recs.filter(r => picks.has(r.id));
async function deletePicked(){
  const rs = pickedRecs(); if (!rs.length) return;
  await deleteImages(rs, false); syncPicks();
}
document.getElementById("selAccept").onclick = () => { const rs = pickedRecs(); if (rs.length) setStatus(rs, "accepted"); };
document.getElementById("selReject").onclick = () => { const rs = pickedRecs(); if (rs.length) setStatus(rs, "rejected"); };
function selectShown(){ for (const r of recs.filter(shown)) picks.add(r.id); syncPicks(); }
for (const id of ["selAll", "rankSelAll", "viewSelAll"]) document.getElementById(id).onclick = selectShown;
function selectNone(){ picks.clear(); syncPicks(); }
for (const id of ["selClear", "rankSelNone", "viewSelNone"]) document.getElementById(id).onclick = selectNone;
document.getElementById("selDelete").onclick = deletePicked;
async function tagPicked(add){
  const inp = document.getElementById("selTags"), tags = normTags(inp.value), rs = pickedRecs();
  if (!tags.length || !rs.length) return inp.focus();
  await setTags(rs, add ? tags : [], add ? [] : tags);
}
document.getElementById("selTag").onclick = () => tagPicked(true);
document.getElementById("selUntag").onclick = () => tagPicked(false);
document.getElementById("selType").onchange = async e => {
  const type = e.target.value, rs = pickedRecs(); e.target.value = "";
  if (!type || !rs.length) return;
  if (!await post("/api/type", {ids: rs.map(r => r.id), type})) return;
  for (const r of rs) type === "auto" ? delete r.type : r.type = type;
  refresh(rs);
};
async function archive(rs, reason){
  if (!rs.length || !reason) return;
  const remove = reason === "-" ? [...new Set(rs.flatMap(r => (r.tags || []).filter(t => t.startsWith("archive:"))))] : [];
  await setTags(rs, reason === "-" ? [] : ["archive:" + reason], remove);
}
document.getElementById("selArchive").onchange = async e => {
  const reason = e.target.value; e.target.value = "";
  const rs = pickedRecs(); await archive(rs, reason);
  if (reason !== "-") { for (const r of rs) if (!shown(r)) picks.delete(r.id); syncPicks(); }
};
document.getElementById("archMode").onclick = e => {
  archMode = ARCH_MODES[(ARCH_MODES.indexOf(archMode) + 1) % ARCH_MODES.length]; store.set("archMode", archMode); archBtn(); render();
};
function archBtn(){ const b = document.getElementById("archMode"); b.textContent = "Archived: " + archMode; b.classList.toggle("on", archMode !== "hidden"); }
archBtn();
document.getElementById("selTags").onkeydown = e => { if (e.key === "Enter") tagPicked(true); };
document.addEventListener("keydown", e => {
  if (!lb.open && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "a" && !e.target.matches?.("input, textarea, select")) { e.preventDefault(); e.shiftKey ? selectNone() : selectShown(); return; }
  if (lb.open || !picks.size || e.target.matches?.("input, textarea, select")) return;
  if (e.key === "Escape") { picks.clear(); syncPicks(); }
  else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); deletePicked(); }
});
const cardEl = id => document.querySelector(`#main .card[data-id="${CSS.escape(id)}"]`);
// ---- gallery dialog: steps through the crops visible when it was opened, in wall order
const lb = document.getElementById("lb");
let lbList = [], lbIdx = 0;
function openLightbox(r){
  lbList = rank ? recs.filter(x => rankTop.has(x.id)).sort((a, b) => rank.score.get(b.id) - rank.score.get(a.id))
    : Object.entries(groupShown()).filter(([s]) => focus || !collapsed.has(s)).flatMap(([, rs]) => rs);
  lbIdx = Math.max(0, lbList.indexOf(r));
  lbRender();
  if (!lb.open) { lb.showModal(); lb.focus(); }  // focus the dialog, not its first button
}
function lbRender(){
  if (!lbList.length) { if (lb.open) lb.close(); return; }
  lbIdx = Math.min(Math.max(lbIdx, 0), lbList.length - 1);
  lb.classList.remove("cropping"); cropSel = null;
  const r = lbList[lbIdx], hadFocus = lb.querySelector(".body .tags input") === document.activeElement;
  const c = card(r, true);
  c.querySelector("img").loading = "eager";
  lb.querySelector(".body").replaceChildren(c);
  lb.classList.toggle("hasorig", !!r.orig_bbox);
  lb.querySelector(".pos").textContent = `${lbIdx + 1} / ${lbList.length} · ${r.pdf}`;
  for (const b of lb.querySelectorAll(".top button[data-s]")) b.classList.toggle("on", b.dataset.s === r.status);
  lb.querySelector(".prev").disabled = lbIdx === 0;
  lb.querySelector(".next").disabled = lbIdx === lbList.length - 1;
  for (const n of [lbList[lbIdx - 1], lbList[lbIdx + 1]]) if (n) new Image().src = imgUrl(n);
  if (hadFocus) c.querySelector(".tags input").focus();
}
function lbGo(d){ const i = lbIdx + d; if (i < 0 || i >= lbList.length) return; lbIdx = i; lbRender(); }
async function lbSet(status, advance){
  await setStatus([lbList[lbIdx]], status);
  if (advance) lbGo(1);
}
// ---- manual crop: drag a box over the image, save trims the file on disk
let cropSel = null;  // [x0, y0, x1, y1] in the image's own pixels
function cropStart(){
  const img = lb.querySelector(".body img");
  if (!img || !img.naturalWidth) return;
  lb.classList.add("cropping");
  const ov = document.createElement("div"); ov.className = "cropov";
  Object.assign(ov.style, {left: img.offsetLeft + "px", top: img.offsetTop + "px", width: img.offsetWidth + "px", height: img.offsetHeight + "px"});
  const sel = document.createElement("div"); sel.className = "sel"; ov.append(sel);
  img.after(ov);
  // object-fit:contain letterboxes the picture inside the <img> box
  const nw = img.naturalWidth, nh = img.naturalHeight;
  const k = Math.min(img.offsetWidth / nw, img.offsetHeight / nh);
  const ox = (img.offsetWidth - nw * k) / 2, oy = (img.offsetHeight - nh * k) / 2;
  const clamp = (v, hi) => Math.max(0, Math.min(hi, v));
  const toImg = e => { const b = ov.getBoundingClientRect(); return [clamp((e.clientX - b.left - ox) / k, nw), clamp((e.clientY - b.top - oy) / k, nh)]; };
  const draw = () => {
    const [x0, y0, x1, y1] = cropSel;
    Object.assign(sel.style, {display: "block", left: ox + Math.min(x0, x1) * k + "px", top: oy + Math.min(y0, y1) * k + "px",
      width: Math.abs(x1 - x0) * k + "px", height: Math.abs(y1 - y0) * k + "px"});
  };
  ov.onpointerdown = e => {
    ov.setPointerCapture(e.pointerId);
    const [x, y] = toImg(e); cropSel = [x, y, x, y]; draw();
    ov.onpointermove = ev => { [cropSel[2], cropSel[3]] = toImg(ev); draw(); };
  };
  ov.onpointerup = () => { ov.onpointermove = null; };
}
async function cropSave(){
  const r = lbList[lbIdx];
  if (!r || !cropSel) return alert("Drag over the image to select the part to keep.");
  const [x0, y0, x1, y1] = cropSel;
  const box = [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
  await cropPost(r, {id: r.id, box});
}
async function cropPost(r, body){
  const d = await post("/api/crop", body);
  if (!d) return;
  Object.assign(r, d); if (!d.orig_bbox) delete r.orig_bbox;
  refresh([r]);
}
lb.querySelector(".cropbtn").onclick = cropStart;
lb.querySelector(".cropsave").onclick = cropSave;
lb.querySelector(".cropcancel").onclick = () => lbRender();
lb.querySelector(".cropreset").onclick = () => { const r = lbList[lbIdx]; if (r && confirm("Restore the original, uncropped image?")) cropPost(r, {id: r.id, reset: true}); };
lb.addEventListener("cancel", e => { if (lb.classList.contains("cropping")) { e.preventDefault(); lbRender(); } });
lb.querySelector(".prev").onclick = () => lbGo(-1);
lb.querySelector(".next").onclick = () => lbGo(1);
lb.querySelector(".close").onclick = () => lb.close();
for (const b of lb.querySelectorAll(".top button[data-s]")) b.onclick = () => lbSet(b.dataset.s, false);
lb.querySelector(".top select.arch").onchange = async e => {
  const reason = e.target.value, r = lbList[lbIdx]; e.target.value = ""; lb.focus();
  if (!r || !reason) return;
  await archive([r], reason);
  if (reason !== "-") lbGo(1);
};
lb.onclick = e => { if (e.target === lb || e.target.classList.contains("wrap")) lb.close(); };
lb.addEventListener("close", () => {
  const r = lbList[lbIdx];
  if (r) cardEl(r.id)?.scrollIntoView({block: "nearest"});
});
lb.addEventListener("keydown", e => {
  if (e.target.matches("input")) {  // typing a tag: only Esc (leave the field) is ours
    if (e.key === "Escape") { e.preventDefault(); e.target.blur(); }
    return;
  }
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  if (lb.classList.contains("cropping")) {
    if (e.key === "Enter") { e.preventDefault(); cropSave(); }
    else if (e.key === "Escape") { e.preventDefault(); lbRender(); }
    return;
  }
  const r = lbList[lbIdx];
  switch (e.key.length === 1 ? e.key.toLowerCase() : e.key) {
    case "ArrowRight": case "ArrowDown": case "j": lbGo(1); break;
    case "ArrowLeft": case "ArrowUp": case "k": lbGo(-1); break;
    case "Home": lbIdx = 0; lbRender(); break;
    case "End": lbIdx = lbList.length - 1; lbRender(); break;
    case "a": lbSet("accepted", true); break;
    case "x": case "r": lbSet("rejected", true); break;
    case "p": lbSet("pending", false); break;
    case " ": if (r) setStatus([r], next[r.status] || "pending"); break;
    case "c": cropStart(); break;
    case "z": lb.querySelector(".top select.arch").showPicker?.(); lb.querySelector(".top select.arch").focus(); break;
    case "t": lb.querySelector(".body .tags input")?.focus(); break;
    case "Delete": case "Backspace": if (r) deleteImages([r], e.shiftKey); break;
    default: return;
  }
  e.preventDefault();
});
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
  if (rs.length === 1) { cardEl(rs[0].id)?.remove(); updateCount(); renderTagbar(); }
  else render();
  if (lb.open) { lbList = lbList.filter(r => !ids.has(r.id)); lbRender(); }
}
// re-render one card in place (keeps scroll position and focus elsewhere)
function refresh(rs){
  if (lb.open) lbRender();
  // rebuild everything only if a crop left or entered the current view; otherwise patch cards
  const olds = rs.map(r => cardEl(r.id));
  const inView = r => view === "wall" && (focus || !collapsed.has(r.source));
  if (view !== "wall" || rank || rs.some((r, i) => shown(r) !== !!olds[i] && inView(r))) return render();
  rs.forEach((r, i) => olds[i]?.replaceWith(card(r)));
  renderTagbar(); updateCount(); xSchedule();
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
// remove a tag from every crop that has it, everywhere (not just the crops shown)
async function deleteTag(t){
  const rs = recs.filter(r => (r.tags || []).includes(t));
  if (!rs.length || !confirm(`Delete the tag "${t}" from all ${rs.length} crops that have it?`)) return;
  const terms = query.split(",").map(x => x.trim()).filter(Boolean);
  if (terms.includes(t) || terms.includes("!" + t)) setQuery(terms.filter(x => x !== t && x !== "!" + t).join(", "));
  await setTags(rs, [], [t]);
  render();
}
// click: include the tag; Shift-click: exclude it; clicking the same way again clears it
function toggleQueryTag(t, exclude){
  const want = exclude ? "!" + t : t;
  const terms = query.split(",").map(x => x.trim()).filter(Boolean);
  const rest = terms.filter(x => x !== t && x !== "!" + t);
  setQuery((terms.includes(want) ? rest : [...rest, want]).join(", "));
}
document.getElementById("q").oninput = e => { query = e.target.value.toLowerCase(); render(); };
document.getElementById("magSel").onchange = e => { mag = e.target.value; render(); };
document.getElementById("decSel").onchange = e => { dec = e.target.value; render(); };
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
  if (d.items.some(i => i.name.startsWith("Export "))) { $("xlog").textContent = d.log; $("xlog").scrollTop = $("xlog").scrollHeight; }
  $("stop").disabled = !d.busy; $("prune").disabled = d.busy;
  xJobs = d.items.filter(i => i.name.startsWith("Export ") && ["queued", "running"].includes(i.state));
  $("xstop").style.display = xJobs.length ? "" : "none"; $("xrun").disabled = xJobs.some(i => i.state === "running");
  const q = d.items, cur = q.find(i => i.state === "running");
  const left = q.filter(i => i.state === "queued").length;
  $("jobstate").textContent = cur ? `Running ${cur.name}${left ? ` · ${left} more queued` : ""}` : "";
  const ql = $("qlist"); ql.innerHTML = "";
  for (const i of q) {
    const row = document.createElement("div"); row.className = "s-" + i.state;
    row.innerHTML = `<span>${icon[i.state]}</span><span class="nm" title="${esc(i.name)}">${esc(i.name)}</span>` +
      (i.state === "queued" ? `<button title="Remove from queue">×</button>` : i.state === "running" ? `<button title="Stop this job (the rest of the queue carries on)">■</button>`
        : i.state === "failed" ? `<span>exit ${i.returncode}</span>` : "");
    row.querySelector("button")?.addEventListener("click", () => post("/api/queue/cancel", {id: i.id}).then(poll));
    ql.append(row);
  }
  // pull in new crops each time an issue finishes, not just at the end
  const finished = q.filter(i => ["done", "failed", "stopped"].includes(i.state)).length;
  if (finished !== finishedSeen) { if (finishedSeen >= 0) { await reloadRecords(); loadSources(); if (xOpen()) xLoadExports(); clipStatus(); } finishedSeen = finished; }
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

// ---- export panel: LoRA training set from reviewed crops
const xFields = ["xname", "xfocus", "xtrig", "xsubj", "xstyle", "xscope", "xpreset", "xcap", "xmin"];
let xTimer = null, xExports = [], xSeq = 0;
const xOpen = () => $("export").classList.contains("open");
function xBody(){
  const v = $("xscope").value || "all", collection = v.startsWith("set:") ? v : "";
  const filter = v.startsWith("filter:") ? v.slice(7) : "";
  const scope = collection ? "collection" : filter ? "filter" : v;
  const ids = scope === "selected" ? [...picks] : scope === "shown" ? recs.filter(shown).map(r => r.id) : [];
  return {name: $("xname").value.trim() || "preview", trigger: $("xtrig").value.trim(), focus: $("xfocus").value,
    subject: normTags($("xsubj").value), style: $("xstyle").value.trim(), scope, ids, collection, filter,
    preset: $("xpreset").value, captions: $("xcap").value, min_side: +$("xmin").value};
}
function xHint(){
  const subj = $("xfocus").value === "subject";
  $("xsubjwrap").style.display = subj ? "" : "none";
  $("xhint").textContent = subj
    ? "Subject: pick crops of one subject in many looks. The trigger stands for the subject tags; captions spell out the look (style: tags) and the rest of the scene."
    : "Style: pick crops in one look with varied content. The trigger takes the look; captions describe the content, and style: tags are left out.";
}
function xSchedule(){  // may run during the first render, before the consts below exist
  if (document.getElementById("export").classList.contains("open")) { clearTimeout(xTimer); xTimer = setTimeout(xPreview, 250); } }
async function xPreview(){
  xFrom();
  const body = xBody(), seq = ++xSeq;  // only the latest preview may draw: an older, slower one can finish last
  if ((body.scope === "selected" || body.scope === "shown") && !body.ids.length) {
    $("xsum").innerHTML = `<span class="error">Nothing ${body.scope === "selected" ? "selected" : "shown"}.</span>`;
    $("xsamples").innerHTML = ""; return;
  }
  const res = await fetch("/api/export/preview", {method:"POST", headers:{"content-type":"application/json"}, body: JSON.stringify(body)});
  const d = res.ok ? await res.json() : await res.text();
  if (seq !== xSeq) return;
  if (!res.ok) { $("xsum").innerHTML = `<span class="error">${esc(d)}</span>`; return; }
  const notes = [];
  if (d.below_min_side) notes.push(`${d.below_min_side} under ${body.min_side}px (kept, softer detail)`);
  if (d.too_small) notes.push(`${d.too_small} too small, skipped`);
  if (d.duplicates) notes.push(`${d.duplicates} near-duplicates dropped`);
  if (d.unreadable) notes.push(`${d.unreadable} unreadable`);
  $("xsum").innerHTML = `<span class="${d.size_check.level}">${esc(d.size_check.message)}</span>` +
    (notes.length ? ` <span class="note">· ${esc(notes.join(" · "))}</span>` : "");
  $("xsamples").innerHTML = d.samples.map(x =>
    `<div><img loading="lazy" src="/thumb/${encodeURI(x.file)}${x.v ? "?v=" + x.v : ""}"><p>${x.caption === null ? "<i>no caption</i>" : esc(x.caption)}</p></div>`).join("");
}
// every set: tag becomes a scope; the export keeps the tag, so a re-run picks up crops added since
function xCollections(){
  const g = document.getElementById("xsets"), sel = document.getElementById("xscope");
  if (!g) return;
  const counts = {};
  for (const r of recs) for (const t of r.tags || []) if (t.startsWith("set:")) counts[t] = (counts[t] || 0) + 1;
  const want = sel.value || store.get("export", {}).xscope;
  g.innerHTML = Object.keys(counts).sort().map(t => `<option value="${esc(t)}">${esc(t.slice(4))} (${counts[t]})</option>`).join("");
  sel.value = [...sel.options].some(o => o.value === want) ? want : "all";
}
async function xLoadExports(){
  xExports = await (await fetch("/api/exports")).json();
  $("xnames").innerHTML = xExports.map(e => `<option value="${esc(e.name)}">${e.incomplete ? "unfinished, export again" : `${e.count} images · ${esc((e.updated || "").slice(0, 10))}`}</option>`).join("");
}
function xApply(st){
  $("xtrig").value = st.trigger || ""; $("xstyle").value = st.style || ""; $("xfocus").value = st.focus || "style";
  $("xsubj").value = (st.subject || []).join(", "); $("xpreset").value = st.preset || "replicate";
  $("xcap").value = st.captions || "natural"; $("xmin").value = String(st.min_side || 1024);
  const set = (st.tags || []).find(t => t.startsWith("set:"));
  if (set && [...$("xscope").options].some(o => o.value === set)) $("xscope").value = set;
  if (st.filter && [...$("xscope").options].some(o => o.value === "filter:" + st.filter)) $("xscope").value = "filter:" + st.filter;
}
// what the panel exports follows what you're looking at: the selection, a collection you clicked, or the filtered view
function xAutoScope(){
  const terms = query.split(",").map(t => t.trim()).filter(Boolean);
  const narrowed = recs.some(r => !shown(r));
  let v = "all";
  if (picks.size) v = "selected";
  // a clicked collection chip: export the collection itself (re-read each run), if the screen shows exactly it
  else if (terms.length === 1 && terms[0].startsWith("set:") && !rank
           && recs.every(r => shown(r) === (r.tags || []).includes(terms[0]))
           && [...$("xscope").options].some(o => o.value === terms[0])) v = terms[0];
  else if (narrowed) v = "shown";
  $("xscope").value = v;
  if (v.startsWith("set:") && !$("xname").value.trim()) $("xname").value = v.slice(4);
  store.set("export", Object.fromEntries(xFields.map(f => [f, $(f).value])));
}
function xFrom(){
  const sel = $("xscope"), v = sel.value, n = recs.filter(shown).length;
  sel.querySelector('option[value="selected"]').textContent = `Selected (${picks.size})`;
  sel.querySelector('option[value="shown"]').textContent = `Shown now (${n})`;
  $("xfrom").textContent = v === "selected" ? `the ${picks.size} crops you selected`
    : v === "shown" ? `the ${n} crops on screen now`
    : v.startsWith("set:") ? `every crop tagged ${v}, re-read on each export`
    : v.startsWith("filter:") ? `crops matching the saved filter "${v.slice(7)}", re-read on each export`
    : "every accepted image crop";
}
function xOpenPanel(){
  if (!xOpen()) $("export").classList.add("open");
  xLoadExports(); xAutoScope(); xHint(); xPreview(); $("export").scrollIntoView({block: "nearest"});
}
$("exportToggle").onclick = () => xOpen() ? $("export").classList.remove("open") : xOpenPanel();
$("selExport").onclick = xOpenPanel;
$("xstop").onclick = async () => {
  for (const i of xJobs) await post("/api/queue/cancel", {id: i.id});
  poll();
};
for (const id of xFields) $(id).addEventListener(id === "xname" ? "change" : "input", () => {
  if (id === "xname") { const e = xExports.find(e => e.name === $("xname").value.trim()); if (e) xApply(e.settings); }
  if (id === "xscope" && !$("xname").value.trim()) {
    const v = $("xscope").value;
    if (v.startsWith("set:")) $("xname").value = v.slice(4);
    else if (v.startsWith("filter:")) $("xname").value = v.slice(7).replace(/[^A-Za-z0-9._-]+/g, "_");
  }
  store.set("export", Object.fromEntries(xFields.map(f => [f, $(f).value])));
  xHint(); xSchedule();
});
for (const id of ["xfocus", "xscope", "xpreset", "xcap", "xmin"]) $(id).addEventListener("change", () => $(id).dispatchEvent(new Event("input")));
for (const [f, v] of Object.entries(store.get("export", {}))) if ($(f) && v !== undefined) $(f).value = v;
xCollections();
$("xrun").onclick = async () => {
  const body = xBody();
  if (!$("xname").value.trim()) return alert("Give the export a name first.");
  if (!body.trigger && !confirm("No trigger word: the LoRA will apply without one. Export anyway?")) return;
  if (body.focus === "subject" && !body.subject.length && ["all", "collection", "filter"].includes(body.scope))
    return alert("Subject focus needs subject tags: the tags the trigger stands for.");
  const d = await post("/api/export", body);
  if (!d) return;
  $("xlog").textContent = "Queued…"; startPolling();
};

// ---- filter builder UI
const FB_FIELDS = {type: "Type", style: "Style", subject: "Subject", collection: "Collection", archive: "Archived as", size: "Size", tag: "Any tag",
  magazine: "Magazine", decade: "Decade", status: "Status", issue: "Issue name"};
let fbSaved = {};
// values to offer for a field, with crop counts
function fbValues(field){
  const c = {}, add = k => { if (k) c[k] = (c[k] || 0) + 1; };
  for (const r of recs) {
    if (field === "type") add(kindOf(r));
    else if (field === "magazine") add(magOf(r.pdf));
    else if (field === "decade") add(decOf(r.pdf));
    else if (field === "status") add(r.status);
    else if (field === "size") add(sizeOf(r));
    else for (const t of r.tags || []) {
      if (field === "tag") add(t);
      else if (field === "style" && t.startsWith("style:")) add(t.slice(6));
      else if (field === "collection" && t.startsWith("set:")) add(t.slice(4));
      else if (field === "archive" && t.startsWith("archive:")) add(t.slice(8));
      else if (field === "subject" && !t.startsWith("set:") && !t.startsWith("style:") && !t.startsWith("archive:")) add(t.startsWith("subject:") ? t.slice(8) : t);
    }
  }
  return c;
}
const fbClean = () => ({match: fb.match, rules: fb.rules.filter(x => x.value).map(({field, op, value}) => ({field, op, value}))});
function fbRender(){
  $("fbMatch").value = fb.match;
  const rows = $("fbRows"); rows.innerHTML = "";
  fb.rules.forEach((x, i) => {
    const row = document.createElement("div"); row.className = "fbrow";
    const isText = x.field === "issue";
    const opName = k => isText ? (k === "is" ? "contains" : "doesn't contain") : (k === "is" ? "is" : "is not");
    let val;
    if (isText) val = `<input class="v" type="text" value="${esc(x.value)}" placeholder="part of the issue name">`;
    else {
      const c = fbValues(x.field);
      if (x.value && !(x.value in c)) c[x.value] = 0;
      const label = k => x.field === "type" ? (KIND_NAMES[k] || k) : k;
      val = `<select class="v"><option value="">choose…</option>` + Object.keys(c).sort()
        .map(k => `<option value="${esc(k)}"${k === x.value ? " selected" : ""}>${esc(label(k))} (${c[k]})</option>`).join("") + `</select>`;
    }
    row.innerHTML = `<select class="f">${Object.entries(FB_FIELDS).map(([k, l]) => `<option value="${k}"${k === x.field ? " selected" : ""}>${l}</option>`).join("")}</select>` +
      `<select class="o">${["is", "not"].map(k => `<option value="${k}"${k === x.op ? " selected" : ""}>${opName(k)}</option>`).join("")}</select>` +
      val + `<button class="rm" title="Remove this rule">×</button>`;
    row.querySelector(".f").onchange = e => { x.field = e.target.value; x.value = ""; fbChanged(true); };
    row.querySelector(".o").onchange = e => { x.op = e.target.value; fbChanged(); };
    row.querySelector(".v").addEventListener(isText ? "input" : "change", e => { x.value = e.target.value.trim(); fbChanged(); });
    row.querySelector(".rm").onclick = () => { fb.rules.splice(i, 1); fbChanged(true); };
    rows.append(row);
  });
  $("fbName").value = fbActive;
  fbBadge();
}
function fbBadge(){
  const n = fbClean().rules.length, saved = fbSaved[fbActive];
  $("fbToggle").textContent = n ? `Filters… (${n})` : "Filters…";
  $("fbToggle").classList.toggle("on", n > 0);
  const same = saved && JSON.stringify(saved) === JSON.stringify(fbClean());
  $("fbState").textContent = !fbActive ? "" : same ? `· saved as "${fbActive}"` : saved ? `· "${fbActive}" edited, not saved` : "";
  $("fbDelete").disabled = !saved;
  const sel = $("fbSaved");
  sel.innerHTML = `<option value="">Saved filters</option>` + Object.keys(fbSaved).sort()
    .map(k => `<option value="${esc(k)}">${esc(k)}${k === fbActive && !same ? " (edited)" : ""}</option>`).join("") +
    (n ? `<option value="__clear">— clear filter —</option>` : "");
  sel.value = fbActive in fbSaved ? fbActive : "";
}
function fbChanged(rebuild){
  store.set("fb", fb); store.set("fbName", fbActive);
  rebuild ? fbRender() : fbBadge();
  render();
}
function fbLoad(name){
  fb = name && fbSaved[name] ? JSON.parse(JSON.stringify(fbSaved[name])) : {match: "all", rules: []};
  fbActive = name && fbSaved[name] ? name : "";
  fbChanged(true);
}
function xFilters(){
  const g = $("xfilters"), sel = $("xscope");
  g.innerHTML = Object.keys(fbSaved).sort().map(k => `<option value="filter:${esc(k)}">${esc(k)}</option>`).join("");
  const want = store.get("export", {}).xscope;
  if (sel.value === "all" && want && [...sel.options].some(o => o.value === want)) sel.value = want;
}
async function fbSavePost(body){
  const d = await post("/api/filters", body);
  if (!d) return false;
  fbSaved = d; xFilters(); return true;
}
$("fbToggle").onclick = () => { $("fb").classList.toggle("open"); if ($("fb").classList.contains("open")) fbRender(); };
$("fbMatch").onchange = e => { fb.match = e.target.value; fbChanged(); };
$("fbAdd").onclick = () => { fb.rules.push({field: "style", op: "is", value: ""}); fbChanged(true); };
$("fbClear").onclick = () => { fb = {match: "all", rules: []}; fbActive = ""; fbChanged(true); };
$("fbSaved").onchange = e => {
  const v = e.target.value;
  fbLoad(v === "__clear" ? "" : v);
};
$("fbSave").onclick = async () => {
  const name = $("fbName").value.trim().replace(/ +/g, " ");
  if (!name) return $("fbName").focus();
  if (!fbClean().rules.length) return alert("Add at least one rule with a value first.");
  if (name in fbSaved && name !== fbActive && !confirm(`Replace the saved filter "${name}"?`)) return;
  if (await fbSavePost({name, filter: fbClean()})) { fbActive = name; fbChanged(true); }
};
$("fbDelete").onclick = async () => {
  if (!(fbActive in fbSaved) || !confirm(`Delete the saved filter "${fbActive}"? Exports made from it can't be re-run until a filter with that name exists again.`)) return;
  if (await fbSavePost({name: fbActive, delete: true})) { fbActive = ""; fbChanged(true); }
};
fetch("/api/filters").then(r => r.json()).then(d => { fbSaved = d; fbBadge(); xFilters(); });

// ---- CLIP: more like these / search in images
async function clipStatus(){
  clipState = await (await fetch("/api/clip")).json();
  const n = $("clipnote");
  if (!clipState.available) {
    $("vq").placeholder = "Image search: uv sync --extra clip"; $("vq").disabled = true; $("selLike").disabled = true;
    n.textContent = ""; return;
  }
  n.innerHTML = clipState.missing
    ? `${clipState.missing} of ${clipState.total} crops not in the image index <button id="clipIndex">Update index</button>`
    : `Image index: all ${clipState.total} crops`;
  $("clipIndex")?.addEventListener("click", clipIndex);
  $("rankbar").classList.toggle("on", !!rank || clipState.missing > 0);
  renderTagbar();
}
async function clipIndex(){
  if (!await post("/api/clip/index", {})) return;
  $("clipnote").textContent = "Indexing… (progress in Scrape… log)"; startPolling();
}
async function clipRank(body, label){
  $("ranklabel").textContent = "Ranking…"; $("rankbar").classList.add("on");
  const d = await post("/api/clip/search", body);
  if (!d) { $("ranklabel").textContent = ""; return; }
  if (body.tag) {
    label = `Suggestions for ${body.tag}: crops without it, ranked by ` +
      [d.examples ? `the ${d.examples} already tagged` : "", d.prompt ? `"${d.prompt}"` : ""].filter(Boolean).join(" + ");
    $("selTags").value = body.tag;
  }
  rank = {label, order: d.ranked.map(x => x[0]), score: new Map(d.ranked)};
  $("ranklabel").textContent = label + (d.unindexed ? ` · ${d.unindexed} crops not indexed yet` : "");
  view = "wall"; focus = null; render(); window.scrollTo(0, 0); clipStatus();
}
$("vq").onkeydown = e => {
  if (e.key !== "Enter") return;
  const q = $("vq").value.trim();
  if (!q) return clearRank();
  // "subject:robot" or "subject:robot = a tin robot": suggest crops for that tag
  const m = q.match(/^((?:set|style|subject):[^=]+?) *(?:= *(.*))?$/i);
  if (m) return clipRank({tag: m[1].toLowerCase(), text: m[2] || ""});
  clipRank({text: q}, `Best matches for "${q}"`);
};
$("selLike").onclick = () => {
  const ids = [...picks]; if (!ids.length) return;
  clipRank({ids}, `Most like the ${ids.length} selected crop${ids.length > 1 ? "s" : ""}`);
};
function suggestTag(t){ $("vq").value = t; clipRank({tag: t}); }
function clearRank(){ rank = null; $("vq").value = ""; $("ranklabel").textContent = ""; render(); clipStatus(); }
$("rankClear").onclick = clearRank;
$("rankTop").onchange = e => { rankN = +e.target.value; render(); };
clipStatus();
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

    def cancel(self, item_id: int) -> None:
        """Cancel one job: drop it if queued, stop it if running. The rest of the queue carries on."""
        with self.cond:
            self.items = [i for i in self.items if not (i["id"] == item_id and i["state"] == "queued")]
            cur = next((i for i in self.items if i["id"] == item_id and i["state"] == "running"), None)
            if cur and self.proc and self.proc.poll() is None:
                self._halt = True
                self.proc.terminate()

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
                if self._halt:
                    self._log_line(f"Stopped: {item['name']}")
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


THUMB_PX = 480


def _thumb(out_dir: Path, file: str) -> Path:
    return out_dir / "_thumbs" / (file + ".jpg")


def thumbnail(out_dir: Path, file: str) -> Path | None:
    """Small JPEG for the grid, made on first request and redone whenever the crop file is newer."""
    f = (out_dir / file).resolve()
    t = _thumb(out_dir, file).resolve()
    if out_dir not in f.parents or out_dir not in t.parents or not f.is_file():
        return None
    if t.is_file() and t.stat().st_mtime_ns >= f.stat().st_mtime_ns:
        return t
    with Image.open(f) as im:
        im.draft("RGB", (THUMB_PX, THUMB_PX))  # fast JPEG downscale on decode
        im = im.convert("L" if im.mode in ("1", "L", "LA", "I;16") else "RGB")
        im.thumbnail((THUMB_PX, THUMB_PX), Image.LANCZOS)
        t.parent.mkdir(parents=True, exist_ok=True)
        tmp = t.with_name(f"{t.name}.{threading.get_ident()}.tmp")
        im.save(tmp, "JPEG", quality=82, optimize=True)
    tmp.replace(t)  # atomic: parallel requests for the same thumb can't see a half-written file
    return t


def drop_thumb(out_dir: Path, file: str) -> None:
    _thumb(out_dir, file).unlink(missing_ok=True)


def _original(out_dir: Path, rec: dict) -> Path:
    """Where the uncropped file is kept after a manual crop (keyed by id, so prune doesn't orphan it)."""
    return out_dir / "_originals" / rec["id"]


def crop_record(out_dir: Path, rec: dict, box: list[int] | None) -> None:
    """Re-crop one crop to box (pixel coords of the current image), or restore the original if box is None.

    The first crop backs the file up to _originals/; later crops cut from that backup so a
    JPEG isn't re-encoded generation after generation, and the record's page bbox stays exact.
    """
    f = (out_dir / rec["file"]).resolve()
    orig = _original(out_dir, rec).resolve()
    if out_dir not in f.parents or out_dir not in orig.parents or not f.is_file():
        raise ValueError("image file missing")
    if box is None:
        if not orig.is_file() or "orig_bbox" not in rec:
            raise ValueError("no original to restore")
        shutil.move(orig, f)
        rec["bbox"] = rec.pop("orig_bbox")
    else:
        with Image.open(f) as im:
            w, h = im.size
        x0, y0, x1, y1 = (int(round(float(v))) for v in box)
        x0, x1 = sorted((max(0, min(w, x0)), max(0, min(w, x1))))
        y0, y1 = sorted((max(0, min(h, y0)), max(0, min(h, y1))))
        if x1 - x0 < 8 or y1 - y0 < 8:
            raise ValueError("crop is too small")
        if not orig.is_file():
            orig.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, orig)
            rec["orig_bbox"] = list(rec["bbox"])
        # offset of the current image inside the original
        ox, oy = rec["bbox"][0] - rec["orig_bbox"][0], rec["bbox"][1] - rec["orig_bbox"][1]
        with Image.open(orig) as im:
            out = im.crop((ox + x0, oy + y0, ox + x1, oy + y1))
        kw = {"quality": 92} if f.suffix.lower() in (".jpg", ".jpeg", ".webp") else {}
        out.save(f, **kw)
        bx, by = rec["bbox"][0], rec["bbox"][1]
        rec["bbox"] = [bx + x0, by + y0, bx + x1, by + y1]
    with Image.open(f) as im:
        rec["phash"] = to_hex(phash(im))
    rec["v"] = rec.get("v", 0) + 1  # cache-buster for the page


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
        drop_thumb(out_dir, r["file"])
        o = _original(out_dir, r)
        if o.exists():
            o.unlink()
            dirs.add(o.parent)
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


def export_options(body: dict, out_dir: Path):
    """ExportOptions from the Export panel; scope "all" uses the default filters, otherwise explicit ids."""
    from .export import KINDS, ExportOptions

    name = str(body.get("name") or "").strip()
    if not name:
        raise ValueError("Give the export a name")
    scope = body.get("scope")
    ids = [str(i) for i in body.get("ids") or []] if scope in ("selected", "shown") else []
    if scope in ("selected", "shown") and not ids:
        raise ValueError("Nothing in scope: select or show some crops first")
    extra = {}
    if scope == "filter":
        from .filters import get_filter, mentions_status

        fname = str(body.get("filter") or "")
        flt = get_filter(out_dir, fname)  # raises ValueError if missing
        # rejected crops stay out unless the filter itself has a status rule
        extra = {"filter": fname, "status": "any" if mentions_status(flt) else "unrejected", "kinds": list(KINDS)}
    elif scope == "collection":
        tag = " ".join(str(body.get("collection") or "").lower().split())
        if not tag.startswith("set:") or len(tag) < 5:
            raise ValueError("Pick a collection (a set: tag)")
        # everything put in the collection except rejected crops, whatever its kind
        extra = {"tags": [tag], "status": "unrejected", "kinds": list(KINDS)}
    return ExportOptions(
        name=name, preset=str(body.get("preset") or "replicate"), trigger=str(body.get("trigger") or "").strip(),
        style=str(body.get("style") or "").strip(), focus=str(body.get("focus") or "style"),
        subject=norm_tags(body.get("subject") or []), captions=str(body.get("captions") or "natural"),
        min_side=int(body.get("min_side") or 1024), ids=ids, **extra,
    )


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
    cache = {"key": None, "json": "[]", "sources": set()}
    cache_lock = threading.Lock()

    clip_cache = {"key": None, "index": None}

    def clip_index():
        """The CLIP index, re-read only when its file changes (an index job rewrites it)."""
        from . import embed

        p = embed.index_path(out_dir)
        key = p.stat().st_mtime_ns if p.exists() else None
        with cache_lock:
            if key != clip_cache["key"] or clip_cache["index"] is None:
                clip_cache.update(key=key, index=embed.Index.load(out_dir))
            return clip_cache["index"]

    def records_json() -> tuple[str, set[str]]:
        """Manifest as JSON, re-parsed only when manifest.jsonl changes on disk."""
        mp = out_dir / "manifest.jsonl"
        try:
            st = mp.stat()
            key = (st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            key = None
        with cache_lock:
            if key != cache["key"]:
                man = Manifest(out_dir)
                cache.update(key=key, json=json.dumps(man.records), sources=man.sources())
            return cache["json"], cache["sources"]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str, cache: bool = False) -> None:
            self.send_response(code)
            self.send_header("content-type", ctype)
            # images: URLs change (?v=) when a crop is edited; revalidate cheaply otherwise
            self.send_header("cache-control", "max-age=3600" if cache else "no-store")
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
                data = records_json()[0].replace("</", "<\\/")
                page = PAGE.replace("__RECORDS__", data).replace("__DONE__", json.dumps(sorted(load_done(out_dir)))).replace("__MAGS__", json.dumps(load_aliases(out_dir)).replace("</", "<\\/"))
                return self._send(200, page.encode(), "text/html; charset=utf-8")
            if path == "/api/records":
                return self._send(200, records_json()[0].encode(), "application/json")
            if path == "/api/sources":
                from . import detect_yolo

                return self._json({
                    "dir": str(src_dir),
                    "sources": list_sources(src_dir, records_json()[1], load_done(out_dir)),
                    "done_sources": sorted(load_done(out_dir)),
                    "yolo": detect_yolo.available(),
                })
            if path == "/api/job":
                return self._json(job.state())
            if path == "/api/filters":
                return self._json(load_filters(out_dir))
            if path == "/api/clip":
                from . import embed

                if not embed.available():
                    return self._json({"available": False})
                return self._json(embed.status(out_dir, json.loads(records_json()[0])))
            if path == "/api/exports":
                from .export import list_exports

                return self._json(list_exports(out_dir / "exports"))
            if path.startswith("/thumb/"):
                try:
                    t = thumbnail(out_dir, path[7:])
                except OSError:
                    t = None  # unreadable image: fall through to 404, the page falls back to /img
                if t:
                    return self._send(200, t.read_bytes(), "image/jpeg", cache=True)
            if path.startswith("/img/"):
                f = (out_dir / path[5:]).resolve()
                if out_dir in f.parents and f.is_file():
                    ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                    return self._send(200, f.read_bytes(), ctype, cache=True)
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
                    idx = {r["id"]: r for r in man.records}
                    for rid in body.get("ids", []):
                        rec = idx.get(rid)
                        if rec:
                            rec["status"] = status
                    man.save()
                return self._json({})

            if path == "/api/filters":
                body = self._body()
                try:
                    with save_lock:
                        d = save_filter(out_dir, str(body.get("name") or ""), None if body.get("delete") else body.get("filter") or {})
                except ValueError as e:
                    return self._text(str(e), 400)
                return self._json(d)

            if path == "/api/clip/index":
                if not job.add("Update image index", "embed", ["embed", str(out_dir)]):
                    return self._text("The image index is already being updated", 409)
                return self._json({"queued": 1})

            if path == "/api/clip/search":
                from . import embed

                if not embed.available():
                    return self._text("CLIP isn't installed: uv sync --extra clip", 400)
                body = self._body()
                idx = clip_index()
                try:
                    if body.get("tag"):
                        d = embed.suggest(idx, Manifest(out_dir).records, str(body["tag"]), str(body.get("text") or ""))
                        return self._json({"ranked": [[i, round(sc, 4)] for i, sc in d["ranked"]],
                                           "examples": d["examples"], "prompt": d["prompt"],
                                           "unindexed": len(json.loads(records_json()[0])) - len(idx.ids)})
                    if body.get("text"):
                        ranked = idx.rank(embed.encode_text(str(body["text"])))
                    else:
                        ranked = idx.similar([str(i) for i in body.get("ids") or []])
                except (ValueError, RuntimeError) as e:
                    return self._text(str(e), 400)
                return self._json({"ranked": [[i, round(sc, 4)] for i, sc in ranked],
                                   "unindexed": len(json.loads(records_json()[0])) - len(idx.ids)})

            if path == "/api/type":
                from .export import KINDS

                body = self._body()
                kind = body.get("type")
                if kind not in (*KINDS, "auto"):
                    return self._text("bad type", 400)
                with save_lock:
                    man = Manifest(out_dir)
                    idx = {r["id"]: r for r in man.records}
                    for rid in body.get("ids", []):
                        if rec := idx.get(rid):
                            if kind == "auto":
                                rec.pop("type", None)
                            else:
                                rec["type"] = kind
                    man.save()
                return self._json({})

            if path == "/api/tags":
                body = self._body()
                add, remove = norm_tags(body.get("add", [])), set(norm_tags(body.get("remove", [])))
                out = {}
                with save_lock:
                    man = Manifest(out_dir)
                    idx = {r["id"]: r for r in man.records}
                    for rid in body.get("ids", []):
                        rec = idx.get(rid)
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
                        _original(out_dir, r).unlink(missing_ok=True)
                        drop_thumb(out_dir, r["file"])
                    man.save()
                return self._json({"deleted": len(gone)})

            if path == "/api/crop":
                body = self._body()
                with save_lock:
                    man = Manifest(out_dir)
                    rec = man.by_id(str(body.get("id", "")))
                    if not rec:
                        return self._text("unknown crop", 404)
                    try:
                        crop_record(out_dir, rec, None if body.get("reset") else body.get("box"))
                    except (ValueError, TypeError, OSError) as e:
                        return self._text(f"crop failed: {e}", 400)
                    man.save()
                return self._json(rec)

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

            if path in ("/api/export/preview", "/api/export"):
                from . import export as xp

                body = self._body()
                try:
                    opt = export_options(body, out_dir)
                    if path == "/api/export/preview":
                        return self._json(xp.preview(out_dir, opt))
                    xp._check(opt)
                except (ValueError, TypeError) as e:
                    return self._text(str(e), 400)
                if opt.focus == "subject" and not (opt.subject or opt.ids):
                    return self._text("Subject focus needs subject tags (what the trigger stands for)", 400)
                key = xp.slug(opt.name)
                ids_file = out_dir / "exports" / "_ids" / f"{key}.txt"
                ids_file.parent.mkdir(parents=True, exist_ok=True)
                ids_file.write_text("\n".join(opt.ids))
                args = ["export", str(out_dir), "-n", opt.name, "--preset", opt.preset, "-t", opt.trigger,
                        "-s", opt.style, "--focus", opt.focus, "--subject", ",".join(opt.subject),
                        "--captions", opt.captions, "--min-side", str(opt.min_side), "--ids", str(ids_file),
                        "--filter", opt.filter, "--issues", "", "--tags", ",".join(opt.tags), "--status", opt.status, "--kinds", ",".join(opt.kinds)]
                if not job.add(f"Export {opt.name}", f"export:{key}", args):
                    return self._text(f"Export {opt.name} is already queued", 409)
                return self._json({"queued": 1})

            if path == "/api/stop":
                job.stop()
                return self._json({})

            if path == "/api/queue/remove":
                job.remove(int(self._body().get("id", 0)))
                return self._json({})

            if path == "/api/queue/cancel":
                job.cancel(int(self._body().get("id", 0)))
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
            drop_thumb(out_dir, r["file"])
            r["file"] = f"_rejected/{r['file']}"
            moved += 1
    man.save()
    return moved
