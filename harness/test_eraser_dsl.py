"""Eraser's flowchart language, read from the examples in its documentation."""

from harness.eraser_dsl import parse


def edges(diagram):
    return [(e.source, e.target, e.label) for e in diagram.edges]


def test_nodes_properties_and_labels():
    d = parse('Start [shape: oval]\nStart_A [label: "Step 1: triage"]\nCheck? [shape: diamond]')
    assert [(n.id, n.label, n.is_decision) for n in d.nodes] == [
        ("Start", "Start", False), ("Start_A", "Step 1: triage", False), ("Check?", "Check?", True)]


def test_connections_labels_branches_and_chains():
    d = parse("Issue > Bug: Triage\nIssue > Bug, Feature\nIssue > Bug > Duplicate?\nA < B")
    assert edges(d) == [("Issue", "Bug", "Triage"), ("Issue", "Bug", ""), ("Issue", "Feature", ""),
                        ("Issue", "Bug", ""), ("Bug", "Duplicate?", ""), ("B", "A", "")]


def test_groups_are_containers():
    d = parse("direction down\nLoop {\n  Issue1, Issue2\n  Issue3\n}\nOuter [color: blue] {\n Inner {\n  X\n }\n}\nLoop > X")
    steps = {n.id: n.parent for n in d.nodes if not n.is_container}
    assert steps == {"Issue1": "Loop", "Issue2": "Loop", "Issue3": "Loop", "X": "Inner"}
    assert {n.id: n.parent for n in d.nodes if n.is_container} == {"Loop": None, "Outer": None, "Inner": "Outer"}
    assert edges(d) == [("Loop", "X", "")]


def test_definition_after_use_and_comments():
    d = parse("Within 30 days? > Decline: No // the no branch\nWithin 30 days? [shape: diamond]")
    assert d.nodes[0].is_decision and edges(d) == [("Within 30 days?", "Decline", "No")]
