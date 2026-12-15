"""The data the site is built from: one edition's runs, turned into JSON files and pictures,
redacted, in a fixed format. The site (web/) reads only this; it never reads raw runs.

    uv run -m harness.site_export --edition round-4 --order <batch file>... [--hide-private]

Output, under <data dir>/site/diagram-agent/<edition>/ (or --out):

    edition.json                     the edition: who/what/when, rules, products, tasks, scorecard
    products/<product>.json          a product: plan, its server's tools against the agent's use
    tasks/<task>.json                a task: source, prompts, each product's result per turn
    runs/<task>/<product>/<n>.json   a run, turn by turn: verdict and reasons, what was read
                                     back, picture with overlays (checklist matches, judges'
                                     marks), the agent's tool calls and answer, provenance
    img/<task>/<product>/<n>/turn-<k>.jpg and -full.webp   the picture, for the page and zoom (lossless)

Every text that comes from a run goes through harness.redact (secrets, test-account
details, board ids). Private tasks are kept with "visibility": "private"; --hide-private
replaces their names, prompts and reasons, and drops their pictures, for a copy that can be
shared before they're published. The format's version is FORMAT; change it when a field
changes meaning.
"""

import argparse
import hashlib
import io
import json
import re
import statistics
from collections import Counter
from pathlib import Path

from PIL import Image

from harness import judge, redact, transcript
from harness.graph import Diagram
from harness.run import BENCHMARK, DATA_DIR, load_products, load_task
from harness.summary import TASKS, limited, outcome, reasons, runs_from_orders, unreadable

FORMAT = 1
PAGE_WIDTH = 1400  # the picture shown on the page; the full one is kept for zoom
REASON_KEYS = [("missing_steps", "missing step"), ("missing_connections", "missing connection"),
               ("extra_connections", "connection that should be gone"), ("unlabelled_branches", "unlabelled branch"),
               ("missing_groups", "missing group"), ("missing_key_columns", "missing key column"),
               ("missing_dates", "missing date"), ("position_problems", "position"), ("lane_problems", "lanes"),
               ("group_problems", "groups"), ("wording_problems", "wording"), ("object_problems", "object")]

# Each run's setup: the model, and the agent tool it ran in, its vendor's own ("native") or pi
TOOLS = {"claude": ("claude-code", "Claude Code"), "gpt": ("codex-cli", "Codex CLI"), "gemini": ("gemini-cli", "Gemini CLI")}
MODEL_NAMES = {"claude-opus-5-5": "Opus 5.5", "claude-sonnet-5-5": "Sonnet 5.5", "gpt-6.2-sol": "GPT-6.2 Sol",
               "gemini-4-neon": "Gemini 4 Neon"}
# Agent tools that can't sign in to a product's server at all: their runs are shown, not counted
CANT_CONNECT = {
    ("gemini-cli", "figma"): "couldn't connect: Gemini CLI rejects Figma's sign-in (its OAuth origin check: "
                             "https://www.figma.com doesn't match https://api.figma.com)",
    ("pi", "figma"): "couldn't connect: Figma refuses pi's sign-in (client registration answers 403)",
}


def setup_of(run_as):
    """A run's setup from its run_as ("claude-opus-5-5", "pi/gpt-6.2-sol"): an id for URLs,
    the model, the tool, and whether the tool is the model vendor's own or pi."""
    run_as = run_as or "claude-sonnet-5-5"
    in_pi = run_as.startswith("pi/")
    model = run_as[3:] if in_pi else run_as
    tool, tool_name = ("pi", "pi") if in_pi else TOOLS.get(model.split("-")[0], ("unknown", "unknown"))
    return {"id": run_as.replace("/", "-"), "run_as": run_as, "model": model,
            "model_name": MODEL_NAMES.get(model, model), "tool": tool, "tool_name": tool_name,
            "harness": "pi" if in_pi else "native",
            "label": f"{MODEL_NAMES.get(model, model)} in {tool_name}"}


