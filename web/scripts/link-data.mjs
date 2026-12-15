// The site reads the export of harness.site_export (never raw runs). It lives outside the repository,
// in <data dir>/site; public/data/diagram-agent/<edition> points at each edition built, so its pictures
// are served. Published editions are named by month (2026-12); the internal test rounds are linked
// only with TDB_ALL_EDITIONS=1.
import { existsSync, mkdirSync, readdirSync, rmSync, symlinkSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"

const data = process.env.TDB_SITE_DATA || path.join(homedir(), ".local/share/thediagrambenchmark/site")
const bench = path.join(data, "diagram-agent")
if (!existsSync(bench)) {
  console.error(`No site data at ${data}: run uv run -m harness.site_export first`)
  process.exit(1)
}
const all = process.env.TDB_ALL_EDITIONS === "1"
const editions = readdirSync(bench).filter((e) => existsSync(path.join(bench, e, "edition.json")) && (all || /^\d{4}-\d{2}$/.test(e)))
const out = path.resolve("public/data")
rmSync(out, { recursive: true, force: true })
mkdirSync(path.join(out, "diagram-agent"), { recursive: true })
for (const e of editions) symlinkSync(path.join(bench, e), path.join(out, "diagram-agent", e))
console.log(`public/data/diagram-agent → ${editions.join(", ")}`)
