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


def test_er_connectors_drawn_to_a_frame_around_the_table_name():
    from harness.graph import Diagram, Edge, Node
    from harness.score import score
    nodes = []
    for i, (name, cols) in enumerate((("Artist", "ArtistId"), ("Album", "AlbumId ArtistId"))):
        nodes += [Node(id=f"f{i}", label="", kind="rounded_square", x=300 * i, y=0, w=260, h=200, is_container=True),
                  Node(id=f"t{i}", label=name, kind="text", x=300 * i + 10, y=10, w=200, h=30, parent=f"f{i}"),
                  Node(id=f"c{i}", label=cols, kind="text", x=300 * i + 10, y=50, w=200, h=60, parent=f"f{i}")]
    d = Diagram(product="x", nodes=nodes, edges=[Edge(id="e", source="f1", target="f0", label="")])
    spec = {"tables": {"artist": {"name": "Artist", "key_columns": ["ArtistId"]},
                       "album": {"name": "Album", "key_columns": ["AlbumId", "ArtistId"]}},
            "relations": [["album", "artist"]]}
    assert score(d, spec)["passed"]


def test_er_a_group_around_all_tables_doesnt_lend_columns():
    from harness.graph import Diagram, Node
    from harness.score import score
    group = Node(id="g", label="Catalog", kind="rectangle", x=0, y=0, w=900, h=400, is_container=True)
    nodes = [group, Node(id="t0", label="Artist", kind="text", x=10, y=10, w=200, h=30, parent="g"),
             Node(id="t1", label="Album", kind="text", x=400, y=10, w=200, h=30, parent="g"),
             Node(id="c1", label="AlbumId ArtistId", kind="text", x=400, y=200, w=200, h=30, parent="g")]
    spec = {"tables": {"artist": {"name": "Artist", "key_columns": ["ArtistId"]},
                       "album": {"name": "Album", "key_columns": ["AlbumId"]}}, "relations": []}
    assert "Artist" in score(Diagram(product="x", nodes=nodes), spec)["missing_key_columns"]


def test_er_table_in_its_own_frame_not_the_zone_header_with_a_similar_name():
    from harness.graph import Diagram, Node
    from harness.score import score
    area = Node(id="a", label="", kind="area", x=0, y=0, w=2000, h=1000, is_container=True)
    nodes = [area,
             Node(id="h", label="Reviews", kind="rounded_square", x=50, y=20, w=200, h=50, parent="a"),
             Node(id="f", label="", kind="rectangle", x=300, y=200, w=600, h=300, parent="a"),
             Node(id="t", label="Review", kind="rectangle", x=301, y=201, w=598, h=70, parent="a")]
    d = Diagram(product="mural", nodes=nodes)
    d.note_text("[PK] ReviewId\n[FK] TrackId\nRating\nComment\nReviewDate", 320, 290, 560, 190)
    spec = {"tables": {"review": {"name": "Review", "name_pattern": "^reviews?", "key_columns": ["ReviewId", "TrackId"],
                                  "key_patterns": ["rating", "comment", "date"]}}, "relations": []}
    result = score(d, spec)
    assert result["passed"], result


def test_tldraw_loose_arrow_ends_stop_at_shapes():
    from harness.readback_mcp import tldraw_from_shapes
    shapes = [{"id": "a", "type": "geo", "geo": "rectangle", "text": "Gateway", "box": [0, 0, 100, 50], "parentId": "p"},
              {"id": "b", "type": "geo", "geo": "rectangle", "text": "Auth", "box": [300, 0, 100, 50], "parentId": "p"},
              {"id": "e", "type": "arrow", "text": "", "box": [105, 25, 190, 0], "parentId": "p", "bindings": [],
               "arrowheadStart": "none", "arrowheadEnd": "arrow", "ends": {"start": [105, 25], "end": [295, 25]}}]
    d = tldraw_from_shapes(shapes)
    assert (d.edges[0].source, d.edges[0].target) == ("a", "b")


