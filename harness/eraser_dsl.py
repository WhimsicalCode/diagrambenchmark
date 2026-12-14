"""Read Eraser's flowchart language (docs.eraser.io/flow-chart-syntax) into a Diagram:
nodes with properties, groups, and connections with labels, branches and chains.

The language gives no positions: Eraser lays the diagram out when it draws it.
"""

import re

from harness.graph import Diagram, Edge, Node, clean_label

CONNECTOR = re.compile(r"\s+(<-->|<--|-->|<>|--|>|<|-)\s+")
PROPERTIES = re.compile(r"\[([^\]]*)\]\s*$")


def _split_connectors(line):
    """Like CONNECTOR.split, but never inside quotes or brackets: a label such as
    "Refund - within 30 days only" isn't a connection."""
    masked, depth, quoted = [], 0, False
    for ch in line:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch in "[{":
            depth += 1
        elif not quoted and ch in "]}":
            depth -= 1
        masked.append("x" if (quoted or depth > 0) and ch != '"' else ch)
    pieces, last = [], 0
    for match in CONNECTOR.finditer("".join(masked)):
        pieces += [line[last:match.start()], match.group(1)]
        last = match.end()
    return pieces + [line[last:]]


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


DIRECTIVES = re.compile(r"^(direction|colorMode|styleMode|typeface|title|cloudProvider|notation|autoNumber)\b", re.I)


def parse(code):
    """Nodes, groups (as containers, members pointing to them), and connections."""
    diagram = Diagram(product="eraser", source="Eraser diagram code")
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
        pieces = _split_connectors(line)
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


# ---------------------------------------------------------------- ER diagrams

ERD_LINK = re.compile(r"^(.+?)\s+(<>|<|>|-)\s+(.+?)(?:\s*:\s*(.*))?$")


def parse_erd(code):
    """Entities with their attributes (one line each: name type metadata), and
    relationships between entities or their attributes (users.teamId > teams.id)."""
    diagram = Diagram(product="eraser", source="Eraser ERD code")
    entities, current = {}, None
    for raw in code.splitlines():
        line = re.sub(r"//.*$", "", raw).strip()
        if not line or DIRECTIVES.match(line):
            continue
        opening = re.match(r"^(.+?)(\s*\[[^\]]*\])?\s*\{(.*?)(\})?\s*$", line)
        if opening:
            name = opening.group(1).strip().strip('"')
            _, props = _properties(opening.group(1) + (opening.group(2) or ""))
            entities[name] = {"label": clean_label(props.get("label") or name), "attributes": []}
            if opening.group(3).strip():
                entities[name]["attributes"].append(opening.group(3).strip())
            current = None if opening.group(4) else name
            continue
        if line == "}":
            current = None
            continue
        if current:
            entities[current]["attributes"].append(line)
            continue
        link = ERD_LINK.match(line)
        if link:
            a, b = (side.split(".")[0].strip().strip('"') for side in (link.group(1), link.group(3)))
            diagram.edges.append(Edge(id=f"r{len(diagram.edges)}", source=a, target=b, label=clean_label(link.group(4) or "")))
            for name in (a, b):
                entities.setdefault(name, {"label": name, "attributes": []})
    for name, entity in entities.items():
        diagram.nodes.append(Node(id=name, label="\n".join([entity["label"]] + entity["attributes"]), kind="entity"))
    return diagram


# ---------------------------------------------------------------- sequence diagrams

SEQ_ARROW = re.compile(r"\s*(<-->|<--|-->|<>|--|>|<|-)\s*")
BLOCKS = re.compile(r"^(loop|alt|else|opt|par|and|break)\b.*\{\s*$|^\}\s*$", re.I)


def _split_arrow(head):
    """[left, arrow, right] at the first arrow outside brackets and quotes, else [head]."""
    depth, quoted = 0, False
    for i, ch in enumerate(head):
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch == "[":
            depth += 1
        elif not quoted and ch == "]":
            depth -= 1
        elif depth == 0 and not quoted:
            match = SEQ_ARROW.match(head, i)
            if match and match.group(1) and (i == 0 or head[i - 1] == " " or match.group(0).startswith(" ")):
                return [head[:i], match.group(1), head[match.end():]]
    return [head]


def parse_sequence(code):
    """Columns (participants) and messages, in order: `A > B: message`, read top to bottom."""
    diagram = Diagram(product="eraser", source="Eraser sequence diagram code")
    columns = {}

    def column(text):
        name, props = _properties(text)
        name = name.strip().strip('"')
        if name and name not in columns:
            columns[name] = Node(id=name, label=name, kind="participant")
            diagram.nodes.append(columns[name])
        if name and props.get("label"):
            columns[name].label = clean_label(props["label"])
        return name

    for raw in code.splitlines():
        line = re.sub(r"//.*$", "", raw).strip()
        if not line or DIRECTIVES.match(line) or BLOCKS.match(line) or re.match(r"^(activate|deactivate)\b", line):
            continue
        parts = _split_outside(line, ":")
        head, message = parts[0], ":".join(parts[1:]).strip()
        pieces = _split_arrow(head)
        if len(pieces) != 3:
            column(head)
            continue
        a, arrow, b = column(pieces[0]), pieces[1], column(pieces[2])
        source, target = (b, a) if arrow in ("<", "<--") else (a, b)
        if source and target:
            diagram.edges.append(Edge(id=f"m{len(diagram.edges)}", source=source, target=target,
                                      label=clean_label(re.sub(r"\[[^\]]*\]\s*$", "", message).strip().strip('"')),
                                      order=len(diagram.edges)))
    return diagram
