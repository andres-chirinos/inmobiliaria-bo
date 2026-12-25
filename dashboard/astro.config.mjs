import { defineConfig } from "astro/config";

const site = process.env.SITE_URL || "https://andres-chirinos.github.io";
const rawBase = process.env.BASE_PATH || "/";
const base = rawBase.endsWith("/") ? rawBase : `${rawBase}/`;

export default defineConfig({
  site,
  base,
  output: "static",
  trailingSlash: "always",
  build: {
    assets: "_assets",
  },
});
