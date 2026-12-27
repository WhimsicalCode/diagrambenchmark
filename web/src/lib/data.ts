// Reads the export written by harness.site_export (format 1). The site reads nothing else.
import { existsSync, readdirSync, readFileSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"

export const DATA = process.env.TDB_SITE_DATA || path.join(homedir(), ".local/share/thediagrambenchmark/site")
const BENCH = path.join(DATA, "diagram-agent")

// biome-ignore lint: the export's JSON, typed loosely on purpose for the prototype
export type Any = any

const read = (file: string): Any => JSON.parse(readFileSync(file, "utf8"))

/** The editions built: published ones (named by month), and the test rounds only with TDB_ALL_EDITIONS=1. */
export function editions(): string[] {
  const all = process.env.TDB_ALL_EDITIONS === "1"
  return existsSync(BENCH)
    ? readdirSync(BENCH).filter((e) => existsSync(path.join(BENCH, e, "edition.json")) && (all || /^\d{4}-\d{2}$/.test(e))).sort().reverse()
    : []
}

export function edition(e: string): Any {
  const ed = read(path.join(BENCH, e, "edition.json"))
  for (const t of ed.tasks) {
    // The December guide and checklist have six lanes. Preserve the original export under /data/.
    if (t.id === "2026-12-p1") t.summary = t.summary.replace("(7 roles)", "(6 roles)")
    t.visibilityLabel = t.visibility === "private" && ed.hidden_private === false ? "Private during testing" : t.visibility
  }
  return ed
}
export const product = (e: string, p: string): Any => read(path.join(BENCH, e, "products", `${p}.json`))
export const task = (e: string, t: string): Any => read(path.join(BENCH, e, "tasks", `${t}.json`))
export const run = (e: string, t: string, p: string, n: number | string): Any =>
  read(path.join(BENCH, e, "runs", t, p, `${n}.json`))

export function runsOf(e: string): { task: string; product: string; n: string }[] {
  const out: { task: string; product: string; n: string }[] = []
  const root = path.join(BENCH, e, "runs")
  for (const t of readdirSync(root))
    for (const p of readdirSync(path.join(root, t)))
      for (const f of readdirSync(path.join(root, t, p))) out.push({ task: t, product: p, n: f.replace(".json", "") })
  return out
}

/** A picture's URL: the export's files are served under /data/ (public/data links to it). */
export const img = (e: string, rel: string) => `/data/diagram-agent/${e}/${rel}`

export const url = {
  edition: (e: string) => `/diagram-agent/${e}/`,
  product: (e: string, p: string) => `/diagram-agent/${e}/products/${p}/`,
  task: (e: string, t: string) => `/diagram-agent/${e}/tasks/${t}/`,
  run: (e: string, t: string, p: string, n: number | string) => `/diagram-agent/${e}/runs/${t}/${p}/${n}/`,
  method: (e: string) => `/diagram-agent/${e}/method/`,
  setup: (e: string, s: string) => `/diagram-agent/${e}/setups/${s}/`,
  compare: (e: string) => `/diagram-agent/${e}/native-vs-pi/`,
  corrections: (e: string) => `/diagram-agent/${e}/corrections/`,
}

export const JUDGE_NAMES: Record<string, { vendor: string; colour: string; letter: string }> = {
  "claude-opus-5-5": { vendor: "Claude", colour: "#D9480F", letter: "C" },
  "gpt-6.2-astra": { vendor: "OpenAI", colour: "#0B7A55", letter: "O" },
  "gemini-4-hydrogen": { vendor: "Gemini", colour: "#1F5FD6", letter: "G" },
}

export const QUESTION_WORDS: Record<string, string> = {
  connector_through_shape: "line through a box",
  label_overlaps: "label over text, or text struck through",
  overlapping_shapes: "boxes overlap",
  text_cut_off: "text cut off or covered",
  crossings: "crossing lines",
}

export const pct = (a: number, b: number) => (b ? Math.round((100 * a) / b) : 0)
export const turnName = (n: number) => (n === 1 ? "First diagram" : n === 2 ? "The change" : `Turn ${n}`)

/** The setups (model and agent tool) of an edition, and a run's setup label from the grid. */
export const setups = (ed: Any): Any[] => ed.setups ?? []
export const hasPiComparison = (ed: Any) => setups(ed).some(s => s.harness === "pi")
export const setupLabel = (ed: Any, id: string): string => setups(ed).find((s: Any) => s.id === id)?.label ?? id

/** Each product's colour on charts: the dominant colour of its logo (its favicon, read
 * 2026-12-10), ignoring white and the tile's background. Where the logo has several colours in
 * equal shares (Eraser, FigJam, Mural), the one furthest from the other products' is used. */
export const BRAND: Record<string, string> = {
  drawio: "#F08705", eraser: "#1FA3DC", excalidraw: "#6965DB", figma: "#F24E1E", lucid: "#282C33",
  mermaid: "#E0095F", miro: "#FFD02F", mural: "#008038", tldraw: "#000000", whimsical: "#C850F8",
}

// ---- the public site (mockup, 2026-12-15) ----

/** An edition's public record, committed in the repository next to its edition file:
 * the changes after the runs (first scored and now) and GitHub's push record. */
const EDITIONS_DIR = path.resolve(process.cwd(), "..", "diagram-agent", "editions")
const readIf = (file: string): Any => (existsSync(file) ? read(file) : null)
export const changes = (e: string): Any => readIf(path.join(EDITIONS_DIR, e, "changes-after-the-runs.json"))
export const declared = (e: string): Any => readIf(path.join(EDITIONS_DIR, `${e}.json`))

export const REPO = "https://github.com/WhimsicalCode/diagrambenchmark"
export const repoFile = (rel: string) => `${REPO}/blob/main/${rel}`

/** Each edition's freeze: the commit and tag the protocol was frozen at, and when GitHub got it. */
export function freeze(e: string): { commit: string; tag: string; pushed: string | null } | null {
  const tag = `edition-${e}-freeze`
  const known: Record<string, string> = { "2026-12": "a871e22" }
  if (!known[e]) return null
  const rec = readIf(path.join(EDITIONS_DIR, e, "github-push-record.json"))
  const push = rec?.activity.find((a: Any) => a.after.startsWith(known[e]))
  return { commit: known[e], tag, pushed: push?.timestamp ?? null }
}

/** Published editions are named by month (2026-12); test rounds by anything else. */
export const isEdition = (e: string) => /^\d{4}-\d{2}$/.test(e)
export const latestEdition = () => editions().find(isEdition) ?? editions()[0]
export const monthName = (e: string) =>
  isEdition(e) ? new Date(`${e}-01T00:00:00Z`).toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" }) : e
export const day = (iso: string) =>
  new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })

/** The setups in the order the edition file lists its agents (Opus, GPT, Gemini). */
export function setupsInOrder(ed: Any): Any[] {
  const order = (declared(ed.edition)?.agent?.setups ?? []).map((s: Any) => s.model)
  return [...setups(ed)].sort((a: Any, b: Any) => (order.indexOf(a.model) + 1 || 99) - (order.indexOf(b.model) + 1 || 99))
}
export const passAudit = (e: string): Any => readIf(path.join(EDITIONS_DIR, e, "pass-audit.json"))
