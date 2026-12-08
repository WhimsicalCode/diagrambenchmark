"""The geometric layout checks find what's drawn, and only that."""

from harness.geometry import check


def shape(sid, x, y, w=160, h=60):
    return {"id": sid, "box": [x, y, x + w, y + h]}


def arrow(cid, points, source=None, target=None, label_box=None):
    return {"id": cid, "points": points, "source": source, "target": target, "label_box": label_box}


def test_connector_through_a_third_shape():
    g = {"shapes": [shape("a", 0, 0), shape("b", 0, 130), shape("c", 0, 260)],
         "connectors": [arrow("ac", [[80, 60], [80, 260]], "a", "c")]}
    assert check(g)["through"] == [["ac", "b"]]


def test_unbound_arrow_ends_are_inferred():
    g = {"shapes": [shape("a", 0, 0), shape("b", 0, 130)],
         "connectors": [arrow("ab", [[80, 66], [80, 124]])]}
    assert check(g)["connector_through_shape"] == 0


def test_arrow_between_overlapping_shapes_isnt_through_its_own_end():
    g = {"shapes": [shape("d", 0, 0), shape("e", 60, 40)],
         "connectors": [arrow("de", [[100, 50], [110, 45]])]}
    result = check(g)
    assert result["connector_through_shape"] == 0 and result["overlapping_shapes"] == 1


def test_crossing_and_label_on_shape():
    g = {"shapes": [shape("a", 0, 0), shape("b", 300, 0), shape("c", 0, 200), shape("d", 300, 200)],
         "connectors": [arrow("ad", [[160, 60], [300, 200]], "a", "d"),
                        arrow("bc", [[300, 60], [160, 200]], "b", "c", label_box=[10, 10, 40, 25])]}
    result = check(g)
    assert result["crossings"] == 1 and result["label_overlaps"] == 1


def test_text_cut_off():
    g = {"shapes": [{"id": "a", "box": [0, 0, 100, 40], "text_box": [-30, 10, 130, 30]}], "connectors": []}
    assert check(g)["cut_off"] == ["a"]


def test_text_covered_by_another_shape():
    g = {"shapes": [{"id": "b", "box": [0, 0, 160, 60], "text_box": [40, 22, 120, 38]},
                    {"id": "c", "box": [80, 30, 240, 90], "text_box": [130, 52, 190, 68]}], "connectors": []}
    assert check(g)["cut_off"] == ["b"]


def test_loose_arrow_end_on_a_group_border_points_at_the_group():
    from harness.graph import Node, nearest_node
    group = Node(id="g", label="", kind="rectangle", x=0, y=100, w=300, h=400, is_container=True)
    first = Node(id="a", label="A", kind="rectangle", x=20, y=120, w=260, h=100)
    outside = Node(id="b", label="B", kind="rectangle", x=400, y=60, w=100, h=40)
    assert nearest_node([group, first, outside], (150, 100)) == "g"  # on the border, short of A
    assert nearest_node([group, first, outside], (150, 120)) == "a"  # touching A
    assert nearest_node([group, first, outside], (450, 105)) == "b"  # near B, not in the group


def test_a_plain_rectangle_holding_shapes_is_a_container():
    from harness.geometry import check
    lane = {"id": "lane", "box": [0, 0, 1000, 150]}
    a, b = {"id": "a", "box": [50, 40, 210, 100]}, {"id": "b", "box": [600, 40, 760, 100]}
    below = {"id": "c", "box": [50, 300, 210, 360]}
    arrow = {"id": "e", "source": "a", "target": "c", "points": [[130, 100], [130, 300]]}  # leaves the lane
    result = check({"shapes": [lane, a, b, below], "connectors": [arrow]})
    assert result["connector_through_shape"] == 0 and result["overlapping_shapes"] == 0


def test_a_thin_divider_is_not_a_shape():
    from harness.geometry import check
    divider = {"id": "else", "box": [60, 420, 1200, 428]}
    condition = {"id": "cond", "box": [70, 426, 220, 446]}
    assert check({"shapes": [divider, condition], "connectors": []})["overlapping_shapes"] == 0


def test_text_struck_through_by_a_line():
    from harness.geometry import check
    a, b = {"id": "a", "box": [0, 0, 160, 60]}, {"id": "b", "box": [0, 200, 160, 260]}
    arrow = {"id": "e", "source": "a", "target": "b", "points": [[80, 60], [80, 200]]}
    on_line = {"id": "t", "box": [50, 120, 110, 140], "text_box": [50, 120, 110, 140], "free_text": True}
    beside = {"id": "u", "box": [90, 120, 150, 140], "text_box": [90, 120, 150, 140], "free_text": True}
    assert check({"shapes": [a, b, on_line], "connectors": [arrow]})["label_overlaps"] == 1
    assert check({"shapes": [a, b, beside], "connectors": [arrow]})["label_overlaps"] == 0


def test_a_line_through_a_box_is_not_also_struck_text():
    from harness.geometry import check
    a, b = {"id": "a", "box": [0, 0, 160, 60]}, {"id": "b", "box": [0, 300, 160, 360]}
    middle = {"id": "m", "box": [0, 150, 160, 210], "text_box": [40, 170, 120, 190]}
    arrow = {"id": "e", "source": "a", "target": "b", "points": [[80, 60], [80, 300]]}
    result = check({"shapes": [a, b, middle], "connectors": [arrow]})
    assert result["connector_through_shape"] == 1 and result["label_overlaps"] == 0
