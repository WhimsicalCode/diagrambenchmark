"""A local page to read what the harness did: every run, its picture, score, judges and
geometry, and the judge calibration. Written to <data dir>/report/index.html.

    uv run -m harness.report [--open]
"""

import html
import json
import subprocess
import sys
from pathlib import Path

from harness.geometry import check
from harness.judge import QUESTIONS
from harness.run import DATA_DIR

OUT = DATA_DIR / "report"
QUESTION_NAMES = {
    "connector_through_shape": "Connector through a shape", "label_overlaps": "Label over a shape or label",
    "overlapping_shapes": "Overlapping shapes", "text_cut_off": "Text not fully readable",
    "crossings": "Crossing connectors",
}
CSS = """
body{font:14px/1.45 -apple-system,system-ui,sans-serif;margin:32px auto;max-width:1200px;color:#1b1f24;padding:0 24px}
h1{font-size:24px}h2{font-size:19px;margin-top:40px;border-bottom:1px solid #ddd;padding-bottom:6px}
h3{font-size:15px;margin:0 0 8px}table{border-collapse:collapse;margin:8px 0}
td,th{border:1px solid #e3e3e3;padding:4px 8px;text-align:left;vertical-align:top}th{background:#f6f7f9}
.run{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:24px}
.run-wrap{border:1px solid #e3e3e3;border-radius:8px;padding:16px;margin:16px 0}
.run img{max-width:100%;border:1px solid #eee}.pass{color:#1e7f3e;font-weight:600}.fail{color:#c9302c;font-weight:600}
.diff{background:#fff3cd}.muted{color:#6a737d}.reply{white-space:pre-wrap;background:#f6f7f9;padding:8px;border-radius:6px}
details{margin:6px 0}summary{cursor:pointer;color:#0b5cad}
"""


def e(value):
    return html.escape(str(value))


def load(path):
    return json.loads(path.read_text()) if path.exists() else None


def judge_table(judges, geometry):
    if not judges:
        return "<p class='muted'>Not judged yet.</p>"
    rows = []
    for model, verdict in judges.items():
        for q in QUESTIONS:
            answer = (verdict.get("answers") or {}).get(q, {})
            truth = geometry.get(q) if geometry else None
            diff = truth is not None and truth != answer.get("count")
            rows.append(f"<tr class='{'diff' if diff else ''}'><td>{e(QUESTION_NAMES[q])}</td>"
                        f"<td>{e(answer.get('count'))}</td><td>{'' if truth is None else e(truth)}</td>"
                        f"<td>{e(answer.get('where', ''))}</td></tr>")
        model_name = e(model)
    head = (f"<p class='muted'>Judge: {model_name}. Geometry: exact count from the renderer, where available "
            "(yellow rows disagree).</p>")
    return head + ("<table><tr><th>Question</th><th>Judge</th><th>Geometry</th><th>Where (judge)</th></tr>"
                   + "".join(rows) + "</table>")


def turn_column(run_dir, turn):
    turn_dir = run_dir / f"turn-{turn['turn']}"
    render = load(turn_dir / "render.json")
    geometry = check(render["geometry"]) if render and render.get("geometry") else None
    status = "<span class='pass'>Passed</span>" if turn["passed"] else "<span class='fail'>Failed</span>"
    problems = [f"Missing step: {s}" for s in turn.get("missing_steps", [])]
    problems += [f"Missing connection: {c}" for c in turn.get("missing_connections", [])]
    problems += [f"Unlabelled branches: {s}" for s in turn.get("unlabelled_branches", [])]
    problems += turn.get("notes", [])
    session = turn["session"]
    moved = turn.get("stability")
    moved_line = ""
    if moved and moved.get("steps_compared"):
        moved_line = (f"<tr><th>Steps moved</th><td>{moved['steps_moved']} of {moved['steps_compared']} moved more than "
                      f"{moved['moved_threshold']} px (median {moved['median_move']} px, most {moved['max_move']} px)</td></tr>")
    image = (f"<img src='../runs/{e((turn_dir / 'render.png').relative_to(DATA_DIR / 'runs'))}'>"
             if (turn_dir / "render.png").exists() else "<p class='muted'>No picture.</p>")
    mapping = "".join(f"<tr><td>{e(step)}</td><td>{e(m[1]) if m and m[1] else '<i>not found</i>'}</td></tr>"
                      for step, m in turn.get("mapping", {}).items())
    calls = ", ".join(n.split("__")[-1] for n in session.get("tool_call_names", []))
    cost = session.get("cost_usd")
    return f"""<div><h3>Turn {turn['turn']} · {status}</h3>{image}
<p class="muted">{e(render['source']) if render else ''}</p>
<table><tr><th>Checklist</th><td>{e(turn['steps_found'])} steps found, {turn.get('extra_nodes', 0)} extra
{''.join('<br>' + e(p) for p in problems)}</td></tr>
<tr><th>Turn</th><td>{session.get('tool_calls', 0)} tool calls ({e(calls)}), {session.get('duration_ms', 0) / 1000:.1f} s{f', ${cost:.3f}' if cost is not None else ''}</td></tr>
{moved_line}</table>
<h3>Layout</h3>{judge_table(load(turn_dir / 'judges.json'), geometry)}
<details><summary>Which shape matched each checklist step</summary><table>{mapping}</table></details>
<details><summary>The agent's reply</summary><div class="reply">{e(session.get('final_text') or '')}</div></details>
</div>"""


