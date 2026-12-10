"""One conversation run by pi (pinned), the same harness for every model, recorded as Claude Code's
stream-json so the rest of the harness reads it unchanged. Spike B: pi for all models, against
spike A's vendor tools (Claude Code, Codex CLI, Gemini CLI).

The same conditions for every model: pi's own config folder per run (nothing from the user's), no
built-in tools (no shell, files or web), no skills or context files, the product's MCP server only,
its tools reached through tool search (`exposure: "deferred"`, as Claude Code does) rather than
code-mode scripts, medium thinking. Pi shows a server's instructions as one line; Claude Code shows
them whole, and products rely on them, so they are appended to pi's system prompt in full (read
from the server at the start of the run).

One pi process per conversation (`pi --mode rpc`): each message is sent once the previous turn has
settled, so the server stays connected and tools found earlier stay declared. Each assistant message carries its own usage and cost.
Figma and tldraw use pi's own sign-in, kept in the private agents/pi folder (to be done).
"""

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from harness.claude import CACHE_DIR, PRIVATE_DIR, mcp_headers, private_env

VERSION = "1.8.0"
EFFORT = "medium"
PROVIDER = {"claude": "anthropic", "gpt": "openai", "gemini": "google-vertex"}
OWN_SIGN_IN = ("figma", "tldraw")
_INSTRUCTIONS = {}


def binary():
    path = CACHE_DIR / f"pi-{VERSION}" / "node_modules" / ".bin" / "pi"
    if not path.exists():
        prefix = CACHE_DIR / f"pi-{VERSION}"
        prefix.mkdir(parents=True, exist_ok=True)
        subprocess.run(["npm", "install", "--prefix", str(prefix), "--no-save",
                        f"@earendil-works/pi-coding-agent@{VERSION}"], check=True)
    return path


def model_ref(model):
    return f"{PROVIDER[model.split('-')[0]]}/{model}"


def instructions(product_id, product):
    """The server's own instructions to agents, read once per process."""
    if product_id not in _INSTRUCTIONS:
        from harness import servers
        _INSTRUCTIONS[product_id] = (servers.profile(product_id, product).get("instructions") or "").strip()
    return _INSTRUCTIONS[product_id]


def _blocks(content):
    out = []
    for c in content or []:
        if c.get("type") == "text":
            out.append({"type": "text", "text": c.get("text", "")})
        elif c.get("type") == "image":
            out.append({"type": "image", "source": {"type": "base64", "media_type": c.get("mimeType"), "data": c.get("data")}})
    return out


