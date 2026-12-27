// An edition's results in forms others can quote and reuse: one dated sentence, a table
// (CSV and JSON downloads), and schema.org Dataset markup. Built from the export, by fixed
// templates, like every sentence with a number on the site.
import { type Any, latestEdition, monthName, pct, setupsInOrder, url } from "./data"
import { absoluteUrl } from "./deploy"

const name = (ed: Any) => Object.fromEntries(ed.products.map((p: Any) => [p.id, p.name])) as Record<string, string>

/** "In The Diagram Benchmark's December 2026 edition, Whimsical passed 96% of turns, Lucid 94% ...". */
export function headline(ed: Any, top = 3): string {
  const n = name(ed)
  const rows = ed.scorecard.slice(0, top).map((r: Any) => `${n[r.product]} ${pct(r.passed, r.turns)}%`)
  return `In The Diagram Benchmark's ${monthName(ed.edition)} edition, ${rows[0].replace(/ (\d+%)$/, " passed $1 of turns")}, followed by ${rows.slice(1).join(" and ")}, of ${ed.products.length} diagramming products tested with ${setupsInOrder(ed).length} AI agents.`
}

/** One row per product: its place and results, overall and per agent. */
export function table(ed: Any): Record<string, string | number | null>[] {
  const n = name(ed)
  const SU = setupsInOrder(ed)
  return ed.scorecard.map((r: Any) => {
    const row: Record<string, string | number | null> = {
      edition: ed.edition, place: r.place, product: n[r.product], product_id: r.product,
      turns_passed: r.passed, turns_counted: r.turns, share_passed: +(r.passed / r.turns).toFixed(4),
    }
    for (const s of SU) {
      const x = s.scorecard.find((y: Any) => y.product === r.product)
      const cant = s.couldnt_connect.some((c: Any) => c[0] === r.product)
      row[`${s.model}_passed`] = cant || !x ? null : x.passed
      row[`${s.model}_turns`] = cant || !x ? null : x.turns
    }
    row.clean_pictures_share = r.rated_pictures ? +(r.clean_pictures / r.rated_pictures).toFixed(4) : null
    row.median_turn_seconds = r.median_turn_seconds
    row.agent_cost_per_turn_usd = r.cost_per_turn_usd
    row.page = absoluteUrl(url.product(ed.edition, r.product))
    return row
  })
}

export const csvUrl = (e: string) => `/diagram-agent/${e}/results.csv`
export const jsonUrl = (e: string) => `/diagram-agent/${e}/results.json`

export function toCsv(rows: Record<string, unknown>[]): string {
  const cols = Object.keys(rows[0] ?? {})
  const cell = (v: unknown) => (v == null ? "" : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v))
  return `${[cols.join(","), ...rows.map((r) => cols.map((c) => cell(r[c])).join(","))].join("\n")}\n`
}

/** schema.org Dataset, so search engines (and Google Dataset Search) know the results are data. */
export function datasetLd(ed: Any, dec: Any): object {
  const e = ed.edition
  return {
    "@context": "https://schema.org",
    "@type": "Dataset",
    name: `The Diagram Benchmark, ${monthName(e)} edition`,
    description: `${headline(ed)} Each product's MCP server was used by ${setupsInOrder(ed).map((s: Any) => s.label).join(", ")} on ${ed.tasks.length} tasks from real documents, ${dec?.runs_per_task_and_product ?? 1} runs each (${ed.runs} runs); a script checked saved content or diagram data from recorded MCP calls against an answer key.`,
    url: absoluteUrl(e === latestEdition() ? "/" : url.edition(e)),
    sameAs: absoluteUrl(url.edition(e)),
    temporalCoverage: dec?.run_window ? `${dec.run_window.start.slice(0, 10)}/${dec.run_window.end.slice(0, 10)}` : undefined,
    datePublished: undefined,
    creator: { "@type": "Organization", name: "Whimsical", url: "https://whimsical.com" },
    license: "https://creativecommons.org/licenses/by/4.0/",
    isAccessibleForFree: true,
    keywords: ["MCP", "AI agents", "diagramming", "benchmark", ...ed.products.map((p: Any) => p.name)],
    variableMeasured: ["share of turns passed", "turns passed per AI agent", "share of clean pictures", "median time per turn", "agent cost per turn"],
    distribution: [
      { "@type": "DataDownload", encodingFormat: "text/csv", contentUrl: absoluteUrl(csvUrl(e)) },
      { "@type": "DataDownload", encodingFormat: "application/json", contentUrl: absoluteUrl(jsonUrl(e)) },
    ],
  }
}
