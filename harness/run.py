"""Run a task on a tool, read each result back, score it.

    uv run -m harness.run run --task spike-refund-flowchart --tool drawio --runs 3
    uv run -m harness.run score <run dir>
    uv run -m harness.run report --task spike-refund-flowchart

Raw runs are written to <data dir>/runs/, outside the repository: they're published only
after redaction.
"""

import argparse
import json
import os
import random
import time
from pathlib import Path

from harness import readback, transcript
from harness.claude import run_session
from harness.graph import Diagram
from harness.score import score

ROOT = Path(__file__).resolve().parent.parent
BENCHMARK_ID = "diagram-agent"
BENCHMARK = ROOT / BENCHMARK_ID
DATA_DIR = Path(os.environ.get("TDB_DATA_DIR", "~/.local/share/thediagrambenchmark")).expanduser()
DEFAULT_MODEL = "claude-sonnet-5-5"


def load_tools():
    return json.loads((BENCHMARK / "tools.json").read_text())


def load_task(task_id):
    return json.loads((BENCHMARK / "tasks" / f"{task_id}.json").read_text())


def run(task_id, tool_ids, runs, model):
    task, tools = load_task(task_id), load_tools()
    order = [(tool_id, n) for tool_id in tool_ids for n in range(1, runs + 1)]
    random.shuffle(order)  # randomized run order (rule 7)
    for tool_id, n in order:
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        out_dir = DATA_DIR / "runs" / task_id / tool_id / f"{stamp}-{n}"
        print(f"{tool_id} run {n}: {out_dir}")
        meta = run_session(BENCHMARK_ID, tool_id, tools[tool_id], task["prompt"], model, out_dir)
        meta["task"] = task_id
        (out_dir / "meta.json").write_text(json.dumps(meta, indent=1))
        result = score_run(out_dir)
        print(f"  passed={result['passed']} steps={result['steps_found']} "
              f"calls={result['session']['tool_calls']} time={meta['wall_time_s']}s")


def score_run(out_dir):
    out_dir = Path(out_dir)
    meta = json.loads((out_dir / "meta.json").read_text())
    task, tool = load_task(meta["task"]), load_tools()[meta["tool"]]
    events = transcript.load(out_dir / "transcript.jsonl")
    calls = transcript.tool_calls(events)
    if tool["readback"] == "transcript":
        diagram = readback.READERS[meta["tool"]](calls)
    else:
        from harness import readback_mcp
        diagram = readback_mcp.READERS[meta["tool"]](meta["tool"], tool, calls)
    (out_dir / "diagram.json").write_text(json.dumps(diagram.to_dict(), indent=1))
    result = score(diagram, task["checklist"]) if diagram.nodes else {
        "passed": False, "steps_found": f"0/{len(task['checklist']['nodes'])}", "notes": diagram.notes}
    result["session"] = transcript.summary(events)
    result["readback"] = {"source": diagram.source, "notes": diagram.notes}
    (out_dir / "score.json").write_text(json.dumps(result, indent=1))
    return result


def report(task_id):
    rows = {}
    for score_file in sorted((DATA_DIR / "runs" / task_id).glob("*/*/score.json")):
        result = json.loads(score_file.read_text())
        meta = json.loads((score_file.parent / "meta.json").read_text())
        rows.setdefault(meta["tool"], []).append((result, meta))
    print(f"| Tool | Runs | Passed | Steps found | Tool calls | Time (s) | Overlaps | Crossings |")
    print("|---|---|---|---|---|---|---|---|")
    for tool_id, results in sorted(rows.items()):
        def col(f):
            return ", ".join(str(f(r, m)) for r, m in results)
        print(f"| {tool_id} | {len(results)} | {sum(r['passed'] for r, _ in results)} "
              f"| {col(lambda r, m: r['steps_found'])} | {col(lambda r, m: r['session']['tool_calls'])} "
              f"| {col(lambda r, m: m['wall_time_s'])} "
              f"| {col(lambda r, m: r.get('layout', {}).get('overlapping_pairs', '-'))} "
              f"| {col(lambda r, m: r.get('layout', {}).get('crossings_straight_line', '-'))} |")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run")
    p.add_argument("--task", required=True)
    p.add_argument("--tool", required=True, action="append")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p = sub.add_parser("score")
    p.add_argument("run_dir")
    p = sub.add_parser("report")
    p.add_argument("--task", required=True)
    args = parser.parse_args()
    if args.command == "run":
        run(args.task, args.tool, args.runs, args.model)
    elif args.command == "score":
        print(json.dumps(score_run(args.run_dir), indent=1))
    else:
        report(args.task)


if __name__ == "__main__":
    main()
