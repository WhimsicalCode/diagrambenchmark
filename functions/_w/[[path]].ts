// First-party proxy for Plausible, the same approach as whimsical.com (functions/_next_public/w
// in the website repo). Pages load the script and send events through diagrambenchmark.com,
// not plausible.io: no third-party request on the page, and ad blockers that block plausible.io
// don't drop visits. Keep words like "plausible" or "analytics" out of these URLs: blockers
// match on them. `wrangler pages deploy` uploads this folder with the site.

// The site's script from the Plausible dashboard (Site settings → Site installation).
const SCRIPT = "https://plausible.io/js/pa-n7TS5X5lhRZqcOO_6Vvnu.js"
const EVENT_API = "https://plausible.io/api/event"

// No referer: events are same-origin, so it's the full page URL. Plausible takes the referrer
// from the event body's "r".
const FORWARDED_HEADERS =
  /^(content-type|user-agent|accept|accept-language|origin|sec-ch-ua.*|sec-fetch-.*|pragma|cache-control)$/

type Context = { request: Request; params: { path?: string[] } }

export const onRequest = async ({ request, params }: Context) => {
  const name = params.path?.join("/") ?? ""

  if (name === "e" && request.method === "POST") {
    // Forward the browser headers Plausible's bot filter uses, and nothing that carries
    // credentials, such as cookies (https://plausible.io/docs/proxy/introduction). Plausible
    // counts unique visitors and filters bots by IP: the site is served by Cloudflare directly,
    // so cf-connecting-ip is the visitor's.
    const headers = new Headers()
    for (const [key, value] of request.headers) {
      if (FORWARDED_HEADERS.test(key)) headers.set(key, value)
    }
    const ip = request.headers.get("cf-connecting-ip") || ""
    headers.set("x-forwarded-for", ip)
    headers.set("cf-connecting-ip", ip)
    return fetch(EVENT_API, { method: "POST", headers, body: request.body })
  }

  if (name === "s.js" && request.method === "GET") {
    const response = await fetch(SCRIPT)
    // Don't cache an upstream error: Cloudflare would serve it to everyone for an hour.
    if (!response.ok)
      return new Response(null, { status: 502, headers: { "cache-control": "no-store" } })
    return new Response(response.body, {
      headers: {
        "content-type": "application/javascript; charset=utf-8",
        "cache-control": "public, max-age=3600",
      },
    })
  }

  return new Response(null, { status: 404 })
}
