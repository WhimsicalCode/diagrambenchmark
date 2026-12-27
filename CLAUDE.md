# The Diagram Benchmark

Whimsical tests how well AI agents draw and edit diagrams through MCP and publishes
the results at [diagrambenchmark.com](https://diagrambenchmark.com).

**Words:** the diagramming and whiteboard apps under test are **products** (code,
options, data and docs: `product`, `--product`, `products.json`). **Tool** means only an
MCP tool or the agent's tool calls.

## Start here

Read the [README](README.md) for the repository layout, published results and test commands.
Follow [Running a Diagram Agent edition](docs/diagram-agent/running-an-edition.md)
when running an edition or changing the harness. Keep it current when the harness changes.
For local builds and releases, see [Deploy the site](docs/diagram-agent/deploying-the-site.md).
Every push to `main` deploys to production.

## What gets committed

Treat the entire Git history as public. Before every commit, check what's staged.

- Never commit internal notes, raw runs, secrets (API keys, tokens, cookies) or anything
  that identifies test accounts (emails, workspace names, board URLs).
- At freeze, commit only the fingerprints of private tasks. After the runs, follow the
  runbook to verify and publish the tasks. Keep frozen records intact and document
  corrections separately.
- Keep the history clean: one logical change per commit, plain messages.
