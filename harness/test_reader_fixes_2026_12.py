"""Misreads found reading the failures of edition 2026-12, each on a made-up diagram shaped
like the real one (published with the reader fixes)."""

from harness.graph import Diagram, Edge, Node, nearest_node
from harness.score import score

LANES = {"lead": {"all": ["lead"]}, "dev": {"all": ["developer"]}, "ops": {"all": ["operations"]}}
SWIM = {
    "nodes": {"triage": {"all": ["triage"], "lane": "lead"}, "fix": {"all": ["fix"], "lane": "dev"},
              "deploy": {"all": ["deploy"], "lane": "ops"}},
    "edges": [["triage", "fix"], ["fix", "deploy"]],
    "lanes": LANES, "handoffs": [["lead", "dev"], ["dev", "ops"]],
}
TITLES = {"lead": "Team lead", "dev": "Developer", "ops": "Operations"}
STEPS = {"lead": ("t", "Triage the bug"), "dev": ("x", "Fix it"), "ops": ("d", "Deploy")}
FLOW = [Edge(id="e1", source="t", target="x", label=""), Edge(id="e2", source="x", target="d", label="")]


def lanes_as_rows(header_at):
    """Three row lanes; each header box placed by header_at(row, lane) -> (x, y, w, h);
    the lane rectangles untitled, the steps inside."""
    nodes = []
    for row, lane in enumerate(("lead", "dev", "ops")):
        y = 200 * row
        nodes.append(Node(id=f"band-{lane}", label="", kind="rectangle", x=300, y=y, w=2000, h=180, is_container=True))
        hx, hy, hw, hh = header_at(row, y)
        nodes.append(Node(id=f"head-{lane}", label=TITLES[lane], kind="rounded_square", x=hx, y=hy, w=hw, h=hh))
        sid, label = STEPS[lane]
        nodes.append(Node(id=sid, label=label, kind="rectangle", x=700 + 300 * row, y=y + 60, w=200, h=60))
    return Diagram(product="x", nodes=nodes, edges=list(FLOW))


def test_lane_header_set_in_from_the_lane_edge():
    """Mural: the header box 10-25 units inside the lane's top-left corner."""
    d = lanes_as_rows(lambda row, y: (324, y + 20, 300, 140))
    assert score(d, SWIM)["passed"], score(d, SWIM)


def test_lane_header_a_little_left_of_the_lane():
    """Mural: the header box 18 units to the left of its lane."""
    d = lanes_as_rows(lambda row, y: (0, y, 282, 180))
    assert score(d, SWIM)["passed"], score(d, SWIM)


def test_lanes_as_rows_of_headers_with_no_box_per_lane():
    """tldraw: a column of header boxes down the left, lanes divided by lines (or nothing)."""
    nodes = []
    for row, lane in enumerate(("lead", "dev", "ops")):
        nodes.append(Node(id=f"head-{lane}", label=TITLES[lane], kind="rectangle", x=0, y=200 * row, w=220, h=160))
        sid, label = STEPS[lane]
        nodes.append(Node(id=sid, label=label, kind="rectangle", x=500 + 300 * row, y=200 * row + 50, w=200, h=60))
    d = Diagram(product="tldraw", nodes=nodes, edges=list(FLOW))
    assert score(d, SWIM)["passed"], score(d, SWIM)
    d.nodes[-2].y = 50  # Deploy drawn in the lead's row
    assert "deploy isn't in lane ops" in score(d, SWIM)["lane_problems"]


def test_whimsical_untitled_frame_tags_arent_its_title():
    from harness.readback_mcp import whimsical_from_fetch
    rows = [["frame", "F1", "", "0", "0", "300", "900", "Smoke", "false", "[frameType: plain] [section: true] [deco: x]"],
            ["shape:rect", "H1", "F1", "10", "10", "280", "50", "Blue", "false", "Developer"]]
    d = whimsical_from_fetch(rows, [])
    assert d.node("F1").label == ""


def test_whimsical_two_arrowheads_allow_both_handoffs():
    from harness.readback_mcp import whimsical_from_fetch
    rows = [["shape:rect", key, "", str(x), "0", "80", "50", "Blue", "false", label]
            for key, x, label in [("a", 0, "Assign"), ("b", 200, "Report")]]
    nodes = {s: {"all": [s]} for s in ("assign", "report")}
    for start, end in [("arrow", "arrow"), ("none", "arrow"), ("arrow", "none")]:
        d = whimsical_from_fetch(rows, [f"c: a -- b from_endpoint={start} to_endpoint={end}"])
        assert len(d.edges) == 1
        assert score(d, {"nodes": nodes, "edges": [["assign", "report"]]})["passed"] == (end == "arrow")
        assert score(d, {"nodes": nodes, "edges": [["report", "assign"]]})["passed"] == (start == "arrow")


