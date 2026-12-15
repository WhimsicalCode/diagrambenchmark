// /robots.txt: everyone welcome, AI crawlers named so it's plain they are; a preview build (NOINDEX) is closed.
import type { APIRoute } from "astro"
import { NOINDEX, absoluteUrl } from "../lib/deploy"

const AI = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "PerplexityBot",
  "Perplexity-User", "Google-Extended", "Applebot-Extended", "CCBot", "Bytespider", "meta-externalagent", "MistralAI-User"]

export const GET: APIRoute = () => new Response(NOINDEX
  ? "User-agent: *\nDisallow: /\n"
  : `User-agent: *\nAllow: /\n\n${AI.map((a) => `User-agent: ${a}`).join("\n")}\nAllow: /\n\nSitemap: ${absoluteUrl("/sitemap.xml")}\n`,
  { headers: { "Content-Type": "text/plain; charset=utf-8" } })
