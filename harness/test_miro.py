"""Miro's canvas-composer SVG, as canvas_read_as_svg returns it (native items, 2026-12-03)."""

from harness.readback_mcp import miro_from_svg

NATIVE = """<svg viewBox="0 0 3840 2160" xmlns="http://www.w3.org/2000/svg">
<g id="m1" data-miro-id="1" transform="translate(100,50)" data-frame="Behind gateway">
<rect data-type="frame" x="0" y="0" width="700" height="300" fill="#ffffff" data-title="Behind gateway" />
<rect id="m2" data-miro-id="2" x="40" y="60" width="200" height="80" data-content="Auth &lt;b&gt;GoTrue&lt;/b&gt;" />
<rect id="m3" data-miro-id="3" x="320" y="60" width="200" height="80" data-content="Valid?" data-shape="rhombus" />
<line id="m4" data-miro-id="4" x1="0" y1="0" x2="1" y2="1" data-start="m3" data-end="m2" data-arrow="start" data-content="Yes" />
</g>
<rect id="m5" data-miro-id="5" data-type="sticky" x="900" y="60" width="199" height="228" data-content="Customer insight" />
<textArea id="m6" data-miro-id="6" x="40" y="400" width="300" height="28">Free note</textArea>
</svg>"""


def test_native_items():
    d = miro_from_svg(NATIVE)
    labels = {n.id: n.label for n in d.nodes}
    assert labels == {"m1": "Behind gateway", "m2": "Auth GoTrue", "m3": "Valid?", "m5": "Customer insight"}
    auth = d.node("m2")
    assert (auth.x, auth.y, auth.parent) == (140.0, 110.0, "m1")  # inside the frame, its translate added
    assert d.node("m3").is_decision and d.node("m1").is_container
    edge = d.edges[0]  # the arrowhead is at the start: Auth -> Valid?
    assert (edge.source, edge.target, edge.label) == ("m2", "m3", "Yes")
    assert d.notes == ["free text: 'Free note'"]