def run_card(run_dir):
    meta, score = load(run_dir / "meta.json"), load(run_dir / "score.json")
    if not meta or not score or "turns" not in score:
        return ""
    status = "<span class='pass'>Passed every turn</span>" if score["passed"] else "<span class='fail'>Failed a turn</span>"
    columns = "".join(turn_column(run_dir, t) for t in score["turns"])
    return f"""<div class="run-wrap"><h3>{e(meta['product'])} · {e(run_dir.name)} · {status} · {e(meta['model'])}</h3>
<div class="run" style="grid-template-columns:repeat({len(score['turns'])},minmax(0,1fr))">{columns}</div>
<p class="muted">Raw files: {e(run_dir)}</p></div>"""


def calibration_section():
    cases = sorted((DATA_DIR / "calibration").glob("*/render.json"))
    if not cases:
        return ""
    cards = []
    for path in cases:
        case = path.parent
        record = load(path)
        truth = record.get("truth") or check(record["geometry"])
        cards.append(f"""<div class="run-wrap run"><div><h3>{e(case.name)}</h3>
<img src='../calibration/{e(case.name)}/render.png'></div><div>
{judge_table(load(case / 'judges.json'), truth)}</div></div>""")
    return ("<h2>Judge calibration: diagrams with planted flaws</h2><p>Each case is drawn by the product's own "
            "renderer with flaws placed on purpose; the geometry gives the right answer. These cases were used "
            "to tune the prompt, so their agreement isn't evidence; a held-out set will be.</p>" + "".join(cards))


def summary(runs):
    rows = {}
    for run_dir in runs:
        score = load(run_dir / "score.json")
        if score and "turns" in score:
            rows.setdefault(score["product"], []).append(score)
    out = ["<table><tr><th>Product</th><th>Turn</th><th>Runs</th><th>Passed checklist</th><th>Tool calls</th>"
           "<th>Time (s)</th><th>Steps moved</th></tr>"]
    for product, results in sorted(rows.items()):
        for n in range(max(len(r["turns"]) for r in results)):
            turns = [r["turns"][n] for r in results if len(r["turns"]) > n]
            out.append(f"<tr><td>{e(product)}</td><td>{n + 1}</td><td>{len(turns)}</td>"
                       f"<td>{sum(t['passed'] for t in turns)}</td>"
                       f"<td>{e(', '.join(str(t['session'].get('tool_calls', 0)) for t in turns))}</td>"
                       f"<td>{e(', '.join(format(t['session'].get('duration_ms', 0) / 1000, '.1f') for t in turns))}</td>"
                       f"<td>{e(', '.join(str((t.get('stability') or {}).get('steps_moved', '–')) for t in turns))}</td></tr>")
    return "".join(out) + "</table>"


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    sections = []
    for task_dir in sorted((DATA_DIR / "runs").glob("*")):
        runs = sorted(task_dir.glob("*/*/"))
        sections.append(f"<h2>Task: {e(task_dir.name)}</h2>{summary(runs)}" + "".join(run_card(r) for r in runs))
    page = (f"<!doctype html><meta charset='utf-8'><title>The Diagram Benchmark: harness report</title>"
            f"<style>{CSS}</style><h1>The Diagram Benchmark: harness report</h1>"
            f"<p class='muted'>Local and private: built from the raw runs in {e(DATA_DIR)}. Not published.</p>"
            + "".join(sections) + calibration_section())
    (OUT / "index.html").write_text(page)
    return OUT / "index.html"


if __name__ == "__main__":
    path = build()
    print(path)
    if "--open" in sys.argv:
        subprocess.run(["open", str(path)])
