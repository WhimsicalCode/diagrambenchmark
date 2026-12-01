"""Private tasks: kept outside the repository, fingerprinted at the protocol freeze.

The private tasks of an edition live in <private dir>/private-tasks/<edition>/, as
p1.json, p2.json, ... They aren't published before the runs. At the freeze, `commit`
writes their SHA-256 fingerprints to diagram-agent/editions/<edition>/private-tasks.sha256,
which is committed with the protocol. When the tasks are published after the edition,
anyone can run `verify` (or `shasum -a 256`) to check they weren't changed after the
freeze.

    uv run -m harness.private commit 2027-02
    uv run -m harness.private verify 2027-02 [<folder with the published tasks>]
"""

import hashlib
import sys
from pathlib import Path

from harness.claude import PRIVATE_DIR

ROOT = Path(__file__).resolve().parent.parent
EDITIONS = ROOT / "diagram-agent" / "editions"


def private_dir(edition):
    return PRIVATE_DIR / "private-tasks" / edition


def fingerprints(folder):
    files = sorted(Path(folder).glob("*.json"))
    if not files:
        raise SystemExit(f"No task files in {folder}")
    return [(hashlib.sha256(f.read_bytes()).hexdigest(), f.name) for f in files]


def commit(edition):
    manifest = EDITIONS / edition / "private-tasks.sha256"
    if manifest.exists():
        raise SystemExit(f"{manifest} exists: the private tasks of {edition} are already frozen")
    manifest.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{digest}  {name}" for digest, name in fingerprints(private_dir(edition))]
    manifest.write_text("\n".join(lines) + "\n")  # the format `shasum -a 256 -c` reads
    print(f"Wrote {manifest} ({len(lines)} tasks). Commit it with the protocol.")


def verify(edition, folder=None):
    manifest = EDITIONS / edition / "private-tasks.sha256"
    expected = dict(reversed(line.split("  ", 1)) for line in manifest.read_text().splitlines() if line)
    actual = {name: digest for digest, name in fingerprints(folder or private_dir(edition))}
    ok = expected == actual
    for name in sorted(set(expected) | set(actual)):
        state = "ok" if expected.get(name) == actual.get(name) else "CHANGED or missing"
        print(f"{name}: {state}")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("commit", "verify"):
        raise SystemExit(__doc__)
    if sys.argv[1] == "commit":
        commit(sys.argv[2])
    else:
        verify(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
