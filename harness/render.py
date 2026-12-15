"""The picture people see, drawn by each product's own renderer, with the same framing.

Every image is at 1 pixel per diagram unit, on white, with a MARGIN-pixel border. Where
the renderer exposes it (draw.io, Excalidraw), the exact geometry of what was drawn is
kept too: each shape's box and text box, each connector's path and label box. The
geometric layout checks and the judges' check both use it.

    uv run -m harness.render <run dir>
"""

import asyncio
import base64
import io
import re
import json
import sys
from pathlib import Path

MARGIN = 40
EXCALIDRAW_VERSION = "0.18.0"  # the version the Excalidraw MCP app pins
DRAWIO_VIEWER = "https://viewer.diagrams.net/js/viewer-static.min.js"
EXCALIDRAW_MODULE = (f"https://esm.sh/@excalidraw/excalidraw@{EXCALIDRAW_VERSION}"
                     "?deps=react@19.2.4,react-dom@19.2.4")


# ---------------------------------------------------------------- draw.io

DRAWIO_PAGE = f"""<!doctype html><html><body style="margin:0;background:#fff">
<div id="d" style="position:absolute;left:0;top:0;width:6000px;height:6000px"></div>
<script src="{DRAWIO_VIEWER}"></script></body></html>"""

DRAWIO_RENDER = """([xml, margin]) => {
  const container = document.getElementById('d');
  const graph = new Graph(container);
  graph.setEnabled(false);
  const doc = mxUtils.parseXml(xml);
  new mxCodec(doc).decode(doc.documentElement, graph.getModel());
  let b = graph.getGraphBounds();
  graph.view.setTranslate(margin - b.x, margin - b.y);
  b = graph.getGraphBounds();
  const box = r => r ? [r.x, r.y, r.x + r.width, r.y + r.height] : null;
  const shapes = [], connectors = [];
  for (const cell of Object.values(graph.getModel().cells)) {
    const s = graph.view.getState(cell);
    if (!s || cell.id === '0' || cell.id === '1') continue;
    const textBox = s.text && s.text.boundingBox ? box(s.text.boundingBox) : null;
    if (graph.getModel().isEdge(cell)) {
      connectors.push({id: cell.id, source: cell.source && cell.source.id, target: cell.target && cell.target.id,
                       points: (s.absolutePoints || []).filter(p => p).map(p => [p.x, p.y]), label_box: textBox});
    } else if (graph.getModel().isVertex(cell)) {
      const parent = cell.parent && graph.getModel().isEdge(cell.parent) ? cell.parent.id : null;
      if (parent) { connectors.push({id: cell.id, label_of: parent, points: [], label_box: textBox}); continue; }
      shapes.push({id: cell.id, box: box(s), text_box: textBox,
                   container: graph.isSwimlane(cell) || graph.isContainer(cell)});
    }
  }
  return {width: b.x + b.width + margin, height: b.y + b.height + margin, shapes, connectors};
}"""


async def drawio(page, xml):
    await page.set_content(DRAWIO_PAGE, wait_until="networkidle")
    geometry = await page.evaluate(DRAWIO_RENDER, [xml, MARGIN])
    for label in [c for c in geometry["connectors"] if c.get("label_of")]:
        owner = next((c for c in geometry["connectors"] if c["id"] == label["label_of"]), None)
        if owner and label["label_box"]:
            owner["label_box"] = _union(owner.get("label_box"), label["label_box"])
    geometry["connectors"] = [c for c in geometry["connectors"] if not c.get("label_of")]
    png = await whole(page, geometry["width"], geometry["height"])
    return png, geometry


VIEWER_BOUNDS = """() => {
  let b = null;
  const page = [window.innerWidth * 0.95, window.innerHeight * 0.95];
  for (const g of document.querySelectorAll('svg rect, svg ellipse, svg path, svg polygon, svg foreignObject, svg text')) {
    const r = g.getBoundingClientRect();
    if (r.width < 1 && r.height < 1) continue;
    if (r.width >= page[0] && r.height >= page[1]) continue;  // the page's background
    b = b ? [Math.min(b[0], r.left), Math.min(b[1], r.top), Math.max(b[2], r.right), Math.max(b[3], r.bottom)]
          : [r.left, r.top, r.right, r.bottom];
  }
  // the scale the viewer drew at: screen pixels per diagram unit, from the shapes' transform
  const scales = [...document.querySelectorAll('svg rect, svg path, svg foreignObject')]
    .map(e => e.getScreenCTM && e.getScreenCTM()).filter(m => m).map(m => Math.hypot(m.a, m.b)).sort((a, c) => a - c);
  return b && {box: b, scale: scales.length ? scales[Math.floor(scales.length / 2)] : 1};
}"""
VIEWER_MAX_SIDE = 16000  # Chrome's screenshot limit is about 16,384 px a side


