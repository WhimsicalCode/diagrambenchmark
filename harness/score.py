"""Score a Diagram against its task's checklist, and how far an edit moved its steps.

The checklist is written before any run, from the task's source. Its keys decide what's
checked:

- nodes and edges (flowcharts, mind maps, architecture): every step found, every
  required connection there, decisions' branches labelled; `undirected` for diagrams
  whose arrows don't carry the meaning; `groups` (shapes that must share a container)
  and `below` (a step under all the others) for layout requests.
- tables and relations (ER diagrams): every table with its key columns (primary and
  foreign keys), every relationship; other columns are counted, not required.
- participants and messages (sequence diagrams): every participant, the messages in
  order (messages listed under `together` may come in either order between them).
- lanes (swimlanes): each lane found by its title, steps in their lane (`lane` on a
  step), `handoffs` between lanes, `top_lane` for a lane that must come first.
- absent, texts, no_texts (edits that delete or rename): steps that must be gone, words
  that must appear somewhere (a shape or a connector's label), words that must not.
- timeline: milestones found with their dates, in order along the timeline.
- clusters: notes found word for word, grouped like the answer key, each group titled.
"""

import itertools
import re

from harness.graph import Node

SEARCH_LIMIT = 20000  # leaf evaluations in the shape-to-step search


def _label_matches(label, rule):
    text = re.sub(r"\s+", " ", label.lower())  # a line break in a label is a space
    return all(re.search(p, text) for p in rule.get("all", [])) and \
        not any(re.search(p, text) for p in rule.get("none", []))


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


# ---------------------------------------------------------------- containment

def containers(diagram, by_center=False):
    """parent of each node: from the reader (node.parent), else the smallest container
    whose box holds it (with by_center, holds its centre: a step that overflows its lane)."""
    parents = {n.id: n.parent for n in diagram.nodes if n.parent}
    given = dict(parents)  # the product's own parents, before any is refined
    boxes = [n for n in diagram.nodes if n.is_container and n.box()]

    def holds(c, n):
        if by_center and not n.is_container:
            x, y = n.center()
            return c.box()[0] <= x <= c.box()[2] and c.box()[1] <= y <= c.box()[3]
        return _inside(n.box(), c.box())
    for n in diagram.nodes:
        if not n.box():
            continue
        if n.id in parents:
            # the product's own parent, unless a smaller box inside that parent wraps the shape (a frame
            # drawn around a table's name and columns, all of them children of one big area)
            outer = diagram.node(parents[n.id])
            if not (outer and outer.box()):
                continue
            area = lambda c: (c.box()[2] - c.box()[0]) * (c.box()[3] - c.box()[1])
            tighter = [c for c in boxes if c is not n and c is not outer and holds(c, n) and _inside(c.box(), outer.box())
                       and area(c) < area(outer) and given.get(c.id) == outer.id]
            if tighter:
                parents[n.id] = min(tighter, key=area).id
            continue
        # a box holds another only if it's bigger: two boxes of the same size don't hold each other
        # (lanes read with their pool's box each held all the others, and a step in one was in all)
        holders = [c for c in boxes if c is not n and holds(c, n) and c.box() != n.box()]
        if holders:
            parents[n.id] = min(holders, key=lambda c: (c.box()[2] - c.box()[0]) * (c.box()[3] - c.box()[1])).id
    return parents


def ancestors(node_id, parents):
    out, seen = [], set()
    while node_id in parents and node_id not in seen:
        seen.add(node_id)
        node_id = parents[node_id]
        out.append(node_id)
    return out


def descendants(parents):
    out = {}
    for child in parents:
        for a in ancestors(child, parents):
            out.setdefault(a, set()).add(child)
    return out


def _inside(inner, outer):
    return inner[0] >= outer[0] - 1 and inner[1] >= outer[1] - 1 and inner[2] <= outer[2] + 1 and inner[3] <= outer[3] + 1


# ---------------------------------------------------------------- steps, connections

def _references_section(diagram, source, rule):
    """Resolve a named section, before checking its content. Two headings are ambiguous
    even if only one has the right advice."""
    ref = re.search(r'(?:^|[.!?;:–—]\s*|\n)see\s+[“"]?([^.!?;”"\n]+?)[”"]?'
                    r'(?:\s+(below|above)\b(?: for [^.!?]+)?)?(?=[.!?;\n]|$)', source.label, re.I)
    if not ref:
        return False
    title = " ".join(ref[1].lower().split())
    if not title or title in ("above", "below", "here", "there"):
        return False
    sections = itertools.chain(diagram.nodes, (Node(id="", **t) for t in diagram.texts))
    headings = [n for n in sections if n is not source and
                re.match(re.escape(title) + r"(?=$|[\s:–—.!?])", " ".join(n.label.split()), re.I)]
    if len(headings) != 1:
        return False
    heading = headings[0]
    if ref[2]:
        if not source.box() or not heading.box():
            return False
        if ref[2].lower() == "below" and heading.y < source.box()[3]:
            return False
        if ref[2].lower() == "above" and heading.box()[3] > source.y:
            return False
    if _label_matches(" ".join(heading.label.split())[len(title):], rule):
        return True
    # A separate caption and body must be adjacent in the same column.
    if heading.id:
        return False
    bodies = [t for t in diagram.texts if 0 <= t["y"] - heading.box()[3] <= heading.h
              and abs(t["x"] - heading.x) <= 1 and abs(t["w"] - heading.w) <= 1]
    return len(bodies) == 1 and _label_matches(bodies[0]["label"], rule)


