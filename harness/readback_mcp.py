"""Read-back for tools that keep a board: after the session, the harness reads the board
through the tool's own MCP read tool, with the test account's token."""

import asyncio
import csv
import io
import json
import re

from harness.graph import Diagram, Edge, Node


async def _call(url, token, name, arguments, want_image=False):
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=120) as http:
        async with streamable_http_client(url, http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments)
                if want_image:
                    import base64
                    images = [c for c in result.content if c.type == "image"]
                    if result.is_error or not images:
                        raise RuntimeError(f"{name} returned no image")
                    return base64.b64decode(images[0].data)
                return "\n".join(getattr(c, "text", "") or "" for c in result.content), result.is_error


def call_tool(tool_id, tool, name, arguments):
    from harness import oauth
    return asyncio.run(_call(tool["mcp_url"], oauth.access_token(tool_id), name, arguments))


def call_image(tool_id, tool, name, arguments):
    from harness import oauth
    return asyncio.run(_call(tool["mcp_url"], oauth.access_token(tool_id), name, arguments, want_image=True))


# ---------------------------------------------------------------- Whimsical

WHIMSICAL_WRITES = ("add_board_content", "edit", "auto_layout", "arrange")
SUFFIX = re.compile(r"\s*\[(?:deco|props|group|options|selected|label|locked|@)[:\s].*$")


def whimsical_board_id(calls):
    """The board the agent drew on: the last one it wrote to."""
    for call in reversed(calls):
        if call["name"].endswith(WHIMSICAL_WRITES) and not call["is_error"]:
            board = call["input"].get("board_id") or call["input"].get("id")
            if board:
                return board
    for call in reversed(calls):
        if call["name"].endswith("create_file") and not call["is_error"]:
            try:
                return json.loads(call["result"]).get("id")
            except (ValueError, TypeError):
                pass
    return None


def whimsical(tool_id, tool, calls):
    board = whimsical_board_id(calls)
    if not board:
        return Diagram(tool=tool_id, notes=["no board written to in the transcript"])
    rows, connectors, cursor = [], [], None
    while True:
        arguments = {"id": board, "detail": "detailed", "expand_groups": True, "spatial": False, "limit": 200}
        if cursor:
            arguments["cursor"] = cursor
        text, is_error = call_tool(tool_id, tool, "fetch", arguments)
        if is_error:
            return Diagram(tool=tool_id, notes=[f"fetch failed: {text[:300]}"])
        body = json.loads(text).get("text", "") if text.lstrip().startswith("{") else text
        table, _, connector_part = body.partition("\nConnectors:\n")
        header = table.find("type,id,parentId")
        rows += list(csv.reader(io.StringIO(table[header:])))[1:] if header >= 0 else []
        connectors += [line for line in connector_part.splitlines() if " -- " in line]
        match = re.search(r'"(?:next_)?cursor"\s*:\s*"([^"]+)"', text)
        cursor = match.group(1) if match else None
        if not cursor:
            break
    diagram = whimsical_from_fetch(rows, connectors)
    diagram.source = "board read back through Whimsical's MCP fetch (detailed)"
    return diagram


def whimsical_from_fetch(rows, connector_lines):
    diagram = Diagram(tool="whimsical")
    for row in rows:
        if len(row) < 10:
            continue
        kind, oid, _parent, x, y, w, h = row[:7]
        text = ",".join(row[9:])
        if not (kind.startswith("shape") or kind in ("note", "text")):
            continue
        label = SUFFIX.sub("", text).strip()
        if kind == "text":  # free text: a lane title or a stray label, not a step
            diagram.notes.append(f"free text: {label!r}")
            continue
        diagram.nodes.append(Node(id=oid, label=label, kind=kind, x=float(x), y=float(y), w=float(w), h=float(h),
                                  is_decision=kind == "shape:diamond", is_container="[group:" in text))
    for line in connector_lines:
        cid, _, rest = line.partition(": ")
        ends = re.match(r"(\S+) -- (\S+)", rest)
        if not ends:
            continue
        a, b = ends.groups()
        from_end = re.search(r"from_endpoint=(\w+)", rest)
        to_end = re.search(r"to_endpoint=(\w+)", rest)
        if from_end and to_end and from_end.group(1) != "none" and to_end.group(1) == "none":
            a, b = b, a
        labels = re.search(r"labels=(\[.*?\])(?: style=|$)", rest)
        text = ""
        if labels:
            try:
                text = " ".join(l.get("text", "") for l in json.loads(labels.group(1)))
            except ValueError:
                pass
        diagram.edges.append(Edge(id=cid.strip(), source=a, target=b, label=text.strip()))
    return diagram


READERS = {"whimsical": whimsical}
