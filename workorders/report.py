"""Render an offline report. All measurements are from the current run."""
from html import escape


def panel(fmt, run, rows):
    stopped, queued = run["stopped"], run["queued"]
    cards = [
        ("Deliveries", run["deliveries"], "All queued batches"),
        ("Orders", run["orders"], "Distinct destination IDs"),
        ("Replays", len(run["replays"]), "Identical deliveries ignored"),
        ("Closures", run["effects"], "Recorded by the write trigger"),
    ]
    metrics = ''.join(f'<div><span>{name}</span><b>{n}</b><small>{note}</small></div>'
                      for name, n, note in cards)
    entries = []
    for r in rows:
        cells = ''.join(f'<td>{escape(str(r[key]))}</td>'
                        for key in ("seq", "batch", "order_id", "asset_id", "version", "completion_code"))
        tag = escape(r["outcome"], quote=True)
        entries.append(f'<tr data-kind="{tag}">{cells}<td><span class="{tag}">{tag}</span></td>'
                       f'<td>{escape(r["reason"])}</td></tr>')
    issues = ''.join('<div><strong>' + escape(k.replace("_", " ").capitalize()) +
                     '</strong> &nbsp; ' + escape(', '.join(values)) + '</div>'
                     for k, values in run["issues"].items())
    check = issues or ('All 100 IDs match their expected asset, state and version. '
                       'The journal records one committed closure for each ID.')
    counts = run["counts"]
    summary = ""
    if any(r["batch"] == "3" for r in rows):
        sequence = [r for r in rows if r["order_id"] == "OS-056"]
        trace = ''.join(f'<li><small>Delivery {escape(r["seq"])}</small><b>v{escape(r["version"])}'
                        f' · {escape(r["outcome"])}</b>{escape(r["completion_code"])}</li>'
                        for r in sequence)
        stop = run.get("revision_stop")
        detail = ""
        if stop:
            detail = (f'<p class="checkpoint">At the second interruption, OS-056 was at v{stop["version"]} '
                      f'with {stop["history_entries"]} accepted states across all orders, '
                      f'{stop["effects"]} closures and {stop["pending"]} deliveries pending.</p>')
        summary = f"""<article><h2>What happened to OS-056?</h2>
        <ol class="trace">{trace}</ol>
        <p class="totals">Across all orders &nbsp; · &nbsp; Corrections <b>{counts.get("revised",0)}</b>
        &nbsp; · &nbsp; Stale deliveries <b>{counts.get("stale",0)}</b>
        &nbsp; · &nbsp; Accepted states <b>{run["history_entries"]}</b>
        &nbsp; · &nbsp; For review <b>{run["review_required"]}</b></p>{detail}</article>"""
    state = "ok" if run["passed"] else "bad"
    pct = stopped["orders"]
    return f'''<section id="run-{fmt}" class="panel">
    <div class="metrics">{metrics}</div>
    <article><h2>Recovery checkpoints</h2>
    <div class="track" title="Committed orders at exit and after restart">
    <span style="width:{pct}%"></span><i style="width:{max(0,run['orders']-pct)}%"></i></div>
    <div class="steps"><div><b>01 &nbsp; Worker stopped</b><p>{pct} committed · {stopped['pending']} pending</p></div>
    <div><b>02 &nbsp; New inputs queued</b><p>{queued['pending']} pending at restart</p></div>
    <div><b>03 &nbsp; Worker finished</b><p>{run['orders']} orders · {run["final"]["pending"]} pending</p></div></div>
    <div class="callout {state}">{check}</div></article>
    {summary}
    <article class="journal"><div class="toolbar"><h2>Delivery journal</h2>
    <input type="search" aria-label="Search order or asset" placeholder="Find OS-056 or AT-06">
    <select aria-label="Filter delivery outcome"><option value="">All outcomes</option><option value="replay">Replays</option>
    <option value="applied">Applied</option><option value="revised">Revisions</option>
    <option value="stale">Stale</option><option value="gap">Version gaps</option>
    <option value="conflict">Conflicts</option></select></div>
    <p class="help">Search for OS-056 to follow its deliveries. <span aria-live="polite"></span></p>
    <div class="scroll"><table><thead><tr><th>Seq</th><th>Batch</th><th>Order</th><th>Asset</th>
    <th>Version</th><th>Completion</th><th>Outcome</th><th>Reason</th></tr></thead><tbody>{''.join(entries)}</tbody></table></div></article>
    <footer>Verified {escape(run["times_utc"]["verified"])} UTC · Worker exit {run["first_worker_exit"]} · Restart exit {run["restart_exit"]}</footer>
    </section>'''


