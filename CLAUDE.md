# The Diagram Benchmark

Quarterly, automated tests of diagramming and whiteboard tools, run by Whimsical and
published at `thediagrambenchmark.com`. Planned benchmarks: Diagram Agent (first),
Canvas Speed, Screen-to-Wireframe. Nothing is built yet.

## Start here

Read `docs/internal/PLAN.md` first, then its "Start here" section. It's the plan and
the only copy kept up to date.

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
