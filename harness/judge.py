"""Layout judges: a panel of pinned vision models, one per vendor, answers the layout
questions from the picture alone.

Each judge sees the image and the prompt in diagram-agent/judges/layout.md, nothing else:
not the product, not the task, not the checklist. Each answers in the same schema: per
question, a count, a sentence saying where, and a box around each flaw (fractions of the
image, so the boxes can be drawn on the picture at any size).

The panel's verdict on a picture (panel()): it has a defect when more than half of the
judges that answered see at least one (a line through a box, a label over text, boxes that
overlap, cut-off text); crossings are counted apart, as the median of the judges' counts.

    uv run -m harness.judge <turn dir>...
"""

import base64
import io
import json
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from harness.claude import api_key, private_env

PROMPT = Path(__file__).resolve().parent.parent / "diagram-agent" / "judges" / "layout.md"
# One judge per vendor: of each vendor's top two models (all five got the planted-flaw set
# right), the one that agreed most with exact geometry on 40 real pictures, kept apart from
# the 80 that give the published agreement (2026-12-07, harness.calibrate).
# 2026-12-09 (protocol change, David and Kaspars): one judge, Claude Opus 5.5, as in Whimsical's
# MCP evals. Calibrated with the others on 2026-12-08: 70/70 planted, 365/400 on 80 real pictures.
JUDGES = ["claude-opus-5-5"]
PANEL_CANDIDATES = ["claude-opus-5-5", "gpt-6.2-astra", "gemini-4-hydrogen"]  # calibrated, not used
# List prices per million tokens (input, output), read 2026-12-07 from
# platform.claude.com/docs/en/about-claude/pricing, developers.openai.com/api/docs/pricing
# and cloud.google.com/vertex-ai/generative-ai/pricing (global endpoint). Reasoning tokens
# are billed as output.
PRICES = {"claude-opus-5-5": (4.0, 20.0), "gpt-6.2-astra": (8.0, 40.0), "gpt-6.2-sol": (2.0, 10.0),
          "gemini-4-neon": (3.0, 15.0), "gemini-4-hydrogen": (1.5, 7.5)}
QUESTIONS = ["connector_through_shape", "label_overlaps", "overlapping_shapes", "text_cut_off", "crossings"]
DEFECTS = QUESTIONS[:4]

# Every judge answers in this schema (structured outputs), so every answer parses.
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {q: {"type": "object",
                       "properties": {"count": {"type": "integer"}, "where": {"type": "string"},
                                      "places": {"type": "array", "items": {
                                          "type": "object",
                                          "properties": {"box": {"type": "array", "items": {"type": "number"}}},
                                          "required": ["box"], "additionalProperties": False}}},
                       "required": ["count", "where", "places"], "additionalProperties": False} for q in QUESTIONS},
    "required": QUESTIONS,
    "additionalProperties": False,
}

MAX_SIDE = 8000  # the largest image side the APIs take, in pixels
MAX_BYTES = 15_000_000  # Gemini's inline images: under its 20 MB request limit


def fit(png):
    """The picture scaled down to the APIs' largest side and size, if it's bigger (a
    57-decision flowchart drawn by Mermaid is over 13,000 px tall). Returns the PNG and the
    scale."""
    from PIL import Image
    image = Image.open(io.BytesIO(png))
    scale = min(1.0, MAX_SIDE / max(image.size))
    while True:
        if scale == 1.0 and len(png) <= MAX_BYTES:
            return png, 1.0
        resized = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)
        buffer = io.BytesIO()
        resized.save(buffer, "PNG", optimize=True)
        if len(buffer.getvalue()) <= MAX_BYTES:
            return buffer.getvalue(), scale
        scale *= 0.8


def _post(url, body, headers, timeout=600):
    request = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json", **headers})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504, 529) or attempt == 3:
                raise SystemExit(f"HTTP {error.code} {error.read().decode()[:300]}")
            time.sleep(10 * 2 ** attempt)
        except (urllib.error.URLError, ConnectionError, TimeoutError) as error:  # a dropped connection
            if attempt == 3:
                raise SystemExit(f"network: {error!r}")
            time.sleep(10 * 2 ** attempt)


def _claude(model, b64, prompt):
    reply = _post("https://api.anthropic.com/v1/messages", {
        "model": model, "max_tokens": 8000,
        "output_config": {"format": {"type": "json_schema", "schema": ANSWER_SCHEMA}},
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
            {"type": "text", "text": prompt}]}]},
        {"x-api-key": api_key("diagram-agent-judges"), "anthropic-version": "2023-06-01"})
    text = "".join(b.get("text", "") for b in reply["content"] if b.get("type") == "text")
    usage = reply.get("usage") or {}
    return text, usage.get("input_tokens", 0), usage.get("output_tokens", 0), reply.get("model"), reply.get("stop_reason")


def _openai(model, b64, prompt):
    reply = _post("https://api.openai.com/v1/responses", {
        "model": model,
        "input": [{"role": "user", "content": [{"type": "input_image", "image_url": "data:image/png;base64," + b64},
                                               {"type": "input_text", "text": prompt}]}],
        "text": {"format": {"type": "json_schema", "name": "layout", "schema": ANSWER_SCHEMA, "strict": True}}},
        {"Authorization": "Bearer " + private_env()["OPENAI_API_KEY"]})
    text = "".join(c.get("text", "") for o in reply.get("output", []) if o.get("type") == "message"
                   for c in o.get("content", []) if c.get("type") == "output_text")
    usage = reply.get("usage") or {}
    return text, usage.get("input_tokens", 0), usage.get("output_tokens", 0), reply.get("model"), reply.get("status")