def match_nodes(diagram, checklist):
    """Map each checklist step to a node, by its label. Steps may share a node only when
    the checklist allows it (may_merge). A `multi` step (e.g. a status code drawn once
    per decision) maps to every node that matches.

    When several shapes could stand for a step, the mapping kept is the one that finds
    the most steps, then satisfies the most required connections, groups and positions,
    lanes and labelled branches: the most favourable reading (with an earlier diagram left
    beside the new one, the new one when it passes)."""
    nodes = [n for n in diagram.nodes if not n.is_container]
    rules = checklist["nodes"]
    multi = {s: [n.id for n in nodes if _label_matches(n.label, r)] for s, r in rules.items() if r.get("multi")}
    statuses = checklist.get("status_labels", [])
    if statuses:
        multi.update({s: [] for s in statuses})
        for n in nodes:
            # Only the heading names a status. Explanations can mention other statuses.
            heading = re.split(r"[\n(:–—]|\\n|\s+-\s+", n.label, maxsplit=1)[0].strip()
            # Readers can flatten an all-caps title and its description onto one line.
            if re.match(r"^[A-Z]+ (?!or\b|not\b)[a-z].*,", heading):
                heading = heading.split()[0]
            labels = set(re.split(r"\s+or\s+|\s*/\s*", heading.lower()))
            if labels.issubset(statuses):
                for s in labels:
                    multi[s].append(n.id)
    for step, rule in rules.items():
        if source := rule.get("reference_from"):
            # The outcome supplies the advice by reference, like an inline answer.
            for i in multi[source]:
                node = diagram.node(i)
                inline = re.sub(r"\bsee\s+[^.!?;\n]+", "", node.label, flags=re.I)
                if i in multi[step] and not _label_matches(inline, rule):
                    multi[step].remove(i)  # the reference itself isn't advice
                if i not in multi[step] and _references_section(diagram, node, rule):
                    multi[step].append(i)
    single = {s: r for s, r in rules.items() if s not in multi}
    mergeable = {frozenset(pair) for pair in checklist.get("may_merge", [])}
    multi_ids = {i for ids in multi.values() for i in ids}
    candidates = {s: [n.id for n in nodes if n.id not in multi_ids and _label_matches(n.label, r)]
                  for s, r in single.items()}
    order = sorted(candidates, key=lambda s: len(candidates[s]))
    # steps with a lane: which of their candidates sit in that lane (a reading that puts a
    # step in its lane is the more favourable one)
    in_lane = {}
    if checklist.get("lanes"):
        parents = containers(diagram, by_center=True)
        rules, headers = list(checklist["lanes"].values()), set()
        lane_ids = {k: set(lane_containers(diagram, parents, r, rules, headers)) for k, r in checklist["lanes"].items()}
        for s in candidates:  # a lane's header names the role; it isn't one of its steps
            candidates[s] = [i for i in candidates[s] if i not in headers]
        for s, r in single.items():
            if r.get("lane") and lane_ids.get(r["lane"]):
                in_lane[s] = {i for i in candidates[s] if set(ancestors(i, parents)) & lane_ids[r["lane"]]}
    for s in in_lane:  # the search is bounded: try a step's shapes in its own lane first
        candidates[s].sort(key=lambda i: i not in in_lane[s])
    placed = checklist.get("groups") or checklist.get("below")
    group_within = descendants(containers(diagram)) if checklist.get("groups") else None
    best, best_key, leaves = {}, (-1, -1, -1, -1, -1), 0

    def search(i, chosen):
        nonlocal best, best_key, leaves
        if leaves >= SEARCH_LIMIT:
            return
        if i == len(order):
            leaves += 1
            mapping = {**{s: chosen.get(s) for s in single}, **{s: ids or None for s, ids in multi.items()}}
            missing_edges, unlabelled = _check(diagram, checklist, mapping)
            misplaced = len(_groups(diagram, checklist, mapping, group_within)) + len(_below(diagram, checklist, mapping)) \
                if placed else 0
            key = (sum(1 for v in mapping.values() if v), len(checklist.get("edges", [])) - len(missing_edges),
                   -misplaced, sum(1 for st, ids in in_lane.items() if mapping.get(st) in ids),
                   len(checklist.get("labelled_branches", [])) - len(unlabelled))
            if key > best_key:
                best, best_key = mapping, key
            return
        step = order[i]
        options = [n for n in candidates[step]
                   if not any(other == n and frozenset((step, s)) not in mergeable for s, other in chosen.items() if other)]
        for node_id in options:
            chosen[step] = node_id
            search(i + 1, chosen)
            del chosen[step]
        if not options:
            chosen[step] = None
            search(i + 1, chosen)
            del chosen[step]

    search(0, {})
    return best



def _text_inside_top(diagram, container):
    """Free text inside a container, in its top part: the container's title."""
    x0, y0, x1, y1 = container.box()
    for t in diagram.texts:
        cx, cy = t["x"] + t["w"] / 2, t["y"] + t["h"] / 2
        if x0 <= cx <= x1 and y0 <= cy <= y0 + max(80, 0.25 * (y1 - y0)) and t["label"].strip():
            return t["label"]
    return None


def _ids(value):
    if value is None:
        return set()
    return set(value) if isinstance(value, (list, set, tuple)) else {value}


def _graph(diagram, checklist):
    """Who follows whom; with `undirected`, both ways. An edge to or from a container
    counts for everything in it ("all services" -> database, Draft -> "Rejected or
    Withdrawn")."""
    undirected = checklist.get("undirected")
    within = descendants(containers(diagram))
    following = {}
    for e in diagram.edges:
        if not (e.source and e.target):
            continue
        if not undirected and not getattr(e, "directed", True):
            continue  # a line without a direction doesn't show what follows what
        sources = {e.source} | within.get(e.source, set())
        targets = {e.target} | within.get(e.target, set())
        for s in sources:
            for t in targets:
                following.setdefault(s, set()).add(t)
                if undirected or e.bidirectional:
                    following.setdefault(t, set()).add(s)
    return following


def _to_segment(p, a, b):
    """Distance from a point to the segment between two others."""
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    k = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ((dx * dx + dy * dy) or 1)))
    return ((px - ax - k * dx) ** 2 + (py - ay - k * dy) ** 2) ** 0.5


def _check(diagram, checklist, mapping):
    """Required connections missing and decisions with unlabelled branches, for a mapping."""
    named = set().union(*(_ids(v) for v in mapping.values())) if mapping else set()
    following = _graph(diagram, checklist)
    connected = {i for e in diagram.edges if e.source and e.target and e.source != e.target for i in (e.source, e.target)}

    def has_edge(a, b):
        """b follows a directly, or through steps the checklist doesn't name, never by
        skipping a named step."""
        starts, ends = _ids(mapping.get(a)), _ids(mapping.get(b))
        if not starts or not ends:
            return False
        # one shape standing for both steps (allowed by may_merge) counts only if it's part of the
        # flow: a stand-alone panel whose title happens to name both doesn't connect anything
        if starts & ends & connected and a not in checklist.get("status_labels", []):
            return True
        seen, frontier = set(starts), list(starts)
        while frontier:
            for nxt in following.get(frontier.pop(), ()):
                if nxt in ends:
                    return True
                if nxt not in seen and nxt not in named:
                    seen.add(nxt)
                    frontier.append(nxt)
        return False

    missing_edges = []
    for required in checklist.get("edges", []):
        options = required["any"] if isinstance(required, dict) else [required]
        if isinstance(required, dict) and len({b for _, b in options}) == 1:
            target = options[0][1]
            pattern = checklist["nodes"][target].get("also_from")
            if pattern and any(_label_matches(n.label.strip(), {"all": [pattern]})
                               and following.get(n.id, set()) & _ids(mapping.get(target))
                               for n in diagram.nodes if not n.is_container):
                continue
        if not any(has_edge(a, b) for a, b in options):
            missing_edges.append(" or ".join(f"{a} -> {b}" for a, b in options))

    # after a move: the old connection must be gone (directly or through unnamed steps)
    for a, b in checklist.get("gone_edges", []):
        if has_edge(a, b):
            missing_edges.append(f"{a} -> {b} should be gone")

    unlabelled = []
    for step in checklist.get("labelled_branches", []):
        node_ids = _ids(mapping.get(step))
        out = [e for e in diagram.edges if e.source in node_ids]

        def labelled(e):  # on the arrow, an answer box it leads to ("Yes", "No: …"), or answer text on its line
            target, source = diagram.node(e.target), diagram.node(e.source)
            if e.label.strip() or (target and re.match(r"\s*(yes|no)\b", target.label, re.I)):
                return True
            if not (source and target and source.center() and target.center()):
                return False
            sb, tb = source.box(), target.box()

            def in_gap(cx, cy):  # between the two boxes (the arrow may bend around)
                if max(sb[3], tb[3]) - min(sb[1], tb[1]) and (min(sb[3], tb[3]) <= cy <= max(sb[1], tb[1])):
                    return min(sb[0], tb[0]) - 40 <= cx <= max(sb[2], tb[2]) + 40
                if min(sb[2], tb[2]) <= cx <= max(sb[0], tb[0]):
                    return min(sb[1], tb[1]) - 40 <= cy <= max(sb[3], tb[3]) + 40
                return False
            return any(re.match(r"\s*(yes|no)\b", t["label"], re.I) and len(t["label"].split()) <= 4 and (
                _to_segment((t["x"] + t["w"] / 2, t["y"] + t["h"] / 2), source.center(), target.center()) <= 40
                or in_gap(t["x"] + t["w"] / 2, t["y"] + t["h"] / 2)) for t in diagram.texts)
        if len(out) < 2 or not all(labelled(e) for e in out):
            unlabelled.append(step)
    return missing_edges, unlabelled