def render(report, events):
    mode = "ok" if report["passed"] else "bad"
    badge = "Checks passed" if report["passed"] else "Review required"
    same = "Exports match" if report["equivalent_exports"] else "Exports differ"
    panels = ''.join(panel(fmt, run, events[fmt]) for fmt, run in report["runs"].items())
    setting = escape(f"{report['case']} · stop {report['boundary']} commit {report['stop']}")
    if report["interrupt_revision"]:
        setting += " · second stop " + escape(report["interrupt_revision"]) + " commit 106"
    return '''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Work order recovery | Run report</title><style>''' + STYLE + f'''</style></head><body>
<main><header><div><div class="label">UTILITY WORK ORDERS &nbsp; / &nbsp; SYNTHETIC TEST</div>
<h1>Recovery report</h1></div><div class="status {mode}">{badge}</div></header>
<p class="subtitle">Two formats, one workload. Each tab shows a separate database. Counts are per format.</p>
<div class="meta"><strong>Scenario</strong> {setting} <span>{same} across A and B</span></div>
<nav aria-label="Input format"><button data-format="A" aria-pressed="true">A &nbsp; / &nbsp; CSV</button>
<button data-format="B" aria-pressed="false">B &nbsp; / &nbsp; JSON Lines</button></nav>
{panels}
<p class="note">Local simulation · SQLite {escape(report["sqlite"])} · Python {escape(report["python"])} · v{escape(report["version"])}<br>
This report covers one local transaction boundary. It does not measure utility service reliability, production performance or third-party adoption.</p>
</main><script>''' + SCRIPT + '</script></body></html>'


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f3f6f8;color:#193548;font:15px/1.45 system-ui,sans-serif}
main{max-width:1024px;padding:36px 28px;margin:auto}header,.toolbar,nav,.meta{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
header{justify-content:space-between}h1,h2,p{margin:0}h1{font-size:clamp(31px,4vw,44px);letter-spacing:-1.5px;line-height:1.12}
h2{font-size:18px;letter-spacing:-.35px}.label{font-weight:750;letter-spacing:1.6px;font-size:11px;color:#116966;margin-bottom:9px}
.status,.callout{font-weight:650;border-radius:8px;padding:9px 14px}.status{border:1px solid currentColor;font-size:14px}
.ok,.applied{color:#006558;background:#e1f5ee}.bad,.conflict,.gap{color:#942d32;background:#ffe6e5}
.revised{background:#dbedf9;color:#154f75}.stale{background:#e7e9ee;color:#41536a}
.trace{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));padding:0;gap:7px;margin:13px 0;list-style:none}
.trace li{padding:10px 11px;border-radius:7px;background:#f3f6f8;font-size:11px;overflow-wrap:anywhere}
.trace b{display:block;font-size:14px;margin:3px 0}.totals,.checkpoint{font-size:14px}.checkpoint{margin-top:9px;color:#405d73}
.replay{background:#fff0d4;color:#88500a}.subtitle{margin:12px 0 16px;color:#486174}
.meta{font-size:13px;border-top:1px solid #cdd9e1;padding:12px 0 16px}.meta span{margin-left:auto;color:#436073}
nav{gap:5px;margin-bottom:12px}button,input,select{font:inherit;font-size:14px;min-height:39px;border-radius:7px;border:1px solid #c3d2db;background:#fff;color:inherit;padding:7px 12px}
button{font-weight:650;cursor:pointer}button[aria-pressed=true]{background:#193548;color:white;border-color:#193548}
:focus-visible{outline:3px solid #0c8f88;outline-offset:2px}.metrics,.steps{display:grid;gap:12px;grid-template-columns:repeat(4,1fr)}
.metrics div,article{padding:18px 20px;border:1px solid #d6e1e7;background:white;border-radius:12px}
.metrics span{font-size:14px;font-weight:650}.metrics b{display:block;font-size:34px;font-variant-numeric:tabular-nums;line-height:1.3}
small,.help,.steps p,footer,.note{font-size:13px;color:#4b6575}article{margin:16px 0}
.track{display:flex;background:#dde7ed;border-radius:6px;overflow:hidden;height:10px;margin:16px 0 13px}
.track span{background:#155275}.track i{background:#1c9b89}.steps{grid-template-columns:repeat(3,1fr);font-size:14px}
.steps p{margin-top:4px}.callout{margin-top:14px;font-weight:500;font-size:14px;overflow-wrap:anywhere}
.toolbar h2{margin-right:auto}.help{margin:8px 0 14px}.help span{font-weight:600}.scroll{overflow:auto;max-height:410px}
table{border-collapse:separate;border-spacing:0;text-align:left;width:100%;font-size:13px;white-space:nowrap}
th,td{padding:9px 13px;border-bottom:1px solid #e2eaf0}th{background:#eef4f6;color:#3b586a;position:sticky;top:0}
td{font-variant-numeric:tabular-nums}td span{border-radius:5px;padding:3px 8px;font-size:12px;font-weight:600}
.note{border-top:1px solid #ccd9e1;margin-top:18px;padding-top:14px}footer{overflow-wrap:anywhere}
@media(max-width:700px){main{padding:22px 14px}.metrics{grid-template-columns:1fr 1fr;gap:8px}
.metrics div,article{padding:12px}.metrics b{font-size:30px}.steps{grid-template-columns:1fr;gap:8px}
.meta span{margin-left:0;width:100%}.toolbar>*{width:100%}.status{padding:6px 10px}small{font-size:12px}}
@media print{.journal,nav{display:none}.panel[hidden]{display:block}.panel:before{content:attr(id);font-weight:bold}
.trace,.track,.metrics,.callout{print-color-adjust:exact}main{padding:0}.metrics div,article{padding:9px}.panel{break-inside:avoid}}
"""
SCRIPT = """
const buttons = document.querySelectorAll("nav button");
function show(chosen) {
  buttons.forEach(b => {
    b.setAttribute("aria-pressed", String(b === chosen));
    document.getElementById("run-" + b.dataset.format).hidden = b !== chosen;
  });
}
buttons.forEach(b => b.addEventListener("click", () => show(b)));
show(buttons[0]);
document.querySelectorAll(".journal").forEach(part => {
  const search = part.querySelector("input");
  const kind = part.querySelector("select");
  const rows = part.querySelectorAll("tbody tr");
  function update() {
    const query = search.value.trim().toUpperCase();
    let count = 0;
    rows.forEach(r => {
      const match = [r.cells[2], r.cells[3]].some(cell => cell.textContent.includes(query));
      r.hidden = !match || (!!kind.value && r.dataset.kind !== kind.value);
      if (!r.hidden) count++;
    });
    part.querySelector(".help span").textContent = count + " of " + rows.length + " deliveries.";
  }
  search.addEventListener("input", update);
  kind.addEventListener("change", update);
  update();
});
"""
