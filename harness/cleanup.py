"""Every run starts from the same account state: once a run is read back, drawn and scored,
what it created in the product is deleted, so a later run's agent can't find it and edit
it instead of starting afresh (and free plans that cap files don't fill up). Only what the
run's own transcript shows it created is deleted, nothing else in the account. What was
deleted is recorded in the run's meta.

    uv run -m harness.cleanup [--product P]            list what earlier runs left behind
    uv run -m harness.cleanup [--product P] --delete   and delete it

Whimsical moves what it deletes to the trash, from where it can be restored. Every run
keeps its own copy of what it drew (diagram.json, the replies read back, the picture).
"""

import argparse
import json
import re
import urllib.error
import urllib.request

from harness import readback_mcp, transcript
from harness.claude import mcp_token
from harness.oauth import USER_AGENT
from harness.run import DATA_DIR, load_products

WHIMSICAL_CREATES = ("create_resource", "create_file", "copy_resource")


def created(product_id, calls):
    """What the run created in the product, from the replies to its create calls."""
    items = []
    for c in calls:
        name = c["name"].split("__")[-1]
        text = c["result"] or ""
        if c["is_error"]:
            continue
        if product_id == "whimsical" and name in WHIMSICAL_CREATES:
            try:
                items.append({"id": json.loads(text)["id"]})
            except (ValueError, KeyError, TypeError):
                # Match the server's ID after the quoted title, never an ID inside it.
                # Gemini can prepend a topic summary. Skip ambiguous receipts.
                ids = re.findall(r'^Created board ".*" \(id: (\w+)\)\.$', text, re.MULTILINE)
                if len(ids) == 1:
                    items.append({"id": ids[0]})
        elif product_id == "diagramzu" and name == "create_diagram":
            found = re.search(r"Created:\s*([0-9a-f-]{36})", text)
            space = re.search(r"space=(org_[A-Za-z0-9]+)", text)
            if found:
                items.append({"id": found.group(1), "space": space.group(1) if space else None})
        elif product_id == "mermaid" and name == "create_mermaid_chart_diagram":
            found = re.search(r'"?document_?id"?\s*[:=]\s*"?([0-9a-f-]{36})', text, re.I) or \
                re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", text)
            if found:
                items.append({"id": found.group(1)})
    if product_id == "lucid":
        for c in calls:
            name = c["name"].split("__")[-1]
            if c["is_error"] or not name.startswith(("lucid_create", "lucid_convert")):
                continue
            found = re.search(r'"documentId"\s*:\s*"([0-9a-f-]{36})"', c["result"] or "")
            if found:
                items.append({"id": found.group(1)})
    if product_id == "datadef":
        for c in calls:
            if not c["is_error"] and c["name"].split("__")[-1] in ("create_diagram", "create_blank_diagram"):
                # text from a plain client ("diagram_id: …"), JSON in Claude Code ("canvasId")
                found = re.search(r"diagram_id:\s*([0-9a-f-]{36})", c["result"] or "") or \
                    re.search(r'"(?:diagram_id|canvasId)"\s*:\s*"([0-9a-f-]{36})"', c["result"] or "")
                if found:
                    items.append({"id": found.group(1)})
    if product_id == "miro":
        for c in calls:
            if not c["is_error"] and c["name"].split("__")[-1] in ("board_create", "board_create_format"):
                found = readback_mcp.MIRO_BOARD.search(c["result"] or "")
                if found:
                    items.append({"id": found.group(0)})
    if product_id == "mural":  # murals it created, and any it drew on (e.g. the account's starter mural)
        for c in calls:
            if not c["is_error"] and c["name"].split("__")[-1] == "create_mural":
                try:
                    items.append({"id": json.loads(c["result"] or "")["mural_id"]})
                except (ValueError, KeyError):
                    pass
        written = readback_mcp.mural_id(calls)
        if written:
            items.append({"id": written})
    if product_id == "tldraw":  # boards it created, and the one it drew on
        from harness import tldraw as tl
        for c in calls:
            if not c["is_error"] and c["name"].split("__")[-1] == "create_board":
                items += [{"id": b} for b in tl.BOARD_ID.findall(c["result"] or "")]
        if tl.board_id(calls):
            items.append({"id": tl.board_id(calls)})
    if product_id == "eraser":  # the file the agent last created or changed, and any map it made
        file_id, _ = readback_mcp.eraser_ids(calls)
        if file_id:
            items.append({"id": file_id})
        for c in calls:
            if not c["is_error"] and c["name"].split("__")[-1] == "create_map":
                try:
                    items.append({"id": json.loads((c["result"] or "").split("\n", 1)[0])["id"], "map": True})
                except (ValueError, KeyError):
                    pass
    unique = {}
    for item in items:
        unique.setdefault(item["id"], item)
    return list(unique.values())


