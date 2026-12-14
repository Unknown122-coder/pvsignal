// Copy ../data/publish/drugs into public/data/drugs before a deploy, so drug files are
// served by the site itself (lib/data.ts dataUrl). public/data is gitignored.
//   node scripts/stage-drugs.mjs
import { cpSync, existsSync, readdirSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";

const from = fileURLToPath(new URL("../../data/publish/drugs", import.meta.url));
const to = fileURLToPath(new URL("../public/data/drugs", import.meta.url));
if (!existsSync(from)) throw new Error(`no published drugs at ${from}: run pvsignal publish`);
rmSync(to, { recursive: true, force: true });
cpSync(from, to, { recursive: true });
console.log(`staged ${readdirSync(to).length} drug files in public/data/drugs`);
