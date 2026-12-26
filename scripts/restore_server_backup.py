"""Turns a server backup zip (made by the administration's "Back up the server now") into a SQL file that puts it back.

    python scripts/restore_server_backup.py Server_Backup_2026-12-26_101500.zip --check          # only check the zip
    python scripts/restore_server_backup.py Server_Backup_....zip --replace > restore.sql          # a NEW project (after schema.sql) or a deliberate return: the database ends up exactly like the backup
    python scripts/restore_server_backup.py Server_Backup_....zip > restore.sql                    # only adds the rows that are missing, keeps what is there

Run restore.sql with psql (or the Supabase SQL editor) on a database that already has server_setup/schema.sql. It is one transaction: if anything fails, nothing changes.
The sign-in accounts are not part of this backup (Supabase keeps those); restore into the SAME project, or recreate the accounts first."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.core import server_backup
from app.core.errors import AppError


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zip")
    ap.add_argument("--check", action="store_true", help="only check the backup, write nothing")
    ap.add_argument("--replace", action="store_true", help="empty the tables first")
    a = ap.parse_args()
    r = server_backup.verify(a.zip)
    if not r["ok"]:
        print("NOT a good backup:\n  " + "\n  ".join(r["problems"]), file=sys.stderr)
        return 1
    if a.check:
        print(f"backup ok: {r['tables']} tables, {r['rows']} rows")
        return 0
    try:
        sys.stdout.write(server_backup.restore_sql(a.zip, replace=a.replace))
    except AppError as e:
        print(e.message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
