import { h, icon, toast, passBox } from "../dom.js";
import { roomLabel } from "../labels.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";
import { confirmBox } from "../dom.js";

// Settings > School server: connect to the school's free Supabase server and sign in (the password is never saved).
function codesBox() {
  const res = h("p", { class: "small" });
  return h("div", {}, h("hr"), h("h3", {}, t("cd_title")), h("p", { class: "muted" }, t("cd_lead")),
    h("button", { class: "btn primary", onClick: () => guarded(async () => {
      res.textContent = t("cl_testing");
      let r; try { r = await api.post("/api/codes/prepare", {}); } catch (e) { res.textContent = ""; throw e; }
      res.replaceChildren(`${t("cd_done", { n: r.new, total: r.total })}${r.moved?.length ? " " + t("cd_moved", { n: r.moved.length }) + " (" + r.moved.map((x) => x.name).slice(0, 8).join("، ") + ")" : ""}${r.removed_old ? " " + t("cd_removed_old", { n: r.removed_old }) : ""}${r.old_in_use ? " " + t("cd_old_in_use", { n: r.old_in_use }) : ""} `, h("button", { class: "btn small", onClick: () => guarded(() => api.post("/api/open", { path: r.path })) }, icon("file"), t("cd_open")));
    }) }, icon("file"), t("cd_make")), res, reissueBox());
}

// One student whose parent code is used up or lost: a new code for that student only (the old one stops working, the linked parents stay).
function reissueBox() {
  const res = h("p", { class: "small" });
  const pick = h("select", { "aria-label": t("cd_re_pick") }, h("option", { value: "" }, t("cd_re_pick")));
  const rooms = {};
  Promise.all([api.get("/api/students/all"), api.get("/api/structure").catch(() => ({ rooms: [] }))]).then(([o, st]) => {
    for (const r of st.rooms || []) rooms[r.id] = roomLabel(r.id);
    pick.append(...o.students.map((x) => h("option", { value: JSON.stringify([x.room_id, x.ar]) }, `${x.ar} — ${x.en} — ${rooms[x.room_id] || x.room_id}`)));      // the class and the English name tell two students with the same name apart
  }).catch(() => {});
  return h("div", { style: { marginTop: "1rem" } }, h("h4", {}, t("cd_re_title")), h("p", { class: "muted small" }, t("cd_re_hint")),
    h("div", { class: "row" }, pick, h("button", { class: "btn", onClick: () => guarded(async () => {
      if (!pick.value) return res.replaceChildren(t("cd_re_pick"));
      const [room_id, name] = JSON.parse(pick.value);
      if (!(await confirmBox(t("cd_re_confirm", { name, cls: rooms[room_id] || room_id }), { okLabel: t("cd_re_go"), danger: true }))) return;
      const r = await api.post("/api/codes/reissue", { room_id, name });
      res.replaceChildren(t("cd_re_done", { name: r.name }), " ", h("b", { class: "dir-ltr" }, r.code));
    }) }, icon("file"), t("cd_re_go"))), res);
}

// Administration: one account for every teacher whose name is in the class timetables. The sheet with the first passwords is made once (they are not kept anywhere else).
function teachersBox() {
  const res = h("p", { class: "small" });
  const domain = h("input", { type: "text", dir: "ltr", placeholder: "school.com", "aria-label": t("ta_domain"), style: { maxWidth: "14rem" } });
  api.get("/api/teacher-accounts").then((o) => { if (!domain.value) domain.value = o.domain || ""; }).catch(() => {});
  async function make() {
    const o = await guarded(() => api.get("/api/teacher-accounts"));
    if (!o) return;
    const todo = o.teachers.filter((x) => !x.has_account).length;
    if (!o.teachers.length) return res.replaceChildren(t("ta_none"));
    if (!todo) return res.replaceChildren(t("ta_all_have", { n: o.teachers.length }));
    if (!(await confirmBox(t("ta_confirm", { n: todo, domain: domain.value.trim() }), { okLabel: t("ta_go") }))) return;
    res.textContent = t("cl_testing");
    const r = await guarded(() => api.post("/api/teacher-accounts", { domain: domain.value.trim() }));
    if (!r) return res.replaceChildren("");
    const notes = [t("ta_done", { n: r.created })];
    if (r.skipped.length) notes.push(t("ta_skipped", { names: r.skipped.map((x) => x.name).join("، ") }));
    if (r.unmarked && r.unmarked.length) notes.push(t("ta_unmarked", { names: r.unmarked.join("، ") }));
    if (r.left) notes.push(t("ta_left", { n: r.left }));
    res.replaceChildren(notes.join(" "), " ", r.path ? h("button", { class: "btn small", onClick: () => guarded(() => api.post("/api/open", { path: r.path })) }, icon("file"), t("ta_open")) : "");
  }
  return h("div", {}, h("hr"), h("h3", {}, t("ta_title")), h("p", { class: "muted" }, t("ta_lead")),
    h("div", { class: "row" }, h("label", { class: "field" }, h("span", { class: "label" }, t("ta_domain")), domain), h("button", { class: "btn primary", onClick: make }, icon("user"), t("ta_make"))), res);
}

