# Edition 2026-12: changes after the runs

The runs ended on 2026-12-12 at 14:23 UTC. Reading every failure afterwards (2026-12-14
and 15) found mistakes in our test, not in the products. Each was fixed for every product
and every run was scored again. Nothing below changes a task, a prompt, a setup or a rule
of the frozen protocol, except where it says so. Every turn whose verdict changed is listed
in `changes-after-the-runs.json`, with its verdict before and after and why.

Whimsical, which runs this benchmark, is one of the products tested. Every change here was
applied to all products in the same way, and every change is published with its effect.

## Results before and after

Turns passed, out of 114 per product (76 for FigJam: Gemini CLI can't connect to it). Every
turn's first verdict is in `first-scored.json`.

| Product | First scored (2026-12-12) | Now |
|---|---|---|
| Whimsical | 100 | 110 |
| Lucid | 94 | 107 |
| Mermaid Chart | 101 | 101 |
| Eraser | 85 | 95 |
| Miro | 89 | 92 |
| draw.io | 71 | 70 |
| FigJam | 36 | 44 |
| Mural | 45 | 64 |
| Excalidraw | 52 | 63 |
| tldraw | 38 | 48 |

77 turns that had failed now pass: 44 from reader fixes, 33 from answer-key fixes. 2 turns
that had passed now fail (section 5). 8 runs were run again (section 3). Each changed turn in
`changes-after-the-runs.json` names the fix that changed it: the reader fix's commit (found
by re-reading the changed runs at each fix commit in turn, `reader-fix-attribution.json`) or
the answer-key fixes it depends on (those without which its verdict changes back).

## 1. Reader fixes (rule `reader_fixes`)

The scripts that read a diagram back from a product, or check it, misread some correct
diagrams. Fixed in the commits after `b2c88a5` (tests in `harness/test_reader_fixes_2026_12.py`); each fix's commit is named with the turns it changed:

- Swimlanes: lane titles placed a little inside or beside the lane; lanes drawn as a row of
  title boxes without a box per lane; a step's shape in its own lane not tried first.
- FigJam: text lying on a shape wasn't read as the shape's text.
- Whimsical: an untitled frame's internal tag was read as its title.
- Sorting tasks: a title bar inside a group, and headings above blocks of notes.
- Database diagrams: a legend entry named like a table taken for the table; an earlier copy
  of the diagram left beside the edited one.
- Excalidraw: arrow ends on a table's border, and Yes/No labels inside a panel.
- Eraser: a label containing " - " read as a connection.
- tldraw: lines and hand-drawn boxes were ignored.
- Re-reading FigJam fetched the file as it is now instead of the reply recorded at the run.

## 2. Answer-key fixes

Seven checks rejected wording that means the same as wording they accepted (for example "has
ended" where "ends" was accepted, or a database box rejected because it mentions the pooler it
serves). The frozen task files are unchanged; each fix
is a dated, explained change applied when scoring, and only to the exact value it replaces
(`harness/keyfixes.py`). The public task's fix is in `key-fixes.json`. The private tasks'
fixes are fingerprinted in `key-fixes-private.sha256` and published with the tasks.

## 3. Runs lost to the test, found late (rule `lost_runs`, outside its window)

8 runs failed because of our setup, not the product: in 5 Lucid runs with GPT-6.2 Sol the
product's tools never reached Codex CLI (during our own sign-in mix-up of 2026-12-10); in 2
Lucid runs with Gemini 4 Neon, Lucid refused an expired sign-in; in 1 Miro run, Gemini CLI
lost Miro's tools when it resumed the session. The harness's checks didn't flag them, so
they were found only by reading the transcripts, after the run window had closed.

The rule says such runs are run again within the window. They were run again on 2026-12-15,
three days after it, with the same agents and setups. This is a deviation from the protocol.
Miro's server was identical. Lucid's had the same tools, with the wording of 7 tool
descriptions changed (about Lucidchart and Lucidspark defaults). 7 of the 8 reruns passed
every turn; 1 failed both. The old runs and why they were set aside are in the data
(`set-aside.json`). The checks now flag these cases.

## 4. Pictures (layout)

- 10 Miro pictures were blank (the page didn't draw the board) and had been judged clean.
  They are no longer judged, and are left out of the layout score; the boards had been
  emptied after the runs, so they couldn't be taken again. Blank pictures are now refused
  before judging and Miro's screenshot is retried.
- 26 draw.io pictures (Gemini 4 Neon, whose diagrams draw.io shows in its viewer) were drawn
  shrunk to fit a fixed window, as small as 13% of their size. They were drawn again at their
  own size and judged again: 4 of them now show flaws the small pictures hid.
- 1 Lucid picture whose export had failed at the run was taken again from the document,
  unchanged since.
- Still missing, and left out of the layout score: 38 FigJam pictures with Gemini 4 Neon
  (can't connect), 8 Miro pictures whose framing failed, 3 tldraw pictures too large for our
  image library, 1 Eraser picture whose export failed.

## 5. Audit of passing turns

Every fix above came from reading failures, so every one could only turn a failure into a
pass. To check the other direction, 141 passing turns were checked one by one
(`pass-audit.json`) by an AI coding agent (Claude Opus 5.5) reading each turn's matched shapes and,
where in doubt, its picture, under a Whimsical employee's direction; not by an independent reviewer: every turn that changed to pass, and 6 other passing turns per product
drawn at random (seed 20261215). Found:

- A stand-alone "what to do next" panel whose title also named the endings counted as the
  arrows from the endings to it; the same panel with another title didn't. Fixed for every
  product (`c88d70a`): 6 turns now fail, 2 of which had passed in the first scoring.
- Lucid's swimlanes were all read with the pool's box, so a step in any lane counted as in
  every lane and the lane checks couldn't fail. Fixed (`313c5ee`): every Lucid swimlane read
  again with its own lanes; no verdict changed.
- The other 138 turns were correct passes.

## Kept as scored

Two cases were looked at and kept as the frozen answer key scores them: a swimlane drawn as
a sequence diagram (roles as lifelines, steps as arrows from a role to itself) fails the
swimlane checks; a "what to do next" panel that the decision tree's endings point to in
words, with no arrows, fails the check that asks for the arrows.
