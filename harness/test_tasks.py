"""The fixed tasks' checklists: correct diagrams pass, drawn different ways; broken ones fail."""

import json
import time
from pathlib import Path

from harness.graph import Diagram, Edge, Node
from harness.score import score

TASKS = Path(__file__).parent.parent / "diagram-agent" / "tasks"


def checklist(task_id, turn=0):
    return json.loads((TASKS / f"{task_id}.json").read_text())["turns"][turn]["checklist"]


def diagram(nodes, edges, objects=("mindmap", "sequence"), **kw):
    """nodes: [(id, label)] or [(id, label, dict)]; edges: [(a, b)] or [(a, b, label)].
    objects: the product's own object types the diagram holds (both, unless a test says)."""
    out = Diagram(product="test", object_types=list(objects))
    for i, n in enumerate(nodes):
        extra = n[2] if len(n) > 2 else {}
        out.nodes.append(Node(id=n[0], label=n[1], x=extra.pop("x", 0), y=extra.pop("y", i * 100),
                              w=extra.pop("w", 100), h=extra.pop("h", 50), **extra))
    for i, e in enumerate(edges):
        out.edges.append(Edge(id=f"e{i}", source=e[0], target=e[1], label=e[2] if len(e) > 2 else "", order=i))
    return out


# ---------------------------------------------------------------- PEP lifecycle

PEP = [("d", "Draft"), ("a", "Accepted"), ("p", "Provisional"), ("f", "Final"), ("r", "Rejected"),
       ("w", "Withdrawn"), ("df", "Deferred"), ("s", "Superseded"), ("ac", "Active")]
PEP_EDGES = [("d", "a"), ("a", "f"), ("d", "p"), ("p", "f"), ("p", "r"), ("p", "w"), ("d", "r"), ("d", "w"),
             ("d", "df"), ("df", "d"), ("f", "s")]


def test_pep_lifecycle():
    assert score(diagram(PEP, PEP_EDGES), checklist("pep-lifecycle"))["passed"]
    broken = score(diagram(PEP, [e for e in PEP_EDGES if e != ("df", "d")]), checklist("pep-lifecycle"))
    assert not broken["passed"] and "deferred -> draft" in broken["missing_connections"]
    with_decision = [e for e in PEP_EDGES if e not in (("d", "a"), ("d", "r"))] + [("d", "sc"), ("sc", "a"), ("sc", "r")]
    nodes = PEP + [("sc", "Steering Council or PEP-Delegate decides")]
    assert score(diagram(nodes, with_decision), checklist("pep-lifecycle", 1))["passed"]
    assert not score(diagram(PEP, PEP_EDGES), checklist("pep-lifecycle", 1))["passed"]


def test_retest_repeated_statuses_still_need_positive_labels_and_transitions():
    from harness import keyfixes, run
    task = "pep-lifecycle"
    turns = keyfixes.apply(task, run.load_task(task), "2026-12-retest")["turns"]
    ck = turns[0]["checklist"]
    edges = [e for e in PEP_EDGES if e not in [("p", "r"), ("p", "w"), ("df", "d"), ("f", "s")]]
    edges += [("p", "out"), ("df", "again"), ("info", "s")]
    nodes = PEP + [("again", "Draft"), ("out", "Rejected or Withdrawn"), ("info", "Earlier Informational PEP")]
    assert score(diagram(nodes, edges), ck)["passed"]
    assert not score(diagram(nodes, edges), checklist(task))["passed"]
    assert not score(diagram(nodes, edges), turns[1]["checklist"])["passed"]
    assert not score(diagram(nodes, edges[:-1] + [("s", "info")]), ck)["passed"]
    for key, label in [("info", "Existing PEP"), ("info", "Not an Informational PEP"),
                       ("out", "Rejected (not withdrawn)"), ("again", "Review the draft")]:
        changed = [(i, label if i == key else text) for i, text in nodes]
        assert not score(diagram(changed, edges), ck)["passed"]
    split = [e for e in PEP_EDGES if e != ("p", "w")] + [("p", "other")]
    assert score(diagram(PEP + [("other", "Withdrawn")], split), ck)["passed"]
    assert not score(diagram(PEP + [("other", "Not withdrawn")], split), ck)["passed"]


