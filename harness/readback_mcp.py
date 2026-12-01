"""Read-back for tools that keep a board: after the session, the harness reads the board
through the tool's own MCP read tool, with the test account's token."""

import asyncio
import csv
import io
import json
import re

from harness.graph import Diagram, Edge, Node, clean_label


async def _call(url, token, name, arguments, want_image=False):
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from harness.oauth import USER_AGENT
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT},
                                  timeout=120) as http:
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


# Every read-back reply is recorded with the turn (readback-raw.json), so a turn can be
# read again later, with a better reader, from exactly what the tool returned then.
RECORDING = None  # a list while recording
REPLAY = None     # {key: reply} while re-reading a turn from its recording


def _key(name, arguments):
    return name + " " + json.dumps(arguments, sort_keys=True)


def call_tool(tool_id, tool, name, arguments):
    from harness.claude import mcp_token
    if REPLAY is not None:
        if _key(name, arguments) not in REPLAY:
            raise RuntimeError(f"not in the turn's recording: {name} {arguments}")
        return REPLAY[_key(name, arguments)]
    reply = asyncio.run(_call(tool["mcp_url"], mcp_token(tool_id, tool), name, arguments))
    if RECORDING is not None:
        RECORDING.append({"tool": name, "arguments": arguments, "text": reply[0], "is_error": reply[1]})
    return reply


def call_image(tool_id, tool, name, arguments):
    from harness.claude import mcp_token
    return asyncio.run(_call(tool["mcp_url"], mcp_token(tool_id, tool), name, arguments, want_image=True))


# ---------------------------------------------------------------- Whimsical

WHIMSICAL_WRITES = ("add_board_content", "edit", "auto_layout", "arrange")
SUFFIX = re.compile(r"\s*\[(?:[a-z_]+:|@|group:).*$")  # trailing [deco: …] [props: …] [url: …] tags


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
    """Rows of the detailed fetch: type,id,parentId,x,y,width,height,color,locked,text.
    Shapes and notes are steps; a shape holding others ("[group: n members]") is a container;
    mind-map nodes link to their parent node; free text is noted, not a step."""
    diagram = Diagram(tool="whimsical")
    kinds = {}
    for row in rows:
        if len(row) < 10:
            continue
        kind, oid, parent, x, y, w, h = row[:7]
        text = ",".join(row[9:])
        kinds[oid] = kind
        if not (kind.startswith(("shape", "mindmap")) or kind in ("note", "text", "sticky")):
            continue
        label = clean_label(SUFFIX.sub("", text))
        if kind == "text":  # free text: a lane title or a stray label, not a step
            diagram.notes.append(f"free text: {label!r}")
            continue
        diagram.nodes.append(Node(id=oid, label=label, kind=kind, x=float(x), y=float(y), w=float(w), h=float(h),
                                  is_decision=kind == "shape:diamond", is_container="[group:" in text,
                                  parent=parent or None))
    for n in diagram.nodes:
        if n.kind.startswith("mindmap") and n.parent and kinds.get(n.parent, "").startswith("mindmap"):
            diagram.edges.append(Edge(id=f"mm-{n.id}", source=n.parent, target=n.id))
            n.parent = None  # a mind-map parent is a link, not a container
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


# ---------------------------------------------------------------- Diagramzu

def diagramzu_id(calls):
    """The diagram the agent last created or updated."""
    for call in reversed(calls):
        if call["is_error"]:
            continue
        if call["name"].endswith("update_diagram") and call["input"].get("id"):
            return call["input"]["id"]
        if call["name"].endswith("create_diagram"):
            match = re.search(r"Created: ([0-9a-f-]{36})", call["result"] or "")
            if match:
                return match.group(1)
    return None


def diagramzu_code(tool_id, tool, calls):
    diagram_id = diagramzu_id(calls)
    if not diagram_id:
        return None, "no diagram created or updated in the transcript"
    text, is_error = call_tool(tool_id, tool, "get_diagram", {"id": diagram_id})
    if is_error:
        return None, f"get_diagram failed: {text[:300]}"
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"\s*(flowchart|graph|sequenceDiagram|stateDiagram|"
                                                             r"classDiagram|erDiagram|mindmap|%%)", l)), None)
    if start is None:
        return None, "no Mermaid code in get_diagram's reply"
    end = next((i for i in range(start, len(lines)) if lines[i].strip() == "---"), len(lines))
    return "\n".join(lines[start:end]).strip(), None