def _groups(diagram, checklist, mapping, within=None):
    """For each required group: a container holding all its members and none of the
    excluded steps."""
    if within is None:
        within = descendants(containers(diagram))
    missing = []
    for group in checklist.get("groups", []):
        members = [_ids(mapping.get(m)) for m in group["members"]]
        excluded = set().union(*(_ids(mapping.get(x)) for x in group.get("excluding", []))) if group.get("excluding") else set()
        ok = any(all(ids & inside for ids in members) and not (excluded & inside)
                 for inside in within.values())
        if not ok:
            missing.append(group)
    return missing


def _below(diagram, checklist, mapping):
    """For each [step, "all"]: no other step sits lower, i.e. has its centre below the
    step's bottom edge. A step beside it on the same row is fine: "at the bottom" doesn't
    say alone."""
    problems = []
    for step, _ in checklist.get("below", []):
        node = diagram.node(next(iter(_ids(mapping.get(step))), None)) if mapping.get(step) else None
        others = [diagram.node(i) for s, v in mapping.items() if s != step for i in _ids(v)]
        if not node or not node.center() or any(o is None or not o.center() for o in others):
            problems.append(f"{step}: no positions to check")
        elif any(o.center()[1] > node.box()[3] for o in others):
            problems.append(f"{step} isn't at the bottom: another step sits lower")
    return problems


def lane_containers(diagram, parents, rule, rules=None, headers=None):
    """The containers that are this lane: titled with the lane's name, or untitled and
    holding a header box with the lane's name at its left or top edge (a lane drawn as a
    rectangle with its title in a box at its edge, as on Excalidraw). With all the lanes'
    rules, a title naming two roles ("Reviewer (usually the team lead)") is the one it names
    first; the header boxes found are added to `headers`."""
    out = [c.id for c in diagram.nodes if c.is_container and _names(c.label, rule, rules)]
    boxes = [n.box() for n in diagram.nodes if not n.is_container and n.box()]
    linked = _linked(diagram)
    for c in diagram.nodes:
        if not c.is_container or c.label.strip():
            continue
        for n in diagram.nodes:
            if not n.is_container and n.id not in linked and _is_header(n, rule, rules) and (
                    (parents.get(n.id) == c.id and _at_edge(n.box(), c.box(), others=boxes))
                    or (_beside(n.box(), c.box()) and parents.get(n.id) == c.parent)):  # not inside another lane
                if c.id not in out:
                    out.append(c.id)
                if headers is not None:
                    headers.add(n.id)
    return out


def _linked(diagram):
    """Shapes an arrow starts or ends at: steps, not lane headers."""
    return {i for e in diagram.edges for i in (e.source, e.target) if i}


def _first(label, rule):
    text = re.sub(r"\s+", " ", label.lower())
    found = [m.start() for p in rule.get("all", []) for m in [re.search(p, text)] if m]
    return min(found) if found else len(text)


def _names(label, rule, rules=None):
    """The label names this lane: it matches the lane's rule, and names no other lane first."""
    if not _label_matches(label, rule):
        return False
    return not rules or all(_first(label, rule) <= _first(label, r) for r in rules
                            if r is not rule and _label_matches(label, r))


HEADER_LENGTH = 80  # a lane's header names the role (and may say what it does), not a whole step


def _is_header(node, rule, rules=None):
    return len(node.label.strip()) <= HEADER_LENGTH and _names(node.label, rule, rules)


def _at_edge(b, cb, tolerance=32, others=()):
    """A box inside a lane at the edge where its title goes, set in by a padding at most:
    the top of a column (a lane taller than wide), the left end of a row; and the first box
    from that edge (not a step standing near the edge of a narrow lane)."""
    if not (b and cb):
        return False
    edge = 1 if cb[3] - cb[1] > cb[2] - cb[0] else 0  # a column's title at its top, a row's at its left
    if abs(b[edge] - cb[edge]) > tolerance:
        return False
    return not any(o != b and _inside(o, cb) and o[edge] < b[edge] - 1 for o in others)


def _beside(b, cb, tolerance=24):
    """A box just outside another's left or top edge, along most of it (a lane's header)."""
    if not (b and cb):
        return False
    overlap_y = min(b[3], cb[3]) - max(b[1], cb[1])
    overlap_x = min(b[2], cb[2]) - max(b[0], cb[0])
    return (abs(b[2] - cb[0]) <= tolerance and overlap_y >= 0.8 * min(b[3] - b[1], cb[3] - cb[1])) or \
        (abs(b[3] - cb[1]) <= tolerance and overlap_x >= 0.8 * min(b[2] - b[0], cb[2] - cb[0]))


def _lanes(diagram, checklist, mapping):
    """Swimlanes: every lane found (a container, by its title), every step with a `lane`
    inside it, every handoff (a connection from a step in one lane to a step in another),
    and the `top_lane` first (topmost for lanes laid out in rows, leftmost for columns)."""
    lanes = checklist.get("lanes")
    if not lanes:
        return []
    parents = containers(diagram, by_center=True)
    within = descendants(parents)
    found = {k: lane_containers(diagram, parents, r, list(lanes.values())) for k, r in lanes.items()}
    problems = [f"lane {k} not found" for k, ids in found.items() if not ids]
    for step, rule in checklist["nodes"].items():
        if rule.get("lane") and _ids(mapping.get(step)) and found.get(rule["lane"]):
            if not any(set(ancestors(i, parents)) & set(found[rule["lane"]]) for i in _ids(mapping.get(step))):
                problems.append(f"{step} isn't in lane {rule['lane']}")
    following = _graph(diagram, {})
    members = {k: set().union(*(within.get(c, set()) for c in ids)) if ids else set() for k, ids in found.items()}
    for a, b in checklist.get("handoffs", []):
        if not any(t in members.get(b, ()) for s in members.get(a, ()) for t in following.get(s, ())):
            problems.append(f"no handoff from lane {a} to lane {b}")
    top = checklist.get("top_lane")
    if top and found.get(top):
        boxes = {k: diagram.node(ids[0]).box() for k, ids in found.items() if ids and diagram.node(ids[0]).box()}
        if top not in boxes or len(boxes) < 2:
            problems.append(f"lane {top}: no positions to check")
        else:
            # "at the top": the topmost lane passes; with lanes side by side in columns (their
            # tops aligned), the leftmost passes too. Clusters scattered over the page
            # aren't columns: only "topmost" counts for them.
            topmost = not any(b[1] < boxes[top][1] for k, b in boxes.items() if k != top)
            tops = [b[1] for b in boxes.values()]
            columns = max(tops) - min(tops) <= 0.1 * max(b[3] - b[1] for b in boxes.values())
            leftmost = not any(b[0] < boxes[top][0] for k, b in boxes.items() if k != top)
            if not (topmost or (columns and leftmost)):
                problems.append(f"lane {top} doesn't come first")
    return problems


def _all_text(diagram):
    return re.sub(r"\s+", " ", " ".join([n.label for n in diagram.nodes] + [e.label for e in diagram.edges]).lower())