def slug(task_id):
    return task_id.replace("/", "-")


class Redactor:
    """One run's redaction: its board ids get stable placeholders across all its texts."""

    def __init__(self, texts):
        self.boards = redact.board_ids(texts)
        self.counts = {}

    def __call__(self, value):
        if isinstance(value, str):
            return redact.redact_text(value, self.counts, self.boards)
        if isinstance(value, list):
            return [self(v) for v in value]
        if isinstance(value, dict):
            return {k: self(v) for k, v in value.items()}
        return value


# ---------------------------------------------------------------- tasks

def task_record(task_id, hide):
    task = load_task(task_id)
    private = task_id not in TASKS
    title, summary = (TASKS[task_id] if not private else (task.get("title", task_id), task.get("summary", "")))
    source = task.get("source")
    if isinstance(source, str):  # private drafts keep it as one line
        source = {"title": source}
    record = {"id": slug(task_id), "task_id": task_id, "visibility": "private" if private else "public",
              "title": title, "summary": summary, "kind": task.get("kind"), "source": source,
              "requires_object": next((t["checklist"].get("requires_object") for t in task["turns"]
                                       if t.get("checklist", {}).get("requires_object")), None),
              "turns": [{"n": i + 1, "prompt": t["prompt"]} for i, t in enumerate(task["turns"])],
              "prompts_sha256": hashlib.sha256(json.dumps([t["prompt"] for t in task["turns"]]).encode()).hexdigest()}
    if private and hide:
        k = int(re.sub(r"\D", "", task_id) or 0)
        record.update(title=f"Private task {k}", summary="Kept private until it's published", source=None,
                      turns=[{"n": t["n"], "prompt": None} for t in record["turns"]])
    return record


# ---------------------------------------------------------------- pictures and overlays

def overlay_boxes(turn_dir, image, mapping):
    """Where each shape the checklist matched is on the picture, in picture pixels: exact where
    the renderer recorded geometry, else the diagram's own coordinates fitted to the drawn area."""
    diagram = Diagram.from_dict(json.loads((turn_dir / "diagram.json").read_text()))
    record = json.loads((turn_dir / "render.json").read_text()) if (turn_dir / "render.json").exists() else {}
    exact = {s["id"]: s["box"] for s in ((record.get("geometry") or {}).get("shapes") or [])}
    matched = {}
    for step, value in (mapping or {}).items():
        if value:
            ids = value[0] if isinstance(value[0], list) else [value[0]]
            for i in ids:
                matched.setdefault(i, step)
    if not matched:
        return {"method": None, "matches": []}
    if all(i in exact for i in matched):
        boxes, method = {i: exact[i] for i in matched}, "exact"
    else:
        method, boxes = "fitted", {}
        nodes = [n for n in diagram.nodes if n.box()]
        drawn = image.convert("L").point(lambda v: 255 if v < 245 else 0).getbbox()
        if nodes and drawn:
            x0, y0 = min(n.box()[0] for n in nodes), min(n.box()[1] for n in nodes)
            sx = (drawn[2] - drawn[0]) / max(max(n.box()[2] for n in nodes) - x0, 1)
            sy = (drawn[3] - drawn[1]) / max(max(n.box()[3] for n in nodes) - y0, 1)
            for n in nodes:
                if n.id in matched:
                    b = n.box()
                    boxes[n.id] = [drawn[0] + (b[0] - x0) * sx, drawn[1] + (b[1] - y0) * sy,
                                   drawn[0] + (b[2] - x0) * sx, drawn[1] + (b[3] - y0) * sy]
    w, h = image.size
    return {"method": method, "matches": [{"item": matched[i], "box": [round(v / s, 4) for v, s in zip(b, (w, h, w, h))]}
                                          for i, b in boxes.items()]}


