"""A backup of the school server that can be PROVEN: every table, page by page, in one zip with a manifest (rows and a fingerprint for each table).
The zip is read back and checked before anyone is told "done". A restore file (SQL) can be made from it and was tested on an empty database.

Two ways to read the server:
  rpc  - the administration's own functions (admin_backup_counts / admin_backup_page in schema.sql) read EVERY row, whatever the row rules say. This is the proof.
  rest - only for a server whose schema.sql has not been run yet: it reads what the administration account may read. It is honest about it: `complete` is False."""
from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime
from pathlib import Path

from .errors import AppError

FORMAT = 1
PAGE = 1000

# Every table of server_setup/schema.sql (a test keeps this list and the file in step). Only used by the "rest" way; the "rpc" way asks the server which tables it has.
REST_TABLES = (
    "profiles", "user_roles", "announcements", "students", "parent_students", "student_accounts", "grades", "publications", "week_plans", "activation_codes",
    "claim_attempts", "teacher_status", "teacher_classes", "threads", "messages", "thread_reads", "message_reports", "class_timetable", "results", "results_release",
    "school_settings", "school_years", "year_archive", "classes", "subjects", "staff", "audit_log", "grade_settings", "school_map", "audit_seen", "audit_quiet", "presence",
    "class_subjects", "year_end_runs", "school_changes", "followup_columns", "lesson_changes", "substitutions", "leave_requests", "applications",
)

