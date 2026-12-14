"""tldraw: its MCP server reads and edits a board only while the board is open in a browser
tab ("In order for the MCP server to access a file, that file must be open in your
browser", mcp.tldraw.com). The harness plays the user who opens the link: a browser
signed in as the test account (harness.login tldraw --browser) opens every board the
agent creates or names, as soon as it appears in the session, and keeps it open for the
run. The same tab reads the board back from tldraw's own editor (window.editor on
tldraw.com: shapes, arrow bindings, page bounds), draws the picture with tldraw's own
export, and empties the board at cleanup. No other account or token is involved.
"""

import base64
import json
import queue
import re
import threading

from harness.login import browser_profile

BOARD_URL = re.compile(r"tldraw\.com/f/([A-Za-z0-9_-]{8,})")
BOARD_ID = re.compile(r'"boardId"\s*:\s*"([A-Za-z0-9_-]{8,})"')
READY_MS = 15000

READ = """() => {
  const e = window.editor;
  const plain = rt => {
    const out = [];
    const walk = n => { if (!n) return; if (n.text) out.push(n.text);
      if (n.type === 'paragraph' || n.type === 'hardBreak') out.push('\\n'); (n.content || []).forEach(walk); };
    walk(rt);
    return out.join('').replace(/\\n+/g, '\\n').trim();
  };
  const shapes = [];
  for (const page of e.getPages()) {
    for (const id of e.getPageShapeIds(page.id)) {
      const s = e.getShape(id), b = e.getShapePageBounds(id);
      const bindings = s.type === 'arrow' ? e.getBindingsFromShape(id, 'arrow').map(x => ({to: x.toId, terminal: x.props.terminal})) : [];
      shapes.push({id: s.id, type: s.type, page: page.id, parentId: s.parentId,
                   box: b ? [b.x, b.y, b.w, b.h] : null,
                   geo: s.props.geo || null, name: s.props.name || null,
                   text: s.props.richText ? plain(s.props.richText) : (s.props.text || ''),
                   arrowheadStart: s.props.arrowheadStart || null, arrowheadEnd: s.props.arrowheadEnd || null,
                   // an arrow's two ends on the page, for ends not attached to a shape
                   ends: s.type === 'arrow' && s.props.start && s.props.end ? (() => {
                     const t = e.getShapePageTransform(id);
                     const p = q => { const r = t.applyToPoint(q); return [r.x, r.y]; };
                     return {start: p(s.props.start), end: p(s.props.end)};
                   })() : null,
                   // a line's points on the page, in order (lines don't bind to shapes)
                   points: s.type === 'line' && s.props.points ? (() => {
                     const t = e.getShapePageTransform(id);
                     return Object.values(s.props.points)
                       .sort((a, b) => a.index < b.index ? -1 : a.index > b.index ? 1 : 0)
                       .map(q => { const r = t.applyToPoint(q); return [r.x, r.y]; });
                   })() : null,
                   closed: s.type === 'draw' ? !!s.props.isClosed : null,
                   bindings});
    }
  }
  return shapes;
}"""

IMAGE = """async () => {
  const e = window.editor;
  const ids = [...e.getCurrentPageShapeIds()];
  if (!ids.length) return null;
  const {blob} = await e.toImage(ids, {format: 'png', background: true, padding: 32, scale: 1});
  const buf = new Uint8Array(await blob.arrayBuffer());
  let s = ''; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return btoa(s);
}"""

EMPTY = """async () => {
  const e = window.editor;
  for (const page of e.getPages()) {
    e.setCurrentPage(page.id);
    e.deleteShapes([...e.getCurrentPageShapeIds()]);
  }
  return [...e.getPages()].reduce((n, p) => n + e.getPageShapeIds(p.id).size, 0);
}"""


class Tab:
    """A signed-in browser, in its own thread (Playwright's sync API stays on one thread),
    holding tldraw boards open. Use as a context manager."""

    def __init__(self):
        self.jobs, self.pages, self.thread = queue.Queue(), {}, None

    def __enter__(self):
        profile = browser_profile("tldraw")
        if not (profile / "Default" / "Cookies").exists():
            raise RuntimeError("no signed-in browser profile: run harness.login tldraw --browser")
        started = threading.Event()

        def loop():
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                self.context = p.chromium.launch_persistent_context(
                    str(profile), channel="chrome", headless=True,
                    ignore_default_args=["--use-mock-keychain", "--enable-automation"],
                    viewport={"width": 1400, "height": 900})
                started.set()
                while True:
                    job = self.jobs.get()
                    if job is None:
                        break
                    fn, box = job
                    try:
                        box["value"] = fn()
                    except Exception as error:
                        box["error"] = error
                    box["done"].set()
                self.context.close()

        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()
        started.wait(60)
        return self

    def __exit__(self, *exc):
        self.jobs.put(None)
        self.thread.join(60)

    def _run(self, fn, wait=True):
        box = {"done": threading.Event()}
        self.jobs.put((fn, box))
        if not wait:
            return None
        box["done"].wait(120)
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def _page(self, board):
        if board not in self.pages:
            page = self.context.new_page()
            page.goto(f"https://www.tldraw.com/f/{board}", wait_until="domcontentloaded")
            if "sign-in" in page.url or "/login" in page.url:
                raise RuntimeError("the browser profile is signed out: run harness.login tldraw --browser")
            page.wait_for_function("() => window.editor && window.tldrawReady !== false", timeout=READY_MS)
            page.wait_for_timeout(1500)  # let the board sync
            self.pages[board] = page
        return self.pages[board]

    def open(self, board, wait=False):
        """Open a board (as soon as it's seen: the agent's next call needs it open)."""
        return self._run(lambda: self._page(board) and None, wait=wait)

    def watch(self, event):
        """Called with every event of the session: opens any board a tool result names."""
        if event.get("type") != "user":
            return
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:  # a prompt's content is a plain string
            if isinstance(block, dict) and block.get("type") == "tool_result":
                text = json.dumps(block.get("content"))
                for board in set(BOARD_URL.findall(text) + BOARD_ID.findall(text)):
                    if board not in self.pages:
                        self.open(board)

    def read(self, board):
        return self._run(lambda: self._page(board).evaluate(READ))

    def image(self, board):
        def shoot():
            page = self._page(board)
            page.wait_for_timeout(800)
            data = page.evaluate(IMAGE)
            return base64.b64decode(data) if data else None
        return self._run(shoot)

    def empty(self, board):
        def clear():
            page = self._page(board)
            left = page.evaluate(EMPTY)
            page.wait_for_timeout(2500)  # let the deletion sync to tldraw's server
            return left
        return self._run(clear)


CURRENT = None  # the tab of the run in progress, if any


def tab():
    """The run's tab, or a fresh one (e.g. for a redraw after the run)."""
    return CURRENT


def board_id(calls):
    """The board the agent last created or drew on."""
    for call in reversed(calls):
        if call["is_error"] or "tldraw" not in call["name"]:
            continue
        name = call["name"].split("__")[-1]
        if name in ("apply_ops", "add_image", "rename_board", "create_board", "get_page_info", "get_board_info"):
            found = call["input"].get("boardId") or (BOARD_ID.findall(call["result"] or "") or [None])[0]
            if found and name in ("apply_ops", "add_image", "create_board", "rename_board"):
                return found
    return None
