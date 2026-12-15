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
from harness import keyfixes
from harness.keyfixes import apply as apply_key_fixes
from harness.run import DATA_DIR, load_task

FIXES = {  # the reader and scorer fixes after edition 2026-12's runs, by commit
    "0d6a383": "FigJam re-read from the recorded reply",
    "27b4f06": "Whimsical frame tags aren't a title",
    "f7acd10": "Eraser: a dash inside a quoted label",
    "eadd201": "a loose connector end on a box's border",
    "b83351f": "Excalidraw: branch labels inside a panel",
    "c945a87": "FigJam: text lying on a shape is its text",
    "bef0037": "lanes and the shape-to-step search",
    "40d17db": "sorting: title bars and headings",
    "3844d2d": "database diagrams read as one diagram",
    "8babc80": "tldraw lines and hand-drawn boxes",
    "c88d70a": "a stand-alone panel doesn't connect two steps",
    "313c5ee": "Lucid lanes each their own band",
}


def key_fixes_needed(task_id, frozen, edition, run_dir, n):
    """The answer-key fixes a turn's new verdict depends on: those without which it changes back."""
    fixes = [f for f in keyfixes.load(edition) if f["task"] == task_id]
    full = verdicts(run_dir, apply_key_fixes(task_id, frozen, edition), n)
    needed = set()
    for fix in fixes:
        original = keyfixes.load
        keyfixes.load = lambda e, skip=fix["id"]: [f for f in original(e) if f["id"] != skip]
        try:
            without = verdicts(run_dir, apply_key_fixes(task_id, frozen, edition), n)
        finally:
            keyfixes.load = original
        for k in range(n):
            if without[k] != full[k]:
                needed.add((k, fix["id"]))
    return needed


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
    found = Path(__file__).resolve().parent.parent / "diagram-agent" / "editions" / edition / "reader-fix-attribution.json"
    # the commit from which each turn changed, found by re-reading the changed runs at every fix commit in turn
    attribution = json.loads(found.read_text()) if found.exists() else {}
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
                    row = {"run": rel, "turn": k + 1, "before": before, "now": now[k], "why": cause}
                    if "reader" in cause:
                        commit = attribution.get(f"{rel}#{k + 1}") or ("c88d70a" if not now[k] else None)
                        row["reader_fix"] = commit and f"{commit}: {FIXES[commit]}"
                    if "answer-key" in cause:
                        row["key_fixes"] = sorted(i for t, i in key_fixes_needed(task_id, frozen, edition,
                                                                                DATA_DIR / "runs" / rel, n) if t == k)
                    rows.append(row)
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
