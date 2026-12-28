"""Read-back for products that keep a board: after the session, the harness reads the board
through the product's own MCP read tool, with the test account's token."""

import asyncio
import csv
import io
import html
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
                parts = []
                for c in result.content:
                    if c.type == "resource":  # an embedded file (Eraser's draw.io export): its text
                        res = c.resource
                        if getattr(res, "text", None):
                            parts.append(res.text)
                        elif getattr(res, "blob", None):
                            import base64
                            parts.append(base64.b64decode(res.blob).decode("utf-8", "replace"))
                    else:
                        parts.append(getattr(c, "text", "") or "")
                return "\n".join(parts), result.is_error


# Every read-back reply is recorded with the turn (readback-raw.json), so a turn can be
# read again later, with a better reader, from exactly what the product returned then.
RECORDING = None  # a list while recording
REPLAY = None     # {key: reply} while re-reading a turn from its recording


def _key(name, arguments):
    return name + " " + json.dumps(arguments, sort_keys=True)


def call_tool(product_id, product, name, arguments):
    from harness.claude import mcp_token
    if REPLAY is not None:
        if _key(name, arguments) not in REPLAY:
            raise RuntimeError(f"not in the turn's recording: {name} {arguments}")
        return REPLAY[_key(name, arguments)]
    reply = asyncio.run(_call(product["mcp_url"], mcp_token(product_id, product), name, arguments))
    if RECORDING is not None:
        RECORDING.append({"tool": name, "arguments": arguments, "text": reply[0], "is_error": reply[1]})
    return reply


def call_image(product_id, product, name, arguments):
    from harness.claude import mcp_token
    return asyncio.run(_call(product["mcp_url"], mcp_token(product_id, product), name, arguments, want_image=True))


# ---------------------------------------------------------------- Whimsical

WHIMSICAL_WRITES = ("add_board_content", "edit", "edit_board", "auto_layout", "arrange")
# trailing [deco: …] [props: …] [url: …] [frameType: …] tags (any case: an untitled frame's only text is one)
SUFFIX = re.compile(r"\s*\[(?:[A-Za-z_]+:|@|group:).*$")


def whimsical_board_id(calls):
    """The board the agent drew on: the last one it wrote to."""
    for call in reversed(calls):
        if call["name"].endswith(WHIMSICAL_WRITES) and not call["is_error"]:
            board = call["input"].get("board_id") or call["input"].get("id")
            if board:
                return board
    for call in reversed(calls):
        if call["name"].endswith(("create_file", "create_resource")) and not call["is_error"]:
            if call["input"].get("resource_type", "board") != "board":
                continue
            try:
                return json.loads(call["result"]).get("id")
            except (ValueError, TypeError, AttributeError):
                match = re.search(r"Created board .*?\(id: (\w+)\)", call["result"] or "")
                if match:
                    return match.group(1)
    return None


def whimsical(product_id, product, calls):
    board = whimsical_board_id(calls)
    if not board:
        return Diagram(product=product_id, notes=["no board written to in the transcript"])
    rows, connectors, cursor = [], [], None
    while True:
        arguments = {"id": board, "detail": "detailed", "expand_groups": True, "spatial": False, "limit": 200}
        if cursor:
            arguments["cursor"] = cursor
        text, is_error = call_tool(product_id, product, "fetch", arguments)
        if is_error:
            return Diagram(product=product_id, notes=[f"fetch failed: {text[:300]}"])
        body = json.loads(text).get("text", "") if text.lstrip().startswith("{") else text
        table, _, connector_part = body.partition("\nConnectors:\n")
        header = table.find("type,id,parentId")
        rows += list(csv.reader(io.StringIO(table[header:])))[1:] if header >= 0 else []
        connectors += [line for line in connector_part.splitlines() if " -- " in line]
        # the next page's cursor: in the reply, or in the text's "Next page: fetch {...}" line
        match = re.search(r'"(?:next_)?cursor"\s*:\s*"([^"]+)"', body) or re.search(r'"(?:next_)?cursor"\s*:\s*"([^"]+)"', text)
        cursor = match.group(1) if match else None
        if not cursor:
            break
    diagram = whimsical_from_fetch(rows, connectors)
    for node in diagram.nodes:  # a table's cells come only with the table's own read
        if node.kind == "table":
            text, is_error = call_tool(product_id, product, "fetch", {"id": node.id})
            if is_error:
                diagram.notes.append(f"table {node.id} not read: {text[:150]}")
                continue
            node.label = whimsical_table_text(json.loads(text).get("text", "") if text.lstrip().startswith("{") else text)
    diagram.source = "board read back through Whimsical's MCP fetch (detailed; tables fetched one by one)"
    return diagram


def whimsical_table_text(markdown):
    """A table's cells, one row per line, header first: "Employee", "int EmployeeId PK", …"""
    rows = []
    for line in markdown.splitlines():
        if not line.startswith("|") or re.match(r"^\|[\s|:-]+\|$", line):
            continue
        cells = [re.sub(r"\*\*|__", "", c).strip() for c in line.strip("|").split("|")]
        rows.append(" ".join(c for c in cells if c))
    return "\n".join(r for r in rows if r)


FRAGMENT = re.compile(r"^\s*(alt|else|opt|loop|par|and|break|critical|group|ref|neg|option)\b", re.I)


def whimsical_from_fetch(rows, connector_lines):
    """Rows of the detailed fetch: type,id,parentId,x,y,width,height,color,locked,text.
    Shapes and notes are steps; a shape holding others ("[group: n members]") is a container;
    mind-map nodes link to their parent node; free text is noted, not a step."""
    diagram = Diagram(product="whimsical")
    kinds, titles = {}, {}
    for row in rows:
        if len(row) < 10:
            continue
        kind, oid, parent, x, y, w, h = row[:7]
        text = ",".join(row[9:])
        kinds[oid] = kind
        if kind in ("section", "frame", "stack"):  # named groups (sticky-note sections, frames)
            diagram.nodes.append(Node(id=oid, label=clean_label(SUFFIX.sub("", text)), kind=kind, x=float(x),
                                      y=float(y), w=float(w), h=float(h), is_container=True, parent=parent or None))
            continue
        if not (kind.startswith(("shape", "mindmap")) or kind in ("note", "text", "sticky", "table", "sd-actor")):
            continue
        label = clean_label(SUFFIX.sub("", text))
        if kind == "text":  # free text: a group's or lane's title, or a stray label: not a step
            if parent:
                titles.setdefault(parent, []).append(label)
            else:
                diagram.note_text(label, x, y, w, h)
            continue
        diagram.nodes.append(Node(id=oid, label=label, kind=kind, x=float(x), y=float(y), w=float(w), h=float(h),
                                  is_decision=kind == "shape:diamond", is_container="[group:" in text,
                                  parent=parent or None))
    for n in diagram.nodes:  # a group or lane takes its title from the free text inside it
        if n.id in titles and not n.label:
            n.label = "\n".join(titles.pop(n.id))
    diagram.notes += [f"free text: {t!r}" for texts in titles.values() for t in texts]
    for n in diagram.nodes:
        if n.kind.startswith("mindmap") and n.parent and kinds.get(n.parent, "").startswith("mindmap"):
            diagram.edges.append(Edge(id=f"mm-{n.id}", source=n.parent, target=n.id))
            n.parent = None  # a mind-map parent is a link, not a container
    kinds_found = {n.kind for n in diagram.nodes}
    if any(k.startswith("mindmap") for k in kinds_found):
        diagram.object_types.append("mindmap")
    if "sd-actor" in kinds_found:  # Whimsical's sequence diagram object
        diagram.object_types.append("sequence")
        # its notes: shapes (not fragments, not groups) across one or more lifelines, in order
        # by their top, among the messages (whose order is their height on the board)
        actors = [n for n in diagram.nodes if n.kind == "sd-actor" and n.box()]
        for n in diagram.nodes:
            if not n.kind.startswith("shape") or n.is_container or not n.box() or FRAGMENT.match(n.label):
                continue
            over = [a.id for a in actors if n.x - 1 <= a.x + a.w / 2 <= n.x + n.w + 1]
            if over and n.label:
                diagram.sequence_notes.append({"label": n.label, "order": n.y, "over": over})
    for line in connector_lines:
        cid, _, rest = line.partition(": ")
        ends = re.match(r"(\S+) -- (\S+)", rest)
        if not ends:
            continue
        a, b = ends.groups()
        anchor = diagram.node(a)  # the object fromRel is measured from
        from_end = re.search(r"from_endpoint=(\w+)", rest)
        to_end = re.search(r"to_endpoint=(\w+)", rest)
        if from_end and to_end and from_end.group(1) != "none" and to_end.group(1) == "none":
            a, b = b, a
        # sequence messages: height on the lifeline, from the top of its participant; on the
        # board, that participant's own height comes first (two diagrams on one board)
        dy = re.search(r'fromRel=\{[^}]*"dy":\s*(-?[\d.]+)', rest)
        labels = re.search(r"labels=(\[.*?\])(?: style=|$)", rest)
        text = ""
        if labels:
            try:
                text = " ".join(l.get("text", "") for l in json.loads(labels.group(1)))
            except ValueError:
                pass
        diagram.edges.append(Edge(id=cid.strip(), source=a, target=b, label=text.strip(),
                                  bidirectional=bool(from_end and to_end and from_end[1] == to_end[1] == "arrow"),
                                  order=(float(dy.group(1)) + ((anchor.y or 0) if anchor else 0)) if dy else None))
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


