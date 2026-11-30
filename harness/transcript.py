"""Reading Claude Code's stream-json transcript: tool calls, their results, totals."""

import json


def load(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def tool_calls(events):
    """Every tool call in order, with its input, result text and error flag."""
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
                call["result"] = result_text(block.get("content"))
                call["is_error"] = bool(block.get("is_error"))
    return calls


def result_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if c.get("type") == "text")
    return ""


def summary(events):
    """Totals from the init and result events: model, tools offered, turns, time, cost."""
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    calls = tool_calls(events)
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
        "cost_usd": result.get("total_cost_usd"),
        "usage": result.get("usage"),
        "tool_calls": len(calls),
        "tool_errors": sum(1 for c in calls if c["is_error"]),
        "tool_call_names": [c["name"] for c in calls],
    }