async def drawio_viewer(page, link):
    """What draw.io's viewer shows for its link: for Mermaid types its server leaves to the
    viewer. The viewer fits the drawing to its window, whatever its size; the window is set to
    the drawing's own size so it's drawn at 1 px per unit, like every other picture (until
    2026-12-15 it was drawn to fit 2400 x 1800, as small as 13% for a long flowchart). Cropped
    to the drawing, with the standard margin."""
    url = "https://viewer.diagrams.net/?lightbox=1&nav=0&toolbar=0" + link[link.index("#"):]
    width, height = 2400, 1800
    for _ in range(3):  # measure, resize to the drawing's own size, check
        await page.set_viewport_size({"width": width, "height": height})
        await page.goto(url, wait_until="networkidle", timeout=90000)
        await page.wait_for_timeout(3000)
        found = await page.evaluate(VIEWER_BOUNDS)
        if not found:
            raise RuntimeError("draw.io's viewer drew nothing")
        if abs(found["scale"] - 1) < 0.05:
            break
        box, scale = found["box"], found["scale"]
        natural = ((box[2] - box[0]) / scale, (box[3] - box[1]) / scale)
        width = min(VIEWER_MAX_SIDE, round(natural[0] * 1.06 + 2 * MARGIN))
        height = min(VIEWER_MAX_SIDE, round(natural[1] * 1.06 + 2 * MARGIN))
    bounds = found["box"]
    x, y = max(bounds[0] - MARGIN, 0), max(bounds[1] - MARGIN, 0)
    png = await page.screenshot(clip={"x": x, "y": y, "width": bounds[2] - bounds[0] + 2 * MARGIN,
                                      "height": bounds[3] - bounds[1] + 2 * MARGIN})
    return png, None


# ---------------------------------------------------------------- Excalidraw

EXCALIDRAW_PAGE = """<!doctype html><html><body style="margin:0;background:#fff"><div id="d"></div></body></html>"""

EXCALIDRAW_RENDER = """async ([raw, margin, module]) => {
  const ex = await import(module);
  const real = raw.filter(e => !['cameraUpdate', 'delete', 'restoreCheckpoint'].includes(e.type))
    .map(e => e.label ? {...e, label: {textAlign: 'center', verticalAlign: 'middle', ...e.label}} : e);
  const els = ex.convertToExcalidrawElements(real, {regenerateIds: false})
    .map(e => e.type === 'text' ? {...e, fontFamily: ex.FONT_FAMILY.Excalifont ?? 1} : e);
  const svg = await ex.exportToSvg({elements: els, files: null, exportPadding: margin,
    appState: {viewBackgroundColor: '#ffffff', exportBackground: true}});
  document.getElementById('d').appendChild(svg);
  await document.fonts.ready;
  let minX = Infinity, minY = Infinity;
  for (const e of els) {
    const pts = e.points ? e.points.map(p => [e.x + p[0], e.y + p[1]]) : [[e.x, e.y], [e.x + e.width, e.y + e.height]];
    for (const [x, y] of pts) { minX = Math.min(minX, x); minY = Math.min(minY, y); }
  }
  const dx = margin - minX, dy = margin - minY;
  const box = e => [e.x + dx, e.y + dy, e.x + e.width + dx, e.y + e.height + dy];
  const shapes = [], connectors = [], texts = {};
  for (const e of els) if (e.type === 'text') texts[e.id] = e;
  const visible = e => e.opacity !== 0 && !((e.type === 'arrow' || e.type === 'line') &&
    !e.points.some(p => Math.abs(p[0] - e.points[0][0]) + Math.abs(p[1] - e.points[0][1]) > 2));
  for (const e of els.filter(visible)) {
    if (['rectangle', 'ellipse', 'diamond'].includes(e.type)) {
      const bound = (e.boundElements || []).find(b => b.type === 'text');
      shapes.push({id: e.id, box: box(e), text_box: bound && texts[bound.id] ? box(texts[bound.id]) : null});
    } else if (e.type === 'arrow' || e.type === 'line') {
      const bound = (e.boundElements || []).find(b => b.type === 'text');
      connectors.push({id: e.id, source: e.startBinding && e.startBinding.elementId,
                       target: e.endBinding && e.endBinding.elementId,
                       points: e.points.map(p => [e.x + p[0] + dx, e.y + p[1] + dy]),
                       label_box: bound && texts[bound.id] ? box(texts[bound.id]) : null});
    } else if (e.type === 'text' && !e.containerId) {
      shapes.push({id: e.id, box: box(e), text_box: box(e), free_text: true});
    }
  }
  const r = svg.getBoundingClientRect();
  return {width: r.width, height: r.height, shapes, connectors};
}"""