def test_steps_in_their_lane_are_tried_first():
    """Many shapes match a step loosely ("closed" in another lane's step): the one in the step's
    lane is found even when the search can't try every combination."""
    nodes = [Node(id="lane-lead", label="Team lead", kind="lane", x=0, y=0, w=3000, h=300, is_container=True),
             Node(id="lane-ops", label="Operations", kind="lane", x=0, y=300, w=3000, h=300, is_container=True)]
    nodes += [Node(id=f"n{i}", label=f"Note {i} in the log", kind="rectangle", x=100 + 150 * i, y=350, w=100, h=50,
                   parent="lane-ops") for i in range(12)]
    nodes += [Node(id="ops-close", label="Report the fix is closed out", kind="rectangle", x=100, y=450, w=100, h=50,
                   parent="lane-ops"),
              Node(id="lead-close", label="Close the ticket", kind="rectangle", x=100, y=100, w=100, h=50, parent="lane-lead")]
    checklist = {"nodes": {"close": {"all": ["close"], "lane": "lead"},
                           "notes": {"all": ["log"], "lane": "ops"},
                           "notes2": {"all": ["log"], "lane": "ops"}, "notes3": {"all": ["log"], "lane": "ops"},
                           "notes4": {"all": ["log"], "lane": "ops"}, "notes5": {"all": ["log"], "lane": "ops"}},
                 "edges": [], "lanes": {"lead": {"all": ["lead"]}, "ops": {"all": ["operations"]}}, "handoffs": []}
    result = score(Diagram(product="x", nodes=nodes), checklist)
    assert result["mapping"]["close"][0] == "lead-close", result


def test_sorting_header_box_inside_the_group_top():
    """Mural: each group a rounded box holding a colored title bar and its notes; the notes
    and the bar are children of the canvas, not of the box."""
    notes = [("Where is my parcel?", "shipping"), ("Has my order shipped?", "shipping"), ("Refund please", "money"),
             ("I was charged twice", "money")]
    nodes = [Node(id="area", label="", kind="area", x=0, y=0, w=2000, h=1000, is_container=True)]
    for g, title in enumerate(("Shipping", "Money")):
        nodes += [Node(id=f"box{g}", label="", kind="rounded_square", x=50 + 700 * g, y=50, w=600, h=500,
                       is_container=True, parent="area"),
                  Node(id=f"bar{g}", label=title, kind="rounded_square", x=70 + 700 * g, y=70, w=560, h=100, parent="area")]
    for k, (text, group) in enumerate(notes):
        g = 0 if group == "shipping" else 1
        nodes.append(Node(id=f"n{k}", label=text, kind="sticky", x=80 + 700 * g + 200 * (k % 2), y=250, w=150, h=150,
                          parent="area"))
    spec = {"clusters": {"notes": [{"text": t, "group": g} for t, g in notes], "min_agreement": 0.8}}
    result = score(Diagram(product="mural", nodes=nodes), spec)
    assert result["passed"], result