def diagramzu_code(product_id, product, calls):
    diagram_id = diagramzu_id(calls)
    if not diagram_id:
        return None, "no diagram created or updated in the transcript"
    text, is_error = call_tool(product_id, product, "get_diagram", {"id": diagram_id})
    if is_error:
        return None, f"get_diagram failed: {text[:300]}"
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"\s*(flowchart|graph|sequenceDiagram|stateDiagram|"
                                                             r"classDiagram|erDiagram|mindmap|timeline|gantt|journey|"
                                                             r"quadrantChart|block-beta|%%)", l)), None)
    if start is None:
        return None, "no Mermaid code in get_diagram's reply"
    end = next((i for i in range(start, len(lines)) if lines[i].strip() == "---"), len(lines))
    return "\n".join(lines[start:end]).strip(), None


def diagramzu(product_id, product, calls):
    from harness import mermaid
    code, problem = diagramzu_code(product_id, product, calls)
    if not code:
        return Diagram(product=product_id, notes=[problem])
    _, _, diagram = mermaid.render(code)
    diagram.product = product_id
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
            # create_diagram: fileId or fileUrl, diagrams[].id; manually_update_file: file.id, diagrams[].diagramId
            file = result.get("file") if isinstance(result.get("file"), dict) else {}
            found = re.search(r"workspace/([A-Za-z0-9]+)", result.get("fileUrl") or file.get("fileUrl") or "")
            file_id = result.get("fileId") or file.get("id") or call["input"].get("fileId") or (found and found.group(1))
            last = result["diagrams"][-1]
            if file_id and (last.get("id") or last.get("diagramId")):
                return file_id, last.get("id") or last.get("diagramId")
        # list_diagrams: the agent found the diagram itself, e.g. after create_diagram timed out
        # while Eraser went on to make it
        if call["name"].endswith("list_diagrams") and isinstance(result, dict) and result.get("items"):
            return call["input"].get("fileId"), result["items"][0]["id"]
    return None, None


ERASER_MAP_WRITES = ("create_map", "update_map", "manually_update_map")


def eraser_map_id(calls):
    """The map the agent last created or changed, if a map came after any diagram."""
    for call in reversed(calls):
        name = call["name"].split("__")[-1]
        if call["is_error"] or "eraser" not in call["name"]:
            continue
        if name in ERASER_MAP_WRITES:
            if call["input"].get("mapId"):
                return call["input"]["mapId"]
            try:
                return json.loads((call["result"] or "").split("\n", 1)[0]).get("id")
            except ValueError:
                return None
        if name.endswith(("create_diagram", "update_diagram")):
            return None
    return None


def eraser_elements(elements, diagram):
    """Eraser's scene elements (freeform diagrams and map views alike): shapes with their
    texts and boxes, relationships with their ends and arrowheads."""
    for e in elements:
        tag = e.get("tag")
        # shapes, icons with captions, and BPMN's activities, events and gateways (a gateway decides)
        if tag in ("Shape", "Icon", "Activity", "Event", "Gateway", "Task", "Note"):
            label = " ".join(t.get("text", "") for t in e.get("texts", []))
            kind = e.get("shape") or (tag.lower() if tag not in ("Shape", "Icon") else e.get("icon")) or "rectangle"
            diagram.nodes.append(Node(id=e["id"], label=label.strip(), kind=kind,
                                      x=e.get("x"), y=e.get("y"), w=e.get("width"), h=e.get("height"),
                                      is_decision=e.get("shape") == "diamond" or tag == "Gateway",
                                      parent=e.get("containerId")))
        elif tag == "DatabaseTable":  # an ER table: its name, then a line per field (name, type, keys)
            fields = ["  ".join(x for x in (f.get("name", ""), f.get("type", ""), f.get("meta", "")) if x)
                      for f in e.get("fields") or []]
            diagram.nodes.append(Node(id=e["id"], label="\n".join([e.get("label") or e["id"], *fields]).strip(),
                                      kind="database-table", x=e.get("x"), y=e.get("y"), w=e.get("width"),
                                      h=e.get("height"), parent=e.get("containerId")))
        elif tag in ("Group", "Lane", "Pool"):  # titled groups and BPMN lanes and pools
            diagram.nodes.append(Node(id=e["id"], label=((e.get("title") or {}).get("text") or "").strip(),
                                      kind=tag.lower(), x=e.get("x"), y=e.get("y"), w=e.get("width"), h=e.get("height"),
                                      is_container=True, parent=e.get("containerId")))
    for e in elements:
        if e.get("tag") in ("Relationship", "DatabaseRelationship"):
            source, target = e.get("from"), e.get("to")
            if e.get("startArrowhead") and not e.get("endArrowhead"):
                source, target = target, source
            diagram.edges.append(Edge(id=e["id"], source=source, target=target, label=e.get("label") or ""))
    return diagram


def eraser_map(product_id, product, map_id):
    """An Eraser map (its mind-map and canvas document): every view's elements and flows."""
    text, is_error = call_tool(product_id, product, "get_map", {"mapId": map_id})
    if is_error:
        return Diagram(product=product_id, notes=[f"get_map failed: {text[:300]}"])
    diagram = Diagram(product=product_id, source="Eraser map, read back through its MCP get_map")
    for view in json.loads(text.split("\n", 1)[0]).get("views", []):
        text, is_error = call_tool(product_id, product, "get_map", {"mapId": map_id, "viewId": view["id"]})
        if not is_error:
            data = json.loads(text.split("\n", 1)[0]).get("view") or {}
            eraser_elements(data.get("elements", []) + data.get("flows", []), diagram)
    return diagram


def eraser_definition(product_id, product, calls):
    file_id, diagram_id = eraser_ids(calls)
    if not diagram_id:
        return None, None, "no diagram created or changed in the transcript"
    text, is_error = call_tool(product_id, product, "get_diagram", {"fileId": file_id, "diagramId": diagram_id,
                                                              "includeFreeformDefinition": True})
    if is_error:
        return None, None, f"get_diagram failed: {text[:300]}"
    data = json.loads(text.splitlines()[0])
    return data, (file_id, diagram_id), None


ERASER_CODE_WRITES = ("manually_create_diagram", "manually_update_diagram")


def eraser_code(kind, code):
    """Eraser's diagram languages: ER and sequence diagrams have their own; flowcharts and
    architecture diagrams share one (nodes, groups, connections)."""
    from harness import eraser_dsl
    if kind == "entity-relationship-diagram":
        return eraser_dsl.parse_erd(code)
    if kind == "sequence-diagram":
        diagram = eraser_dsl.parse_sequence(code)
        diagram.object_types.append("sequence")  # Eraser's sequence diagram type
        return diagram
    diagram = eraser_dsl.parse(code)
    if kind not in (None, "flowchart-diagram", "cloud-architecture-diagram"):
        diagram.notes.append(f"{kind}: read as a flowchart")
    return diagram


def eraser_code_from_transcript(calls):
    """The last diagram code the agent wrote and Eraser accepted, and the diagram's type
    (updates don't repeat it: it's taken from the call that created the diagram)."""
    for i in range(len(calls) - 1, -1, -1):
        call = calls[i]
        if call["name"].endswith(ERASER_CODE_WRITES) and not call["is_error"] and call["input"].get("code"):
            kind = call["input"].get("diagramType") or next(
                (c["input"]["diagramType"] for c in reversed(calls[:i]) if c["input"].get("diagramType")), None)
            return kind, call["input"]["code"]
    return None, None


