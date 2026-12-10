"""Check, before a batch starts, that every key it needs answers: the agents' (Anthropic,
OpenAI, Google Cloud through the gcloud login) and the judge's. A key that has run out of
credit or expired stops the batch at once, instead of losing its runs one by one.

    uv run -m harness.keys [MODEL ...]      (default: the three edition models and the judge)
"""

import json
import subprocess
import sys
import urllib.error
import urllib.request

from harness.claude import api_key, private_env


def _post(url, headers, body):
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, ""
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")[:300]
    except Exception as error:  # noqa: BLE001
        return None, repr(error)[:300]


def check_anthropic(name, model):
    """A one-token message: answers only if the key is valid and has credit."""
    return _post("https://api.anthropic.com/v1/messages", {"x-api-key": api_key(name), "anthropic-version": "2023-06-01"},
                 {"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": "ok"}]})


def check_openai(model):
    key = private_env().get("OPENAI_API_KEY_DIAGRAM_AGENT", "")
    return _post("https://api.openai.com/v1/responses", {"Authorization": f"Bearer {key}"},
                 {"model": model, "input": "ok", "max_output_tokens": 16})


def check_google(model):
    project = private_env().get("GOOGLE_CLOUD_PROJECT", "")
    token = subprocess.run(["gcloud", "auth", "application-default", "print-access-token"], capture_output=True, text=True)
    if token.returncode:
        return None, "no Google Cloud login: gcloud auth application-default login"
    return _post(f"https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/publishers/google/models/{model}:generateContent",
                 {"Authorization": f"Bearer {token.stdout.strip()}"},
                 {"contents": [{"role": "user", "parts": [{"text": "ok"}]}], "generationConfig": {"maxOutputTokens": 16}})


def check(models, judges=()):
    """Every key the models and judges need; raises SystemExit naming each one that fails."""
    problems = []
    for model in list(models) + [("judge", j) for j in judges]:
        who, m = model if isinstance(model, tuple) else ("agent", model)
        m = m.split("/", 1)[1] if m.startswith("pi/") else m
        for attempt in range(3):  # a slow answer once (Vertex AI timing out) isn't a dead key
            if m.startswith("claude"):
                status, why = check_anthropic("diagram-agent-judges" if who == "judge" else "diagram-agent", m)
            elif m.startswith("gpt"):
                status, why = check_openai(m)
            elif m.startswith("gemini"):
                status, why = check_google(m)
            else:
                status = 200
            if status is not None:
                break
        if status != 200:
            problems.append(f"{who} {m}: {status} {why}")
    if problems:
        raise SystemExit("Keys that don't answer:\n  " + "\n  ".join(problems))


if __name__ == "__main__":
    from harness import judge
    check(sys.argv[1:] or ["claude-opus-5-5", "gpt-6.2-sol", "gemini-4-neon"], judge.JUDGES)
    print("every key answers")
