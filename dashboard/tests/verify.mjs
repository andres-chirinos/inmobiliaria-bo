import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const DIST_DIR = path.resolve(process.cwd(), "dist");
const BASE_PATH = (process.env.BASE_PATH || "/").replace(/\/?$/, "/");

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".geojson": "application/json; charset=utf-8",
  ".csv": "text/csv; charset=utf-8",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
  ".woff": "font/woff",
  ".png": "image/png",
  ".ico": "image/x-icon",
};

const FORBIDDEN_RE =
  /\b(ODKN|OKF|ODCS|Plane\s*0|Drift|XKOS|Crosswalk|DuckDB|SQL|Tier\s*[12]|st\/v1|ine-dpa|SHA-256|RFC-4180|cuarentena|parquet|datapackage|tableschema|openapi|MCP|agency_name|price_per_m2|snapshot_date|department_code|listing_uid|fue_reparado|redacted)\b/i;

function startServer() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const urlPath = new URL(req.url, "http://127.0.0.1").pathname;
      if (!urlPath.startsWith(BASE_PATH)) {
        res.writeHead(404);
        res.end("Not Found");
        return;
      }
      let rel = urlPath.slice(BASE_PATH.length);
      if (!rel || rel.endsWith("/")) rel += "index.html";
      const filePath = path.join(DIST_DIR, rel);
      if (!filePath.startsWith(DIST_DIR) || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        res.writeHead(404);
        res.end("Not Found");
        return;
      }
      const ext = path.extname(filePath).toLowerCase();
      res.writeHead(200, { "Content-Type": MIME[ext] || "application/octet-stream" });
      fs.createReadStream(filePath).pipe(res);
    });
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve({ server, port: addr.port });
    });
  });
}

