// /diagram-agent/<edition>/results.json: the results table, with the edition's agents, tasks and license.
import type { APIRoute } from "astro"
import { declared, edition, editions, setupsInOrder } from "../../../lib/data"
import { headline, table } from "../../../lib/summary"
export function getStaticPaths() { return editions().map((e) => ({ params: { edition: e } })) }
export const GET: APIRoute = ({ params }) => {
  const ed = edition(params.edition as string)
  const body = {
    benchmark: "The Diagram Benchmark", edition: ed.edition, summary: headline(ed),
    license: "CC BY 4.0, credit The Diagram Benchmark (thediagrambenchmark.com)",
    run_window: declared(ed.edition)?.run_window ?? null, runs: ed.runs,
    agents: setupsInOrder(ed).map((s: any) => ({ model: s.model, name: s.model_name, tool: s.tool_name, passed: s.passed, turns: s.turns })),
    tasks: ed.tasks.map((t: any) => ({ id: t.id, title: t.title, summary: t.summary, visibility: t.visibility })),
    products: table(ed),
  }
  return new Response(`${JSON.stringify(body, null, 1)}\n`, { headers: { "Content-Type": "application/json; charset=utf-8" } })
}
