import fs from "node:fs";
import path from "node:path";

const rawUrl = (process.env.VITE_API_BASE_URL || process.env.BHARATOPS_API_BASE_URL || "")
  .trim()
  .replace(/\/+$/, "");

if (rawUrl && !/^https?:\/\/[^/\s]+/i.test(rawUrl)) {
  console.error("Invalid API base URL (VITE_API_BASE_URL / BHARATOPS_API_BASE_URL); expected an http(s) origin.");
  process.exit(1);
}

const target = path.resolve("frontend", "js", "config.js");
const content = `window.__BHARATOPS_CONFIG__ = {\n  apiBaseUrl: ${JSON.stringify(rawUrl)},\n};\n`;
fs.writeFileSync(target, content, "utf8");
console.log(`Wrote ${target} (apiBaseUrl=${rawUrl ? rawUrl : "<same-origin>"})`);
