"""Answer-key fixes after a freeze: the task files stay as frozen (and fingerprinted), and each
fix is a dated, explained change of one checklist or step field, applied when scoring that
edition's runs. A fix states the field's frozen value (`was`): it applies only to the key it
was written for. Fixes of public tasks are in diagram-agent/editions/<edition>/key-fixes.json;
fixes of private tasks in <private dir>/private-tasks/<edition>/key-fixes/key-fixes.json,
fingerprinted in diagram-agent/editions/<edition>/key-fixes-private.sha256 and published with
the tasks.

    uv run -m harness.keyfixes fingerprint <edition>
"""

import copy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EDITIONS = ROOT / "diagram-agent" / "editions"


def private_file(edition):
    """The private tasks' key fixes: published next to the public ones once the tasks are."""
    published = EDITIONS / edition / "key-fixes-private.json"
    if published.exists():
        return published
    from harness.private import private_dir
    return private_dir(edition) / "key-fixes" / "key-fixes.json"


def load(edition):
    fixes = []
    for path in (EDITIONS / edition / "key-fixes.json", private_file(edition)):
        if path.exists():
            record = json.loads(path.read_text())
            if "base_edition" in record:  # a retest starts from the published answer key
                # Keep each correction independently removable for harness.changes.
                replaced = {f.get("replaces") for f in record["fixes"]}
                fixes += [f for f in load(record["base_edition"]) if f["id"] not in replaced]
            fixes += record["fixes"]
    return fixes


def apply(task_id, task, edition):
    """The task with its edition's key fixes applied (a copy; the task itself is left alone)."""
    fixes = [f for f in load(edition) if f["task"] == task_id] if edition else []
    if not fixes:
        return task
    task = copy.deepcopy(task)
    for fix in fixes:
        for n in fix["turns"]:
            rule = task["turns"][n - 1]["checklist"]
            if "node" in fix:
                rule = rule["nodes"][fix["node"]]
            if rule.get(fix["field"]) != fix["was"]:
                raise SystemExit(f"key fix {fix['id']}: {task_id} turn {n} {fix.get('node', 'checklist')}.{fix['field']} "
                                 f"isn't the frozen value it fixes")
            rule[fix["field"]] = fix["value"]
    return task


def fingerprint(edition):
    path = private_file(edition)
    out = EDITIONS / edition / "key-fixes-private.sha256"
    out.write_text(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n")
    print(f"Wrote {out}. Commit it.")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "fingerprint":
        raise SystemExit(__doc__)
    fingerprint(sys.argv[2])