def _gemini(model, b64, prompt, thinking=None):
    project = private_env()["GOOGLE_CLOUD_PROJECT"]
    token = subprocess.run(["gcloud", "auth", "application-default", "print-access-token"],
                           capture_output=True, text=True, check=True).stdout.strip()
    reply = _post(f"https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/publishers/google/"
                  f"models/{model}:generateContent", {
                      "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/png", "data": b64}},
                                                              {"text": prompt}]}],
                      "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 32768,
                                           "responseJsonSchema": ANSWER_SCHEMA,
                                           **({"thinkingConfig": {"thinkingLevel": thinking}} if thinking else {})}},
                  {"Authorization": "Bearer " + token, "x-goog-user-project": project})
    candidate = (reply.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in candidate.get("content", {}).get("parts", []) if not p.get("thought"))
    usage = reply.get("usageMetadata") or {}
    output = usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0)
    return text, usage.get("promptTokenCount", 0), output, reply.get("modelVersion"), candidate.get("finishReason")


def ask(model, png, prompt, attempts=2):
    """One judge's verdict on a picture: its answers, what it cost, and its model's own name."""
    png, scale = fit(png)
    b64 = base64.b64encode(png).decode()
    call = _claude if model.startswith("claude") else _openai if model.startswith("gpt") else _gemini
    started = time.time()
    thinking = None
    for attempt in range(1, attempts + 1):
        try:
            text, tokens_in, tokens_out, served, stop = (call(model, b64, prompt, thinking) if thinking
                                                         else call(model, b64, prompt))
        except (SystemExit, Exception) as error:  # one judge failing loses only its own verdict
            return {"answers": None, "error": str(error)[:500], "model": model}
        try:
            answer = json.loads(text)
        except ValueError:
            if call is _gemini and stop == "MAX_TOKENS":
                thinking = "MEDIUM"  # it spent everything thinking (a huge flowchart): less, once
            continue  # e.g. cut short: ask again
        price_in, price_out = PRICES.get(model, (0, 0))
        import hashlib
        return {"answers": answer, "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "usage": {"input_tokens": tokens_in, "output_tokens": tokens_out},
                "model": served or model, "cost_usd": round((tokens_in * price_in + tokens_out * price_out) / 1e6, 5),
                "attempts": attempt, "stop_reason": stop, "seconds": round(time.time() - started, 1),
                **({"thinking_level": thinking} if thinking else {}),
                **({"picture_scaled": round(scale, 3)} if scale < 1 else {})}
    return {"answers": None, "error": f"no complete answer after {attempts} attempts", "model": model}


def unusable(png):
    """Why a picture can't be judged, or None: a blank picture (a page that didn't draw the
    board, 10 Miro pictures in edition 2026-12) would otherwise be judged clean. Blank: no
    pixel darker than light grey once a thin frame at the edges is left out."""
    import io
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    image = Image.open(io.BytesIO(png)).convert("L")
    inner = image.crop((8, 8, max(image.width - 8, 9), max(image.height - 8, 9)))
    if inner.getextrema()[0] > 200:
        return "blank picture: nothing drawn"
    return None


def judge_run(turn_dir, judges=None):
    """Every judge's verdict on a turn's picture, side by side, saved as judges.json. A picture
    that can't be judged (blank) gets no verdict, so it isn't counted as clean."""
    turn_dir = Path(turn_dir)
    png = (turn_dir / "render.png").read_bytes()
    prompt = PROMPT.read_text()
    judges = judges or JUDGES
    problem = unusable(png)
    if problem:
        verdicts = {m: {"answers": None, "error": f"not judged: {problem}", "model": m} for m in judges}
        (turn_dir / "judges.json").write_text(json.dumps(verdicts, indent=1))
        return verdicts
    with ThreadPoolExecutor(len(judges)) as pool:
        verdicts = dict(zip(judges, pool.map(lambda m: ask(m, png, prompt), judges)))
    (turn_dir / "judges.json").write_text(json.dumps(verdicts, indent=1))
    return verdicts


def panel(verdicts, judges=None):
    """The panel's verdict from judges.json: whether the picture has a defect (more than half
    of the judges that answered see one), each judge's defect count, the median crossings,
    and the cost. None when no judge answered."""
    answered = {m: v for m, v in (verdicts or {}).items() if v.get("answers") and (judges is None or m in judges)}
    cost = sum(v.get("cost_usd") or 0 for m, v in (verdicts or {}).items() if judges is None or m in judges)
    if not answered:
        return None, cost
    counts = {m: sum(v["answers"][q]["count"] for q in DEFECTS if q in v["answers"]) for m, v in answered.items()}
    return {"defect": sum(c > 0 for c in counts.values()) * 2 > len(counts), "counts": counts,
            "judges": len(answered),
            "crossings": statistics.median(v["answers"].get("crossings", {}).get("count", 0) for v in answered.values())}, cost


if __name__ == "__main__":
    for turn_dir in sys.argv[1:]:
        if not (Path(turn_dir) / "render.png").exists():
            print(turn_dir, "no picture to judge")
            continue
        for model, verdict in judge_run(turn_dir).items():
            print(turn_dir, model, {q: verdict["answers"][q]["count"] for q in QUESTIONS} if verdict["answers"]
                  else verdict["error"])
