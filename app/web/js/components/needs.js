import { h, icon } from "../dom.js";
import { t } from "../i18n.js";

// What a class screen says when it cannot open: the real missing piece, with the way to fix it
// (no classes yet → the Classes page; classes but no trimester dates → the Calendar page).
export function needBanner(hasRooms) {
  return h("div", { class: "banner warn" }, icon("warn"), h("div", {},
    hasRooms ? t("calendar_missing") : t("d_need_rooms"), " ",
    h("a", { href: hasRooms ? "#/calendar" : "#/classes" }, hasRooms ? t("set_calendar") : t("nav_classes"))));
}
