// Reads the export written by harness.site_export (format 1). The site reads nothing else.
import { existsSync, readdirSync, readFileSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"

export const DATA = process.env.TDB_SITE_DATA || path.join(homedir(), ".local/share/thediagrambenchmark/site")
const BENCH = path.join(DATA, "diagram-agent")

// biome-ignore lint: the export's JSON, typed loosely on purpose for the prototype
export type Any = any

const read = (file: string): Any => JSON.parse(readFileSync(file, "utf8"))

export function editions(): string[] {
  return existsSync(BENCH) ? readdirSync(BENCH).filter((e) => existsSync(path.join(BENCH, e, "edition.json"))).sort().reverse() : []
}

export const edition = (e: string): Any => read(path.join(BENCH, e, "edition.json"))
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
export const setupLabel = (ed: Any, id: string): string => setups(ed).find((s: Any) => s.id === id)?.label ?? id

/** Each product's colour on charts: the dominant colour of its logo (its favicon, read
 * 2026-12-10), ignoring white and the tile's background. Where the logo has several colours in
 * equal shares (Eraser, FigJam, Mural), the one furthest from the other products' is used. */
export const BRAND: Record<string, string> = {
  drawio: "#F08705", eraser: "#1FA3DC", excalidraw: "#6965DB", figma: "#F24E1E", lucid: "#282C33",
  mermaid: "#E0095F", miro: "#FFD02F", mural: "#008038", tldraw: "#000000", whimsical: "#C850F8",
}
