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


DIRECTIVES = re.compile(r"^(direction|colorMode|styleMode|typeface|title|cloudProvider|notation)\b", re.I)


def parse(code):
    """Nodes, groups (as containers, members pointing to them), and connections."""
    diagram = Diagram(tool="eraser", source="Eraser diagram code")
    nodes, groups = {}, {}

    def node(text, parent=None):
        name, props = _properties(text)
        name = name.strip().strip('"')
        if not name:
            return None
        if name in groups:
            return name
        if name not in nodes:
            nodes[name] = Node(id=name, label=name, parent=parent)
            diagram.nodes.append(nodes[name])
        elif parent and not nodes[name].parent:
            nodes[name].parent = parent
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
            name = group.group(1).strip().strip('"')
            _, props = _properties(group.group(1) + (group.group(2) or ""))
            groups[name] = Node(id=name, label=clean_label(props.get("label") or name), is_container=True)
    stack = []  # the groups the current line sits in
    for line in lines:
        if not line or DIRECTIVES.match(line):
            continue
        group = re.match(r"^(.+?)(\s*\[[^\]]*\])?\s*\{(.*?)(\})?\s*$", line)
        if group:
            name = group.group(1).strip().strip('"')
            container = groups[name]
            container.parent = stack[-1] if stack else None
            if container not in diagram.nodes:
                diagram.nodes.append(container)
            for member in _split_outside(group.group(3), ","):
                if member.strip():
                    node(member, parent=name)
            if not group.group(4):
                stack.append(name)
            continue
        if line == "}":
            if stack:
                stack.pop()
            continue
        parent = stack[-1] if stack else None
        pieces = CONNECTOR.split(line)
        if len(pieces) == 1:  # a definition, or members listed with commas
            for member in _split_outside(line, ","):
                node(member, parent=parent)
            continue
        label = ""
        last = _split_outside(pieces[-1], ":")
        if len(last) > 1:
            pieces[-1], label = last[0], clean_label(":".join(last[1:]).strip().strip('"'))
        for i in range(0, len(pieces) - 2, 2):
            sources = [node(x, parent=parent) for x in _split_outside(pieces[i], ",")]
            targets = [node(x, parent=parent) for x in _split_outside(pieces[i + 2], ",")]
            arrow = pieces[i + 1]
            edge_label = label if i + 2 == len(pieces) - 1 else ""
            for a in sources:
                for b in targets:
                    if a and b:
                        x, y = (b, a) if arrow in ("<", "<--") else (a, b)
                        diagram.edges.append(Edge(id=f"e{len(diagram.edges)}", source=x, target=y, label=edge_label))
    return diagram