def test_whimsical_board_from_edit_board_and_create_resource():
    from harness.cleanup import created
    from harness.readback_mcp import whimsical_board_id
    edit = {"name": "mcp__whimsical__edit_board", "is_error": False, "input": {"board_id": "B1", "operations": []}, "result": ""}
    made = {"name": "mcp__whimsical__create_resource", "is_error": False, "input": {"resource_type": "board"},
            "result": 'Created board "X" (id: B2).'}
    assert whimsical_board_id([made, edit]) == "B1"
    assert whimsical_board_id([made]) == "B2"
    assert created("whimsical", [made, edit, dict(made, is_error=True)]) == [{"id": "B2"}]
    receipt = 'Current topic: Test\nCreated board "X (id: old)" (id: B3).\n\nURL: ...'
    assert created("whimsical", [dict(made, result=receipt)]) == [{"id": "B3"}]
    assert not created("whimsical", [dict(made, result=made["result"] + "\n" + receipt)])


def test_er_columns_written_in_the_box_under_a_header():
    from harness.graph import Diagram, Edge, Node
    from harness.score import score
    nodes = []
    for i, (name, cols) in enumerate((("Artist", "PK ArtistId INTEGER\nName"), ("Album", "PK AlbumId\nTitle\nFK ArtistId"))):
        nodes += [Node(id=f"b{i}", label=cols, kind="rectangle", x=400 * i, y=0, w=320, h=125, is_container=True),
                  Node(id=f"h{i}", label=name, kind="rectangle", x=400 * i, y=0, w=320, h=39, parent=f"b{i}")]
    d = Diagram(product="excalidraw", nodes=nodes, edges=[Edge(id="e", source="b1", target="b0", label="")])
    spec = {"tables": {"artist": {"name": "Artist", "key_columns": ["ArtistId"]},
                       "album": {"name": "Album", "key_columns": ["AlbumId", "ArtistId"]}},
            "relations": [["album", "artist"]]}
    result = score(d, spec)
    assert result["passed"], result


def test_lucid_sequence_multiline_labels():
    from harness.readback_mcp import lucid_from_regions
    uml = ("User-Agent -> Server: 4: GET /authorize\n(client_id, state,\ncode_challenge, code_challenge_method)\n"
           "note over Server: MUST NOT redirect\nuser-agent to invalid redirect_uri\n"
           "alt bad\n    Server -> Client: 5: error\nend")
    d = lucid_from_regions([{"sequenceDiagrams": [{"plantUmlString": uml}]}])
    labels = [e.label for e in d.edges]
    assert labels == ["4: GET /authorize\n(client_id, state,\ncode_challenge, code_challenge_method)", "5: error"], labels


def test_lucid_sequence_line_breaks_in_participant_names():
    from harness.readback_mcp import lucid_from_regions
    uml = ("activate Server\n(Endpoint)\ndeactivate Client\nUser-Agent -> Server\n(Endpoint): (A) GET /authorize\n"
           "alt bad\n    Server\n(Endpoint) -> User-Agent: error page\n    Client -> Client: Verify state\n"
           "else ok\n    Client -> Server\n(Endpoint): POST /token\ncode_verifier\nend\nClient -> Server\n(Endpoint): refresh")
    d = lucid_from_regions([{"sequenceDiagrams": [{"plantUmlString": uml}]}])
    got = [(e.source.split(":", 1)[1], e.target.split(":", 1)[1], e.label) for e in d.edges]
    assert got == [("User-Agent", "Server (Endpoint)", "(A) GET /authorize"),
                   ("Server (Endpoint)", "User-Agent", "error page"),
                   ("Client", "Client", "Verify state"),
                   ("Client", "Server (Endpoint)", "POST /token\ncode_verifier"),
                   ("Client", "Server (Endpoint)", "refresh")], got