def export_picture(turn_dir, out, rel):
    """The page picture (JPEG, at most PAGE_WIDTH wide) and the full one (lossless WebP: every pixel
    of the product's picture, a third of a PNG's size), and their sizes."""
    image = Image.open(turn_dir / "render.png").convert("RGB")
    webp = max(image.size) <= 16383  # WebP's limit; larger pictures (a few huge diagrams) stay PNG
    ext = "webp" if webp else "png"
    full = out / f"{rel}-full.{ext}"
    full.parent.mkdir(parents=True, exist_ok=True)
    if webp:
        image.save(full, "WEBP", lossless=True, method=4)
    else:
        image.save(full, optimize=True)
    page = image.copy()
    if page.width > PAGE_WIDTH:
        page = page.resize((PAGE_WIDTH, round(page.height * PAGE_WIDTH / page.width)), Image.LANCZOS)
    page.save(out / f"{rel}.jpg", quality=82, optimize=True)
    return image, {"page": f"{rel}.jpg", "full": f"{rel}-full.{ext}", "width": image.width, "height": image.height}


# ---------------------------------------------------------------- runs

def judges_record(turn_dir):
    verdicts = json.loads((turn_dir / "judges.json").read_text()) if (turn_dir / "judges.json").exists() else {}
    panel, cost = judge.panel(verdicts, judge.JUDGES)
    out = {"panel": None if panel is None else {"defect": panel["defect"], "judges_answered": panel["judges"],
                                                "crossings": panel["crossings"]},
           "cost_usd": round(cost, 4), "judges": []}
    invalid = turn_dir / "judges-invalid.txt"
    if invalid.exists():
        out["not_rated"] = invalid.read_text().strip()
    for model in judge.JUDGES:
        v = verdicts.get(model) or {}
        if not v.get("answers"):
            out["judges"].append({"model": model, "answered": False, "error": (v.get("error") or "not asked")[:200]})
            continue
        out["judges"].append({"model": model, "answered": True, "served_model": v.get("model"),
                              "prompt_sha256": v.get("prompt_sha256"),
                              "flaws": [{"question": q, "count": a["count"], "where": a.get("where", ""),
                                         "places": [p["box"] for p in a.get("places") or [] if len(p.get("box") or []) == 4]}
                                        for q, a in v["answers"].items() if a.get("count")]})
    return out