def test_retest_advice_requires_a_unique_named_section_with_the_right_content():
    from harness import keyfixes, run
    task = "2026-12/p5"
    rules = keyfixes.apply(task, run.load_task(task), "2026-12-retest")["turns"][1]["checklist"]["nodes"]
    ck = {"nodes": {s: rules[s] for s in ("not_eligible", "next_steps")}, "edges": [["not_eligible", "next_steps"]]}
    d = diagram([("q", "Eligible?"), ("no", "No SSP. See “Next steps” below."),
                 ("panel", "Next steps if you don't qualify: apply for Universal Credit.")], [("q", "no")])
    assert score(d, ck)["passed"]
    d.note_text("Next steps", 10, 300, 300, 24)
    assert not score(d, ck)["passed"]  # even if only one heading has advice
    d.nodes[-1].label = "Other help: apply for Universal Credit."
    assert not score(d, ck)["passed"]
    d.note_text("Apply for ESA.", 10, 332, 300, 60)
    assert score(d, ck)["passed"]
    d.texts[-1]["x"] = 400
    assert not score(d, ck)["passed"]
    d.nodes[1].label = "No SSP. See Universal Credit below."
    assert not score(d, ck)["passed"]
    d.nodes[1].label = "No SSP. See if you can get support. Apply for Universal Credit."
    assert score(d, ck)["passed"]


# ---------------------------------------------------------------- Chinook ER

def chinook_tables():
    spec = checklist("chinook-er")
    return spec, {k: (t["name"], t["key_columns"] + t["columns"]) for k, t in spec["tables"].items()}


def test_chinook_as_tables_with_column_rows():
    """draw.io and Whimsical style: a table is a container, each column a row inside it,
    relationships drawn between column rows."""
    spec, tables = chinook_tables()
    nodes = []
    for key, (name, columns) in tables.items():
        nodes.append((key, name, {"is_container": True}))
        nodes += [(f"{key}.{c}", f"{c} INTEGER", {"parent": key}) for c in columns]
    edges = [(f"{a}.{tables[a][1][0]}", f"{b}.{tables[b][1][0]}") for a, b in spec["relations"]]
    assert score(diagram(nodes, edges), spec)["passed"]


def test_chinook_as_single_shapes_and_missing_column():
    """Excalidraw or Mermaid style: one shape per table, columns in its text."""
    spec, tables = chinook_tables()
    nodes = [(k, name + "\n" + "\n".join(f"{c} PK" if i == 0 else c for i, c in enumerate(cols)))
             for k, (name, cols) in tables.items()]
    assert score(diagram(nodes, [tuple(r) for r in spec["relations"]]), spec)["passed"]
    nodes[0] = (nodes[0][0], nodes[0][1].rsplit("\n", 1)[0])  # drops a non-key column: still passes
    result = score(diagram(nodes, [tuple(r) for r in spec["relations"]]), spec)
    assert result["passed"] and result["other_columns_shown"] != "0/0"
    name, columns = tables["album"]
    nodes = [(k, n + "\n" + "\n".join(c for c in cols if c != "ArtistId")) if k == "album" else (k, n + "\n" + "\n".join(cols))
             for k, (n, cols) in tables.items()]  # drops a foreign key: fails
    result = score(diagram(nodes, [tuple(r) for r in spec["relations"]]), spec)
    assert not result["passed"] and result["missing_key_columns"] == {"Album": ["ArtistId"]}


def test_chinook_review_table():
    spec = checklist("chinook-er", 1)
    nodes = [(k, t["name"] + "\n" + "\n".join(t["key_columns"] + t["columns"])) for k, t in spec["tables"].items() if k != "review"]
    nodes.append(("review", "Review\nReviewId\nCustomerId\nTrackId\nRating INTEGER\nComment TEXT\nReviewDate DATE"))
    assert score(diagram(nodes, [tuple(r) for r in spec["relations"]]), spec)["passed"]


# ---------------------------------------------------------------- Supabase architecture

SUPA = [("gw", "API gateway (envoy)"), ("studio", "Studio"), ("auth", "Auth (GoTrue)"), ("rest", "PostgREST"),
        ("rt", "Realtime"), ("st", "Storage"), ("img", "imgproxy"), ("meta", "postgres-meta"),
        ("fn", "Edge functions"), ("db", "Postgres database"), ("pool", "Supavisor")]
BEHIND = ["auth", "rest", "rt", "st", "fn", "meta"]


def supa_edges():
    return ([("gw", s) for s in BEHIND + ["studio"]] + [(s, "db") for s in BEHIND + ["pool", "studio"]]
            + [("st", "img"), ("studio", "meta")])


def test_supabase_architecture():
    assert score(diagram(SUPA, supa_edges()), checklist("supabase-architecture"))["passed"]
    broken = score(diagram(SUPA, [e for e in supa_edges() if e != ("st", "img")]), checklist("supabase-architecture"))
    assert not broken["passed"] and "storage -> imgproxy" in broken["missing_connections"]