// The administration links a parent (by the email they signed up with) to a student, or removes a link.
function linksBox() {
  const list = h("div", {}), cls = h("select", { "aria-label": t("lk_class") }, h("option", { value: "" }, t("lk_pick_class")));
  Promise.all([api.get("/api/results/admin/classes"), api.get("/api/structure")]).then(([o, st]) => cls.append(...o.classes.map((id) => {
    const r = st.rooms.find((x) => x.id === id); return h("option", { value: id }, r ? roomLabel(r, st) : id);
  }))).catch(() => {});
  const draw = (d) => list.replaceChildren(...d.students.map((s) => {
    const mail = h("input", { type: "email", dir: "ltr", placeholder: t("lk_email"), "aria-label": `${s.name} — ${t("lk_email")}`, style: { minWidth: "14rem" } });
    const done = (r) => { draw(r); };
    const who = (p, account) => h("span", { class: "chip on", style: { marginInlineEnd: ".3rem" } }, p.email || p.id.slice(0, 8), " ",
      h("button", { class: "linklike", "aria-label": t("remove"), onClick: () => guarded(async () => { if (await confirmBox(t("lk_remove_confirm", { name: s.name, who: p.email || p.id.slice(0, 8) }), { danger: true, okLabel: t("remove") })) done(await api.post("/api/links/remove", { student_code: s.code, user_id: p.id, account })); }) }, "✕"));
    return h("div", { class: "panel", style: { marginBottom: ".5rem" } }, h("b", {}, s.name),
      h("div", { class: "small" }, s.parents.length ? s.parents.map((p) => who(p, false)) : h("span", { class: "muted" }, t("lk_no_parents")),
        s.account ? [" · ", t("lk_student_acct"), " ", who(s.account, true)] : null),
      h("div", { class: "row", style: { marginTop: ".4rem" } }, mail, h("button", { class: "btn small", onClick: () => guarded(async () => { if (!mail.value.trim()) { mail.focus(); return; } done(await api.post("/api/links/add", { student_code: s.code, email: mail.value })); toast(t("lk_added")); }) }, icon("plus"), t("lk_add"))));
  }));
  cls.addEventListener("change", () => { if (!cls.value) return list.replaceChildren(); guarded(async () => draw(await api.get(`/api/links?class=${encodeURIComponent(cls.value)}`))); });
  return h("div", { class: "panel" }, h("h3", {}, t("lk_title")), h("p", { class: "muted small" }, t("lk_lead")), cls, list);
}

function backupBox() {
  const res = h("p", { class: "small" });
  return h("div", {}, h("hr"), h("h3", {}, t("bk_srv_title")), h("p", { class: "muted" }, t("bk_srv_lead")),
    h("button", { class: "btn", onClick: () => guarded(async () => {
      res.textContent = t("cl_testing");
      let r; try { r = await api.post("/api/cloud/backup", {}); } catch (e) { res.textContent = ""; throw e; }
      const open = h("button", { class: "btn small", onClick: () => guarded(() => api.post("/api/open", { path: r.path, folder: true })) }, icon("folder"), t("d_open_folder"));
      const rows = Object.values(r.counts).reduce((a, b) => a + b, 0);
      res.replaceChildren(h("div", { class: "banner " + (r.complete ? "ok" : "warn") }, icon(r.complete ? "check" : "warn"), h("div", {},
        r.complete ? t("bk_srv_ok", { tables: r.tables, n: rows }) : t("bk_srv_warn", { tables: r.tables, n: rows }),
        r.via === "rest" ? h("div", { class: "small" }, t("bk_srv_old")) : (!r.complete ? h("div", { class: "small" }, t("bk_srv_changed")) : null),
        r.storage_files ? h("div", { class: "small muted" }, t("bk_srv_files", { n: r.storage_files })) : null, h("div", { style: { marginTop: ".4rem" } }, open))));
    }) }, icon("file"), t("bk_srv_make")), res);
}

