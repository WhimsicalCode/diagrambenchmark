"""The scorer passes correct diagrams drawn in different ways and fails broken ones.

    uv run -m pytest harness
"""

import json
from pathlib import Path

from harness.graph import Diagram, Edge, Node
from harness.score import score

CHECKLIST = json.loads((Path(__file__).parent.parent / "diagram-agent/tasks/spike-refund-flowchart.json")
                       .read_text())["checklist"]


def flowchart(steps, arrows):
    """steps: {id: label}, ids ending in "?" are decisions; arrows: (from, to, label)."""
    nodes = [Node(id=i, label=label, x=0, y=n * 100, w=100, h=50, is_decision=i.endswith("?"))
             for n, (i, label) in enumerate(steps.items())]
    edges = [Edge(id=f"e{n}", source=a, target=b, label=label) for n, (a, b, label) in enumerate(arrows)]
    return Diagram(product="test", nodes=nodes, edges=edges)


STEPS = {
    "req": "Customer submits refund request", "d30?": "Order within 30 days?",
    "dec": "Support declines request", "mail": "Support emails customer",
    "ret?": "Item returned?", "lab": "Support sends return label", "wait": "Wait for item to arrive",
    "fin": "Finance issues refund", "conf": "Support emails customer a confirmation",
}
ARROWS = [
    ("req", "d30?", ""), ("d30?", "dec", "No"), ("dec", "mail", ""), ("d30?", "ret?", "Yes"),
    ("ret?", "lab", "No"), ("lab", "wait", ""), ("wait", "fin", ""), ("ret?", "fin", "Yes"),
    ("fin", "conf", ""),
]


def test_correct_diagram_passes():
    assert score(flowchart(STEPS, ARROWS), CHECKLIST)["passed"]


def test_merged_steps_pass():
    steps = {k: v for k, v in STEPS.items() if k != "mail"}
    steps["dec"] = "Decline request and email customer"
    arrows = [a for a in ARROWS if "mail" not in a[:2]]
    assert score(flowchart(steps, arrows), CHECKLIST)["passed"]


def test_added_merge_step_passes():
    steps = {**STEPS, "recv": "Item received"}
    arrows = [a for a in ARROWS if a[:2] not in (("wait", "fin"), ("ret?", "fin"))]
    arrows += [("wait", "recv", ""), ("ret?", "recv", "Yes"), ("recv", "fin", "")]
    assert score(flowchart(steps, arrows), CHECKLIST)["passed"]


def test_end_shape_naming_the_refund_passes():
    steps = {**STEPS, "end": "Refund complete"}
    arrows = ARROWS + [("conf", "end", "")]
    result = score(flowchart(steps, arrows), CHECKLIST)
    assert result["passed"]
    assert result["mapping"]["refund"][0] == "fin"


def test_missing_arrow_fails():
    result = score(flowchart(STEPS, [a for a in ARROWS if a[:2] != ("ret?", "fin")]), CHECKLIST)
    assert not result["passed"] and "item_returned -> refund" in result["missing_connections"]


def test_unlabelled_branches_fail():
    arrows = [(a, b, "" if a == "d30?" else label) for a, b, label in ARROWS]
    result = score(flowchart(STEPS, arrows), CHECKLIST)
    assert not result["passed"] and result["unlabelled_branches"] == ["within_30_days"]


def test_missing_step_fails():
    steps = {k: v for k, v in STEPS.items() if k != "lab"}
    arrows = [a for a in ARROWS if "lab" not in a[:2]] + [("ret?", "wait", "No")]
    result = score(flowchart(steps, arrows), CHECKLIST)
    assert not result["passed"] and result["missing_steps"] == ["return_label"]


def test_skipping_a_named_step_fails():
    arrows = [a for a in ARROWS if a[:2] != ("ret?", "fin")] + [("ret?", "conf", "Yes")]
    result = score(flowchart(STEPS, arrows), CHECKLIST)
    assert not result["passed"] and "item_returned -> refund" in result["missing_connections"]


def test_wrong_branch_fails():
    arrows = [(a, "fin" if (a, b) == ("d30?", "dec") else b, label) for a, b, label in ARROWS]
    assert not score(flowchart(STEPS, arrows), CHECKLIST)["passed"]


def test_excalidraw_checkpoint_is_restored_in_both_result_formats():
    from harness.readback import excalidraw_from_transcript
    box = '{"type":"rectangle","id":"%s","x":%d,"y":0,"width":100,"height":50,"label":{"text":"%s"}}'
    for result in ('{"checkpointId":"abc123def456"}', 'Diagram displayed! Checkpoint id: "abc123def456".'):
        calls = [{"name": "mcp__excalidraw__create_view", "is_error": False, "result": result,
                  "input": {"elements": "[" + box % ("a", 0, "First") + "]"}},
                 {"name": "mcp__excalidraw__create_view", "is_error": False, "result": "{}",
                  "input": {"elements": '[{"type":"restoreCheckpoint","id":"abc123def456"},' + box % ("b", 200, "Second") + "]"}}]
        diagram = excalidraw_from_transcript(calls)
        assert [n.label for n in diagram.nodes] == ["First", "Second"] and not diagram.notes


