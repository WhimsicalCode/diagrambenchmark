"""Run a task on a product, read each result back, score it.

    uv run -m harness.run run --task spike-refund-edit --product drawio --runs 3
    uv run -m harness.run score <run dir>
    uv run -m harness.run report --task spike-refund-edit

A task is one conversation: its first turn asks for a diagram, later turns ask for
changes. After each turn the harness saves the diagram as it stood (turn-<n>/), so every
version is scored, rendered and judged. Raw runs are written to <data dir>/runs/,
outside the repository: they're published only after redaction.
"""

import argparse
import json
import os
import random
import time
import traceback
from pathlib import Path

from harness import readback, transcript
from harness.claude import run_session
from harness.graph import Diagram
from harness.score import score, stability

ROOT = Path(__file__).resolve().parent.parent
BENCHMARK_ID = "diagram-agent"
BENCHMARK = ROOT / BENCHMARK_ID
DATA_DIR = Path(os.environ.get("TDB_DATA_DIR", "~/.local/share/thediagrambenchmark")).expanduser()
DEFAULT_MODEL = "claude-sonnet-5-5"


def load_products():
    return json.loads((BENCHMARK / "products.json").read_text())


def task_path(task_id):
    """A fixed task from the repository, or a private one: <edition>/<id>, e.g. 2027-02/p1."""
    if "/" in task_id:
        from harness.private import private_dir
        edition, name = task_id.split("/", 1)
        published = BENCHMARK / "tasks" / edition / f"{name}.json"  # once the edition is published
        return published if published.exists() else private_dir(edition) / f"{name}.json"
    return BENCHMARK / "tasks" / f"{task_id}.json"


def prompts_fingerprint(task):
    """SHA-256 of the task's prompts: a run is scored only against the task it was given."""
    import hashlib
    return hashlib.sha256(json.dumps([t["prompt"] for t in task["turns"]]).encode()).hexdigest()


def load_task(task_id):
    task = json.loads(task_path(task_id).read_text())
    if "turns" not in task:  # a one-turn task
        task["turns"] = [{"prompt": task["prompt"], "checklist": task["checklist"]}]
    return task


def read_back(product_id, product, calls):
    if product["readback"] == "transcript":
        return readback.READERS[product_id](calls)
    from harness import readback_mcp
    return readback_mcp.READERS[product_id](product_id, product, calls)


def snapshot(out_dir, product_id, product, n):
    """The diagram as it stands at the end of turn n: read back and drawn."""
    from harness.render import render_snapshot
    meta_file = out_dir / "meta.json"
    if meta_file.exists() and any(c.get("ok") for c in (json.loads(meta_file.read_text()).get("cleanup") or [])
                                  if isinstance(c, dict)):
        # what the run made has been deleted: reading it live now would overwrite the turn's
        # read-back with "not found" (reread replays what was recorded instead)
        raise SystemExit(f"{out_dir}: cleaned up already; use harness.run reread, which replays the recording")
    calls = transcript.tool_calls(transcript.up_to_turn(transcript.load(out_dir / "transcript.jsonl"), n),
                                  saved_dir=out_dir / "tool-results")
    turn_dir = out_dir / f"turn-{n}"
    turn_dir.mkdir(parents=True, exist_ok=True)
    from harness import readback_mcp
    readback_mcp.RECORDING = []
    try:
        diagram = read_back(product_id, product, calls)
    except Exception as error:  # the run goes on; the turn is scored as not read back
        diagram = Diagram(product=product_id, notes=[f"read-back failed: {error!r}"])
    finally:
        if readback_mcp.RECORDING:
            (turn_dir / "readback-raw.json").write_text(json.dumps(readback_mcp.RECORDING, indent=1))
        readback_mcp.RECORDING = None
    (turn_dir / "diagram.json").write_text(json.dumps(diagram.to_dict(), indent=1))
    for stale in ("render.png", "render.json", "render-error.txt", "judges.json"):  # from an earlier attempt
        (turn_dir / stale).unlink(missing_ok=True)
    try:
        render_snapshot(product_id, product, calls, turn_dir)
    except (Exception, SystemExit) as error:  # a diagram that can't be drawn is scored without a picture
        (turn_dir / "render-error.txt").write_text(repr(error))


def agent_for(model):
    """The agent tool for a model: "pi/<model>" runs in pi (the same harness for every model);
    a bare model in its vendor's own tool: Claude Code, Codex CLI or Gemini CLI."""
    if model.startswith("pi/"):
        return "pi"
    return "gemini" if model.startswith("gemini") else "codex" if model.startswith("gpt") else "claude"