NO_POSITIONS = "positions: none read"  # a read-back with no positions to check at all


def eraser_positions(product_id, product, ids, diagram):
    """A diagram written as code has no positions: Eraser lays it out when it draws it. Its
    own draw.io export (the Export menu) has that layout, every node with its label and box,
    the same as its PNG and SVG (checked 2026-12-10: 11 of 11 icons one constant offset
    apart). Each node takes the box of the export's node with the same label."""
    from harness.readback import drawio_from_xml
    file_id, diagram_id = ids
    try:
        text, is_error = call_tool(product_id, product, "export_diagram", {
            "fileId": file_id, "diagramId": diagram_id, "format": "drawio", "returnAs": "stream"})
        start = text.find("<mxfile") if not is_error else -1
        if start < 0:
            raise RuntimeError(text[:150])
        exported = drawio_from_xml(text[start:text.rindex("</mxfile>") + len("</mxfile>")])
    except Exception as error:  # noqa: BLE001 (an old run's recording has no export)
        diagram.notes.append(f"{NO_POSITIONS}: Eraser's draw.io export failed ({str(error)[:120]})")
        return
    boxes = {}
    for n in exported.nodes:
        if n.box():
            boxes.setdefault(_norm_label(n.label), []).append(n)
    placed = 0
    for n in diagram.nodes:
        found = boxes.get(_norm_label(n.label))
        if found:
            m = found.pop(0)
            n.x, n.y, n.w, n.h = m.x, m.y, m.w, m.h
            placed += 1
    diagram.notes.append(f"positions from Eraser's draw.io export: {placed}/{len(diagram.nodes)} nodes placed")


def _norm_label(label):
    return re.sub(r"\s+", " ", (label or "").strip().lower())


def eraser(product_id, product, calls):
    from harness import eraser_dsl
    map_id = eraser_map_id(calls)
    if map_id:
        return eraser_map(product_id, product, map_id)
    try:
        data, _, problem = eraser_definition(product_id, product, calls)
    except Exception as error:  # e.g. the file was archived after the run
        data, problem = None, f"get_diagram failed: {error!r}"
    if data and data.get("code") and not data.get("freeformDefinition"):
        diagram = eraser_code(data.get("diagramType"), data["code"])
        diagram.source = f"{data.get('diagramType')} code read back through Eraser's MCP get_diagram"
        if data.get("diagramType") not in ("sequence-diagram", "entity-relationship-diagram"):
            eraser_positions(product_id, product, eraser_ids(calls), diagram)
        return diagram
    if not data:
        kind, code = eraser_code_from_transcript(calls)
        if code:
            diagram = eraser_code(kind, code)
            diagram.source = f"{kind} code the agent wrote and Eraser accepted (from the transcript)"
            diagram.notes.append(problem)
            return diagram
        return Diagram(product=product_id, notes=[problem])
    definition = data.get("freeformDefinition")
    if not definition:
        return Diagram(product=product_id, notes=[f"{data.get('diagramType')}: no definition to read"])
    diagram = Diagram(product=product_id, source="freeform definition read back through Eraser's MCP get_diagram")
    return eraser_elements(definition.get("elements", []), diagram)


# ---------------------------------------------------------------- Lucid

LUCID_WRITES = ("lucid_create", "lucid_convert", "lucid_run_script", "lucid_import_integration_cards")
BOUNDING_BOX = re.compile(r"x:\s*(-?[\d.]+),\s*y:\s*(-?[\d.]+),\s*w:\s*([\d.]+),\s*h:\s*([\d.]+)")
PLANTUML_STATEMENT = re.compile(
    r"^\s*(?:@\w+|'|!|==|\.\.\.|\|\|\||[hr]?note\b|end\b|endlegend\b|alt\b|else\b|opt\b|loop\b|par\b|break\b|"
    r"critical\b|group\b|activate\b|deactivate\b|destroy\b|create\b|participant\b|actor\b|boundary\b|"
    r"control\b|entity\b|database\b|collections\b|queue\b|autonumber\b|title\b|header\b|footer\b|"
    r"legend\b|skinparam\b|box\b|ref\b|return\b|hide\b|show\b|newpage\b|delay\b)", re.I)
PLANTUML_NOTE = re.compile(r"^\s*[hr]?note\s+(?:over|left\s+of|right\s+of)\s+([^:\n]+?)\s*(?::\s*|\n)(.*)$", re.I | re.S)
PLANTUML_ARROW = re.compile(r"\s<?-{1,2}>{1,2}\s|\s<-{1,2}\s")


def plantuml_statements(text):
    """Lucid's PlantUML, its statements whole: Lucid writes a line break inside a label, a note
    or a participant's name as a new line, unindented, where its own statements are indented by
    block. A line starts a statement if it is indented, a keyword, or, after a complete
    statement, a message; any other line continues the statement above it."""
    statements, indented = [], False

    def complete(statement):
        if PLANTUML_STATEMENT.match(statement):
            return True
        arrow = PLANTUML_ARROW.search(" ".join(statement.split()) + " ")
        return bool(arrow) and ":" in " ".join(statement.split())[arrow.end() - 1:]
    for line in text.splitlines():
        if not line.strip():
            continue
        starts = (line[0].isspace() or PLANTUML_STATEMENT.match(line) or not statements
                  or (not indented and complete(statements[-1]) and PLANTUML_ARROW.search(f" {line.strip()} ")))
        if starts:
            statements.append(line.strip())
            indented = line[0].isspace()
        else:
            statements[-1] += "\n" + line.strip()
    return statements


PLANTUML_MESSAGE = re.compile(r"^\s*(.+?)\s*(<?-{1,2}>{0,2})\s*(.+?)\s*:\s*(.*?)\s*$")


def lucid_document_id(calls):
    """The document the agent last created or changed."""
    for call in reversed(calls):
        name = call["name"].split("__")[-1]
        if call["is_error"] or not name.startswith(LUCID_WRITES):
            continue
        try:
            found = json.loads(call["result"] or "").get("documentId")
        except (ValueError, AttributeError):
            found = re.search(r'"documentId"\s*:\s*"([0-9a-f-]{36})"', call["result"] or "")
            found = found.group(1) if found else None
        found = found or call["input"].get("document_id")
        if found:
            return found
    return None


def lucid_regions(product_id, product, document_id):
    """Every region of every page, as fetch returns them: a whole reply ("text"), or pieces
    ("text_fragment") followed through the pagination cursor."""
    meta, is_error = call_tool(product_id, product, "fetch", {"id": document_id, "metadata_only": True})
    if is_error:
        raise RuntimeError(f"fetch failed: {meta[:200]}")
    pages = json.loads(meta).get("metadata", {}).get("page_count", 1)
    regions = []
    for page in range(1, pages + 1):
        arguments, buffer = {"id": document_id, "page_index": page}, ""
        while True:
            text, is_error = call_tool(product_id, product, "fetch", arguments)
            if is_error:
                raise RuntimeError(f"fetch failed: {text[:200]}")
            reply = json.loads(text)
            if "text" in reply:
                for page_data in json.loads(reply["text"]).get("pages", []):
                    regions += [chunk["data"] for chunk in page_data.get("requestedChunks", [])]
            else:
                buffer += reply.get("text_fragment", "")
            more = reply.get("pagination") or {}
            if not more.get("has_more"):
                break
            arguments = {"id": document_id, "cursor": more["next_cursor"]}
        if buffer:
            regions.append(json.loads(buffer))
    return regions


def _lucid_box(item):
    found = BOUNDING_BOX.search((item.get("properties") or {}).get("BoundingBox", ""))
    return tuple(float(v) for v in found.groups()) if found else (None,) * 4


def _lucid_label(item):
    if item.get("label"):
        return item["label"]
    areas = (item.get("properties") or {}).get("TextAreas") or []
    return "\n".join(a.get("text", "") for a in areas if a.get("key") != "Placeholder" and a.get("text"))


