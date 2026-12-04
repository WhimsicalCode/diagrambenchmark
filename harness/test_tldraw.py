"""tldraw shapes as read from tldraw's editor (2026-12-04): arrows from their bindings,
labels on arrows, free text noted (not a label)."""

from harness.readback_mcp import tldraw_from_shapes

SHAPES = [
    {"id": "shape:q", "type": "geo", "geo": "diamond", "text": "Valid?", "parentId": "shape:f", "box": [0, 0, 100, 80],
     "name": None, "bindings": [], "arrowheadStart": None, "arrowheadEnd": None},
    {"id": "shape:a", "type": "geo", "geo": "rectangle", "text": "Done", "parentId": "page:page", "box": [0, 200, 100, 80],
     "name": None, "bindings": [], "arrowheadStart": None, "arrowheadEnd": None},
    {"id": "shape:f", "type": "frame", "geo": None, "text": "", "name": "Checks", "parentId": "page:page",
     "box": [-20, -20, 200, 140], "bindings": [], "arrowheadStart": None, "arrowheadEnd": None},
    {"id": "shape:x", "type": "arrow", "geo": None, "text": "Yes", "parentId": "page:page", "box": [0, 0, 1, 1], "name": None,
     "bindings": [{"to": "shape:a", "terminal": "start"}, {"to": "shape:q", "terminal": "end"}],
     "arrowheadStart": "arrow", "arrowheadEnd": "none"},
    {"id": "shape:t", "type": "text", "geo": None, "text": "No", "parentId": "page:page", "box": [0, 0, 1, 1], "name": None,
     "bindings": [], "arrowheadStart": None, "arrowheadEnd": None},
]


def test_tldraw_shapes():
    d = tldraw_from_shapes(SHAPES)
    assert d.node("shape:q").is_decision and d.node("shape:q").parent == "shape:f"
    assert d.node("shape:f").is_container and d.node("shape:f").label == "Checks"
    edge = d.edges[0]  # the arrowhead is at the start: from the diamond to the box
    assert (edge.source, edge.target, edge.label) == ("shape:q", "shape:a", "Yes")
    assert d.notes == ["free text: 'No'"]