def session_runner(model):
    if agent_for(model) == "pi":
        from harness import agent_pi
        return lambda *a, **k: agent_pi.run_session(*a[:4], model[3:], *a[5:], **k)
    if agent_for(model) == "gemini":
        from harness import agent_gemini
        return agent_gemini.run_session
    if agent_for(model) == "codex":
        from harness import agent_codex
        return agent_codex.run_session
    return run_session


def completed(task_id, product_id, edition=None, model=None):
    """Runs of a task on a product that finished and were scored (of this edition, if given:
    runs from test rounds don't count towards it; runs set aside are in discarded/)."""
    folder = DATA_DIR / "runs" / task_id / product_id
    if not folder.exists():
        return 0
    done = [d for d in folder.glob("*/score.json")]
    meta = lambda d: json.loads((d.parent / "meta.json").read_text()) if (d.parent / "meta.json").exists() else {}
    if edition:
        done = [d for d in done if meta(d).get("edition") == edition]
    if model:
        done = [d for d in done if meta(d).get("run_as", meta(d).get("model")) == model]
    return len(done)


def provenance():
    """What ran: the harness's commit (and whether the tree had uncommitted changes), the
    judges and their prompt's fingerprint, the products file's fingerprint."""
    import hashlib
    import subprocess
    from harness import judge

    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.rstrip("\n")
    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    return {"harness_commit": git("rev-parse", "HEAD"),
            "harness_uncommitted": [l[3:] for l in git("status", "--porcelain", "--", "harness", "diagram-agent").splitlines()],
            "judges": judge.JUDGES, "judge_prompt_sha256": sha(judge.PROMPT),
            "products_sha256": sha(BENCHMARK / "products.json")}


def edition_dir(edition):
    """The edition's own records (batches, servers, runs set aside), next to the runs."""
    return DATA_DIR / "editions" / edition


def set_aside(run_dir, why, kind):
    """A run lost to the test or a connection, not to the product (rule: redone within the
    run window): moved to discarded/, with why, and logged in its edition's records."""
    import shutil
    run_dir = Path(run_dir).resolve()
    rel = run_dir.relative_to((DATA_DIR / "runs").resolve())
    meta = json.loads((run_dir / "meta.json").read_text()) if (run_dir / "meta.json").exists() else {}
    record = {"run": str(rel), "why": why, "kind": kind, "set_aside_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "edition": meta.get("edition"), "flags": meta.get("harness_flags", [])}
    target = DATA_DIR / "discarded" / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(run_dir), target)
    (target / "set-aside.json").write_text(json.dumps(record, indent=1))
    if meta.get("edition"):
        log = edition_dir(meta["edition"]) / "set-aside.json"
        log.parent.mkdir(parents=True, exist_ok=True)
        entries = json.loads(log.read_text()) if log.exists() else []
        log.write_text(json.dumps(entries + [record], indent=1))
    return target


def harness_flags(out_dir):
    """Signs, in the transcript, that a run may have been lost to the test or a connection
    rather than to the product: for a person to check, never acted on by themselves."""
    import re
    text = (out_dir / "transcript.jsonl").read_text() if (out_dir / "transcript.jsonl").exists() else ""
    checks = [("server failed to connect at session start", r'"status": ?"failed"'),

              ("connection timed out", r"CONNECT_TIMEOUT"),
              ("agent's API errors", r'"subtype": ?"error_during_execution"|overloaded_error|"api_error_status": ?(?!null)\S')]
    flags = [name for name, pattern in checks if re.search(pattern, text)]
    # a sign-in problem shows in a failed tool call's result, not in what the agent drew or wrote
    # (an OAuth diagram's own text says "401 invalid_token")
    from harness import transcript as tr
    # an error message may repeat the call's input (the diagram, with its own "401"): only what comes before it
    events = [json.loads(l) for l in text.splitlines() if l.strip()]
    calls = tr.tool_calls(events)
    # Gemini CLI repeats the call's arguments before the server's reply ("... with response: ..."):
    # keep the reply too
    failed = [re.split(r'"args"\s*:|"arguments"\s*:|<svg', c["result"] or "")[0] + " " +
              (re.split(r"with response:", c["result"] or "", maxsplit=1) + [""])[1][:2000]
              for c in calls if c["is_error"]]
    if any(re.search(r"rejected the Authorization header|re-authori[sz]e|invalid_token|\b401\b|unauthori[sz]ed", f, re.I)
           for f in failed):
        flags.append("sign-in rejected")
    # the product's tools missing from a turn: Codex reports every server as "unknown", and
    # Gemini CLI can lose a server when a session resumes ("Tool ... not found")
    product = (json.loads((out_dir / "meta.json").read_text()).get("product") or "") if (out_dir / "meta.json").exists() else ""
    if product:
        for n in range(1, len(tr.turns(events)) + 1):
            mine = [c for c in tr.tool_calls(tr.up_to_turn(events, n)) if product in c["name"].lower()]
            before = [c for c in tr.tool_calls(tr.up_to_turn(events, n - 1)) if product in c["name"].lower()] if n > 1 else []
            if len(mine) == len(before):
                flags.append(f"turn-{n}: no call to {product}'s tools")
    if any(re.search(r"not found\. Did you mean", f) for f in failed):
        flags.append("a tool vanished mid-session")
    for turn in sorted(out_dir.glob("turn-*")):
        notes = (json.loads((turn / "diagram.json").read_text()) if (turn / "diagram.json").exists() else {}).get("notes", [])
        if any(n.startswith("read-back failed") for n in notes):
            flags.append(f"{turn.name}: read-back failed")
    return flags


