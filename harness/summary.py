"""A shareable one-file summary of a round of runs: results per task and product, time, cost,
layout defects, a picture per product and the reason for every failure. No account details:
board links and IDs aren't in it, and pictures carry nothing but the diagrams.

    uv run -m harness.summary --since 2026-12-01 --notes notes.html --out summary.html
"""

import argparse
import base64
import html
import json
import re
import statistics
from datetime import datetime, timezone
from pathlib import Path

from harness.judge import QUESTIONS
from harness.run import DATA_DIR, load_task, load_products

TASKS = {
    "pep-lifecycle": ("PEP lifecycle", "Flowchart of statuses from a 2,500-word process document; then add the "
                      "decision step."),
    "chinook-er": ("Chinook database", "ER diagram of 11 tables from SQL; then add a Review table."),
    "supabase-architecture": ("Supabase self-hosting", "Architecture from a docker-compose file; then group the "
                              "services behind the gateway, database at the bottom."),
    "oauth-pkce-sequence": ("OAuth with PKCE", "A login flow from two internet standards, including what happens "
                            "when it fails, as a real sequence diagram; then add the token refresh."),
    "gdpr-rights-mindmap": ("GDPR rights", "The law's chapter on people's rights as a real mind map; then add five "
                            "exceptions under one branch."),
    "http-decision-flow": ("HTTP decision flow", "57 decisions with their yes and no branches: the scale test. "
                           "One turn."),
}
# what a failed turn missed, in the order it's worth reading
REASONS = [("missing_steps", "Missing step"), ("missing_connections", "Missing connection"),
           ("extra_connections", "Connection that should be gone"), ("group_problems", ""),
           ("unlabelled_branches", "Unlabelled branch"), ("missing_groups", "Missing group"),
           ("missing_key_columns", "Missing key column"), ("missing_dates", "Missing date"),
           ("position_problems", ""), ("lane_problems", ""), ("wording_problems", "")]
FONTS = Path(__file__).resolve().parent.parent / "web" / "src" / "assets" / "fonts"


def font_faces():
    """Dinsical (headings, variable) and Monsical (text), from the repository's fonts
    (SIL Open Font License), embedded so the page stays one file."""
    faces = [("Dinsical", "Dinsical-wght.woff2", "100 900"), ("Monsical", "Monsical-Regular.woff2", "400"),
             ("Monsical", "Monsical-Bold.woff2", "700")]
    return "".join(
        f"@font-face{{font-family:'{family}';src:url(data:font/woff2;base64,"
        f"{base64.b64encode((FONTS / name).read_bytes()).decode()}) format('woff2');font-weight:{weight};"
        f"font-display:swap}}" for family, name, weight in faces if (FONTS / name).exists())


