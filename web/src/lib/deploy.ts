// Where the site is served, from the environment (the same approach as thebiasindex.com and whimsicalreviews.com).
// - SITE_URL: the site's address. Default https://thediagrambenchmark.com.
// - NOINDEX=true: a preview build (a temporary address, the tailnet): every page says noindex and robots.txt
//   disallows everything.
// - TDB_ALL_EDITIONS=1: also build the internal test rounds (round-4, spikes), for the tailnet copy only.
const siteUrl = new URL(process.env.SITE_URL || "https://thediagrambenchmark.com")
if (siteUrl.hostname !== "localhost") siteUrl.protocol = "https:"

export const SITE_ORIGIN = siteUrl.origin
export const NOINDEX = process.env.NOINDEX === "true"
export const ALL_EDITIONS = process.env.TDB_ALL_EDITIONS === "1"

/** An absolute URL, for canonical links, the sitemap, JSON-LD and llms.txt. */
export const absoluteUrl = (path: string) => `${SITE_ORIGIN}${path}`