def stay_awake():
    """Keep the computer awake while this batch runs (macOS caffeinate, ended with this
    process): a Mac that sleeps mid-run loses its network, the agent's API calls fail and
    retry for many minutes, and the session clock stops (2026-12-03: a run lost to sleep)."""
    import shutil
    import subprocess
    if shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-i", "-s", "-w", str(os.getpid())],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run(task_ids, product_ids, runs, models, judge=True, top_up=False, edition=None):
    from harness import keys, servers
    from harness import judge as judging
    keys.check(models if not isinstance(models, str) else [models], judging.JUDGES if judge else ())
    stay_awake()
    products = load_products()
    tasks = {task_id: load_task(task_id) for task_id in task_ids}
    models = [models] if isinstance(models, str) else models
    order = [(task_id, product_id, n, model) for model in models for task_id in task_ids for product_id in product_ids
             for n in range((completed(task_id, product_id, edition, model) if top_up else 0) + 1, runs + 1)]
    random.shuffle(order)  # randomized run order across tasks and products (rule 7)
    (DATA_DIR / "runs").mkdir(parents=True, exist_ok=True)
    # the batch file, claimed atomically: two batches started in the same second (parallel
    # batches, one per product) used to write the same file, and one batch's runs went unlisted
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    for k in range(100):
        batch = stamp if k == 0 else f"{stamp}-{k}"
        try:
            fd = os.open(DATA_DIR / "runs" / f"order-{batch}.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            break
        except FileExistsError:
            continue
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(order, indent=1))
    # what each product's server offers the agent, as the batch starts (and again as it ends)
    server_dir = DATA_DIR / "runs" / "servers" / batch
    used = sorted({o[1] for o in order})
    profiles = servers.save_all(used, products, server_dir, "start")
    context = {"edition": edition, "batch": f"order-{batch}.json", **provenance()}
    if edition:
        log = edition_dir(edition) / "batches.json"
        log.parent.mkdir(parents=True, exist_ok=True)
        entries = json.loads(log.read_text()) if log.exists() else []
        log.write_text(json.dumps(entries + [{"batch": context["batch"], "started_at": batch, "tasks": task_ids,
                                              "products": product_ids, "runs": runs, "harness_commit": context["harness_commit"],
                                              "servers": f"runs/servers/{batch}/"}], indent=1))
    for i, (task_id, product_id, n, model) in enumerate(order, start=1):
        task = tasks[task_id]
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        out_dir = DATA_DIR / "runs" / task_id / product_id / f"{stamp}-{model.replace('/', '_')}-{n}"
        print(f"[{i}/{len(order)}] {task_id} · {product_id} · {model} run {n}: {out_dir}", flush=True)
        try:
            run_one(task_id, task, product_id, products[product_id], model, out_dir, judge,
                    {**context, "server_profile": f"servers/{batch}/{profiles[product_id]}"})
        except Exception as error:  # one broken run doesn't stop the batch
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "harness-error.txt").write_text(traceback.format_exc())
            print(f"  harness error, see {out_dir / 'harness-error.txt'}: {error!r}", flush=True)
    servers.save_all(used, products, server_dir, "end")


def naming_the_product(prompt, product):
    """The first message names the product, as people do when they ask ("Use Excalidraw."):
    with tool search, an agent that isn't told may answer in text without opening the
    product. It also says to go ahead without asking: runs are unattended, nobody answers a
    question, and an agent that stops to ask ("creating a new board is permanent, may I?",
    Miro, 2026-12-03, 2 runs of 2) draws nothing. A person asking for a diagram expects it
    made. The same sentences for every product, at the end of the instruction paragraph,
    before the source text."""
    sentence = f"Use {product['name']}. Create whatever you need without asking."
    head, sep, rest = prompt.partition("\n\n")
    return f"{head.rstrip()} {sentence}{sep}{rest}", sentence


