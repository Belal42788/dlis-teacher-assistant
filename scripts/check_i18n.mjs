// Fails if a word used on screen is missing in Arabic or English.
// Run it with  sh scripts/check_i18n.sh  (that makes the .mjs copies of the two word files that this script reads).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import en from "../app/web/js/i18n_en.mjs";
import ar from "../app/web/js/i18n_ar.mjs";
const STR = { en, ar };

const root = fileURLToPath(new URL("../app/web/js/", import.meta.url));
const files = [];
(function walk(d) { for (const f of fs.readdirSync(d, { withFileTypes: true })) f.isDirectory() ? walk(path.join(d, f.name)) : f.name.endsWith(".js") && files.push(path.join(d, f.name)); })(root);
const used = new Set();
const patterns = [];   // keys built at run time: t(`qt_${k}`), word("au_n_", k) -- every dictionary key of that shape counts as used
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
// path.basename, not a "/i18n" test on the whole path: on Windows the paths have backslashes, so i18n.js itself was
// scanned there and the t("key", ...) in its comment was reported missing.
for (const f of files.filter((x) => !/^i18n(_en|_ar)?\.js$/.test(path.basename(x)))) {
  const src = fs.readFileSync(f, "utf8");
  for (const m of src.matchAll(/"(err_[a-z_]+)"/g)) used.add(m[1]);
  for (const m of src.matchAll(/(?<![\w.])word\("([A-Za-z0-9_]+)"/g)) patterns.push(new RegExp(`^${esc(m[1])}.+$`));
  // Every t(...) / hasKey(...): look at its first argument only, and take the string or template in value
  // position -- t("key"), both branches of t(cond ? "a" : "b"), t(x || "a"), t(`qt_${k}`).
  // A string compared against (k === "break" ? ...) is a value, not a key, so it is skipped.
  for (const m of src.matchAll(/(?<![\w.])(?:t|hasKey)\(/g)) {
    let i = m.index + m[0].length, depth = 1, arg = "";
    for (; i < src.length && depth; i++) {
      const c = src[i];
      if (c === '"' || c === "`") {   // copy a whole string/template, so quotes inside ${...} are not read as keys
        let j = i + 1;
        while (j < src.length && src[j] !== c) { if (src[j] === "\\") j++; j++; }
        arg += src.slice(i, j + 1); i = j;
      } else if (c === "(" || c === "[" || c === "{") { depth++; arg += c; }
      else if (c === ")" || c === "]" || c === "}") { if (--depth) arg += c; }
      else if (c === "," && depth === 1) break;   // the rest is {placeholders}, not keys
      else arg += c;
    }
    arg = arg.replace(/\$\{[^}]*\}/g, "${}");   // t(`cl_role_${r || "none"}`): the "none" inside is not a key
    for (const s of arg.matchAll(/(===|!==|==|!=|\?|:|\|\||&&|\(|,|\{)\s*(?:"([A-Za-z0-9_ ]+)"|`([^`]*)`)/g)) {
      if (s[1].includes("=")) continue;
      if (s[2] !== undefined) used.add(s[2]);
      else if (!s[3].includes("${")) used.add(s[3]);
      else patterns.push(new RegExp(`^${s[3].split(/\$\{[^}]*\}/).map(esc).join(".+")}$`));
    }
    const bare = arg.trim().match(/^(?:"([A-Za-z0-9_ ]+)"|`([^`]*)`)$/);   // t("key") with nothing before the string
    if (bare) bare[1] !== undefined ? used.add(bare[1]) : bare[2].includes("${")
      ? patterns.push(new RegExp(`^${bare[2].split(/\$\{[^}]*\}/).map(esc).join(".+")}$`)) : used.add(bare[2]);
  }
}
for (const k of ["Behavior","Attendance","Classwork","Homework","Quiz Score"]) used.add(`gm_${k}`);   // grade module names come from the server data
let bad = 0;
for (const p of patterns) {
  const hit = [...Object.keys(STR.en), ...Object.keys(STR.ar)].filter((k) => p.test(k));
  if (!hit.length) { console.log(`MISSING pattern: ${p}`); bad++; }
  for (const k of hit) used.add(k);
}
for (const k of used) for (const l of ["en", "ar"]) if (!(k in STR[l])) { console.log(`MISSING ${l}: ${k}`); bad++; }
for (const k of Object.keys(STR.en)) if (!(k in STR.ar)) { console.log(`only in en: ${k}`); bad++; }
for (const k of Object.keys(STR.ar)) if (!(k in STR.en)) { console.log(`only in ar: ${k}`); bad++; }
const unused = Object.keys(STR.en).filter((k) => !used.has(k));
console.log(`${used.size} keys used, ${bad} problems, ${unused.length} unused: ${unused.join(" ")}`);
process.exit(bad ? 1 : 0);
