# The Diagram Benchmark

How well each diagramming product works when an AI agent does the drawing.

**Results: [diagrambenchmark.com](https://diagrambenchmark.com)**

AI agents (Claude Opus 5.5 in Claude Code, GPT-6.2 Sol in Codex CLI, Gemini 4 Neon in Gemini CLI) draw diagrams from
real documents in 10 products, each through the product's own MCP server: a database schema, a server configuration,
internet standards, a chapter of the GDPR, a 57-step decision flow. Then they're asked for a change. After each message,
the test reads the diagram from the product or the recorded MCP calls and checks it against an answer key: every step, connection and
label. An AI judge rates the layout of each picture, reported beside the result.

Run by [Whimsical](https://whimsical.com), one of the products tested. That's why everything is in this repository:
the tasks and answer keys, the protocol as frozen before the runs, the code that runs and scores them, and every
correction made after the runs, with each turn's verdict before and after.

## What's where

| | |
|---|---|
| [`diagram-agent/tasks/`](diagram-agent/tasks/) | the tasks: each one's source document, messages and answer key; [`2026-12/`](diagram-agent/tasks/2026-12/) holds the edition's private tasks, published after its runs |
| [`diagram-agent/editions/`](diagram-agent/editions/) | each edition: the protocol, agents, plans and rules as frozen ([`2026-12.json`](diagram-agent/editions/2026-12.json)), and its records: [corrections after the runs](diagram-agent/editions/2026-12/changes-after-the-runs.md), every turn [as first scored](diagram-agent/editions/2026-12/first-scored.json), the [check of passing turns](diagram-agent/editions/2026-12/pass-audit.json), fingerprints and timestamps |
| [`diagram-agent/products.json`](diagram-agent/products.json) | the products: their MCP servers and official setups |
| [`harness/`](harness/) | the code: runs the agents, reads each diagram back from the product, scores it, judges the layout, exports the site's data |
| [`web/`](web/) | the site ([Astro](https://astro.build)); [build and deploy instructions](docs/diagram-agent/deploying-the-site.md) |
| [December 2026 data release](https://github.com/WhimsicalCode/diagrambenchmark/releases/tag/edition-2026-12) | the redacted site export: run records and diagram images |
| [`docs/diagram-agent/running-an-edition.md`](docs/diagram-agent/running-an-edition.md) | how an edition is run, step by step, and every command |

## Check a result, or run it on your product

Every verdict can be recomputed from a run's saved files, and every edition's protocol is tagged at its freeze
(`edition-2026-12-freeze`). The harness needs Python with [uv](https://docs.astral.sh/uv/), the agents' own CLI tools,
and an account on each product tested:

```sh
uv run -m pytest harness -q                                   # the readers and scorer's tests
uv run -m harness.run run --task chinook-er --product miro --runs 1
uv run -m harness.run score <run dir>                         # score a run again from its saved files
```

[`docs/diagram-agent/running-an-edition.md`](docs/diagram-agent/running-an-edition.md) has the rest.

## License

The code is under the [MIT License](LICENSE). The tasks, answer keys, results and records are under
[CC BY 4.0](LICENSE-CONTENT.md): reuse them, crediting The Diagram Benchmark (diagrambenchmark.com). The source
documents quoted in the tasks keep their own licenses: see [`NOTICE.md`](NOTICE.md).