def test_supabase_group_and_database_at_the_bottom():
    spec = checklist("supabase-architecture", 1)
    nodes = [(n, label, {"y": 100, "x": i * 120}) for i, (n, label) in enumerate(SUPA) if n not in BEHIND + ["db"]]
    nodes.append(("grp", "Services behind the gateway", {"is_container": True, "x": 0, "y": 200, "w": 1300, "h": 120}))
    nodes += [(n, label, {"x": 10 + i * 140, "y": 230}) for i, (n, label) in enumerate(SUPA) if n in BEHIND]
    nodes.append(("db", "Postgres database", {"x": 400, "y": 500}))
    # one arrow from the group to the database stands for every service in it
    edges = [("gw", "grp"), ("studio", "gw"), ("grp", "db"), ("pool", "db"), ("studio", "db"), ("st", "img"),
             ("studio", "meta")]
    assert score(diagram(nodes, edges), spec)["passed"]
    nodes[-1] = ("db", "Postgres database", {"x": 400, "y": 0})
    result = score(diagram(nodes, edges), spec)
    assert not result["passed"] and result["position_problems"]


# ---------------------------------------------------------------- OAuth sequence

OAUTH = [("u", "User"), ("b", "Browser"), ("c", "Client app"), ("as", "Authorization server")]
FLOW = [("c", "b", "Redirect to /authorize"), ("b", "as", "Authorization request + code_challenge"),
        ("as", "u", "Log in and consent"), ("as", "b", "Redirect with authorization code"),
        ("as", "b", "Redirect with error=access_denied"), ("b", "c", "Authorization code"),
        ("c", "as", "Token request: code + code_verifier"), ("as", "c", "Access token + refresh token"),
        ("as", "c", "Error: invalid_grant")]
REFRESH = [("c", "as", "Refresh token request"), ("as", "c", "New access token"),
           ("as", "c", "Error: invalid_grant, the refresh token was revoked")]


def test_oauth_sequence():
    assert score(diagram(OAUTH, FLOW), checklist("oauth-pkce-sequence"))["passed"]
    no_denial = [m for m in FLOW if "access_denied" not in m[2]]
    assert not score(diagram(OAUTH, no_denial), checklist("oauth-pkce-sequence"))["passed"]
    # one arrow can't stand for both the code and the error
    merged = [m for m in FLOW if m[2] not in ("Redirect with authorization code", "Redirect with error=access_denied")]
    merged.insert(3, ("as", "b", "Redirect with code or error"))
    merged = [m for m in merged if m[2] != "Authorization code"]
    assert not score(diagram(OAUTH, merged), checklist("oauth-pkce-sequence"))["passed"]
    swapped = FLOW[:6] + [FLOW[7], FLOW[6], FLOW[8]]  # tokens before the token request
    assert not score(diagram(OAUTH, swapped), checklist("oauth-pkce-sequence"))["passed"]
    assert score(diagram(OAUTH, FLOW + REFRESH), checklist("oauth-pkce-sequence", 1))["passed"]
    assert not score(diagram(OAUTH, FLOW + REFRESH[:2]), checklist("oauth-pkce-sequence", 1))["passed"]
    assert not score(diagram(OAUTH, FLOW), checklist("oauth-pkce-sequence", 1))["passed"]
    # the right messages drawn as shapes and arrows, not as a sequence diagram object, fail
    assert not score(diagram(OAUTH, FLOW, objects=()), checklist("oauth-pkce-sequence"))["passed"]
    # the errors drawn after the whole happy path still count
    happy_first = [m for m in FLOW if "error" not in m[2].lower()] + [m for m in FLOW if "error" in m[2].lower()]
    assert score(diagram(OAUTH, happy_first), checklist("oauth-pkce-sequence"))["passed"]
    # but not before the step that leads to them
    too_early = [("as", "c", "Error: invalid_grant")] + [m for m in FLOW if m[2] != "Error: invalid_grant"]
    assert not score(diagram(OAUTH, too_early), checklist("oauth-pkce-sequence"))["passed"]
    # the refresh is a scenario of its own: drawn before the login flow, it still counts
    assert score(diagram(OAUTH, REFRESH + FLOW), checklist("oauth-pkce-sequence", 1))["passed"]
    # the challenge sent on the redirect through the browser (RFC 6749 step A)
    via_browser = [("c", "b", "302 to /authorize with code_challenge"), ("b", "as", "GET /authorize")] + FLOW[2:]
    assert score(diagram(OAUTH, via_browser), checklist("oauth-pkce-sequence"))["passed"]
    # user and browser on one lifeline
    merged_people = [("ub", "Resource Owner (User-Agent)"), ("c", "Client app"), ("as", "Authorization server")]
    one_line = [(("ub" if a in ("u", "b") else a), ("ub" if b in ("u", "b") else b), text) for a, b, text in FLOW]
    assert score(diagram(merged_people, one_line), checklist("oauth-pkce-sequence"))["passed"]


# ---------------------------------------------------------------- GDPR mind map

