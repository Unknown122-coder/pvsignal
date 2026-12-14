// Wording rule (docs/05-explorer.md): reports show association, never causation or risk.
// Fails on banned phrases anywhere in the site's source text.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const BANNED = [
  [/\bcauses\b/i, "say 'reported with', not 'causes'"],
  [/\brisk of\b/i, "reports cannot estimate risk"],
  [/\bside[- ]effects? of\b/i, "say 'adverse event reported with'"],
  [/\bincidence\b(?! is| can)/i, "reports have no denominator"],
];
const root = fileURLToPath(new URL("../src/", import.meta.url));
const files = [];
(function walk(dir) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p);
    else if (/\.(astro|svelte|ts)$/.test(name) && !name.endsWith(".test.ts")) files.push(p);
  }
})(root);
let bad = 0;
for (const f of files) {
  readFileSync(f, "utf8").split("\n").forEach((line, i) => {
    if (line.includes("lint-copy: allow")) return;
    for (const [re, why] of BANNED) {
      if (re.test(line)) {
        console.log(`${relative(root, f)}:${i + 1}: ${line.trim().slice(0, 100)}  (${why})`);
        bad++;
      }
    }
  });
}
if (bad) { console.error(`${bad} wording problem(s)`); process.exit(1); }
console.log(`wording ok (${files.length} files)`);