def test_sorting_blocks_of_notes_under_headings_narrower_than_the_block():
    """tldraw: a grid of blocks, each under a heading text at its top left; the rows of a
    block further apart than half a note."""
    notes = [("Where is my parcel?", "shipping"), ("Has my order shipped?", "shipping"),
             ("When will it arrive?", "shipping"), ("Refund please", "money"), ("I was charged twice", "money"),
             ("Where is my refund?", "money")]
    d = Diagram(product="tldraw")
    for g, title in enumerate(("Shipping", "Money")):
        d.note_text(title, 0, 1000 * g, 150, 40)
    for k, (text, group) in enumerate(notes):
        g = 0 if group == "shipping" else 1
        i = k % 3
        d.nodes.append(Node(id=f"n{k}", label=text, kind="note", x=200 * i, y=1000 * g + 80 + 300 * (i // 2),
                            w=130, h=130))
    spec = {"clusters": {"notes": [{"text": t, "group": g} for t, g in notes], "min_agreement": 0.8}}
    result = score(d, spec)
    assert result["passed"], result


ER = {"tables": {"customer": {"name": "Customer", "key_columns": ["CustomerId"]},
                 "review": {"name": "Review", "name_pattern": "^reviews?", "key_columns": ["ReviewId", "CustomerId"]}},
      "relations": [["review", "customer"]]}


def test_er_legend_chip_named_like_a_table_isnt_the_table():
    nodes = [Node(id="legend", label="", kind="rectangle", x=0, y=800, w=900, h=200, is_container=True),
             Node(id="chip", label="Reviews", kind="rounded_square", x=20, y=820, w=200, h=40, parent="legend"),
             Node(id="chip2", label="People & Staff", kind="rounded_square", x=240, y=820, w=200, h=40, parent="legend"),
             Node(id="c", label="Customer\nPK CustomerId", kind="rectangle", x=0, y=0, w=200, h=100),
             Node(id="r", label="Review\nPK ReviewId\nFK CustomerId", kind="rectangle", x=400, y=0, w=200, h=100)]
    d = Diagram(product="mural", nodes=nodes, edges=[Edge(id="e", source="r", target="c", label="")])
    assert score(d, ER)["passed"], score(d, ER)


def test_er_new_diagram_beside_the_earlier_one():
    """FigJam: the edited diagram generated beside the first one in the same file."""
    nodes, edges = [], []
    for copy, dx in (("old", 0), ("new", 2000)):
        nodes.append(Node(id=f"{copy}-c", label="Customer\nint CustomerId PK", kind="table", x=dx, y=0, w=200, h=200))
    nodes.append(Node(id="new-r", label="Review\nint ReviewId PK\nint CustomerId FK", kind="table", x=2400, y=0, w=200, h=200))
    edges.append(Edge(id="e", source="new-c", target="new-r", label=""))
    d = Diagram(product="figma", nodes=nodes, edges=edges)
    assert score(d, ER)["passed"], score(d, ER)


def test_loose_end_on_a_table_frame_not_the_next_table():
    """Excalidraw: an elbow line ending on a table's bottom edge, the next table's header
    40 units below: the line ends on the table it touches."""
    nodes = [Node(id="emp", label="", kind="rectangle", x=125, y=190, w=390, h=420, is_container=True),
             Node(id="emp-h", label="Employee", kind="rectangle", x=125, y=190, w=390, h=44),
             Node(id="rev", label="", kind="rectangle", x=64, y=650, w=451, h=136, is_container=True),
             Node(id="rev-h", label="Review", kind="rectangle", x=64, y=650, w=451, h=44)]
    assert nearest_node(nodes, (195, 610)) == "emp"


def test_excalidraw_branch_label_beside_an_arrow_inside_a_panel():
    from harness.readback import excalidraw_from_elements
    elements = [
        {"type": "rectangle", "id": "panel", "x": 0, "y": 0, "width": 800, "height": 600},
        {"type": "text", "id": "title", "x": 20, "y": 10, "width": 200, "height": 20, "text": "Request checks"},
        {"type": "diamond", "id": "q", "x": 100, "y": 100, "width": 150, "height": 100, "label": {"text": "Known?"}},
        {"type": "rectangle", "id": "a", "x": 100, "y": 300, "width": 150, "height": 60, "label": {"text": "Next"}},
        {"type": "arrow", "id": "yes", "x": 175, "y": 205, "width": 0, "height": 90, "points": [[0, 0], [0, 90]],
         "endArrowhead": "arrow"},
        {"type": "text", "id": "t-yes", "x": 185, "y": 240, "width": 30, "height": 20, "text": "Yes"},
    ]
    d = excalidraw_from_elements(elements)
    assert d.edges[0].label == "Yes"
    assert d.node("panel").label == "Request checks"


def test_eraser_label_with_a_dash_isnt_a_connection():
    from harness.eraser_dsl import parse
    d = parse('n1 [shape: rectangle, label: "Refund - within 30 days only"]\nq1 [shape: diamond, label: "Bought online?"]\nq1 > n1: Yes')
    assert d.node("n1").label == "Refund - within 30 days only"
    assert [(e.source, e.target) for e in d.edges] == [("q1", "n1")]


def test_figjam_text_lying_on_a_shape_without_text_is_its_label():
    from harness.readback_mcp import figjam_from_file
    def shape(i, name, x, y, w, h):
        return {"id": i, "type": "SHAPE_WITH_TEXT", "shapeType": "SQUARE", "name": name, "characters": "",
                "absoluteBoundingBox": {"x": x, "y": y, "width": w, "height": h}}
    def text(i, chars, x, y, w, h):
        return {"id": i, "type": "TEXT", "characters": chars, "absoluteBoundingBox": {"x": x, "y": y, "width": w, "height": h}}
    page = {"type": "CANVAS", "children": [
        shape("lane", "Design lane", 0, 0, 300, 1000), shape("head", "Design heading background", 0, 0, 300, 60),
        text("ht", "Design", 20, 15, 100, 30), shape("card", "Spec card", 20, 200, 260, 100),
        text("ct", "Write the spec", 30, 220, 240, 30)]}
    d = figjam_from_file({"children": [page]})
    assert d.node("card").label == "Write the spec"
    assert d.node("head").label == "Design"
    assert d.node("lane").label == ""  # a layer name is never shown


def test_tldraw_lines_and_pen_boundaries():
    from harness.readback_mcp import _boxes_as_groups, tldraw_from_shapes
    def geo(i, text, x, y):
        return {"id": i, "type": "geo", "geo": "rectangle", "text": text, "box": [x, y, 200, 100], "parentId": "p"}
    shapes = [geo("a", "Artist", 0, 0), geo("b", "Album", 400, 0), geo("t", "Track", 400, 300),
              {"id": "l1", "type": "line", "text": "", "box": [200, 50, 200, 0], "parentId": "p", "bindings": []},
              # an elbow from Album's bottom to Track's top: only one diagonal of its box joins two shapes
              {"id": "l2", "type": "line", "text": "", "box": [450, 100, 100, 200], "parentId": "p", "bindings": []},
              {"id": "pen", "type": "draw", "text": "", "box": [380, -20, 260, 440], "parentId": "p", "bindings": []}]
    d = _boxes_as_groups(tldraw_from_shapes(shapes))
    assert {(e.source, e.target) for e in d.edges} == {("a", "b"), ("b", "t")}
    assert d.node("pen").is_container


def test_favourable_reading_with_an_earlier_copy_beside():
    """The earlier diagram left beside the edited one: the copy where the database is at the
    bottom is read, not the earlier one."""
    nodes, edges = [], []
    for copy, dx, db_y in (("old", 0, 0), ("new", 2000, 500)):
        nodes += [Node(id=f"{copy}-api", label="API", kind="rectangle", x=dx, y=0, w=100, h=50),
                  Node(id=f"{copy}-auth", label="Auth", kind="rectangle", x=dx + 200, y=200, w=100, h=50),
                  Node(id=f"{copy}-db", label="Database", kind="rectangle", x=dx + 400, y=db_y, w=100, h=50)]
        edges += [Edge(id=f"{copy}-1", source=f"{copy}-api", target=f"{copy}-auth", label=""),
                  Edge(id=f"{copy}-2", source=f"{copy}-auth", target=f"{copy}-db", label="")]
    checklist = {"nodes": {"api": {"all": ["api"]}, "auth": {"all": ["auth"]}, "db": {"all": ["database"]}},
                 "edges": [["api", "auth"], ["auth", "db"]], "below": [["db", "all"]]}
    result = score(Diagram(product="figma", nodes=nodes, edges=edges), checklist)
    assert result["passed"], result


def test_lane_header_naming_two_roles_is_the_first_ones():
    """A header "Reviewer (usually the team lead)" makes a Reviewer lane, not a lead's lane too."""
    lanes = {"lead": {"all": ["team lead|(?<![a-z0-9])tl(?![a-z0-9])"]}, "reviewer": {"all": ["reviewer"]}}
    checklist = {"nodes": {"close": {"all": ["close the ticket"], "lane": "lead"}}, "edges": [], "lanes": lanes,
                 "handoffs": []}
    nodes = [Node(id="lead-lane", label="", kind="rectangle", x=0, y=0, w=2000, h=200, is_container=True),
             Node(id="lead-head", label="Team lead", kind="rectangle", x=10, y=10, w=200, h=180),
             Node(id="rev-lane", label="", kind="rectangle", x=0, y=220, w=2000, h=200, is_container=True),
             Node(id="rev-head", label="Reviewer (usually the team lead)", kind="rectangle", x=10, y=230, w=200, h=180),
             Node(id="close", label="Approve, close the ticket", kind="rectangle", x=600, y=260, w=200, h=80)]
    assert "close isn't in lane lead" in score(Diagram(product="x", nodes=nodes), checklist)["lane_problems"]


def test_a_lane_header_isnt_one_of_its_steps():
    """"Operations" names the lane; it doesn't stand for the operations step it should hold."""
    lanes = {"ops": {"all": ["operations"]}}
    checklist = {"nodes": {"deploy": {"all": ["deploy|operations"], "lane": "ops"}}, "edges": [], "lanes": lanes,
                 "handoffs": []}
    nodes = [Node(id="lane", label="", kind="rectangle", x=0, y=0, w=2000, h=200, is_container=True),
             Node(id="head", label="Operations", kind="rectangle", x=10, y=10, w=200, h=180)]
    assert score(Diagram(product="x", nodes=nodes), checklist)["missing_steps"] == ["deploy"]


def test_key_fix_applies_only_to_the_frozen_value_it_fixes(tmp_path, monkeypatch):
    import json
    import pytest
    from harness import keyfixes
    (tmp_path / "e").mkdir()
    fix = {"id": "k", "date": "d", "task": "t", "turns": [1], "node": "a", "field": "all", "was": ["x"], "value": ["x|y"],
           "why": "w"}
    (tmp_path / "e" / "key-fixes.json").write_text(json.dumps({"fixes": [fix]}))
    monkeypatch.setattr(keyfixes, "EDITIONS", tmp_path)
    monkeypatch.setattr(keyfixes, "private_file", lambda e: tmp_path / "none.json")
    task = {"turns": [{"checklist": {"nodes": {"a": {"all": ["x"]}}}}]}
    assert keyfixes.apply("t", task, "e")["turns"][0]["checklist"]["nodes"]["a"]["all"] == ["x|y"]
    assert task["turns"][0]["checklist"]["nodes"]["a"]["all"] == ["x"]  # the frozen task is left alone
    assert keyfixes.apply("t", task, None) is task  # no edition: no fixes
    task["turns"][0]["checklist"]["nodes"]["a"]["all"] = ["z"]
    with pytest.raises(SystemExit):
        keyfixes.apply("t", task, "e")


def test_a_blank_picture_isnt_judged():
    import io
    from PIL import Image, ImageDraw
    from harness.judge import unusable
    blank = Image.new("RGB", (400, 300), (254, 254, 254))
    ImageDraw.Draw(blank).rectangle((0, 0, 399, 299), outline=(225, 225, 225))  # a thin frame, as Miro's page has
    drawn = blank.copy()
    ImageDraw.Draw(drawn).text((100, 100), "Gateway", fill=(30, 30, 30))
    as_png = lambda im: (lambda b: (im.save(b, "PNG"), b.getvalue())[1])(io.BytesIO())
    assert unusable(as_png(blank))
    assert unusable(as_png(drawn)) is None


def test_a_stand_alone_panel_naming_two_steps_doesnt_connect_them():
    """Endings that point to a "what next" panel in words, with no arrows: the panel's title
    ("if you don't qualify") naming the ending too doesn't make the connection."""
    checklist = {"nodes": {"q": {"all": ["employee\\?"]}, "no": {"all": ["don.?t qualify"], "multi": True},
                           "next": {"all": ["universal credit"], "multi": True}},
                 "edges": [["q", "no"], ["no", "next"]], "may_merge": [["no", "next"]]}
    nodes = [Node(id="q", label="Are you an employee?", kind="diamond", x=0, y=0, w=100, h=60),
             Node(id="end", label="You don't qualify", kind="rectangle", x=200, y=0, w=100, h=60),
             Node(id="panel", label="If you don't qualify: claim Universal Credit", kind="rectangle", x=0, y=300, w=300, h=60)]
    d = Diagram(product="x", nodes=nodes, edges=[Edge(id="e", source="q", target="end", label="No")])
    assert "no -> next" in score(d, checklist)["missing_connections"]
    d.edges.append(Edge(id="f", source="end", target="panel", label=""))
    assert score(d, checklist)["passed"]


def test_lucid_lanes_get_their_own_bands_in_the_order_drawn():
    """Lucid gives every lane the pool's box; each lane is the band its steps sit in, whatever
    its title key (keys stay put when the lanes are reordered)."""
    from harness.readback_mcp import lucid_from_regions
    areas = [{"key": "Primary_0", "text": "Team lead"}, {"key": "Primary_1", "text": "Developer"}]
    pool = {"BlockClass": "AdvancedSwimLaneBlock", "BoundingBox": "x: 0, y: 0, w: 1000, h: 300",
            "RowHeights": "[100, 200]", "ColumnWidths": "[900]", "TextAreas": areas}

    def box(x, y):
        return {"properties": {"BoundingBox": f"x: {x}, y: {y}, w: 100, h: 50"}}
    nodes = [{"id": "L", "label": "Team lead", "childrenIds": ["a"], "properties": pool},
             {"id": "L-1", "label": "Developer", "rowSubsectionId": "Primary_1", "childrenIds": ["b"], "properties": pool},
             {"id": "a", "label": "Triage the bug", **box(200, 150)},   # the lead's lane drawn second
             {"id": "b", "label": "Fix it", **box(400, 20)}]
    d = lucid_from_regions([{"flowcharts": [{"nodes": nodes, "edges": []}]}])
    assert d.node("L").box() == (0, 100, 1000, 300)
    assert d.node("L-1").box() == (0, 0, 1000, 100)
    from harness.score import ancestors, containers
    assert ancestors("b", containers(d, by_center=True)) == ["L-1"]