def lucid_from_regions(regions):
    """Lucid's structured content as a Diagram: flowchart shapes and lines (containers list
    their children), ERD entities with their columns, mind-map trees, sequence diagrams (from
    the PlantUML Lucid keeps), and any other shape or line found anywhere in the reply."""
    diagram = Diagram(product="lucid", source="Lucid's structured content, read back through its MCP fetch")
    seen, children, order, lanes = set(), {}, 0, {}

    def add_node(item, kind=None, label=None, decision=False):
        if "id" not in item and item.get("itemId"):  # standalone items (sticky notes…) carry itemId and text
            item = {**item, "id": item["itemId"], "label": item.get("label") or item.get("text")}
        if item.get("id") in seen:
            return
        seen.add(item["id"])
        x, y, w, h = _lucid_box(item)
        props = item.get("properties") or {}
        if "swimlane" in str(props.get("BlockClass", "")).lower():
            lanes[item["id"]] = item
        shape = kind or item.get("shapeType") or props.get("BlockClass", "")
        container = "container" in shape.lower() or "Container" in props.get("BlockClass", "") or \
            "swimlane" in props.get("BlockClass", "").lower() or "swimlane" in shape.lower()
        diagram.nodes.append(Node(id=item["id"], label=label if label is not None else _lucid_label(item), kind=shape,
                                  x=x, y=y, w=w, h=h, is_container=container,
                                  is_decision=decision or "decision" in shape.lower()))
        for child in item.get("childrenIds") or []:
            children[child] = item["id"]

    def add_edge(item):
        if item.get("id") in seen:
            return
        seen.add(item["id"])
        diagram.edges.append(Edge(id=item["id"], source=item.get("sourceId"), target=item.get("targetId"),
                                  label=_lucid_label(item)))

    for region in regions:
        for flowchart in region.get("flowcharts", []):
            for node in flowchart.get("nodes", []):
                add_node(node)
            for edge in flowchart.get("edges", []):
                add_edge(edge)
        for erd in region.get("erds", []):
            for entity in erd.get("entities", []):
                columns = [" ".join(filter(None, (a.get("name"), a.get("type"), a.get("keyType"))))
                           for a in entity.get("attributes", [])]
                add_node(entity, kind="entity", label="\n".join([entity.get("label", "")] + columns))
            for relation in erd.get("relationships", []):
                add_edge(relation)
        if region.get("mindMaps") and "mindmap" not in diagram.object_types:
            diagram.object_types.append("mindmap")
        if region.get("sequenceDiagrams") and "sequence" not in diagram.object_types:
            diagram.object_types.append("sequence")
        for mind_map in region.get("mindMaps", []):
            tree = ([mind_map["rootNode"]] if mind_map.get("rootNode") else []) + mind_map.get("nodes", [])
            for node in tree:
                add_node(node, kind="mindmap")
            for node in tree:
                for child in node.get("childrenIds") or []:
                    diagram.edges.append(Edge(id=f"mm-{child}", source=node["id"], target=child))
                    children.pop(child, None)  # a mind-map child is a link, not containment
        for sequence in region.get("sequenceDiagrams", []):
            for statement in plantuml_statements(sequence.get("plantUmlString") or ""):
                note = PLANTUML_NOTE.match(statement)
                if note:  # a note: over or beside participants, after the message before it
                    names = [" ".join(n.split()) for n in re.split(r",", note.group(1)) if n.strip()]
                    text = re.sub(r"\n?\s*end\s*note\s*$", "", note.group(2) or "", flags=re.I)
                    diagram.sequence_notes.append({"label": "\n".join(l.strip() for l in text.strip().splitlines()),
                                                   "order": order + 0.5, "over": [f"participant:{n}" for n in names]})
                    continue
                if PLANTUML_STATEMENT.match(statement):
                    continue
                head, colon, text = statement.partition(":")
                head = " ".join(head.split())
                spaced = PLANTUML_ARROW.search(head)  # "User-Agent -> Server": a hyphen in a name isn't an arrow
                if colon and spaced:
                    a, arrow, b = head[:spaced.start()].strip(), spaced.group().strip(), head[spaced.end():].strip()
                else:
                    found = PLANTUML_MESSAGE.match(head + ":") if colon else None
                    if not found or "-" not in found.group(2):
                        continue
                    a, arrow, b, _ = found.groups()
                if not (a and b):
                    continue
                text = "\n".join(line.strip() for line in text.strip().splitlines())
                if arrow.startswith("<"):
                    a, b = b, a
                for name in (a, b):
                    if f"participant:{name}" not in seen:
                        seen.add(f"participant:{name}")
                        diagram.nodes.append(Node(id=f"participant:{name}", label=name, kind="participant"))
                order += 1
                diagram.edges.append(Edge(id=f"m{order}", source=f"participant:{a}", target=f"participant:{b}",
                                          label=text, order=order))

        def frames(container, parent=None):  # the containers region: frames with their items
            for child in container.get("childContainers") or []:
                cid = child.get("containerId")
                if cid and cid not in seen:
                    seen.add(cid)
                    x, y, w, h = _lucid_box(child)
                    diagram.nodes.append(Node(id=cid, label=child.get("label") or _lucid_label(child), kind="frame",
                                              x=x, y=y, w=w, h=h, is_container=True, parent=parent))
                    for item in child.get("itemIds") or []:
                        children.setdefault(item, cid)
                frames(child, cid)
        if isinstance(region.get("containers"), dict):
            frames(region["containers"])

        def walk(value):  # shapes and lines in regions not handled above (sticky notes, tables…)
            if isinstance(value, dict):
                if value.get("id") and value.get("sourceId") is not None and value.get("targetId") is not None:
                    add_edge(value)
                elif (value.get("id") or value.get("itemId")) and "BoundingBox" in (value.get("properties") or {}):
                    add_node(value)
                for v in value.values():
                    walk(v)
            elif isinstance(value, list):
                for v in value:
                    walk(v)
        walk({k: v for k, v in region.items() if k not in ("flowcharts", "erds", "mindMaps", "sequenceDiagrams", "containers")})

    for node in diagram.nodes:
        if node.id in children:
            node.parent = children[node.id]
    for node in diagram.nodes:
        if node.id in lanes:
            box = _lucid_lane_box(lanes[node.id], node.box(), [n for n in diagram.nodes if n.parent == node.id])
            if box:
                node.x, node.y, node.w, node.h = box
    return diagram


def _lucid_lane_box(item, pool, steps):
    """A Lucid swimlane's own band. Every lane of a pool comes with the pool's box and the
    lanes' sizes in the order they're drawn (RowHeights, or ColumnWidths for lanes side by
    side), but not which lane is in which band (its Primary_N key stays put when lanes are
    reordered): the lane is the band its own steps sit in. (Read with the pool's box, every
    lane held every other, so a step in any lane was in all of them.)"""
    props = item.get("properties") or {}
    try:
        rows = json.loads(props.get("RowHeights") or "[]")
        columns = json.loads(props.get("ColumnWidths") or "[]")
    except ValueError:
        return None
    centers = [n.center() for n in steps if n.center()]
    if not pool or not centers:
        return None
    x0, y0, x1, y1 = pool
    sizes, along = (rows, 1) if len(rows) > 1 else (columns, 0) if len(columns) > 1 else (None, None)
    if not sizes:
        return None
    start = y0 if along == 1 else x0
    edges = [start + sum(sizes[:k]) for k in range(len(sizes) + 1)]
    votes = [0] * len(sizes)
    for c in centers:
        for k in range(len(sizes)):
            if edges[k] <= c[along] < edges[k + 1]:
                votes[k] += 1
    if not any(votes):
        return None
    k = votes.index(max(votes))
    if along == 1:
        return x0, edges[k], x1 - x0, sizes[k]
    return edges[k], y0, sizes[k], y1 - y0


def lucid(product_id, product, calls):
    document_id = lucid_document_id(calls)
    if not document_id:
        return Diagram(product=product_id, notes=["no Lucid document created or changed in the transcript"])
    diagram = lucid_from_regions(lucid_regions(product_id, product, document_id))
    diagram.product = product_id
    return diagram


# ---------------------------------------------------------------- Datadef

UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
DATADEF_ITEM = re.compile(rf'^(\s*)({UUID})\s+"(.*)"\s+\[([^\]]*)\](.*)$')
# an edge line may end with its style, e.g. ': "No" [dashed]'
DATADEF_EDGE = re.compile(rf'^\s*({UUID})\s+.*?\s+→\s+({UUID})\s+.*?(?::\s+"(.*?)")?(?:\s+\[[^\]]*\])*\s*$')
DATADEF_BOX = re.compile(r"x=(-?[\d.]+)\s+y=(-?[\d.]+)\s+w=([\d.]+)\s+h=([\d.]+)")
DATADEF_MEASURE = re.compile(r'^\s+(.+?)\s+\[([^\]]+)\]\s+x=(-?[\d.]+)\s+y=(-?[\d.]+)\s+w=([\d.]+)\s+h=([\d.]+)')