CSS = """
:root{--ink:#1a1630;--muted:#5f5a72;--line:#e3e6ea;--soft:#f6f7f9;--pass:#1f7a3d;--fail:#c2352f;--na:#aab0b8}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{font:14px/1.65 "Monsical",ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--ink);margin:0;
  -webkit-font-smoothing:antialiased}
h1,h2,h3,th,.task b,figcaption b,.lede b,li>b:first-child{font-family:"Dinsical",system-ui,sans-serif}
::selection{background:#d4e6da}
main{max-width:1080px;margin:0 auto;padding:56px 28px 80px}
h1{font-size:32px;line-height:1.15;letter-spacing:-0.025em;font-weight:700;margin:0 0 12px;text-wrap:balance}
h2{font-size:22px;font-weight:700;margin:56px 0 14px;letter-spacing:-0.02em}
h3{font-size:16px;font-weight:700;margin:28px 0 6px}
p,ul{max-width:72ch}ul{padding-left:20px}li{margin:6px 0}li::marker{color:var(--muted)}
.lede{font-size:15px;color:var(--muted);margin:0 0 8px}.lede b{color:var(--ink);font-weight:600;font-size:16px}
li>b:first-child{font-weight:600;font-size:15px}
.note{color:var(--muted);font-size:12.5px;max-width:none}
code{font:inherit;background:var(--soft);padding:1px 4px;border-radius:3px}
.scroll{overflow-x:auto;margin:12px 0}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:10px 12px;text-align:left;vertical-align:top;border-bottom:1px solid var(--line)}
th{font-size:13.5px;font-weight:600;color:var(--muted);border-bottom:1px solid #c9ced4;white-space:nowrap}
td.n,th.n{text-align:right;white-space:nowrap}
td.task{min-width:280px}td.task b{font-weight:650;font-size:15px}
.tag{display:inline-block;margin-left:8px;padding:0 6px;border-radius:3px;font-size:10.5px;line-height:17px;
letter-spacing:.04em;text-transform:uppercase;vertical-align:2px;color:var(--muted);border:1px solid currentColor}
.tag.private{color:#7a4fd6}
details{border-top:1px solid var(--line,#e5e5e5);padding:10px 0}details summary{cursor:pointer;font-size:15px}
ul.judges{list-style:none;padding-left:0}ul.judges li{margin:2px 0}
.desc{display:block;color:var(--muted);font-size:12.5px;margin-top:2px}
td.marks{white-space:nowrap}.run{display:inline-flex;gap:3px;margin-right:9px;vertical-align:middle}
.t{display:inline-block;width:12px;height:12px;border-radius:2px}
.t.pass{background:var(--pass)}.t.fail{border:2px solid var(--fail)}.t.na{border:1.5px dashed var(--na)}
.count{display:block;color:var(--muted);font-size:12px;margin-top:4px}
.legend{display:flex;gap:18px;flex-wrap:wrap;color:var(--muted);font-size:12.5px;margin:4px 0 0}
.legend span{display:inline-flex;align-items:center;gap:6px}
.figures{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:36px 28px;margin-top:20px}
figure{margin:0}
figure .frame{background:var(--soft);border-radius:6px;padding:10px;height:340px;display:flex;align-items:center;
  justify-content:center}
figure img{max-width:100%;max-height:100%;object-fit:contain;background:#fff;box-shadow:0 1px 3px rgba(22,25,29,.12)}
figcaption{margin-top:12px;font-size:13px}figcaption b{font-weight:650;font-size:16px;margin-right:8px}
.tally{display:inline-flex;align-items:center;gap:3px;vertical-align:1px}.tally span{margin-left:6px;color:var(--muted)}
.why{display:block;margin-top:6px}.why em{font-style:normal;font-weight:700}.why em.pass{color:var(--pass)}
.why em.fail{color:var(--fail)}.src{display:block;color:var(--muted);font-size:12px;margin-top:4px}
.miss{margin:20px 0 28px}h3.sub{font-size:17px;margin:36px 0 4px;color:var(--ink)}.miss ul{margin:6px 0 12px}
figure.wide .frame{height:auto;max-height:560px}figure.wide img{max-height:540px}
footer{margin-top:64px;color:var(--muted);font-size:12px}
@media (max-width:640px){main{padding:32px 18px 56px}h1{font-size:26px}}
@media print{main{padding:0}h2{break-after:avoid}tr,figure{break-inside:avoid}}
"""

def load(path):
    return json.loads(path.read_text()) if path.exists() else None


def runs_since(since):
    out = []
    for score_file in sorted((DATA_DIR / "runs").glob("*/*/*/score.json")):
        run_dir = score_file.parent
        meta = load(run_dir / "meta.json") or {}
        started = meta.get("started_at") or run_dir.name[:16]
        start = since.replace("-", "").replace(":", "")
        if run_dir.name[:len(start)] < start or run_dir.parts[-3].startswith("spike"):
            continue
        out.append({"dir": run_dir, "task": run_dir.parts[-3], "product": run_dir.parts[-2], "meta": meta,
                    "score": load(score_file), "started": started})
    return out


def runs_from_orders(order_files):
    """The runs of one or more batches: each batch file (runs/order-<start>.json) lists
    (task, product, run number); its run is the first folder of that number made after the
    batch started."""
    out = []
    for order_file in order_files:
        path = Path(order_file) if Path(order_file).is_absolute() else DATA_DIR / "runs" / order_file
        start = re.search(r"order-(\d{8}T\d{6}Z)", path.name).group(1)
        for entry in json.loads(path.read_text()):
            task, product, n = entry[:3]
            model = entry[3] if len(entry) > 3 else None  # batches since 2026-12-09 name the model
            folders = sorted(f for f in (DATA_DIR / "runs" / task / product).glob(f"*-{model.replace('/', '_')}-{n}" if model else f"*-{n}")
                             if f.name[:16] >= start[:15] and (f / "score.json").exists())
            if not folders:
                continue
            run_dir = folders[0]
            meta = load(run_dir / "meta.json") or {}
            out.append({"dir": run_dir, "task": task, "product": product, "meta": meta, "model": meta.get("run_as", meta.get("model")),
                        "score": load(run_dir / "score.json"), "started": meta.get("started_at", run_dir.name)})
    return out


