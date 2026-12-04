"""The checks the private tasks use (swimlanes, deletions and renames, timelines, note
clusters), on made-up diagrams: the private tasks themselves are never in the repository."""

from harness.graph import Diagram, Edge, Node
from harness.score import adjusted_rand, score


def diagram(nodes, edges=()):
    d = Diagram(product="test")
    for n in nodes:
        n = dict(n)
        d.nodes.append(Node(id=n.pop("id"), label=n.pop("label"), **n))
    d.edges = [Edge(id=f"e{i}", source=a, target=b, label=label) for i, (a, b, label) in enumerate(edges)]
    return d


def box(x, y, w=100, h=50):
    return {"x": x, "y": y, "w": w, "h": h}


# ---------------------------------------------------------------- swimlanes

LANES = {"lead": {"all": ["lead"]}, "dev": {"all": ["developer"]}, "ops": {"all": ["operations|ops"]}}
SWIM = {
    "nodes": {"triage": {"all": ["triage"], "lane": "lead"}, "fix": {"all": ["fix"], "lane": "dev"},
              "deploy": {"all": ["deploy"], "lane": "ops"}},
    "edges": [["triage", "fix"], ["fix", "deploy"]],
    "lanes": LANES, "handoffs": [["lead", "dev"], ["dev", "ops"]],
}


def swimlane(order=("lead", "dev", "ops"), misplace=False):
    titles = {"lead": "Team lead", "dev": "Developer", "ops": "Operations"}
    steps = {"lead": ("t", "Triage the bug"), "dev": ("f", "Fix it"), "ops": ("d", "Deploy")}
    nodes = []
    for row, lane in enumerate(order):
        nodes.append({"id": lane, "label": titles[lane], "is_container": True, **box(0, row * 200, 900, 180)})
        sid, text = steps[lane]
        lane_of_step = "ops" if (misplace and lane == "dev") else lane
        nodes.append({"id": sid, "label": text, "parent": lane_of_step, **box(300, row * 200 + 60)})
    return diagram(nodes, [("t", "f", ""), ("f", "d", "")])


def test_swimlane_passes_and_catches_misplaced_steps():
    assert score(swimlane(), SWIM)["passed"]
    result = score(swimlane(misplace=True), SWIM)
    assert not result["passed"] and "fix isn't in lane dev" in result["lane_problems"]


def test_lane_that_must_come_first():
    spec = {**SWIM, "top_lane": "ops"}
    assert not score(swimlane(), spec)["passed"]
    assert score(swimlane(order=("ops", "lead", "dev")), spec)["passed"]


# ---------------------------------------------------------------- deletions and renames

TREE = [{"id": "q", "label": "Which do you need?"}, {"id": "a", "label": "Option A"}, {"id": "b", "label": "Option B"}]


def test_deleted_branch_and_renamed_option():
    spec = {"nodes": {"q": {"all": ["need"]}, "a": {"all": ["option a"]}}, "edges": [["q", "a"]],
            "absent": {"b": {"all": ["option b"]}}, "texts": ["faster route"], "no_texts": ["slow route"]}
    renamed = diagram(TREE[:2], [("q", "a", "Faster route")])
    assert score(renamed, spec)["passed"]
    still_there = diagram(TREE, [("q", "a", "Faster route"), ("q", "b", "")])
    assert "b should be gone" in score(still_there, spec)["wording_problems"]
    old_name = diagram(TREE[:2], [("q", "a", "Slow route")])
    assert not score(old_name, spec)["passed"]


# ---------------------------------------------------------------- timelines

MILESTONES = {"timeline": [{"label": "kick.?off", "date": "2025-01-06|jan\\w* 6"},
                           {"label": "beta", "date": "2025-03-03|mar\\w* 3"},
                           {"label": "launch", "date": "2025-06-02|jun\\w* 2"}]}


def test_timeline_dates_in_the_shapes_or_on_an_axis():
    together = diagram([{"id": "k", "label": "Kickoff\n2025-01-06", **box(0, 0)},
                        {"id": "b", "label": "Beta\nMar 3", **box(200, 0)},
                        {"id": "l", "label": "Launch\nJune 2, 2025", **box(400, 0)}])
    assert score(together, MILESTONES)["passed"]
    axis = diagram([{"id": "k", "label": "Kickoff", **box(0, 0)}, {"id": "kd", "label": "Jan 6", **box(0, 80)},
                    {"id": "b", "label": "Beta", **box(200, 0)}, {"id": "bd", "label": "Mar 3", **box(200, 80)},
                    {"id": "l", "label": "Launch", **box(400, 0)}, {"id": "ld", "label": "Jun 2", **box(400, 80)}])
    assert score(axis, MILESTONES)["passed"]


