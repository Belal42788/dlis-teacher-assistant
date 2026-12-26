# Backing up and restoring the school server

## Take a backup (administration account, in the app)
Settings → Cloud → **Back up the server now**. The app reads **every table** of the school server through two administration-only functions
(`admin_backup_counts`, `admin_backup_page` in `server_setup/schema.sql`), writes one zip into the app's backup folder, then **opens the zip again**
and checks every table (row count and sha256 fingerprint). Only then does it say "Saved and checked". It says "not proven complete" when the server has
not had the new `schema.sql` yet, or when something changed on the server while the backup ran (just make it again).

Not inside the zip: the sign-in accounts (emails and passwords are kept by Supabase: use its own backups for those) and the files in storage
(`manifest.json` lists their names; teachers keep the originals in their own folders).

## Check a backup
`python scripts/restore_server_backup.py Server_Backup_....zip --check`

## Restore
1. A new project: run `server_setup/schema.sql`, then
   `python scripts/restore_server_backup.py Server_Backup_....zip --replace > restore.sql` and run `restore.sql` with `psql` (it is one transaction).
2. Without `--replace` it only adds rows that are missing and leaves what is there.
3. The sign-in accounts must exist first (restore into the same project, or recreate the accounts).

`tests/test_rls.py::test_44` proves the round trip on a real PostgreSQL: backup of a full test server, restore into an empty database,
every table equal row for row.

## Before changing the REAL server's schema (still blocked until the administration says so)
Make a database dump too, it is the safest copy of everything including accounts:
`pg_dump "<connection string from Supabase → Project settings → Database>" --no-owner -Fc -f dlis_before_schema.dump`
Keep the file outside the repository. Then run the staging rehearsal first.
