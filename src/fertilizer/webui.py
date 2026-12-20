"""Web UI for monitoring the fertilizer-ng daemon.

A small FastAPI app serving a self-contained dashboard (inline HTML/CSS/JS, no
external assets) plus a JSON API. It reads the shared :data:`~fertilizer.status.STATUS`
object that the daemon updates in-process.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from . import __version__
from .status import STATUS

app = FastAPI(title="fertilizer-ng", version=__version__)


@app.get("/api/status")
def api_status() -> dict:
    return STATUS.to_dict()


@app.get("/api/events")
def api_events() -> list[dict]:
    return STATUS.events_list()


@app.get("/api/logs")
def api_logs() -> list[str]:
    return STATUS.logs_list()


@app.get("/api/health")
def api_health() -> dict:
    return {"ok": True, "version": __version__}


_DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>fertilizer-ng</title>
<style>
  :root {
    --bg:#0d1117; --panel:#161b22; --border:#30363d; --fg:#e6edf3;
    --muted:#8b949e; --accent:#3fb950; --blue:#58a6ff; --red:#f85149;
    --yellow:#d29922; --purple:#bc8cff;
  }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--fg);
         font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif; }
  header { display:flex; align-items:center; gap:12px; padding:16px 24px;
           border-bottom:1px solid var(--border); background:var(--panel); }
  header h1 { font-size:18px; margin:0; font-weight:600; }
  .badge { padding:2px 10px; border-radius:12px; font-size:12px; font-weight:600; }
  .badge.run { background:rgba(63,185,80,.15); color:var(--accent); }
  .badge.stop { background:rgba(248,81,73,.15); color:var(--red); }
  .muted { color:var(--muted); }
  main { padding:24px; max-width:1200px; margin:0 auto; }
  .cards { display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:12px; margin-bottom:24px; }
  .card { background:var(--panel); border:1px solid var(--border); border-radius:8px; padding:16px; }
  .card .num { font-size:28px; font-weight:700; }
  .card .lbl { color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.5px; }
  .card.matched .num { color:var(--blue); }
  .card.injected .num { color:var(--accent); }
  .card.errors .num { color:var(--red); }
  .card.nomatch .num { color:var(--yellow); }
  h2 { font-size:15px; margin:24px 0 12px; color:var(--muted); text-transform:uppercase; letter-spacing:.5px; }
  table { width:100%; border-collapse:collapse; background:var(--panel);
          border:1px solid var(--border); border-radius:8px; overflow:hidden; }
  th,td { text-align:left; padding:8px 12px; border-bottom:1px solid var(--border); vertical-align:top; }
  th { color:var(--muted); font-size:12px; text-transform:uppercase; }
  tr:last-child td { border-bottom:none; }
  .tag { display:inline-block; padding:1px 8px; border-radius:10px; font-size:11px; font-weight:600; }
  .tag.RED { background:rgba(248,81,73,.15); color:var(--red); }
  .tag.OPS { background:rgba(88,166,255,.15); color:var(--blue); }
  .st { font-weight:600; }
  .st.injected,.st.matched { color:var(--accent); }
  .st.dry_run { color:var(--purple); }
  .st.no_match,.st.no_results { color:var(--yellow); }
  .st.error { color:var(--red); }
  .st.skipped { color:var(--muted); }
  pre.logs { background:var(--panel); border:1px solid var(--border); border-radius:8px;
             padding:12px; max-height:320px; overflow:auto; font-size:12px;
             font-family:ui-monospace,SFMono-Regular,Menlo,monospace; white-space:pre-wrap; }
  .empty { color:var(--muted); padding:24px; text-align:center; }
  a { color:var(--blue); }
  button { background:var(--panel); color:var(--fg); border:1px solid var(--border);
           border-radius:6px; padding:4px 12px; font:inherit; font-size:12px; cursor:pointer; }
  button:hover { border-color:var(--accent); color:var(--accent); }
</style>
</head>
<body>
<header>
  <h1>&#127793; fertilizer-ng</h1>
  <span id="runbadge" class="badge stop">loading</span>
  <span class="muted" id="uptime"></span>
  <span style="flex:1"></span>
  <span class="muted" id="updated"></span>
  <button id="refreshbtn" title="Refresh now">Refresh</button>
  <span class="muted" id="version"></span>
</header>
<main>
  <div class="cards">
    <div class="card"><div class="num" id="s-checked">0</div><div class="lbl">Checked</div></div>
    <div class="card matched"><div class="num" id="s-matched">0</div><div class="lbl">Matched</div></div>
    <div class="card injected"><div class="num" id="s-injected">0</div><div class="lbl">Injected</div></div>
    <div class="card nomatch"><div class="num" id="s-no_match">0</div><div class="lbl">No match</div></div>
    <div class="card errors"><div class="num" id="s-errors">0</div><div class="lbl">Errors</div></div>
    <div class="card"><div class="num" id="s-cycles">0</div><div class="lbl">Cycles</div></div>
  </div>

  <h2>Recent activity</h2>
  <div id="events"></div>

  <h2>Logs</h2>
  <pre class="logs" id="logs">loading…</pre>
</main>

<script>
const $ = (id) => document.getElementById(id);
function esc(s){ return String(s==null?"":s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function fmtUptime(s){ if(!s) return ""; const d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);
  return (d?d+"d ":"")+(h?h+"h ":"")+m+"m up"; }
function fmtTime(ts){ return new Date(ts*1000).toLocaleTimeString(); }

let lastUpdated = 0;
function tickUpdated(){
  if(!lastUpdated) return;
  const s = Math.round((Date.now()-lastUpdated)/1000);
  $("updated").textContent = s < 3 ? "updated just now" : `updated ${s}s ago`;
}

async function refresh(){
  try{
    const [st, ev, logs, hp] = await Promise.all([
      fetch("/api/status").then(r=>r.json()),
      fetch("/api/events").then(r=>r.json()),
      fetch("/api/logs").then(r=>r.json()),
      fetch("/api/health").then(r=>r.json()),
    ]);
    const b=$("runbadge");
    b.textContent = st.running ? "RUNNING" : "STOPPED";
    b.className = "badge " + (st.running?"run":"stop");
    $("uptime").textContent = fmtUptime(st.uptime_seconds) + (st.last_cycle_ago!=null?` · last cycle ${st.last_cycle_ago}s ago`:"");
    $("version").textContent = "v"+hp.version;
    for(const k of ["checked","matched","injected","no_match","errors","cycles"]) $("s-"+k).textContent = st.stats[k]??0;

    if(!ev.length){ $("events").innerHTML = '<div class="empty">No activity yet.</div>'; }
    else {
      let rows = ev.map(e=>`<tr>
        <td class="muted">${fmtTime(e.timestamp)}</td>
        <td><span class="tag ${esc(e.source_tracker)}">${esc(e.source_tracker)}</span></td>
        <td>${esc(e.torrent_name)}${e.detail?`<div class="muted" style="font-size:12px">${esc(e.detail)}</td>`:""}</td>
        <td class="st ${esc(e.status)}">${esc(e.status.replace(/_/g," "))}</td>
        <td>${e.matched_title?esc(e.matched_title)+(e.score!=null?` <span class="muted">(${e.score.toFixed(2)})</span>`:""):'<span class="muted">—</span>'}</td>
      </tr>`).join("");
      $("events").innerHTML = `<table><thead><tr><th>Time</th><th>Src</th><th>Torrent</th><th>Status</th><th>Matched</th></tr></thead><tbody>${rows}</tbody></table>`;
    }
    $("logs").textContent = logs.length? logs.join("\\n") : "no logs yet";
    lastUpdated = Date.now();
    tickUpdated();
  }catch(err){ $("logs").textContent = "fetch error: "+err; }
}
refresh(); setInterval(refresh, 3000); setInterval(tickUpdated, 1000);
$("refreshbtn").addEventListener("click", refresh);
document.addEventListener("visibilitychange", () => { if(!document.hidden) refresh(); });
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return _DASHBOARD_HTML
