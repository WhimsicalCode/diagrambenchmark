"""Read Eraser's flowchart language (docs.eraser.io/flow-chart-syntax) into a Diagram:
nodes with properties, groups, and connections with labels, branches and chains.

The language gives no positions: Eraser lays the diagram out when it draws it.
"""

import re

from harness.graph import Diagram, Edge, Node, clean_label

CONNECTOR = re.compile(r"\s+(<-->|<--|-->|<>|--|>|<|-)\s+")
PROPERTIES = re.compile(r"\[([^\]]*)\]\s*$")


def _split_outside(text, separator):
    """Split on a separator that isn't inside quotes or brackets."""
    parts, depth, quoted, current = [], 0, False, ""
    for ch in text:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch in "[{":
            depth += 1
        elif not quoted and ch in "]}":
            depth -= 1
        if ch == separator and depth == 0 and not quoted:
            parts.append(current)
            current = ""
        else:
            current += ch
    parts.append(current)
    return parts


def _properties(text):
    match = PROPERTIES.search(text)
    if not match:
        return text.strip(), {}
    props = {}
    for item in _split_outside(match.group(1), ","):
        if ":" in item:
            key, value = item.split(":", 1)
            props[key.strip()] = value.strip().strip('"')
    return text[:match.start()].strip(), props


def parse(code):
    diagram = Diagram(tool="eraser", source="Eraser flowchart code")
    nodes, groups = {}, set()

    def node(text):
        name, props = _properties(text)
        name = name.strip().strip('"')
        if not name:
            return None
        if name in groups:
            return name
        if name not in nodes:
            nodes[name] = Node(id=name, label=name)
            diagram.nodes.append(nodes[name])
        if props.get("label"):
            nodes[name].label = clean_label(props["label"])
        if props.get("shape"):
            nodes[name].kind = props["shape"]
            nodes[name].is_decision = props["shape"] == "diamond"
        return name

    lines = [re.sub(r"//.*$", "", line).strip() for line in code.splitlines()]
    for line in lines:  # groups first, so a connection to a group isn't read as a step
        group = re.match(r"^(.+?)(\s*\[[^\]]*\])?\s*\{", line)
        if group:
            groups.add(group.group(1).strip().strip('"'))
    for line in lines:
        if not line or line == "}":
            continue
        group = re.match(r"^(.+?)(\s*\[[^\]]*\])?\s*\{(.*?)\}?\s*$", line)
        if group:
            for member in _split_outside(group.group(3), ","):
                if member.strip():
                    node(member)
            continue
        pieces = CONNECTOR.split(line)
        if len(pieces) == 1:  # a definition, or members of a group listed with commas
            for member in _split_outside(line, ","):
                node(member)
            continue
        label = ""
        last = _split_outside(pieces[-1], ":")
        if len(last) > 1:
            pieces[-1], label = last[0], clean_label(":".join(last[1:]).strip().strip('"'))
        for i in range(0, len(pieces) - 2, 2):
            sources = [node(s) for s in _split_outside(pieces[i], ",")]
            targets = [node(t) for t in _split_outside(pieces[i + 2], ",")]
            arrow = pieces[i + 1]
            edge_label = label if i + 2 == len(pieces) - 1 else ""
            for s in sources:
                for t in targets:
                    if s and t:
                        a, b = (t, s) if arrow in ("<", "<--") else (s, t)
                        diagram.edges.append(Edge(id=f"e{len(diagram.edges)}", source=a, target=b, label=edge_label))
    for name in groups:
        diagram.notes.append(f"group: {name!r}")
    return diagram
