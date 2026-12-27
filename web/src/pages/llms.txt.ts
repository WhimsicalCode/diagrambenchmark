// /llms.txt (llmstxt.org): what the benchmark is, the latest results as quotable lines, and where everything is.
import type { APIRoute } from "astro"
import { changes, declared, edition, latestEdition, monthName, pct, setupsInOrder, url, REPO } from "../lib/data"
import { absoluteUrl } from "../lib/deploy"
import { csvUrl, headline, jsonUrl } from "../lib/summary"

export const GET: APIRoute = () => {
  const e = latestEdition()
  const ed = edition(e)
  const dec = declared(e)
  const name = Object.fromEntries(ed.products.map((p: any) => [p.id, p.name]))
  const SU = setupsInOrder(ed)
  const text = `# The Diagram Benchmark (diagrambenchmark.com)

> How well each diagramming product works when an AI agent does the drawing. AI agents draw diagrams from real documents through each product’s MCP server. A script checks saved content or diagram data from recorded MCP calls against an answer key. Run by Whimsical, one of the products tested; the tasks, answer keys, every run and every correction are published.

Latest edition: ${monthName(e)} (runs ${ed.dates[0]} to ${ed.dates[1]}, ${ed.runs} runs including reruns).

## Results, ${monthName(e)}

${headline(ed)}

${ed.scorecard.map((r: any) => `${r.place}. ${name[r.product]}: ${pct(r.passed, r.turns)}% of turns passed (${r.passed} of ${r.turns})${r.rated_pictures ? `, ${pct(r.clean_pictures, r.rated_pictures)}% of pictures clean` : ""}. ${absoluteUrl(url.product(e, r.product))}`).join("\n")}

By AI agent: ${SU.map((s: any) => `[${s.label}](${absoluteUrl(url.setup(e, s.id))}) ${pct(s.passed, s.turns)}% (${s.passed} of ${s.turns})`).join("; ")}.

A turn is one message to the agent (draw the diagram, then change it); it passes only if the diagram has every step, connection and label of the answer key. With ${dec?.runs_per_task_and_product ?? 1} runs per task, product and agent, differences of a few turns are within run-to-run variation.

## Pages

- [Results](${absoluteUrl("/")}): the ranking, by AI agent, and every run.
- [Method](${absoluteUrl(url.method(e))}): how a test works, and the rules frozen before the runs.
${changes(e) ? `- [Corrections after the runs](${absoluteUrl(url.corrections(e))}): what was corrected after the runs, with each product's score before and after.\n` : ""}${ed.products.map((p: any) => `- [${p.name}](${absoluteUrl(url.product(e, p.id))}): its results by task and AI agent, and its diagrams.`).join("\n")}

## Tasks, ${monthName(e)}

Compare products on the same prompt, inspect the checks and diagrams, and open each run’s JSON.

${ed.tasks.map((t: any) => `- [${t.title}](${absoluteUrl(url.task(e, t.id))}) (${t.kind}): [Task JSON](${absoluteUrl(`/data/diagram-agent/${e}/tasks/${t.id}.json`)})`).join("\n")}

## Data

- [results.csv](${absoluteUrl(csvUrl(e))}) and [results.json](${absoluteUrl(jsonUrl(e))}): one row per product (CC BY 4.0).
- [The repository](${REPO}): the code (MIT), tasks, answer keys, the protocol as frozen, and every correction.
`
  return new Response(text, { headers: { "Content-Type": "text/plain; charset=utf-8" } })
}
