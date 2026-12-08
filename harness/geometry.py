"""Exact layout checks on what the renderer drew (render.json), where it exposes geometry.

The same questions the judges answer from the picture, so their agreement can be
measured: a connector through a shape, a label over a shape or another label,
overlapping shapes, text that can't be read in full (cut off, spilling out, or covered by
another shape), and crossing connectors.
"""

TOLERANCE = 2  # px: a stroke grazing a box edge isn't a hit


def check(geometry):
    # a "shape" under 10 px thick is a line (a sequence diagram's section divider), not a box
    boxed = [s for s in geometry["shapes"] if s.get("box") and min(s["box"][2] - s["box"][0], s["box"][3] - s["box"][1]) >= 10]
    # a shape that wholly holds other shapes is a container (a lane or a group's background
    # drawn as a plain rectangle), even when the renderer didn't say so
    holders = {s["id"] for s in boxed if not s.get("free_text") and any(
        o is not s and not o.get("free_text") and o["box"] != s["box"] and _inside(o["box"], _grow(s["box"], TOLERANCE))
        for o in boxed)}
    shapes = [s for s in boxed if not s.get("container") and s["id"] not in holders]
    steps = [s for s in shapes if not s.get("free_text")]
    connectors = [c for c in geometry["connectors"] if len(c.get("points") or []) >= 2]
    by_id = {s["id"]: s for s in shapes}
    for c in connectors:  # a connector with no recorded ends ends at the shapes its tips touch
        def touching(point):
            return [s["id"] for s in steps if _inside([*point, *point], _grow(s["box"], 12))]
        sources = [c["source"]] if c.get("source") else touching(c["points"][0]) or [None]
        targets = [c["target"]] if c.get("target") else touching(c["points"][-1]) or [None]
        # where shapes overlap a tip can touch several: its two ends are different shapes
        c["source"], c["target"] = next(((s, t) for s in sources for t in targets if s != t or s is None),
                                         (sources[0], targets[0]))

    through = []
    for c in connectors:
        for s in steps:
            if s["id"] in (c.get("source"), c.get("target")):
                continue
            box = _shrink(s["box"], TOLERANCE)
            if any(_segment_hits_box(p, q, box) for p, q in zip(c["points"], c["points"][1:])):
                through.append([c["id"], s["id"]])

    labels = [c for c in geometry["connectors"] if c.get("label_box")]
    label_overlaps = []
    for c in labels:
        for s in shapes:
            if _overlap(c["label_box"], s["box"]) > TOLERANCE ** 2:
                label_overlaps.append([c["id"], s["id"]])
        for d in labels:
            if d["id"] > c["id"] and _overlap(c["label_box"], d["label_box"]) > TOLERANCE ** 2:
                label_overlaps.append([c["id"], d["id"]])

    # text struck through: a connector crossing the middle of any text: a label placed on its
    # line by hand, a box's own text, a group's heading. Labels drawn by the renderer as the
    # connector's own (label_box) sit on a background or in a gap in the line: not struck.
    for s in geometry["shapes"]:
        text = s.get("text_box") or (s["box"] if s.get("free_text") else None)
        if not text or min(text[2] - text[0], text[3] - text[1]) < 4:
            continue
        x0, y0, x1, y1 = text
        band = [x0 + TOLERANCE, y0 + 0.3 * (y1 - y0), x1 - TOLERANCE, y0 + 0.7 * (y1 - y0)]
        for c in connectors:
            if [c["id"], s["id"]] in through:  # already counted, as a line through a box
                continue
            if any(_segment_hits_box(p, q, band) for p, q in zip(c["points"], c["points"][1:])):
                label_overlaps.append([c["id"], s["id"]])

    overlapping = []
    for i, a in enumerate(steps):
        for b in steps[i + 1:]:
            if _overlap(a["box"], b["box"]) > TOLERANCE ** 2 and not (_inside(a["box"], b["box"]) or _inside(b["box"], a["box"])):
                overlapping.append([a["id"], b["id"]])

    def covered(i, s):
        """More than a tenth of the text under a shape drawn after it (shapes come in drawing order)."""
        t = s["text_box"]
        area = max((t[2] - t[0]) * (t[3] - t[1]), 1)
        return any(_overlap(t, o["box"]) > 0.1 * area for o in steps[i + 1:])

    cut_off = [s["id"] for i, s in enumerate(steps) if s.get("text_box") and (  # spills out, or is covered
        not _inside(s["text_box"], _grow(s["box"], TOLERANCE)) or covered(i, s))]

    crossings = 0
    for i, c in enumerate(connectors):
        for d in connectors[i + 1:]:
            shared = {c.get("source"), c.get("target")} & {d.get("source"), d.get("target")} - {None}
            for p, q in zip(c["points"], c["points"][1:]):
                for r, t in zip(d["points"], d["points"][1:]):
                    x = _intersection(p, q, r, t)
                    if x and not any(_inside([*x, *x], _grow(by_id[s]["box"], 12)) for s in shared if s in by_id):
                        crossings += 1

    return {
        "connector_through_shape": len(through), "through": through,
        "label_overlaps": len(label_overlaps), "label_overlap_pairs": label_overlaps,
        "overlapping_shapes": len(overlapping), "overlap_pairs": overlapping,
        "text_cut_off": len(cut_off), "cut_off": cut_off,
        "crossings": crossings,
    }


def _shrink(b, d):
    return [b[0] + d, b[1] + d, b[2] - d, b[3] - d]


def _grow(b, d):
    return _shrink(b, -d)


def _overlap(a, b):
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0


def _inside(inner, outer):
    return inner[0] >= outer[0] and inner[1] >= outer[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def _segment_hits_box(p, q, box):
    """Liang-Barsky clipping: does segment pq pass through the box's interior?"""
    t0, t1 = 0.0, 1.0
    dx, dy = q[0] - p[0], q[1] - p[1]
    for edge_p, edge_q in ((-dx, p[0] - box[0]), (dx, box[2] - p[0]), (-dy, p[1] - box[1]), (dy, box[3] - p[1])):
        if edge_p == 0:
            if edge_q < 0:
                return False
        else:
            t = edge_q / edge_p
            if edge_p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return box[2] > box[0] and box[3] > box[1]


def _intersection(p, q, r, t):
    """The point where segments pq and rt properly cross, or None."""
    d = (q[0] - p[0]) * (t[1] - r[1]) - (q[1] - p[1]) * (t[0] - r[0])
    if abs(d) < 1e-9:
        return None
    u = ((r[0] - p[0]) * (t[1] - r[1]) - (r[1] - p[1]) * (t[0] - r[0])) / d
    v = ((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0])) / d
    if 0.01 < u < 0.99 and 0.01 < v < 0.99:
        return [p[0] + u * (q[0] - p[0]), p[1] + u * (q[1] - p[1])]
    return None
