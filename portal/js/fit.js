// A conversation fills the page under the top bar: the messages scroll inside it, the page itself does not,
// so the writing box is always on the screen (on a phone the keyboard pushes it up instead of covering it).
// Returns a function that lets the conversation go back to its own height.
export function fitChat(pane, log) {
  const fit = () => {
    if (!pane.isConnected) return;
    const vv = window.visualViewport, vh = vv ? vv.height : innerHeight, bar = document.querySelector(".sticky")?.offsetHeight || 0;
    const phone = matchMedia("(max-width: 720px)").matches;
    pane.classList.add("fitted");
    pane.style.height = Math.max(phone ? 240 : 420, vh - bar - (phone ? 10 : 28)) + "px";
    window.scrollTo(0, Math.max(0, pane.getBoundingClientRect().top + window.scrollY - bar - (phone ? 4 : 12)));
    log.scrollTop = log.scrollHeight;
  };
  requestAnimationFrame(fit); setTimeout(fit, 250);
  window.visualViewport?.addEventListener("resize", fit); window.addEventListener("resize", fit);
  return () => { window.visualViewport?.removeEventListener("resize", fit); window.removeEventListener("resize", fit); pane.style.height = ""; pane.classList.remove("fitted"); };
}
