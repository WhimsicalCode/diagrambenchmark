"""Mermaid code drawn by the Mermaid library itself, pinned, in Chrome: the picture, the
structure, and for flowcharts the exact geometry, in one pass.

Used for the products that store Mermaid code (Mermaid Chart, Diagramzu): what they show
is what Mermaid draws from that code. Reads flowcharts (with subgraphs as groups),
sequence diagrams (participants, messages in order), ER diagrams (entities with their
attributes, relationships), mind maps (the tree) and timelines (each period with its
events and section, placed where its date is drawn).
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
  const db = parsed.db, type = parsed.type;
  const {svg} = await mermaid.render('m', code);
  const host = document.getElementById('d');
  host.innerHTML = svg;
  const el = host.querySelector('svg');
  // Mermaid sizes the drawing to 100% of its container; with none, a browser falls back to
  // 300 px wide and shrinks everything. Draw at Mermaid's own size, from its viewBox.
  const vb = el.viewBox.baseVal;
  if (vb && vb.width) { el.setAttribute('width', vb.width); el.setAttribute('height', vb.height); }
  el.style.maxWidth = 'none';
  host.style.padding = margin + 'px';
  host.style.display = 'inline-block';
  await document.fonts.ready;
  const r = el.getBoundingClientRect();
  const box = b => [b.left, b.top, b.right, b.bottom];
  const boxOf = suffix => {  // the drawn element whose id ends with '-<suffix>'
    const g = [...el.querySelectorAll('g[id]')].find(g => g.id.endsWith('-' + suffix) || g.id === suffix);
    return g ? box((g.querySelector('rect, polygon, circle, ellipse, path') || g).getBoundingClientRect()) : null;
  };
  const out = {type, width: r.width + 2 * margin, height: r.height + 2 * margin, steps: [], links: [], groups: []};

  if (type.startsWith('flowchart') || type === 'graph') {
    const vertices = db.getVertices ? Object.fromEntries(db.getVertices()) : {};
    for (const [id, v] of Object.entries(vertices)) {
      const g = [...el.querySelectorAll('g.node')].find(g => (g.id.match(/flowchart-(.+)-\d+$/) || [])[1] === id);
      out.steps.push({id, label: v.text || id, type: v.type || '',
                      box: g ? box((g.querySelector('rect, polygon, circle, ellipse, path') || g).getBoundingClientRect()) : null});
    }
    for (const s of (db.getSubGraphs ? db.getSubGraphs() : [])) {
      out.groups.push({id: s.id, label: s.title || s.id, members: s.nodes, box: boxOf(s.id)});
    }
    for (const e of (db.getEdges ? db.getEdges() : [])) out.links.push({id: e.id, from: e.start, to: e.end, label: e.text || ''});
    // exact geometry of what was drawn, for the layout checks
    const shapes = [], connectors = [];
    for (const g of el.querySelectorAll('g.node')) {
      const m = g.id.match(/flowchart-(.+)-\d+$/);
      const label = g.querySelector('.nodeLabel, .label');
      shapes.push({id: m && m[1] in vertices ? m[1] : g.id,
                   box: box((g.querySelector('rect, polygon, circle, ellipse, path') || g).getBoundingClientRect()),
                   text_box: label ? box(label.getBoundingClientRect()) : null, container: false});
    }
    for (const g of el.querySelectorAll('g.cluster')) shapes.push({id: g.id, box: box(g.getBoundingClientRect()), text_box: null, container: true});
    const paths = [...el.querySelectorAll('path.flowchart-link, .edgePaths path')];
    const dataId = q => q.getAttribute('data-id') || q.id;
    out.links.forEach((e, i) => {
      const p = paths.find(q => dataId(q) === e.id) || paths.find(q => dataId(q).startsWith('L_' + e.from + '_' + e.to + '_')) || paths[i];
      const pts = [];
      if (p) {
        const m = p.getScreenCTM(), n = 24, len = p.getTotalLength();
        for (let k = 0; k <= n; k++) { const q = p.getPointAtLength(len * k / n); pts.push([q.x * m.a + q.y * m.c + m.e, q.x * m.b + q.y * m.d + m.f]); }
      }
      const labelEl = p && el.querySelector(`g.edgeLabel g.label[data-id="${dataId(p)}"]`);
      const lb = labelEl && (labelEl.querySelector('foreignObject, text') || labelEl).getBoundingClientRect();
      connectors.push({id: e.id || ('e' + i), source: e.from, target: e.to, points: pts, label_box: lb && lb.width > 0 ? box(lb) : null});
    });
    out.geometry = {width: out.width, height: out.height, shapes, connectors};
  } else if (type === 'sequence') {
    for (const [id, a] of db.getActors().entries()) out.steps.push({id, label: a.description || id, type: a.type || 'participant', box: null});
    db.getMessages().forEach((m, i) => {
      // 2 is a note; 10 to 23 are loops, alternatives, boxes and activations: not messages
      if (m.from && m.to && m.message !== undefined && m.type !== 2 && !(m.type >= 10 && m.type <= 23)) out.links.push({id: 'm' + i, from: m.from, to: m.to, label: m.message || '', order: i});
      else if (m.type === 2 && m.message) (out.sequence_notes = out.sequence_notes || []).push({label: m.message, order: i, over: [...new Set([m.from, m.to].filter(Boolean))]});
    });
  } else if (type === 'er') {
    const entities = db.getEntities();
    const pairs = entities instanceof Map ? [...entities.entries()] : Object.entries(entities);
    const byInternal = {};
    for (const [key, e] of pairs) {
      byInternal[e.id || key] = key;
      const attrs = (e.attributes || []).map(a => [a.name, a.type, (a.keys || []).join(' ')].filter(Boolean).join(' '));
      out.steps.push({id: key, label: [e.alias || e.label || key, ...attrs].join('\n'), type: 'entity', box: boxOf(e.id || key)});
    }
    db.getRelationships().forEach((rel, i) => out.links.push({id: 'r' + i, from: byInternal[rel.entityA] || rel.entityA,
                                                              to: byInternal[rel.entityB] || rel.entityB, label: rel.roleA || ''}));
  } else if (type === 'timeline') {
    const texts = [...el.querySelectorAll('text')];
    // one step per event (a period may hold several: "2020 : event a : event b"), each with
    // its period, at the event's own drawn text, else the period's
    const at = label => texts.find(x => x.textContent.replace(/\s+/g, ' ').trim() === label.replace(/\s+/g, ' ').trim());
    db.getTasks().forEach((t, i) => {
      if (t.section && !out.groups.some(g => g.id === 'section_' + t.section))  // a section groups its periods
        out.groups.push({id: 'section_' + t.section, label: t.section, members: [], box: null});
      const period = (t.task || '').trim();
      const events = (t.events || []).map(e => e.trim()).filter(Boolean);
      const periodBox = at(period);
      (events.length ? events : ['']).forEach((ev, j) => {
        const drawn = (ev && at(ev)) || periodBox;
        out.steps.push({id: 't' + i + '_' + j, label: [t.section, period + ':', ev].filter(Boolean).join(' '),
                        type: 'timeline', box: drawn ? box(drawn.getBoundingClientRect()) : null});
        if (t.section) out.groups.find(g => g.id === 'section_' + t.section).members.push('t' + i + '_' + j);
      });
    });
  } else if (type === 'kanban') {
    // columns hold cards: a column is a group, a card a note
    const data = db.getData ? db.getData() : {nodes: []};
    const drawn = id => { const g = el.querySelector(`[id="${CSS.escape(id)}"]`);
                          return g ? box((g.querySelector('rect') || g).getBoundingClientRect()) : null; };
    for (const n of data.nodes || []) {
      if (n.isGroup) out.groups.push({id: n.id, label: n.label || n.id, members: [], box: drawn(n.id)});
    }
    for (const n of data.nodes || []) {
      if (n.isGroup) continue;
      out.steps.push({id: n.id, label: n.label || '', type: 'kanban-card', box: drawn(n.id)});
      const g = out.groups.find(g => g.id === n.parentId);
      if (g) g.members.push(n.id);
    }
  } else if (type === 'mindmap') {
    const walk = (n, parent) => {
      const id = 'node_' + n.id;
      out.steps.push({id, label: n.descr || '', type: 'mindmap', box: boxOf(id)});
      if (parent) out.links.push({id: 'l' + n.id, from: parent, to: id, label: ''});
      (n.children || []).forEach(c => walk(c, id));
    };
    walk(db.getMindmap(), null);
  }
  return out;
}"""


