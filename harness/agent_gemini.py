"""One conversation run by Gemini CLI (pinned), recorded as Claude Code's stream-json, so the rest
of the harness (read-back, scoring, pictures, the site) reads it unchanged.

Modelled on Whimsical's MCP eval adapter (remoter/evals/gemini/claude): Gemini CLI in a home of its
own for each run, its shell, file and web tools denied, the product's MCP server only, Vertex AI on
the private Google Cloud project, medium thinking. Each message is one headless run (`gemini -p`);
the change turn resumes the same session (`--resume latest`). The transcript is rebuilt from the
session file the CLI records, which has every tool call's whole result (its stream-json output
gives display text only).

Products signed in through the harness get its token as a bearer header (tldraw too, since
2026-12-09: the harness names itself by a client ID metadata document). Figma, whose OAuth can't
be shared across tools, uses Gemini CLI's own sign-in, kept in the private agents/gemini home:
Gemini CLI 0.72.0 can't complete it (2026-12-09), so those sessions start without the server and
the run records why.
"""

import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from harness.claude import CACHE_DIR, PRIVATE_DIR, mcp_headers, private_env

VERSION = "0.72.0"
EFFORT = "MEDIUM"
# (input, cached input, output and thinking) USD per 1M tokens, Vertex AI global endpoint, read
# 2026-12-07 (cloud.google.com/vertex-ai/generative-ai/pricing).
PRICES = {"gemini-4-neon": (3.00, 0.15, 15.00), "gemini-4-hydrogen": (1.50, 0.075, 7.50)}
# The CLI's own tools that would read or change this machine or reach the web; a subagent's calls
# would go to a session the transcript doesn't have.
EXCLUDED_TOOLS = ["run_shell_command", "write_file", "replace", "read_file", "read_many_files", "glob",
                  "list_directory", "grep_search", "web_fetch", "google_web_search", "invoke_agent", "save_memory"]
OWN_SIGN_IN = ("figma",)


def binary():
    path = CACHE_DIR / f"gemini-cli-{VERSION}" / "node_modules" / ".bin" / "gemini"
    if not path.exists():
        prefix = CACHE_DIR / f"gemini-cli-{VERSION}"
        prefix.mkdir(parents=True, exist_ok=True)
        subprocess.run(["npm", "install", "--prefix", str(prefix), "--no-save", f"@google/gemini-cli@{VERSION}"], check=True)
    return path


def _server(product_id, product):
    from harness import setups
    setup = setups.setup_for(product, "gemini-cli") or {}
    if setup.get("server"):  # the extension runs a server of its own (draw.io's local one)
        own = setup["server"]
        return {"command": own["command"], "args": own.get("args", []), "env": own.get("env", {}), "trust": True,
                "timeout": 120000}
    extra = setup.get("headers") or {}  # the official extension's headers
    if product["auth"] == "claude_code" or product_id in OWN_SIGN_IN:
        server = {"httpUrl": product["mcp_url"], "oauth": {"enabled": True}, "trust": True, "timeout": 120000}
        if extra:
            server["headers"] = extra
        return server
    server = {"httpUrl": product["mcp_url"], "trust": True, "timeout": 120000}
    headers = {**extra, **mcp_headers(product_id, product)}
    if headers:
        server["headers"] = headers
    return server


def _install_extension(product_id, product, home):
    """The product's official Gemini CLI extension, if it has one, installed in the run's home:
    its skills and context, without its own server entry (the settings carry it, signed in)."""
    from harness import setups
    setup = setups.setup_for(product, "gemini-cli")
    if not setup:
        return
    folder = setups.fetch(setup)
    manifest = json.loads((folder / "gemini-extension.json").read_text())
    manifest.pop("mcpServers", None)
    target = home / ".gemini" / "extensions" / manifest.get("name", product_id)
    keep = [p for p in ("skills", manifest.get("contextFileName") or "GEMINI.md") if (folder / p).exists()]
    target.mkdir(parents=True)
    for name in keep:
        src = folder / name
        shutil.copytree(src, target / name) if src.is_dir() else shutil.copy2(src, target / name)
    (target / "gemini-extension.json").write_text(json.dumps(manifest))


def _kill(proc, stderr):
    stderr.write("timeout\n")
    os.killpg(proc.pid, 9)


UNTRUSTED = re.compile(r"<untrusted_context[^>]*>\n?(.*?)\n?</untrusted_context>", re.S)
MEDIA_NOTE = re.compile(r"^\[Tool '[^']*' provided the following \w+ data with mime-type: [^\]]*\]\n?", re.M)