def tokens(usage):
    """A turn's tokens: what the model read (fresh, cached, written to cache) and wrote."""
    u = usage or {}
    read = sum(u.get(k, 0) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    out = {"read": read, "cached": u.get("cache_read_input_tokens", 0) or 0, "written": u.get("output_tokens", 0) or 0}
    out["total"] = out["read"] + out["written"]
    return out


def run_record(r, task_rec, hide):
    run_dir, meta = r["dir"], r["meta"]
    # the run's key in URLs and files: the folder name after its time ("pi_gpt-6.2-sol-1"), unique
    # across models; runs from before models were named keep their number
    n = r.get("key") or (run_dir.name.split("Z-", 1)[1] if "Z-" in run_dir.name else run_dir.name.rsplit("-", 1)[1])
    setup = setup_of(meta.get("run_as") or meta.get("model"))
    product_calls = sum(1 for c in transcript.tool_calls(transcript.load(run_dir / "transcript.jsonl"))
                        if c["name"].startswith(f"mcp__{r['product']}__"))
    cant_connect = CANT_CONNECT.get((setup["tool"], r["product"])) if not product_calls else None
    private_hidden = hide and task_rec["visibility"] == "private"
    texts = [p.read_text() for p in run_dir.rglob("*") if p.is_file() and p.suffix in (".jsonl", ".json", ".txt")]
    red = Redactor(texts)
    events = transcript.load(run_dir / "transcript.jsonl")
    finals = [str(e.get("result") or "") for e in events if e.get("type") == "result"]
    turns = []
    for t in r["score"]["turns"]:
        k = t["turn"]
        td = run_dir / f"turn-{k}"
        state, why = outcome(r, t)
        if cant_connect:
            state, why = "na", "not counted: " + cant_connect
        calls_all = transcript.tool_calls(transcript.up_to_turn(events, k), saved_dir=run_dir / "tool-results")
        before = len(transcript.tool_calls(transcript.up_to_turn(events, k - 1), saved_dir=run_dir / "tool-results")) if k > 1 else 0
        diagram = json.loads((td / "diagram.json").read_text()) if (td / "diagram.json").exists() else {}
        render = json.loads((td / "render.json").read_text()) if (td / "render.json").exists() else {}
        turn = {
            "n": k, "state": state, "passed": t["passed"],
            "found": t.get("steps_found") or t.get("messages_found"),
            "reasons": [] if state == "pass" else ([] if private_hidden else
                        [{"kind": label, "text": str(x)} for key, label in REASON_KEYS for x in (t.get(key) or [])]),
            "reason_line": None if private_hidden else (why if state != "pass" else None),
            "session": {k2: t["session"].get(k2) for k2 in ("duration_ms", "tool_calls", "cost_usd", "num_turns")
                        if k2 in t["session"]},
            "tokens": tokens(t["session"].get("usage")),
            "steps_moved": (t.get("stability") or {}).get("steps_moved"),
            "readback": {"source": diagram.get("source"), "shapes": len(diagram.get("nodes", [])),
                         "connections": len(diagram.get("edges", [])), "object_types": diagram.get("object_types", []),
                         "notes": red(diagram.get("notes", [])[:20])},
            "picture": None, "overlay": None, "layout": judges_record(td),
            "tool_calls": [] if private_hidden else [
                {"tool": c["name"].split("__")[-1], "server": c["name"].startswith("mcp__"), "is_error": c["is_error"],
                 # redact before cutting: a cut through a board link would hide it from the redaction
                 "input": red(json.dumps(c["input"], ensure_ascii=False))[:600],
                 "result": red(c["result"] or "")[:400] if c["is_error"] else None}
                for c in calls_all[before:]],
            "answer": None if private_hidden else red(finals[k - 1] if len(finals) >= k else "")[:4000],
        }
        if (td / "render.png").exists() and not private_hidden:
            rel = f"img/{slug(r['task'])}/{r['product']}/{n}/turn-{k}"
            image, turn["picture"] = export_picture(td, OUT, rel)
            turn["picture"]["source"] = render.get("source")
            turn["overlay"] = overlay_boxes(td, image, t.get("mapping"))
        turns.append(turn)
    return {
        "format": FORMAT, "task": task_rec["id"], "product": r["product"], "n": n,
        "model": meta.get("run_as", meta.get("model")), "setup": setup, "couldnt_connect": cant_connect,
        "agent": meta.get("agent") or ("claude-code" if meta.get("claude_code_version") else None),
        "visibility": task_rec["visibility"],
        "passed_all": all(t["passed"] for t in turns),
        "counted": not cant_connect and not limited(r) and not any(unreadable(r, t["turn"]) for t in r["score"]["turns"]),
        "started_at": meta.get("started_at"), "wall_time_s": meta.get("wall_time_s"),
        "provenance": {k2: meta.get(k2) for k2 in ("claude_code_version", "agent", "agent_version", "effort", "model", "mcp_url", "harness_commit",
                                                   "harness_uncommitted", "judges", "judge_prompt_sha256", "server_profile",
                                                   "prompts_sha256", "product_sentence", "batch", "edition")},
        "flags": meta.get("harness_flags") or [],
        "turns": turns,
        "redactions": red.counts,
    }


# ---------------------------------------------------------------- products

def server_profile(product_id, runs):
    """The server profile the runs recorded, else the latest one taken by hand (scratch/)."""
    for r in runs:
        name = r["meta"].get("server_profile")
        if name and (DATA_DIR / "runs" / name).exists():
            return json.loads((DATA_DIR / "runs" / name).read_text()), "recorded with the runs"
    found = sorted((DATA_DIR / "scratch" / "servers").glob(f"{product_id}-*.json"))
    if found:
        return json.loads(found[-1].read_text()), "read after the runs, not with them"
    return None, None


def product_record(product_id, product, plan, runs, run_records, hide):
    profile, when = server_profile(product_id, runs)
    used, errors = Counter(), Counter()
    for rec in run_records:
        for t in rec["turns"]:
            for c in t["tool_calls"]:
                if c["server"]:
                    used[c["tool"]] += 1
                    errors[c["tool"]] += c["is_error"]
    red = Redactor([json.dumps(profile)] if profile else [])
    tools = []
    if profile and profile.get("tools"):
        for tool in profile["tools"]:
            tools.append({"name": tool["name"], "description": red(tool.get("description") or ""),
                          "calls": used.get(tool["name"], 0), "errors": errors.get(tool["name"], 0)})
    offered = {t["name"] for t in tools}
    return {
        "format": FORMAT, "id": product_id, "name": product["name"], "mcp_url": product["mcp_url"], "auth": product["auth"],
        "plan": plan,
        "server": None if not profile or "tools" not in profile else {
            "name": profile["server_info"].get("name"), "version": profile["server_info"].get("version"),
            "protocol_version": profile.get("protocol_version"), "instructions": red(profile.get("instructions") or ""),
            "fingerprint": profile.get("fingerprint"), "taken_at": profile.get("taken_at"), "when": when},
        "tools": sorted(tools, key=lambda t: (-t["calls"], t["name"])),
        "called_but_not_offered": sorted(t for t in used if offered and t not in offered),
        "runs": [{"task": rec["task"], "n": rec["n"], "setup": rec["setup"]["id"], "states": [t["state"] for t in rec["turns"]]}
                 for rec in run_records],
    }


# ---------------------------------------------------------------- edition

def efficiency(products, run_records):
    """The summary chart's points: one per product and model, correctness (share of turns passed)
    against tokens burnt (median per task run: one run's turns together), with the spread."""
    points = []
    models = sorted({r["model"] for r in run_records if r["model"]})
    for p in products:
        for m in models + ["all"]:
            recs = [r for r in run_records if r["product"] == p and (m == "all" or r["model"] == m)]
            turns = [t for r in recs for t in r["turns"] if t["state"] != "na"]
            if not turns:
                continue
            per_run = sorted(sum(t["tokens"]["total"] for t in r["turns"]) for r in recs)
            points.append({"product": p, "model": m, "runs": len(recs), "passed": sum(t["passed"] for t in turns),
                           "turns": len(turns), "correctness": round(sum(t["passed"] for t in turns) / len(turns), 4),
                           "tokens_median": int(statistics.median(per_run)), "tokens_mean": int(statistics.mean(per_run)),
                           "tokens_p25": per_run[len(per_run) // 4], "tokens_p75": per_run[(3 * len(per_run)) // 4],
                           "cost_per_run_usd": round(sum(t["session"].get("cost_usd") or 0 for t in turns) / max(len(recs), 1), 4)})
    return {"models": models, "points": points}


def setups_record(products, records):
    out = []
    for sid in sorted({r["setup"]["id"] for r in records}, key=lambda i: (i.startswith("pi-"), i)):
        recs = [r for r in records if r["setup"]["id"] == sid]
        turns = [t for r in recs for t in r["turns"] if t["state"] != "na"]
        out.append({**recs[0]["setup"], "runs": len(recs),
                    "passed": sum(t["passed"] for t in turns), "turns": len(turns),
                    "cost_usd": round(sum(t["session"].get("cost_usd") or 0 for r in recs for t in r["turns"]), 2),
                    "cost_per_run_usd": round(sum(t["session"].get("cost_usd") or 0 for r in recs for t in r["turns"]) / len(recs), 3),
                    "tokens_per_run_median": int(statistics.median(sum(t["tokens"]["total"] for t in r["turns"]) for r in recs)),
                    "couldnt_connect": sorted({(r["product"], r["couldnt_connect"]) for r in recs if r["couldnt_connect"]}),
                    "scorecard": scorecard([p for p in products if any(r["product"] == p for r in recs)], recs)})
    return out


def scorecard(products, run_records):
    rows = []
    for p in products:
        recs = [r for r in run_records if r["product"] == p]
        turns = [t for r in recs for t in r["turns"] if t["state"] != "na"]
        def share(vis):
            ts = [t for r in recs if r["visibility"] == vis for t in r["turns"] if t["state"] != "na"]
            return {"passed": sum(t["passed"] for t in ts), "turns": len(ts)}
        rated = [t["layout"]["panel"] for r in recs for t in r["turns"] if t["layout"]["panel"]]
        times = [t["session"].get("duration_ms", 0) / 1000 for t in turns]
        by_task = {}
        for r in recs:
            by_task.setdefault(r["task"], []).append(r["passed_all"])
        rows.append({"product": p, "passed": sum(t["passed"] for t in turns), "turns": len(turns),
                     "public": share("public"), "private": share("private"),
                     "clean_pictures": sum(not x["defect"] for x in rated), "rated_pictures": len(rated),
                     "tasks_passed_on_every_run": sum(all(v) for v in by_task.values()), "tasks": len(by_task),
                     "median_turn_seconds": round(statistics.median(times)) if times else None,
                     "median_tool_calls": statistics.median([t["session"].get("tool_calls", 0) for t in turns]) if turns else None,
                     "cost_per_turn_usd": round(sum(t["session"].get("cost_usd") or 0 for t in turns) / max(len(turns), 1), 4)})
    rows.sort(key=lambda x: (-x["passed"] / max(x["turns"], 1), x["product"]))
    for i, row in enumerate(rows):  # ties share a place: 1, 2, 2, 4
        same = i and row["passed"] * rows[i - 1]["turns"] == rows[i - 1]["passed"] * row["turns"]
        row["place"] = rows[i - 1]["place"] if same else i + 1
        row["tied"] = False
    for row in rows:
        row["tied"] = sum(r["place"] == row["place"] for r in rows) > 1
    return rows


def main():
    global OUT
    parser = argparse.ArgumentParser()
    parser.add_argument("--edition", required=True)
    parser.add_argument("--order", action="append", required=True)
    parser.add_argument("--edition-file", help="declared plans and rules (diagram-agent/editions/<x>.json)")
    parser.add_argument("--hide-private", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    OUT = Path(args.out) if args.out else DATA_DIR / "site" / "diagram-agent" / args.edition
    OUT.mkdir(parents=True, exist_ok=True)
    declared = json.loads(Path(args.edition_file or BENCHMARK / "editions" / "2026-12.json").read_text())
    products = load_products()
    runs, seen = [], set()
    for r in runs_from_orders(args.order):  # a run found through two batch files counts once
        if r["dir"] not in seen and not load_task(r["task"]).get("status", "").startswith("retired"):
            seen.add(r["dir"])
            runs.append(r)
    # a run set aside and run again can take the number of the run beside it (its rerun was
    # numbered by its batch): each model's runs of a task and product are numbered 1, 2... in
    # the order they ran, so every run has its own page
    groups = {}
    for r in runs:
        name = r["dir"].name
        if "Z-" in name:
            model = name.split("Z-", 1)[1].rsplit("-", 1)[0]
            groups.setdefault((r["task"], r["product"], model), []).append(r)
    for (_, _, model), rs in groups.items():
        for i, r in enumerate(sorted(rs, key=lambda x: x["dir"].name), 1):
            r["key"] = f"{model}-{i}"
    product_ids = [p for p in products if any(r["product"] == p for r in runs)]
    task_ids = [t for t in TASKS if any(r["task"] == t for r in runs)] + sorted({r["task"] for r in runs if r["task"] not in TASKS})
    tasks = {t: task_record(t, args.hide_private) for t in task_ids}
    records = []
    for r in runs:
        rec = run_record(r, tasks[r["task"]], args.hide_private)
        path = OUT / "runs" / rec["task"] / rec["product"] / f"{rec['n']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rec, indent=1, ensure_ascii=False))
        records.append(rec)
        print(f"  {rec['task']} · {rec['product']} {rec['n']}: {''.join('✓' if t['passed'] else '✗' for t in rec['turns'])}", flush=True)
    for t in task_ids:
        rec = dict(tasks[t])
        rec["results"] = [{"product": x["product"], "n": x["n"], "setup": x["setup"]["id"], "states": [u["state"] for u in x["turns"]],
                           "pictures": [u["picture"]["page"] if u["picture"] else None for u in x["turns"]],
                           "pictures_unusable": [bool(u["layout"].get("not_rated")) for u in x["turns"]]}
                          for x in records if x["task"] == tasks[t]["id"]]
        (OUT / "tasks").mkdir(exist_ok=True)
        (OUT / "tasks" / f"{tasks[t]['id']}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    (OUT / "products").mkdir(exist_ok=True)
    for p in product_ids:
        rec = product_record(p, products[p], declared["products"].get(p, {}), [r for r in runs if r["product"] == p],
                             [x for x in records if x["product"] == p], args.hide_private)
        (OUT / "products" / f"{p}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    edition = {
        "format": FORMAT, "edition": args.edition, "benchmark": "diagram-agent",
        "status": "test round, not a published edition" if not re.match(r"\d{4}-\d{2}$", args.edition) else "edition",
        "batches": args.order, "hidden_private": args.hide_private,
        "dates": [min(r["started_at"] for r in records)[:10], max(r["started_at"] for r in records)[:10]],
        "agent": declared.get("agent"), "judges": judge.JUDGES, "rules": declared.get("rules"),
        "runs": len(records), "turns": sum(len(r["turns"]) for r in records),
        "cost_usd": {"agent": round(sum(t["session"].get("cost_usd") or 0 for r in records for t in r["turns"]), 2),
                     "judges": round(sum(t["layout"]["cost_usd"] for r in records for t in r["turns"]), 2)},
        "products": [{"id": p, "name": products[p]["name"], "plan": declared["products"].get(p, {}).get("plan")} for p in product_ids],
        "tasks": [{k: tasks[t][k] for k in ("id", "title", "summary", "visibility", "kind", "requires_object")} | {"turns": len(tasks[t]["turns"])}
                  for t in task_ids],
        "scorecard": scorecard(product_ids, records),
        "efficiency": efficiency(product_ids, records),
        "grid": [{"task": x["task"], "product": x["product"], "n": x["n"], "setup": x["setup"]["id"],
                  "states": [u["state"] for u in x["turns"]],
                  "reasons": [u["reason_line"] for u in x["turns"]]} for x in records],
        # each setup (model and agent tool) apart: its own scorecard, cost, and who it couldn't reach
        "setups": setups_record(product_ids, records),
        "set_aside": [],
        # how many pictures each judge gave a verdict on: a judge that couldn't answer
        # (e.g. out of credits) shows here, and on each picture
        "judge_coverage": {m: sum(1 for r in records for t in r["turns"] for j in t["layout"]["judges"]
                                  if j["model"] == m and j["answered"]) for m in judge.JUDGES},
        "pictures": sum(1 for r in records for t in r["turns"] if t["layout"]["judges"]
                        and any(j["answered"] for j in t["layout"]["judges"])),
    }
    (OUT / "edition.json").write_text(json.dumps(edition, indent=1, ensure_ascii=False))
    print(f"{len(records)} runs, {len(task_ids)} tasks, {len(product_ids)} products → {OUT}")


OUT = None

if __name__ == "__main__":
    main()
