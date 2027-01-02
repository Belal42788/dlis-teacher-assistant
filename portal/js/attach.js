"use strict";
// A picture or a PDF in a message (the same for the family's chat and the teacher's). A picture is made smaller on the phone before it goes (a camera picture is several MB; the school
// server keeps little), a PDF goes as it is. 5 MB at most. The files are private: a blob is fetched with the sign-in and only when the message is opened.
import { h, icon, t, api, newId, uploadFile, fetchObject, toast } from "./core.js";

export const MAX_BYTES = 5 * 1024 * 1024, MAX_SIDE = 1600;
const fail = (code) => Object.assign(new Error(code), { attach: code });

// file -> { blob, name, ext, type }, or an error with .attach = "type" | "big"
export async function prepare(file) {
  const isPdf = file.type === "application/pdf" || /\.pdf$/i.test(file.name || "");
  const isImg = /^image\/(png|jpe?g|webp|heic|heif)$/i.test(file.type || "") || /\.(png|jpe?g|webp|heic|heif)$/i.test(file.name || "");
  if (isPdf) { if (file.size > MAX_BYTES) throw fail("big"); return { blob: file, name: cut(file.name, "document.pdf"), ext: "pdf", type: "application/pdf" }; }
  if (!isImg) throw fail("type");
  let bmp;
  try { bmp = await createImageBitmap(file); } catch { throw fail("type"); }           // a file that is not really a picture does not open
  const k = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height)), w = Math.max(1, Math.round(bmp.width * k)), hh = Math.max(1, Math.round(bmp.height * k));
  const cv = document.createElement("canvas"); cv.width = w; cv.height = hh;
  const cx = cv.getContext("2d"); cx.fillStyle = "#fff"; cx.fillRect(0, 0, w, hh); cx.drawImage(bmp, 0, 0, w, hh); bmp.close && bmp.close();
  const blob = await new Promise((ok) => cv.toBlob(ok, "image/jpeg", 0.82));
  if (!blob) throw fail("type");
  if (blob.size > MAX_BYTES) throw fail("big");
  return { blob, name: cut((file.name || "photo").replace(/\.[^.]*$/, "") + ".jpg", "photo.jpg"), ext: "jpg", type: "image/jpeg" };
}
const cut = (n, dflt) => String(n || dflt).replace(/[\r\n]+/g, " ").trim().slice(-100) || dflt;

// The pick button and the little chip that shows the chosen file. get() is the prepared file (or null); clear() forgets it.
export function attachPicker() {
  let picked = null;
  const input = h("input", { type: "file", accept: "image/*,application/pdf,.pdf", hidden: true, "aria-hidden": "true", tabindex: "-1" });
  const chip = h("div", { class: "att-chip", hidden: true });
  const btn = h("button", { type: "button", class: "btn ghost icon att-btn", "aria-label": t("attachBtn"), title: t("attachBtn"), onclick: () => input.click() }, icon("clip"));
  const show = () => {
    chip.hidden = !picked; chip.replaceChildren();
    if (picked) chip.append(icon("clip"), h("span", { class: "att-name", dir: "auto" }, picked.name), h("button", { type: "button", class: "btn ghost small", "aria-label": t("attachRemove"), onclick: () => { picked = null; input.value = ""; show(); } }, "✕"));
  };
  input.addEventListener("change", async () => {
    const f = input.files && input.files[0]; input.value = ""; if (!f) return;
    try { picked = await prepare(f); show(); }
    catch (e) { picked = null; show(); toast(e.attach === "big" ? t("attachBig") : t("attachType"), true); }
  });
  return { button: btn, input, chip, get: () => picked, clear: () => { picked = null; input.value = ""; show(); } };
}

// Sends the file to the server and gives the path the message will carry. Tried once: a second try of the same message reuses the path.
export async function sendFile(threadId, p) {
  const path = `${threadId}/${newId()}.${p.ext}`;
  await uploadFile("chat", path, new File([p.blob], "x." + p.ext, { type: p.type }));
  return path;
}

// What a message shows for its file: a small picture, or a button for a PDF. Nothing is fetched until the reader taps it (a pile of pictures does not load at once).
const urls = new Map();
const open = async (path) => {
  if (!urls.has(path)) urls.set(path, URL.createObjectURL(await fetchObject("chat", path)));
  return urls.get(path);
};
export function attachmentNode(m) {
  if (!m.attachment_path) return null;
  const path = m.attachment_path, name = m.attachment_name || "", pdf = /\.pdf$/i.test(path);
  if (m.pending || String(m.id || "").startsWith("tmp")) return h("div", { class: "att-file" }, icon("clip"), h("span", { dir: "auto" }, name));
  const btn = h("button", { type: "button", class: "att-file", onclick: async () => {
    btn.disabled = true;
    try { const u = await open(path); if (pdf) window.open(u, "_blank", "noopener"); else { btn.replaceWith(pic(u)); } }
    catch { toast(t("attachFail"), true); }
    btn.disabled = false;
  } }, icon(pdf ? "file" : "clip"), h("span", { dir: "auto" }, name || t("attachOpen")), h("small", {}, pdf ? t("attachPdf") : t("attachShow")));
  return btn;
}
const pic = (u) => h("a", { class: "att-pic", href: u, target: "_blank", rel: "noopener" }, h("img", { src: u, alt: "" }));

// The messages are asked for WITH their file columns. A school server that has not had the newest schema yet does not know them and answers «bad request»: then the page asks without
// them (and remembers it), so the conversations keep working until the server is updated.
let known = true;
export const withFile = async (select) => {
  const cols = (on) => select.replace("body,", on ? "body,attachment_path,attachment_name," : "body,");
  if (known) {
    try { return await api("GET", cols(true)); }
    catch (e) { if (e.status !== 400) throw e; known = false; }
  }
  return api("GET", cols(false));
};
