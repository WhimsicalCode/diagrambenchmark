"""The diagram as data: the common shape every product's read-back is converted into."""

from dataclasses import dataclass, field, asdict
import html
import re


@dataclass
class Node:
    id: str
    label: str
    kind: str = ""  # the product's own shape type, e.g. "rhombus", "diamond"
    x: float | None = None
    y: float | None = None
    w: float | None = None
    h: float | None = None
    is_decision: bool = False
    is_container: bool = False
    parent: str | None = None  # the group, lane, table or container the node sits in

    def box(self):
        if None in (self.x, self.y, self.w, self.h):
            return None
        return (self.x, self.y, self.x + self.w, self.y + self.h)

    def center(self):
        b = self.box()
        return None if b is None else ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


@dataclass
class Edge:
    id: str
    source: str | None
    target: str | None
    label: str = ""
    order: float | None = None  # sequence diagrams: a message's place, top to bottom
    directed: bool = True  # a plain line (tldraw's line shape) joins two shapes with no direction
    bidirectional: bool = False  # a single connector with arrowheads at both ends


@dataclass
class Diagram:
    product: str
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    source: str = ""  # where the read-back came from, e.g. "tool result of create_diagram"
    notes: list[str] = field(default_factory=list)
    # the product's own diagram objects the read-back found: "mindmap" (a mind-map object whose
    # layout follows its branches), "sequence" (a sequence-diagram object that keeps lifelines
    # and messages in order). Shapes and connectors drawn to look like one don't count.
    object_types: list[str] = field(default_factory=list)
    # free text that isn't a step, with its box: {"label", "x", "y", "w", "h"} (a group's
    # title above it, a caption); never a step, only used to find titles
    texts: list[dict] = field(default_factory=list)
    # a sequence diagram's notes: {"label", "order" (in the messages' order: a note after
    # message k has an order between k's and the next one's), "over": [participant node ids]}
    sequence_notes: list[dict] = field(default_factory=list)

    def note_text(self, label, x=None, y=None, w=None, h=None):
        """Free text: kept as a note, and with its position when it has one."""
        self.notes.append(f"free text: {label!r}")
        if None not in (x, y, w, h):
            self.texts.append({"label": label, "x": float(x), "y": float(y), "w": float(w), "h": float(h)})

    def node(self, node_id):
        return next((n for n in self.nodes if n.id == node_id), None)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(product=data["product"], nodes=[Node(**n) for n in data["nodes"]],
                   edges=[Edge(**e) for e in data["edges"]], source=data.get("source", ""),
                   notes=data.get("notes", []), object_types=data.get("object_types", []),
                   texts=data.get("texts", []), sequence_notes=data.get("sequence_notes", []))


def clean_label(value):
    """Plain text from a label that may hold HTML, entities or line breaks."""
    if not value:
        return ""
    text = re.sub(r"<br\s*/?>|<hr\s*/?>|</(div|p|li|tr|h[1-6]|table)>", "\n", value, flags=re.I)
    text = re.sub(r"</t[dh]>", " ", text, flags=re.I)  # a table's cells: words apart
    text = re.sub(r"<[^>]+>", "", text)
    lines = (re.sub(r"[ \t\r\f\v\xa0]+", " ", line).strip() for line in html.unescape(text).split("\n"))
    return "\n".join(line for line in lines if line)  # line breaks kept: a table's name is its first line


def nearest_node(nodes, point, tolerance=40):
    """The node whose box is closest to a loose connector end, within a tolerance: a step
    first, else a container (an arrow to a group box means everything in it)."""
    steps = [n for n in nodes if not n.is_container]
    groups = [n for n in nodes if n.is_container]
    found = _nearest(steps, point, tolerance)
    touched = _nearest(groups, point, 4)
    if found and touched and _nearest(steps, point, 4) is None:
        # an end on a group's border, short of the step inside it: the arrow points at the group
        group, step = next(n for n in groups if n.id == touched), next(n for n in steps if n.id == found)
        gb, sb = group.box(), step.box()
        if sb[0] >= gb[0] and sb[1] >= gb[1] and sb[2] <= gb[2] and sb[3] <= gb[3]:
            return touched
        # an end on the border of boxes none of which holds that step (a table's frame, the
        # step a little further off belonging to the next table): the end is on the box it touches
        on = [n for n in groups if _distance(n.box(), point) <= 4]
        if not any(_holds(n.box(), sb) for n in on):
            return touched
    return found if found else _nearest(groups, point, tolerance)


def _distance(b, point):
    if b is None:
        return float("inf")
    dx = max(b[0] - point[0], 0, point[0] - b[2])
    dy = max(b[1] - point[1], 0, point[1] - b[3])
    return (dx * dx + dy * dy) ** 0.5


def _holds(outer, inner):
    return bool(outer and inner) and outer[0] <= inner[0] and outer[1] <= inner[1] and \
        outer[2] >= inner[2] and outer[3] >= inner[3]


def _nearest(nodes, point, tolerance):
    best, best_d = None, tolerance
    for n in nodes:
        b = n.box()
        if b is None:
            continue
        dx = max(b[0] - point[0], 0, point[0] - b[2])
        dy = max(b[1] - point[1], 0, point[1] - b[3])
        d = (dx * dx + dy * dy) ** 0.5
        if d <= best_d:
            best, best_d = n, d
    return best.id if best else None


def legacy_object_types(product, data):
    """For a diagram saved before object types were recorded (and that can't be read again):
    the same signals the readers use, from what was saved."""
    kinds = {n["kind"] for n in data["nodes"]}
    source, found = data.get("source", ""), []
    if product == "whimsical":
        found += ["mindmap"] if any(k.startswith("mindmap") for k in kinds) else []
        found += ["sequence"] if "sd-actor" in kinds else []
    elif product in ("mermaid", "diagramzu", "miro", "lucid"):
        if "(mindmap)" in source or "mindmap" in kinds:
            found.append("mindmap")
        if "(sequence)" in source or "participant" in kinds:
            found.append("sequence")
    elif product == "eraser" and source.startswith("sequence-diagram"):
        found.append("sequence")
    return found
