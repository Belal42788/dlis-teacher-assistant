// «Online now»: each person chooses if he shows when he is online (on until he turns it off). Who shows sees the other side's too; who hides sees nobody's.
// The server says only yes or no, and only for the other side of a conversation the person is part of (schema.sql part 37).
// A server without that part answers with an error: then there is no switch and nothing is shown.
import { h, t, api, me } from "./core.js";

export const P = { shown: false, ready: false };
let timer = 0;

async function ping(shown) {
  try { const r = await api("POST", "/rest/v1/rpc/presence_ping", { p_shown: shown }); P.shown = r === true; P.ready = true; }
  catch { /* no server part yet, or no network: the last answer stays */ }
  return P.shown;
}
export function startPresence() {
  stopPresence(); P.ready = false; P.shown = false;
  ping(null);
  timer = setInterval(() => { if (!document.hidden && me()) ping(null); }, 45000);
}
export function stopPresence() { clearInterval(timer); timer = 0; P.shown = false; P.ready = false; }
export async function otherOnline(threadId) {
  if (!P.ready || !P.shown) return false;
  try { return (await api("POST", "/rest/v1/rpc/other_side_online", { p_thread: threadId })) === true; } catch { return false; }
}
// the small line «online now» in a conversation's top bar: it looks now and then while the conversation is open
export function onlineLine(threadId, isOpen) {
  const line = h("small", { class: "online", hidden: true, "aria-live": "polite" }, h("i", {}), t("onlineNow"));
  const look = async () => { if (!isOpen()) return clearInterval(tm); line.hidden = !(await otherOnline(threadId)); };
  const tm = setInterval(look, 20000); setTimeout(look, 0);          // the first look after the line is on the page
  return line;
}
// the switch, at the top of the list of conversations
export function presenceSwitch() {
  if (!P.ready) return null;
  const box = h("input", { type: "checkbox", checked: P.shown, onchange: async () => { box.disabled = true; box.checked = await ping(box.checked); box.disabled = false; } });
  return h("label", { class: "sw" }, box, h("span", {}, h("b", {}, t("presenceSwitch")), h("small", {}, t("presenceHint"))));
}
