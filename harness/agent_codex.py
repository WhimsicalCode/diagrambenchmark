"""One conversation run by Codex CLI (pinned), recorded as Claude Code's stream-json, so the rest of
the harness (read-back, scoring, pictures, the site) reads it unchanged.

Modelled on Whimsical's MCP eval adapter (remoter/evals/codex/claude): Codex as a user runs it
(code mode, as its model catalog sets for GPT models), in a home of its own for each run, signed
in with the benchmark's OpenAI key, a read-only sandbox in an empty folder, no shell, browser,
computer use, apps, plugins, image generation or web search; the product's MCP server only;
medium reasoning. Each message is one headless run (`codex exec --json`); the change turn resumes
the same thread (`codex exec resume <id>`).

The transcript comes from the thread's rollout file, which has every call in order (code mode's
`exec` scripts and the MCP calls they make); each MCP call's whole result comes from --json, which
the rollout cuts short. Codex reports tokens, not cost: cost is priced from PRICES.

Products signed in through the harness get its token in an environment variable the server
config names (bearer_token_env_var). Figma uses Codex's own sign-in, kept as a file in
the private agents/codex home: copied into the run's home, and copied back afterwards when Codex
refreshed it.
"""

import glob
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from harness.claude import CACHE_DIR, PRIVATE_DIR, mcp_token, private_env

VERSION = "0.172.0"
EFFORT = "medium"
# (input, cached input, output) USD per 1M tokens, developers.openai.com/api/docs/pricing, read 2026-12-07.
PRICES = {"gpt-6.2-sol": (2.00, 0.10, 10.00), "gpt-6.2-astra": (8.00, 0.40, 40.00)}
OFF = ["shell_tool", "browser_use", "computer_use", "apps", "plugins", "image_generation"]
OWN_SIGN_IN = ("figma",)
TOKEN_VAR = "TDB_MCP_TOKEN"


def binary():
    path = CACHE_DIR / f"codex-{VERSION}" / "node_modules" / ".bin" / "codex"
    if not path.exists():
        prefix = CACHE_DIR / f"codex-{VERSION}"
        prefix.mkdir(parents=True, exist_ok=True)
        subprocess.run(["npm", "install", "--prefix", str(prefix), "--no-save", f"@openai/codex@{VERSION}"], check=True)
    return path


def _config(product_id, product, model):
    own = product["auth"] == "claude_code" or product_id in OWN_SIGN_IN
    lines = [f'model = "{model}"', f'model_reasoning_effort = "{EFFORT}"', 'approval_policy = "never"',
             'sandbox_mode = "read-only"', 'web_search = "disabled"', 'mcp_oauth_credentials_store = "file"',
             "", "[features]", *[f"{f} = false" for f in OFF], "",
             f"[mcp_servers.{product_id}]", f'url = "{product["mcp_url"]}"',
             'default_tools_approval_mode = "approve"', "tool_timeout_sec = 120"]
    # the product's official Codex plugin, if it has one: its server's headers (its skills would
    # need Codex's shell to be read, which the benchmark turns off)
    from harness import setups
    extra = (setups.setup_for(product, "codex-cli") or {}).get("headers") or {}
    if extra:
        lines.append("http_headers = { " + ", ".join(f"{json.dumps(k)} = {json.dumps(v)}" for k, v in extra.items()) + " }")
    if product["auth"] not in ("none",) and not own:
        lines.append(f'bearer_token_env_var = "{TOKEN_VAR}"')
    return "\n".join(lines) + "\n"


def _output_text(output):
    if isinstance(output, str):
        return output
    return "".join(o.get("text", "") for o in output or [] if isinstance(o, dict))


def _blocks(result):
    blocks = []
    for c in (result or {}).get("content") or []:
        if c.get("type") == "image":
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": c.get("mimeType") or c.get("mime_type"),
                                                       "data": c.get("data")}})
        elif c.get("type") == "text":
            blocks.append({"type": "text", "text": c.get("text", "")})
    return blocks