def datadef_diagram_id(calls):
    """The diagram the agent last created or changed."""
    for call in reversed(calls):
        name = call["name"].split("__")[-1]
        if call["is_error"] or "datadef" not in call["name"]:
            continue
        if name in ("create_diagram", "create_blank_diagram", "edit_diagram") or name.startswith("canvas_"):
            found = call["input"].get("diagram_id") or (re.search(rf"diagram_id:\s*({UUID})", call["result"] or "")
                                                        or re.search(rf'"(?:diagram_id|canvasId)"\s*:\s*"({UUID})"', call["result"] or ""))
            if found:
                return found if isinstance(found, str) else found.group(1)
    return None


def datadef_from_text(described, measured=""):
    """canvas_describe_canvas (zones, nodes, columns, notes and edges, indented by zone) and
    canvas_measure_canvas (every node's box, by label) as a Diagram."""
    diagram = Diagram(product="datadef", source="Datadef's canvas, read back through its MCP canvas_describe_canvas")
    stack, section = [], ""
    for line in described.splitlines():
        if re.match(r"^[A-Z][A-Z ]+:?$", line.strip()) or line.strip().startswith("(not in any zone)"):
            section = line.strip()
            if section.startswith("(not in"):
                stack = []
            continue
        found = DATADEF_ITEM.match(line)
        if found and not section.startswith("EDGES"):
            indent, node_id, label, kind, rest = found.groups()
            depth = len(indent) // 2
            stack = stack[:depth]
            parent = stack[-1] if stack else None
            columns = re.search(r"cols:\s*(.*)$", rest)
            described = re.search(r"\s—\s(.*?)(?:\s+cols:|$)", rest)  # the node's description, e.g. its date
            text = label + ("\n" + described.group(1).strip() if described else "") + \
                ("\n" + "\n".join(c.strip() for c in columns.group(1).split(",")) if columns else "")
            box = DATADEF_BOX.search(kind + rest)
            x, y, w, h = (float(v) for v in box.groups()) if box else (None,) * 4
            zone = kind.startswith("zone")
            diagram.nodes.append(Node(id=node_id, label=text, kind=kind.split(",")[0].strip(), x=x, y=y, w=w, h=h,
                                      is_container=zone, parent=parent))
            if zone:
                stack.append(node_id)
            continue
        note = re.match(rf'^\s*({UUID})\s+note\b.*?:\s+"(.*)"\s*$', line)
        if note:  # free text: noted, not a step (as for Whimsical)
            diagram.notes.append(f"free text: {note.group(2)!r}")
            continue
        edge = DATADEF_EDGE.match(line)
        if edge:
            source, target, label = edge.groups()
            diagram.edges.append(Edge(id=f"e{len(diagram.edges)}", source=source, target=target, label=label or ""))
    # positions: measure lists nodes by label, in order; zones' boxes are in the description already
    by_label = {}
    for line in measured.splitlines():
        found = DATADEF_MEASURE.match(line)
        if found:
            by_label.setdefault(found.group(1), []).append(tuple(float(v) for v in found.groups()[2:]))
    for node in diagram.nodes:
        boxes = by_label.get(node.label.split("\n")[0])
        if node.x is None and boxes:
            node.x, node.y, node.w, node.h = boxes.pop(0)
    return diagram


def datadef(product_id, product, calls):
    diagram_id = datadef_diagram_id(calls)
    if not diagram_id:
        return Diagram(product=product_id, notes=["no Datadef diagram created or changed in the transcript"])
    described, is_error = call_tool(product_id, product, "canvas_describe_canvas",
                                    {"diagram_id": diagram_id, "includeColumns": True})
    if is_error:
        return Diagram(product=product_id, notes=[f"canvas_describe_canvas failed: {described[:300]}"])
    measured, _ = call_tool(product_id, product, "canvas_measure_canvas", {"diagram_id": diagram_id})
    diagram = datadef_from_text(described, measured)
    diagram.product = product_id
    return diagram


# ---------------------------------------------------------------- FigJam

FIGMA_FILE = re.compile(r"figma\.com/(?:board|file|design)/([A-Za-z0-9]{15,})")
FIGMA_CONTAINERS = ("SECTION", "FRAME")


def figma_file_key(calls):
    """The FigJam file the agent last created or changed: the key in a create reply, or in
    the input of a call that edits a file."""
    for call in reversed(calls):
        if call["is_error"] or "figma" not in call["name"]:
            continue
        key = call["input"].get("fileKey") or call["input"].get("file_key")
        if call["name"].split("__")[-1] in ("use_figma", "generate_diagram", "create_new_file") or key:
            found = key or (FIGMA_FILE.search(call["result"] or "") or FIGMA_FILE.search(json.dumps(call["input"])))
            if found:
                return found if isinstance(found, str) else found.group(1)
    return None


def figma_get(path):
    """Figma's REST API with the read-only token (its MCP server admits only listed clients).
    Re-reading a turn replays the reply recorded then: the file has changed since."""
    if REPLAY is not None:
        key = _key("rest:" + path, {})
        if key not in REPLAY:
            raise RuntimeError(f"not in the turn's recording: GET {path}")
        return json.loads(REPLAY[key][0])
    import urllib.request
    from harness.claude import private_env
    from harness.oauth import USER_AGENT
    request = urllib.request.Request("https://api.figma.com/v1" + path, headers={
        "X-Figma-Token": private_env()["FIGMA_READ_TOKEN"], "User-Agent": USER_AGENT})
    import time, urllib.error
    for attempt in range(4):  # Figma's API sometimes answers 500 or 429 for a moment
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = response.read()
            break
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
            time.sleep(5 * 2 ** attempt)
    if RECORDING is not None:
        RECORDING.append({"tool": "rest:" + path, "arguments": {}, "text": body.decode(), "is_error": False})
    return json.loads(body)


def figjam_from_file(document):
    """A FigJam file (REST GET /files) as a Diagram: shapes and sticky notes with their text,
    sections and frames as containers, tables (ER diagrams) as one node with their rows,
    connectors with their labels. A connector that ends on another connector (a sequence
    diagram's lifeline) is a message between the lifelines' participants, ordered by height.
    Free text is noted, not a step, unless it lies on a shape holding no other shape: then
    it's that shape's text. A layer name is never shown, so it isn't a label."""
    diagram = Diagram(product="figma", source="FigJam file, read back through Figma's REST API")
    lifeline_of, connectors = {}, []

    def box(n):
        b = n.get("absoluteBoundingBox") or {}
        return (b.get("x"), b.get("y"), b.get("width"), b.get("height"))

    def walk(n, container):
        kind = n.get("type")
        if n.get("visible") is False:
            return
        if kind in ("SHAPE_WITH_TEXT", "STICKY"):
            x, y, w, h = box(n)
            shape = n.get("shapeType", kind)
            diagram.nodes.append(Node(id=n["id"], label=n.get("characters") or "", kind=shape,
                                      x=x, y=y, w=w, h=h, is_decision=shape in ("DIAMOND",), parent=container))
        elif kind == "TABLE":
            rows = {}
            for cell in n.get("children", []):
                if cell.get("visible") is False or not cell.get("characters"):
                    continue
                rows.setdefault(round(box(cell)[1] or 0), []).append((box(cell)[0] or 0, cell["characters"]))
            lines = [" ".join(t for _, t in sorted(cells)) for _, cells in sorted(rows.items())]
            if lines:  # the first row is the table's name, the others its columns: "int ArtistId PK"
                x, y, w, h = box(n)
                diagram.nodes.append(Node(id=n["id"], label="\n".join(lines), kind="table", x=x, y=y, w=w, h=h,
                                          parent=container))
            return
        elif kind == "TEXT":
            if n.get("characters"):
                diagram.note_text(n["characters"], *box(n))
        elif kind == "CONNECTOR":
            connectors.append(n)
        elif kind in FIGMA_CONTAINERS:
            x, y, w, h = box(n)
            diagram.nodes.append(Node(id=n["id"], label=n.get("name", ""), kind=kind.lower(), x=x, y=y, w=w, h=h,
                                      is_container=True, parent=container))
            container = n["id"]
        for child in n.get("children", []):
            walk(child, container)

    for page in document.get("children", []):
        walk(page, None)
    _texts_onto_shapes(diagram)  # as for Miro: a text lying on a card is its text
    ids = {node.id for node in diagram.nodes}
    for c in connectors:  # lifelines: connectors between two shapes, with messages ending on them
        start, end = (c.get("connectorStart") or {}).get("endpointNodeId"), (c.get("connectorEnd") or {}).get("endpointNodeId")
        if start in ids and end in ids:
            lifeline_of[c["id"]] = start
    messages = {c["id"] for c in connectors
                if {(c.get(e) or {}).get("endpointNodeId") for e in ("connectorStart", "connectorEnd")} <= set(lifeline_of)}
    for c in connectors:
        if c["id"] in lifeline_of and any(c["id"] in {(m.get(e) or {}).get("endpointNodeId") for e in ("connectorStart", "connectorEnd")}
                                          for m in connectors if m["id"] in messages):
            continue  # a lifeline itself: not a link between steps
        start, end = (c.get("connectorStart") or {}).get("endpointNodeId"), (c.get("connectorEnd") or {}).get("endpointNodeId")
        if c.get("connectorStartStrokeCap", "NONE") != "NONE" and c.get("connectorEndStrokeCap", "NONE") == "NONE":
            start, end = end, start  # the arrowhead is at the start
        order = None
        if c["id"] in messages:
            start, end = lifeline_of[start], lifeline_of[end]
            order = (c.get("absoluteBoundingBox") or {}).get("y")
        label = c.get("characters") or ""
        diagram.edges.append(Edge(id=c["id"], source=start, target=end, label=label, order=order))
    return diagram


