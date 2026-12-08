"""Make a run publishable: replace secrets and test-account details, change nothing else.

    uv run -m harness.redact <run dir> <output dir>

Each kind of value is replaced by a fixed placeholder, so the logs stay readable and
anyone can see what was removed. Account-specific strings (names, workspace names) come
from <private dir>/redact.json, {"<exact string>": "<placeholder>"}, which stays private.
The counts per kind are written next to the files as redactions.json.
"""

import json
import re
import shutil
import sys
from pathlib import Path

from harness.claude import PRIVATE_DIR

BOARD_URL = re.compile(
    r"https?://(?:www\.)?(?:whimsical\.com|miro\.com/app/board|(?:www\.)?figma\.com/(?:board|file|design)"
    r"|lucid\.app/lucid(?:chart|spark)|app\.eraser\.io/workspace|app\.excalidraw\.com|mermaid\.ai/app"
    r"|diagramzu\.ai/s|diagramzu\.ai/app/d|l\.mermaid\.ai|datadef\.io/(?:p|d|project))/([A-Za-z0-9_=-]{6,})")

PATTERNS = [
    ("secret", re.compile(r"(?i)bearer\s+[a-z0-9._~+/=-]{16,}"), "Bearer <secret>"),
    ("secret", re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"), "<secret>"),
    ("secret", re.compile(r"\b(?:dd|dz)_live_[A-Za-z0-9_-]{8,}"), "<secret>"),
    ("secret", re.compile(r'(?i)("(?:access|refresh)_token"\s*:\s*")[^"]+'), r"\1<secret>"),
    ("account-id", re.compile(r"\borg_[A-Z0-9]{20,}\b"), "<org-id>"),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
    ("local-path", re.compile(r"/(?:Users|home)/[^/\s\"']+"), "~"),
    ("local-path", re.compile(r"/(?:private/)?(?:var/folders|tmp)/[^\s\"']+"), "<tmp>"),
]


def account_strings():
    path = PRIVATE_DIR / "redact.json"
    return json.loads(path.read_text()) if path.exists() else {}


def board_ids(texts):
    """IDs of the boards a run touched, taken from their URLs, each with a stable
    placeholder so the logs still show which calls touched the same board."""
    ids = {}
    for text in texts:
        for board_id in BOARD_URL.findall(text):
            ids.setdefault(board_id, f"<board-{len(ids) + 1}>")
    return ids


def redact_text(text, counts, boards=None):
    for board_id, placeholder in (boards or {}).items():
        if board_id in text:
            counts["board-id"] = counts.get("board-id", 0) + text.count(board_id)
            text = text.replace(board_id, placeholder)
    for value, placeholder in account_strings().items():
        if value and value in text:
            counts["account"] = counts.get("account", 0) + text.count(value)
            text = text.replace(value, placeholder)
    for kind, pattern, replacement in PATTERNS:
        text, n = pattern.subn(replacement, text)
        if n:
            counts[kind] = counts.get(kind, 0) + n
    return text


def redact_run(run_dir, out_dir):
    run_dir, out_dir = Path(run_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    # every file, turn folders and saved tool replies included (read-backs hold board ids and names)
    files = [p for p in sorted(run_dir.rglob("*")) if p.is_file()]
    texts = {p: p.read_text() for p in files if p.suffix in (".jsonl", ".json", ".txt", ".svg", ".md")}
    boards = board_ids(texts.values())
    for path in files:
        target = out_dir / path.relative_to(run_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        if path in texts:
            target.write_text(redact_text(texts[path], counts, boards))
        else:
            shutil.copy2(path, target)
    (out_dir / "redactions.json").write_text(json.dumps(counts, indent=1))
    return counts


if __name__ == "__main__":
    print(json.dumps(redact_run(sys.argv[1], sys.argv[2])))