async def _render(page, code, margin):
    from harness.render import MARGIN
    await page.set_content(PAGE)
    out = await page.evaluate(RENDER, [code, margin if margin is not None else MARGIN, MODULE])
    from harness.render import whole
    png = await whole(page, out["width"], out["height"])
    return png, out


def render(code, margin=None):
    """(png, geometry or None, diagram) for a piece of Mermaid code."""
    from harness.render import _in_browser
    png, out = asyncio.run(_in_browser(lambda page, c: _render(page, c, margin), code))
    diagram = Diagram(product="mermaid", source=f"Mermaid code ({out['type']}), drawn by mermaid {MERMAID_VERSION}")
    native = {"mindmap": "mindmap", "sequence": "sequence"}.get(out["type"])
    if native:  # Mermaid's mindmap and sequenceDiagram lay themselves out from the code
        diagram.object_types.append(native)
    parent = {}
    for group in out["groups"]:
        for member in group["members"]:
            parent[member] = group["id"]
    for group in out["groups"]:
        b = group["box"]
        diagram.nodes.append(Node(id=group["id"], label=clean_label(group["label"]), kind="subgraph",
                                  x=b[0] if b else None, y=b[1] if b else None,
                                  w=b[2] - b[0] if b else None, h=b[3] - b[1] if b else None,
                                  is_container=True, parent=parent.get(group["id"])))
    for step in out["steps"]:
        b = step["box"]
        diagram.nodes.append(Node(id=step["id"], label=clean_label(step["label"]), kind=step["type"],
                                  x=b[0] if b else None, y=b[1] if b else None,
                                  w=b[2] - b[0] if b else None, h=b[3] - b[1] if b else None,
                                  is_decision=step["type"] in ("diamond", "hexagon"), parent=parent.get(step["id"])))
    for link in out["links"]:
        diagram.edges.append(Edge(id=link["id"], source=link["from"], target=link["to"],
                                  label=clean_label(link["label"]), order=link.get("order")))
    for note in out.get("sequence_notes") or []:
        diagram.sequence_notes.append({**note, "label": clean_label(note["label"])})
    if out["type"] not in ("flowchart-v2", "flowchart", "flowchart-elk", "graph", "sequence", "er", "mindmap", "timeline", "kanban"):
        diagram.notes.append(f"Mermaid diagram type {out['type']!r}: not read yet")
    return png, out.get("geometry"), diagram
