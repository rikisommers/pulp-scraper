"""Local review page: click crops to reject/accept; writes back to manifest."""

from __future__ import annotations

import json
import mimetypes
import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .manifest import Manifest

PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>pulpscrape review</title>
<style>
 body{font:14px system-ui,sans-serif;margin:0;background:#16161a;color:#ddd}
 header{position:sticky;top:0;background:#16161a;padding:10px 16px;border-bottom:1px solid #333;display:flex;gap:8px;align-items:center;z-index:1}
 button{background:#2a2a31;color:#ddd;border:1px solid #444;border-radius:6px;padding:6px 10px;cursor:pointer}
 button.on{background:#4a5cff;border-color:#4a5cff;color:#fff}
 #count{margin-left:auto;color:#999}
 h2{font-size:15px;margin:18px 16px 8px;color:#aaa}
 .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px;padding:0 16px}
 .card{background:#222228;border:2px solid transparent;border-radius:8px;overflow:hidden;cursor:pointer}
 .card img{width:100%;height:220px;object-fit:contain;background:#fff;display:block}
 .card .m{padding:6px 8px;font-size:12px;color:#999;display:flex;justify-content:space-between}
 .card.accepted{border-color:#2fbf71}.card.rejected{border-color:#e5484d;opacity:.45}
</style></head><body>
<header>
 <button data-f="all" class="on">All</button><button data-f="pending">Pending</button>
 <button data-f="accepted">Accepted</button><button data-f="rejected">Rejected</button>
 <span style="width:12px"></span>
 <button data-k="all" class="on">Any kind</button><button data-k="illustration">Art</button><button data-k="ornament">Ornaments</button>
 <button id="acceptAll">Accept all pending shown</button>
 <span id="count"></span>
</header>
<main id="main"></main>
<script>
const recs = __RECORDS__;
let filter = "all", kind = "all";
const shown = r => (filter==="all"||r.status===filter) && (kind==="all"||(r.kind||"illustration")===kind);
const next = {pending:"rejected", rejected:"accepted", accepted:"pending"};
function render(){
  const main = document.getElementById("main"); main.innerHTML = "";
  const groups = {};
  for (const r of recs) if (shown(r)) (groups[r.pdf] ??= []).push(r);
  for (const [pdf, rs] of Object.entries(groups)) {
    const h = document.createElement("h2"); h.textContent = `${pdf} (${rs.length})`; main.append(h);
    const g = document.createElement("div"); g.className = "grid"; main.append(g);
    for (const r of rs) {
      const c = document.createElement("div"); c.className = "card " + r.status;
      c.title = "Click: pending -> rejected -> accepted";
      c.innerHTML = `<img loading="lazy" src="/img/${encodeURI(r.file)}"><div class="m"><span>p${r.page} · ${r.label}</span><span>${r.detector} ${r.score}</span></div>`;
      c.onclick = () => setStatus(r, next[r.status] || "pending", c);
      g.append(c);
    }
  }
  const n = s => recs.filter(r=>r.status===s).length;
  document.getElementById("count").textContent = `${recs.length} crops · ${n("accepted")} accepted · ${n("rejected")} rejected · ${n("pending")} pending`;
}
async function setStatus(r, status, el){
  const res = await fetch("/api/status", {method:"POST", headers:{"content-type":"application/json"}, body: JSON.stringify({ids:[r.id], status})});
  if (!res.ok) return alert("save failed");
  r.status = status;
  render();
}
document.querySelectorAll("header button[data-f]").forEach(b => b.onclick = () => {
  filter = b.dataset.f; document.querySelectorAll("header button[data-f]").forEach(x=>x.classList.toggle("on", x===b)); render();
});
document.querySelectorAll("header button[data-k]").forEach(b => b.onclick = () => {
  kind = b.dataset.k; document.querySelectorAll("header button[data-k]").forEach(x=>x.classList.toggle("on", x===b)); render();
});
document.getElementById("acceptAll").onclick = async () => {
  const ids = recs.filter(r=>r.status==="pending" && shown(r)).map(r=>r.id);
  if (!ids.length) return;
  const res = await fetch("/api/status", {method:"POST", headers:{"content-type":"application/json"}, body: JSON.stringify({ids, status:"accepted"})});
  if (!res.ok) return alert("save failed");
  for (const r of recs) if (ids.includes(r.id)) r.status = "accepted";
  render();
};
render();
</script></body></html>
"""


def serve(out_dir: Path, port: int = 8765) -> None:
    out_dir = out_dir.resolve()
    man = Manifest(out_dir)
    if not man.records:
        raise SystemExit(f"No manifest records in {out_dir}")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = unquote(urlparse(self.path).path)
            if path == "/":
                data = json.dumps(man.records).replace("</", "<\\/")
                return self._send(200, PAGE.replace("__RECORDS__", data).encode(), "text/html; charset=utf-8")
            if path.startswith("/img/"):
                f = (out_dir / path[5:]).resolve()
                if out_dir in f.parents and f.is_file():
                    ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                    return self._send(200, f.read_bytes(), ctype)
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if self.path != "/api/status":
                return self._send(404, b"not found", "text/plain")
            body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
            status = body.get("status")
            if status not in ("pending", "accepted", "rejected"):
                return self._send(400, b"bad status", "text/plain")
            for rid in body.get("ids", []):
                rec = man.by_id(rid)
                if rec:
                    rec["status"] = status
            man.save()
            self._send(200, b"{}", "application/json")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Reviewing {len(man.records)} crops at http://127.0.0.1:{port}  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def prune(out_dir: Path) -> None:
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
    print(f"Moved {moved} rejected crops to {out_dir / '_rejected'}")