def test_timeline_out_of_order_or_undated():
    swapped = diagram([{"id": "k", "label": "Kickoff 2025-01-06", **box(0, 0)},
                       {"id": "b", "label": "Beta 2025-03-03", **box(400, 0)},
                       {"id": "l", "label": "Launch 2025-06-02", **box(200, 0)}])
    assert score(swapped, MILESTONES)["position_problems"]
    undated = diagram([{"id": "k", "label": "Kickoff 2025-01-06", **box(0, 0)}, {"id": "b", "label": "Beta", **box(200, 0)},
                       {"id": "l", "label": "Launch 2025-06-02", **box(400, 0)}])
    assert score(undated, MILESTONES)["missing_dates"] == ["beta"]


# ---------------------------------------------------------------- note clusters

NOTES = [("Where is my parcel", "shipping"), ("Parcel still not here", "shipping"), ("Tracking link broken", "shipping"),
         ("Refund not received", "money"), ("Charged twice", "money"), ("Need an invoice copy", "money")]
CLUSTERS = {"clusters": {"notes": [{"text": t, "group": g} for t, g in NOTES]}}


def test_notes_grouped_in_sections():
    nodes = [{"id": "s1", "label": "Delivery", "is_container": True, **box(0, 0, 400, 400)},
             {"id": "s2", "label": "Payments", "is_container": True, **box(500, 0, 400, 400)}]
    for i, (text, group) in enumerate(NOTES):
        nodes.append({"id": f"n{i}", "label": text, "parent": "s1" if group == "shipping" else "s2",
                      **box(20 if group == "shipping" else 520, 40 + (i % 3) * 100)})
    result = score(diagram(nodes), CLUSTERS)
    assert result["passed"] and result["agreement"] == 1.0


def test_notes_grouped_by_proximity_with_titles_and_a_mistake():
    nodes = [{"id": "t1", "label": "Delivery", **box(0, -80)}, {"id": "t2", "label": "Payments", **box(1000, -80)}]
    for i, (text, group) in enumerate(NOTES):
        x = 0 if group == "shipping" else 1000
        nodes.append({"id": f"n{i}", "label": text, **box(x, (i % 3) * 60)})
    assert score(diagram(nodes), CLUSTERS)["passed"]
    nodes[-1] = {"id": "n5", "label": NOTES[5][0], **box(0, 180)}  # an invoice note among the deliveries
    result = score(diagram(nodes), CLUSTERS)
    assert not result["passed"] and result["agreement"] < 0.8


def test_adjusted_rand():
    assert adjusted_rand("aabb", "xxyy") == 1.0
    assert adjusted_rand("aabb", "xyxy") < 0


def test_timeline_in_rows():
    """A timeline wrapped onto rows, or snaking back and forth, reads in order."""
    six = {"timeline": [{"label": f"m{i}", "date": f"d{i}"} for i in range(6)]}
    def at(order):
        return diagram([{"id": f"n{i}", "label": f"m{i} d{i}", **box(x, y)} for i, (x, y) in enumerate(order)])
    wrapped = at([(0, 0), (200, 0), (400, 0), (0, 150), (200, 150), (400, 150)])
    snake = at([(0, 0), (200, 0), (400, 0), (400, 150), (200, 150), (0, 150)])
    shuffled = at([(0, 0), (400, 0), (200, 0), (400, 150), (200, 150), (0, 150)])
    assert score(wrapped, six)["passed"] and score(snake, six)["passed"]
    assert score(shuffled, six)["position_problems"]