def _wording(diagram, checklist):
    """Steps that must be gone, words that must appear, words that must not."""
    steps = [n for n in diagram.nodes if not n.is_container]
    text = _all_text(diagram)
    problems = [f"{k} should be gone" for k, rule in checklist.get("absent", {}).items()
                if any(_label_matches(n.label, rule) for n in steps)]
    problems += [f"missing words: {p}" for p in checklist.get("texts", []) if not re.search(p, text)]
    problems += [f"words that should be gone: {p}" for p in checklist.get("no_texts", []) if re.search(p, text)]
    return problems


def score_steps(diagram, checklist):
    mapping = match_nodes(diagram, checklist)
    missing_edges, unlabelled = _check(diagram, checklist, mapping)
    extra_edges = [x.replace(" should be gone", "") for x in missing_edges if x.endswith(" should be gone")]
    missing_edges = [x for x in missing_edges if not x.endswith(" should be gone")]
    groups_missing = _groups(diagram, checklist, mapping)
    below = _below(diagram, checklist, mapping)
    # a read-back with no positions at all (an Eraser diagram written as code, before its
    # positions were read from its export): "at the bottom" can't be checked, so it isn't failed
    unchecked = [p for p in below if p.endswith("no positions to check")] \
        if any(n.startswith("positions: none read") for n in diagram.notes) else []
    below = [p for p in below if p not in unchecked]
    lanes = _lanes(diagram, checklist, mapping)
    wording = _wording(diagram, checklist)
    missing_nodes = [s for s, n in mapping.items() if not n]
    matched = set().union(*(_ids(v) for v in mapping.values())) if mapping else set()
    rules = checklist["nodes"]
    decisions = [s for s, rule in rules.items() if rule.get("decision")]
    return {
        "passed": not (missing_nodes or missing_edges or extra_edges or unlabelled or groups_missing or below or lanes
                       or wording),
        "steps_found": f"{len(rules) - len(missing_nodes)}/{len(rules)}",
        "missing_steps": missing_nodes,
        "missing_connections": missing_edges,
        "extra_connections": extra_edges,
        "unlabelled_branches": unlabelled,
        "missing_groups": [g["members"] for g in groups_missing],
        "position_problems": below,
        "unchecked": unchecked,
        "lane_problems": lanes,
        "wording_problems": wording,
        "decision_shapes": sum(1 for s in decisions if mapping.get(s) and any(
            diagram.node(i).is_decision for i in _ids(mapping[s]))),
        "extra_nodes": len([n for n in diagram.nodes if not n.is_container and n.id not in matched]),
        "mapping": {s: (sorted(_ids(n))[0] if len(_ids(n)) == 1 else sorted(_ids(n)) or None,
                        diagram.node(sorted(_ids(n))[0]).label if _ids(n) else None) for s, n in mapping.items()},
    }


# ---------------------------------------------------------------- ER diagrams

def table_text(diagram, node, parents):
    """A table's name and columns: its own text, and the text of what sits inside it."""
    inside = descendants(parents).get(node.id, set())
    return "\n".join([node.label] + [diagram.node(i).label for i in sorted(inside) if diagram.node(i)])


def _stacked(diagram, parents, tolerance=8):
    """Boxes stacked under a table's name box, touching it, with the same left edge and width:
    a table drawn as a title box over a column box (or a column box per row). Each stacked box
    is treated as inside the box above it."""
    container_ids = {n.id for n in diagram.nodes if n.is_container}
    # tables may sit inside a group (a zone around them all): only boxes inside another box are out
    boxes = [n for n in diagram.nodes if n.box() and not n.is_container
             and (n.id not in parents or parents[n.id] in container_ids)]
    stacked = dict(parents)
    for lower in boxes:
        x0, y0, x1, _ = lower.box()
        above = [u for u in boxes if u is not lower and abs(u.box()[0] - x0) <= tolerance
                 and abs(u.box()[2] - x1) <= tolerance and -tolerance <= y0 - u.box()[3] <= tolerance]
        if above:
            stacked[lower.id] = above[0].id
    return stacked


def _table_frames(diagram, checklist):
    """An unlabelled shape wrapping a table's name is that table's frame, a container, even when the
    product didn't make it one (a rectangle drawn around a table, its name and columns inside)."""
    import copy
    names = [_norm(spec["name"]) for spec in checklist["tables"].values()]
    first = lambda n: _norm(re.split(r"\n|\||:|\(|\[|-{3,}|\s{2,}", n.label.strip() or " ")[0])
    titled = [n for n in diagram.nodes if n.box() and first(n) in names]
    frames = [f.id for f in diagram.nodes if f.box() and not f.is_container and not f.label.strip()
              and any(t is not f and _inside(t.box(), f.box()) for t in titled)]
    if not frames:
        return diagram
    out = copy.deepcopy(diagram)
    for n in out.nodes:
        if n.id in frames:
            n.is_container = True
    return out


