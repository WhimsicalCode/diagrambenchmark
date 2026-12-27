#!/usr/bin/env bash
# Run from the repository root in a Linux x86-64 orb, after project secrets load.
# No sign-ins, model calls or benchmark runs. Never run during shared snapshot setup.
set -euo pipefail
umask 077
uv sync --locked

if ! command -v gcloud >/dev/null; then
    mkdir -p "$HOME/.local/bin" "$HOME/.local/share"
    archive="$HOME/.local/share/google-cloud-cli-596.0.2.tar.gz"
    curl --compressed -fsSL https://dl.google.com/dl/cloudsdk/channels/rapid/downloads/google-cloud-cli-596.0.2-linux-x86_64.tar.gz -o "$archive"
    echo "afa23b16c3c9fafd20eaab4b538d945584d8d5696adcd4a4183f0cc878ca974b  $archive" | sha256sum -c -
    tar -xzf "$archive" -C "$HOME/.local/share"
    rm "$archive"
    ln -sfn "$HOME/.local/share/google-cloud-sdk/bin/gcloud" "$HOME/.local/bin/gcloud"
fi
gcloud version

uv run --no-sync python - <<'PY'
import os
import subprocess
from harness import agent_codex, agent_gemini, claude, login, run, setups

for binary in (claude.claude_binary, agent_codex.binary, agent_gemini.binary):
    subprocess.run([binary(), '--version'], check=True)
setups.fetch(run.load_products()['whimsical']['setups']['claude-code'])

private = claude.PRIVATE_DIR
private.mkdir(parents=True, exist_ok=True)
private.chmod(0o700)
if os.environ.get('TDB_WHIMSICAL_CHANNEL_ID'):
    login.set_env('TDB_WHIMSICAL_CHANNEL_ID', os.environ['TDB_WHIMSICAL_CHANNEL_ID'])
for name in ('OPENAI_API_KEY_DIAGRAM_AGENT', 'GOOGLE_CLOUD_PROJECT'):
    if os.environ.get(name):
        login.set_env(name, os.environ[name])
    elif not claude.private_env().get(name):
        print('Missing:', name)
for name in ('diagram-agent', 'diagram-agent-judges'):
    try:
        claude.api_key(name)
    except SystemExit as error:
        print(error)
for path in ('tokens/whimsical.json', 'redact.json'):
    if not (private / path).is_file():
        print('Missing:', private / path)
PY