def test_clusters_as_titled_columns_or_finer_groups():
    """Columns under titles, close together, with no frame; a finer split of the same needs."""
    cols = [{"id": "ts", "label": "Shipping", **box(0, 0)}, {"id": "tm", "label": "Money", **box(170, 0)}]
    for k, (t, g) in enumerate(NOTES):
        cols.append({"id": f"n{k}", "label": t, **box(0 if g == "shipping" else 170, 70 + 70 * (k % 3))})
    assert score(diagram(cols), CLUSTERS)["passed"]
    finer = [{"id": f"g{k}", "label": f"Need {k}", "is_container": True, **box(400 * k, 0)} for k in range(4)]
    for k, (t, g) in enumerate(NOTES):  # shipping split 2+1, money split 2+1
        finer.append({"id": f"n{k}", "label": t, "parent": f"g{[0, 0, 1, 2, 2, 3][k]}", **box(400 * [0, 0, 1, 2, 2, 3][k] + 10, 10 + 70 * k)})
    assert score(diagram(finer), CLUSTERS)["passed"]
    mixed = [n if not n["id"].startswith("n") else {**n, "parent": "g0" if n["id"] in ("n0", "n3") else n["parent"]} for n in finer]
    assert not score(diagram(mixed), CLUSTERS)["passed"]


def test_clusters_as_rows_titled_on_the_left():
    """Each group a row of notes, with its title as a note of its own at the row's start."""
    rows = [{"id": "ts", "label": "Shipping", **box(0, 0)}, {"id": "tm", "label": "Money", **box(0, 150)}]
    for k, (t, g) in enumerate(NOTES):
        rows.append({"id": f"n{k}", "label": t, **box(170 * (1 + k % 3), 0 if g == "shipping" else 150)})
    assert score(diagram(rows), CLUSTERS)["passed"]


def test_clusters_as_blocks_with_a_title_note_in_the_corner():
    blocks = [{"id": "ts", "label": "Shipping", **box(0, 0)}, {"id": "tm", "label": "Money", **box(600, 0)}]
    spots = [(120, 0), (0, 70), (120, 70)]
    for k, (t, g) in enumerate(NOTES):
        x, y = spots[k % 3]
        blocks.append({"id": f"n{k}", "label": t, **box(x + (0 if g == "shipping" else 600), y)})
    assert score(diagram(blocks), CLUSTERS)["passed"]


def test_lanes_drawn_as_plain_bands_with_a_header_box():
    """Untitled rectangles across the board, each with its name in a box at its left edge,
    the steps on top, all in one frame."""
    nodes = [{"id": "f", "label": "Board", "is_container": True, **box(0, 0, 1000, 400)}]
    for k, lane in enumerate(("Team lead", "Developer", "Operations")):
        nodes += [{"id": f"band{k}", "label": "", "parent": "f", **box(10, 10 + 120 * k, 900, 110)},
                  {"id": f"head{k}", "label": lane, "parent": "f", **box(10, 10 + 120 * k, 100, 110)}]
    spots = {"t": ("Triage the bug", 0, 200), "x": ("Fix it", 1, 400), "d": ("Deploy", 2, 600)}
    for sid, (label, k, x) in spots.items():
        nodes.append({"id": sid, "label": label, "parent": "f", **box(x, 40 + 120 * k)})
    d = diagram(nodes, [("t", "x", ""), ("x", "d", "")])
    assert score(d, SWIM)["passed"], score(d, SWIM)
    nodes[-2] = {**nodes[-2], "y": 40 + 120 * 2 + 20, "x": 700}  # the fix drawn in the ops band
    assert "fix isn't in lane dev" in score(diagram(nodes, [("t", "x", ""), ("x", "d", "")]), SWIM)["lane_problems"]


def test_moved_branch_old_connection_must_be_gone():
    spec = {"nodes": {"q": {"all": ["need"]}, "a": {"all": ["option a"]}, "s": {"all": ["sub"]}},
            "edges": [["q", "s"], ["s", "a"]], "gone_edges": [["q", "a"]]}
    moved = diagram(TREE[:2] + [{"id": "s", "label": "Sub question"}], [("q", "s", ""), ("s", "a", "")])
    assert score(moved, spec)["passed"]
    both = diagram(TREE[:2] + [{"id": "s", "label": "Sub question"}], [("q", "s", ""), ("s", "a", ""), ("q", "a", "")])
    result = score(both, spec)
    assert not result["passed"] and result["extra_connections"] == ["q -> a"]


PHASED = {"timeline": MILESTONES["timeline"],
          "phases": [{"label": "planning", "members": [0]}, {"label": "release", "members": [1, 2]}]}


