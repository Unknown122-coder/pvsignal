// @ts-check
import { createReadStream, existsSync, statSync } from "node:fs";
import { join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "astro/config";
import svelte from "@astrojs/svelte";

const here = fileURLToPath(new URL(".", import.meta.url));
const publishDir = resolve(here, "../data/publish");

// Client-rendered templates: /drug/<slug>, /drug/<slug>/<event>, /event/<event>.
// Production uses the same rules in vercel.json.
export const rewrite = (/** @type {string} */ path) => {
  const parts = (path.split("?")[0] ?? "").split("/").filter(Boolean);
  if (parts[0] === "drug" && parts.length === 2) return "/drug/";
  if (parts[0] === "drug" && parts.length === 3) return "/pair/";
  if (parts[0] === "event" && parts.length === 2) return "/event/";
  return null;
};

/** Local only (dev and preview): serve ../data/publish at /data and apply the template rewrites. */
function devData() {
  return {
    name: "pvsignal-dev-data",
    /** @param {import("vite").ViteDevServer} server */
    configureServer(server) {
      server.middlewares.use(serve);
    },
    /** @param {import("vite").PreviewServer} server */
    configurePreviewServer(server) {
      server.middlewares.use(serve);
    },
  };
}

/**
 * @param {import("node:http").IncomingMessage} req
 * @param {import("node:http").ServerResponse} res
 * @param {() => void} next
 */
function serve(req, res, next) {
  const url = req.url ?? "/";
  if (url.startsWith("/data/")) {
    const rel = normalize(decodeURIComponent(url.slice(6).split("?")[0] ?? ""));
    const file = join(publishDir, rel);
    if (!file.startsWith(publishDir) || !existsSync(file) || !statSync(file).isFile()) {
      res.statusCode = 404;
      res.end("not found");
      return;
    }
    const type = file.endsWith(".json") ? "application/json" : "application/octet-stream";
    res.setHeader("Content-Type", type);
    createReadStream(file).pipe(res);
    return;
  }
  const target = rewrite(url);
  if (target) req.url = target;
  next();
}

export default defineConfig({
  site: "https://pvsignal.vercel.app",
  output: "static",
  devToolbar: { enabled: false },
  // Keep source line breaks as spaces: compression joins text to {expressions} across lines.
  compressHTML: false,
  trailingSlash: "ignore",
  integrations: [svelte()],
  vite: { plugins: [devData()] },
});