def diagramzu(tool_id, tool, calls):
    from harness import mermaid
    code, problem = diagramzu_code(tool_id, tool, calls)
    if not code:
        return Diagram(tool=tool_id, notes=[problem])
    _, _, diagram = mermaid.render(code)
    diagram.tool = tool_id
    diagram.source = "Mermaid code read back through Diagramzu's MCP get_diagram, " + diagram.source
    return diagram


# ---------------------------------------------------------------- Eraser

def eraser_ids(calls):
    """The file and diagram the agent last created or changed."""
    for call in reversed(calls):
        if call["is_error"] or "eraser" not in call["name"]:
            continue
        if call["input"].get("diagramId") and call["input"].get("fileId"):
            return call["input"]["fileId"], call["input"]["diagramId"]
        try:
            result = json.loads((call["result"] or "").split("\n", 1)[0])
        except ValueError:
            continue
        if call["name"].endswith("manually_create_diagram") and isinstance(result, dict) and result.get("id"):
            return call["input"].get("fileId"), result["id"]
        if isinstance(result, dict) and result.get("diagrams"):
            file_id = result.get("fileId") or re.search(r"workspace/([A-Za-z0-9]+)", result.get("fileUrl", "")).group(1)
            return file_id, result["diagrams"][-1]["id"]
    return None, None


def eraser_definition(tool_id, tool, calls):
    file_id, diagram_id = eraser_ids(calls)
    if not diagram_id:
        return None, None, "no diagram created or changed in the transcript"
    text, is_error = call_tool(tool_id, tool, "get_diagram", {"fileId": file_id, "diagramId": diagram_id,
                                                              "includeFreeformDefinition": True})
    if is_error:
        return None, None, f"get_diagram failed: {text[:300]}"
    data = json.loads(text.splitlines()[0])
    return data, (file_id, diagram_id), None


ERASER_CODE_WRITES = ("manually_create_diagram", "manually_update_diagram")


def eraser_code_from_transcript(calls):
    """The last diagram code the agent wrote and Eraser accepted."""
    for call in reversed(calls):
        if call["name"].endswith(ERASER_CODE_WRITES) and not call["is_error"] and call["input"].get("code"):
            return call["input"].get("diagramType"), call["input"]["code"]
    return None, None


def eraser(tool_id, tool, calls):
    from harness import eraser_dsl
    try:
        data, _, problem = eraser_definition(tool_id, tool, calls)
    except Exception as error:  # e.g. the file was archived after the run
        data, problem = None, f"get_diagram failed: {error!r}"
    if data and data.get("code") and not data.get("freeformDefinition"):
        if data.get("diagramType") not in ("flowchart-diagram", "cloud-architecture-diagram"):
            return Diagram(tool=tool_id, notes=[f"{data.get('diagramType')}: only flowcharts are read yet"])
        diagram = eraser_dsl.parse(data["code"])
        diagram.source = "Eraser flowchart code read back through Eraser's MCP get_diagram"
        return diagram
    if not data:
        kind, code = eraser_code_from_transcript(calls)
        if code and kind in (None, "flowchart-diagram", "cloud-architecture-diagram"):
            diagram = eraser_dsl.parse(code)
            diagram.source = "Eraser flowchart code the agent wrote and Eraser accepted (from the transcript)"
            diagram.notes.append(problem)
            return diagram
        return Diagram(tool=tool_id, notes=[problem])
    definition = data.get("freeformDefinition")
    if not definition:
        return Diagram(tool=tool_id, notes=[f"{data.get('diagramType')}: no definition to read"])
    diagram = Diagram(tool=tool_id, source="freeform definition read back through Eraser's MCP get_diagram")
    for e in definition.get("elements", []):
        if e.get("tag") == "Shape":
            label = " ".join(t.get("text", "") for t in e.get("texts", []))
            diagram.nodes.append(Node(id=e["id"], label=label.strip(), kind=e.get("shape", "rectangle"),
                                      x=e.get("x"), y=e.get("y"), w=e.get("width"), h=e.get("height"),
                                      is_decision=e.get("shape") == "diamond",
                                      is_container=e.get("tag") == "Group"))
    for e in definition.get("elements", []):
        if e.get("tag") == "Relationship":
            source, target = e.get("from"), e.get("to")
            if e.get("startArrowhead") and not e.get("endArrowhead"):
                source, target = target, source
            diagram.edges.append(Edge(id=e["id"], source=source, target=target, label=e.get("label") or ""))
    return diagram


READERS = {"whimsical": whimsical, "diagramzu": diagramzu, "eraser": eraser}