def test_eraser_ids_from_manually_update_file():
    import json
    from harness.readback_mcp import eraser_ids
    call = {"name": "mcp__eraser__manually_update_file", "is_error": False, "input": {"fileId": "F1", "diagrams": []},
            "result": json.dumps({"file": {"id": "F1", "diagrams": [{"id": "D1"}]},
                                  "diagrams": [{"diagramId": "D1", "operation": "created"}]})}
    assert eraser_ids([call]) == ("F1", "D1")


def test_clean_label_hr_and_cells():
    from harness.graph import clean_label
    assert clean_label("<b>Artist</b><hr><b>PK</b> ArtistId<br>Name") == "Artist\nPK ArtistId\nName"
    assert clean_label("<table><tr><th>Album</th></tr><tr><td>PK</td><td>AlbumId</td></tr></table>") == "Album\nPK AlbumId"


def _seq_spec():
    return {"participants": {k: {"all": [k]} for k in ("client", "server", "browser")},
            "messages": [{"from": ["browser"], "to": ["server"], "label": "challenge"}]}


def test_sequence_note_right_after_a_message_is_part_of_it():
    from harness.graph import Diagram, Edge, Node
    from harness.score import score_sequence
    nodes = [Node(id=i, label=i.title(), kind="participant") for i in ("client", "server", "browser")]
    edges = [Edge(id="m1", source="browser", target="server", label="GET /authorize", order=1),
             Edge(id="m2", source="server", target="browser", label="login page", order=2)]
    d = Diagram(product="x", nodes=nodes, edges=edges, object_types=["sequence"])
    assert not score_sequence(d, _seq_spec())["passed"]
    d.sequence_notes = [{"label": "client_id, code_challenge", "order": 1.5, "over": ["browser", "server"]}]
    assert score_sequence(d, _seq_spec())["passed"]
    d.sequence_notes = [{"label": "client_id, code_challenge", "order": 2.5, "over": ["browser", "server"]}]
    assert not score_sequence(d, _seq_spec())["passed"]  # after another message: not this one's
    d.sequence_notes = [{"label": "client_id, code_challenge", "order": 1.5, "over": ["client"]}]
    assert not score_sequence(d, _seq_spec())["passed"]  # over neither of its participants


def test_lucid_sequence_notes_read():
    from harness.readback_mcp import lucid_from_regions
    uml = "Browser -> Server: GET /authorize\nnote over Browser, Server: client_id,\ncode_challenge\nServer -> Browser: page"
    d = lucid_from_regions([{"sequenceDiagrams": [{"plantUmlString": uml}]}])
    assert d.sequence_notes == [{"label": "client_id,\ncode_challenge", "order": 1.5,
                                 "over": ["participant:Browser", "participant:Server"]}]


def test_eraser_code_positions_from_its_drawio_export(monkeypatch):
    from harness import readback_mcp
    from harness.eraser_dsl import parse
    d = parse('api [label: "API"]\ndb [label: "DB"]\napi > db')
    xml = ('<mxfile><diagram><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
           '<mxCell id="2" value="API" style="shape=image" vertex="1" parent="1"><mxGeometry x="10" y="20" width="50" height="50" as="geometry"/></mxCell>'
           '<mxCell id="3" value="DB" style="shape=image" vertex="1" parent="1"><mxGeometry x="10" y="300" width="50" height="50" as="geometry"/></mxCell>'
           '</root></mxGraphModel></diagram></mxfile>')
    monkeypatch.setattr(readback_mcp, "call_tool", lambda *a, **k: ('{"format": "drawio"}\n' + xml, False))
    readback_mcp.eraser_positions("eraser", {}, ("f", "d"), d)
    assert {n.label: n.y for n in d.nodes} == {"API": 20.0, "DB": 300.0}


def test_below_unchecked_when_no_positions_were_read():
    from harness.graph import Diagram, Edge, Node
    from harness.score import score
    d = Diagram(product="eraser", nodes=[Node(id="a", label="API", kind="x"), Node(id="b", label="DB", kind="x")],
                edges=[Edge(id="e", source="a", target="b", label="")])
    spec = {"nodes": {"api": {"all": ["api"]}, "db": {"all": ["db"]}}, "edges": [["api", "db"]], "below": [["db", "all"]]}
    assert not score(d, spec)["passed"]
    d.notes.append("positions: none read: Eraser's draw.io export failed (x)")
    result = score(d, spec)
    assert result["passed"] and result["unchecked"] == ["db: no positions to check"]