def run_session(benchmark, product_id, product, prompts, model, out_dir, after_turn=None, timeout_s=1200, on_event=None,
                max_turns=None):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    keys = private_env()
    agent_dir = Path(tempfile.mkdtemp(prefix="tdb-pi-"))
    work = Path(tempfile.mkdtemp(prefix="tdb-pi-work-"))
    sessions = agent_dir / "sessions"
    started = time.time()
    turn_ends, cost, usage = [], 0.0, {"input": 0, "cacheRead": 0, "cacheWrite": 0, "output": 0, "reasoning": 0}
    before = dict(usage)  # the conversation's tokens at the end of the turn before
    try:
        own = product["auth"] == "claude_code" or product_id in OWN_SIGN_IN
        server = {"url": product["mcp_url"], "exposure": "deferred"}
        if not own and product["auth"] != "none":
            server["headers"] = mcp_headers(product_id, product)
        (agent_dir / "mcp.json").write_text(json.dumps({"autoEnableCodemode": False, "mcpServers": {product_id: server}}))
        if own:  # pi's own sign-in to Figma or tldraw, if it was done
            for f in (PRIVATE_DIR / "agents" / "pi").glob("*.json") if (PRIVATE_DIR / "agents" / "pi").exists() else []:
                if f.name != "mcp.json":
                    shutil.copy2(f, agent_dir / f.name)
        text = instructions(product_id, product)
        appended = agent_dir / "server-instructions.md"
        appended.write_text(f"# Instructions from the {product_id} MCP server\n\n{text}\n" if text else "")
        env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "LANG": "en_US.UTF-8",
               "PI_CODING_AGENT_DIR": str(agent_dir), "PI_SKIP_VERSION_CHECK": "1", "TMPDIR": str(agent_dir),
               "ANTHROPIC_API_KEY": keys.get("ANTHROPIC_API_KEY_DIAGRAM_AGENT", ""),
               "OPENAI_API_KEY": keys.get("OPENAI_API_KEY_DIAGRAM_AGENT", ""),
               "GOOGLE_CLOUD_PROJECT": keys.get("GOOGLE_CLOUD_PROJECT", ""), "GOOGLE_CLOUD_LOCATION": "global"}
        with open(out_dir / "transcript.jsonl", "w") as transcript, open(out_dir / "stderr.txt", "w") as stderr:
            def emit(obj):
                transcript.write(json.dumps(obj) + "\n")
                transcript.flush()
                if on_event:
                    try:
                        on_event(obj)
                    except Exception as error:
                        stderr.write(f"on_event: {error!r}\n")
            emit({"type": "system", "subtype": "init", "model": model, "agent": f"pi {VERSION}",
                  "mcp_servers": [{"name": product_id, "status": "unknown"}]})
            command = [str(binary()), "--mode", "rpc", "--model", model_ref(model), "--thinking", EFFORT,
                       "--tools", "tool_search", "--no-skills", "--no-context-files", "--session-dir", str(sessions)]
            if text:
                command += ["--append-system-prompt", str(appended)]
            # one process for the whole conversation, as Claude Code: the server stays connected and
            # the tools found in one turn stay declared for the next
            proc = subprocess.Popen(command, cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=stderr, text=True, start_new_session=True)
            deadline = started + timeout_s
            for n, prompt in enumerate(prompts, start=1):
                emit({"type": "user", "message": {"role": "user", "content": prompt}})
                proc.stdin.write(json.dumps({"id": f"turn-{n}", "type": "prompt", "message": prompt}) + "\n")
                proc.stdin.flush()
                turn_start, final, ok, settled = time.time(), "", False, False
                for line in proc.stdout:
                    if time.time() > deadline:
                        os.killpg(proc.pid, 9)
                        stderr.write("timeout\n")
                        break
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("type") == "response" and not ev.get("success"):
                        stderr.write(line)
                        break
                    if ev.get("type") == "agent_settled":
                        settled = True
                        break
                    if ev.get("type") != "message_end":
                        continue
                    msg = ev.get("message") or {}
                    if msg.get("role") == "assistant":
                        u = msg.get("usage") or {}
                        for k in usage:
                            usage[k] += u.get(k, 0) or 0
                        cost += ((u.get("cost") or {}).get("total") or 0)
                        texts = [c.get("text", "") for c in msg.get("content") or [] if c.get("type") == "text"]
                        if any(t.strip() for t in texts):
                            final = "".join(texts)
                            emit({"type": "assistant", "message": {"role": "assistant", "model": model,
                                                                   "content": [{"type": "text", "text": final}]}})
                        for c in msg.get("content") or []:
                            if c.get("type") == "toolCall":
                                emit({"type": "assistant", "message": {"role": "assistant", "model": model, "content": [
                                    {"type": "tool_use", "id": c.get("id"), "name": c.get("name"), "input": c.get("arguments") or {}}]}})
                        if msg.get("stopReason") == "stop":
                            ok = True
                        elif msg.get("stopReason") in ("error", "aborted", "length"):
                            ok = False
                            stderr.write(f"assistant stop: {msg.get('stopReason')} {msg.get('errorMessage', '')}\n")
                    elif msg.get("role") == "toolResult":
                        emit({"type": "user", "message": {"role": "user", "content": [
                            {"type": "tool_result", "tool_use_id": msg.get("toolCallId"), "content": _blocks(msg.get("content")),
                             "is_error": bool(msg.get("isError"))}]}})
                ok = ok and settled
                emit({"type": "result", "subtype": "success" if ok else "error", "is_error": not ok, "result": final,
                      "total_cost_usd": round(cost, 6), "duration_ms": int((time.time() - turn_start) * 1000), "num_turns": 1,
                      # cost: the conversation's so far (as Claude Code's); tokens: this turn's own
                      "usage": {"input_tokens": usage["input"] - before["input"],
                                "cache_read_input_tokens": usage["cacheRead"] - before["cacheRead"],
                                "cache_creation_input_tokens": usage["cacheWrite"] - before["cacheWrite"],
                                "output_tokens": usage["output"] - before["output"],
                                "reasoning_output_tokens": usage["reasoning"] - before["reasoning"]}})
                before = dict(usage)
                turn_ends.append(round(time.time() - started, 1))
                if after_turn:
                    after_turn(n)
                if not settled:
                    break
            try:
                proc.stdin.close()
                proc.wait(timeout=30)
            except Exception:
                os.killpg(proc.pid, 9)
        return {"benchmark": benchmark, "product": product_id, "mcp_url": product["mcp_url"], "model": model,
                "agent": "pi", "agent_version": VERSION, "effort": EFFORT, "claude_code_version": None, "exit_code": 0,
                "server_instructions_appended": bool(text),
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
                "wall_time_s": round(time.time() - started, 1), "turns_completed": len(turn_ends),
                "turn_ended_at_s": turn_ends, "command": command[1:]}
    finally:
        shutil.rmtree(agent_dir, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