def unreadable(run, n):
    """A turn read before its product's reader existed, with nothing recorded to read it again,
    or one whose read-back the harness lost (listed in the run's meta, with why)."""
    if n in (run["meta"].get("lost_turns") or {}).get("turns", []):
        return True
    turn_dir = run["dir"] / f"turn-{n}"
    product = load_products()[run["product"]]
    t = run["score"]["turns"][n - 1]
    notes = " ".join((load(turn_dir / "diagram.json") or {}).get("notes", []))
    if not (product["readback"] == "mcp" and str(t.get("steps_found", "")).startswith("0/")
            and (not (turn_dir / "readback-raw.json").exists() or "not in the turn's recording" in notes)):
        return False
    # nothing read because nothing was drawn (the agent asked a question instead) is a failure,
    # not a turn the harness couldn't read: unreadable only if the agent used the product's tools
    from harness import transcript
    events = transcript.up_to_turn(transcript.load(run["dir"] / "transcript.jsonl"), n)
    return any(c["name"].startswith(f"mcp__{run['product']}__") and not c["is_error"]
               for c in transcript.tool_calls(events))


def limited(run):
    return bool(run["meta"].get("plan_limit"))


def reasons(t, most=3):
    """Why a turn failed, in a line: what the checklist found missing or wrong."""
    found = list(t.get("object_problems") or []) + [f"{label}: {item}" if label else item
                                                    for key, label in REASONS for item in t.get(key) or []]
    if t.get("untitled_groups"):  # sorting tasks: groups the reader couldn't find a title for
        found.append(f"{t['untitled_groups']} group(s) without a title")
    if t.get("agreement") is not None and t.get("agreement_needed") and t["agreement"] < t["agreement_needed"]:
        found.append(f"groups agree {t['agreement']:.2f} with the key (needs {t['agreement_needed']})")
    found = [x.replace(" -> ", " → ") for x in found]
    if not found and not t["passed"]:
        found = [f"{t.get('steps_found', '?')} steps found"]
    return "; ".join(found[:most]) + (f"; {len(found) - most} more" if len(found) > most else "")


def outcome(run, t):
    """A turn's state ("pass", "fail" or "na") and the sentence that explains it."""
    if limited(run):
        return "na", "not counted: the product's MCP quota ran out during this run"
    if unreadable(run, t["turn"]):
        return "na", ("not counted: " + run["meta"]["lost_turns"]["why"] if t["turn"] in
                      (run["meta"].get("lost_turns") or {}).get("turns", []) else
                      "not counted: read before this product's reader existed")
    return ("pass", "passed") if t["passed"] else ("fail", reasons(t))


def mark(run, t, n):
    state, why = outcome(run, t)
    if run.get("private") and state != "na":
        why = "passed" if state == "pass" else "failed"  # a private task's reasons would show what it asks
    step = "first diagram" if t["turn"] == 1 else "the change"
    label = html.escape(f"Run {n}, {step}: {why}", quote=True)
    return f"<i class='t {state}' role='img' aria-label='{label}' title='{label}'></i>"


DEFECTS = ["connector_through_shape", "label_overlaps", "overlapping_shapes", "text_cut_off"]


def judge_flags(turn_dir, questions=DEFECTS):
    """The panel's verdict on a turn's picture: 1 if more than half of the judges see a defect,
    else 0 (with ["crossings"]: the judges' median count of crossings, counted apart since some
    can't be avoided), and what the judging cost. None when no judge answered."""
    from harness import judge
    verdicts = load(turn_dir / "judges.json")
    if not verdicts:
        return None, 0.0
    verdict, cost = judge.panel(verdicts, judge.JUDGES)
    if verdict is None:
        return None, cost
    if questions == ["crossings"]:
        return verdict["crossings"], cost
    return int(verdict["defect"]), cost