async def excalidraw(page, elements):
    await page.set_content(EXCALIDRAW_PAGE)
    geometry = await page.evaluate(EXCALIDRAW_RENDER, [elements, MARGIN, EXCALIDRAW_MODULE])
    png = await whole(page, geometry["width"], geometry["height"])
    return png, geometry


# ---------------------------------------------------------------- Whimsical

def whimsical(product, board_id):
    """Whimsical's own board snapshot (fetch with image=true), reframed with the margin."""
    from harness.readback_mcp import call_image
    return _reframe(call_image("whimsical", product, "fetch", {"id": board_id, "image": True})), None


# ---------------------------------------------------------------- Eraser

def eraser_export(product_id, product, tool, arguments):
    """Eraser's PNG export: inline, or, when that fails (large diagrams: an "internal error",
    or over 8000 px or 5 MB), as a download link (returnAs "url")."""
    import urllib.request
    from harness import readback_mcp
    from harness.oauth import USER_AGENT
    try:
        return readback_mcp.call_image(product_id, product, tool, arguments)
    except BaseException as error:
        problem = error
    text, is_error = readback_mcp.call_tool(product_id, product, tool, {**arguments, "returnAs": "url"})
    try:
        link = json.loads((text or "").split("\n", 1)[0]).get("imageUrl")
    except ValueError:
        link = None
    if is_error or not link:
        raise RuntimeError(f"Eraser export failed inline ({problem!r:.100}) and as a link: {(text or '')[:150]}")
    import time
    import urllib.error
    for attempt in range(6):  # the artifact can answer 404 for a few seconds, until it's written
        try:
            with urllib.request.urlopen(urllib.request.Request(link, headers={"User-Agent": USER_AGENT}),
                                        timeout=120) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code != 404 or attempt == 5:
                raise
            time.sleep(5)


def eraser(product_id, product, calls):
    """Eraser's own PNG export, scaled to 1 px per unit and reframed. No geometry: Eraser
    routes connectors again when it draws them, so its definition's points and boxes don't
    match the picture (checked 2026-11-30); its layout is judged from the picture alone."""
    from PIL import Image
    from harness import readback_mcp
    data, ids, problem = readback_mcp.eraser_definition(product_id, product, calls)
    if not data:
        raise RuntimeError(problem)
    file_id, diagram_id = ids
    png = eraser_export(product_id, product, "export_diagram", {
        "fileId": file_id, "diagramId": diagram_id, "format": "png", "theme": "light", "background": True})
    elements = (data.get("freeformDefinition") or {}).get("elements", [])
    xs = [v for e in elements if e.get("tag") == "Shape" for v in (e["x"], e["x"] + e.get("width", 0))]
    image = Image.open(io.BytesIO(png)).convert("RGB")
    scale = image.width / max(max(xs) - min(xs), 1) / 1.1 if xs else 1  # the export pads about 5% each side
    image = image.resize((round(image.width / scale), round(image.height / scale)), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, "PNG")
    return _reframe(out.getvalue()), None


# ---------------------------------------------------------------- shared

async def whole(page, width, height, limit=16000):
    """The whole drawing: the window is resized to it first, or the picture stops at the
    window's edge."""
    import math
    width, height = min(math.ceil(width), limit), min(math.ceil(height), limit)
    await page.set_viewport_size({"width": max(width, 1), "height": max(height, 1)})
    await page.wait_for_timeout(300)  # let the browser paint at the new size
    return await page.screenshot(clip={"x": 0, "y": 0, "width": width, "height": height})


def _union(a, b):
    if not a:
        return b
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def _reframe(png):
    """Put a vendor's snapshot on white with the standard margin."""
    from PIL import Image
    image = Image.open(io.BytesIO(png)).convert("RGBA")
    framed = Image.new("RGB", (image.width + 2 * MARGIN, image.height + 2 * MARGIN), "white")
    framed.paste(image, (MARGIN, MARGIN), image)
    out = io.BytesIO()
    framed.save(out, "PNG")
    return out.getvalue()


