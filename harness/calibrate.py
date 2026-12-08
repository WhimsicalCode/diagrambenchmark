"""Check the layout judges on diagrams with planted flaws, where the right answer is known.

Each case is a small flowchart drawn by draw.io's or Excalidraw's own renderer, with
flaws placed on purpose. The geometric checks give the right counts; the judges answer
from the image alone; the agreement is what gets published next to the judges' numbers.

    uv run -m harness.calibrate
"""

import asyncio
import json
from pathlib import Path
from xml.sax.saxutils import escape

from harness import geometry, judge, render
from harness.run import DATA_DIR

OUT = DATA_DIR / "calibration"
W, H = 160, 60
BOX = "rounded=1;whiteSpace=wrap;html=1;fillColor=#EEF4FF;strokeColor=#9DB8F2;"
EDGE = "edgeStyle=none;html=1;endArrow=classic;"


def col(c, r):
    return 40 + c * 260, 40 + r * 130


# ---------------------------------------------------------------- draw.io cases

def drawio_xml(shapes, edges):
    """shapes: [(id, label, x, y, w, h, style)]; edges: [(id, source, target, label, offset)]."""
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    for sid, label, x, y, w, h, style in shapes:
        cells.append(f'<mxCell id="{sid}" value="{escape(label)}" style="{style}" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    for eid, source, target, label, offset in edges:
        geo = f'<mxPoint x="{offset[0]}" y="{offset[1]}" as="offset"/>' if offset else ""
        cells.append(f'<mxCell id="{eid}" value="{escape(label)}" style="{EDGE}" edge="1" parent="1" '
                     f'source="{source}" target="{target}"><mxGeometry relative="1" as="geometry">{geo}'
                     f'</mxGeometry></mxCell>')
    return f'<mxGraphModel><root>{"".join(cells)}</root></mxGraphModel>'


def box(sid, label, c, r, w=W, h=H, style=BOX):
    x, y = col(c, r)
    return (sid, label, x, y, w, h, style)


def drawio_cases():
    chain = [box("a", "Receive order", 0, 0), box("b", "Check stock", 0, 1), box("c", "Pack items", 0, 2),
             box("d", "Ship order", 1, 0), box("e", "Send invoice", 1, 1), box("f", "Close order", 1, 2)]
    down = [("ab", "a", "b", "", None), ("bc", "b", "c", "", None), ("de", "d", "e", "", None), ("ef", "e", "f", "", None)]
    return {
        "drawio-clean": (chain, down + [("cd", "c", "d", "", None)]),
        "drawio-one-crossing": (chain, down + [("ae", "a", "e", "", None), ("bd", "b", "d", "", None)]),
        "drawio-two-crossings": (chain, down + [("af", "a", "f", "", None), ("bd", "b", "d", "", None),
                                                 ("ce", "c", "e", "", None)]),
        "drawio-through-shape": (chain, down + [("ac", "a", "c", "", None)]),
        "drawio-label-on-shape": (chain, down + [("cd", "c", "d", "Done", (-130, 0))]),
        "drawio-overlapping": ([*chain[:2], ("c", "Pack items", 120, 200, W, H, BOX), *chain[3:]], down),
        "drawio-cut-off": ([*chain[:2], box("c", "Pack every item in the order with protective wrapping", 0, 2,
                                            style=BOX.replace("whiteSpace=wrap;", "whiteSpace=nowrap;")), *chain[3:]],
                           down),
        "drawio-several": ([*chain[:4], ("e", "Send invoice", 360, 80, W, H, BOX), chain[5]],
                           down + [("ac", "a", "c", "", None), ("bd", "b", "d", "Next", (-130, 25)),
                                   ("cf", "c", "f", "", None)]),
    }


# ---------------------------------------------------------------- Excalidraw cases

def ex_box(sid, label, c, r, w=W, h=H, x=None, y=None):
    cx, cy = col(c, r)
    return {"type": "rectangle", "id": sid, "x": cx if x is None else x, "y": cy if y is None else y,
            "width": w, "height": h, "label": {"text": label, "fontSize": 18},
            "roundness": {"type": 3}, "backgroundColor": "#a5d8ff", "fillStyle": "solid"}


def _rim(shape, toward, gap=6):
    """Where the line from a shape's centre toward a point leaves the shape, plus a gap."""
    cx, cy = shape["x"] + shape["width"] / 2, shape["y"] + shape["height"] / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    t = min(shape["width"] / 2 / abs(dx) if dx else 1e9, shape["height"] / 2 / abs(dy) if dy else 1e9)
    length = (dx * dx + dy * dy) ** 0.5
    return cx + dx * t + dx / length * gap, cy + dy * t + dy / length * gap


def ex_arrow(aid, shapes, source, target, label=None):
    """A straight arrow from one shape's edge to another's, as an agent would draw it."""
    a, b = shapes[source], shapes[target]
    p = _rim(a, (b["x"] + b["width"] / 2, b["y"] + b["height"] / 2))
    q = _rim(b, (a["x"] + a["width"] / 2, a["y"] + a["height"] / 2))
    arrow = {"type": "arrow", "id": aid, "x": p[0], "y": p[1], "width": q[0] - p[0], "height": q[1] - p[1],
             "points": [[0, 0], [q[0] - p[0], q[1] - p[1]]], "endArrowhead": "arrow"}
    if label:
        arrow["label"] = {"text": label, "fontSize": 16}
    return arrow


def excalidraw_cases():
    def base(**override):
        shapes = {"a": ex_box("a", "Receive order", 0, 0), "b": ex_box("b", "Check stock", 0, 1),
                  "c": ex_box("c", "Pack items", 0, 2), "d": ex_box("d", "Ship order", 1, 0),
                  "e": ex_box("e", "Send invoice", 1, 1), "f": ex_box("f", "Close order", 1, 2)}
        shapes.update(override)
        return shapes

    def case(shapes, pairs):
        arrows = [ex_arrow(f"{s}{t}", shapes, s, t, label) for s, t, label in pairs]
        return list(shapes.values()) + arrows

    down = [("a", "b", None), ("b", "c", None), ("d", "e", None), ("e", "f", None)]
    return {
        "excalidraw-clean": case(base(), down + [("c", "d", None)]),
        "excalidraw-one-crossing": case(base(), down + [("a", "e", None), ("b", "d", None)]),
        "excalidraw-through-shape": case(base(), down + [("a", "c", None)]),
        "excalidraw-overlapping": case(base(c=ex_box("c", "Pack items", 0, 2, x=120, y=200)), down),
        "excalidraw-several": case(base(e=ex_box("e", "Send invoice", 1, 1, x=360, y=80)),
                                   down + [("a", "c", None), ("b", "d", "Next"), ("c", "f", None)]),
        # a label typed as free text on the arrow, as agents do: the line strikes it through
        "excalidraw-struck-label": case(base(), down + [("c", "d", None)]) + [
            {"type": "text", "id": "t1", "x": col(0, 0)[0] + 52, "y": col(0, 1)[1] - 47, "width": 60, "height": 22,
             "text": "next", "fontSize": 18}],
    }


# ---------------------------------------------------------------- run

async def render_all():
    from playwright.async_api import async_playwright
    out = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome")
        page = await browser.new_page(viewport={"width": 1600, "height": 1200}, device_scale_factor=1)
        for name, (shapes, edges) in drawio_cases().items():
            out[name] = await render.drawio(page, drawio_xml(shapes, edges))
        for name, elements in excalidraw_cases().items():
            out[name] = await render.excalidraw(page, elements)
        await browser.close()
    return out


def agreement(rows):
    """Per judge: answers with the same count, and with the same yes/no, as the geometry."""
    out = {}
    for name, model, truth, answers in rows:
        a = out.setdefault(model, {"same_count": 0, "same_yes_no": 0, "answers": 0, "misses": []})
        for q in judge.QUESTIONS:
            a["answers"] += 1
            a["same_count"] += truth[q] == answers[q]
            a["same_yes_no"] += (truth[q] > 0) == (answers[q] > 0)
            if (truth[q] > 0) != (answers[q] > 0):
                a["misses"].append(f"{name} {q}: geometry {truth[q]}, judge {answers[q]}")
    return out


def _rows(cases, judges):
    """(case, judge, truth, answers) for each case directory and judge, judging where needed."""
    rows = []
    for name, case_dir, truth in cases:
        verdicts = json.loads((case_dir / "judges.json").read_text()) if (case_dir / "judges.json").exists() else {}
        import hashlib
        current = hashlib.sha256(judge.PROMPT.read_text().encode()).hexdigest()
        missing = [m for m in judges if not (verdicts.get(m) or {}).get("answers")
                   or (verdicts[m].get("prompt_sha256") != current)]
        if missing:
            verdicts.update(judge.judge_run(case_dir, missing) if len(missing) == len(judges) else
                            {m: judge.ask(m, (case_dir / "render.png").read_bytes(), judge.PROMPT.read_text())
                             for m in missing})
            (case_dir / "judges.json").write_text(json.dumps(verdicts, indent=1))
        for model in judges:
            v = verdicts.get(model) or {}
            if v.get("answers"):
                rows.append((name, model, {q: truth[q] for q in judge.QUESTIONS},
                             {q: v["answers"][q]["count"] for q in judge.QUESTIONS}))
            else:
                print(f"{name}: {model} gave no verdict ({v.get('error')})")
    return rows


def planted_cases():
    return [(d.name, d, json.loads((d / "render.json").read_text())["truth"])
            for d in sorted(OUT.iterdir()) if (d / "render.json").exists()]


def held_out_cases():
    """Real run pictures whose exact geometry gives the right answers (draw.io, Excalidraw,
    Mermaid flowcharts): never used to tune the prompt."""
    cases = []
    for render_json in sorted((DATA_DIR / "runs").glob("**/turn-*/render.json")):
        geo = json.loads(render_json.read_text()).get("geometry")
        if geo and (render_json.parent / "render.png").exists():
            turn = render_json.parent
            cases.append((f"{turn.parts[-4]}/{turn.parts[-3]}/{turn.parts[-2]}/{turn.name}", turn, geometry.check(geo)))
    return cases


def report(title, rows):
    print(f"\n{title}")
    for model, a in agreement(rows).items():
        print(f"  {model}: same yes/no {a['same_yes_no']}/{a['answers']}, same count {a['same_count']}/{a['answers']}")
        for m in a["misses"][:12]:
            print("     ", m)


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--judges", default=",".join(judge.JUDGES))
    parser.add_argument("--render", action="store_true", help="draw the planted cases again first")
    parser.add_argument("--held-out", type=int, default=0, help="also this many real pictures with geometry")
    parser.add_argument("--skip", type=int, default=0, help="after this many (the 40 used to choose the judges)")
    args = parser.parse_args()
    judges = args.judges.split(",")
    if args.render:
        OUT.mkdir(parents=True, exist_ok=True)
        for name, (png, geo) in asyncio.run(render_all()).items():
            case_dir = OUT / name
            case_dir.mkdir(exist_ok=True)
            (case_dir / "render.png").write_bytes(png)
            (case_dir / "render.json").write_text(json.dumps({"geometry": geo, "truth": geometry.check(geo)}, indent=1))
    report("Planted flaws", _rows(planted_cases(), judges))
    if args.held_out:
        import random
        cases = held_out_cases()
        random.Random(20261207).shuffle(cases)
        chosen = cases[args.skip:args.skip + args.held_out]
        report(f"Real pictures with exact geometry: {len(chosen)} of {len(cases)} (after the first {args.skip})",
               _rows(chosen, judges))


if __name__ == "__main__":
    main()
