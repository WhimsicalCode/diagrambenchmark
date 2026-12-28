# Running a Diagram Agent edition

How to run an edition of the Diagram Agent benchmark from this repository, written so
an agent or a person can do it months from now without the history. Read it top to
bottom once; then follow "An edition, step by step".

## What's built and what isn't (updated 2026-12-04)

| Part | State |
|---|---|
| Agent sessions: pinned Claude Code, headless, isolated, one MCP server, several turns | built |
| Read-back, picture and cleanup for the 10 listed products: draw.io, Excalidraw, Whimsical, Mermaid Chart, Eraser, Figma (FigJam), Lucid, Miro, tldraw, Mural | built: flowcharts, groups, ER, sequence diagrams, mind maps, object types |
| Read-back for Diagramzu and Datadef (off the product list since 2026-12-04) | built, kept |
| Scoring for swimlanes, deletions and renames, timelines, note clusters (private tasks) | built; calibrated on the 2026-12-03 runs (2026-12-04) |
| Positions for Eraser diagrams written as code (for "below" checks) | not built |
| Checklist scoring, edit stability ("steps moved") | built |
| The six fixed tasks, built from pinned sources (`diagram-agent/build_tasks.py`) | built |
| Read-back recorded per turn, `reread` with newer readers | built |
| Fixtures: real read-backs with hand-checked verdicts (`harness/fixtures/`) | built |
| Pictures by each product's own renderer, exact geometric layout checks | built |
| Layout judges: a panel from three vendors (Claude, OpenAI, Gemini), boxes around each flaw, marked pictures (`harness.annotate`) | built |
| Judge calibration: planted flaws, and real pictures with exact geometry (40 to choose the models, 80 for the published agreement) | built |
| Layout as a second headline number (clean pictures), with a gallery of flagged pictures in the summary | built |
| Redaction of runs for publication | built |
| Private-task fingerprints | built |
| Local report page; round summary (`harness.summary`, by `--since` or `--order` batch files, `--product`, `--focus`, `--private-order`: private tasks in the same tables, passed or failed only; `--show-private` for a copy with their names and reasons, not to share) | built |
| Site export (`harness.site_export`: one edition as JSON and pictures, redacted, format 1) and a prototype site in `web/` (Astro) reading only it | built (prototype) |
| Release assets and site deployment | [GitHub Release data and a manual Cloudflare Pages workflow](deploying-the-site.md) |

| Provenance in every run's `meta.json`: edition, batch, harness commit and uncommitted files, judges and their prompt's fingerprint, the server profile, warning flags | built |
| Server profiles: each product's MCP server version, instructions and tools, at a batch's start and end (`runs/servers/<batch>/`) | built |
| Edition files: declared plans and rules (`diagram-agent/editions/<edition>.json`), and the records of a running edition (`<data dir>/editions/<edition>/`: batches, runs set aside) | built |

Update this table as parts are built.

## What an edition is

- **Quarterly**, in the months Whimsical's quarters start: February, May, August,
  November. An edition is named after its run month, e.g. `2027-02`.
- **Tasks:** a fixed set (in `diagram-agent/tasks/`, published, the same every edition,
  so results compare over time) and a private set (new each edition, written before the
  freeze and kept outside the repository until the runs finish). Before publication,
  never share the private set with Whimsical's product team. At freeze, commit only
  its SHA-256 fingerprints. Publish the verified files after the runs (step 15).
- **Same conditions for every product:** same client and model, same judges, one machine,
  one run window (48 hours), randomized run order, each product set up as its own docs say.
  The first message names the product in the same words for every product ("Use
  Excalidraw. Create whatever you need without asking.", at the end of the instruction
  paragraph). Naming the product is what people do when they ask; without it, with tool
  search, some agents answered in text. "Without asking" because runs are unattended: an
  agent that stops to ask permission (Miro's asked before creating a board, 2 runs of 2)
  draws nothing, and nobody is there to say yes. Each run records the sentences in its meta.
- **Mind maps and sequence diagrams must be the product's own object** (decided
  2026-12-03): a mind-map object whose layout follows its branches, a sequence-diagram object
  that keeps lifelines and messages in order. The same tree or messages drawn as boxes and
  arrows fail the turn, whatever their content: they're much harder to change. Each reader
  records the object types it finds (`object_types`); a task names the one it needs
  (`requires_object`). Mermaid code counts where the product keeps it as code (Mermaid Chart,
  Diagramzu, a Miro Mermaid widget), not where it's converted to shapes (draw.io).