async def _in_browser(render, payload):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome")
        page = await browser.new_page(viewport={"width": 1600, "height": 1200}, device_scale_factor=1)
        try:
            png, geometry = await render(page, payload)
            if isinstance(geometry, dict):
                geometry["renderer_browser"] = browser.version
            return png, geometry
        finally:
            await browser.close()


def _content_box(png):
    """Where the drawing is in a Miro screenshot: pixels that aren't the board's light grey
    background or its grid lines (white, colours, text). (left, top, right, bottom) or None."""
    from PIL import Image
    image = Image.open(io.BytesIO(png)).convert("RGB")
    px = image.load()
    w, h = image.size
    xs, ys = [], []
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            r, g, b = px[x, y]
            grey = max(r, g, b) - min(r, g, b) < 6 and 220 <= r <= 247
            if not grey:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return min(xs), min(ys), max(xs) + 2, max(ys) + 2


async def miro_screenshot(url, bounds, width=1600, height=1000):
    """Miro has no picture export through MCP: the board is opened in Miro's view-only embed
    mode (no toolbars) in Chrome, signed in with the test account's browser profile
    (harness.login miro --browser), and screenshotted. Miro's reported size of a diagram
    widget doesn't match how it draws it, so the drawing is found in two passes: a wide shot
    around the reported bounds locates it on screen, then a close shot is framed on it with
    Miro's moveToViewport. The embed's own controls are hidden."""
    from playwright.async_api import async_playwright
    from harness.login import browser_profile
    profile = browser_profile("miro")
    if not (profile / "Default" / "Cookies").exists():
        raise RuntimeError("no signed-in browser profile: run harness.login miro --browser")
    board = re.search(r"/board/([^/?]+)", url).group(1)

    async def shoot(page, rect, view_w, view_h):
        x, y, w, h = rect
        await page.set_viewport_size({"width": view_w, "height": view_h})
        await page.goto(f"https://miro.com/app/live-embed/{board}/?embedMode=view_only_without_ui"
                        f"&moveToViewport={round(x)},{round(y)},{round(w)},{round(h)}", wait_until="domcontentloaded")
        if "/login" in page.url or "signup" in page.url:
            raise RuntimeError("the browser profile is signed out: run harness.login miro --browser")
        await page.wait_for_timeout(9000)  # the canvas draws progressively
        # the embed's own controls, and any message Miro shows above the board (2026-12: an
        # "install the apps" banner) or toast: hidden, and the top bar's space removed
        await page.add_style_tag(content='[data-testid="exbed-zoom-controls"], [data-testid="exbed-footer"],'
                                         '[data-testid="permanent-message"], [role="alert"], [role="status"]'
                                         '{visibility: hidden !important}'
                                         '#GLOBAL_TOP{display: none !important}')
        # anything else fixed over the board's top edge would hide part of the drawing: say so
        covering = await page.evaluate("""() => [...document.querySelectorAll('body *')].filter(e => {
            const r = e.getBoundingClientRect(), st = getComputedStyle(e);
            return r.top < 40 && r.height > 20 && r.height < 120 && r.width > innerWidth * 0.5
              && st.visibility !== 'hidden' && st.display !== 'none' && (st.position === 'fixed' || st.position === 'absolute')
              && !e.querySelector('canvas') && e.tagName !== 'CANVAS' && (e.innerText || '').trim().length > 0;
        }).length""")
        if covering:
            print(f"  miro picture: {covering} element(s) still over the board's top edge", flush=True)
        await page.wait_for_timeout(300)
        return await page.screenshot()

    def fit(rect, view_w, view_h):  # how moveToViewport fits a rect: scale to fit, centred
        x, y, w, h = rect
        scale = min(view_w / w, view_h / h)
        return scale, x + w / 2 - view_w / 2 / scale, y + h / 2 - view_h / 2 / scale

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            str(profile), channel="chrome", headless=True, ignore_default_args=["--use-mock-keychain", "--enable-automation"],
            viewport={"width": width, "height": height})
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            x, y, w, h = bounds
            side = max(w, h) * 4
            wide = (x + w / 2 - side / 2, y + h / 2 - side / 2, side, side)
            box = _content_box(await shoot(page, wide, 1400, 1400))
            if box:
                scale, ox, oy = fit(wide, 1400, 1400)
                x, y = ox + box[0] / scale, oy + box[1] / scale
                w, h = (box[2] - box[0]) / scale, (box[3] - box[1]) / scale
            pad = max(w, h) * 0.05 + 30
            rect = (x - pad, y - pad, w + 2 * pad, h + 2 * pad)
            view_h = max(400, min(round(width * rect[3] / rect[2]), 2400))
            return await shoot(page, rect, width, view_h)
        finally:
            await context.close()


