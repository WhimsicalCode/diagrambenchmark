"""Mermaid code drawn by the Mermaid library itself, pinned, in Chrome: the picture, the
structure (steps, decisions, connections, labels) and the exact geometry, in one pass.

Used for the tools that store Mermaid code (Mermaid Chart, Diagramzu): what they show
is what Mermaid draws from that code.
"""

import asyncio

from harness.graph import Diagram, Edge, Node, clean_label

MERMAID_VERSION = "12.4.0"
MODULE = f"https://cdn.jsdelivr.net/npm/mermaid@{MERMAID_VERSION}/dist/mermaid.esm.min.mjs"
PAGE = "<!doctype html><html><body style='margin:0;background:#fff'><div id='d'></div></body></html>"

RENDER = r"""async ([code, margin, module]) => {
  const mermaid = (await import(module)).default;
  mermaid.initialize({startOnLoad: false, securityLevel: 'strict', theme: 'default'});
  const parsed = await mermaid.mermaidAPI.getDiagramFromText(code);
  const db = parsed.db;
  const vertices = db.getVertices ? Object.fromEntries(db.getVertices()) : {};
  const edges = db.getEdges ? db.getEdges() : [];
  const {svg} = await mermaid.render('m', code);
  const host = document.getElementById('d');
  host.innerHTML = svg;
  const el = host.querySelector('svg');
  el.style.maxWidth = 'none';
  await document.fonts.ready;
  const r0 = el.getBoundingClientRect();
  host.style.padding = margin + 'px';
  host.style.display = 'inline-block';
  const r = el.getBoundingClientRect();
  const box = b => [b.left, b.top, b.right, b.bottom];
  const shapes = [], connectors = [];
  for (const g of el.querySelectorAll('g.node')) {
    const m = g.id.match(/flowchart-(.+)-\d+$/);  // ids look like '<render id>-flowchart-<vertex>-<n>'
    const id = m && m[1] in vertices ? m[1] : g.id;
    const label = g.querySelector('.nodeLabel, .label');
    shapes.push({id, box: box((g.querySelector('rect, polygon, circle, ellipse, path') || g).getBoundingClientRect()),
                 text_box: label ? box(label.getBoundingClientRect()) : null,
                 container: false});
  }
  for (const g of el.querySelectorAll('g.cluster')) {
    shapes.push({id: g.id, box: box(g.getBoundingClientRect()), text_box: null, container: true});
  }
  const paths = [...el.querySelectorAll('path.flowchart-link, .edgePaths path')];
  edges.forEach((e, i) => {
    const dataId = q => q.getAttribute('data-id') || q.id;
    const p = paths.find(q => dataId(q) === e.id) ||
              paths.find(q => dataId(q).startsWith('L_' + e.start + '_' + e.end + '_')) || paths[i];
    const pts = [];
    if (p) {
      const m = p.getScreenCTM(), n = 24, len = p.getTotalLength();
      for (let k = 0; k <= n; k++) {
        const q = p.getPointAtLength(len * k / n);
        pts.push([q.x * m.a + q.y * m.c + m.e, q.x * m.b + q.y * m.d + m.f]);
      }
    }
    const labelEl = p && el.querySelector(`g.edgeLabel g.label[data-id="${dataId(p)}"]`);
    const lb = labelEl && (labelEl.querySelector('foreignObject, text') || labelEl).getBoundingClientRect();
    connectors.push({id: e.id || ('e' + i), source: e.start, target: e.end, points: pts,
                     label: e.text || '', label_box: lb && lb.width > 0 ? box(lb) : null});
  });
  const steps = Object.entries(vertices).map(([id, v]) => ({id, label: v.text || id, type: v.type || ''}));
  return {width: r.width + 2 * margin, height: r.height + 2 * margin, shapes, connectors, steps,
          diagram_type: parsed.type};
}"""


async def _render(page, code, margin):
    from harness.render import MARGIN
    await page.set_content(PAGE)
    out = await page.evaluate(RENDER, [code, margin if margin is not None else MARGIN, MODULE])
    png = await page.screenshot(clip={"x": 0, "y": 0, "width": out["width"], "height": out["height"]})
    return png, out


def render(code, margin=None):
    """(png, geometry, diagram) for a piece of Mermaid code."""
    from harness.render import _in_browser
    png, out = asyncio.run(_in_browser(lambda page, c: _render(page, c, margin), code))
    boxes = {s["id"]: s["box"] for s in out["shapes"]}
    diagram = Diagram(tool="mermaid", source=f"Mermaid code, drawn by mermaid {MERMAID_VERSION}")
    for step in out["steps"]:
        b = boxes.get(step["id"])
        diagram.nodes.append(Node(id=step["id"], label=clean_label(step["label"]), kind=step["type"],
                                  x=b[0] if b else None, y=b[1] if b else None,
                                  w=b[2] - b[0] if b else None, h=b[3] - b[1] if b else None,
                                  is_decision=step["type"] in ("diamond", "hexagon")))
    for c in out["connectors"]:
        diagram.edges.append(Edge(id=c["id"], source=c["source"], target=c["target"], label=clean_label(c["label"])))
    if out.get("diagram_type") not in ("flowchart-v2", "flowchart", "flowchart-elk", "graph"):
        diagram.notes.append(f"Mermaid diagram type {out.get('diagram_type')!r}: only flowcharts are read as steps")
    geometry = {k: out[k] for k in ("width", "height", "shapes", "connectors")}
    return png, geometry, diagram
