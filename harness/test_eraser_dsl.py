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


def test_erd_entities_attributes_and_relationships():
    from harness.eraser_dsl import parse_erd
    d = parse_erd("users [icon: user] {\n  id string pk\n  teamId string fk\n}\nteams {\n id string pk\n}\n"
                  "users.teamId > teams.id\nusers <> roles")
    labels = {n.id: n.label for n in d.nodes}
    assert labels["users"] == "users\nid string pk\nteamId string fk" and labels["teams"] == "teams\nid string pk"
    assert edges(d) == [("users", "teams", ""), ("users", "roles", "")]


def test_sequence_messages_in_order():
    from harness.eraser_dsl import parse_sequence
    d = parse_sequence('Web App [icon: monitor] > DB: Start transaction\nopt [label: if complete] {\n'
                       '  DB < Server: "Done: ok"\n}\nactivate DB\nClient [label: "API: v2"]')
    assert [(e.source, e.target, e.label, e.order) for e in d.edges] == [
        ("Web App", "DB", "Start transaction", 0), ("Server", "DB", "Done: ok", 1)]
    assert {n.id: n.label for n in d.nodes}["Client"] == "API: v2"


def test_sequence_labels_with_hyphens_and_directives():
    from harness.eraser_dsl import parse_sequence
    d = parse_sequence('autoNumber on\nbrowser [label: "User-Agent (browser)", icon: globe]\n'
                       'client > browser: Redirect\nbrowser --> authz: Request')
    assert {n.id: n.label for n in d.nodes} == {"browser": "User-Agent (browser)", "client": "client", "authz": "authz"}
    assert [(e.source, e.target) for e in d.edges] == [("client", "browser"), ("browser", "authz")]