def render_snapshot(product_id, product, calls, out_dir):
    """Draw the diagram as it stands after `calls`, into out_dir/render.png and render.json.
    Whimsical's snapshot shows the board as it is now, so it's taken right after the turn."""
    from harness import readback, readback_mcp
    out_dir = Path(out_dir)
    if product_id == "drawio" and readback.last_drawio_xml(calls):
        png, geometry = asyncio.run(_in_browser(drawio, readback.last_drawio_xml(calls)))
        source = "draw.io's own engine (viewer-static), in Chrome"
    elif product_id == "drawio":
        link = readback.last_drawio_link(calls)
        if not link:
            raise RuntimeError("no draw.io diagram or link to draw")
        png, geometry = asyncio.run(_in_browser(drawio_viewer, link))
        source = "draw.io's viewer (viewer.diagrams.net, from draw.io's link), in Chrome, its window sized to the drawing"
    elif product_id == "excalidraw":
        png, geometry = asyncio.run(_in_browser(excalidraw, readback.last_excalidraw_elements(calls)))
        source = f"Excalidraw's exportToSvg, @excalidraw/excalidraw {EXCALIDRAW_VERSION}, in Chrome"
    elif product_id == "whimsical":
        png, geometry = whimsical(product, readback_mcp.whimsical_board_id(calls))
        source = "Whimsical's board snapshot (MCP fetch, image=true)"
    elif product_id in ("mermaid", "diagramzu"):
        from harness import mermaid
        if product_id == "mermaid":
            code = readback.last_mermaid_code(calls)
        else:
            code, _ = readback_mcp.diagramzu_code(product_id, product, calls)
        if not code:
            raise RuntimeError("no Mermaid code to draw")
        png, geometry, _ = mermaid.render(code)
        source = (f"Mermaid {mermaid.MERMAID_VERSION}, default theme, in Chrome"
                  + (" (not Diagramzu's own colour preset)" if product_id == "diagramzu" else ""))
    elif product_id == "eraser" and readback_mcp.eraser_map_id(calls):
        png = eraser_export(product_id, product, "export_map", {
            "mapId": readback_mcp.eraser_map_id(calls), "format": "png", "theme": "light", "background": True})
        png, geometry = _reframe(png), None
        source = "Eraser's PNG export of the map (MCP export_map), first view"
    elif product_id == "eraser":
        png, geometry = eraser(product_id, product, calls)
        source = "Eraser's PNG export (MCP export_diagram), scaled to 1 px per unit"
    elif product_id == "lucid":
        document_id = readback_mcp.lucid_document_id(calls)
        if not document_id:
            raise RuntimeError("no Lucid document to draw")
        png = readback_mcp.call_image(product_id, product, "lucid_export_document_as_PNG",
                                      {"document_id": document_id, "page": 1})
        png, geometry = _reframe(png), None
        source = "Lucid's PNG export (MCP lucid_export_document_as_PNG), first page"
    elif product_id == "datadef":
        import urllib.request
        from harness.oauth import USER_AGENT
        diagram_id = readback_mcp.datadef_diagram_id(calls)
        if not diagram_id:
            raise RuntimeError("no Datadef diagram to draw")
        text, is_error = readback_mcp.call_tool(product_id, product, "export_diagram",
                                                {"diagram_id": diagram_id, "format": "png"})
        link = re.search(r"https://datadef\.io/api/export/image\S+", text or "")
        if is_error or not link:
            raise RuntimeError(f"Datadef export failed: {(text or '')[:200]}")
        request = urllib.request.Request(link.group(0).rstrip(").,"), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=120) as response:
            png = response.read()
        png, geometry = _reframe(png), None
        source = "Datadef's PNG export (MCP export_diagram)"
    elif product_id == "figma":
        import urllib.request
        from harness.oauth import USER_AGENT
        key = readback_mcp.figma_file_key(calls)
        if not key:
            raise RuntimeError("no FigJam file to draw")
        page = readback_mcp.figma_get(f"/files/{key}?depth=1")["document"]["children"][0]["id"]
        link = readback_mcp.figma_get(f"/images/{key}?ids={page}&format=png&scale=1")["images"].get(page)
        if not link:
            raise RuntimeError("Figma rendered no image")
        with urllib.request.urlopen(urllib.request.Request(link, headers={"User-Agent": USER_AGENT}), timeout=120) as r:
            png = r.read()
        png, geometry = _reframe(png), None
        source = "Figma's own render (REST images endpoint), first page, 1x"
    elif product_id == "tldraw":
        from harness import tldraw as tl
        board = tl.board_id(calls)
        if not board:
            raise RuntimeError("no tldraw board to draw")
        if tl.CURRENT is not None:
            png = tl.CURRENT.image(board)
        else:
            with tl.Tab() as tab:
                png = tab.image(board)
        if not png:
            raise RuntimeError("the tldraw board is empty")
        png, geometry = _reframe(png), None
        source = "tldraw's own export (editor.toImage), in the signed-in tab"
    elif product_id == "mural":
        found = readback_mcp.mural_id(calls)
        if not found:
            raise RuntimeError("no mural to draw")
        png = readback_mcp.call_image(product_id, product, "get_canvas_screenshot", {"mural_id": found})
        png, geometry = _reframe(png), None
        source = "Mural's own canvas screenshot (MCP get_canvas_screenshot)"
    elif product_id == "miro":
        url = readback_mcp.miro_board_url(calls)
        if not url:
            raise RuntimeError("no Miro board to draw")
        bounds = readback_mcp.miro_bounds(readback_mcp.miro_board_svg(product_id, product, url))
        if not bounds:
            raise RuntimeError("the Miro board is empty")
        from harness.judge import unusable
        for _ in range(3):  # the embed sometimes paints nothing (10 blank pictures in edition 2026-12)
            png, geometry = asyncio.run(miro_screenshot(url, bounds)), None
            if not unusable(png):
                break
        else:
            raise RuntimeError("Miro picture blank three times: the board didn't paint")
        # a picture where the drawing is a speck in an empty canvas (Miro's page changed and the
        # framing failed, as on 2026-12-04) must not be judged as if it were fine
        # judged without the strips where Miro's overlays sit (top bar, footer): framed to fit,
        # the drawing spans most of the picture's width or height
        from PIL import Image
        image = Image.open(io.BytesIO(png))
        middle = image.crop((0, 60, image.width, image.height - 70))
        buffer = io.BytesIO()
        middle.save(buffer, "PNG")
        box = _content_box(buffer.getvalue())
        span = max((box[2] - box[0]) / middle.width, (box[3] - box[1]) / middle.height) if box else 0
        if span < 0.5:
            raise RuntimeError(f"Miro picture badly framed: the drawing spans {span:.0%} of it")
        source = "Miro's own renderer: the board in Chrome (view-only embed, signed in as the test account)"
    else:
        raise SystemExit(f"no renderer for {product_id}")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "render.png").write_bytes(png)
    record = {"source": source, "scale": "1 px per diagram unit", "margin_px": MARGIN, "geometry": geometry}
    (out_dir / "render.json").write_text(json.dumps(record, indent=1))
    return record