def gdpr_tree(extra=()):
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location("build_tasks", TASKS.parent / "build_tasks.py")
    build = module_from_spec(spec)
    spec.loader.exec_module(build)
    nodes, edges = [("root", "Data subjects' rights (GDPR)")], []
    for i, (section, title, articles) in enumerate(build.GDPR, start=1):
        nodes.append((f"s{i}", f"{section}: {title}"))
        edges.append(("root", f"s{i}"))
        for n, t in articles:
            nodes.append((f"a{n}", f"Art. {n} {t}"))
            edges.append((f"s{i}", f"a{n}"))
    for i, (text, _) in enumerate(extra, start=1):
        nodes.append((f"x{i}", text.capitalize()))
        edges.append(("a17", f"x{i}"))
    return build, nodes, edges


def test_gdpr_mindmap():
    build, nodes, edges = gdpr_tree()
    assert score(diagram(nodes, edges), checklist("gdpr-rights-mindmap"))["passed"]
    moved = [e for e in edges if e != ("s3", "a20")] + [("s2", "a20")]  # portability under the wrong section
    assert not score(diagram(nodes, moved), checklist("gdpr-rights-mindmap"))["passed"]
    build, nodes, edges = gdpr_tree(build.ERASURE_EXCEPTIONS)
    assert score(diagram(nodes, edges), checklist("gdpr-rights-mindmap", 1))["passed"]
    # the right tree drawn as boxes and lines, not as the product's own mind map, fails
    shapes = score(diagram(nodes, edges, objects=()), checklist("gdpr-rights-mindmap", 1))
    assert not shapes["passed"] and shapes["object_problems"]


def test_retest_adds_role_naming_without_losing_published_fixes():
    from harness import keyfixes, run
    task = "2026-12/p1"
    published = keyfixes.apply(task, run.load_task(task), "2026-12")
    retest = keyfixes.apply(task, run.load_task(task), "2026-12-retest")
    for old, new in zip(published["turns"], retest["turns"]):
        rules = new["checklist"]["nodes"]
        assert rules["ic_end"] == old["checklist"]["nodes"]["ic_end"]
        check = {"nodes": {"ic_announce": rules["ic_announce"]}}
        for label in ("Take command", "Name the IC, deputy and scribe on the call and in Slack"):
            assert score(diagram([("a", label)], []), check)["passed"]
        assert not score(diagram([("a", "Name the deputy")], []), check)["passed"]


def test_retest_accepts_equivalent_headings_but_still_checks_article_links():
    from harness import keyfixes, run
    task = "gdpr-rights-mindmap"
    _, nodes, edges = gdpr_tree()
    headings = {"s2": "Know what happens to your data", "s3": "Correct, delete or move it", "s5": "Limits on these rights"}
    nodes = [(k, headings.get(k, label)) for k, label in nodes]
    retest = keyfixes.apply(task, run.load_task(task), "2026-12-retest")["turns"][0]["checklist"]
    assert score(diagram(nodes, edges), retest)["passed"]
    assert not score(diagram(nodes, edges), checklist(task))["passed"]
    edges.remove(("s3", "a20"))
    assert not score(diagram(nodes, edges + [("s4", "a20")]), retest)["passed"]


# ---------------------------------------------------------------- HTTP decision flow

def http_diagram(status_per_decision=False, with_ids=True):
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location("build_tasks", TASKS.parent / "build_tasks.py")
    build = module_from_spec(spec)
    spec.loader.exec_module(build)
    nodes, edges, seen = [], [], set()
    for d, q, yes, no in build.DECISIONS:
        nodes.append((d, f"{d} {q}" if with_ids else q, {"is_decision": True}))
    for d, q, yes, no in build.DECISIONS:
        for target, label in ((yes, "Yes"), (no, "No")):
            if target in build.STATUS:
                node_id = f"{d}-{target}" if status_per_decision else target
                if node_id not in seen:
                    nodes.append((node_id, f"{target} {build.STATUS[target]}"))
                    seen.add(node_id)
                edges.append((d, node_id, label))
            else:
                edges.append((d, target, label))
    return nodes, edges


def test_http_decision_flow():
    spec = checklist("http-decision-flow")
    start = time.time()
    for per_decision in (False, True):
        nodes, edges = http_diagram(status_per_decision=per_decision)
        result = score(diagram(nodes, edges), spec)
        assert result["passed"], (result["missing_steps"], result["missing_connections"][:5])
    nodes, edges = http_diagram(with_ids=False)  # duplicate questions told apart by their connections
    assert score(diagram(nodes, edges), spec)["passed"]
    nodes, edges = http_diagram()
    edges = [(a, b, "") if a == "G7" else (a, b, l) for a, b, l in edges]
    result = score(diagram(nodes, edges), spec)
    assert not result["passed"] and result["unlabelled_branches"] == ["G7"]
    assert time.time() - start < 20
