import { h, icon, toast } from "../dom.js";
import { api, guarded } from "../api.js";
import { t } from "../i18n.js";

// What a class screen says when it cannot open: the real missing piece, with the way to fix it
// (no classes yet → the Classes page; classes but no trimester dates → the Calendar page).
// A teacher connected to a school cannot type the dates (the administration owns them), so for him the way out is to get them from the school, or to know whom to ask.
export function needBanner(hasRooms) {
  const box = h("div", { class: "banner warn" }, icon("warn"), h("div", {},
    hasRooms ? t("calendar_missing") : t("d_need_rooms"), " ",
    h("a", { href: hasRooms ? "#/calendar" : "#/classes" }, hasRooms ? t("set_calendar") : t("nav_classes"))));
  if (hasRooms) {
    api.get("/api/cloud").then((c) => {
      if (!c.managed) return;
      box.replaceChildren(icon("warn"), h("div", {}, t("sm_cal_missing"), " ",
        h("button", { class: "btn small", type: "button", onClick: (e) => guarded(async () => {
          e.currentTarget.disabled = true;
          try { await api.post("/api/school-calendar/pull", {}); } finally { e.currentTarget.disabled = false; }
          toast(t("sn_done"));
          location.reload();
        }) }, icon("download"), t("cal_pull"))));
    }).catch(() => {});
  }
  return box;
}
