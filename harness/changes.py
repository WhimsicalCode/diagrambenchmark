"""Every turn whose verdict changed after an edition's runs, and why: a reader fix (the
diagram read again or scored with the fixed scorer), an answer-key fix, or a run set aside
and run again. Compares the scores as first published (a backup of every turn's score.json
taken before the changes) with the scores now.

    uv run -m harness.changes <edition> <backup runs dir> <out.json>
"""

import json
import sys
from pathlib import Path

from harness import score as scoring
from harness.graph import Diagram
from harness.keyfixes import apply as apply_key_fixes
from harness.run import DATA_DIR, load_task


def edition_runs(edition):
    out = []
    for meta in (DATA_DIR / "runs").rglob("meta.json"):
        m = json.loads(meta.read_text())
        if m.get("edition") == edition:
            out.append((str(meta.parent.relative_to(DATA_DIR / "runs")), m))
    return sorted(out)


def verdicts(run_dir, task, n_turns):
    out = []
    for n in range(1, n_turns + 1):
        f = run_dir / f"turn-{n}" / "diagram.json"
        if not f.exists():
            out.append(False)
            continue
        out.append(bool(scoring.score(Diagram.from_dict(json.loads(f.read_text())),
                                      task["turns"][n - 1]["checklist"])["passed"]))
    return out


def main(edition, backup, out_path):
    backup = Path(backup)
    set_aside = {e["run"]: e for e in json.loads((DATA_DIR / "editions" / edition / "set-aside.json").read_text())}
    rows, totals = [], {}
    for rel, meta in edition_runs(edition):
        task_id, product, model = meta["task"], meta["product"], meta["model"]
        frozen = load_task(task_id)
        fixed = apply_key_fixes(task_id, frozen, edition)
        n = len(frozen["turns"])
        now = [t["passed"] for t in json.loads((DATA_DIR / "runs" / rel / "score.json").read_text())["turns"]]
        reread = verdicts(DATA_DIR / "runs" / rel, frozen, n)  # fixed readers, frozen key
        old_file = backup / rel / "score.json"
        for k in range(n):
            t = totals.setdefault(product, {}).setdefault(model, {"first": 0, "now": 0, "turns": 0})
            t["turns"] += 1
            t["now"] += now[k]
            if old_file.exists():
                before = json.loads(old_file.read_text())["turns"][k]["passed"]
                t["first"] += before
                if before != now[k]:
                    cause = "reader fix" if reread[k] != before else "answer-key fix"
                    if reread[k] != before and now[k] != reread[k]:
                        cause = "reader fix and answer-key fix"
                    rows.append({"run": rel, "turn": k + 1, "before": before, "now": now[k], "why": cause})
    # runs set aside after the window and run again: their old verdicts out, the new ones in
    for old, entry in set_aside.items():
        if not entry.get("rerun"):
            continue
        old_score = backup / old / "score.json"
        if not old_score.exists():
            continue
        task_id = "/".join(old.split("/")[:-2])
        product = old.split("/")[-2]
        model = json.loads((DATA_DIR / "discarded" / old / "meta.json").read_text())["model"]
        for k, turn in enumerate(json.loads(old_score.read_text())["turns"]):
            totals[product][model]["first"] += turn["passed"]
            rows.append({"run": old, "turn": k + 1, "before": turn["passed"], "now": None,
                         "why": f"set aside ({entry['kind']}) and run again: {entry['rerun']}"})
    Path(out_path).write_text(json.dumps({"edition": edition, "changed_turns": rows, "totals": totals}, indent=1) + "\n")
    print(f"{len(rows)} turn changes -> {out_path}")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
