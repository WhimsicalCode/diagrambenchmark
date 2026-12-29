# Deploy the site to Cloudflare Pages

Every push to `main`, including a merged pull request, deploys to **[diagrambenchmark.com](https://diagrambenchmark.com)**. Other branches do not deploy. To preview the current `main` without changing production, run **Actions → Deploy to Cloudflare Pages → Run workflow** with **preview**. Choose **production** to redeploy `main` manually.

The GitHub workflow builds the static Astro site using the [edition data release](https://github.com/WhimsicalCode/diagrambenchmark/releases/tag/edition-2026-12). The release ZIP contains the redacted site export (600 run records and diagram images). It is not in git and does not contain raw runs or internal test rounds. The workflow checks the ZIP against the SHA-256 recorded in the repository before building. No one needs the benchmark Mac or model credentials to deploy.

`wrangler pages deploy` also uploads [`functions/`](../../functions/) from the repository root as Pages Functions. The only one, `functions/_w`, proxies Plausible: production pages load its script from `/_w/s.js` and send pageviews to `/_w/e`, which forwards them to plausible.io, so pages make no third-party requests. Local and preview builds don't load Plausible.

## Set up once

1. In Cloudflare, create a **Pages** project named `diagrambenchmark` using **Direct Upload**, not Git integration. Set `main` as the production branch if asked. To create it from a terminal instead, sign in with Wrangler and run `npx --yes wrangler@4.173.1 pages project create diagrambenchmark --production-branch main`.
2. In GitHub, under **Settings → Secrets and variables → Actions**, add the repository **variable** `CLOUDFLARE_ACCOUNT_ID` and the repository **secret** `CLOUDFLARE_API_TOKEN`. Use a Cloudflare token scoped to the project's account with **Account → Cloudflare Pages → Edit**. Never commit the token.
3. In GitHub, go to **Actions → Deploy to Cloudflare Pages → Run workflow** on `main`. Choose **preview** to check the build. The workflow summary links to the deployment. This URL is public if someone knows it; it is marked `noindex`, not access-controlled.
4. When ready to launch, choose **production** in the same workflow. In Cloudflare Pages, open the project's **Custom domains** tab and add `diagrambenchmark.com`. For the apex domain, add the domain to the same Cloudflare account and point the registrar at Cloudflare's assigned nameservers. Add the custom domain through Pages so Cloudflare provisions the route and certificate. Once it is active, verify the site and `/sitemap.xml` on the custom domain.

## Build locally from the release (optional)

From the repository root, with Node.js 22.12+ and `gh` installed:

```sh
repo=$PWD
export TDB_SITE_DATA=$(mktemp -d)
gh release download edition-2026-12 --pattern 'diagram-agent-2026-12-site-data.zip' --dir "$TDB_SITE_DATA"
(cd "$TDB_SITE_DATA" && shasum -a 256 -c "$repo/diagram-agent/editions/2026-12/site-data.sha256")
unzip -q "$TDB_SITE_DATA/diagram-agent-2026-12-site-data.zip" -d "$TDB_SITE_DATA"
(cd web && npm ci && NOINDEX=true npm run build)
```

The site, including the images, is in `web/dist/`. The `NOINDEX` flag is for local and preview builds only. Keep the extracted data directory if you intend to rebuild. For a future edition, use a new release, review the export for redaction, and update the workflow's download step and checksum. Keep older editions' exports available if the build should keep serving their pages.
