"""Add up the shards of one run into one small file (and one page of text) that can be read without opening GitHub.

Run:  python3 scripts/ci/collect.py --dir ci-out --run-id 12345 --out results
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _worst(values: list) -> float:
    return max(values) if values else 0.0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="where the shard files were downloaded")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--run-url", default="")
    a = ap.parse_args(argv)

    shards = []
    for path in sorted(Path(a.dir).rglob("shard-*.json")):
        if path.name.endswith("-sessions.json"):
            continue
        shards.append(json.loads(path.read_text(encoding="utf-8")))
    if not shards:
        print("no shard files were found: the run produced nothing", file=sys.stderr)
        return 2

    steps: dict = {}
    failures = []
    for sh in shards:
        for name, d in sh.get("steps", {}).items():
            s = steps.setdefault(name, {"sessions": 0, "ok": 0, "p50_ms": [], "p95_ms": [], "errors": []})
            s["sessions"] += d.get("n", 0)
            s["ok"] += d.get("ok", 0)
            s["p50_ms"].append(d.get("p50_ms", 0))
            s["p95_ms"].append(d.get("p95_ms", 0))
            s["errors"] += d.get("errors", [])
        for f in sh.get("sessions_failed", []):
            failures.append({"shard": sh.get("shard"), **f})
    for s in steps.values():
        s["p50_ms"] = round(_worst(s["p50_ms"]), 1)
        s["p95_ms"] = round(_worst(s["p95_ms"]), 1)
        s["errors"] = s["errors"][:5]

    planned = sum(sh.get("sessions_planned", 0) for sh in shards)
    out = {
        "run": {"id": a.run_id, "url": a.run_url, "shards": len(shards), "sessions_planned": planned,
                "sessions_started": sum(sh.get("sessions_started", 0) for sh in shards),
                "sessions_signed_in": sum(sh.get("sessions_signed_in", 0) for sh in shards),
                "sessions_finished_journey": sum(sh.get("sessions_finished_journey", 0) for sh in shards),
                "sync_offset_max_s": round(_worst([sh.get("sync_offset_max_s", 0) for sh in shards]), 1),
                "poll_requests": sum(sh.get("polls", {}).get("requests", 0) for sh in shards),
                "poll_failed": sum(sh.get("polls", {}).get("failed", 0) for sh in shards),
                "server_time": shards[0].get("server_time")},
        "steps": steps,
        "backends": [{"shard": sh.get("shard"), **(sh.get("backend", {}).get("after") or {})} for sh in shards],
        "failures": failures[:40],
    }
    outdir = Path(a.out)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / f"run-{a.run_id}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    r = out["run"]
    lines = [f"# Fifty teachers on free infrastructure — run {r['id']}", "",
             f"- teachers that started a session: {r['sessions_started']}/{r['sessions_planned']}",
             f"- signed in to the school server: {r['sessions_signed_in']}/{r['sessions_planned']}",
             f"- finished the whole journey: {r['sessions_finished_journey']}/{r['sessions_planned']}",
             f"- backends: {r['shards']} (each a PostgreSQL and a stand-in school server on its own runner)",
             f"- the sessions started within {r['sync_offset_max_s']} s of the agreed moment",
             f"- each teacher asked for new messages every {shards[0].get('poll_interval_s', 3)} s" + (" (every ask went to the server)" if shards[0].get("refresh_every") else ""),
             f"- background polls: {r['poll_requests']} requests, {r['poll_failed']} failed", "",
             "| step | ok | p50 | p95 |", "|---|---|---|---|"]
    for name, s in sorted(out["steps"].items()):
        lines.append(f"| {name} | {s['ok']}/{s['sessions']} | {s['p50_ms']} ms | {s['p95_ms']} ms |")
    lines += ["", "| backend | requests | refused | p50 | p95 | p99 | slowest | of which PostgreSQL p95 |", "|---|---|---|---|---|---|---|---|"]
    for b in out["backends"]:
        lines.append(f"| {b.get('shard')} | {b.get('requests')} | {b.get('failed')} | {b.get('p50_ms')} ms | {b.get('p95_ms')} ms | {b.get('p99_ms')} ms | {b.get('max_ms')} ms | {b.get('db_p95_ms')} ms |")
    if out["failures"]:
        lines += ["", "## What broke", ""]
        for f in out["failures"][:20]:
            lines.append(f"- shard {f.get('shard')} session {f.get('index')}: {f.get('failed_steps')} {f.get('error') or ''}")
    (outdir / f"run-{a.run_id}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