if __name__ == "__main__":
    # Redraw every turn of runs: from the transcript, or from the replies recorded with
    # the turn for products read from their server (pictures that are the vendor's own
    # snapshot or export can't be redrawn later, and are skipped).
    from harness import readback_mcp, transcript
    from harness.run import load_products
    for run_dir in map(Path, sys.argv[1:]):
        meta = json.loads((run_dir / "meta.json").read_text())
        product = load_products()[meta["product"]]
        if meta["product"] in ("whimsical", "eraser"):
            print(run_dir, "the vendor's own picture: not redrawn")
            continue
        events = transcript.load(run_dir / "transcript.jsonl")
        for n in range(1, len(transcript.turns(events)) + 1):
            calls = transcript.tool_calls(transcript.up_to_turn(events, n), saved_dir=run_dir / "tool-results")
            raw = run_dir / f"turn-{n}" / "readback-raw.json"
            if product["readback"] != "transcript" and raw.exists():
                readback_mcp.REPLAY = {readback_mcp._key(r["tool"], r["arguments"]): (r["text"], r["is_error"])
                                       for r in json.loads(raw.read_text())}
            try:
                record = render_snapshot(meta["product"], product, calls, run_dir / f"turn-{n}")
                print(run_dir, n, record["source"])
            except Exception as error:
                print(run_dir, n, "not redrawn:", repr(error)[:120])
            finally:
                readback_mcp.REPLAY = None