def _result_blocks(result):
    blocks, images = [], []
    for part in result or []:
        fr = part.get("functionResponse")
        if fr:
            response = fr.get("response") or {}
            text = response.get("output", response.get("error"))
            if text is not None:
                text = text if isinstance(text, str) else json.dumps(text)
                text = MEDIA_NOTE.sub("", UNTRUSTED.sub(lambda m: m.group(1), text)).strip()
                blocks.append({"type": "text", "text": text.replace("&lt;/untrusted_context&gt;", "</untrusted_context>")})
            images += [p for p in fr.get("parts") or [] if p.get("inlineData")]
        elif part.get("inlineData"):
            images.append(part)
        elif part.get("text"):
            blocks.append({"type": "text", "text": part["text"]})
    for p in images:
        data = p["inlineData"]
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": data.get("mimeType"), "data": data.get("data")}})
    return blocks


def _session_messages(home):
    """The session's messages in order, from the file the CLI records (its $patch updates applied)."""
    found = sorted(glob.glob(f"{home}/.gemini/tmp/*/chats/session-*.jsonl"))
    if not found:
        return []
    messages = {}

    def apply(patch):
        msg = messages.get(patch.get("id")) if isinstance(patch, dict) else None
        if msg is None:
            return
        if patch.get("content") is not None:
            msg["content"] = patch["content"]
        for tc_patch in patch.get("toolCalls") or []:
            for tc in msg.get("toolCalls") or []:
                if tc.get("id") == tc_patch.get("id") and "result" in tc_patch:
                    tc["result"] = tc_patch["result"]
    with open(found[-1], encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            if isinstance(rec.get("$patch"), dict):
                apply(rec["$patch"])
                for update in rec["$patch"].get("updates") or []:
                    apply(update)
            elif isinstance(rec.get("id"), str) and "type" in rec:
                messages[rec["id"]] = rec
    return list(messages.values())


def run_session(benchmark, product_id, product, prompts, model, out_dir, after_turn=None, timeout_s=1200, on_event=None,
                max_turns=None):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    project = private_env().get("GOOGLE_CLOUD_PROJECT")
    if not project:
        raise SystemExit("GOOGLE_CLOUD_PROJECT isn't set in the private env file")
    home = Path(tempfile.mkdtemp(prefix="tdb-gemini-"))
    work = Path(tempfile.mkdtemp(prefix="tdb-gemini-work-"))
    started = time.time()
    turn_ends, seen, cost, usage_total, statuses = [], set(), 0.0, {"input": 0, "cached": 0, "output": 0, "thoughts": 0}, []
    before = dict(usage_total)  # the conversation's tokens at the end of the turn before
    try:
        (home / ".gemini" / "policies").mkdir(parents=True)
        (home / "tmp").mkdir()
        # Figma: Gemini CLI's own sign-in, if it ever completed, from the private home
        own = PRIVATE_DIR / "agents" / "gemini" / ".gemini"
        for name in ("mcp-oauth-tokens.json", "mcp-oauth-tokens-v2.json"):
            if (own / name).exists():
                shutil.copy2(own / name, home / ".gemini" / name)
        settings = {
            "security": {"auth": {"selectedType": "vertex-ai"}},
            "general": {"enableAutoUpdate": False, "enableAutoUpdateNotification": False},
            "privacy": {"usageStatisticsEnabled": False},
            "experimental": {"enableAgents": False},
            "mcpServers": {product_id: _server(product_id, product)},
            "modelConfigs": {"customAliases": {model: {"extends": "chat-base", "modelConfig": {
                "model": model, "generateContentConfig": {"thinkingConfig": {"includeThoughts": True, "thinkingLevel": EFFORT}}}}}},
        }
        (home / ".gemini" / "settings.json").write_text(json.dumps(settings))
        _install_extension(product_id, product, home)
        (home / ".gemini" / "policies" / "benchmark.toml").write_text(
            f'[[rule]]\ntoolName = {json.dumps(EXCLUDED_TOOLS)}\ndecision = "deny"\npriority = 999\n')
        env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "LANG": "en_US.UTF-8",
               "GEMINI_CLI_HOME": str(home), "TMPDIR": str(home / "tmp"), "GEMINI_FORCE_FILE_STORAGE": "true",
               "GOOGLE_GENAI_USE_VERTEXAI": "true", "GOOGLE_CLOUD_PROJECT": project, "GOOGLE_CLOUD_LOCATION": "global"}
        with open(out_dir / "transcript.jsonl", "w") as transcript, open(out_dir / "stderr.txt", "w") as stderr:
            def emit(obj):
                transcript.write(json.dumps(obj) + "\n")
                transcript.flush()
                if on_event:
                    try:
                        on_event(obj)
                    except Exception as error:
                        stderr.write(f"on_event: {error!r}\n")
            for n, prompt in enumerate(prompts, start=1):
                command = [str(binary()), "-m", model, "-o", "stream-json", "--approval-mode", "yolo", "--skip-trust",
                           "--allowed-mcp-server-names", product_id, "-p", prompt]
                if n > 1:
                    command[1:1] = ["--resume", "latest"]
                if n == 1:
                    emit({"type": "system", "subtype": "init", "model": model, "agent": f"gemini-cli {VERSION}",
                          "mcp_servers": [{"name": product_id, "status": "unknown"}]})
                emit({"type": "user", "message": {"role": "user", "content": prompt}})
                turn_start = time.time()
                last_result, mcp_status = None, None
                proc = subprocess.Popen(command, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=stderr, text=True, start_new_session=True)
                # read the output as it comes: the tldraw tab must open a board while the agent works on
                # it, so each event goes to on_event now (wrapped as a tool result, the shape it watches);
                # the transcript itself is rebuilt from the session file after the turn
                timer = threading.Timer(max(60, timeout_s - (time.time() - started)), _kill, (proc, stderr))
                timer.start()
                out = []
                try:
                    for line in proc.stdout:
                        out.append(line)
                        if on_event and line.startswith("{"):
                            try:
                                on_event({"type": "user", "message": {"content": [
                                    {"type": "tool_result", "content": json.loads(line)}]}})
                            except Exception as error:  # noqa: BLE001
                                stderr.write(f"on_event: {error!r}\n")
                    proc.wait()
                finally:
                    timer.cancel()
                for line in out:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("type") == "result":
                        last_result = ev
                    if ev.get("type") == "init":
                        mcp_status = ev.get("mcp_servers") or ev.get("mcpServers")
                    if ev.get("type") == "error" or (ev.get("type") == "result" and ev.get("status") == "error"):
                        stderr.write(line + "\n")
                final = ""
                for msg in _session_messages(home):
                    if msg.get("id") in seen or msg.get("type") != "gemini":
                        seen.add(msg.get("id"))
                        continue
                    seen.add(msg["id"])
                    for k in usage_total:
                        usage_total[k] += (msg.get("tokens") or {}).get(k, 0) or 0
                    text = "".join(p.get("text", "") for p in (msg.get("content") or []) if isinstance(p, dict) and not p.get("thought")) \
                        if not isinstance(msg.get("content"), str) else msg["content"]
                    if text:
                        final = text
                        emit({"type": "assistant", "message": {"role": "assistant", "model": model,
                                                               "content": [{"type": "text", "text": text}]}})
                    for tc in msg.get("toolCalls") or []:
                        name = tc.get("name", "")
                        prefix = f"mcp_{product_id}_"
                        name = f"mcp__{product_id}__{name[len(prefix):]}" if name.startswith(prefix) else name
                        emit({"type": "assistant", "message": {"role": "assistant", "model": model, "content": [
                            {"type": "tool_use", "id": tc.get("id"), "name": name, "input": tc.get("args") or {}}]}})
                        blocks = _result_blocks(tc.get("result"))
                        if not blocks and tc.get("resultDisplay"):
                            blocks = [{"type": "text", "text": str(tc["resultDisplay"])}]
                        emit({"type": "user", "message": {"role": "user", "content": [
                            {"type": "tool_result", "tool_use_id": tc.get("id"), "content": blocks,
                             "is_error": tc.get("status") != "success"}]}})
                price = PRICES.get(model)
                if price:
                    cost = ((usage_total["input"] - usage_total["cached"]) * price[0] + usage_total["cached"] * price[1]
                            + (usage_total["output"] + usage_total["thoughts"]) * price[2]) / 1e6
                ok = proc.returncode == 0 and (last_result or {}).get("status") == "success"
                statuses.append(mcp_status)
                emit({"type": "result", "subtype": "success" if ok else "error", "is_error": not ok, "result": final,
                      "total_cost_usd": round(cost, 6) if price else None,
                      "duration_ms": int((time.time() - turn_start) * 1000),
                      "num_turns": sum(1 for _ in [1]),
                      # cost: the conversation's so far (as Claude Code's); tokens: this turn's own
                      "usage": {"input_tokens": (usage_total["input"] - usage_total["cached"]) - (before["input"] - before["cached"]),
                                "cache_read_input_tokens": usage_total["cached"] - before["cached"],
                                "output_tokens": usage_total["output"] + usage_total["thoughts"] - before["output"] - before["thoughts"],
                                "reasoning_output_tokens": usage_total["thoughts"] - before["thoughts"]}})
                before = dict(usage_total)
                turn_ends.append(round(time.time() - started, 1))
                if after_turn:
                    after_turn(n)
        return {"benchmark": benchmark, "product": product_id, "mcp_url": product["mcp_url"], "model": model,
                "agent": "gemini-cli", "agent_version": VERSION, "effort": EFFORT.lower(),
                "claude_code_version": None, "exit_code": 0,
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
                "wall_time_s": round(time.time() - started, 1), "turns_completed": len(turn_ends),
                "turn_ended_at_s": turn_ends, "mcp_status": statuses, "command": command[1:-1],
                "setup": __import__("harness.setups", fromlist=["summary"]).summary(product_id, product, "gemini-cli")}
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