def test_timeline_phases_as_sections_or_titled_bands():
    in_sections = diagram([{"id": "p", "label": "Planning", "is_container": True, **box(0, 0, 150, 120)},
                           {"id": "r", "label": "Release", "is_container": True, **box(160, 0, 400, 120)},
                           {"id": "k", "label": "Kickoff 2025-01-06", "parent": "p", **box(10, 40)},
                           {"id": "b", "label": "Beta 2025-03-03", "parent": "r", **box(170, 40)},
                           {"id": "l", "label": "Launch 2025-06-02", "parent": "r", **box(400, 40)}])
    assert score(in_sections, PHASED)["passed"]
    bands = diagram([{"id": "p", "label": "", **box(0, 0, 150, 120)}, {"id": "pt", "label": "Planning", **box(5, 2, 80, 20)},
                     {"id": "r", "label": "Release phase", **box(160, 0, 400, 120)},
                     {"id": "k", "label": "Kickoff 2025-01-06", **box(10, 40)},
                     {"id": "b", "label": "Beta 2025-03-03", **box(170, 40)},
                     {"id": "l", "label": "Launch 2025-06-02", **box(400, 40)}])
    assert score(bands, PHASED)["passed"]
    loose = diagram([{"id": "r", "label": "Release", **box(160, 0, 400, 120)},
                     {"id": "k", "label": "Kickoff 2025-01-06", **box(10, 40)},
                     {"id": "b", "label": "Beta 2025-03-03", **box(170, 40)},
                     {"id": "l", "label": "Launch 2025-06-02", **box(600, 40)}])
    result = score(loose, PHASED)
    assert not result["passed"] and len(result["group_problems"]) == 2


def test_clusters_after_a_merge_no_finer_split_and_the_new_title():
    merged = {"clusters": {"notes": [{"text": t, "group": "all"} for t, _ in NOTES], "exact": True}, "texts": ["everything"]}
    one = [{"id": "g", "label": "Everything", "is_container": True, **box(0, 0, 900, 600)}]
    one += [{"id": f"n{k}", "label": t, "parent": "g", **box(10 + 120 * k, 50)} for k, (t, _) in enumerate(NOTES)]
    assert score(diagram(one), merged)["passed"]
    two = [{"id": "g", "label": "Everything", "is_container": True, **box(0, 0, 900, 600)},
           {"id": "h", "label": "More", "is_container": True, **box(0, 700, 900, 600)}]
    two += [{"id": f"n{k}", "label": t, "parent": "g" if k < 3 else "h", **box(10 + 120 * k, 50)} for k, (t, _) in enumerate(NOTES)]
    assert not score(diagram(two), merged)["passed"]
    renamed = [dict(n, label="All of it") if n["id"] == "g" else n for n in one]
    assert score(diagram(renamed), merged)["wording_problems"]


def test_branches_labelled_by_answer_boxes():
    spec = {"nodes": {"q": {"all": ["need"]}, "a": {"all": ["option a"]}, "b": {"all": ["option b"]}},
            "edges": [["q", "a"], ["q", "b"]], "labelled_branches": ["q"]}
    boxes = diagram(TREE + [{"id": "y", "label": "Yes"}, {"id": "n", "label": "No"}],
                    [("q", "y", ""), ("y", "a", ""), ("q", "n", ""), ("n", "b", "")])
    assert score(boxes, spec)["passed"]
    bare = diagram(TREE, [("q", "a", ""), ("q", "b", "")])
    assert score(bare, spec)["unlabelled_branches"] == ["q"]


def test_clusters_a_note_inside_a_longer_one_takes_its_own_shape():
    spec = {"clusters": {"notes": [{"text": "I lost my card", "group": "lost"},
                                   {"text": "What should I do if I lost my card?", "group": "lost"},
                                   {"text": "Where is my parcel", "group": "ship"}]}}
    g = [{"id": "a", "label": "Lost", "is_container": True, **box(0, 0, 400, 400)},
         {"id": "b", "label": "Shipping", "is_container": True, **box(500, 0, 400, 400)}]
    notes = [{"id": "long", "label": "What should I do if I lost my card?", "parent": "a", **box(10, 50)},
             {"id": "short", "label": "I lost my card", "parent": "a", **box(10, 150)},
             {"id": "p", "label": "Where is my parcel", "parent": "b", **box(510, 50)}]
    result = score(diagram(g + notes), spec)
    assert result["passed"] and result["steps_found"] == "3/3"
