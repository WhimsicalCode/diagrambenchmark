"""A shareable one-file summary of a round of runs: results per task and product, time, cost,
layout flaws, with a few pictures. No account details: board links and IDs aren't in it,
and pictures carry nothing but the diagrams.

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

TASK_NAMES = {
    "pep-lifecycle": "PEP lifecycle (flowchart from a 2,500-word process document)",
    "chinook-er": "Chinook database (ER diagram from SQL)",
    "supabase-architecture": "Supabase self-hosting (architecture from a docker-compose file)",
    "oauth-pkce-sequence": "OAuth with PKCE (sequence diagram from two RFCs)",
    "gdpr-rights-mindmap": "GDPR rights (mind map from the law's structure)",
    "http-decision-flow": "HTTP decision flow (57 decisions: the scale test)",
}
CSS = """
body{font:15px/1.5 -apple-system,system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 24px;color:#1b1f24}
h1{font-size:28px;margin-bottom:4px}h2{font-size:20px;margin-top:44px;border-bottom:1px solid #e3e3e3;padding-bottom:6px}
.lede{color:#4a5260;font-size:16px}table{border-collapse:collapse;margin:12px 0;width:100%}
th,td{border:1px solid #e3e3e3;padding:6px 9px;text-align:left;vertical-align:top}th{background:#f6f7f9;font-weight:600}
td.c{text-align:center}.pass{color:#1e7f3e;font-weight:700}.fail{color:#c9302c;font-weight:700}.na{color:#9aa0a6}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:16px}
.card{border:1px solid #e3e3e3;border-radius:8px;padding:12px}
.card img{width:100%;max-height:520px;object-fit:contain;border:1px solid #eee;background:#fff}
.muted{color:#6a737d;font-size:13px}.kpi{display:flex;gap:16px;flex-wrap:wrap;margin:16px 0}
.kpi div{background:#f6f7f9;border-radius:8px;padding:12px 16px;min-width:150px}.kpi b{display:block;font-size:22px}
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
    """A turn read before its product's reader existed, with nothing recorded to read it again."""
    turn_dir = run["dir"] / f"turn-{n}"
    product = load_products()[run["product"]]
    t = run["score"]["turns"][n - 1]
    notes = " ".join((load(turn_dir / "diagram.json") or {}).get("notes", []))
    return (product["readback"] == "mcp" and str(t.get("steps_found", "")).startswith("0/")
            and (not (turn_dir / "readback-raw.json").exists() or "not in the turn's recording" in notes))


def limited(run):
    return bool(run["meta"].get("plan_limit"))


def mark(run, t):
    if limited(run):
        return "<span class='na' title='the free plan ran out during this run'>L</span>"
    if unreadable(run, t["turn"]):
        return "<span class='na' title='read before its reader existed'>–</span>"
    return "<span class='pass'>✓</span>" if t["passed"] else "<span class='fail'>✗</span>"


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
    tasks = [t for t in TASK_NAMES if any(r["task"] == t for r in runs)]
    e = html.escape

    agent_cost = sum(t["session"].get("cost_usd") or 0 for r in runs for t in r["score"]["turns"])
    judge_cost = sum(judge_flags(td)[1] for r in runs for td in r["dir"].glob("turn-*"))
    agent_time = sum((t["session"].get("duration_ms") or 0) / 1000 for r in runs for t in r["score"]["turns"])
    wall = sum(r["meta"].get("wall_time_s") or 0 for r in runs)
    turns = [t for r in runs if not limited(r) for t in r["score"]["turns"] if not unreadable(r, t["turn"])]

    # results: per task and product, every run's turns
    head = "".join(f"<th>{e(load_products()[t]['name'])}</th>" for t in products)
    rows = []
    for task in tasks:
        cells = []
        for product in products:
            mine = [r for r in runs if r["task"] == task and r["product"] == product]
            marks = " · ".join(" ".join(mark(r, t) for t in r["score"]["turns"]) for r in mine)
            cells.append(f"<td class='c'>{marks or '<span class=na>not run</span>'}</td>")
        rows.append(f"<tr><td>{e(TASK_NAMES[task])}</td>{''.join(cells)}</tr>")
    results = f"<table><tr><th>Task</th>{head}</tr>{''.join(rows)}</table>"

    # per product: pass rate, time, cost, layout flags
    product_rows = []
    for product in products:
        mine = [r for r in runs if r["product"] == product]
        tturns = [t for r in mine if not limited(r) for t in r["score"]["turns"] if not unreadable(r, t["turn"])]
        times = [(t["session"].get("duration_ms") or 0) / 1000 for t in tturns]
        flags = [judge_flags(td)[0] for r in mine for td in sorted(r["dir"].glob("turn-*"))]
        flags = [f for f in flags if f is not None]
        crossings = [judge_flags(td, ["crossings"])[0] for r in mine for td in sorted(r["dir"].glob("turn-*"))]
        crossings = [c for c in crossings if c is not None]
        cost = sum(t["session"].get("cost_usd") or 0 for t in tturns)
        product_rows.append(
            f"<tr><td>{e(load_products()[product]['name'])}</td><td>{sum(t['passed'] for t in tturns)}/{len(tturns)}</td>"
            f"<td>{statistics.median(times):.0f} s ({min(times):.0f}–{max(times):.0f})</td>"
            f"<td>{statistics.median([t['session'].get('tool_calls', 0) for t in tturns]):.0f}</td>"
            f"<td>${cost / max(len(tturns), 1):.3f}</td>"
            f"<td>{sum(1 for f in flags if f)}/{len(flags)}</td>"
            f"<td>{statistics.median(crossings) if crossings else '–':g}</td></tr>" if crossings else
            f"<td>{sum(1 for f in flags if f)}/{len(flags)}</td><td>–</td></tr>")
    per_product = ("<table><tr><th>Product</th><th>Turns passed</th><th>Time per turn, median (range)</th>"
                "<th>Tool calls per turn, median</th><th>Agent cost per turn</th><th>Pictures with a defect: a line through "
                "a box, a label over text, overlapping boxes, cut-off text (judge)</th><th>Crossing lines per picture, "
                "median (judge)</th></tr>" + "".join(product_rows) + "</table>")

    # one picture per product: the architecture task after its edit, the most legible at this size
    cards = []
    for product in products:
        mine = [r for r in runs if r["product"] == product and r["task"] == "supabase-architecture" and not limited(r)] or \
               [r for r in runs if r["product"] == product and not limited(r)]
        if not mine:
            continue
        r = mine[-1]
        turn_dir = sorted(r["dir"].glob("turn-*"))[-1]
        src = picture(turn_dir / "render.png")
        if src:
            t = r["score"]["turns"][-1]
            status = "passed" if t["passed"] else "failed"
            cards.append(f"<div class='card'><b>{e(load_products()[product]['name'])}</b> · {e(TASK_NAMES[r['task']].split(' (')[0])}"
                         f" · {status}<img src='{src}'><div class='muted'>{e((load(turn_dir / 'render.json') or {}).get('source', ''))}</div></div>")

    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"""<!doctype html><meta charset="utf-8"><title>{e(title)}</title><style>{CSS}</style>
<h1>{e(title)}</h1>
<p class="lede">Internal working summary of The Diagram Benchmark's Diagram Agent test. Not a published result:
free plans, one or two runs per task and product, protocol not frozen. Generated {generated}.</p>
<div class="kpi"><div><b>{len(runs)}</b>runs</div><div><b>{len(turns)}</b>turns scored</div>
<div><b>{sum(t['passed'] for t in turns)}/{len(turns)}</b>turns passed</div>
<div><b>${agent_cost + judge_cost:.2f}</b>total cost (agent ${agent_cost:.2f}, judge ${judge_cost:.2f})</div>
<div><b>{wall / 60:.0f} min</b>run time, end to end ({agent_time / 60:.0f} min in the agent)</div></div>
{notes}
<h2>Results by task and product</h2>
<p class="muted">Each mark is one turn: the first diagram, then the requested change. Runs are separated by "·".
"–": a turn read before its product's reader existed; "L": the free plan ran out during the run. Both are left out
of every count.</p>
{results}
<h2>By product</h2>{per_product}
<h2>What the diagrams look like</h2>
<p class="muted">The architecture task after its edit ("group the services behind the gateway, database at the bottom"),
each drawn by the product's own renderer.</p><div class="cards">{''.join(cards)}</div>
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
