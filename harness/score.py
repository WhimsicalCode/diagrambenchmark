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
  order.
"""

import re

SEARCH_LIMIT = 20000  # leaf evaluations in the shape-to-step search


def _label_matches(label, rule):
    text = re.sub(r"\s+", " ", label.lower())  # a line break in a label is a space
    return all(re.search(p, text) for p in rule.get("all", [])) and \
        not any(re.search(p, text) for p in rule.get("none", []))


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


# ---------------------------------------------------------------- containment

def containers(diagram):
    """parent of each node: from the reader (node.parent), else the smallest container
    whose box holds it."""
    parents = {n.id: n.parent for n in diagram.nodes if n.parent}
    boxes = [n for n in diagram.nodes if n.is_container and n.box()]
    for n in diagram.nodes:
        if n.id in parents or not n.box():
            continue
        holders = [c for c in boxes if c is not n and _inside(n.box(), c.box())]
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

def match_nodes(diagram, checklist):
    """Map each checklist step to a node, by its label. Steps may share a node only when
    the checklist allows it (may_merge). A `multi` step (e.g. a status code drawn once
    per decision) maps to every node that matches.

    When several shapes could stand for a step, the mapping kept is the one that finds
    the most steps, then satisfies the most required connections and labelled branches:
    the most favourable reading."""
    nodes = [n for n in diagram.nodes if not n.is_container]
    rules = checklist["nodes"]
    multi = {s: [n.id for n in nodes if _label_matches(n.label, r)] for s, r in rules.items() if r.get("multi")}
    single = {s: r for s, r in rules.items() if not r.get("multi")}
    mergeable = {frozenset(pair) for pair in checklist.get("may_merge", [])}
    multi_ids = {i for ids in multi.values() for i in ids}
    candidates = {s: [n.id for n in nodes if n.id not in multi_ids and _label_matches(n.label, r)]
                  for s, r in single.items()}
    order = sorted(candidates, key=lambda s: len(candidates[s]))
    best, best_key, leaves = {}, (-1, -1, -1), 0

    def search(i, chosen):
        nonlocal best, best_key, leaves
        if leaves >= SEARCH_LIMIT:
            return
        if i == len(order):
            leaves += 1
            mapping = {**{s: chosen.get(s) for s in single}, **{s: ids or None for s, ids in multi.items()}}
            missing_edges, unlabelled = _check(diagram, checklist, mapping)
            key = (sum(1 for v in mapping.values() if v), len(checklist.get("edges", [])) - len(missing_edges),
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
        sources = {e.source} | within.get(e.source, set())
        targets = {e.target} | within.get(e.target, set())
        for s in sources:
            for t in targets:
                following.setdefault(s, set()).add(t)
                if undirected:
                    following.setdefault(t, set()).add(s)
    return following


def _check(diagram, checklist, mapping):
    """Required connections missing and decisions with unlabelled branches, for a mapping."""
    named = set().union(*(_ids(v) for v in mapping.values())) if mapping else set()
    following = _graph(diagram, checklist)

    def has_edge(a, b):
        """b follows a directly, or through steps the checklist doesn't name, never by
        skipping a named step."""
        starts, ends = _ids(mapping.get(a)), _ids(mapping.get(b))
        if not starts or not ends:
            return False
        if starts & ends:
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
        if not any(has_edge(a, b) for a, b in options):
            missing_edges.append(" or ".join(f"{a} -> {b}" for a, b in options))

    unlabelled = []
    for step in checklist.get("labelled_branches", []):
        node_ids = _ids(mapping.get(step))
        out = [e for e in diagram.edges if e.source in node_ids]
        if len(out) < 2 or any(not e.label.strip() for e in out):
            unlabelled.append(step)
    return missing_edges, unlabelled


def _groups(diagram, checklist, mapping):
    """For each required group: a container holding all its members and none of the
    excluded steps."""
    parents = containers(diagram)
    within = descendants(parents)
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
    """For each [step, "all"]: the step's centre is lower than every other step's."""
    problems = []
    for step, _ in checklist.get("below", []):
        node = diagram.node(next(iter(_ids(mapping.get(step))), None)) if mapping.get(step) else None
        others = [diagram.node(i) for s, v in mapping.items() if s != step for i in _ids(v)]
        if not node or not node.center() or any(o is None or not o.center() for o in others):
            problems.append(f"{step}: no positions to check")
        elif any(o.center()[1] >= node.center()[1] for o in others):
            problems.append(f"{step} isn't below every other step")
    return problems


def score_steps(diagram, checklist):
    mapping = match_nodes(diagram, checklist)
    missing_edges, unlabelled = _check(diagram, checklist, mapping)
    groups_missing = _groups(diagram, checklist, mapping)
    below = _below(diagram, checklist, mapping)
    missing_nodes = [s for s, n in mapping.items() if not n]
    matched = set().union(*(_ids(v) for v in mapping.values())) if mapping else set()
    rules = checklist["nodes"]
    decisions = [s for s, rule in rules.items() if rule.get("decision")]
    return {
        "passed": not (missing_nodes or missing_edges or unlabelled or groups_missing or below),
        "steps_found": f"{len(rules) - len(missing_nodes)}/{len(rules)}",
        "missing_steps": missing_nodes,
        "missing_connections": missing_edges,
        "unlabelled_branches": unlabelled,
        "missing_groups": [g["members"] for g in groups_missing],
        "position_problems": below,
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


def score_er(diagram, checklist):
    parents = containers(diagram)
    first_line = lambda n: _norm(re.split(r"\n|\||:|\(|\[|-{3,}|\s{2,}", n.label.strip() or " ")[0])
    tops = [n for n in diagram.nodes if n.id not in parents or n.is_container]
    tables, missing_tables, missing_columns, shown, total_columns = {}, [], {}, 0, 0
    for key, spec in checklist["tables"].items():
        pattern = spec.get("name_pattern")
        found = [n for n in tops if (re.search(pattern, first_line(n)) if pattern else first_line(n) == _norm(spec["name"]))]
        if not found:
            missing_tables.append(spec["name"])
            continue
        node = max(found, key=lambda n: len(table_text(diagram, n, parents)))
        tables[key] = node.id
        text = table_text(diagram, node, parents)
        # keys (primary and foreign) decide the pass; other columns are counted
        lacking = [c for c in spec.get("key_columns", []) if _norm(c) not in _norm(text)]
        lacking += [p for p in spec.get("key_patterns", []) if not re.search(p, text.lower())]
        if lacking:
            missing_columns[spec["name"]] = lacking
        others = spec.get("columns", [])
        total_columns += len(others)
        shown += sum(1 for c in others if _norm(c) in _norm(text))
    owner = {}  # every node to the table it belongs to (a column row belongs to its table)
    for key, node_id in tables.items():
        owner[node_id] = key
        for child in descendants(parents).get(node_id, set()):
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
    position, missing_messages = 0, []
    for wanted in checklist["messages"]:
        sources = set().union(*(found[p] for p in wanted["from"]))
        targets = set().union(*(found[p] for p in wanted["to"]))
        hit = next((i for i in range(position, len(messages))
                    if messages[i].source in sources and messages[i].target in targets
                    and re.search(wanted["label"], messages[i].label.lower())), None)
        if hit is None:
            missing_messages.append(f"{'/'.join(wanted['from'])} -> {'/'.join(wanted['to'])}: {wanted['label']}")
        else:
            position = hit + 1
    total = len(checklist["participants"])
    return {
        "passed": not (missing or missing_messages),
        "steps_found": f"{total - len(missing)}/{total}",
        "missing_steps": missing, "missing_connections": missing_messages,
        "messages_found": f"{len(checklist['messages']) - len(missing_messages)}/{len(checklist['messages'])}",
        "mapping": {k: (sorted(v), [diagram.node(i).label for i in sorted(v)]) for k, v in found.items()},
    }


def score(diagram, checklist):
    if "tables" in checklist:
        return score_er(diagram, checklist)
    if "messages" in checklist:
        return score_sequence(diagram, checklist)
    return score_steps(diagram, checklist)


# ---------------------------------------------------------------- edit stability

MOVED = 40  # diagram units (1 px in our pictures): about two thirds of a typical step's height


def stability(before, after, mapping_before, mapping_after):
    """How far the steps that were there before moved when the diagram was edited.

    Positions come from the tool's own read-back. A shift of the whole diagram isn't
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
