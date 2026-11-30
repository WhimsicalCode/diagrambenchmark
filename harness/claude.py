"""Run one agent session: pinned Claude Code, headless, isolated, one MCP server.

Every session gets the same setup: a fresh config directory, an empty working
directory, no built-in tools, no personal settings, instructions or hooks (--bare), and
only the MCP server of the tool under test. Secrets come from the private directory,
never from the repository, and the MCP config holding them is deleted after the run.
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

CLAUDE_CODE_VERSION = "2.1.332"
PRIVATE_DIR = Path(os.environ.get("TDB_PRIVATE_DIR", "~/.config/thediagrambenchmark")).expanduser()
CACHE_DIR = Path(os.environ.get("TDB_CACHE_DIR", "~/.cache/thediagrambenchmark")).expanduser()


def claude_binary():
    """Claude Code at the pinned version, installed from npm on first use."""
    prefix = CACHE_DIR / f"claude-code-{CLAUDE_CODE_VERSION}"
    binary = prefix / "node_modules" / ".bin" / "claude"
    if not binary.exists():
        prefix.mkdir(parents=True, exist_ok=True)
        subprocess.run(["npm", "install", "--prefix", str(prefix), "--no-fund", "--no-audit",
                        "--ignore-scripts", f"@anthropic-ai/claude-code@{CLAUDE_CODE_VERSION}"], check=True)
        # Only Claude Code's own install step runs, explicitly: it links the native binary.
        subprocess.run(["node", str(prefix / "node_modules/@anthropic-ai/claude-code/install.cjs")],
                       cwd=prefix, check=True)
    return binary


def private_env():
    """Secrets from <private dir>/env (KEY=value lines)."""
    values, path = {}, PRIVATE_DIR / "env"
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def mcp_headers(tool_id, tool):
    if tool["auth"] == "none":
        return {}
    from harness import oauth
    return {"Authorization": f"Bearer {oauth.access_token(tool_id, tool['mcp_url'])}"}


def api_key(benchmark):
    """Each benchmark has its own key, ANTHROPIC_API_KEY_<BENCHMARK>, so its usage shows
    apart in the Console. Taken from the environment (a CI secret) or the private env file."""
    name = "ANTHROPIC_API_KEY_" + benchmark.upper().replace("-", "_")
    key = os.environ.get(name) or private_env().get(name)
    if not key:
        raise SystemExit(f"No {name} in the environment or in {PRIVATE_DIR / 'env'}")
    return key


def run_session(benchmark, tool_id, tool, prompt, model, out_dir, max_turns=60, timeout_s=1200):
    out_dir.mkdir(parents=True, exist_ok=True)
    key = api_key(benchmark)
    scratch = Path(tempfile.mkdtemp(prefix="tdb-"))
    try:
        config_dir, work_dir = scratch / "config", scratch / "work"
        config_dir.mkdir()
        work_dir.mkdir()
        server = {"type": "http", "url": tool["mcp_url"]}
        headers = mcp_headers(tool_id, tool)
        if headers:
            server["headers"] = headers
        mcp_config = scratch / "mcp.json"
        mcp_config.write_text(json.dumps({"mcpServers": {tool_id: server}}))
        mcp_config.chmod(0o600)
        command = [
            str(claude_binary()), "--bare", "-p", prompt,
            "--model", model,
            "--output-format", "stream-json", "--verbose",
            "--tools", "",
            "--strict-mcp-config", "--mcp-config", str(mcp_config),
            "--allowedTools", f"mcp__{tool_id}",
            "--no-session-persistence",
            "--max-turns", str(max_turns),
        ]
        env = {
            "PATH": os.environ["PATH"], "HOME": str(scratch), "TMPDIR": str(scratch),
            "LANG": "en_US.UTF-8", "TERM": "dumb",
            "CLAUDE_CONFIG_DIR": str(config_dir),
            "ANTHROPIC_API_KEY": key,
            "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }
        started = time.time()
        with open(out_dir / "transcript.jsonl", "w") as stdout, open(out_dir / "stderr.txt", "w") as stderr:
            try:
                proc = subprocess.run(command, cwd=work_dir, env=env, stdout=stdout, stderr=stderr,
                                      timeout=timeout_s)
                exit_code = proc.returncode
            except subprocess.TimeoutExpired:
                exit_code = "timeout"
        return {
            "benchmark": benchmark, "tool": tool_id, "mcp_url": tool["mcp_url"], "model": model,
            "claude_code_version": CLAUDE_CODE_VERSION, "exit_code": exit_code,
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
            "wall_time_s": round(time.time() - started, 1),
            "command": [c if c != prompt else "<task prompt>" for c in command[1:]],
        }
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