class Rollout:
    """Reads the thread's rollout file as it grows, turning it into Claude Code events. An MCP call
    there is written with the --json event of the same tool and arguments (its whole result)."""

    def __init__(self, home, product_id, emit):
        self.home, self.product_id, self.emit = home, product_id, emit
        self.path, self.pos, self.skipped, self.json_calls = None, 0, set(), []
        self.last_text = ""

    def drain(self, thread_id, final=False):
        if not thread_id:
            return
        if not self.path:
            found = glob.glob(f"{self.home}/sessions/*/*/*/rollout-*{thread_id}.jsonl")
            if not found:
                return
            self.path = found[0]
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            for raw in f:
                if not raw.endswith(b"\n"):
                    break
                try:
                    rec = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    rec = {}
                p = rec.get("payload") or {}
                item = (p.get("item") or {}) if p.get("type") == "item_completed" else {}
                match = None
                if rec.get("type") == "event_msg" and item.get("type") == "McpToolCall":
                    match = next((c for c in self.json_calls if c.get("tool") == item.get("tool")
                                  and (c.get("arguments") or {}) == (item.get("arguments") or {})), None)
                    if match is None and not final:
                        break
                    if match is not None:
                        self.json_calls.remove(match)
                self.pos += len(raw)
                if rec.get("type") == "event_msg" and p.get("type") == "item_completed":
                    if item.get("type") == "McpToolCall":
                        self.mcp_call(match or item)
                    elif item.get("type") == "AgentMessage":
                        text = "".join(c.get("text", "") for c in item.get("content") or [])
                        if text:
                            self.last_text = text
                            self.emit({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}})
                elif rec.get("type") != "response_item":
                    continue
                elif p.get("type") == "function_call" and str(p.get("namespace", "")).startswith("mcp__"):
                    self.skipped.add(p.get("call_id"))
                elif p.get("type") in ("custom_tool_call", "function_call"):
                    args = p.get("input") if p["type"] == "custom_tool_call" else p.get("arguments")
                    if p["type"] == "function_call":
                        try:
                            args = json.loads(args or "{}")
                        except ValueError:
                            pass
                    self.emit({"type": "assistant", "message": {"role": "assistant", "content": [
                        {"type": "tool_use", "id": p.get("call_id"), "name": p.get("name"),
                         "input": {"code": args} if p["type"] == "custom_tool_call" else args}]}})
                elif p.get("type") in ("custom_tool_call_output", "function_call_output"):
                    if p.get("call_id") in self.skipped:
                        continue
                    text = _output_text(p.get("output"))
                    self.result(p.get("call_id"), text, text.startswith("Script failed"))
                elif str(p.get("type", "")).endswith("_call"):
                    self.emit({"type": "assistant", "message": {"role": "assistant", "content": [
                        {"type": "tool_use", "id": p.get("id") or p.get("call_id"), "name": p["type"], "input": p}]}})
                    self.result(p.get("id") or p.get("call_id"), json.dumps(p)[:4000], False)

    def mcp_call(self, item):
        name = f"mcp__{item.get('server', self.product_id)}__{item.get('tool')}"
        self.emit({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": item["id"], "name": name, "input": item.get("arguments") or {}}]}})
        result, err = item.get("result") or {}, item.get("error")
        blocks = _blocks(result)
        is_error = bool(err) or item.get("status") == "failed" or bool(result.get("isError") or result.get("is_error"))
        if err and not blocks:
            blocks = [{"type": "text", "text": err.get("message", str(err)) if isinstance(err, dict) else str(err)}]
        self.result(item["id"], blocks, is_error)

    def result(self, call_id, content, is_error):
        self.emit({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call_id, "content": content, "is_error": is_error}]}})