def figma(product_id, product, calls):
    key = figma_file_key(calls)
    if not key:
        return Diagram(product=product_id, notes=["no FigJam file created or changed in the transcript"])
    diagram = figjam_from_file(figma_get(f"/files/{key}")["document"])
    diagram.product = product_id
    return diagram


# ---------------------------------------------------------------- Miro

MIRO_BOARD = re.compile(r"https://miro\.com/app/board/[A-Za-z0-9_=-]+/?")
WHOLE_BOARD = {"scope_x": -1000000, "scope_y": -1000000, "scope_width": 2000000, "scope_height": 2000000}


def miro_board_url(calls):
    """The board the agent last created or drew on."""
    for call in reversed(calls):
        if call["is_error"] or "miro" not in call["name"]:
            continue
        name = call["name"].split("__")[-1]
        if name.startswith(("canvas_create", "canvas_update", "board_create", "image_create")):
            found = call["input"].get("miro_url") or (MIRO_BOARD.search(call["result"] or "") or None)
            if found:
                return found if isinstance(found, str) else found.group(0)
    return None


def miro_board_svg(product_id, product, url):
    text, is_error = call_tool(product_id, product, "canvas_read_as_svg", {"miro_url": url, **WHOLE_BOARD})
    if is_error:
        raise RuntimeError(f"canvas_read_as_svg failed: {text[:200]}")
    return json.loads(text)["svg"]


def _plain(markup):
    text = re.sub(r"<br\s*/?>", "\n", markup or "", flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


def miro_from_svg(svg):
    """Miro's board as canvas-composer SVG: shapes and sticky notes with their text
    (data-content), frames as containers, connectors (data-start, data-end, data-arrow) with
    their labels, free text noted, and Mermaid diagram widgets read as Mermaid."""
    import xml.etree.ElementTree as ET
    from harness import mermaid
    diagram = Diagram(product="miro", source="Miro's board, read back through its MCP canvas_read_as_svg")
    root = ET.fromstring(svg)
    strip = lambda tag: tag.split("}")[-1]
    lines, widgets = [], 0

    def walk(element, dx, dy, frame):
        nonlocal widgets
        tag, a = strip(element.tag), element.attrib
        mid = a.get("id") or a.get("data-miro-id")  # connectors' data-start/data-end name the id
        num = lambda k, d=0.0: float(a.get(k, d))
        if tag == "g":
            offset = re.search(r"translate\(\s*(-?[\d.]+)[ ,]+(-?[\d.]+)", a.get("transform", ""))
            ox, oy = (float(offset.group(1)), float(offset.group(2))) if offset else (0.0, 0.0)
            title = a.get("data-frame") or a.get("data-title") or a.get("data-diagram")
            if a.get("data-type") == "stencil" and any(c.get("data-type") == "container" for c in element):
                title = a.get("data-content", "")  # a container stencil: a titled group in a diagram
            if title is not None and mid:
                rect = next((c for c in element if strip(c.tag) == "rect" and c.get("data-type") in ("frame", "container")), None)
                w, h = (float(rect.get("width", 0)), float(rect.get("height", 0))) if rect is not None else (None, None)
                diagram.nodes.append(Node(id=mid, label=_plain(title), kind="frame", x=dx + ox, y=dy + oy, w=w, h=h,
                                          is_container=True, parent=frame))
                frame = mid
            for child in element:
                walk(child, dx + ox, dy + oy, frame)
            return
        if tag == "line" and a.get("data-start") and a.get("data-end"):
            lines.append((mid, a))
            return
        if tag == "foreignObject" and a.get("data-type") == "timeline":
            # Miro's timeline widget: a table of items with their dates; the widget lays them out
            # by date, so each item is placed along x by its start date
            import datetime
            rows = element.findall(".//{*}tr") or element.findall(".//tr")
            head = [(th.get("data-role") or (th.text or "")).strip().lower() for th in (rows[0].findall("{*}th") or rows[0].findall("th"))] if rows else []
            title_i = next((i for i, h in enumerate(head) if h in ("title", "name")), 0)
            date_cols = [i for i, h in enumerate(head) if "start" in h or "end" in h or h == "date"]
            for k, row in enumerate(rows[1:]):
                cells = ["".join(c.itertext()).strip() for c in (row.findall("{*}td") or row.findall("td"))]
                if not cells:
                    continue
                # a milestone has one date (Miro puts it in End Date), a phase both: the first given
                when = next((cells[i] for i in date_cols if i < len(cells) and cells[i]), "")
                try:
                    day = datetime.date.fromisoformat(when[:10]).toordinal()
                except ValueError:
                    day = k
                diagram.nodes.append(Node(id=f"{mid}:{k}", label=" ".join(x for x in (cells[title_i], when) if x),
                                          kind="timeline-item", x=float(day), y=0.0, w=1.0, h=1.0, parent=frame))
            return
        if tag == "foreignObject" and a.get("data-type") == "diagram":
            code = "".join(element.itertext()).strip()
            try:
                _, _, part = mermaid.render(code)
            except Exception as error:
                diagram.notes.append(f"diagram widget not read: {error!r}"[:200])
                return
            widgets += 1
            diagram.object_types += [t for t in part.object_types if t not in diagram.object_types]
            for n in part.nodes:
                n.id = f"w{widgets}:{n.id}"
                n.parent = f"w{widgets}:{n.parent}" if n.parent else frame
                diagram.nodes.append(n)
            for e in part.edges:
                e.id, e.source, e.target = f"w{widgets}:{e.id}", f"w{widgets}:{e.source}", f"w{widgets}:{e.target}"
                diagram.edges.append(e)
            diagram.notes.append(f"diagram widget {widgets}: Mermaid, positions from Mermaid's own layout")
            return
        if "mindmap" in (a.get("data-type", "") + a.get("data-widget-type", "")).replace("_", "").lower() \
                and "mindmap" not in diagram.object_types:
            diagram.object_types.append("mindmap")  # Miro's own mind-map widget
        if tag in ("textArea", "text"):
            if _plain("".join(element.itertext())):
                diagram.note_text(_plain("".join(element.itertext())), dx + num("x"), dy + num("y"),
                                  num("width", 0), num("height", 0))
            return
        if tag in ("rect", "circle", "ellipse", "polygon") and a.get("data-type") not in ("frame", "container"):
            if tag == "circle":
                x, y, w, h = num("cx") - num("r"), num("cy") - num("r"), 2 * num("r"), 2 * num("r")
            elif tag == "ellipse":
                x, y, w, h = num("cx") - num("rx"), num("cy") - num("ry"), 2 * num("rx"), 2 * num("ry")
            elif tag == "polygon":
                pts = [float(v) for v in re.findall(r"-?[\d.]+", a.get("points", ""))]
                xs, ys = pts[0::2], pts[1::2]
                x, y, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
            else:
                x, y, w, h = num("x"), num("y"), num("width"), num("height")
            shape = a.get("data-shape") or a.get("data-type") or tag
            diagram.nodes.append(Node(id=mid, label=_plain(a.get("data-content", "")), kind=shape, x=dx + x, y=dy + y,
                                      w=w, h=h, is_decision=shape in ("rhombus", "diamond"), parent=frame))
            return
        for child in element:
            walk(child, dx, dy, frame)

    for child in root:
        walk(child, 0.0, 0.0, None)
    for mid, a in lines:
        start, end = a["data-start"], a["data-end"]
        if a.get("data-arrow") == "start":
            start, end = end, start
        diagram.edges.append(Edge(id=mid, source=start, target=end, label=_plain(a.get("data-content", ""))))
    _texts_onto_shapes(diagram)
    return diagram


def _texts_onto_shapes(diagram):
    """Free text sitting on a shape that holds no other shape (a card with its title and date
    as separate texts) is that shape's text: appended to its label, top to bottom."""
    from harness.score import _inside
    shapes = [n for n in diagram.nodes if not n.is_container and n.box()]
    leaves = [n for n in shapes if not any(m is not n and m.box() != n.box() and _inside(m.box(), n.box()) for m in shapes)]
    kept, added = [], {}
    for t in diagram.texts:
        tb = (t["x"], t["y"], t["x"] + t["w"], t["y"] + t["h"])
        cx, cy = t["x"] + t["w"] / 2, t["y"] + t["h"] / 2
        holders = [n for n in leaves if n.box()[0] <= cx <= n.box()[2] and n.box()[1] <= cy <= n.box()[3] and _inside(tb, n.box())]
        if holders:
            n = min(holders, key=lambda n: (n.box()[2] - n.box()[0]) * (n.box()[3] - n.box()[1]))
            added.setdefault(n.id, []).append(t)
        else:
            kept.append(t)
    for nid, texts in added.items():
        n = diagram.node(nid)
        n.label = "\n".join([n.label] * bool(n.label.strip()) + [t["label"] for t in sorted(texts, key=lambda t: (t["y"], t["x"]))])
        for t in texts:
            note = f"free text: {t['label']!r}"
            if note in diagram.notes:
                diagram.notes.remove(note)
    diagram.texts = kept


def miro_bounds(svg):
    """The area the board's items cover, in board units: native items from their boxes,
    widgets from data-rendered-bounds or their own box, frames with their offset."""
    import xml.etree.ElementTree as ET
    boxes = []

    def walk(element, dx, dy):
        a = element.attrib
        offset = re.search(r"translate\(\s*(-?[\d.]+)[ ,]+(-?[\d.]+)", a.get("transform", ""))
        ox, oy = (float(offset.group(1)), float(offset.group(2))) if offset else (0.0, 0.0)
        rendered = a.get("data-rendered-bounds")
        if rendered:
            x, y, w, h = (float(v) for v in rendered.split())
            boxes.append((dx + x, dy + y, w, h))
        elif all(k in a for k in ("x", "y", "width", "height")):
            boxes.append((dx + float(a["x"]), dy + float(a["y"]), float(a["width"]), float(a["height"])))
        elif "cx" in a:
            r = float(a.get("r") or a.get("rx") or 0)
            boxes.append((dx + float(a["cx"]) - r, dy + float(a["cy"]) - r, 2 * r, 2 * r))
        for child in element:
            walk(child, dx + ox, dy + oy)

    for child in ET.fromstring(svg):
        walk(child, 0.0, 0.0)
    if not boxes:
        return None
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
    return x0, y0, x1 - x0, y1 - y0


def miro(product_id, product, calls):
    url = miro_board_url(calls)
    if not url:
        return Diagram(product=product_id, notes=["no Miro board created or drawn on in the transcript"])
    diagram = miro_from_svg(miro_board_svg(product_id, product, url))
    diagram.product = product_id
    return diagram


def _boxes_as_groups(diagram):
    """On an open canvas, a box drawn around other shapes is a zone, not a step (as for
    Excalidraw): what its box holds is inside it."""
    def holds(outer, inner):
        return outer and inner and outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]
    for n in diagram.nodes:
        if not n.is_container and any(m is not n and holds(n.box(), m.box()) for m in diagram.nodes):
            n.is_container = True
    return diagram