def flagged_block(turn_dir, title, e=html.escape):
    """A flagged picture: what each judge saw, in its colour, and the picture with their marks."""
    from harness import annotate, judge
    verdicts = load(turn_dir / "judges.json") or {}
    _, sentences = annotate.flaws(verdicts, judge.JUDGES)
    marked = annotate.annotate(turn_dir, judge.JUDGES) if (turn_dir / "render.png").exists() else None
    src = picture(marked or turn_dir / "render.png", width=1100)
    items = []
    for model in judge.JUDGES:
        colour, vendor = annotate.COLOURS.get(model, "#333"), annotate.VENDORS.get(model, model)
        found = sentences.get(model)
        text = ("; ".join(f"{annotate.WORDS[q]} ({n}): {w}" for q, n, w in found) if found else "no defect")
        items.append(f"<li><b style='color:{colour}'>{e(vendor)}</b> {e(text)}</li>")
    return (f"<div class='miss'><h3>{title}</h3><ul class='judges'>{''.join(items)}</ul>"
            + (f"<figure class='wide'><div class='frame'><img src='{src}' alt=''></div></figure>" if src else "") + "</div>")

def picture(path, width=900):
    if not path.exists():
        return ""
    from PIL import Image
    import io
    image = Image.open(path).convert("RGB")
    if image.width > width:
        image = image.resize((width, round(image.height * width / image.width)))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def focus_section(runs, products, name, focus, intro, task_names=None):
    """Where one product fell short: each counted turn it failed, why, how many other
    products missed the same thing, and the picture of that turn."""
    e = html.escape
    names = task_names or TASKS
    order = list(names)
    mine = [r for r in runs if r["product"] == focus]
    failed = [(r, t) for r in mine for t in r["score"]["turns"] if outcome(r, t)[0] == "fail"]
    passed_tasks = sorted({names[r["task"]][0] for r in mine
                           if all(outcome(r, t)[0] != "fail" for t in r["score"]["turns"])})
    items = []
    for r, t in failed:
        step = "first diagram" if t["turn"] == 1 else "the change"
        missed = [x for key, _ in REASONS for x in (t.get(key) or [])] + (t.get("object_problems") or [])
        others = [o for o in runs if o["task"] == r["task"] and o["product"] != focus]
        same = []
        for x in missed:
            n = sum(1 for o in others for u in o["score"]["turns"]
                    if u["turn"] == t["turn"] and outcome(o, u)[0] == "fail"
                    and x in [y for key, _ in REASONS for y in (u.get(key) or [])] + (u.get("object_problems") or []))
            label = next((lab for key, lab in REASONS if x in (t.get(key) or [])), "")
            text = (f"{label}: {x}" if label else x).replace(" -> ", " → ")
            same.append(f"{e(text[0].upper() + text[1:])} <span class='count' style='display:inline'>"
                        f"also missed by {n} of {len(others)} other products</span>")
        td = r["dir"] / f"turn-{t['turn']}"
        src = picture(td / "render.png")
        figure = (f"<figure class='wide'><div class='frame'><img src='{src}' alt='{e(name[focus])}: "
                  f"{e(names[r['task']][0])}'></div></figure>") if src else ""
        items.append(f"<div class='miss'><h3>{e(names[r['task']][0])}, {step}</h3><ul>"
                     + "".join(f"<li>{x}</li>" for x in same) + f"</ul>{figure}</div>")
    total = [t for r in mine for t in r["score"]["turns"] if outcome(r, t)[0] != "na"]
    head = (f"<p class='note'>{e(name[focus])} passed {sum(t['passed'] for t in total)} of {len(total)} turns. "
            f"Tasks passed in full: {e(', '.join(passed_tasks)) or 'none'}.</p>")
    # layout: the pictures the panel flagged, with each judge's marks
    layout = []
    for r in sorted(mine, key=lambda r: order.index(r["task"])):
        for td in sorted(r["dir"].glob("turn-*")):
            if judge_flags(td)[0]:
                step = "first diagram" if td.name == "turn-1" else "the change"
                layout.append(flagged_block(td, f"{e(names[r['task']][0])}, {step}"))
    layout_html = (f"<h3 class='sub'>Layout: the pictures the judges flagged in {e(name[focus])}'s runs</h3>" + "".join(layout)) \
        if layout else ""
    return (f"<h2>Where {e(name[focus])} fell short</h2>{intro}{head}"
            f"<h3 class='sub'>Content: what the checklist found missing</h3>{''.join(items) or '<p>Nothing failed.</p>'}"
            f"{layout_html}")


