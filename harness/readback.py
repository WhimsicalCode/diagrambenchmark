"""Read each product's result back as a Diagram.

Products that keep no board (draw.io's and Excalidraw's MCP apps) are read from the
transcript: the diagram is in their tool calls and results. Products that keep a board are
read from the board itself after the session, through the product's own read path.
"""

import json
import re
import xml.etree.ElementTree as ET

from harness.graph import Diagram, Edge, Node, clean_label, nearest_node


# ---------------------------------------------------------------- draw.io

DRAWIO_WRITE_TOOLS = ("create_diagram", "create_semantic_diagram",
                      # draw.io's local server (its Gemini CLI extension): it answers with a link that
                      # carries the diagram, compressed, as draw.io opens it
                      "open_drawio_xml", "open_drawio_mermaid", "open_drawio_csv", "create_drawio_file")


def drawio_link_content(text):
    """The diagram a draw.io link carries: ("xml", xml) from #R, or (type, code) from
    #create={type, compressed, data}; data is base64 of raw-deflated, URI-encoded text."""
    import base64
    import urllib.parse
    import zlib
    match = re.search(r"https://app\.diagrams\.net/\S*#(R|create=)(\S+)", text or "")
    if not match:
        return None, None
    unpack = lambda data: urllib.parse.unquote(zlib.decompress(base64.b64decode(data), -15).decode())
    try:
        if match.group(1) == "R":
            return "xml", unpack(urllib.parse.unquote(match.group(2)))
        spec = json.loads(urllib.parse.unquote(match.group(2)))
        data = unpack(spec["data"]) if spec.get("compressed") else spec.get("data")
        return spec.get("type"), data
    except (ValueError, KeyError, zlib.error):
        return None, None


def drawio_from_transcript(calls):
    """The last diagram draw.io drew: the XML in its result, or the XML the agent sent. For
    Mermaid types draw.io's server doesn't convert (mind maps, …), its reply is the Mermaid
    code, which draw.io's viewer converts: read with Mermaid's own parser."""
    xml, source = _last_drawio(calls)
    if not xml:
        code = last_drawio_mermaid(calls)
        if code:
            from harness import mermaid
            _, _, diagram = mermaid.render(code)
            diagram.product = "drawio"
            diagram.source = ("Mermaid code returned by draw.io (converted by draw.io's viewer); structure read with "
                              + diagram.source)
            diagram.object_types = []  # draw.io turns the Mermaid into its own plain shapes
            return diagram
        return Diagram(product="drawio", notes=["no successful draw.io diagram in the transcript"])
    diagram = drawio_from_xml(xml)
    diagram.source = source
    return diagram


def last_drawio_xml(calls):
    return _last_drawio(calls)[0]


def last_drawio_mermaid(calls):
    """Mermaid code draw.io returned unconverted, from the last successful draw."""
    for call in reversed(calls):
        if call["name"].endswith(DRAWIO_WRITE_TOOLS) and not call["is_error"]:
            try:
                reply = json.loads(call["result"].split("\n", 1)[0])
            except (ValueError, AttributeError):
                continue
            if reply.get("xml"):
                return None
            if reply.get("mermaid"):
                return reply["mermaid"]
    for call in reversed(calls):  # draw.io's local server: the Mermaid its link carries
        if call["name"].endswith(DRAWIO_WRITE_TOOLS) and not call["is_error"]:
            kind, data = drawio_link_content(call["result"])
            if kind:
                return data if kind == "mermaid" else None
    return None


def last_drawio_link(calls):
    for call in reversed(calls):
        if call["name"].endswith(DRAWIO_WRITE_TOOLS) and not call["is_error"]:
            match = re.search(r"https://app\.diagrams\.net/\S+", call["result"] or "")
            if match:
                return match.group(0)
    return None


def _last_drawio(calls):
    for call in reversed(calls):
        if not call["name"].endswith(DRAWIO_WRITE_TOOLS) or call["is_error"]:
            continue
        xml, source = None, None
        try:
            xml = json.loads(call["result"].split("\n", 1)[0]).get("xml")
            source = f"result of {call['name']}"
        except (ValueError, AttributeError):
            pass
        if not xml:
            kind, data = drawio_link_content(call["result"])
            if kind == "xml":
                xml, source = data, f"the diagram in {call['name']}'s link (draw.io's local server)"
        if not xml and call["input"].get("xml"):
            xml, source = call["input"]["xml"], f"xml sent to {call['name']}"
        if not xml and call["name"].endswith("create_drawio_file") and call["input"].get("content"):
            xml, source = call["input"]["content"], f"xml sent to {call['name']}"
        if xml:
            return xml, source
    return None, None


