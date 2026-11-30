"""Layout judges: pinned vision models answer the layout questions from the picture alone.

The judge sees the image and the prompt in diagram-agent/judges/layout.md, nothing
else: not the tool, not the task, not the checklist.

    uv run -m harness.judge <run dir>...
"""

import base64
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from harness.claude import api_key

PROMPT = Path(__file__).resolve().parent.parent / "diagram-agent" / "judges" / "layout.md"
JUDGES = ["claude-opus-5-5"]  # the panel grows to several vendors before the protocol freeze
QUESTIONS = ["connector_through_shape", "label_overlaps", "overlapping_shapes", "text_cut_off", "crossings"]


def ask_claude(model, png, prompt):
    body = {
        "model": model, "max_tokens": 1500,
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                         "data": base64.b64encode(png).decode()}},
            {"type": "text", "text": prompt}]}],
    }
    request = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
        headers={"x-api-key": api_key("diagram-agent-judges"), "anthropic-version": "2023-06-01",
                 "content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            reply = json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{model}: HTTP {error.code} {error.read().decode()[:300]}")
    text = "".join(b.get("text", "") for b in reply["content"])
    start, end = text.find("{"), text.rfind("}")
    return {"answers": json.loads(text[start:end + 1]), "raw": text, "usage": reply.get("usage"),
            "model": reply.get("model")}


def judge_run(run_dir):
    run_dir = Path(run_dir)
    png = (run_dir / "render.png").read_bytes()
    prompt = PROMPT.read_text()
    verdicts = {model: ask_claude(model, png, prompt) for model in JUDGES}
    (run_dir / "judges.json").write_text(json.dumps(verdicts, indent=1))
    return verdicts


if __name__ == "__main__":
    for run_dir in sys.argv[1:]:
        for model, verdict in judge_run(run_dir).items():
            print(run_dir, model, {q: verdict["answers"][q]["count"] for q in QUESTIONS})