def run_one(task_id, task, product_id, product, model, out_dir, judge, context=None):
    if product_id == "tldraw":  # its boards must be open in a browser tab: a signed-in tab holds them
        from harness import tldraw as tl
        with tl.Tab() as tab:
            tl.CURRENT = tab
            try:
                return _run_one(task_id, task, product_id, product, model, out_dir, judge, on_event=tab.watch,
                                context=context)
            finally:
                tl.CURRENT = None
    return _run_one(task_id, task, product_id, product, model, out_dir, judge, context=context)


def _run_one(task_id, task, product_id, product, model, out_dir, judge, on_event=None, context=None):
    prompts = [t["prompt"] for t in task["turns"]]
    prompts[0], sentence = naming_the_product(prompts[0], product)
    meta = session_runner(model)(BENCHMARK_ID, product_id, product, prompts, model, out_dir, on_event=on_event,
                                 after_turn=lambda turn: snapshot(out_dir, product_id, product, turn))
    meta["task"] = task_id
    meta["product_sentence"] = sentence
    meta["prompts_sha256"] = prompts_fingerprint(task)
    meta["run_as"] = model  # "pi/<model>" or the bare model (its vendor's tool)
    meta.update(context or {"edition": None, **provenance()})
    meta["harness_flags"] = harness_flags(out_dir)
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1))
    try:
        result = score_run(out_dir)  # scored first: a judge problem can't stop the score
        if judge:
            from harness.judge import judge_run
            for turn_dir in sorted(out_dir.glob("turn-*")):
                if (turn_dir / "render.png").exists():
                    judge_run(turn_dir)
    finally:
        cleanup(out_dir, product_id, product)  # even when scoring fails: free plans cap files
    for t in result["turns"]:
        moved = t.get("stability", {}).get("steps_moved")
        print(f"  turn {t['turn']}: passed={t['passed']} steps={t['steps_found']} "
              f"calls={t['session']['tool_calls']} time={t['session']['duration_ms'] / 1000:.1f}s"
              + (f" moved={moved}" if moved is not None else ""), flush=True)


def cleanup(out_dir, product_id, product):
    """Delete what the run created in the product (see harness.cleanup)."""
    from harness.cleanup import clean_run
    clean_run(out_dir, product_id, product)


def reread(out_dir):
    """Read every turn again with the current readers: products read from the transcript
    from the transcript, products read from their server from the replies recorded then."""
    from harness import readback_mcp
    out_dir = Path(out_dir)
    meta = json.loads((out_dir / "meta.json").read_text())
    product_id, product = meta["product"], load_products()[meta["product"]]
    events = transcript.load(out_dir / "transcript.jsonl")
    for turn_dir in sorted(out_dir.glob("turn-*")):
        n = int(turn_dir.name.split("-")[1])
        calls = transcript.tool_calls(transcript.up_to_turn(events, n), saved_dir=out_dir / "tool-results")
        raw = turn_dir / "readback-raw.json"
        if product["readback"] != "transcript":
            if not raw.exists():
                print(f"{turn_dir}: no recorded replies, kept as it was")
                continue
            readback_mcp.REPLAY = {readback_mcp._key(r["tool"], r["arguments"]): (r["text"], r["is_error"])
                                   for r in json.loads(raw.read_text())}
        try:
            diagram = read_back(product_id, product, calls)
        except Exception as error:
            diagram = Diagram(product=product_id, notes=[f"read-back failed: {error!r}"])
        finally:
            readback_mcp.REPLAY = None
        (turn_dir / "diagram.json").write_text(json.dumps(diagram.to_dict(), indent=1))
    return score_run(out_dir)