def score_er(diagram, checklist):
    diagram = _table_frames(diagram, checklist)
    parents = _stacked(diagram, containers(diagram))
    first_line = lambda n: _norm(re.split(r"\n|\||:|\(|\[|-{3,}|\s{2,}", n.label.strip() or " ")[0])
    container_ids = {n.id for n in diagram.nodes if n.is_container}
    tops = [n for n in diagram.nodes if n.id not in parents or n.is_container or parents[n.id] in container_ids]
    tables, missing_tables, missing_columns, shown, total_columns = {}, [], {}, 0, 0

    def named(n, spec):
        pattern = spec.get("name_pattern")
        return re.search(pattern, first_line(n)) if pattern else first_line(n) == _norm(spec["name"])
    titles = {n.id for n in tops for spec in checklist["tables"].values() if named(n, spec)}

    def own_frame(node_id):
        """The frame right around a table's name, if no other table's name is inside it."""
        frame = parents.get(node_id)
        if not frame or not diagram.node(frame):
            return None
        if any(t != node_id and frame in ancestors(t, parents) for t in titles):
            return None
        return frame
    def full_text(node):
        """A table's name and columns, with what a frame around its name alone holds (shapes, and
        free text: columns written as text)."""
        text = table_text(diagram, node, parents)
        frame = own_frame(node.id)
        if frame:
            fb = diagram.node(frame).box()
            loose = [t["label"] for t in diagram.texts if fb and fb[0] <= t["x"] + t["w"] / 2 <= fb[2]
                     and fb[1] <= t["y"] + t["h"] / 2 <= fb[3]]
            text = "\n".join([text, diagram.node(frame).label]  # the frame's own text: columns written in the box
                             + [diagram.node(i).label for i in sorted(descendants(parents).get(frame, set()))
                                if diagram.node(i) and i != node.id] + loose)
        return text
    within_all = descendants(parents)

    def members(node):
        """A table's shapes: its name, what sits inside it, and the frame right around it."""
        out = {node.id} | within_all.get(node.id, set())
        frame = own_frame(node.id)
        if frame:
            out |= {frame} | within_all.get(frame, set())
        return out
    candidates = {key: [n for n in tops if named(n, spec)] for key, spec in checklist["tables"].items()}
    linked_ids = {}
    for e in diagram.edges:
        linked_ids.setdefault(e.source, set()).add(e.target)
        linked_ids.setdefault(e.target, set()).add(e.source)
    candidate_members = {n.id: members(n) for found in candidates.values() for n in found}

    def keys_shown(spec, node):
        text = full_text(node)
        return sum(1 for c in spec.get("key_columns", []) if _norm(c) in _norm(text)) + \
            sum(1 for p in spec.get("key_patterns", []) if re.search(p, text.lower()))

    # several shapes named like a table (a legend chip, an earlier copy of the diagram left
    # beside the new one): read the tables as one diagram, the connected set of tables that
    # carries the most relations; each table from it, else the one showing its keys
    def joined(a, b):
        reached = set().union(*(linked_ids.get(i, set()) for i in candidate_members[a.id]))
        return bool(candidate_members[b.id] & reached)
    shapes = [(key, n) for key, found in candidates.items() for n in found]
    component = {}
    for key, n in shapes:
        if n.id in component:
            continue
        component[n.id] = n.id
        frontier = [n]
        while frontier:
            current = frontier.pop()
            for _, other in shapes:
                if other.id not in component and joined(current, other):
                    component[other.id] = n.id
                    frontier.append(other)

    def relations_in(root):
        held = 0
        for a, b in checklist["relations"]:
            if any(component[x.id] == root and component[y.id] == root and (joined(x, y) or x is y and joined(x, x))
                   for x in candidates.get(a, []) for y in candidates.get(b, [])):
                held += 1
        return held
    roots = {component[n.id] for _, n in shapes}
    best_root = max(roots, key=lambda r: (relations_in(r), sum(1 for _, n in shapes if component[n.id] == r)),
                    default=None)

    def keys_count(key, n):
        return keys_shown(checklist["tables"][key], n)
    chosen = {}
    for key, found in candidates.items():
        if not found:
            continue
        inside = [n for n in found if component[n.id] == best_root]
        pool = inside if inside and max(keys_count(key, n) for n in inside) >= max(keys_count(key, n) for n in found) \
            else found
        chosen[key] = max(pool, key=lambda n, key=key: (keys_count(key, n), len(full_text(n))))

    for key, spec in checklist["tables"].items():
        found = candidates[key]
        if not found:
            missing_tables.append(spec["name"])
            continue
        node = chosen[key]
        tables[key] = node.id
        text = full_text(node)
        # keys (primary and foreign) decide the pass; other columns are counted
        lacking = [c for c in spec.get("key_columns", []) if _norm(c) not in _norm(text)]
        lacking += [p for p in spec.get("key_patterns", []) if not re.search(p, text.lower())]
        if lacking:
            missing_columns[spec["name"]] = lacking
        others = spec.get("columns", [])
        total_columns += len(others)
        shown += sum(1 for c in others if _norm(c) in _norm(text))
    owner = {}  # every node to the table it belongs to (a column row belongs to its table)
    within = descendants(parents)
    for key, node_id in tables.items():
        owner[node_id] = key
        for child in within.get(node_id, set()):
            owner.setdefault(child, key)
        # a frame around the table's name and nothing else that is a table: the frame is the table
        # (connectors drawn to the frame, the name a text inside it)
        frame = own_frame(node_id)
        if frame:
            owner.setdefault(frame, key)
            for child in within.get(frame, set()):
                owner.setdefault(child, key)
    linked = set()
    for e in diagram.edges:
        a, b = owner.get(e.source), owner.get(e.target)
        if a and b:
            linked.add(frozenset((a, b)))
    missing_relations = [f"{a} - {b}" for a, b in checklist["relations"] if frozenset((a, b)) not in linked]
    total = len(checklist["tables"])
    return {
        "passed": not (missing_tables or missing_columns or missing_relations),
        "steps_found": f"{total - len(missing_tables)}/{total}",
        "missing_steps": missing_tables, "missing_key_columns": missing_columns,
        "other_columns_shown": f"{shown}/{total_columns}",
        "missing_connections": missing_relations,
        "mapping": {k: (v, diagram.node(v).label[:60]) for k, v in tables.items()},
    }


# ---------------------------------------------------------------- sequence diagrams

def score_sequence(diagram, checklist):
    mergeable = {frozenset(p) for p in checklist.get("may_merge", [])}
    found = {k: {n.id for n in diagram.nodes if _label_matches(n.label, r)}
             for k, r in checklist["participants"].items()}
    for a in found:  # a node can stand for two participants only if they may merge
        for b in found:
            if a < b and frozenset((a, b)) not in mergeable:
                shared = found[a] & found[b]
                if shared:  # give it to the participant it matches more specifically
                    keep = a if len(found[a]) <= len(found[b]) else b
                    for k in (a, b):
                        if k != keep:
                            found[k] -= shared
    missing = [k for k, ids in found.items() if not ids]
    messages = sorted([e for e in diagram.edges if e.source and e.target],
                      key=lambda e: (e.order is None, e.order if e.order is not None else 0))
    # a note right after a message, over one of its participants, is part of it: the details
    # of a request written under its arrow ("GET /authorize", then a note with its parameters)
    texts = [m.label for m in messages]
    for note in sorted(diagram.sequence_notes or [], key=lambda n: n["order"]):
        before = [i for i, m in enumerate(messages) if m.order is not None and m.order < note["order"]]
        if before:
            i = max(before, key=lambda k: messages[k].order)
            if {messages[i].source, messages[i].target} & set(note.get("over") or []):
                texts[i] += "\n" + note["label"]
    def find(wanted, position, used=()):
        sources = set().union(*(found[p] for p in wanted["from"]))
        targets = set().union(*(found[p] for p in wanted["to"]))
        return next((i for i in range(position, len(messages))
                     if i not in used and messages[i].source in sources and messages[i].target in targets
                     and re.search(wanted["label"], texts[i].lower())), None)

    def candidates(wanted, position, taken, limit=6):
        out = []
        i = find(wanted, position, taken)
        while i is not None and len(out) < limit:
            out.append(i)
            i = find(wanted, i + 1, taken)
        return out

    # Each message on its own arrow, in order; "together": a group in any order; "branch"
    # (an error path): after the steps before it, but the steps after it needn't follow it,
    # so an error drawn at the end, after the whole happy path, counts. The assignment of
    # arrows kept is the one that finds the most messages, not the first match for each; an
    # "anywhere" message starts a scenario of its own, searched from the start again. An
    # arrow "error=invalid_grant" mustn't be used up as the access-denied error when
    # "error=access_denied" comes later.
    entries = [(w["together"] if "together" in w else [w], bool(w.get("branch"))) for w in checklist["messages"]]
    total_wanted = sum(len(g) for g, _ in entries)
    best = {"hits": -1, "assign": {}}

    def search(i, position, taken, assign, hits):
        if hits + sum(len(g) for g, _ in entries[i:]) <= best["hits"]:
            return
        if i == len(entries):
            best.update(hits=hits, assign=dict(assign))
            return
        group, branch = entries[i]
        if any(one.get("anywhere") for one in group):  # a scenario of its own: from the start again
            position = 0
        options = [candidates(one, position, taken) + [None] for one in group]
        for combo in itertools.product(*options):
            chosen = [c for c in combo if c is not None]
            if len(set(chosen)) < len(chosen):
                continue
            for k, c in enumerate(combo):
                assign[(i, k)] = c
            search(i + 1, position if branch or not chosen else max(chosen) + 1, taken | set(chosen),
                   assign, hits + len(chosen))
            if best["hits"] == total_wanted:
                return

    search(0, 0, frozenset(), {}, 0)
    missing_messages = [f"{'/'.join(one['from'])} -> {'/'.join(one['to'])}: {one['label']}"
                        for i, (group, _) in enumerate(entries) for k, one in enumerate(group)
                        if best["assign"].get((i, k)) is None]
    total = len(checklist["participants"])
    return {
        "passed": not (missing or missing_messages),
        "steps_found": f"{total - len(missing)}/{total}",
        "missing_steps": missing, "missing_connections": missing_messages,
        "messages_found": f"{sum(len(m.get('together', [m])) for m in checklist['messages']) - len(missing_messages)}"
                          f"/{sum(len(m.get('together', [m])) for m in checklist['messages'])}",
        "mapping": {k: (sorted(v), [diagram.node(i).label for i in sorted(v)]) for k, v in found.items()},
    }