README = (
    "Backup of the school server (every table, as JSON). manifest.json says how many rows each table had and a fingerprint (sha256) of each file; "
    "the app checked them after writing this zip.\n"
    "NOT inside: the sign-in accounts (emails and passwords are kept by Supabase itself: use its own backups for them) and the files in storage "
    "(manifest.json lists their names; teachers also keep the originals in their own folders).\n"
    "To bring it back into a database that already has server_setup/schema.sql: python scripts/restore_server_backup.py <this zip> --replace > restore.sql, then run restore.sql (--replace makes the database exactly like the backup).\n"
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _missing_function(e: AppError, name: str) -> bool:
    d = e.details or {}
    return d.get("http") == 404 or name in f"{d.get('server_code', '')} {e.message}"


def _storage_names(tables: dict) -> list[str]:
    out = set()
    for rows in tables.values():
        for r in rows:
            for k in ("path", "image_path", "image_path_en", "file_path"):
                v = r.get(k)
                if isinstance(v, str) and v:
                    out.add(v)
    return sorted(out)


def _read_rest(c, notes: list[str]) -> dict[str, list]:
    tables: dict[str, list] = {}
    for t in REST_TABLES:
        rows: list = []
        off = 0
        try:
            while True:
                part = c.select(t, f"select=*&limit={PAGE}&offset={off}")
                rows += part
                if len(part) < PAGE:
                    break
                off += PAGE
        except AppError as e:
            if (e.details or {}).get("http") == 404:
                notes.append(f"{t}: this server does not have the table yet")
                continue
            raise
        tables[t] = rows
    return tables


def _read_rpc(c, counts: dict) -> dict[str, list]:
    tables: dict[str, list] = {}
    for t in sorted(counts):
        rows: list = []
        off = 0
        while True:
            part = c.rpc("admin_backup_page", {"p_table": t, "p_offset": off, "p_limit": PAGE}) or []
            rows += part
            if len(part) < PAGE:
                break
            off += PAGE
        tables[t] = rows
    return tables


def take(c, dest: Path, *, school: str = "", app: str = "") -> dict:
    """Reads the whole server into `dest` (a zip), then checks the zip. Returns what happened; never says "verified" unless the file was read back and matched."""
    notes: list[str] = []
    counts = None
    try:
        counts = c.rpc("admin_backup_counts", {})
    except AppError as e:
        if not _missing_function(e, "admin_backup_counts"):
            raise
    via = "rpc" if isinstance(counts, dict) else "rest"
    tables = _read_rpc(c, counts) if via == "rpc" else _read_rest(c, notes)
    if via == "rest":
        notes.append("The server has not been updated (schema.sql): this backup holds what the administration account may read, it is not proven complete.")
    changed: list[str] = []
    if via == "rpc":
        try:
            after = c.rpc("admin_backup_counts", {})
        except AppError:
            after = counts
        for t, rows in tables.items():
            if len(rows) != int((counts or {}).get(t, -1)) or int((after or {}).get(t, -1)) != int((counts or {}).get(t, -1)):
                changed.append(t)
        if changed:
            notes.append("These tables changed while the backup was running, make it again to be sure: " + ", ".join(changed))
    manifest = {"format": FORMAT, "created": datetime.now().isoformat(timespec="seconds"), "school": school, "app": app, "via": via,
                "tables": {}, "storage_files": _storage_names(tables)}
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        for t, rows in tables.items():
            raw = json.dumps(rows, ensure_ascii=False, indent=1).encode("utf-8")
            z.writestr(f"tables/{t}.json", raw)
            manifest["tables"][t] = {"rows": len(rows), "sha256": _sha(raw)}
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        z.writestr("README.txt", README)
    part.replace(dest)
    check = verify(dest)
    complete = via == "rpc" and not changed and check["ok"]
    return {"path": str(dest), "name": dest.name, "counts": {t: m["rows"] for t, m in manifest["tables"].items()}, "via": via, "verified": check["ok"],
            "complete": complete, "problems": check["problems"], "notes": notes, "tables": len(tables), "rows": check["rows"], "storage_files": len(manifest["storage_files"])}


def verify(path) -> dict:
    """Reads a backup zip back and checks it: every table of the manifest is there, its fingerprint and its row count match, nothing unlisted is in it."""
    problems: list[str] = []
    rows_total = 0
    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
            if bad:
                problems.append(f"{bad}: the file inside the zip is damaged")
            try:
                m = json.loads(z.read("manifest.json"))
            except (KeyError, ValueError):
                return {"ok": False, "problems": ["manifest.json is missing or unreadable: this is not a complete backup"], "tables": 0, "rows": 0}
            names = {n for n in z.namelist() if n.startswith("tables/") and n.endswith(".json")}
            listed = {f"tables/{t}.json" for t in m.get("tables", {})}
            for n in sorted(names - listed):
                problems.append(f"{n}: in the zip but not in the manifest")
            for t, info in (m.get("tables") or {}).items():
                n = f"tables/{t}.json"
                if n not in names:
                    problems.append(f"{t}: missing from the zip")
                    continue
                raw = z.read(n)
                if _sha(raw) != info.get("sha256"):
                    problems.append(f"{t}: the fingerprint does not match (the file changed after it was made)")
                    continue
                try:
                    rows = json.loads(raw)
                except ValueError:
                    problems.append(f"{t}: not readable")
                    continue
                if not isinstance(rows, list) or len(rows) != info.get("rows"):
                    problems.append(f"{t}: the manifest says {info.get('rows')} rows, the file has {len(rows) if isinstance(rows, list) else '?'}")
                    continue
                rows_total += len(rows)
            tables = len(m.get("tables") or {})
    except (zipfile.BadZipFile, OSError) as e:
        return {"ok": False, "problems": [f"cannot read the zip: {e}"], "tables": 0, "rows": 0}
    return {"ok": not problems, "problems": problems, "tables": tables, "rows": rows_total}


def restore_sql(path, replace: bool = False) -> str:
    """SQL that puts a backup back into a database that already has schema.sql.
    By default it only ADDS what is missing (a row that is already there is left as it is, so running it twice changes nothing the second time).
    With replace=True it first empties every table, so the database ends up exactly like the backup: this is the one for a new project (schema.sql puts a few starting rows in it)
    or a deliberate return to an earlier day, never a quiet default."""
    check = verify(path)
    if not check["ok"]:
        raise AppError("backup_damaged", "This backup is damaged and cannot be restored: " + "; ".join(check["problems"][:3]), status=422)
    with zipfile.ZipFile(path) as z:
        m = json.loads(z.read("manifest.json"))
        data = {t: json.loads(z.read(f"tables/{t}.json")) for t in m["tables"]}
    out = ["-- DLIS school server restore. Made from a backup taken " + str(m.get("created", "")) + ".",
           "-- Run it on a database that already has server_setup/schema.sql. It is one transaction: if anything fails, nothing changes.",
           "begin;", "set local session_replication_role = replica;      -- the rows go in as they were: no audit lines, no stamps, no order of tables to follow"]
    live = [t for t, rows in data.items() if rows]
    if replace and data:
        out.append("truncate table " + ", ".join(f"public.{t}" for t in data) + ";")
    for t in live:
        blob = json.dumps(data[t], ensure_ascii=False)
        tag, n = "dlis", 0
        while f"${tag}$" in blob:
            n += 1
            tag = f"dlis{n}"
        out.append(f"insert into public.{t} overriding system value select * from jsonb_populate_recordset(null::public.{t}, ${tag}${blob}${tag}$::jsonb) on conflict do nothing;")
    out.append(
        "do $$ declare r record; begin\n"
        "  for r in select table_name, column_name from information_schema.columns where table_schema = 'public' "
        "and pg_get_serial_sequence('public.' || quote_ident(table_name), column_name) is not null loop\n"
        "    execute format('select setval(pg_get_serial_sequence(%L, %L), coalesce(max(%I), 1), max(%I) is not null) from public.%I',\n"
        "                   'public.' || quote_ident(r.table_name), r.column_name, r.column_name, r.column_name, r.table_name);\n"
        "  end loop; end $$;")
    out.append("commit;")
    return "\n".join(out) + "\n"