def test_invisible_arrows_dont_count():
    from harness.readback import excalidraw_from_elements
    elements = [
        {"type": "diamond", "id": "d", "x": 0, "y": 0, "width": 100, "height": 80, "label": {"text": "OK?"}},
        {"type": "rectangle", "id": "y", "x": 0, "y": 200, "width": 100, "height": 50, "label": {"text": "Go"}},
        {"type": "arrow", "id": "a", "x": 50, "y": 80, "points": [[0, 0], [0, 120]], "label": {"text": "Yes"},
         "startBinding": {"elementId": "d"}, "endBinding": {"elementId": "y"}},
        {"type": "arrow", "id": "ghost", "x": 100, "y": 40, "points": [[0, 0], [0, 0]], "opacity": 0},
    ]
    assert [e.id for e in excalidraw_from_elements(elements).edges] == ["a"]


def test_reply_saved_by_the_client_is_read_in_full(tmp_path):
    from harness.transcript import tool_calls
    (tmp_path / "mcp-drawio-create_diagram-1.txt").write_text('[{"type": "text", "text": "<mxGraphModel/>"}]')
    events = [
        {"message": {"content": [{"type": "tool_use", "id": "t1", "name": "mcp__drawio__create_diagram", "input": {}}]}},
        {"message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content":
            "Error: result (96,514 characters) exceeds maximum allowed tokens. Output has been saved to "
            "/gone/tool-results/mcp-drawio-create_diagram-1.txt. Format: JSON array"}]}},
    ]
    call = tool_calls(events, saved_dir=tmp_path)[0]
    assert call["result"] == "<mxGraphModel/>" and call["result_truncated"]


def test_harness_flags(tmp_path):
    from harness.run import harness_flags
    (tmp_path / "transcript.jsonl").write_text('{"type":"result","subtype":"success","api_error_status":null}\n')
    assert harness_flags(tmp_path) == []
    (tmp_path / "transcript.jsonl").write_text('{"type":"system","subtype":"init","mcp_servers":[{"name":"x","status":"failed"}]}\n'
                                               '{"type":"result","subtype":"success","api_error_status":529}\n')
    assert harness_flags(tmp_path) == ["server failed to connect at session start", "agent's API errors"]


def test_er_tables_as_stacked_boxes_inside_a_group():
    from harness.graph import Diagram, Edge, Node
    from harness.score import score
    zone = Node(id="z", label="Music Catalog", kind="rectangle", x=0, y=0, w=800, h=600, is_container=True)
    nodes = [zone]
    for i, (name, cols) in enumerate((("Artist", "PK ArtistId\nName"), ("Album", "PK AlbumId\nTitle\nFK ArtistId"))):
        nodes += [Node(id=f"t{i}", label=name, kind="rectangle", x=40 + 300 * i, y=100, w=260, h=36, parent="z"),
                  Node(id=f"c{i}", label=cols, kind="rectangle", x=40 + 300 * i, y=136, w=260, h=60, parent="z")]
    d = Diagram(product="x", nodes=nodes, edges=[Edge(id="e", source="c1", target="c0", label="")])
    spec = {"tables": {"artist": {"name": "Artist", "key_columns": ["ArtistId"]},
                       "album": {"name": "Album", "key_columns": ["AlbumId", "ArtistId"]}},
            "relations": [["album", "artist"]]}
    assert score(d, spec)["passed"]


def test_eraser_freeform_database_tables():
    from harness.graph import Diagram
    from harness.readback_mcp import eraser_elements
    from harness.score import score
    elements = [{"tag": "DatabaseTable", "label": "Artist", "id": "Artist", "x": 0, "y": 0, "width": 200, "height": 80,
                 "fields": [{"name": "ArtistId", "type": "INTEGER", "meta": "PK"}, {"name": "Name", "type": "NVARCHAR"}]},
                {"tag": "DatabaseTable", "label": "Album", "id": "Album", "x": 300, "y": 0, "width": 200, "height": 80,
                 "fields": [{"name": "AlbumId", "type": "INTEGER", "meta": "PK"}, {"name": "ArtistId", "meta": "FK"}]},
                {"tag": "DatabaseRelationship", "from": "Album", "to": "Artist", "id": "r1"}]
    d = eraser_elements(elements, Diagram(product="eraser"))
    spec = {"tables": {"artist": {"name": "Artist", "key_columns": ["ArtistId"]},
                       "album": {"name": "Album", "key_columns": ["AlbumId", "ArtistId"]}},
            "relations": [["album", "artist"]]}
    assert score(d, spec)["passed"]