# ---------------------------------------------------------------- timelines

def score_timeline(diagram, checklist):
    """Every milestone found with its date, in order along the timeline. The date may be
    in the milestone's own shape, in a shape connected to it, or in the nearest shape
    holding a date (an axis label)."""
    items = checklist["timeline"]
    from harness.graph import Node
    # milestones may be free text beside a dot on a line: positioned free text counts as shapes here
    nodes = [n for n in diagram.nodes if not n.is_container] + [
        Node(id=f"text:{k}", label=t["label"], kind="text", x=t["x"], y=t["y"], w=t["w"], h=t["h"])
        for k, t in enumerate(diagram.texts)]
    found, missing, undated = [], [], []
    used = set()
    for item in items:
        candidates = [n for n in nodes if n.id not in used and _label_matches(n.label, {"all": [item["label"]]})]
        if not candidates:
            missing.append(item["label"])
            continue
        # several shapes may match (a section title, the milestone): the one with its date wins
        node = next((n for n in candidates if _dated(diagram, nodes, n, item["date"])), candidates[0])
        used.add(node.id)
        found.append((item, node))
        if not _dated(diagram, nodes, node, item["date"]):
            undated.append(item["label"])
    order_problems = []
    placed = [(i, n.center(), n) for i, (_, n) in enumerate(found) if n.center()]
    if len(placed) >= 2:
        if not _in_reading_order([c for _, c, _ in placed], [n for _, _, n in placed]):
            order_problems.append("milestones aren't in date order along the timeline")
    elif found:
        order_problems.append("no positions to check the order")
    # phases: each milestone inside a section, frame or band titled with its phase
    phase_problems = []
    by_item = {id(item): n for item, n in found}
    for phase in checklist.get("phases", []):
        members = [by_item.get(id(items[i])) for i in phase["members"]]
        outside = [items[i]["label"] for i, n in zip(phase["members"], members) if n and not _held_by(diagram, n, phase["label"])]
        if outside:
            phase_problems.append(f"{len(outside)} milestone(s) not in the {phase.get('name', phase['label'])} group")
    return {
        "passed": not (missing or undated or order_problems or phase_problems),
        "group_problems": phase_problems,
        "steps_found": f"{len(found)}/{len(items)}",
        "missing_steps": missing, "missing_dates": undated, "position_problems": order_problems,
        "mapping": {item["label"]: (n.id, n.label[:60]) for item, n in found},
    }


def _held_by(diagram, node, pattern):
    """The node sits in a group titled with the pattern: a container it's in (by the reader's
    parents or by position), or a shape around it, titled itself or holding a title (a box or
    free text) at its top or left."""
    rule = {"all": [pattern]}
    parents = containers(diagram)
    if any(_label_matches(diagram.node(a).label, rule) for a in ancestors(node.id, parents) if diagram.node(a)):
        return True
    b = node.box()
    if not b:
        return False
    for shape in diagram.nodes:
        sb = shape.box()
        if shape is node or not sb or not _inside(b, sb) or sb == b:
            continue
        if _label_matches(shape.label, rule):
            return True
        titles = [n.label for n in diagram.nodes if n is not node and n.box() and _inside(n.box(), sb)
                  and (n.box()[1] - sb[1] < 0.25 * (sb[3] - sb[1]) or n.box()[0] - sb[0] < 0.25 * (sb[2] - sb[0]))]
        titles += [t["label"] for t in diagram.texts  # by its centre: a title may be wider than a narrow band
                   if sb[0] <= t["x"] + t["w"] / 2 <= sb[2] and sb[1] <= t["y"] + t["h"] / 2 <= sb[1] + 0.25 * (sb[3] - sb[1])]
        if any(_label_matches(t, rule) for t in titles):
            return True
    return False