def run_session(benchmark, product_id, product, prompts, model, out_dir, after_turn=None, timeout_s=1200, on_event=None,
                max_turns=None):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    key = private_env().get("OPENAI_API_KEY_DIAGRAM_AGENT")
    if not key:
        raise SystemExit("OPENAI_API_KEY_DIAGRAM_AGENT isn't set: uv run -m harness.login key OPENAI_API_KEY_DIAGRAM_AGENT")
    home = Path(tempfile.mkdtemp(prefix="tdb-codex-"))
    work = Path(tempfile.mkdtemp(prefix="tdb-codex-work-"))
    own_credentials = PRIVATE_DIR / "agents" / "codex" / ".credentials.json"
    started = time.time()
    turn_ends, usage, thread_id = [], {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0,
                                       "reasoning_output_tokens": 0}, None
    thread_total = dict.fromkeys(usage, 0)  # Codex's running total for the thread
    cost_total = 0.0
    try:
        (home / "config.toml").write_text(_config(product_id, product, model))
        if own_credentials.exists():
            shutil.copy2(own_credentials, home / ".credentials.json")
        env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "LANG": "en_US.UTF-8", "CODEX_HOME": str(home),
               "TMPDIR": str(home)}
        if product["auth"] != "none" and not (product["auth"] == "claude_code" or product_id in OWN_SIGN_IN):
            env[TOKEN_VAR] = mcp_token(product_id, product)
        subprocess.run([str(binary()), "login", "--with-api-key"], input=key, text=True, env=env,
                       capture_output=True, check=True)
        with open(out_dir / "transcript.jsonl", "w") as transcript, open(out_dir / "stderr.txt", "w") as stderr:
            def emit(obj):
                transcript.write(json.dumps(obj) + "\n")
                transcript.flush()
                if on_event:
                    try:
                        on_event(obj)
                    except Exception as error:
                        stderr.write(f"on_event: {error!r}\n")
            rollout = Rollout(home, product_id, emit)
            emit({"type": "system", "subtype": "init", "model": model, "agent": f"codex-cli {VERSION}",
                  "mcp_servers": [{"name": product_id, "status": "unknown"}]})
            for n, prompt in enumerate(prompts, start=1):
                head = [str(binary()), "exec"] + (["resume", thread_id] if n > 1 and thread_id else []) + \
                       ["--json", "--skip-git-repo-check"]
                command = head + [prompt]
                emit({"type": "user", "message": {"role": "user", "content": prompt}})
                turn_start, turn_ok, turn_usage = time.time(), False, False
                usage = dict.fromkeys(usage, 0)
                proc = subprocess.Popen(command, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=stderr, text=True, start_new_session=True)
                deadline = started + timeout_s
                for line in proc.stdout:
                    if time.time() > deadline:
                        os.killpg(proc.pid, 9)
                        stderr.write("timeout\n")
                        break
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    t, item = ev.get("type"), ev.get("item") or {}
                    if t == "thread.started":
                        if ev.get("thread_id") != thread_id:  # a new thread (the resume failed): its own total
                            thread_total = dict.fromkeys(usage, 0)
                        thread_id = ev.get("thread_id")
                    elif t == "item.completed" and item.get("type") == "mcp_tool_call":
                        rollout.json_calls.append(item)
                    elif t == "turn.completed":
                        # the thread's running total (a resumed thread counts its earlier turns too):
                        # this turn's is what it adds to the total at the end of the turn before
                        turn_ok, turn_usage = True, True
                        for k in usage:
                            total = (ev.get("usage") or {}).get(k, 0) or 0
                            usage[k], thread_total[k] = total - thread_total[k], total
                    elif t in ("turn.failed", "error"):
                        stderr.write(line)
                    rollout.drain(thread_id)
                proc.wait()
                rollout.drain(thread_id, final=True)
                price = PRICES.get(model)
                if price:  # the conversation's cost so far (as Claude Code's), from this turn's tokens added on
                    cost_total += ((usage["input_tokens"] - usage["cached_input_tokens"]) * price[0]
                                   + usage["cached_input_tokens"] * price[1] + usage["output_tokens"] * price[2]) / 1e6
                cost = round(cost_total, 6) if price else None
                ok = proc.returncode == 0 and turn_ok
                emit({"type": "result", "subtype": "success" if ok else "error", "is_error": not ok,
                      "result": rollout.last_text, "total_cost_usd": cost,
                      "duration_ms": int((time.time() - turn_start) * 1000), "num_turns": 1,
                      "usage": {"input_tokens": usage["input_tokens"] - usage["cached_input_tokens"],
                                "cache_read_input_tokens": usage["cached_input_tokens"],
                                "output_tokens": usage["output_tokens"],
                                "reasoning_output_tokens": usage["reasoning_output_tokens"]} if turn_usage else None})
                if rollout.json_calls:
                    stderr.write(f"{len(rollout.json_calls)} MCP calls from --json aren't in the rollout\n")
                turn_ends.append(round(time.time() - started, 1))
                if after_turn:
                    after_turn(n)
        if own_credentials.exists() and (home / ".credentials.json").exists() and \
                (home / ".credentials.json").read_bytes() != own_credentials.read_bytes():
            shutil.copy2(home / ".credentials.json", own_credentials)  # Codex refreshed the sign-in: keep it
        return {"benchmark": benchmark, "product": product_id, "mcp_url": product["mcp_url"], "model": model,
                "agent": "codex-cli", "agent_version": VERSION, "effort": EFFORT, "claude_code_version": None,
                "exit_code": 0, "thread_id": thread_id,
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
                "wall_time_s": round(time.time() - started, 1), "turns_completed": len(turn_ends),
                "turn_ended_at_s": turn_ends, "command": head[1:],
                "setup": __import__("harness.setups", fromlist=["summary"]).summary(product_id, product, "codex-cli")}
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