def drawio_from_xml(xml):
    root = ET.fromstring(xml)
    cells = {c.get("id"): c for c in root.iter("mxCell")}
    diagram = Diagram(product="drawio")

    def offset(cell):
        """Absolute position of a cell's parent, for cells placed inside containers."""
        parent = cells.get(cell.get("parent"))
        if parent is None or parent.get("vertex") != "1":
            return 0.0, 0.0
        geo = parent.find("mxGeometry")
        px, py = offset(parent)
        return px + float(geo.get("x", 0)), py + float(geo.get("y", 0))

    edge_labels = {}
    for cid, cell in cells.items():
        parent = cells.get(cell.get("parent"))
        if cell.get("vertex") == "1" and parent is not None and parent.get("edge") == "1":
            edge_labels.setdefault(parent.get("id"), []).append(clean_label(cell.get("value")))
            continue
        if cell.get("vertex") == "1":
            geo = cell.find("mxGeometry")
            style = cell.get("style") or ""
            ox, oy = offset(cell)
            diagram.nodes.append(Node(
                id=cid, label=clean_label(cell.get("value")), kind=style.split(";", 1)[0],
                x=ox + float(geo.get("x", 0)) if geo is not None else None,
                y=oy + float(geo.get("y", 0)) if geo is not None else None,
                w=float(geo.get("width", 0)) if geo is not None else None,
                h=float(geo.get("height", 0)) if geo is not None else None,
                is_decision="rhombus" in style,
                is_container=any(k in style for k in ("swimlane", "group", "container=1")),
            ))
    for cid, cell in cells.items():
        if cell.get("edge") != "1":
            continue
        source, target = cell.get("source"), cell.get("target")
        geo = cell.find("mxGeometry")
        if geo is not None:
            for point in geo.findall("mxPoint"):
                xy = (float(point.get("x", 0)), float(point.get("y", 0)))
                if point.get("as") == "sourcePoint" and not source:
                    source = nearest_node(diagram.nodes, xy)
                if point.get("as") == "targetPoint" and not target:
                    target = nearest_node(diagram.nodes, xy)
        label = " ".join(filter(None, [clean_label(cell.get("value"))] + edge_labels.get(cid, [])))
        diagram.edges.append(Edge(id=cid, source=source, target=target, label=label))
    return diagram


# ---------------------------------------------------------------- Excalidraw

SHAPES = ("rectangle", "ellipse", "diamond")


CHECKPOINT = re.compile(r'checkpoint ?id"?\s*[:=]?\s*"([0-9a-f]{8,})"', re.I)


def excalidraw_from_transcript(calls):
    notes = []
    final = last_excalidraw_elements(calls, notes)
    if final is None:
        return Diagram(product="excalidraw", notes=["no successful create_view call in the transcript"])
    diagram = excalidraw_from_elements(final)
    diagram.source = "elements of the last create_view call, checkpoints resolved"
    diagram.notes = notes + diagram.notes
    return diagram


def last_excalidraw_elements(calls, notes=None):
    """Replay create_view calls the way the server does, checkpoints included."""
    notes = [] if notes is None else notes
    checkpoints, final = {}, None
    for call in calls:
        if not call["name"].endswith("create_view") or call["is_error"]:
            continue
        try:
            parsed = json.loads(call["input"].get("elements", "[]"))
        except ValueError:
            continue
        restore = next((e for e in parsed if e.get("type") == "restoreCheckpoint"), None)
        if restore:
            if restore.get("id") not in checkpoints:
                notes.append(f"restoreCheckpoint {restore.get('id')!r} isn't a checkpoint seen in the transcript")
            base = checkpoints.get(restore.get("id"), [])
            deleted = set()
            for e in parsed:
                if e.get("type") == "delete":
                    deleted |= {i.strip() for i in str(e.get("ids") or e.get("id")).split(",")}
            elements = [e for e in base if e.get("id") not in deleted and e.get("containerId") not in deleted]
            elements += [e for e in parsed if e.get("type") not in ("restoreCheckpoint", "delete")]
        else:
            elements = [e for e in parsed if e.get("type") != "delete"]
        checkpoint = CHECKPOINT.search(call["result"] or "")  # 'Checkpoint id: "…"' or '{"checkpointId":"…"}'
        if checkpoint:
            checkpoints[checkpoint.group(1)] = elements
        final = elements
    return final


