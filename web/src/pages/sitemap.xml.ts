// /sitemap.xml: every page of every published edition, so search engines and AI crawlers find them all.
import type { APIRoute } from "astro"
import { changes, declared, edition, editions, hasPiComparison, latestEdition, runsOf, setups, url } from "../lib/data"
import { absoluteUrl } from "../lib/deploy"

export const GET: APIRoute = () => {
  const pages: [string, string][] = []
  for (const e of editions()) {
    const ed = edition(e)
    const day = (declared(e)?.run_window?.end ?? `${ed.dates[1]}`).slice(0, 10)
    pages.push([e === latestEdition() ? "/" : url.edition(e), day], [url.method(e), day])
    if (changes(e)) pages.push([url.corrections(e), day])
    for (const agent of setups(ed)) pages.push([url.setup(e, agent.id), day])
    if (hasPiComparison(ed)) pages.push([url.compare(e), day])
    for (const p of ed.products) pages.push([url.product(e, p.id), day])
    for (const t of ed.tasks) pages.push([url.task(e, t.id), day])
    for (const r of runsOf(e)) pages.push([url.run(e, r.task, r.product, r.n), day])
  }
  const body = pages.map(([p, d]) => `  <url><loc>${absoluteUrl(p)}</loc><lastmod>${d}</lastmod></url>`).join("\n")
  return new Response(`<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${body}\n</urlset>\n`,
    { headers: { "Content-Type": "application/xml; charset=utf-8" } })
}
