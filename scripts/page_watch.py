"""What every browser check script needs and none should repeat: say what the browser says while the script runs, wait for the app to be ready (not for a fixed pause),
and show how long it took. On a slow machine a check can fail at its first wait; with these lines the log says WHY (a JavaScript error, a module that did not load, a 4xx from the
app) instead of nothing, and the timings show whether the machine is just slow.
    from page_watch import watch, open_app, done"""
import os
import sys
import time

T0 = time.perf_counter()
SLOW = 3 if os.environ.get("CI") else 1            # the runner is several times slower than a normal machine: its waits are longer, never the checks themselves


def watch(pg, errors: list | None = None, label: str = "", ignore: tuple = ()) -> list:
    """Prints (and collects) the page errors, console errors, failed requests and 4xx/5xx answers of this page as they happen."""
    errors = errors if errors is not None else []
    tag = f"[{label}] " if label else ""

    def note(kind: str, text: str, keep: bool = True):
        print(f"{tag}{kind} {text}", flush=True)
        if keep and not any(i in text for i in ignore):         # (shown in the log either way; what a script's own checks count is up to it)
            errors.append(text)
    pg.on("pageerror", lambda e: note("PAGEERROR", str(e)))
    pg.on("console", lambda m: note("CONSOLE", m.text) if m.type == "error" else None)
    pg.on("requestfailed", lambda r: note("REQFAILED", f"{r.url} {r.failure}", keep=False))
    pg.on("response", lambda r: note("HTTP", f"{r.status} {r.url}", keep=False) if r.status >= 400 else None)
    pg.set_default_timeout(30000 * SLOW)
    return errors


def open_app(pg, base: str, url: str = "/") -> float:
    """Opens the app and waits until its shell is drawn and the first page has rendered (the app sets body[data-booted]). A hash set before that renders nothing, so scripts go
    on only after this. Returns the seconds it took, and prints them."""
    t = time.perf_counter()
    pg.goto(base + url)
    pg.wait_for_selector("body[data-booted]", state="attached")
    took = time.perf_counter() - t
    print(f"boot {took:.1f}s", flush=True)
    return took


def done(name: str, bad: list, errors: list | None = None) -> None:
    """The last line of a script: ok or what failed, with the browser's own errors and the time it took."""
    took = time.perf_counter() - T0
    if bad:
        print("\n".join(bad), flush=True)
        for e in errors or []:
            print("BROWSER", e, flush=True)
    print(f"{name} {'ok' if not bad else 'FAILED'} ({took:.0f}s)", flush=True)
    sys.exit(1 if bad else 0)