# ---------------------------------------------------------------- Mural

MURAL_WRITES = ("create_", "update_widgets", "delete_widgets", "move_widgets_to_area", "add_template_to_canvas")


def mural_id(calls):
    """The mural the agent last created or changed."""
    for call in reversed(calls):
        name = call["name"].split("__")[-1]
        if call["is_error"] or "mural" not in call["name"] or not name.startswith(MURAL_WRITES):
            continue
        found = call["input"].get("mural_id")
        if not found:
            try:
                found = json.loads(call["result"] or "").get("mural_id")
            except (ValueError, AttributeError):
                found = None
        if found:
            return found
    return None


def _markdown_plain(text):
    # a bold run ends a line: Mural reads "**db**\nPostgres 17" back as "**db**Postgres 17"
    text = re.sub(r"\*\*([^*]+)\*\*(?=\S)", "\\1\n", text or "")
    text = re.sub(r"\*\*|__|~~|`", "", text)
    return _plain(text)


def mural_widgets(product_id, product, mural):
    """Every widget: absolute boxes from list_widgets, and Mural's raw state (types, shape
    types, connector ends, parents, labels) from get_widget_by_id."""
    text, is_error = call_tool(product_id, product, "list_widgets", {"mural_id": mural, "view": "full"})
    if is_error:
        raise RuntimeError(f"list_widgets failed: {text[:200]}")
    listed = json.loads(text).get("widgets", [])
    raw = {}
    ids = [w["widget_id"] for w in listed]
    for start in range(0, len(ids), 100):
        text, is_error = call_tool(product_id, product, "get_widget_by_id", {"mural_id": mural, "widget_ids": ids[start:start + 100]})
        if is_error:
            raise RuntimeError(f"get_widget_by_id failed: {text[:200]}")
        raw.update({w["id"]: w for w in json.loads(text).get("widgets", [])})
    return listed, raw


def mural_from_widgets(listed, raw):
    """Mural's widgets as a Diagram: shapes and sticky notes with their text (decision shapes
    are decisions), areas as containers with their titles, arrows with their ends, labels and
    tips, tables as one node with their cells' text, other text noted."""
    diagram = Diagram(product="mural", source="Mural's canvas, read back through its MCP list_widgets and get_widget_by_id")
    arrows = []
    for w in listed:
        r = raw.get(w["widget_id"], {})
        props = r.get("properties") or {}
        kind = r.get("type", w.get("widget_type", "")).replace("murally.widget.", "")
        box = dict(x=w.get("position_x"), y=w.get("position_y"), w=w.get("width"), h=w.get("height"))
        if "arrow" in kind.lower() or w.get("widget_type") == "connector":
            arrows.append((w, props, r))
        elif kind in ("ShapeWidget", "StickyNoteWidget", "sticky") or w.get("widget_type") in ("shape", "sticky", "sticky_note"):
            shape = props.get("shapeType") or kind
            diagram.nodes.append(Node(id=w["widget_id"], label=_markdown_plain(props.get("text") or w.get("text")),
                                      kind=shape, is_decision=shape in ("decision", "diamond", "rhombus"),
                                      parent=props.get("parentId"), **box))
        elif "Area" in kind or w.get("widget_type") == "area":
            diagram.nodes.append(Node(id=w["widget_id"], label=_markdown_plain(props.get("title") or w.get("text")),
                                      kind="area", is_container=True, parent=props.get("parentId"), **box))
        elif kind == "TableCellWidget" or w.get("widget_type") == "table_cell":
            continue  # read with its table below
        elif "Table" in kind or w.get("widget_type") == "table":
            # a table: its cells, row by row (the table's own row and column order), one line a row
            rows = [r_["rowId"] for r_ in props.get("rows", [])]
            columns = [c_["columnId"] for c_ in props.get("columns", [])]
            cells = {}
            for c in raw.values():
                cp = c.get("properties") or {}
                if c.get("type", "").endswith("TableCellWidget") and cp.get("parentId") == w["widget_id"]:
                    cells[(cp.get("rowId"), cp.get("columnId"))] = _markdown_plain(((cp.get("textContent") or {}).get("text")) or "")
            lines = [" ".join(t for t in (cells.get((r_, c_), "") for c_ in columns) if t) for r_ in rows]
            title = _markdown_plain(props.get("title") or "")
            diagram.nodes.append(Node(id=w["widget_id"], label="\n".join([title] * bool(title) + [l for l in lines if l]),
                                      kind="table", parent=props.get("parentId"), **box))
        elif w.get("text"):
            diagram.note_text(_markdown_plain(w["text"]), **{k: v for k, v in zip("xywh", box.values())})
    cell_table = {c["id"]: (c.get("properties") or {}).get("parentId") for c in raw.values()
                  if c.get("type", "").endswith("TableCellWidget")}
    from harness.graph import nearest_node
    for w, props, r in arrows:
        start, end = props.get("startRefId"), props.get("endRefId")
        start, end = cell_table.get(start, start), cell_table.get(end, end)  # a cell's arrow is its table's
        points = props.get("points") or []
        if points and w.get("position_x") is not None and w.get("position_y") is not None:
            # points are relative to the arrow's own x, y, which are relative to its parent area:
            # its absolute origin from list_widgets' absolute box, whose corner is the lowest point
            ox = w["position_x"] - min(p["x"] for p in points)
            oy = w["position_y"] - min(p["y"] for p in points)
            at = lambda p: (ox + p["x"], oy + p["y"])

            # an end Mural left unattached: the shape it stops at (within 40 px), as for Excalidraw.
            # An attached end keeps its attachment: Mural's stored points can be stale after
            # shapes move (and an attachment can be too: no way to tell from the data alone)
            start = start or nearest_node(diagram.nodes, at(points[0]))
            end = end or nearest_node(diagram.nodes, at(points[-1]))
        if props.get("startTipType", "none") not in ("none", None) and props.get("endTipType", "none") in ("none", None):
            start, end = end, start
        label = " ".join(l.get("text", "") for l in ((props.get("label") or {}).get("labels") or [])) or w.get("text", "")
        diagram.edges.append(Edge(id=w["widget_id"], source=start, target=end, label=_markdown_plain(label)))
    return diagram