def score_run(out_dir):
    out_dir = Path(out_dir)
    meta = json.loads((out_dir / "meta.json").read_text())
    from harness import keyfixes
    task = keyfixes.apply(meta["task"], load_task(meta["task"]), meta.get("edition"))  # dated fixes after the freeze
    if meta.get("prompts_sha256") and meta["prompts_sha256"] != prompts_fingerprint(task):
        raise SystemExit(f"{out_dir}: the task's prompts changed since this run; its checklist no longer applies")
    events = transcript.load(out_dir / "transcript.jsonl")
    turns, results, previous, cost = transcript.turns(events), [], None, 0.0
    for n, turn in enumerate(task["turns"], start=1):
        turn_dir = out_dir / f"turn-{n}"
        if n > len(turns) or not (turn_dir / "diagram.json").exists():
            ck = turn["checklist"]
            wanted = ck.get("nodes") or ck.get("participants") or ck.get("tables") or ck.get("notes") or ck.get("events") or []
            results.append({"turn": n, "passed": False, "steps_found": "0/" + str(len(wanted)),
                            "notes": ["the conversation ended before this turn"], "session": {"tool_calls": 0,
                                                                                          "duration_ms": 0}})
            continue
        data = json.loads((turn_dir / "diagram.json").read_text())
        diagram = Diagram.from_dict(data)
        if "object_types" not in data:  # saved before object types were recorded
            from harness.graph import legacy_object_types
            diagram.object_types = legacy_object_types(meta["product"], data)
        result = score(diagram, turn["checklist"])  # an unreadable diagram scores as a failure, with its notes
        result["turn"] = n
        result["session"] = transcript.summary(turns[n - 1], previous_cost=cost)
        cost = result["session"]["cumulative_cost_usd"] or cost
        result["readback"] = {"source": diagram.source, "notes": diagram.notes}
        if previous and previous[1].get("mapping") and result.get("mapping"):
            result["stability"] = stability(previous[0], diagram, previous[1]["mapping"], result["mapping"])
        (turn_dir / "score.json").write_text(json.dumps(result, indent=1))
        results.append(result)
        previous = (diagram, result)
    summary = {"task": meta["task"], "product": meta["product"], "passed": all(r["passed"] for r in results),
               "turns": results}
    (out_dir / "score.json").write_text(json.dumps(summary, indent=1))
    return summary


def report(task_id):
    rows = {}
    for score_file in sorted((DATA_DIR / "runs" / task_id).glob("*/*/score.json")):
        result = json.loads(score_file.read_text())
        rows.setdefault(result["product"], []).append(result)
    print("| Product | Turn | Runs | Passed | Tool calls | Time (s) | Steps moved |")
    print("|---|---|---|---|---|---|---|")
    for product_id, results in sorted(rows.items()):
        for n in range(len(results[0]["turns"])):
            turn = [r["turns"][n] for r in results if len(r["turns"]) > n]
            print(f"| {product_id} | {n + 1} | {len(turn)} | {sum(t['passed'] for t in turn)} "
                  f"| {', '.join(str(t['session']['tool_calls']) for t in turn)} "
                  f"| {', '.join(format(t['session']['duration_ms'] / 1000, '.1f') for t in turn)} "
                  f"| {', '.join(str(t.get('stability', {}).get('steps_moved', '-')) for t in turn)} |")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run")
    p.add_argument("--task", required=True, action="append", help="repeat for several tasks")
    p.add_argument("--product", required=True, action="append")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--model", action="append", help="repeat for several; each runs in its vendor's own tool "
                                                    "(claude-*: Claude Code, gpt-*: Codex CLI, gemini-*: Gemini CLI), "
                                                    "or in pi with a pi/ prefix (pi/claude-opus-5-5)")
    p.add_argument("--no-judge", action="store_true")
    p.add_argument("--top-up", action="store_true", help="only the runs missing to reach --runs per task and product")
    p.add_argument("--edition", help="the edition these runs belong to, e.g. 2026-12 (--top-up counts only its runs)")
    p = sub.add_parser("score")
    p.add_argument("run_dir")
    p = sub.add_parser("reread", help="read every turn again with the current readers, then score")
    p.add_argument("run_dir", nargs="+")
    p = sub.add_parser("set-aside", help="a run lost to the test or a connection: move it to discarded/, logged")
    p.add_argument("run_dir")
    p.add_argument("--why", required=True)
    p.add_argument("--kind", required=True, choices=["connection", "sign-in", "harness", "product-service"])
    p = sub.add_parser("report")
    p.add_argument("--task", required=True)
    args = parser.parse_args()
    if args.command == "run":
        run(args.task, args.product, args.runs, args.model or [DEFAULT_MODEL], judge=not args.no_judge, top_up=args.top_up,
            edition=args.edition)
    elif args.command == "set-aside":
        print("set aside:", set_aside(args.run_dir, args.why, args.kind))
    elif args.command == "score":
        print(json.dumps(score_run(args.run_dir), indent=1))
    elif args.command == "reread":
        for run_dir in args.run_dir:
            result = reread(run_dir)
            print(run_dir, " | ".join(f"turn {t['turn']}: {'passed' if t['passed'] else 'failed'} {t['steps_found']}"
                                      for t in result["turns"]))
    else:
        report(args.task)


if __name__ == "__main__":
    main()
