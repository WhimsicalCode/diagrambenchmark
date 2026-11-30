"""Score a Diagram against its task's checklist, then measure its layout.

The checklist is written before any run. A run passes when every step is found, every
required connection is there, and every decision's branches are labelled.
"""

import re


def match_nodes(diagram, checklist):
    """Map each checklist step to a node, by its label. Steps may share a node only when
    the checklist allows it (may_merge), e.g. "Decline and email the customer".

    When several shapes could stand for a step (an added "Refund complete" end shape also
    says "refund"), the mapping kept is the one that finds the most steps, then satisfies
    the most required connections and labelled branches: the most favourable reading."""
    nodes = [n for n in diagram.nodes if not n.is_container]
    mergeable = {frozenset(pair) for pair in checklist.get("may_merge", [])}
    candidates = {}
    for step, rule in checklist["nodes"].items():
        candidates[step] = [n.id for n in nodes if _label_matches(n.label, rule)]
    order = sorted(candidates, key=lambda s: len(candidates[s]))
    best, best_key = {}, (-1, -1, -1)

    def search(i, chosen):
        nonlocal best, best_key
        if i == len(order):
            mapping = {step: chosen.get(step) for step in checklist["nodes"]}
            missing_edges, unlabelled = _check(diagram, checklist, mapping)
            key = (sum(1 for v in mapping.values() if v),
                   len(checklist["edges"]) - len(missing_edges),
                   len(checklist.get("labelled_branches", [])) - len(unlabelled))
            if key > best_key:
                best, best_key = mapping, key
            return
        step = order[i]
        for node_id in candidates[step]:
            clash = any(other_node == node_id and frozenset((step, other)) not in mergeable
                        for other, other_node in chosen.items() if other_node)
            if not clash:
                chosen[step] = node_id
                search(i + 1, chosen)
                del chosen[step]
        chosen[step] = None
        search(i + 1, chosen)
        del chosen[step]

    search(0, {})
    return best


def _label_matches(label, rule):
    text = label.lower()
    return all(re.search(p, text) for p in rule.get("all", [])) and \
        not any(re.search(p, text) for p in rule.get("none", []))


def _check(diagram, checklist, mapping):
    """Required connections missing and decisions with unlabelled branches, for a mapping."""
    matched_ids = {n for n in mapping.values() if n}
    following = {}
    for e in diagram.edges:
        if e.source and e.target:
            following.setdefault(e.source, set()).add(e.target)

    def has_edge(a, b):
        """A connection holds if b follows a directly, or through steps the checklist doesn't
        name (e.g. an added "Item received" merge step), never by skipping a named step."""
        na, nb = mapping.get(a), mapping.get(b)
        if not (na and nb):
            return False
        if na == nb:
            return True
        seen, frontier = {na}, [na]
        while frontier:
            for nxt in following.get(frontier.pop(), ()):
                if nxt == nb:
                    return True
                if nxt not in seen and nxt not in matched_ids:
                    seen.add(nxt)
                    frontier.append(nxt)
        return False

    missing_edges = []
    for required in checklist["edges"]:
        options = required["any"] if isinstance(required, dict) else [required]
        if not any(has_edge(a, b) for a, b in options):
            missing_edges.append(" or ".join(f"{a} -> {b}" for a, b in options))

    unlabelled = []
    for step in checklist.get("labelled_branches", []):
        node_id = mapping.get(step)
        out = [e for e in diagram.edges if node_id and e.source == node_id]
        if len(out) < 2 or any(not e.label.strip() for e in out):
            unlabelled.append(step)
    return missing_edges, unlabelled


def score(diagram, checklist):
    mapping = match_nodes(diagram, checklist)
    missing_edges, unlabelled = _check(diagram, checklist, mapping)
    missing_nodes = [s for s, n in mapping.items() if not n]
    matched = {n for n in mapping.values() if n}
    decisions = [s for s, rule in checklist["nodes"].items() if rule.get("decision")]
    return {
        "passed": not missing_nodes and not missing_edges and not unlabelled,
        "steps_found": f"{len(checklist['nodes']) - len(missing_nodes)}/{len(checklist['nodes'])}",
        "missing_steps": missing_nodes,
        "missing_connections": missing_edges,
        "unlabelled_branches": unlabelled,
        "decision_shapes": sum(1 for s in decisions if mapping.get(s) and diagram.node(mapping[s]).is_decision),
        "extra_nodes": len([n for n in diagram.nodes if not n.is_container and n.id not in matched]),
        "mapping": {s: (n, diagram.node(n).label if n else None) for s, n in mapping.items()},
        "layout": layout(diagram),
    }


def layout(diagram):
    """Overlapping shapes, and crossing connectors drawn as straight lines between shape
    centres (an approximation: the tools route connectors their own way)."""
    nodes = [n for n in diagram.nodes if not n.is_container and n.box()]
    if not nodes:
        return {"positions": False}
    overlaps = []
    for i, a in enumerate(nodes):
        for b in nodes[i + 1:]:
            ax0, ay0, ax1, ay1 = a.box()
            bx0, by0, bx1, by1 = b.box()
            if min(ax1, bx1) - max(ax0, bx0) > 1 and min(ay1, by1) - max(ay0, by0) > 1:
                overlaps.append((a.label, b.label))
    segments = []
    for e in diagram.edges:
        s, t = diagram.node(e.source), diagram.node(e.target)
        if s and t and s.center() and t.center() and s is not t:
            segments.append((e.source, e.target, s.center(), t.center()))
    crossings = 0
    for i, (s1, t1, p1, q1) in enumerate(segments):
        for s2, t2, p2, q2 in segments[i + 1:]:
            if {s1, t1} & {s2, t2}:
                continue
            if _segments_cross(p1, q1, p2, q2):
                crossings += 1
    return {"positions": True, "overlapping_pairs": len(overlaps), "overlaps": overlaps,
            "crossings_straight_line": crossings}


def _segments_cross(p1, q1, p2, q2):
    def orient(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        return (v > 1e-9) - (v < -1e-9)
    return orient(p1, q1, p2) * orient(p1, q1, q2) < 0 and orient(p2, q2, p1) * orient(p2, q2, q1) < 0