def mural(product_id, product, calls):
    found = mural_id(calls)
    if not found:
        return Diagram(product=product_id, notes=["no mural created or changed in the transcript"])
    diagram = _boxes_as_groups(mural_from_widgets(*mural_widgets(product_id, product, found)))
    diagram.product = product_id
    return diagram


# ---------------------------------------------------------------- tldraw

def tldraw_shapes(board):
    """The board's shapes from tldraw's own editor, in the run's signed-in tab (or a fresh
    one), recorded like a server reply so the turn can be read again later."""
    from harness import tldraw as tl
    if REPLAY is not None:
        key = _key("browser:read", {"board": board})
        if key not in REPLAY:
            raise RuntimeError(f"not in the turn's recording: browser read of {board}")
        return json.loads(REPLAY[key][0])
    if tl.CURRENT is not None:
        shapes = tl.CURRENT.read(board)
    else:
        with tl.Tab() as tab:
            shapes = tab.read(board)
    if RECORDING is not None:
        RECORDING.append({"tool": "browser:read", "arguments": {"board": board}, "text": json.dumps(shapes), "is_error": False})
    return shapes


def tldraw_from_shapes(shapes):
    """tldraw shapes as a Diagram: geo shapes and notes with their text (a diamond is a
    decision), frames (with their names) and groups as containers, arrows from their
    bindings with their labels and arrowheads, lines between the shapes at their ends,
    pen strokes drawn around shapes as boxes, text shapes noted as free text."""
    diagram = Diagram(product="tldraw", source="tldraw board, read from tldraw's own editor in a signed-in tab")
    containers = {s["id"] for s in shapes if s["type"] in ("frame", "group")}
    for s in shapes:
        x, y, w, h = s["box"] or (None,) * 4
        parent = s["parentId"] if s["parentId"] in containers else None
        if s["type"] in ("geo", "note"):
            kind = s["geo"] or s["type"]
            diagram.nodes.append(Node(id=s["id"], label=s["text"], kind=kind, x=x, y=y, w=w, h=h,
                                      is_decision=kind in ("diamond", "rhombus", "rhombus-2"), parent=parent))
        elif s["type"] in ("frame", "group"):
            diagram.nodes.append(Node(id=s["id"], label=s["name"] or s["text"] or "", kind=s["type"], x=x, y=y, w=w, h=h,
                                      is_container=True, parent=parent))
        elif s["type"] == "text" and s["text"]:
            diagram.note_text(s["text"], x, y, w, h)
    # a pen stroke drawn around shapes (a dashed boundary drawn by hand) is a box like a
    # rectangle; a stroke around nothing (a squiggle, an underline) isn't anything
    for s in shapes:
        if s["type"] == "draw" and s["box"] and s.get("closed") is not False:
            x, y, w, h = s["box"]
            if any(_holds_box((x, y, x + w, y + h), n.box()) for n in diagram.nodes):
                parent = s["parentId"] if s["parentId"] in containers else None
                diagram.nodes.append(Node(id=s["id"], label="", kind="draw", x=x, y=y, w=w, h=h, parent=parent,
                                          is_container=True))
    for s in shapes:
        if s["type"] == "line":
            ends = _tldraw_line_ends(s, diagram)
            if ends:
                diagram.edges.append(Edge(id=s["id"], source=ends[0], target=ends[1], label=s["text"] or "",
                                          directed=False))
            continue
        if s["type"] != "arrow":
            continue
        ends = {b["terminal"]: b["to"] for b in s["bindings"]}
        start, end = ends.get("start"), ends.get("end")
        # an end not attached to a shape: the shape it stops at (within 40 px), as for Excalidraw
        from harness.graph import nearest_node
        points = s.get("ends") or {}
        if not start and points.get("start"):
            start = nearest_node(diagram.nodes, points["start"])
        if not end and points.get("end"):
            end = nearest_node(diagram.nodes, points["end"])
        if (s["arrowheadStart"] or "none") != "none" and (s["arrowheadEnd"] or "none") == "none":
            start, end = end, start
        diagram.edges.append(Edge(id=s["id"], source=start, target=end, label=s["text"] or ""))
    return diagram


def _holds_box(outer, inner):
    return bool(outer and inner) and outer[0] <= inner[0] and outer[1] <= inner[1] and \
        outer[2] >= inner[2] and outer[3] >= inner[3]


def _tldraw_line_ends(s, diagram):
    """The two shapes a line joins: the shapes at its first and last points (within 40 px, as
    for a loose arrow end). Lines read before their points were recorded (edition 2026-12)
    have only their box: a straight line's ends are its box's ends; a bent line's, one of
    the box's diagonals when exactly one of them joins two shapes. A line from a shape back
    to itself can't be told from its box, and isn't read from one."""
    from harness.graph import nearest_node
    if s.get("points"):
        a, b = nearest_node(diagram.nodes, s["points"][0]), nearest_node(diagram.nodes, s["points"][-1])
        if a and b:
            return a, b
        diagram.notes.append(f"line {s['id']} doesn't join two shapes")
        return None
    if not s.get("box"):
        return None
    x, y, w, h = s["box"]
    if w <= 1 or h <= 1:  # straight: a divider along a row of shapes isn't a link
        a, b = nearest_node(diagram.nodes, (x, y)), nearest_node(diagram.nodes, (x + w, y + h))
        if a and b and a != b and not _crosses(diagram, (x, y, x + w, y + h), {a, b}):
            return a, b
        return None
    pairs = []
    for p, q in (((x, y), (x + w, y + h)), ((x, y + h), (x + w, y))):
        a, b = nearest_node(diagram.nodes, p), nearest_node(diagram.nodes, q)
        if a and b and a != b:
            pairs.append((a, b))
    if len(pairs) == 1 or (len(pairs) == 2 and set(pairs[0]) == set(pairs[1])):  # both diagonals: the same two shapes
        return pairs[0]
    diagram.notes.append(f"line {s['id']} read from its box only: its ends are uncertain, not read")
    return None


def _crosses(diagram, segment, ends):
    """A straight segment running through a shape other than the two at its ends."""
    x0, y0, x1, y1 = segment
    for n in diagram.nodes:
        b = n.box()
        if n.id in ends or n.is_container or not b:
            continue
        if x0 < b[2] - 2 and x1 > b[0] + 2 and y0 < b[3] - 2 and y1 > b[1] + 2:
            return True
    return False


def tldraw(product_id, product, calls):
    from harness import tldraw as tl
    board = tl.board_id(calls)
    if not board:
        return Diagram(product=product_id, notes=["no tldraw board created or drawn on in the transcript"])
    diagram = _boxes_as_groups(tldraw_from_shapes(tldraw_shapes(board)))
    diagram.product = product_id
    return diagram


READERS = {"whimsical": whimsical, "diagramzu": diagramzu, "eraser": eraser, "lucid": lucid, "datadef": datadef,
           "figma": figma, "miro": miro, "mural": mural, "tldraw": tldraw}