def test_mural_unattached_connector_end_stops_at_a_shape():
    from harness.readback_mcp import mural_from_widgets
    listed = [{"widget_id": "h", "widget_type": "shape", "text": "Employee", "position_x": 790, "position_y": 1910, "width": 484, "height": 54},
              {"widget_id": "t", "widget_type": "shape", "text": "PK EmployeeId", "position_x": 790, "position_y": 1964, "width": 484, "height": 600},
              {"widget_id": "c", "widget_type": "connector", "text": "ReportsTo", "position_x": 610, "position_y": 1937, "width": 180, "height": 543}]
    raw = {"c": {"id": "c", "type": "murally.widget.ArrowWidget", "x": 610, "y": 1937,
                 "properties": {"startRefId": None, "endRefId": "t", "points": [{"x": 180, "y": 0}, {"x": 0, "y": 0}, {"x": 0, "y": 543}, {"x": 180, "y": 543}]}}}
    d = mural_from_widgets(listed, raw)
    assert (d.edges[0].source, d.edges[0].target) == ("h", "t")


def test_drawio_local_server_link_decoded():
    import base64, urllib.parse, zlib
    from harness.readback import drawio_from_transcript
    xml = ('<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
           '<mxCell id="a" value="Start" vertex="1" parent="1"><mxGeometry x="0" y="0" width="80" height="40" as="geometry"/></mxCell>'
           '</root></mxGraphModel>')
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    data = base64.b64encode(c.compress(urllib.parse.quote(xml).encode()) + c.flush()).decode()
    url = "https://app.diagrams.net/?grid=0&pv=0&border=10&edit=_blank#R" + urllib.parse.quote(data, safe="")
    call = {"name": "mcp__drawio__open_drawio_xml", "is_error": False, "input": {"content": "<other/>"},
            "result": f"Draw.io Editor URL:\n{url}\n\nNo browser was opened."}
    d = drawio_from_transcript([call])
    assert [n.label for n in d.nodes] == ["Start"], d.notes


def test_group_titled_by_text_across_its_top():
    from harness.graph import Diagram, Node
    from harness.score import _text_inside_top
    d = Diagram(product="figma", nodes=[Node(id="s", label="", kind="section", x=0, y=0, w=400, h=300, is_container=True)])
    d.note_text("Close an account", 20, 20, 200, 30)
    d.note_text("a stray note", 20, 250, 100, 20)
    assert _text_inside_top(d, d.nodes[0]) == "Close an account"


def test_whimsical_fetch_follows_next_page_in_text(monkeypatch):
    import json
    from harness import readback_mcp
    pages = [
        {"text": "Board: Showing 1 of 2 rows.\\nNext page: fetch {\"id\":\"B\",\"cursor\":\"C2\"}\n\ntype,id,parentId,x,y,width,height,color,locked,text\nshape:rect,a,,0,0,100,50,Blue,false,Start\n"},
        {"text": "Board: rows 2 of 2.\n\ntype,id,parentId,x,y,width,height,color,locked,text\nshape:rect,b,,0,100,100,50,Blue,false,End\n"},
    ]
    calls = []
    def fake(product_id, product, name, arguments):
        calls.append(arguments)
        return json.dumps(pages[len(calls) - 1]), False
    monkeypatch.setattr(readback_mcp, "call_tool", fake)
    d = readback_mcp.whimsical("whimsical", {}, [{"name": "mcp__whimsical__edit_board", "is_error": False,
                                                 "input": {"board_id": "B"}, "result": ""}])
    assert [n.label for n in d.nodes] == ["Start", "End"] and calls[1].get("cursor") == "C2"
