import { t } from "../i18n.js";

// The administration's log, written for someone who is not technical: «Mona (Administration) changed class g4-a: English name from «» to «Grade 4 A»», with the time as people say it.
// The raw lines (table name, column names, JSON) stay behind a «technical details» fold for IT.
const word = (prefix, key, fallback) => { const k = prefix + key; const v = t(k); return v === k ? (fallback ?? String(key).replace(/_/g, " ")) : v; };
export const TARGETS = ["user_roles", "profiles", "classes", "subjects", "staff", "students", "class_timetable", "school_years", "announcements", "school_settings", "teacher_classes", "class_subjects", "grade_settings", "parent_students", "student_accounts", "school_map"];
export const targetName = (k) => word("au_n_", k);
const HIDDEN = new Set(["id", "code", "updated_at", "created_at", "calendar", "user_id", "teacher_id", "parent_id"]);

function show(col, v) {
  if (col === "archived_at") return v ? t("au_archived") : t("au_unarchived");
  if (v === null || v === undefined || v === "") return t("au_empty");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v).length > 80 ? String(v).slice(0, 80) + "…" : String(v);
}

// what changed, one short line each: an update is {column: [before, after]}; an addition or a removal is the row itself (only the filled, readable columns)
export function changes(r) {
  const d = r.detail || {};
  if (r.action === "update") {
    return Object.entries(d).filter(([c]) => !HIDDEN.has(c)).map(([c, v]) => Array.isArray(v) && c === "archived_at" ? word("au_f_", c) + ": " + show(c, v[1])
      : Array.isArray(v) ? t("au_change", { f: word("au_f_", c), a: show(c, v[0]), b: show(c, v[1]) }) : `${word("au_f_", c)}: ${show(c, v)}`);
  }
  if (r.action === "insert" || r.action === "delete") {
    return Object.entries(d).filter(([c, v]) => !HIDDEN.has(c) && v !== "" && v !== null && !(typeof v === "object")).slice(0, 5).map(([c, v]) => `${word("au_f_", c)}: ${show(c, v)}`);
  }
  return [];
}

// «Mona Admin (Administration) changed class g4-a»
export function sentence(r, roleName) {
  const who = (r.actor_name || "—") + (r.actor_role ? ` (${roleName(r.actor_role)})` : "");
  const special = ["reset_password", "disable_account", "enable_account", "issue_codes", "reissue_code"].includes(r.action);
  const verb = word("au_v_", r.action, r.action);
  const noun = special ? "" : targetName(r.target);
  const label = r.label || r.key || "";
  return t("au_line", { who, verb, noun: noun ? " " + noun : "", label: label ? ": " + label : "" });
}

// «24 Dec, 10:15» in the language of the program (the server writes UTC; the person reads local time)
export function when(at) {
  const d = new Date(at);
  if (Number.isNaN(+d)) return String(at || "");
  return d.toLocaleString(document.documentElement.lang === "ar" ? "ar-EG" : "en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
