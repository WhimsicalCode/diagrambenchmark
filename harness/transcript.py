"""Reading Claude Code's stream-json transcript: tool calls, their results, totals."""

import json
import re
from pathlib import Path

SAVED = re.compile(r"Output has been saved to (\S+?\.(?:txt|json))")


def load(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def turns(events):
    """The events of each turn: a turn ends with its result event."""
    out, current = [], []
    for e in events:
        current.append(e)
        if e.get("type") == "result":
            out.append(current)
            current = []
    if current and any(e.get("type") in ("assistant", "user") for e in current):
        out.append(current)  # a turn cut short, without a result
    return out


def up_to_turn(events, n):
    """All events through the end of turn n (1-based): what existed when turn n ended."""
    return [e for t in turns(events)[:n] for e in t]


def full_result(text, saved_dir=None):
    """A reply the client saved to a file because it was too big for the agent: the file's
    content, from where the client put it or from the run's copy (saved_dir)."""
    match = SAVED.search(text or "")
    if not match:
        return text
    for path in (Path(match.group(1)), Path(saved_dir or ".") / Path(match.group(1)).name):
        if path.exists():
            raw = path.read_text()
            try:
                return "\n".join(c.get("text", "") for c in json.loads(raw) if isinstance(c, dict))
            except ValueError:
                return raw
    return text


def tool_calls(events, saved_dir=None):
    """Every tool call in order, with its input, result text and error flag. A result the
    client saved to a file is read back in full; `result_truncated` says the agent saw
    only a pointer to it."""
    calls, by_id = [], {}
    for e in events:
        content = (e.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if block.get("type") == "tool_use":
                call = {"id": block["id"], "name": block["name"], "input": block.get("input") or {},
                        "result": None, "is_error": None}
                calls.append(call)
                by_id[block["id"]] = call
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in by_id:
                call = by_id[block["tool_use_id"]]
                text = result_text(block.get("content"))
                call["result"] = full_result(text, saved_dir)
                call["result_truncated"] = call["result"] != text
                call["is_error"] = bool(block.get("is_error"))
    return calls


def result_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if c.get("type") == "text")
    return ""


def summary(events, previous_cost=0.0):
    """Totals for a turn (or a whole single-turn session) from its init and result events.
    The result's cost is cumulative over the session, so a turn's cost is the difference."""
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    calls = tool_calls(events)
    cost = result.get("total_cost_usd")
    return {
        "model": init.get("model"),
        "claude_code_version": init.get("claude_code_version"),
        "tools_offered": init.get("tools", []),
        "mcp_servers": init.get("mcp_servers", []),
        "result_subtype": result.get("subtype"),
        "is_error": result.get("is_error"),
        "final_text": result.get("result"),
        "num_turns": result.get("num_turns"),
        "duration_ms": result.get("duration_ms"),
        "cost_usd": None if cost is None else round(cost - previous_cost, 6),
        "cumulative_cost_usd": cost,
        "usage": result.get("usage"),
        "tool_calls": len(calls),
        "tool_errors": sum(1 for c in calls if c["is_error"]),
        "replies_too_big_for_agent": sum(1 for c in calls if SAVED.search(c["result"] or "") or c.get("result_truncated")),
        "tool_call_names": [c["name"] for c in calls],
    }