def _visible(e):
    """Only what's drawn counts: elements at opacity 0, and lines of no length, are left out."""
    if e.get("opacity") == 0:
        return False
    if e.get("type") in ("arrow", "line"):
        points = e.get("points") or [[0, 0], [e.get("width", 0), e.get("height", 0)]]
        return any(abs(p[0] - points[0][0]) + abs(p[1] - points[0][1]) > 2 for p in points)
    return True


def excalidraw_from_elements(elements):
    elements = [e for e in elements if _visible(e)]
    diagram = Diagram(product="excalidraw")
    for e in elements:
        if e.get("type") in SHAPES:
            diagram.nodes.append(Node(
                id=e["id"], label=clean_label((e.get("label") or {}).get("text", "")), kind=e["type"],
                x=e.get("x"), y=e.get("y"), w=e.get("width"), h=e.get("height"),
                is_decision=e["type"] == "diamond"))
    for e in elements:  # frames are named groups
        if e.get("type") == "frame":
            diagram.nodes.append(Node(id=e["id"], label=clean_label(e.get("name") or ""), kind="frame",
                                      x=e.get("x"), y=e.get("y"), w=e.get("width"), h=e.get("height"),
                                      is_container=True))
    for n in diagram.nodes:  # a box around other shapes is a zone or a lane, not a step
        inside = [m for m in diagram.nodes if m is not n and _contains(n.box(), m.box())]
        n.is_container = n.is_container or len(inside) >= 1
    arrows = [e for e in elements if e.get("type") in ("arrow", "line")]
    for e in elements:  # free text: a shape's label, an arrow's label, or a title
        if e.get("type") != "text":
            continue
        text = clean_label(e.get("text", ""))
        host = diagram.node(e.get("containerId")) if e.get("containerId") else None
        if host is None:
            cx, cy = e.get("x", 0) + (e.get("width") or 0) / 2, e.get("y", 0) + (e.get("height") or 0) / 2
            hosts = [n for n in diagram.nodes if not n.is_container and _contains(n.box(), (cx, cy, cx, cy))]
            host = hosts[0] if hosts else None
        if host is not None:
            host.label = f"{host.label} {text}".strip()
            continue
        holders = [n for n in diagram.nodes if n.is_container and _contains(n.box(), (cx, cy, cx, cy))]
        holder = min(holders, key=lambda n: (n.box()[2] - n.box()[0]) * (n.box()[3] - n.box()[1])) if holders else None
        arrow = _arrow_near(arrows, e)
        if holder is not None and (arrow is None or _along_title_edge(holder.box(), e)):
            # free text inside a group or lane, not on a step nor by an arrow: its title
            holder.label = f"{holder.label}\n{text}".strip()
            continue
        if arrow is not None:
            arrow.setdefault("label", {})
            arrow["label"]["text"] = f"{arrow['label'].get('text', '')} {text}".strip()
        else:
            diagram.notes.append(f"free text not attached to a shape or arrow: {text!r}")
            if None not in (e.get("x"), e.get("y")):
                diagram.texts.append({"label": text, "x": float(e["x"]), "y": float(e["y"]),
                                      "w": float(e.get("width") or 0), "h": float(e.get("height") or 0)})
    lifelines = _lifelines(arrows, diagram.nodes)  # a sequence diagram: participants' vertical lines
    for a in arrows:
        if a["id"] in lifelines:
            continue
        points = a.get("points") or [[0, 0], [a.get("width", 0), a.get("height", 0)]]
        start = (a.get("x", 0) + points[0][0], a.get("y", 0) + points[0][1])
        end = (a.get("x", 0) + points[-1][0], a.get("y", 0) + points[-1][1])
        if lifelines:  # a message runs between lifelines: each end belongs to the nearest one
            source, target = _on_lifeline(lifelines, start), _on_lifeline(lifelines, end)
        else:
            source = (a.get("startBinding") or {}).get("elementId") or nearest_node(diagram.nodes, start) \
                or column_above(diagram.nodes, start)
            target = (a.get("endBinding") or {}).get("elementId") or nearest_node(diagram.nodes, end) \
                or column_above(diagram.nodes, end)
        if a.get("startArrowhead") and not a.get("endArrowhead"):
            source, target = target, source
        diagram.edges.append(Edge(id=a["id"], source=source, target=target,
                                  label=clean_label((a.get("label") or {}).get("text", "")),
                                  order=(start[1] + end[1]) / 2))  # top to bottom: a sequence diagram's order
    return diagram


