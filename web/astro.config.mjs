import { defineConfig } from "astro/config"

// The address comes from SITE_URL (see src/lib/deploy.ts); the default is thediagrambenchmark.com.
const site = new URL(process.env.SITE_URL || "https://thediagrambenchmark.com").origin

export default defineConfig({
  site,
  output: "static",
  trailingSlash: "always",
  build: { format: "directory" },
  vite: { server: { fs: { strict: false } } },
})
