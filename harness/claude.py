"""Run one agent session: pinned Claude Code, headless, isolated, one MCP server.

Every session gets the same setup: a fresh config directory, an empty working
directory, no built-in tools but tool search (MCP tools load on demand, as users get them),
no personal settings, instructions or hooks (a fresh HOME and config directory), and
only the MCP server of the product under test. Secrets come from the private directory,
never from the repository, and the MCP config holding them is deleted after the run.
"""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

CLAUDE_CODE_VERSION = "2.1.332"
EFFORT = "medium"  # the protocol: every model at medium effort, set explicitly (not the tool's default)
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


def mcp_token(product_id, product):
    """The test account's credential for a product's MCP server: an OAuth token kept by the
    harness, or a token the product issues (in the private env file, under product["token_env"])."""
    if product["auth"] == "token":
        token = os.environ.get(product["token_env"]) or private_env().get(product["token_env"])
        if not token:
            raise SystemExit(f"No {product['token_env']} in the environment or in {PRIVATE_DIR / 'env'}")
        return token
    from harness import oauth
    return oauth.access_token(product_id, product["mcp_url"])


def mcp_headers(product_id, product):
    if product["auth"] == "none":
        return {}
    return {"Authorization": f"Bearer {mcp_token(product_id, product)}"}


def api_key(benchmark):
    """Each benchmark has its own key, ANTHROPIC_API_KEY_<BENCHMARK>, so its usage shows
    apart in the Console. Taken from the environment (a CI secret) or the private env file."""
    name = "ANTHROPIC_API_KEY_" + benchmark.upper().replace("-", "_")
    key = os.environ.get(name) or private_env().get(name)
    if not key:
        raise SystemExit(f"No {name} in the environment or in {PRIVATE_DIR / 'env'}")
    return key


def keep_saved_replies(config_dir, out_dir):
    """Replies too big for the client are saved to files it points the agent to, and it
    deletes them when the session ends: copy them at each turn's end, so the diagram can
    be read from them later (transcript.tool_calls)."""
    for path in list(config_dir.glob("projects/**/tool-results/*")):
        (out_dir / "tool-results").mkdir(exist_ok=True)
        shutil.copy2(path, out_dir / "tool-results" / path.name)


def run_session(benchmark, product_id, product, prompts, model, out_dir, after_turn=None, max_turns=60, timeout_s=1200,
                on_event=None):
    """One conversation: each prompt is a user message, sent when the agent has finished the
    previous one. after_turn(n) runs between messages, e.g. to save the diagram as it stood."""
    out_dir.mkdir(parents=True, exist_ok=True)
    key = api_key(benchmark)
    scratch = Path(tempfile.mkdtemp(prefix="tdb-"))
    try:
        config_dir, work_dir = scratch / "config", scratch / "work"
        config_dir.mkdir()
        work_dir.mkdir()
        server = {"type": "http", "url": product["mcp_url"]}
        # the product's official Claude Code plugin, if it has one: its server's headers, and its
        # bundled skills (loaded as a plugin, without its own server entry: signed in here)
        from harness import setups
        setup = setups.setup_for(product, "claude-code")
        plugin_dir = setups.fetch(setup) if setup else None
        headers = {**((setup or {}).get("headers") or {}), **mcp_headers(product_id, product)}
        if headers:
            server["headers"] = headers
        # Skill: how Claude Code loads skills, a plugin's and its own built-in ones, as its users have it
        skill_tools = ["Skill"]
        mcp_config = scratch / "mcp.json"
        mcp_config.write_text(json.dumps({"mcpServers": {product_id: server}}))
        mcp_config.chmod(0o600)
        command = [
            # not --bare: it sets CLAUDE_CODE_SIMPLE, which takes tool search away; the fresh
            # HOME, config and working directories below keep the session isolated instead
            str(claude_binary()), "-p",
            "--model", model, "--effort", EFFORT,
            "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            # no built-in tools but ToolSearch: with it, MCP tools load on demand, as Claude
            # Code users get them by default (tool search); without it, they'd load upfront
            "--tools", ",".join(["ToolSearch"] + skill_tools),
            "--strict-mcp-config", "--mcp-config", str(mcp_config),
            "--allowedTools", f"mcp__{product_id}", "ToolSearch", *skill_tools,
            *(["--plugin-dir", str(plugin_dir)] if plugin_dir else []),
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
        turn_ends = []
        with open(out_dir / "transcript.jsonl", "w") as transcript, open(out_dir / "stderr.txt", "w") as stderr:
            proc = subprocess.Popen(command, cwd=work_dir, env=env, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=stderr, text=True)
            watchdog = threading.Timer(timeout_s, proc.kill)
            watchdog.daemon = True  # never keeps the harness alive on its own
            watchdog.start()

            def send(text):
                message = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}
                proc.stdin.write(json.dumps(message) + "\n")
                proc.stdin.flush()

            try:
                send(prompts[0])
                for line in proc.stdout:
                    transcript.write(line)
                    transcript.flush()
                    event = json.loads(line)
                    if on_event:  # e.g. tldraw: open each board the agent creates, as a user would
                        try:
                            on_event(event)
                        except Exception as error:
                            stderr.write(f"on_event: {error!r}\n")
                    if event.get("type") != "result":
                        continue
                    turn_ends.append(round(time.time() - started, 1))
                    keep_saved_replies(config_dir, out_dir)
                    if after_turn:
                        after_turn(len(turn_ends))
                    if len(turn_ends) < len(prompts):
                        send(prompts[len(turn_ends)])
                    else:
                        proc.stdin.close()
            finally:
                if proc.poll() is None and not proc.stdin.closed and len(turn_ends) < len(prompts):
                    proc.kill()  # the harness failed between turns: don't leave the client waiting
            proc.wait()
            timed_out = not watchdog.is_alive() and proc.returncode != 0
            watchdog.cancel()
            exit_code = "timeout" if timed_out else proc.returncode
        return {
            "benchmark": benchmark, "product": product_id, "mcp_url": product["mcp_url"], "model": model,
            "claude_code_version": CLAUDE_CODE_VERSION, "effort": EFFORT, "exit_code": exit_code,
            "setup": setups.summary(product_id, product, "claude-code"),
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
            "wall_time_s": round(time.time() - started, 1), "turns_completed": len(turn_ends),
            "turn_ended_at_s": turn_ends,
            "command": command[1:],
        }
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