def _in_reading_order(centers, nodes):
    """Milestones in date order along the timeline: along one axis; or in rows (or columns)
    read one after the other, each row either way (wrapped or snaking timelines)."""
    xs, ys = [c[0] for c in centers], [c[1] for c in centers]
    main = 0 if max(xs) - min(xs) >= max(ys) - min(ys) else 1  # the timeline's direction
    values = [c[main] for c in centers]
    if all(b >= a - 1 for a, b in zip(values, values[1:])):
        return True
    for axis in (1, 0):  # rows (bands along y), then columns (bands along x)
        other = 1 - axis
        size = sorted((n.h if axis == 1 else n.w) or 0 for n in nodes)[len(nodes) // 2] or 1
        bands, current = [], [centers[0]]
        for a, b in zip(centers, centers[1:]):
            if abs(b[axis] - a[axis]) <= size / 2:
                current.append(b)
            else:
                bands.append(current)
                current = [b]
        bands.append(current)
        starts = [band[0][axis] for band in bands]
        if len(bands) > 1 and all(b > a for a, b in zip(starts, starts[1:])) and all(
                all(y >= x - 1 for x, y in zip([c[other] for c in band], [c[other] for c in band][1:])) or
                all(y <= x + 1 for x, y in zip([c[other] for c in band], [c[other] for c in band][1:]))
                for band in bands):
            return True
    return False


def _dated(diagram, nodes, node, date_pattern):
    text = lambda n: re.sub(r"\s+", " ", n.label.lower())
    if re.search(date_pattern, text(node)):
        return True
    linked = {e.target for e in diagram.edges if e.source == node.id} | {e.source for e in diagram.edges if e.target == node.id}
    if any(re.search(date_pattern, text(n)) for n in nodes if n.id in linked):
        return True
    center = node.center()
    dated = [n for n in nodes if n is not node and n.center() and re.search(date_pattern, text(n))]
    if center and dated:
        nearest = min(dated, key=lambda n: (n.center()[0] - center[0]) ** 2 + (n.center()[1] - center[1]) ** 2)
        others = [n for n in nodes if n is not node and n.center() and n is not nearest]
        d = lambda a, b: ((a.center()[0] - b.center()[0]) ** 2 + (a.center()[1] - b.center()[1]) ** 2) ** 0.5
        # the date's shape must be this milestone's closest neighbour, not another's
        return all(d(nearest, node) <= d(nearest, o) for o in others if not re.search(date_pattern, text(o)))
    return False


# ---------------------------------------------------------------- note clusters

def score_clusters(diagram, checklist):
    """Every note found word for word; the notes grouped like the answer key (adjusted
    Rand index); every group titled. Groups are containers (sections, frames, zones), or
    notes standing close together when there are none."""
    spec = checklist["clusters"]
    notes = spec["notes"]
    nodes = [n for n in diagram.nodes if not n.is_container]
    words = lambda t: set(re.findall(r"[a-z0-9']+", t.lower()))
    # best pairs first: how much of the note a shape holds, then how close the two texts are
    # overall, so "I lost my card" doesn't take the shape of "What should I do if I lost my card?"
    taken, matched = set(), {}
    pairs = []
    node_words = {n.id: words(n.label) for n in nodes}
    for i, note in enumerate(notes):
        target = words(note["text"])
        for n in nodes:
            shared = len(target & node_words[n.id])
            cover = shared / max(len(target), 1)
            if cover >= spec.get("min_overlap", 0.8):
                pairs.append((cover, shared / max(len(target | node_words[n.id]), 1), i, n))
    for cover, close, i, n in sorted(pairs, key=lambda p: (-p[0], -p[1], p[2])):
        if i not in matched and n.id not in taken:
            matched[i] = n
            taken.add(n.id)
    missing = [note["text"][:60] for i, note in enumerate(notes) if i not in matched]
    parents = containers(diagram)
    found = matched
    matched = {i: n for i, n in matched.items() if notes[i].get("group")}  # group null: any group will do
    truth = [notes[i]["group"] for i in matched]
    readings = []  # ways to read the groups; the favourable one counts
    if any(n.id in parents for n in matched.values()):
        readings.append({i: parents.get(n.id, "(ungrouped)") for i, n in matched.items()})
    else:
        readings.append(_by_proximity(matched))
        titled = _by_title(diagram, nodes, matched, taken)
        if titled:
            readings.append(titled)
        headed = _by_heading(diagram, nodes, matched, taken)
        if headed:
            readings.append(headed)
    key_groups = len(set(truth))

    def agreement(groups):
        """Agreement with the key, a finer split allowed: each group counts as the need most
        of its notes share (two groups for two kinds of one need both count as that need), with at most
        twice the key's number of groups."""
        predicted = [groups[i] for i in matched]
        if not matched:
            return 0.0, 0.0
        exact = adjusted_rand(truth, predicted)
        if spec.get("exact") or len(set(predicted)) > 2 * key_groups:  # exact: after a merge, no finer split
            return exact, exact
        majority = {}
        for g in set(predicted):
            members = [t for t, p in zip(truth, predicted) if p == g]
            majority[g] = max(sorted(set(members)), key=members.count)
        return max(exact, adjusted_rand(truth, [majority[p] for p in predicted])), exact

    def untitled_groups(groups):
        out = []
        for group in {groups[i] for i in matched}:
            if str(group).startswith("title-"):
                continue
            container = diagram.node(group)
            if container and container.label.strip():
                continue
            if container and container.box() and _text_inside_top(diagram, container):
                continue  # titled by free text across its top (a FigJam section's heading)
            if container and container.box() and _header_inside_top(diagram, container, taken):
                continue  # titled by a header box across its top (a colored title bar)
            members = [matched[i] for i in matched if groups[i] == group]
            if not container and _title_near(diagram, nodes, members, set(taken)):
                continue
            out.append(group)
        return out

    wording = [f"missing words: {p}" for p in checklist.get("texts", [])
               if not re.search(p, _all_text(diagram) + " " + " ".join(t["label"].lower() for t in diagram.texts))]
    threshold = spec.get("min_agreement", 0.8)
    # the favourable reading: one that passes, then the best agreement, then every group titled
    groups = max(readings, key=lambda g: (agreement(g)[0] >= threshold and not untitled_groups(g),
                                          agreement(g)[0], -len(untitled_groups(g))))
    predicted = [groups[i] for i in matched]
    ari, exact = agreement(groups)
    untitled = untitled_groups(groups)
    return {
        "passed": not missing and ari >= threshold and not untitled and not wording,
        "wording_problems": wording,
        "steps_found": f"{len(found)}/{len(notes)}",
        "missing_steps": missing, "groups": len(set(predicted)), "agreement": round(ari, 3),
        "agreement_exact": round(exact, 3),
        "agreement_needed": threshold, "untitled_groups": len(untitled),
    }


def _by_proximity(matched):
    """Notes whose edges are less than half a typical note apart belong together (chains
    of such neighbours make one group)."""
    items = [(i, n) for i, n in matched.items() if n.center()]
    sizes = sorted(max(n.w or 0, n.h or 0) for _, n in items) or [0]
    reach = 0.5 * sizes[len(sizes) // 2]
    group = {i: i for i, _ in items}

    def root(i):
        while group[i] != i:
            i = group[i]
        return i

    for a, (i, n) in enumerate(items):
        for j, m in items[a + 1:]:
            gap = max(abs(n.center()[0] - m.center()[0]) - ((n.w or 0) + (m.w or 0)) / 2,
                      abs(n.center()[1] - m.center()[1]) - ((n.h or 0) + (m.h or 0)) / 2, 0)
            if gap <= reach:
                group[root(i)] = root(j)
    return {i: f"near-{root(i)}" for i, _ in items} | {i: "(no position)" for i in matched if i not in group}


def _by_title(diagram, nodes, matched, notes):
    """Each note under the title heading its column (the closest one above it, overlapping it
    across), else beside its row (the closest one to its left): groups laid out as titled
    columns or rows with no frame around them."""
    titles = [(n.id, n.box()) for n in nodes if n.id not in notes and n.box()] + \
        [(f"text{k}", (t["x"], t["y"], t["x"] + t["w"], t["y"] + t["h"])) for k, t in enumerate(diagram.texts)]
    if not titles:
        return None
    groups = {}
    for i, n in matched.items():
        b = n.box()
        if not b:
            groups[i] = "(no position)"
            continue
        above = [(b[1] - t[3], tid) for tid, t in titles if t[0] < b[2] and t[2] > b[0] and t[3] <= b[1] + 1]
        left = [(b[0] - t[2], tid) for tid, t in titles if t[1] < b[3] and t[3] > b[1] and t[2] <= b[0] + 1]
        pick = min(above or left, default=None)
        groups[i] = f"title-{pick[1]}" if pick else f"alone-{i}"
    return groups


def _header_inside_top(diagram, container, notes):
    """A labelled box inside a container, in its top part, that isn't one of the notes: the
    container's title bar."""
    x0, y0, x1, y1 = container.box()
    for n in diagram.nodes:
        if n.id in notes or n.id == container.id or n.is_container or not n.label.strip() or not n.center():
            continue
        cx, cy = n.center()
        if x0 <= cx <= x1 and y0 <= cy <= y0 + max(80, 0.25 * (y1 - y0)):
            return n.label
    return None


def _by_heading(diagram, nodes, matched, notes):
    """Each note under the heading of its block: the closest title above it whose left edge
    is at or left of the note's (blocks of notes laid out in a grid, each under a heading
    narrower than the block)."""
    titles = [(n.id, n.box()) for n in nodes if n.id not in notes and n.box() and n.label.strip()] + \
        [(f"text{k}", (t["x"], t["y"], t["x"] + t["w"], t["y"] + t["h"])) for k, t in enumerate(diagram.texts)]
    if not titles:
        return None
    groups = {}
    for i, n in matched.items():
        b = n.box()
        if not b:
            groups[i] = "(no position)"
            continue
        above = [(b[1] - t[3], -t[0], tid) for tid, t in titles if t[3] <= b[1] + 1 and t[0] <= b[0] + 8]
        pick = min(above, default=None)
        groups[i] = f"title-{pick[2]}" if pick else f"alone-{i}"
    return groups


def _title_near(diagram, nodes, members, notes):
    """A shape that isn't a note, just above a group of notes or within its block (a title
    note at its corner)."""
    boxes = [m.box() for m in members if m.box()]
    if not boxes:
        return False
    left, top, right, bottom = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                                max(b[2] for b in boxes), max(b[3] for b in boxes))
    near = lambda cx, cy: left - 40 <= cx <= right + 40 and top - 160 <= cy <= bottom
    return any(n.id not in notes and n.center() and near(*n.center()) for n in nodes) or \
        any(near(t["x"] + t["w"] / 2, t["y"] + t["h"] / 2) for t in diagram.texts)


def adjusted_rand(truth, predicted):
    """Adjusted Rand index of two groupings of the same items (1 = identical, 0 = chance)."""
    from collections import Counter
    from math import comb
    n = len(truth)
    if n < 2:
        return 1.0
    pairs = Counter(zip(truth, predicted))
    index = sum(comb(c, 2) for c in pairs.values())
    a = sum(comb(c, 2) for c in Counter(truth).values())
    b = sum(comb(c, 2) for c in Counter(predicted).values())
    expected = a * b / comb(n, 2)
    maximum = (a + b) / 2
    return 1.0 if maximum == expected else (index - expected) / (maximum - expected)


def score(diagram, checklist):
    result = _score(diagram, checklist)
    wanted = checklist.get("requires_object")
    if wanted:  # the product's own object of this type, not shapes drawn to look like one
        result["object_problems"] = [] if wanted in (diagram.object_types or []) else [
            f"not drawn as the product's own {'mind map' if wanted == 'mindmap' else 'sequence diagram'} object"]
        result["passed"] = result["passed"] and not result["object_problems"]
    return result


def _lane_bands(diagram, lanes):
    """Lanes drawn as plain rectangles: an untitled shape holding steps, with a box naming
    one of the lanes at its left or top edge, is a lane container, and the shapes inside
    it are in it (a reader may have put them in the frame around all the lanes)."""
    import copy
    rules = list(lanes.values())
    shapes = [n for n in diagram.nodes if not n.is_container and n.box()]
    linked = _linked(diagram)
    bands = []
    for band in shapes:
        b = band.box()
        inside = [n for n in shapes if n is not band and _inside(n.box(), b)]
        if band.label.strip():
            # a band titled by its own text ("Design"), holding steps: a lane too
            if inside and len(band.label.strip()) <= HEADER_LENGTH \
                    and sum(1 for r in rules if _label_matches(band.label, r)) == 1:
                bands.append(band.id)
            continue
        header = [n for n in inside if n.id not in linked and _at_edge(n.box(), b, others=[m.box() for m in inside])
                  and any(_is_header(n, r) for r in rules)] + \
            [n for n in shapes if n is not band and n.id not in linked and _beside(n.box(), b)
             and any(_is_header(n, r) for r in rules)
             and not any(o is not n and o is not band and not o.label.strip() and _inside(n.box(), o.box())
                         for o in shapes)]  # a header inside another band is that band's
        if header:
            bands.append(band.id)
    if not bands:
        return _header_bands(diagram, lanes)
    out = copy.deepcopy(diagram)
    by_id = {n.id: n for n in out.nodes}
    for i in bands:
        by_id[i].is_container = True
    band_nodes = [by_id[i] for i in bands]
    for n in out.nodes:
        if n.id in bands or not n.box():
            continue
        holders = [c for c in band_nodes if _inside(n.box(), c.box())]
        if holders:
            n.parent = min(holders, key=lambda c: (c.box()[2] - c.box()[0]) * (c.box()[3] - c.box()[1])).id
    for i in bands:  # a band sits where the shape it was is (in the frame)
        by_id[i].parent = diagram.node(i).parent
    return out


def _header_bands(diagram, lanes):
    """Lanes drawn as rows (or columns) with no box of their own: a header box naming each
    lane, the headers lined up down the left edge (or across the top), with dividing lines
    or nothing between the lanes. A lane runs from halfway to the previous header to
    halfway to the next one, across the whole diagram. Only when no lane is a container."""
    import copy
    parents = containers(diagram, by_center=True)
    if any(lane_containers(diagram, parents, r, list(lanes.values())) for r in lanes.values()):
        return diagram
    shapes = [n for n in diagram.nodes if not n.is_container and n.box()]
    headers, linked = [], _linked(diagram)
    for n in shapes:
        if n.id in linked:
            continue
        hits = [k for k, r in lanes.items() if _is_header(n, r, list(lanes.values()))]
        if len(hits) == 1:
            headers.append((hits[0], n))
    best = []
    for axis in (0, 1):  # 0: headers down the left edge, lanes are rows; 1: across the top, columns
        for _, anchor in headers:
            aligned = [(k, n) for k, n in headers if abs(n.box()[axis] - anchor.box()[axis]) <= 24]
            if len({k for k, _ in aligned}) == len(aligned) and len(aligned) > len(best[1] if best else []):
                best = (axis, aligned)
    if not best or len(best[1]) < max(3, (len(lanes) + 1) // 2):
        return diagram
    axis, aligned = best
    along = 1 - axis  # lanes follow one another along this axis
    aligned.sort(key=lambda kn: kn[1].box()[along])
    far = max(n.box()[2 + axis] for n in shapes)
    out = copy.deepcopy(diagram)
    bands = []
    for i, (key, header) in enumerate(aligned):
        h = header.box()
        start = h[along] - ((h[along] - aligned[i - 1][1].box()[2 + along]) / 2 if i else 0)
        end = h[2 + along] + ((aligned[i + 1][1].box()[along] - h[2 + along]) / 2 if i + 1 < len(aligned) else 0)
        x0, y0, x1, y1 = (h[0], start, far, end) if axis == 0 else (start, h[1], end, far)
        band = Node(id=f"lane-band-{i}", label=header.label, kind="lane", x=x0, y=y0, w=x1 - x0, h=y1 - y0,
                    is_container=True, parent=header.parent)
        out.nodes.append(band)
        bands.append(band)
    for n in out.nodes:
        if n.is_container or not n.box():
            continue
        cx, cy = n.center()
        for band in bands:
            b = band.box()
            if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]:
                n.parent = band.id
                break
    return out


def _score(diagram, checklist):
    if checklist.get("lanes"):
        diagram = _lane_bands(diagram, checklist["lanes"])
    if "timeline" in checklist:
        return score_timeline(diagram, checklist)
    if "clusters" in checklist:
        return score_clusters(diagram, checklist)
    if "tables" in checklist:
        return score_er(diagram, checklist)
    if "messages" in checklist:
        return score_sequence(diagram, checklist)
    return score_steps(diagram, checklist)


# ---------------------------------------------------------------- edit stability

MOVED = 40  # diagram units (1 px in our pictures): about two thirds of a typical step's height


def stability(before, after, mapping_before, mapping_after):
    """How far the steps that were there before moved when the diagram was edited.

    Positions come from the product's own read-back. A shift of the whole diagram isn't
    movement: the median shift is taken out first, so only changes in the layout count."""
    moves = []
    for step, before_match in mapping_before.items():
        after_match = mapping_after.get(step)
        if not (before_match and isinstance(before_match[0], str) and after_match and isinstance(after_match[0], str)):
            continue
        a, b = before.node(before_match[0]), after.node(after_match[0])
        if a and b and a.center() and b.center():
            moves.append((step, b.center()[0] - a.center()[0], b.center()[1] - a.center()[1]))
    if not moves:
        return {"steps_compared": 0}
    dx = sorted(m[1] for m in moves)[len(moves) // 2]
    dy = sorted(m[2] for m in moves)[len(moves) // 2]
    distances = {step: round(((x - dx) ** 2 + (y - dy) ** 2) ** 0.5, 1) for step, x, y in moves}
    ordered = sorted(distances.values())
    return {"steps_compared": len(moves), "median_move": ordered[len(ordered) // 2],
            "max_move": ordered[-1], "steps_moved": sum(1 for d in ordered if d > MOVED),
            "moved_threshold": MOVED, "moves": distances}