async function main() {
  const { server, port } = await startServer();
  const origin = `http://127.0.0.1:${port}`;
  const routes = ["", "oferta/", "demanda/", "territorio/", "datos/"];
  const launchOpts = { headless: true };
  if (process.env.CHROME_PATH) launchOpts.executablePath = process.env.CHROME_PATH;
  const browser = await chromium.launch(launchOpts);

  const errors = [];
  try {
    for (const vp of [
      { name: "desktop", width: 1440, height: 900 },
      { name: "mobile", width: 390, height: 844 },
    ]) {
      const context = await browser.newContext({ viewport: { width: vp.width, height: vp.height } });
      const page = await context.newPage();

      const externalRequests = [];
      const consoleErrors = [];
      const pageErrors = [];

      page.on("request", (req) => {
        const u = req.url();
        if (!u.startsWith(origin) && !u.startsWith("data:") && !u.startsWith("blob:")) {
          externalRequests.push(u);
        }
      });
      page.on("console", (msg) => {
        if (msg.type() === "error") consoleErrors.push(msg.text());
      });
      page.on("pageerror", (err) => pageErrors.push(String(err)));

      for (const r of routes) {
        const url = `${origin}${BASE_PATH}${r}`;
        const resp = await page.goto(url, { waitUntil: "networkidle" });
        if (!resp || resp.status() !== 200) {
          errors.push(`[${vp.name}] ${url}: HTTP ${resp?.status()}`);
          continue;
        }
        await page.waitForTimeout(350);

        // 1. Horizontal overflow check
        const overflow = await page.evaluate(() => ({
          scrollWidth: document.documentElement.scrollWidth,
          clientWidth: document.documentElement.clientWidth,
        }));
        if (overflow.scrollWidth > overflow.clientWidth + 1) {
          errors.push(`[${vp.name}] ${url}: horizontal overflow (${overflow.scrollWidth} > ${overflow.clientWidth})`);
        }

        if (vp.name === "desktop") {
          // 2. Single-word check on nav, h1, h2, h3, and tabs
          const titles = await page.evaluate(() => {
            const pick = (sel) =>
              [...document.querySelectorAll(sel)]
                .map((el) => el.textContent?.trim() || "")
                .filter(Boolean);
            return {
              nav: pick("header nav a"),
              h1: pick("h1"),
              h2: pick("h2"),
              h3: pick("h3"),
              tabs: pick('[role="tab"], .tab-btn'),
            };
          });
          for (const [kind, list] of Object.entries(titles)) {
            for (const txt of list) {
              if (/\s/.test(txt)) {
                errors.push(`[single-word] ${url} ${kind} has multiple words: "${txt}"`);
              }
            }
          }

          // 3. Zero technical jargon check
          const bodyText = await page.evaluate(() => document.body.innerText);
          const match = bodyText.match(FORBIDDEN_RE);
          if (match) {
            errors.push(`[jargon] ${url} matched forbidden term: "${match[0]}"`);
          }

          // 4. SVG chart rendering check + zero Plot warning icons
          if (r !== "datos/") {
            const svgCount = await page.locator("main svg").count();
            if (svgCount < 2) {
              errors.push(`[charts] ${url} expected >= 2 SVGs, got ${svgCount}`);
            }
          }
          const warnCount = await page.evaluate(() => {
            const icons = document.querySelectorAll('[aria-label*="Warning"], svg[aria-label*="warning"]');
            const titles = [...document.querySelectorAll("svg title")].filter((t) =>
              /warning|scale.*ordinal/i.test(t.textContent || "")
            );
            return icons.length + titles.length;
          });
          if (warnCount > 0) {
            errors.push(`[plot-warning] ${url} rendered ${warnCount} Observable Plot warning icon(s)`);
          }

          // 5. Route-specific interactive checks
          if (r === "") {
            const m2Before = await page.locator("#kpi-m2").textContent();
            await page.locator('[data-fx="fijo"]').click();
            await page.waitForTimeout(100);
            const m2After = await page.locator("#kpi-m2").textContent();
            if (!m2Before || m2Before === m2After) {
              errors.push(`[resumen] FX toggle did not update #kpi-m2 (${m2Before} -> ${m2After})`);
            }

            // Test sortable table preserves row node identity & updates aria-sort
            const firstRowBefore = await page.evaluate(() => {
              const tbody = document.getElementById("portales-tbody");
              return tbody?.rows[0]?.cells[0]?.textContent;
            });
            await page.locator("#portales-table thead th").nth(0).locator("button").click();
            const sortAttr = await page.locator("#portales-table thead th").nth(0).getAttribute("aria-sort");
            const firstRowAfter = await page.evaluate(() => {
              const tbody = document.getElementById("portales-tbody");
              return tbody?.rows[0]?.cells[0]?.textContent;
            });
            if (sortAttr !== "ascending" || firstRowBefore === firstRowAfter) {
              errors.push(`[resumen] sort failed (aria-sort=${sortAttr}, ${firstRowBefore} -> ${firstRowAfter})`);
            }

            // Global Buscar dialog
            await page.locator("#open-search-btn").click();
            const dlgOpen = await page.evaluate(() => document.getElementById("search-dialog")?.open);
            if (!dlgOpen) errors.push("[resumen] #search-dialog did not open");
            await page.locator("#global-search-input").fill("Santa Cruz");
            await page.waitForTimeout(150);
            const hitCount = await page.locator("#search-results li").count();
            if (hitCount < 1) errors.push("[resumen] global search returned 0 results for Santa Cruz");
            await page.locator("#close-search-btn").click();
          }

          if (r === "oferta/") {
            const rows = await page.locator("#registro-tbody tr").count();
            if (rows < 50) errors.push(`[oferta] expected >= 50 registered companies, got ${rows}`);
            await page.locator("#registro-tbody tr").first().click();
            const dlgOpen = await page.evaluate(() => document.getElementById("company-dialog")?.open);
            if (!dlgOpen) errors.push("[oferta] clicking company row did not open #company-dialog");
            await page.locator("#close-company-dialog").click();
          }

          if (r === "demanda/") {
            await page.locator('[data-abs="tramos"]').click();
            await page.waitForTimeout(120);
            const note = await page.locator("#abs-note").textContent();
            if (!note?.includes("demanda")) {
              errors.push(`[demanda] switching to Tramos tab did not update note`);
            }
          }

          if (r === "territorio/") {
            const deptRows = await page.locator("#depts-tbody tr").count();
            if (deptRows !== 9) errors.push(`[territorio] expected 9 departments, got ${deptRows}`);
          }

          if (r === "datos/") {
            const avisosRows = await page.locator("#cat-avisos-table tbody tr").count();
            if (avisosRows < 10) errors.push(`[datos] expected >= 10 avisos rows, got ${avisosRows}`);
            await page.locator('[data-tab="empresas"]').click();
            await page.waitForTimeout(150);
            const empRows = await page.locator("#cat-emp-table tbody tr").count();
            if (empRows < 50) errors.push(`[datos] expected >= 50 empresas rows, got ${empRows}`);
            await page.locator('[data-tab="indicadores"]').click();
            await page.waitForTimeout(150);
            const indRows = await page.locator("#cat-ind-table tbody tr").count();
            if (indRows !== 9) errors.push(`[datos] expected 9 indicadores rows, got ${indRows}`);
          }
        }
      }

      if (externalRequests.length > 0) {
        errors.push(`[${vp.name}] external network requests detected: ${externalRequests.join(", ")}`);
      }
      if (consoleErrors.length > 0) {
        errors.push(`[${vp.name}] console errors: ${consoleErrors.join(" | ")}`);
      }
      if (pageErrors.length > 0) {
        errors.push(`[${vp.name}] page errors: ${pageErrors.join(" | ")}`);
      }
      await context.close();
    }
  } finally {
    await browser.close();
    server.close();
  }

  if (errors.length > 0) {
    console.error("VERIFICATION FAILED:\n" + errors.map((e) => "  - " + e).join("\n"));
    process.exit(1);
  }
  console.log(`VERIFICATION PASSED: 5 routes x 2 viewports, 0 errors, 0 external requests, single-word & jargon checks clean (BASE_PATH=${BASE_PATH})`);
}

main();
