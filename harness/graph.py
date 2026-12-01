"""The diagram as data: the common shape every tool's read-back is converted into."""

from dataclasses import dataclass, field, asdict
import html
import re


@dataclass
class Node:
    id: str
    label: str
    kind: str = ""  # the tool's own shape type, e.g. "rhombus", "diamond"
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


@dataclass
class Diagram:
    tool: str
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    source: str = ""  # where the read-back came from, e.g. "tool result of create_diagram"
    notes: list[str] = field(default_factory=list)

    def node(self, node_id):
        return next((n for n in self.nodes if n.id == node_id), None)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(tool=data["tool"], nodes=[Node(**n) for n in data["nodes"]],
                   edges=[Edge(**e) for e in data["edges"]], source=data.get("source", ""),
                   notes=data.get("notes", []))


def clean_label(value):
    """Plain text from a label that may hold HTML, entities or line breaks."""
    if not value:
        return ""
    text = re.sub(r"<br\s*/?>|</(div|p)>", " ", value, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def nearest_node(nodes, point, tolerance=40):
    """The node whose box is closest to a loose connector end, within a tolerance."""
    best, best_d = None, tolerance
    for n in nodes:
        b = n.box()
        if b is None or n.is_container:
            continue
        dx = max(b[0] - point[0], 0, point[0] - b[2])
        dy = max(b[1] - point[1], 0, point[1] - b[3])
        d = (dx * dx + dy * dy) ** 0.5
        if d <= best_d:
            best, best_d = n, d
    return best.id if best else None
