"""Layout judges: pinned vision models answer the layout questions from the picture alone.

The judge sees the image and the prompt in diagram-agent/judges/layout.md, nothing
else: not the product, not the task, not the checklist.

    uv run -m harness.judge <run dir>...
"""

import base64
import io
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from harness.claude import api_key

PROMPT = Path(__file__).resolve().parent.parent / "diagram-agent" / "judges" / "layout.md"
JUDGES = ["claude-opus-5-5"]  # the panel grows to several vendors before the protocol freeze
# List prices per million tokens (input, output), from platform.claude.com/docs/en/about-claude/pricing,
# read 2026-12-02: a verdict's cost is computed from its token counts.
PRICES = {"claude-opus-5-5": (4.0, 20.0)}
QUESTIONS = ["connector_through_shape", "label_overlaps", "overlapping_shapes", "text_cut_off", "crossings"]


# The judge's answer follows this schema (structured outputs, output_config.format), so it
# always parses.
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {q: {"type": "object",
                       "properties": {"count": {"type": "integer"}, "where": {"type": "string"}},
                       "required": ["count", "where"], "additionalProperties": False} for q in QUESTIONS},
    "required": QUESTIONS,
    "additionalProperties": False,
}


MAX_SIDE = 8000  # the API's largest image side, in pixels


def fit(png):
    """The picture scaled down to the API's largest side, if it's bigger (a 57-decision
    flowchart drawn by Mermaid is over 13,000 px tall). Returns the PNG and the scale."""
    from PIL import Image
    image = Image.open(io.BytesIO(png))
    scale = min(1.0, MAX_SIDE / max(image.size))
    if scale == 1.0:
        return png, 1.0
    image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue(), scale


def ask_claude(model, png, prompt, attempts=2):
    png, scale = fit(png)
    body = {
        "model": model, "max_tokens": 4000,
        "output_config": {"format": {"type": "json_schema", "schema": ANSWER_SCHEMA}},
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                         "data": base64.b64encode(png).decode()}},
            {"type": "text", "text": prompt}]}],
    }
    for attempt in range(1, attempts + 1):
        request = urllib.request.Request(
            "https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
            headers={"x-api-key": api_key("diagram-agent-judges"), "anthropic-version": "2023-06-01",
                     "content-type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                reply = json.loads(response.read())
        except urllib.error.HTTPError as error:
            raise SystemExit(f"{model}: HTTP {error.code} {error.read().decode()[:300]}")
        text = "".join(b.get("text", "") for b in reply["content"] if b.get("type") == "text")
        try:
            answer = json.loads(text)
        except ValueError:
            continue  # e.g. cut short by max_tokens: ask again
        usage = reply.get("usage") or {}
        price_in, price_out = PRICES.get(model, (0, 0))
        cost = (usage.get("input_tokens", 0) * price_in + usage.get("output_tokens", 0) * price_out) / 1e6
        return {"answers": answer, "usage": usage, "model": reply.get("model"), "cost_usd": round(cost, 5),
                "attempts": attempt, "stop_reason": reply.get("stop_reason"),
                **({"picture_scaled": round(scale, 3)} if scale < 1 else {})}
    return {"answers": None, "error": f"no complete answer after {attempts} attempts", "model": model}


def judge_run(run_dir):
    run_dir = Path(run_dir)
    png = (run_dir / "render.png").read_bytes()
    prompt = PROMPT.read_text()
    verdicts = {model: ask_claude(model, png, prompt) for model in JUDGES}
    (run_dir / "judges.json").write_text(json.dumps(verdicts, indent=1))
    return verdicts


if __name__ == "__main__":
    for run_dir in sys.argv[1:]:
        if not (Path(run_dir) / "render.png").exists():
            print(run_dir, "no picture to judge")
            continue
        for model, verdict in judge_run(run_dir).items():
            print(run_dir, model, {q: verdict["answers"][q]["count"] for q in QUESTIONS} if verdict["answers"]
                  else verdict["error"])
