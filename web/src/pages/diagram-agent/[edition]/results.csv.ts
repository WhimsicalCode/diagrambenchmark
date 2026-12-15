// /diagram-agent/<edition>/results.csv: one row per product, for anyone to reuse (CC BY 4.0).
import type { APIRoute } from "astro"
import { edition, editions } from "../../../lib/data"
import { table, toCsv } from "../../../lib/summary"
export function getStaticPaths() { return editions().map((e) => ({ params: { edition: e } })) }
export const GET: APIRoute = ({ params }) =>
  new Response(toCsv(table(edition(params.edition as string))), { headers: { "Content-Type": "text/csv; charset=utf-8" } })