- **Every run starts from a clean account:** what a run created in the product is deleted
  once it's read back, drawn and scored (`harness/cleanup.py`), so no agent finds an
  earlier run's diagram and edits it instead of starting afresh.
- **Everything is reported:** every run, failures included. Raw runs stay private;
  redacted runs are published.

## Setup, once per machine

**Software:** [uv](https://docs.astral.sh/uv/), Node and npm (for Claude Code), Google
Chrome (renders pictures through Playwright). Then `uv sync` in the repository.

**Private folder**, outside the repository, readable only by you:

```
~/.config/thediagrambenchmark/          chmod 700
  env                                   chmod 600, KEY=value lines (below)
  redact.json                           test-account strings to replace in logs
  tokens/<product>.json                 OAuth tokens, written by `harness.login`
  private-tasks/<edition>/p1.json ...   the edition's private tasks
```

`env` holds:

| Variable | What |
|---|---|
| `ANTHROPIC_API_KEY_DIAGRAM_AGENT` | the agent's model calls (Console key "diagram-agent") |
| `ANTHROPIC_API_KEY_DIAGRAM_AGENT_JUDGES` | the layout judge's calls (key "diagram-agent-judges") |
| `MCP_TOKEN_DIAGRAMZU` | Diagramzu's API token (`dz_live_…`) |
| `OPENAI_API_KEY_DIAGRAM_AGENT` | Codex and its key check (OpenAI Responses API) |
| `GOOGLE_CLOUD_PROJECT` | Gemini CLI, its key check and the optional Gemini layout judge (Vertex AI with `gcloud auth application-default login`) |
| `OPENAI_API_KEY` | the optional OpenAI layout judge, not Codex |

Each benchmark has its own key so its usage shows apart in the Claude Console. The
native Claude client and Claude judge read the environment first, then `env`.
Codex and Gemini require their entries in the private file. Add a key without showing it on screen:

```zsh
read -s "key?Paste the key, then press Enter: "
printf 'ANTHROPIC_API_KEY_DIAGRAM_AGENT=%s\n' "$key" >> ~/.config/thediagrambenchmark/env && unset key
```

`redact.json` maps exact strings to placeholders, for anything that names a test
account (workspace or space names, display names): `{"Some Workspace": "<workspace>"}`.

**Data folder:** raw runs, renders and the report go to
`~/.local/share/thediagrambenchmark/` (override with `TDB_DATA_DIR`). Never commit it.

**Claude Code** is installed by the harness itself, at the version pinned in
`harness/claude.py` (`CLAUDE_CODE_VERSION`), under `~/.cache/thediagrambenchmark/`. Don't
use a `claude` from your PATH: terminal wrappers can add hooks.

### Whimsical-only retest in an Amp orb

For the December 2026 protocol, set the two Anthropic keys and `OPENAI_API_KEY_DIAGRAM_AGENT`
as project secrets, and `GOOGLE_CLOUD_PROJECT` as a project variable. In an existing orb,
run `amp orb restart-processes` to pick them up. Run `tools/prepare-whimsical-orb.sh`
from the repository root after startup, never during shared snapshot creation. It installs
the pinned clients and Google Cloud CLI, caches the Whimsical setup, and copies the Codex
key and Vertex project into the private file. It makes no paid requests.

For a channel-scoped retest, keep `TDB_WHIMSICAL_CHANNEL_ID` in project secrets. The
setup script copies it to the private file. **The standard runner does not enforce a
channel.** In a populated workspace use a separate guard that sets `parent_id` on
creation, allows edits and cleanup only for IDs created by that run and verified in the
channel, and stops if the channel isn't empty before or after a run. Record this
difference from the competitive protocol and any blocked calls with the results.

Sign in separately in each orb. Use `gcloud auth application-default login --no-launch-browser`
with a Vertex-enabled account and enter the code in that terminal only. Run
`uv run -m harness.login whimsical` with a browser **inside the orb** (the callback is
loopback-only on port 33418). Use an empty, non-staff Pro test workspace and add the
account and workspace names to `redact.json`. Check `uv run -m harness.servers whimsical`
before paying for model checks. `harness.keys` and `harness.login check` make paid calls.

Use a fresh `TDB_DATA_DIR` outside the checkout named for the product and retest date,
including for export. `--edition 2026-12` selects December's published answer key.
Use `--edition 2026-12-retest` for the [retest rules](../../diagram-agent/editions/2026-12-retest/key-fixes.json).
This key inherits December's fixes, expands incident announcements and GDPR headings,
and accepts repeated PEP status headings and alternatives such as “Rejected or Withdrawn”.
Each required transition still needs a path. An explicit Informational PEP can also
point to Superseded. A generic “Existing PEP” cannot.

On the sick-pay edit, an ineligible outcome can name one section with “See …” instead
of drawing an arrow. The section must contain the required benefits information in
the same box or directly under a matching free-text heading in the same column.
Duplicate headings and references pointing the wrong way do not count.

The Whimsical reader now counts an arrow at each end as a two-way connection.
For older runs, use `uv run -m harness.run reread <copied-run-dir>` on a private copy
with the recorded MCP replies. `score` alone reuses the old graph. Both commands use
the edition in the copy's `meta.json` and overwrite scores. Set `edition` to
`2026-12-retest` only in the copy. A site export lacks the raw replies needed to do this.

Pass all three models from the edition file explicitly, `--product whimsical`, the six public tasks
and `2026-12/p1`, `2026-12/p4`, `2026-12/p5`, `2026-12/p6`, with `--runs 2`.
December used only Claude Opus 5.5 for layout. Label the output as a dated single-product
retest, separate from the competitive edition. Never replace its release data.

## Products

`diagram-agent/products.json` lists each product's MCP server, how it signs in and how it's
read back:

- `auth: none`: no account (draw.io, Excalidraw).
- `auth: oauth`: sign the test account in once with
  `uv run -m harness.login <product>`; a browser opens; the harness keeps and
  refreshes the token.
- `auth: token`: a token the product issues, in `env` under the name in `token_env`.
- `readback: transcript`: the diagram is read from the session's tool calls.
- `readback: mcp`: the diagram is read from the product after each turn, with its own MCP
  read tools.

Test accounts: a neutral email address, true details, the plan the edition needs, no
link to a Whimsical person or workspace. Name workspaces neutrally ("Diagram
Benchmark"): some products put the workspace name in every reply.

## An edition, step by step

### 4 weeks before the run month

1. **Review the products** in [`diagram-agent/products.json`](../../diagram-agent/products.json)
   and record the products selected for the edition in its protocol.
2. **Re-check each product's MCP server, plans, prices and terms**, from the vendors'
   own pages, and record them with the date read in the internal notes. The price
   column on the page uses US prices in US dollars.
3. **Decide the plans** to buy: the cheapest plan whose limits hold for an edition
   (MCP calls, AI credits, files). Buy monthly, for the run month only.

### 3 weeks before

4. **Write the private tasks** (owner only), in
   `~/.config/thediagrambenchmark/private-tasks/<edition>/p1.json` etc. Same format as
   the fixed tasks (see "Task format").
5. **Fixed tasks don't change**, except to fix a mistake; any change goes in the
   changelog, since it breaks comparison with earlier editions.

### 2 weeks before

6. **Buy the plans, sign the accounts in** (`uv run -m harness.login <product>`), and add the test accounts' names to `redact.json`.
7. **Smoke test every product** on the test task:
   `uv run -m harness.run run --task spike-refund-edit --product <product> --runs 1`.
   Then open the report (`uv run -m harness.report --open`) and check each run: was
   the diagram read back, drawn, judged, and does the score match the picture?
8. **Dry run:** one fixed task on every product, 1 run each. Fix what breaks. The
   protocol can change now, and only now.

### Freeze (before the first real run)

9. **Fingerprint the private tasks:** `uv run -m harness.private commit <edition>`.
   It writes `diagram-agent/editions/<edition>/private-tasks.sha256`.
   Then **stamp the freeze**, pushed, before the first run: write a file naming the freeze
   commit and run `tools/opentimestamps/ots stamp <file>` (the client pinned, every package
   checked against its hash); commit the file and its `.ots`, and run
   `tools/opentimestamps/ots upgrade <file>.ots` some hours later (the Bitcoin attestation). A stamp
   proves only "existed from then on": done at the freeze, it proves the protocol came before
   the runs. Edition 2026-12 was stamped late (2026-12-15); its freeze time rests on GitHub's
   push record (`github-push-record.json`), saved before GitHub drops it after about 90 days.
10. **Commit the protocol** (tasks, checklists, judge prompts, product list, pinned
    versions, run window) with the fingerprints, push, and tag it:
    `git tag diagram-agent-<edition>-freeze`. Record the commit on the page.

### The run window (48 hours)

11. **Run everything in one command**, so the order is randomized across tasks and products:

    ```
    uv run -m harness.run run \
      --task <fixed-1> --task <fixed-2> ... --task <edition>/p1 --task <edition>/p2 ... \
      --product drawio --product excalidraw --product whimsical ... --runs 5
    ```

    Private tasks are named `<edition>/<file>`, e.g. `2027-02/p1`. The order is
    saved as `runs/order-<time>.json`. Each run reads back, draws, judges and scores
    every turn as it goes.
12. **Watch for MCP quotas** (MCP calls a day, AI credits, file caps): a run that hits
    one fails for a reason that isn't the product's quality. Record it in the run's meta
    (see `plan_limit` in earlier runs) and rerun it within the window once fixed.

### After the runs

13. **Check the results** in the report page; spot-check a sample of scores and
    judges by hand.
14. **Vendor review:** send each vendor its results before publishing; record replies
    and corrections.
15. **Verify the private tasks before publishing.** Copy only the frozen task JSON files
    into `diagram-agent/tasks/<edition>/`. Run
    `uv run -m harness.private verify <edition> diagram-agent/tasks/<edition>`.
    Commit them only if they match the freeze. Publish answer-key corrections separately
    under `diagram-agent/editions/<edition>/`, as in [December 2026](../../diagram-agent/tasks/2026-12/README.md).
16. **Redact every run** for publication: `uv run -m harness.redact <run dir> <out
    dir>`, then read a few redacted transcripts in full before releasing.
17. **Release and publish:** scan the redacted site export, then attach it to the edition's GitHub Release (never the raw runs). See [Deploy the site to Cloudflare Pages](deploying-the-site.md).
18. **Cancel the monthly plans.**

## Commands

| Command | What |
|---|---|
| `uv run -m harness.run run --task T --product X --runs N` | run tasks (repeat `--task` and `--product`) |
| `uv run -m harness.run score <run dir>` | rescore a run from its saved files |
| `uv run -m harness.run reread <run dir>...` | read every turn again with the current readers, then score |
| `uv run -m harness.run run ... --top-up` | only the runs missing to reach `--runs` per task and product |
| `uv run -m harness.run run ... --edition 2026-12` | runs that belong to an edition (`--top-up` then counts only its runs) |
| `uv run -m harness.run set-aside <run dir> --why "…" --kind connection\|sign-in\|harness\|product-service` | a run lost to the test or a connection: moved to `discarded/`, logged in the edition's records |
| `uv run -m harness.keyfixes fingerprint <edition>` | after an answer-key fix to a private task (in `<private dir>/private-tasks/<edition>/key-fixes/`): its fingerprint, to commit |
| `uv run -m harness.changes <edition> <backup runs dir> <out.json>` | every turn whose verdict changed since a backup of the scores, and why (publish it with the results) |
| `uv run -m harness.keys [MODEL...]` | check every agent and judge key answers (each batch does this first, and stops if one doesn't) |
| `uv run -m harness.servers <product>...` | what a product's MCP server offers (version, instructions, tools) |
| `uv run -m harness.site_export --edition E --order <batch>...` | the site's data for an edition (`<data dir>/site/`); then `cd web && npm run dev` |
| `uv run -m harness.site_serve` then `tailscale serve --bg 4322` | the built site (`web/dist`) on the tailnet, only to the logins in `<private dir>/site-viewers`; stop with `tailscale serve --https=443 off` |
| `uv run diagram-agent/build_tasks.py` | rebuild the fixed tasks from their pinned sources |
| `uv run -m harness.run report --task T` | summary table in the terminal |
| `uv run -m harness.render <run dir>` | redraw every turn (products read from the transcript) |
| `uv run -m harness.cleanup [--delete]` | list (and delete) what earlier runs left in the products |
| `uv run -m harness.judge <turn dir>...` | judge pictures again with the whole panel |
| `uv run -m harness.annotate <turn dir>...` | the picture with each judge's marks (`annotated.png`) |
| `uv run -m harness.calibrate [--held-out 80 --skip 40] [--judges a,b]` | the judges against planted flaws and real pictures with exact geometry |
| `uv run -m harness.report --open` | local report page of every run |
| `uv run -m harness.redact <run dir> <out dir>` | redact a run for publication |
| `uv run -m harness.login <product>` | sign a test account in |
| `uv run -m harness.private commit/verify <edition>` | private-task fingerprints |
| `uv run -m pytest harness` | the tests (scorer, readers, geometry) |

## Official setups

Each product runs with what its maker ships for each agent tool: its plugin (Claude Code,
Codex) or extension (Gemini CLI), with the skills bundled in it; skills published apart don't
count (decided 2026-12-10). They're listed in `products.json` (`setups`), each at a pinned
commit, and fetched by `harness/setups.py` (`uv run -m harness.setups` lists them). The
harness keeps its own sign-in: a plugin's server entry gives the address and headers, the
harness adds its token. Each run records the setup it used (`setup` in its meta).

- Claude Code: the plugin is loaded with `--plugin-dir` (its server entry removed), and the
  Skill tool is on for every product, as for Claude Code users (its built-in skills too).
- Codex: only the plugin's headers. Codex reads skills through its shell, which the benchmark
  turns off (Miro's Codex skills are about code review and specs).
- Gemini CLI: the extension is installed in the run's home without its server entry (its
  skills and context come with it); draw.io's extension runs draw.io's local server
  (`@drawio/mcp`, with `DRAWIO_BROWSER=off`: no browser on the test machine), whose links
  carry the diagram, read back from them.

## A run's files

`<data dir>/runs/<task>/<product>/<time>-<n>/`:

- `transcript.jsonl`: everything the agent and the product said, from the agent's tool
  (Claude Code's own stream; for Codex, Gemini CLI and pi, the adapter writes the same
  shape). Each turn ends with a `result` line: `total_cost_usd` is the conversation's cost
  so far (the turn's cost is the difference), `usage` is that turn's own tokens. The tools
  report differently (Codex and Gemini CLI give running token totals; Codex's, for a resumed
  thread, include the earlier turns): each adapter converts. Runs from 2026-12-09 written
  before the adapters converted were rewritten so (`usage_corrected` on their result lines).
- `meta.json`: model, the agent tool and its version, command, turn end times, cleanup, notes.
- `score.json`: per turn, the checklist result, the session totals (calls, time,
  cost) and edit stability.
- `turn-<n>/`: the diagram after turn n: `diagram.json` (read back), `readback-raw.json`
  (what the product's server returned, for products read from their server), `render.png` and
  `render.json` (the picture, its source and geometry), `judges.json`, `score.json`.
- `tool-results/`: replies the client saved to files because they were too big for the
  agent (draw.io's XML on large diagrams). The reader reads them in full.
- `harness-error.txt`: when the harness itself failed on this run; the batch went on.

## Task format

```json
{
  "id": "…",
  "status": "fixed | private | spike",
  "kind": "flowchart",
  "turns": [
    {"prompt": "…", "checklist": {
      "nodes": {"step": {"all": ["regex"], "none": ["regex"], "decision": true}},
      "may_merge": [["step_a", "step_b"]],
      "edges": [["step_a", "step_b"], {"any": [["a", "b"], ["a", "c"]]}],
      "labelled_branches": ["decision_step"]
    }}
  ]
}
```

A step is found when a shape's label matches all of its `all` patterns and none of its
`none` patterns. A connection holds if the second step follows the first directly or
through steps the checklist doesn't name, never by skipping a named step. Write the
checklist from the source document, before any run, and add a scorer test for any case
the first runs get wrong (`harness/test_score.py`).

Private tasks may also use these checklist types (tests in `harness/test_private_types.py`):

- **Swimlanes** (`lanes`, `top_lane`): each step in its lane. A lane is a titled container,
  or an untitled one with a header box naming it at its top or left edge. Steps are matched
  to shapes in the reading that puts the most steps in their lanes. `top_lane` is topmost,
  or leftmost when the lanes are columns.
- **Timelines** (`timeline`: `label`, `date` patterns): every milestone with its date (in
  its shape, a shape connected to it, or the nearest dated shape), in date order along
  the timeline's direction, or row by row when it wraps or snakes.
- **Note clusters** (`clusters`: `notes`, `min_overlap`, `min_agreement`): every note
  found word for word, every group titled, and the grouping agreeing with the key
  (adjusted Rand index). Groups are containers, else titled columns or rows, else notes
  standing close together (the best-agreeing reading counts). A finer split counts as
  the need most of each group's notes share, up to twice the key's number of groups; the
  exact agreement is reported too. A note with `"group": null` must be present, in any
  group: use it for a note the key files where readers wouldn't.

## Adding a product

1. An entry in `products.json`.
2. A reader in `harness/readback.py` (from the transcript) or `harness/readback_mcp.py`
   (from the product), returning a `Diagram`. Never drop content silently: when something
   can't be read, add a note, so it shows in the report.
3. A picture in `harness/render.py`, drawn by the product's own renderer or export, with
   the standard framing. Keep `render.json`'s geometry only if it matches the picture
   (check it by drawing the geometry over the picture once).
4. Cleanup in `harness/run.py` if the free or paid plan caps files.
5. A smoke run, a look at the report, and tests for the reader.

## Known pitfalls

- **Run batches with `PYTHONUNBUFFERED=1`** when the output goes to a log file, or the
  log stays empty until the end. A batch loads the code when it starts: after changing a
  reader, `reread` the runs, or restart the batch with `--top-up`.
- **Checklists are only as good as their first real outputs.** Before a freeze, run every
  task once on every product, read every failure, and decide: the product's fault (keep), the
  reader's (fix it, `reread`), or the checklist's (fix it in `build_tasks.py`, rebuild,
  `reread`). Then save the hand-checked verdicts as fixtures.
- **Big replies:** Claude Code shows the agent a pointer instead of a reply over its
  limit, and deletes the saved file when the session ends. The harness copies these
  files at every turn's end.
- **Test accounts see fewer tools than staff accounts** (Whimsical's server offers a
  customer 24 tools, and a staff account more). Always check the tool list from the test
  account.
- **Figma admits only listed MCP clients** (Claude Code, Cursor, VS Code…): its server
  refuses the harness's own sign-in (403 at client registration). `uv run -m harness.login
  figma` goes through Claude Code instead: it adds the server to your Claude Code if it's
  missing (user scope), opens Claude Code's own sign-in if there's none or under 7 days are
  left (`--again` to switch accounts), copies the access token (valid 90 days; not the
  refresh token), then shows the account through the harness's Claude Code. Sign the
  browser in to the test account first. Sessions run in Claude Code, so the token is used
  by the client it was issued to.
- **Mural** reads back through `list_widgets` (absolute boxes) and `get_widget_by_id`
  (Mural's raw state: shape types, connector ends `startRefId`/`endRefId`, labels, parents);
  the picture is Mural's own `get_canvas_screenshot`. It can't delete a mural: cleanup
  deletes every widget and renames it. Daily allowance: 1,000 tool calls and 200
  screenshots (`check_usage`), reset at 00:00 UTC, the same on the free plan and on Team+
  (checked 2026-12-10). A run uses about 30 calls and 5 screenshots, agent and harness
  together: an edition's 60 Mural runs need two days, split across midnight UTC. Team+ is
  for the free plan's limit on boards, not the MCP allowance.
- **tldraw edits and reads only boards open in a browser tab.** The harness plays the user
  who opens the link: for each tldraw run, a browser signed in as the test account
  (`uv run -m harness.login tldraw --browser`) opens every board named in the session as
  soon as it appears, and holds it open (`harness/tldraw.py`). The same tab reads the board
  from tldraw's own editor (`window.editor`), draws the picture with tldraw's export, and
  empties the board at cleanup (no deletion through MCP). Sign-in is the harness's own
  (`uv run -m harness.login tldraw`), and every agent client gets its token as a bearer
  header. tldraw's sign-in has no client registration, only client ID metadata documents,
  so the harness names itself by a public JSON file (`client_metadata_url` in
  `products.json`; for now a gist served through githack, to move to diagrambenchmark.com;
  moving it means signing in again). The file must be served as `application/json`:
  tldraw refuses the same file as `text/plain` (a gist's raw URL) with "The Client ID
  Metadata Document could not be resolved".
- **The computer must not sleep during a run.** A Mac that sleeps loses its network: the
  agent's API calls fail and retry for many minutes, and the run is lost (2026-12-03). The
  harness keeps it awake while a batch runs (`caffeinate`); keep it plugged in, lid open.
- **Cleanup, per product:** Whimsical through its MCP `delete_resource` (to the trash),
  using the ID from a JSON creation reply or a single `Created board "…" (id: …).`
  line, which Gemini sometimes prefixes with a topic summary. Never infer a deletion
  target from an edit. Check the channel after cleanup.
  Eraser through MCP `delete_file`; Diagramzu through its REST API on `api.diagramzu.ai`
  (its docs say `diagramzu.ai`, which answers 404); Mermaid Chart through its REST API
  (`DELETE /rest-api/documents/<id>`, from its SDK; not yet tried: the free plan allows
  no saved diagram beyond the first). A delete counts as done only on a 2xx reply.
- **Lucid can't delete through MCP**, and its REST API doesn't take the MCP token. Cleanup
  renames each run's document "archived" and moves it into an `archive` folder; Lucid's
  search still finds archived documents by their content. Empty that folder (and Lucid's
  trash) by hand before the dry run and the edition.
- **Datadef can't delete through MCP** either (and documents no other way). Cleanup
  empties each run's diagram (every zone, node and note); the empty diagram stays in the
  account. Delete them by hand before the dry run and the edition. Inside Claude Code,
  Datadef's replies are JSON (`canvasId`); to a plain client, text (`diagram_id:`).
- **FigJam can't delete files** through its MCP or REST API. Its MCP has no tool to list or
  search files either, so a later agent can't find an earlier run's file; trash them by
  hand now and then. Read-back and pictures go through the REST API with the read-only
  token; `generate_diagram` makes a new file each time, so an edit often lands in a new file.
- **Miro can't delete boards** through MCP, and its REST API doesn't take the MCP token.
  Cleanup deletes every item on the run's board (connectors, then items, then frames:
  Miro refuses to delete a frame that still holds items) and renames it "archived". Miro
  reports a refused delete as `"success": false`, not as an error.
- **Miro's pictures are screenshots** (no export through MCP): the board in Miro's
  view-only embed (`embedMode=view_only_without_ui`), in Chrome, with the profile from
  `uv run -m harness.login miro --browser` (Chrome's own app opens for that sign-in: sign-in
  pages refuse an automated browser; quit it when signed in). Miro's reported size of a
  diagram widget doesn't match how it draws it, so a wide shot first finds the drawing on
  screen, then a close shot is framed on it (`moveToViewport`). If the profile is signed
  out, the picture fails with a message saying so; sign in again.
- **Free plans run out mid-run:** Eraser's AI credits went after a few runs, and the
  agent then wrote Eraser's code itself. Mark such runs (`plan_limit` in their meta).

- **npm `ignore-scripts`:** Claude Code's native binary needs its install step; the
  harness runs it explicitly.
- **Tool search, as users get it:** Claude Code loads MCP tools on demand by default (the
  `ToolSearch` tool). `--bare` turns that off (it sets `CLAUDE_CODE_SIMPLE`), so the harness
  doesn't use it, and keeps sessions isolated with a fresh HOME, config and working
  directory instead. Check the init event: `apiKeySource` must be `ANTHROPIC_API_KEY`, and
  the tools `ToolSearch` plus the product's MCP tools.
- **User-Agent:** some MCP servers' load balancers refuse requests without one
  (Mermaid's OAuth discovery returned 403). The harness sends a generic name, `diagram-client`, on every
  request and when registering for sign-in: it names no one and imitates no other app.
- **MCP replies change format:** Excalidraw's checkpoint id moved from text to JSON
  between two weeks. Readers must warn, not silently read nothing.
- **Eraser:** the free plan has 3 files and 3 AI credits; the harness archives each
  run's file. Its freeform definition doesn't match its picture, so it has no geometry.
- **Whimsical's snapshot** has no margin; the harness reframes every picture the same way.
- **Diagramzu** names a new space after the account: put it in `redact.json`.
- **The judge model rejects `temperature`**; don't set it.
- **The layout panel.** Three judges, one per vendor, chosen 2026-12-07 (`JUDGES` in
  `harness/judge.py`): each answers the prompt in `diagram-agent/judges/layout.md` in the same
  schema, with a box around every flaw (fractions of the image). A picture is clean when no
  more than one judge sees a defect; crossings are counted apart (median). The exact
  geometry (draw.io, Excalidraw, Mermaid flowcharts) is a check on the judges, but it
  misses what it can't measure (text spilling out of a box, routed connectors) and has been
  wrong where a renderer draws lanes or dividers as plain shapes: read disagreements before
  blaming a judge. Calibration 2026-12-08, with text struck through by a line added to `label_overlaps`
  (prompt and geometry): on 14 planted-flaw diagrams 70, 69 and 70 of 70 answers match; on
  80 real pictures about 91.5% of each judge's answers match the geometry, and the three
  agree on 69 of 80 pictures. Geometry can't see every struck heading (Mermaid's group titles
  have no text box), so part of the gap is the reference's.
  A panel verdict costs about $0.15 a picture on real diagrams (Claude $0.03, OpenAI $0.07,
  Gemini $0.05, medians lower): about $140 for an edition's 950 pictures.
- **A crash between turns** used to leave the client waiting; it now stops the
  session. If a run hangs anyway, kill the `claude-code` process and rerun.
- **Hidden elements:** agents sometimes leave invisible, zero-length arrows; only what's
  drawn counts.
- **Server profiles hold account details.** Whimsical's server instructions name the test
  workspace. Redact profiles like transcripts before publishing (`redact.redact_text`).
- **`harness_flags` in a run's meta** (server failed at start, sign-in rejected, read-back
  failed…) are signs for a person to check, not verdicts: read the run, then `set-aside`
  it if it was lost to the test or a connection.
- **The flags miss lost runs in Codex and Gemini CLI** (edition 2026-12: 8 runs found only by
  reading the failures). Codex reports every MCP server's status as "unknown", so a server that
  didn't connect isn't flagged; the agent then answers in text ("Lucid access is unavailable
  in this session"). Gemini CLI can lose a server between turns of a resumed session ("Tool
  … not found"), and both show an expired sign-in only as the agent's words ("unauthorized").
  During the run window, check every run for: no call to the product's tools in a turn; a
  tool result with `unauthorized`, `invalid_token` or "not found. Did you mean"; the agent
  saying the product is unavailable. Set those aside and rerun them inside the window.
- **Re-reading must replay the recorded replies.** Every reader that calls a product goes
  through `call_tool`, `figma_get` or the tldraw tab, which replay `readback-raw.json` under
  `reread`; a reader that fetches live reads the product as it is now (FigJam files keep
  later turns' diagrams; boards are emptied at cleanup). Before an edition's rereads, reread
  with unchanged code and check nothing changes.
- **Rereading is the reader-fix loop.** Back up every turn's `diagram.json` and `score.json`,
  reread with the fixed readers, list every verdict that changed against the backup, and
  look at each one's picture before accepting it. A fix that makes one product pass can
  loosen a check elsewhere (a step near a narrow lane's edge read as its header).
- **tldraw lines** carry their points from edition 2027-02 on (`points` in the tab's read);
  2026-12's were recorded with their box only, so a bent line's ends are a guess and a line
  from a shape back to itself isn't read.