def _http_delete(url, token):
    """Done only on a 2xx: a 404 can mean a wrong address as well as an item already gone."""
    request = urllib.request.Request(url, method="DELETE",
                                     headers={"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return True, f"HTTP {response.status}"
    except urllib.error.HTTPError as error:
        return False, f"HTTP {error.code} {error.read().decode()[:120]}"


_LUCID_ARCHIVE = {}


def lucid_archive(product, document_id):
    """Lucid's MCP server can't delete a document, and its REST API doesn't take the MCP
    token: the document is renamed and moved into an "archive" folder, so a later agent
    searching for the task's words doesn't find it. Empty that folder by hand now and then."""
    if "id" not in _LUCID_ARCHIVE:
        text, is_error = readback_mcp.call_tool("lucid", product, "lucid_list_folder_contents", {})
        folder = next((i for i in json.loads(text).get("items", []) if i.get("type") == "folder"
                       and i.get("name") == "archive"), None) if not is_error else None
        if not folder:
            text, is_error = readback_mcp.call_tool("lucid", product, "lucid_create_folder", {"name": "archive"})
            if is_error:
                return False, f"couldn't create the archive folder: {text[:150]}"
            reply = json.loads(text)
            folder = {"id": reply.get("id") or reply.get("folderId")}
        _LUCID_ARCHIVE["id"] = folder["id"]
    text, is_error = readback_mcp.call_tool("lucid", product, "lucid_update_document_metadata", {
        "document_id": document_id, "title": "archived", "parent": _LUCID_ARCHIVE["id"]})
    return not is_error, ("archived (Lucid can't delete through MCP): " if not is_error else "") + text[:150]


def datadef_empty(product, diagram_id):
    """Datadef's MCP server can't delete a diagram (and documents no other way): its
    contents are removed instead (every zone, node, note and so every edge), so a later
    agent finds nothing to reuse."""
    described, is_error = readback_mcp.call_tool("datadef", product, "canvas_describe_canvas", {"diagram_id": diagram_id})
    if is_error:
        return False, described[:150]
    ids = re.findall(r'^\s*([0-9a-f]{8}-[0-9a-f-]{27})\s+(?:"|note\b)', described, re.M)  # items and notes
    if not ids:
        return True, "already empty"
    text, is_error = readback_mcp.call_tool("datadef", product, "canvas_remove_nodes",
                                            {"diagram_id": diagram_id, "nodes": ids, "keepChildren": False})
    return not is_error, ("emptied (Datadef can't delete through MCP): " if not is_error else "") + text[:150]


def miro_empty(product, url):
    """Miro's MCP server can't delete a board, and its REST API doesn't take the MCP token:
    every item on the board is deleted instead (data-deleted, Miro's own edit format), and
    the board is renamed, so a later agent finds nothing to reuse."""
    import xml.etree.ElementTree as ET
    svg = readback_mcp.miro_board_svg("miro", product, url)
    root = ET.fromstring(svg)
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    strip = lambda tag: tag.split("}")[-1]
    items = [c for c in root.iter() if c.get("data-miro-id")]
    # Miro refuses to delete a frame that still holds items: connectors first, then the other
    # items, then the frames, each echoed back as read and marked deleted
    for batch in ([c for c in items if strip(c.tag) == "line"],
                  [c for c in items if strip(c.tag) not in ("line", "g")],
                  [c for c in items if strip(c.tag) == "g"]):
        gone = []
        for c in batch:
            c.set("data-deleted", "true")
            if strip(c.tag) == "g":
                for child in list(c):
                    if child.get("data-miro-id"):
                        c.remove(child)
            gone.append(re.sub(r'\sxmlns(:\w+)?="[^"]*"', "", ET.tostring(c, encoding="unicode")))
        if not gone:
            continue
        text, is_error = readback_mcp.call_tool("miro", product, "canvas_update_from_svg", {
            "miro_url": url, "svg": '<svg xmlns="http://www.w3.org/2000/svg">' + "".join(gone) + "</svg>"})
        if is_error or not json.loads(text).get("success", True):
            return False, text[:200]
    readback_mcp.call_tool("miro", product, "board_update_metadata", {"miro_url": url, "title": "archived"})
    left = ET.fromstring(readback_mcp.miro_board_svg("miro", product, url))
    count = sum(1 for c in left if c.get("data-miro-id"))
    return count == 0, f"emptied and renamed (Miro can't delete through MCP); {count} item(s) left"


def mural_empty(product, mural):
    """Mural's MCP server can't delete a mural: every widget on it is deleted instead, and
    the mural is renamed, so a later agent finds nothing to reuse."""
    text, is_error = readback_mcp.call_tool("mural", product, "list_widgets", {"mural_id": mural, "view": "compact"})
    if is_error:
        return False, text[:150]
    ids = [w["widget_id"] for w in json.loads(text).get("widgets", [])]
    if ids:
        text, is_error = readback_mcp.call_tool("mural", product, "delete_widgets",
                                                {"mural_id": mural, "widget_ids": ids, "delete_contents": True})
        if is_error:
            return False, text[:150]
    readback_mcp.call_tool("mural", product, "update_mural_settings", {"mural_id": mural, "title": "archived"})
    text, _ = readback_mcp.call_tool("mural", product, "list_widgets", {"mural_id": mural, "view": "compact"})
    left = len(json.loads(text).get("widgets", []))
    return left == 0, f"emptied and renamed (Mural can't delete through MCP); {left} widget(s) left"


_SPACES = {}


def diagramzu_space(product):
    """The one space the Diagramzu token can reach."""
    if "id" not in _SPACES:
        text, _ = readback_mcp.call_tool("diagramzu", product, "list_spaces", {})
        found = re.search(r"id: (org_[A-Za-z0-9]+)", text)
        _SPACES["id"] = found.group(1) if found else None
    return _SPACES["id"]


def delete(product_id, product, item):
    if product_id == "whimsical":
        text, is_error = readback_mcp.call_tool(product_id, product, "delete_resource", {"id": item["id"]})
        return not is_error, text[:200]
    if product_id == "eraser" and item.get("map"):
        text, is_error = readback_mcp.call_tool(product_id, product, "delete_map", {"mapId": item["id"]})
        return not is_error, text[:200]
    if product_id == "eraser":
        text, is_error = readback_mcp.call_tool(product_id, product, "delete_file", {"fileId": item["id"]})
        return not is_error, text[:200]
    if product_id == "lucid":
        return lucid_archive(product, item["id"])
    if product_id == "datadef":
        return datadef_empty(product, item["id"])
    if product_id == "miro":
        return miro_empty(product, item["id"])
    if product_id == "mural":
        return mural_empty(product, item["id"])
    if product_id == "tldraw":
        from harness import tldraw as tl
        if tl.CURRENT is not None:
            left = tl.CURRENT.empty(item["id"])
        else:
            with tl.Tab() as tab:
                left = tab.empty(item["id"])
        return left == 0, f"emptied in the signed-in tab (tldraw's MCP can't delete a board); {left} shape(s) left"
    if product_id == "diagramzu":
        if not item.get("space"):
            return False, "no space id in the create reply"
        if item["space"] != diagramzu_space(product):
            return False, "skipped: in another account's space, which this token can't reach"
        # the REST API is on api.diagramzu.ai (the docs say diagramzu.ai, which answers 404)
        return _http_delete(f"https://api.diagramzu.ai/api/spaces/{item['space']}/diagrams/{item['id']}",
                            mcp_token(product_id, product))
    if product_id == "mermaid":
        return _http_delete(f"https://www.mermaidchart.com/rest-api/documents/{item['id']}",
                            mcp_token(product_id, product))
    return False, "nothing to delete for this product"


def clean_run(out_dir, product_id, product):
    calls = transcript.tool_calls(transcript.load(out_dir / "transcript.jsonl"))
    items = created(product_id, calls)
    if not items:
        return []
    done = []
    for item in items:
        ok, reply = delete(product_id, product, item)
        done.append({"deleted": item["id"], "ok": ok, "reply": reply})
    meta = json.loads((out_dir / "meta.json").read_text())
    meta["cleanup"] = done
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1))
    return done