def _retired(task_id):
    """A private task replaced by another (status "retired …"): left out of summaries."""
    from harness.run import load_task
    try:
        return load_task(task_id).get("status", "").startswith("retired")
    except FileNotFoundError:
        return False


def build(since, notes, title, focus=None, figures_task="supabase-architecture", orders=None, only=None, private=None,
          show_private=False):
    runs = runs_from_orders(orders) if orders else runs_since(since)
    # private tasks: in the same tables, but only as "Private task N" and passed or failed:
    # no task name, prompt, failure reason or picture, until they're published
    # (with show_private, for a page that stays with us: their names and reasons too)
    private_runs = [{**r, "private": not show_private, "private_task": True}
                    for r in runs_from_orders(private) if r["task"] not in TASKS and not _retired(r["task"])] if private else []
    runs = [r for r in runs if r["task"] in TASKS] + private_runs
    if only:
        runs = [r for r in runs if r["product"] in only]
    public_runs = [r for r in runs if not r.get("private_task")]
    products = [t for t in load_products() if any(r["product"] == t for r in runs)]
    private_tasks = sorted({r["task"] for r in runs if r.get("private_task")})
    tasks = [t for t in TASKS if any(r["task"] == t for r in runs)] + private_tasks
    task_names = {**{t: TASKS[t] for t in TASKS},
                  **{t: (f"Private task {k}", "Kept private until it's published") for k, t in enumerate(private_tasks, 1)}}
    if show_private:
        from harness.run import load_task
        for t in private_tasks:
            spec = load_task(t)
            task_names[t] = (spec.get("title") or t, spec.get("summary") or spec.get("kind", ""))
    e = html.escape

    agent_cost = sum(t["session"].get("cost_usd") or 0 for r in runs for t in r["score"]["turns"])
    judge_cost = sum(judge_flags(td)[1] for r in runs for td in r["dir"].glob("turn-*"))
    agent_time = sum((t["session"].get("duration_ms") or 0) / 1000 for r in runs for t in r["score"]["turns"])
    wall = sum(r["meta"].get("wall_time_s") or 0 for r in runs)
    turns = [t for r in runs if not limited(r) for t in r["score"]["turns"] if not unreadable(r, t["turn"])]

    # results: per task and product, every run's turns
    name = {p: load_products()[p]["name"] for p in products}
    head = "".join(f"<th>{e(name[p])}</th>" for p in products)
    rows = []
    for task in tasks:
        cells = []
        for product in products:
            mine = [r for r in runs if r["task"] == task and r["product"] == product]
            if not mine:
                cells.append("<td class='marks'><span class='count'>not run</span></td>")
                continue
            marks = "".join(f"<span class='run'>{''.join(mark(r, t, n) for t in r['score']['turns'])}</span>"
                            for n, r in enumerate(mine, start=1))
            counted = [t for r in mine for t in r["score"]["turns"] if outcome(r, t)[0] != "na"]
            count = f"{sum(t['passed'] for t in counted)}/{len(counted)}" if counted else "none counted"
            cells.append(f"<td class='marks'>{marks}<span class='count'>{count}</span></td>")
        task_name, desc = task_names[task]
        kind = "private" if task in private_tasks else "public"
        rows.append(f"<tr><td class='task'><b>{e(task_name)}</b><span class='tag {kind}'>{kind}</span>"
                    f"<span class='desc'>{e(desc)}</span></td>{''.join(cells)}</tr>")
    results = f"<div class='scroll'><table><tr><th>Task</th>{head}</tr>{''.join(rows)}</table></div>"

    # per product: pass rate, time, cost, layout flags
    product_rows = []

    def rate(product):  # the table goes from the best pass rate down
        counted = [t for r in runs if r["product"] == product and not limited(r) for t in r["score"]["turns"]
                   if not unreadable(r, t["turn"])]
        return -sum(t["passed"] for t in counted) / max(len(counted), 1)

    for product in sorted(products, key=rate):
        mine = [r for r in runs if r["product"] == product]
        tturns = [t for r in mine if not limited(r) for t in r["score"]["turns"] if not unreadable(r, t["turn"])]
        times = [(t["session"].get("duration_ms") or 0) / 1000 for t in tturns]
        turn_dirs = [td for r in mine for td in sorted(r["dir"].glob("turn-*"))]
        flags = [f for f in (judge_flags(td)[0] for td in turn_dirs) if f is not None]
        crossings = [c for c in (judge_flags(td, ["crossings"])[0] for td in turn_dirs) if c is not None]
        cost = sum(t["session"].get("cost_usd") or 0 for t in tturns)
        passed = sum(t["passed"] for t in tturns)

        def part(private):
            ts = [t for r in mine if bool(r.get("private_task")) == private and not limited(r)
                  for t in r["score"]["turns"] if not unreadable(r, t["turn"])]
            return f"{sum(t['passed'] for t in ts)}/{len(ts)}" if ts else "–"
        split = f"<td class='n'>{part(False)}</td><td class='n'>{part(True)}</td>" if private_tasks else ""
        product_rows.append(
            f"<tr><td style='white-space:nowrap'>{e(name[product])}</td>"
            f"<td class='n'>{passed}/{len(tturns)} <span class='count' style='display:inline'>"
            f"{100 * passed / max(len(tturns), 1):.0f}%</span></td>{split}"
            f"<td class='n'>{statistics.median(times):.0f} s <span class='count' style='display:inline'>"
            f"{min(times):.0f}–{max(times):.0f}</span></td>"
            f"<td class='n'>{statistics.median([t['session'].get('tool_calls', 0) for t in tturns]):.0f}</td>"
            f"<td class='n'>${cost / max(len(tturns), 1):.3f}</td>"
            + (f"<td class='n'>{sum(1 for f in flags if not f)}/{len(flags)} <span class='count' style='display:inline'>"
               f"{100 * sum(1 for f in flags if not f) / len(flags):.0f}%</span></td>" if flags else
               "<td class='n'><span class='count' style='display:inline'>not rated</span></td>") +
            f"<td class='n'>{f'{statistics.median(crossings):g}' if crossings else '–'}</td></tr>")
    split_head = "<th class='n'>Public</th><th class='n'>Private</th>" if private_tasks else ""
    per_product = ("<div class='scroll'><table><tr><th>Product</th><th class='n'>Turns passed</th>" + split_head +
                   "<th class='n'>Time per turn</th><th class='n'>Tool calls per turn</th><th class='n'>Agent cost "
                   "per turn</th><th class='n'>Clean pictures</th><th class='n'>Crossings per picture</th>"
                   "</tr>" + "".join(product_rows) + "</table></div>")

    # layout, the second headline number: the share of clean pictures (see judge_flags), with
    # each judge's own count beside it, and a gallery of every flagged picture with their marks
    from harness import annotate, judge as judge_module
    shown_runs = runs if show_private else public_runs
    layout_rows, gallery = [], []
    for product in products:
        mine = [r for r in runs if r["product"] == product]
        dirs = [td for r in mine for td in sorted(r["dir"].glob("turn-*")) if (td / "judges.json").exists()]
        verdicts = [(td, load(td / "judges.json") or {}) for td in dirs]
        panel = [(td, judge_module.panel(v, judge_module.JUDGES)[0]) for td, v in verdicts]
        panel = [(td, p) for td, p in panel if p]
        if not panel:
            continue
        clean = sum(not p["defect"] for _, p in panel)
        per_judge = [sum(1 for _, p in panel if p["counts"].get(m, 0) > 0) for m in judge_module.JUDGES]
        unanimous = sum(1 for _, p in panel if p["judges"] == len(judge_module.JUDGES)
                        and len({c > 0 for c in p["counts"].values()}) == 1)
        layout_rows.append((-clean / len(panel), f"<tr><td style='white-space:nowrap'>{e(name[product])}</td>"
                            f"<td class='n'>{clean}/{len(panel)} <span class='count' style='display:inline'>"
                            f"{100 * clean / len(panel):.0f}%</span></td>"
                            + "".join(f"<td class='n'>{n}</td>" for n in per_judge)
                            + f"<td class='n'>{unanimous}/{len(panel)}</td></tr>"))
        blocks = []
        for r in sorted((r for r in shown_runs if r["product"] == product), key=lambda r: tasks.index(r["task"])):
            for td in sorted(r["dir"].glob("turn-*")):
                if judge_flags(td)[0]:
                    step = "first diagram" if td.name == "turn-1" else "the change"
                    blocks.append(flagged_block(td, f"{e(task_names[r['task']][0])}, {step}"))
        hidden = sum(1 for r in runs if r["product"] == product and r not in shown_runs
                     for td in r["dir"].glob("turn-*") if judge_flags(td)[0])
        gallery.append(f"<details><summary><b>{e(name[product])}</b> <span class='count' style='display:inline'>"
                       f"{len(panel) - clean} of {len(panel)} flagged"
                       + (f"; {hidden} on private tasks, not shown" if hidden else "") + "</span></summary>"
                       + ("".join(blocks) or "<p class='note'>None to show.</p>") + "</details>")
    judge_heads = "".join(f"<th class='n'>Flagged by {e(annotate.VENDORS.get(m, m))}</th>" for m in judge_module.JUDGES)
    layout_rank = ("<div class='scroll'><table><tr><th>Product</th><th class='n'>Clean pictures</th>" + judge_heads
                   + "<th class='n'>Judges unanimous</th></tr>"
                   + "".join(row for _, row in sorted(layout_rows, key=lambda x: x[0])) + "</table></div>")
    legend = " ".join(f"<b style='color:{annotate.COLOURS[m]}'>{e(annotate.VENDORS[m])}</b> ({e(m)})"
                      for m in judge_module.JUDGES if m in annotate.COLOURS)

    # one picture per product: the architecture task after its edit, the most legible at this size;
    # the caption gives that turn's result over every run, since one picture is one run
    figures = []
    for product in products:
        mine = [r for r in public_runs if r["product"] == product and r["task"] == figures_task] or \
               [r for r in public_runs if r["product"] == product]
        shown = [r for r in mine if not limited(r)]
        if not shown:
            continue
        r = shown[-1]
        turn_dir = sorted(r["dir"].glob("turn-*"))[-1]
        src = picture(turn_dir / "render.png")
        if not src:
            continue
        last = [(n, run, run["score"]["turns"][-1]) for n, run in enumerate(mine, start=1)]
        squares = "".join(mark(run, t, n) for n, run, t in last)
        counted = [t for _, run, t in last if outcome(run, t)[0] != "na"]
        tally = f"passed in {sum(t['passed'] for t in counted)} of {len(counted)} run{'s' if len(counted) != 1 else ''}"
        state, why = outcome(r, r["score"]["turns"][-1])
        pictured = mine.index(r) + 1
        source = (load(turn_dir / "render.json") or {}).get("source", "")
        figures.append(
            f"<figure><div class='frame'><img src='{src}' alt='{e(name[product])}: {e(TASKS[r['task']][0])}'>"
            f"</div><figcaption><b>{e(name[product])}</b><span class='tally'>{squares}<span>{tally}</span></span>"
            f"<span class='why'>Pictured, run {pictured}: <em class='{state}'>{'passed' if state == 'pass' else 'failed'}"
            f"</em>{'' if state == 'pass' else ', ' + e(why[0].lower() + why[1:])}</span>"
            f"<span class='src'>Drawn by {e(source)}</span></figcaption></figure>")

    most = max(len([r for r in runs if (r["task"], r["product"]) == k]) for k in {(r["task"], r["product"]) for r in runs})
    runs_text = "one run per task and product" if most == 1 else f"up to {most} runs per task and product"
    top, _, bottom = notes.partition("<!-- after the results -->")
    top, _, focus_intro = top.partition("<!-- focus -->")
    focus_html = focus_section(runs if show_private else public_runs, products, name, focus, focus_intro, task_names) if focus else ""
    figure_notes = {
        "supabase-architecture": 'The architecture task after its change ("group the services behind the gateway, '
                                 'database at the bottom")',
        "gdpr-rights-mindmap": "The GDPR mind map after its change (five exceptions added under the right to erasure)",
    }
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    passed = sum(t["passed"] for t in turns)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)}</title>
<style>{font_faces()}{CSS}</style>
<main>
<h1>{e(title)}</h1>
<p class="lede">The Diagram Benchmark, internal working summary: not a published result ({runs_text}, protocol not
frozen). In all: <b>{len(runs)} runs</b>, <b>{passed} of {len(turns)} turns
passed</b> ({100 * passed / max(len(turns), 1):.0f}%), <b>${agent_cost + judge_cost:.2f}</b> (agent
${agent_cost:.2f}, judge ${judge_cost:.2f}) and <b>{wall / 60:.0f} minutes</b> of runs.</p>
{top}
<h2>Results by task and product</h2>
<div class="legend"><span><i class="t pass"></i>passed</span><span><i class="t fail"></i>failed</span>
<span><i class="t na"></i>not counted</span><span>Each group is one run: the first diagram, then the change.
Hover a square for the reason.</span></div>
{results}
<p class="note">"Not counted": a turn the test couldn't score fairly for a reason of its own (hover for it), left out
of every count. {"Private tasks change every edition, so no vendor, Whimsical included, can tune for them. This copy shows what they ask and why turns failed: keep it to ourselves until they're published." if private_tasks and show_private else "Private tasks change every edition, so no vendor, Whimsical included, can tune for them; until they're published, only whether each turn passed is shown, not what they ask or why a turn failed." if private_tasks else "Four more tasks are private and change every edition, so no vendor, Whimsical included, can tune for them; they aren't in this summary."}</p>
<h2>By product</h2>
{per_product}
<p class="note">Turns that weren't counted are left out.{" Public and private: turns passed on each kind of task; the other columns cover both." if private_tasks else ""} Time and tool calls: median per turn, then the range. Agent cost:
the model's list price. Clean pictures: those where no more than one of the three judges (Claude, OpenAI, Gemini)
saw a line through a box, a label over text, overlapping boxes or cut-off text. Crossings: median number of crossing lines per picture, counted apart since some
can't be avoided.</p>
<h2>Layout: clean pictures</h2>
<p class="note">The second number: the share of each product's pictures with no defect. Three judges from three vendors,
{legend}, each look at every picture without knowing the product or the task, and a picture is clean when no more than one
of them sees a line through a box, a label over text, overlapping boxes or cut-off text. Their counts are beside it,
and how often all three agreed.</p>
{layout_rank}
{focus_html}
<h2>What the diagrams look like</h2>
<p class="note">{e(figure_notes.get(figures_task, TASKS[figures_task][0]))}, each drawn by the product's own renderer.
One picture is one run: the squares give that turn in every run.</p>
<div class="figures">{''.join(figures)}</div>
<h2>Pictures the judges flagged</h2>
<p class="note">Every picture the panel flagged, with each judge's marks in its colour ({legend}), numbered in the order
of the judge's list. Click a product to open its pictures.</p>
<div class="gallery">{''.join(gallery)}</div>
{bottom}
<footer>Generated {generated} by <code>harness.summary</code>.</footer>
</main>
"""

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", help="start of the round: YYYY-MM-DD or YYYY-MM-DDTHH:MM (UTC)")
    parser.add_argument("--order", action="append", help="a batch file (runs/order-*.json); repeat for several")
    parser.add_argument("--product", action="append", help="only these products; repeat")
    parser.add_argument("--notes", help="an HTML fragment with the round's findings")
    parser.add_argument("--title", default="Diagram Agent benchmark: test round")
    parser.add_argument("--out", required=True)
    parser.add_argument("--focus", help="a product to look at closely: where it fell short")
    parser.add_argument("--figures", default="supabase-architecture", help="the task pictured for every product")
    parser.add_argument("--private-order", action="append",
                        help="a batch file of private-task runs: in the same tables, as \"Private task N\", passed or failed only; repeat")
    parser.add_argument("--show-private", action="store_true",
                        help="private tasks with their names, descriptions and failure reasons (a page not to share)")
    args = parser.parse_args()
    notes = Path(args.notes).read_text() if args.notes else ""
    if not (args.since or args.order):
        parser.error("give --since or --order")
    Path(args.out).write_text(build(args.since, notes, args.title, args.focus, args.figures, args.order, args.product,
                                     args.private_order, args.show_private))
    print(args.out)
