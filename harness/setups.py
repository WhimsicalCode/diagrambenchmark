"""Each product's official setup for an agent tool: what its maker ships for that tool (a
plugin or extension), at a pinned commit, from products.json ("setups": {tool: ...}).

Rule (2026-12-10): the maker's own plugin or extension for that tool, with the skills bundled in
it; skills published apart from it don't count. The harness keeps its own sign-in: the plugin's
server entry gives the server's address and headers (the harness adds its token), and its skills
come with it. A setup can also name another server entirely (draw.io's Gemini CLI extension runs
draw.io's local server).

    uv run -m harness.setups              fetch every setup at its pinned commit, list what each has
"""

import io
import json
import shutil
import tarfile
import urllib.request
from pathlib import Path

from harness.claude import CACHE_DIR

TOOLS = {"claude": "claude-code", "gpt": "codex-cli", "gemini": "gemini-cli"}


def setup_for(product, tool):
    return (product.get("setups") or {}).get(tool)


def fetch(setup):
    """The setup's folder at its pinned commit, from GitHub's archive (cached), its own MCP
    server entries removed: the harness connects the server itself, signed in."""
    repo, ref, sub = setup["repo"], setup["ref"], setup.get("path", "").strip("/")
    target = CACHE_DIR / "setups" / f"{repo.replace('/', '__')}@{ref[:12]}" / (sub or "_root")
    if target.exists():
        return target
    url = f"https://codeload.github.com/{repo}/tar.gz/{ref}"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "diagram-client"}), timeout=120) as r:
        data = r.read()
    tmp = target.with_name(target.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not (member.isfile() or member.isdir()):
                continue  # no links: plain files only
            parts = Path(member.name).parts[1:]  # drop the archive's top folder
            rel = Path(*parts) if parts else None
            if rel is None or ".." in rel.parts:
                continue
            if sub:
                try:
                    rel = rel.relative_to(sub)
                except ValueError:
                    continue
            if member.isdir():
                (tmp / rel).mkdir(parents=True, exist_ok=True)
                continue
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp / rel).write_bytes(tar.extractfile(member).read())
    for name in (".mcp.json", "mcp.json"):  # the harness connects the server itself
        (tmp / name).unlink(missing_ok=True)
    tmp.rename(target)
    return target


def skills(folder):
    return sorted(p.parent.name for p in folder.glob("skills/*/SKILL.md"))


def summary(product_id, product, tool):
    """What a run records about the setup it used."""
    setup = setup_for(product, tool)
    if not setup:
        return {"tool": tool, "official": None, "what": "no official setup for this tool: the bare MCP server"}
    folder = fetch(setup)
    return {"tool": tool, "official": f"github.com/{setup['repo']}@{setup['ref'][:12]}/{setup.get('path', '')}".rstrip("/"),
            "listed": setup.get("listed"), "headers": sorted((setup.get("headers") or {}).keys()),
            "skills": skills(folder) if setup.get("skills", True) else [],
            "server": setup.get("server"), "note": setup.get("note")}


if __name__ == "__main__":
    from harness.run import load_products
    for pid, product in load_products().items():
        for tool in ("claude-code", "codex-cli", "gemini-cli"):
            if setup_for(product, tool):
                s = summary(pid, product, tool)
                print(f"{pid:10} {tool:12} skills {len(s['skills']):2}  headers {s['headers']}  {s['official']}")