export function cloudPanel() {
  const box = h("div", { class: "panel" });
  const out = h("p", { class: "small", style: { marginTop: ".6rem" } });
  const roleName = (r) => t(`cl_role_${r || "none"}`);
  // administration only: the server's address and key, and the school code that teachers type once
  function adminBox(c) {
    const url = h("input", { type: "url", dir: "ltr", value: c.url, placeholder: "https://xxxx.supabase.co", required: true, "data-label": t("cl_url") });
    const key = h("input", { type: "password", dir: "ltr", placeholder: c.key_set ? "••••••••" : "anon public key", "data-label": t("cl_key"), ...(c.key_set ? {} : { required: true }) });
    const school = h("input", { type: "text", value: c.school, placeholder: t("cl_school_ph") });
    const code = h("textarea", { rows: 3, readonly: true, dir: "ltr", class: "mono" });
    return h("details", { class: "fold", "data-form": "", open: false }, h("summary", {}, t("cl_admin")), h("p", { class: "muted small" }, t("cl_admin_lead")),
      h("label", { class: "field" }, h("span", { class: "label" }, t("cl_school")), school),
      h("label", { class: "field" }, h("span", { class: "label" }, t("cl_url")), url),
      h("label", { class: "field" }, h("span", { class: "label" }, t("cl_key")), key),
      h("div", { class: "row" },
        h("button", { class: "btn", "data-check": "", onClick: () => guarded(async () => { await api.put("/api/cloud", { url: url.value, key: key.value, school: school.value }); out.textContent = t("saved"); await draw(); }) }, icon("check"), t("save")),
        c.signed_in && c.role === "admin" ? h("button", { class: "btn primary", onClick: () => guarded(async () => { const r = await api.post("/api/cloud/code", {}); code.value = r.code; code.select(); }) }, icon("file"), t("cl_code_make")) : null),
      h("p", { class: "muted small" }, t("cl_code_hint")), code);
  }
  async function draw() {
    const c = await api.get("/api/cloud");
    window.dispatchEvent(new CustomEvent("dlis-net", { detail: c }));   // keeps the top chip in step
    const email = h("input", { type: "email", dir: "ltr", value: c.email, required: true, "data-label": t("cl_email") });
    const pass = h("input", { type: "password", dir: "ltr", required: true, "data-label": t("cl_pass") });
    for (const inp of [email, pass]) inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); box.querySelector("button.btn.primary")?.click(); } });      // Enter signs in, like the button
    const code = h("input", { type: "text", dir: "ltr", placeholder: "DLIS-…", required: true, "data-label": t("cl_code") });
    const admin = c.role === "admin";
    if (!c.configured) {
      box.replaceChildren(h("h3", {}, t("cl_title")), h("p", { class: "muted" }, t("cl_join_lead")),
        h("label", { class: "field" }, h("span", { class: "label" }, t("cl_code")), code),
        h("button", { class: "btn primary", onClick: () => guarded(async () => { await api.post("/api/cloud/join", { code: code.value }); out.textContent = ""; await draw(); }) }, icon("check"), t("cl_join")),
        h("hr"), adminBox(c), out);
      return;
    }
    box.replaceChildren(h("h3", {}, t("cl_title")), h("p", { class: `cl-state${c.signed_in ? " on" : ""}`, role: "status" }, c.signed_in ? `● ${t("net_online")}` : `○ ${t("net_offline")}`), c.school ? h("p", {}, icon("user"), " ", h("b", {}, c.school)) : null,
      c.host ? h("p", { class: "muted", dir: "ltr" }, `${t("cl_url")}: ${c.host}`) : null,
      c.signed_in
        ? h("div", {}, h("p", {}, icon("user"), " ", h("b", {}, c.email), " · ", roleName(c.role)),
            h("div", { class: "row" },
              h("button", { class: "btn", onClick: () => guarded(async () => { out.textContent = t("cl_testing"); try { const r = await api.post("/api/cloud/test", {}); out.textContent = `${t("cl_ok")} · ${roleName(r.role)}`; } catch (e) { out.textContent = ""; await draw(); throw e; } }) }, icon("check"), t("cl_test")),
              h("button", { class: "btn ghost", onClick: () => guarded(async () => { await api.post("/api/cloud/logout", {}); out.textContent = ""; await draw(); }) }, t("cl_logout"))))
        : h("div", {}, h("label", { class: "field" }, h("span", { class: "label" }, t("cl_email")), email), h("label", { class: "field" }, h("span", { class: "label" }, t("cl_pass")), passBox(pass)), h("p", { class: "muted small" }, t("cl_forgot")),
            h("div", { class: "row" },
              h("button", { class: "btn primary", onClick: () => guarded(async () => { out.textContent = t("cl_testing"); try { await api.post("/api/cloud/login", { email: email.value, password: pass.value }); } catch (e) { out.textContent = ""; throw e; } out.textContent = ""; await draw(); }) }, t("cl_login")),
              h("button", { class: "btn ghost", onClick: () => guarded(async () => { if (await confirmBox(t("cl_forget_confirm"), { okLabel: t("cl_forget"), danger: true })) { await api.post("/api/cloud/forget", {}); await draw(); } }) }, t("cl_forget")))),
      admin ? h("div", {}, h("hr"), adminBox(c)) : null,
      admin ? codesBox() : null,
      admin ? teachersBox() : null,
      admin ? linksBox() : null,
      admin ? backupBox() : null,
      out);
  }
  guarded(draw);
  return box;
}
