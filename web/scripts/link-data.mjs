// The site reads the export of harness.site_export (never raw runs). It lives outside the
// repository, in <data dir>/site; public/data points at it so its pictures are served.
import { existsSync, lstatSync, mkdirSync, symlinkSync, unlinkSync } from "node:fs"
import { homedir } from "node:os"
import path from "node:path"

const data = process.env.TDB_SITE_DATA || path.join(homedir(), ".local/share/thediagrambenchmark/site")
if (!existsSync(data)) {
  console.error(`No site data at ${data}: run uv run -m harness.site_export first`)
  process.exit(1)
}
const link = path.resolve("public/data")
mkdirSync("public", { recursive: true })
if (existsSync(link) || (() => { try { return lstatSync(link).isSymbolicLink() } catch { return false } })()) unlinkSync(link)
symlinkSync(data, link)
console.log(`public/data → ${data}`)
