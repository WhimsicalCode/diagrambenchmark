# The Diagram Benchmark

Quarterly, automated tests of diagramming and whiteboard products, run by Whimsical and
published at `thediagrambenchmark.com`. Planned benchmarks: Diagram Agent (first),
Canvas Speed, Screen-to-Wireframe. The Diagram Agent harness is being built
(`harness/`, `diagram-agent/`); nothing is published yet.

**Words:** the diagramming and whiteboard apps under test are **products** (code,
options, data and docs: `product`, `--product`, `products.json`). **Tool** means only an
MCP tool or the agent's tool calls.

## Start here

Read `docs/internal/PLAN.md` first, then its "Start here" section. It's the plan and
the only copy kept up to date.

To run a Diagram Agent edition, or to work on its harness, follow
`docs/diagram-agent/running-an-edition.md`: setup, the steps of an edition, commands,
file layout and known pitfalls. Keep it current when the harness changes.

## What gets committed

This repository will be public, and its history with it, from the first protocol
freeze. Before every commit, check what's staged.

- Never commit `docs/internal/`. It holds internal plans and is gitignored.
- Never commit secrets (API keys, tokens, cookies), anything that identifies the test
  accounts (emails, workspace names, board URLs) or a benchmark's private tasks.
- The rest of `docs/` documents the repository itself, for contributors and agents.
- Keep the history clean: one logical change per commit, plain messages.

## Layout

Modelled on `WhimsicalCode/thebiasindex.com` (local checkout `~/thebiasindex.com`):
the method and results per benchmark under `docs/`, the harness and scoring scripts,
data as release assets, and the site in `web/` (Astro, static output).

Each benchmark's product list comes from one shared check, `product_list/`, described in
`docs/product-list.md`; use it for new benchmarks too.