def _lifelines(arrows, nodes, min_length=150):
    """Lines without arrowheads that drop vertically from the bottom of a shape:
    {line id: (participant id, x)}. Two or more make the diagram a sequence diagram."""
    found = {}
    for a in arrows:
        points = a.get("points") or []
        if len(points) < 2 or a.get("endArrowhead") or a.get("startArrowhead"):
            continue
        xs = [a.get("x", 0) + p[0] for p in points]
        ys = [a.get("y", 0) + p[1] for p in points]
        if max(xs) - min(xs) > 10 or max(ys) - min(ys) < min_length:
            continue
        top = (sum(xs) / len(xs), min(ys))
        owner = next((n for n in nodes if n.box() and not n.is_container and n.box()[0] <= top[0] <= n.box()[2]
                      and abs(n.box()[3] - top[1]) <= 40), None)
        if owner:
            found[a["id"]] = (owner.id, top[0])
    return found if len({o for o, _ in found.values()}) >= 2 else {}


def _on_lifeline(lifelines, point, tolerance=80):
    owner, x = min(lifelines.values(), key=lambda item: abs(item[1] - point[0]))
    return owner if abs(x - point[0]) <= tolerance else None


def column_above(nodes, point):
    """For an arrow end on a lifeline: the shape above it whose column holds it (the
    participant at the top of the lifeline)."""
    above = [n for n in nodes if n.box() and not n.is_container and n.box()[0] <= point[0] <= n.box()[2]
             and n.box()[3] <= point[1]]
    return min(above, key=lambda n: n.box()[1]).id if above else None


def _contains(outer, inner):
    if outer is None or inner is None:
        return False
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def _along_title_edge(box, text, band=60):
    """Free text along a container's top edge, or a row's left end, where its title goes (not
    a branch label by an arrow inside it)."""
    x, y = text.get("x", 0), text.get("y", 0)
    row = box[2] - box[0] > box[3] - box[1]
    return y - box[1] <= band or (row and x - box[0] <= band)


def _arrow_near(arrows, text, tolerance=60):
    cx, cy = text.get("x", 0) + (text.get("width") or 0) / 2, text.get("y", 0) + (text.get("height") or 0) / 2
    best, best_d = None, tolerance
    for a in arrows:
        points = a.get("points") or [[0, 0]]
        for (px, py), (qx, qy) in zip(points, points[1:]):
            mx, my = a.get("x", 0) + (px + qx) / 2, a.get("y", 0) + (py + qy) / 2
            d = ((mx - cx) ** 2 + (my - cy) ** 2) ** 0.5
            if d <= best_d:
                best, best_d = a, d
    return best


READERS = {"drawio": drawio_from_transcript, "excalidraw": excalidraw_from_transcript}


# ---------------------------------------------------------------- Mermaid Chart

MERMAID_WRITES = ("validate_and_render_mermaid_diagram", "create_mermaid_chart_diagram",
                  "update_mermaid_chart_diagram", "repair_mermaid_chart_diagram")


def last_mermaid_code(calls):
    """The last Mermaid code the agent rendered or saved without an error."""
    for call in reversed(calls):
        if call["name"].endswith(MERMAID_WRITES) and not call["is_error"]:
            code = call["input"].get("mermaidCode") or call["input"].get("code")
            if code:
                return code
    return None


def mermaid_chart_from_transcript(calls):
    from harness import mermaid
    code = last_mermaid_code(calls)
    if not code:
        return Diagram(product="mermaid", notes=["no Mermaid code rendered or saved in the transcript"])
    _, _, diagram = mermaid.render(code)
    diagram.product = "mermaid"
    diagram.source = "Mermaid code of the last render or save in the transcript, " + diagram.source
    return diagram


READERS["mermaid"] = mermaid_chart_from_transcript
