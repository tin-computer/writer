// Screenshot a diagram SVG from Tin's checker (tin-lite: node scripts/check_diagram.mjs check X.mmd --out DIR) at 2x in Chromium,
// where its embedded Geist fonts load. GitHub blocks fonts inside a served SVG, so the README shows these PNGs.
// usage: node render.mjs DIR/dark.svg finetuning-dark.png   (run where playwright is installed)
import { chromium } from "playwright";
import { readFileSync } from "node:fs";
const [src, out] = process.argv.slice(2);
const svg = readFileSync(src, "utf8");
const [, , w, h] = svg.match(/viewBox="([-\d.]+) ([-\d.]+) ([\d.]+) ([\d.]+)"/).slice(1).map(Number);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: Math.ceil(w), height: Math.ceil(h) }, deviceScaleFactor: 2 });
await page.setContent(`<!doctype html><style>html,body{margin:0}svg{display:block}</style>${svg}`);
await page.evaluate(async () => { await document.fonts.ready; });
const families = await page.evaluate(() => [...document.fonts].filter(f => f.status === "loaded").map(f => f.family + " " + f.weight));
await page.locator("svg").first().screenshot({ path: out });
console.log(out, w, h, families.join(", "));
await browser.close();
