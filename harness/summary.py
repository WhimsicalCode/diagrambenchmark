"""A shareable one-file summary of a round of runs: results per task and product, time, cost,
layout defects, a picture per product and the reason for every failure. No account details:
board links and IDs aren't in it, and pictures carry nothing but the diagrams.

    uv run -m harness.summary --since 2026-12-01 --notes notes.html --out summary.html
"""

import argparse
import base64
import html
import json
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
    "oauth-pkce-sequence": ("OAuth with PKCE", "Sequence diagram from two RFCs; then add the token refresh."),
    "gdpr-rights-mindmap": ("GDPR rights", "Mind map of the law's chapter on rights; then add five exceptions under "
                            "one branch."),
    "http-decision-flow": ("HTTP decision flow", "57 decisions with their yes and no branches: the scale test. "
                           "One turn."),
}
# what a failed turn missed, in the order it's worth reading
REASONS = [("missing_steps", "Missing step"), ("missing_connections", "Missing connection"),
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
        if run_dir.name[:8] < since.replace("-", "") or run_dir.parts[-3].startswith("spike"):
            continue
        out.append({"dir": run_dir, "task": run_dir.parts[-3], "product": run_dir.parts[-2], "meta": meta,
                    "score": load(score_file), "started": started})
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
    return (product["readback"] == "mcp" and str(t.get("steps_found", "")).startswith("0/")
            and (not (turn_dir / "readback-raw.json").exists() or "not in the turn's recording" in notes))


def limited(run):
    return bool(run["meta"].get("plan_limit"))


def reasons(t, most=3):
    """Why a turn failed, in a line: what the checklist found missing or wrong."""
    found = [f"{label}: {item}" if label else item
             for key, label in REASONS for item in t.get(key) or []]
    found = [x.replace(" -> ", " → ") for x in found]
    if not found and not t["passed"]:
        found = [f"{t.get('steps_found', '?')} steps found"]
    return "; ".join(found[:most]) + (f"; {len(found) - most} more" if len(found) > most else "")


def outcome(run, t):
    """A turn's state ("pass", "fail" or "na") and the sentence that explains it."""
    if limited(run):
        return "na", "not counted: the free plan ran out during this run"
    if unreadable(run, t["turn"]):
        return "na", ("not counted: " + run["meta"]["lost_turns"]["why"] if t["turn"] in
                      (run["meta"].get("lost_turns") or {}).get("turns", []) else
                      "not counted: read before this product's reader existed")
    return ("pass", "passed") if t["passed"] else ("fail", reasons(t))


def mark(run, t, n):
    state, why = outcome(run, t)
    step = "first diagram" if t["turn"] == 1 else "the change"
    label = html.escape(f"Run {n}, {step}: {why}", quote=True)
    return f"<i class='t {state}' role='img' aria-label='{label}' title='{label}'></i>"


DEFECTS = ["connector_through_shape", "label_overlaps", "overlapping_shapes", "text_cut_off"]


def judge_flags(turn_dir, questions=DEFECTS):
    """The judge's count for the given questions (by default the defects: crossings are
    counted apart, since some are unavoidable), and what the judging cost."""
    judges = load(turn_dir / "judges.json")
    if not judges:
        return None, 0.0
    verdict = next(iter(judges.values()))
    if not verdict.get("answers"):
        return None, sum(v.get("cost_usd") or 0 for v in judges.values())
    flags = sum(verdict["answers"][q]["count"] for q in questions if q in verdict["answers"])
    return flags, sum(v.get("cost_usd") or 0 for v in judges.values())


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


def build(since, notes, title):
    runs = runs_since(since)
    products = [t for t in load_products() if any(r["product"] == t for r in runs)]
    tasks = [t for t in TASKS if any(r["task"] == t for r in runs)]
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
        task_name, desc = TASKS[task]
        rows.append(f"<tr><td class='task'><b>{e(task_name)}</b><span class='desc'>{e(desc)}</span></td>{''.join(cells)}</tr>")
    results = f"<div class='scroll'><table><tr><th>Task</th>{head}</tr>{''.join(rows)}</table></div>"

    # per product: pass rate, time, cost, layout flags
    product_rows = []
    for product in products:
        mine = [r for r in runs if r["product"] == product]
        tturns = [t for r in mine if not limited(r) for t in r["score"]["turns"] if not unreadable(r, t["turn"])]
        times = [(t["session"].get("duration_ms") or 0) / 1000 for t in tturns]
        turn_dirs = [td for r in mine for td in sorted(r["dir"].glob("turn-*"))]
        flags = [f for f in (judge_flags(td)[0] for td in turn_dirs) if f is not None]
        crossings = [c for c in (judge_flags(td, ["crossings"])[0] for td in turn_dirs) if c is not None]
        cost = sum(t["session"].get("cost_usd") or 0 for t in tturns)
        passed = sum(t["passed"] for t in tturns)
        product_rows.append(
            f"<tr><td>{e(name[product])}</td>"
            f"<td class='n'>{passed}/{len(tturns)} <span class='count' style='display:inline'>"
            f"{100 * passed / max(len(tturns), 1):.0f}%</span></td>"
            f"<td class='n'>{statistics.median(times):.0f} s <span class='count' style='display:inline'>"
            f"{min(times):.0f}–{max(times):.0f}</span></td>"
            f"<td class='n'>{statistics.median([t['session'].get('tool_calls', 0) for t in tturns]):.0f}</td>"
            f"<td class='n'>${cost / max(len(tturns), 1):.3f}</td>"
            f"<td class='n'>{sum(1 for f in flags if f)}/{len(flags)}</td>"
            f"<td class='n'>{f'{statistics.median(crossings):g}' if crossings else '–'}</td></tr>")
    per_product = ("<div class='scroll'><table><tr><th>Product</th><th class='n'>Turns passed</th>"
                   "<th class='n'>Time per turn</th><th class='n'>Tool calls per turn</th><th class='n'>Agent cost "
                   "per turn</th><th class='n'>Pictures with a defect</th><th class='n'>Crossings per picture</th>"
                   "</tr>" + "".join(product_rows) + "</table></div>")

    # one picture per product: the architecture task after its edit, the most legible at this size;
    # the caption gives that turn's result over every run, since one picture is one run
    figures = []
    for product in products:
        mine = [r for r in runs if r["product"] == product and r["task"] == "supabase-architecture"] or \
               [r for r in runs if r["product"] == product]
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

    top, _, bottom = notes.partition("<!-- after the results -->")
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    passed = sum(t["passed"] for t in turns)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)}</title>
<style>{font_faces()}{CSS}</style>
<main>
<h1>{e(title)}</h1>
<p class="lede">The Diagram Benchmark, internal working summary: not a published result (free plans, at most
{max(len([r for r in runs if (r["task"], r["product"]) == k]) for k in {(r["task"], r["product"]) for r in runs})}
runs per task and product, protocol not frozen). In all: <b>{len(runs)} runs</b>, <b>{passed} of {len(turns)} turns
passed</b> ({100 * passed / max(len(turns), 1):.0f}%), <b>${agent_cost + judge_cost:.2f}</b> (agent
${agent_cost:.2f}, judge ${judge_cost:.2f}) and <b>{wall / 60:.0f} minutes</b> of runs.</p>
{top}
<h2>Results by task and product</h2>
<div class="legend"><span><i class="t pass"></i>passed</span><span><i class="t fail"></i>failed</span>
<span><i class="t na"></i>not counted</span><span>Each group is one run: the first diagram, then the change.
Hover a square for the reason.</span></div>
{results}
<p class="note">"Not counted": the free plan ran out during the run (Eraser), or the turn was read before the
product's reader existed. Four more tasks are private and change every edition, so no vendor, Whimsical included, can
tune for them; they aren't in this round.</p>
<h2>By product</h2>
{per_product}
<p class="note">Turns that weren't counted are left out. Time and tool calls: median per turn, then the range. Agent cost:
the model's list price. Pictures with a defect: the judge saw at least one line through a box, label over text,
overlapping boxes or cut-off text. Crossings: median number of crossing lines per picture, counted apart since some
can't be avoided.</p>
<h2>What the diagrams look like</h2>
<p class="note">The architecture task after its change ("group the services behind the gateway, database at the
bottom"), each drawn by the product's own renderer. One picture is one run: the squares give that turn in every run.</p>
<div class="figures">{''.join(figures)}</div>
{bottom}
<footer>Generated {generated} by <code>harness.summary</code>.</footer>
</main>
"""

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", required=True, help="first day of the round, YYYY-MM-DD")
    parser.add_argument("--notes", help="an HTML fragment with the round's findings")
    parser.add_argument("--title", default="Diagram Agent benchmark: test round")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    notes = Path(args.notes).read_text() if args.notes else ""
    Path(args.out).write_text(build(args.since, notes, args.title))
    print(args.out)