def left_behind(product_ids):
    """Runs whose created items weren't all deleted."""
    for meta_file in sorted((DATA_DIR / "runs").glob("*/*/*/meta.json")):
        run_dir = meta_file.parent
        product_id = run_dir.parts[-2]
        if product_id not in product_ids:
            continue
        cleaned = json.loads(meta_file.read_text()).get("cleanup")
        if isinstance(cleaned, list) and all(c["ok"] or c["reply"].startswith("skipped") for c in cleaned):
            continue
        if isinstance(cleaned, dict) and cleaned.get("ok"):  # the earlier, Eraser-only record
            continue
        calls = transcript.tool_calls(transcript.load(run_dir / "transcript.jsonl"))
        items = created(product_id, calls)
        if items:
            yield run_dir, product_id, items


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--product", action="append", help="default: every product that keeps files")
    parser.add_argument("--delete", action="store_true", help="delete them (otherwise only list)")
    args = parser.parse_args()
    products = load_products()
    product_ids = args.product or ["whimsical", "diagramzu", "mermaid", "eraser", "lucid", "datadef", "miro", "mural", "tldraw"]
    total = 0
    for run_dir, product_id, items in left_behind(product_ids):
        total += len(items)
        print(f"{run_dir.parts[-3]}/{product_id}/{run_dir.name}: {len(items)} item(s)")
        if args.delete:
            for c in clean_run(run_dir, product_id, products[product_id]):
                print(f"   {c['deleted']}: {'deleted' if c['ok'] else 'NOT deleted, ' + c['reply']}")
    print(f"{total} item(s) {'handled' if args.delete else 'left behind; --delete to delete them'}")
