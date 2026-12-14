// Serve the built site like production, for Lighthouse and end-to-end checks:
// dist/ with the rewrites and clean URLs of vercel.json, and ../data/publish at /data.
//   node scripts/serve-dist.mjs [port]
import { createReadStream, existsSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

const here = fileURLToPath(new URL("..", import.meta.url));
const dist = join(here, "dist");
const data = join(here, "..", "data", "publish");
const port = Number(process.argv[2] ?? 4322);
const vercel = JSON.parse(readFileSync(join(here, "vercel.json"), "utf8"));
const rules = vercel.rewrites.map((r) => ({
  re: new RegExp("^" + r.source.replace(/:[a-z]+/g, "[^/]+") + "/?$"),
  to: r.destination,
}));
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".json": "application/json", ".gz": "application/octet-stream",
  ".parquet": "application/octet-stream" };

function file(root, rel) {
  const p = normalize(join(root, rel));
  if (!p.startsWith(root)) return null;
  for (const c of [p, p + ".html", join(p, "index.html")]) {
    if (existsSync(c) && statSync(c).isFile()) return c;
  }
  return null;
}

createServer((req, res) => {
  let path = decodeURIComponent((req.url ?? "/").split("?")[0]);
  let found = null;
  if (path.startsWith("/data/")) found = file(data, path.slice(6));
  else {
    const rule = rules.find((r) => r.re.test(path));
    if (rule) path = rule.to;
    found = file(dist, path);
  }
  if (!found) {
    res.writeHead(404, { "Content-Type": TYPES[".html"] });
    createReadStream(join(dist, "404.html")).pipe(res);
    return;
  }
  res.writeHead(200, { "Content-Type": TYPES[extname(found)] ?? "application/octet-stream" });
  createReadStream(found).pipe(res);
}).listen(port, () => console.log(`serving dist on http://localhost:${port}`));
