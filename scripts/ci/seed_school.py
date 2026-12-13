"""Build a made-up school on the stand-in server: accounts, classes, students, who teaches what, and a few announcements.

Everything here is invented (Teacher 07, Student 0042, class c07). No real name, address or mark goes in: the repository is public
and the run's log and files are public too.

It runs the school's real schema (server_setup/schema.sql) twice, to prove a second run is still safe, on a PostgreSQL that has the
few small things Supabase adds (the auth and storage schemas, the anon/authenticated roles, auth.uid()).

Run:  DLIS_CI_PG=postgresql://... python3 scripts/ci/seed_school.py [--classes 13] [--per-class 20] [--teachers 51]
Prints one JSON line: the accounts the run will use and what was put in the database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "server_setup" / "schema.sql"
DSN = os.environ.get("DLIS_CI_PG", "postgresql://postgres@/postgres")
SALT = os.environ.get("DLIS_CI_SALT", "ci")

# The small stand-ins for what Supabase adds to PostgreSQL. Keep in step with tests/test_rls.py (STUBS there), which runs the same
# schema on a plain PostgreSQL; if the schema starts using something else from Supabase, both places need the same line.
STUBS = """
do $$ begin if not exists (select 1 from pg_roles where rolname = 'anon') then create role anon nologin; end if; end $$;
do $$ begin if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if; end $$;
create schema if not exists auth;
create table if not exists auth.users (id uuid primary key default gen_random_uuid(), email text);
create or replace function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
create schema if not exists storage;
create table if not exists storage.buckets (id text primary key, name text, public boolean default false);
create table if not exists storage.objects (id uuid primary key default gen_random_uuid(), bucket_id text, name text, owner uuid, owner_id text);
alter table storage.objects enable row level security;
grant usage on schema public, auth, storage to anon, authenticated;
grant all on storage.objects to anon, authenticated;
alter default privileges in schema public grant all on tables to anon, authenticated;
alter default privileges in schema public grant all on functions to anon, authenticated;
"""

CI_TABLES = """
create schema if not exists ci;
create table if not exists ci.users (id uuid primary key, email text not null, pw text not null);
create unique index if not exists ci_users_email on ci.users (lower(email));
create table if not exists ci.sessions (token text primary key, uid uuid not null, kind text not null,
                                        expires_at timestamptz, rotated_at timestamptz);
create index if not exists ci_sessions_uid on ci.sessions (uid);
"""


def pw(password: str) -> str:
    return hashlib.sha256((SALT + ":" + password).encode("utf-8")).hexdigest()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--classes", type=int, default=13)
    ap.add_argument("--per-class", type=int, default=20)
    ap.add_argument("--teachers", type=int, default=51)
    a = ap.parse_args(argv)

    classes = [f"c{i:02d}" for i in range(1, a.classes + 1)]
    schema = SCHEMA.read_text(encoding="utf-8")
    out = {"classes": len(classes), "students": 0, "teachers": 0, "accounts": []}

    with psycopg.connect(DSN, autocommit=True) as conn:
        for name, sql in (("stubs", STUBS), ("ci tables", CI_TABLES), ("schema", schema), ("schema again", schema)):
            try:
                conn.execute(sql)
            except psycopg.Error as e:
                print(f"the {name} step failed: {e}", file=sys.stderr)
                return 2

        # a clean school every time (the run may reuse one database)
        for t in ("ci.sessions", "ci.users", "message_reports", "messages", "thread_reads", "threads", "grades", "results", "results_release",
                  "publications", "week_plans", "teacher_classes", "class_timetable", "activation_codes", "parent_students", "student_accounts",
                  "students", "announcements", "school_settings", "claim_attempts", "teacher_status", "year_archive", "school_years", "profiles"):
            conn.execute(f"delete from {t}")
        conn.execute("delete from auth.users")

        # the teachers
        teachers = []
        for i in range(1, a.teachers + 1):
            email = f"t{i:02d}@ci.dlis.test"
            password = f"ci-pass-{i:02d}"
            name = f"Teacher {i:02d}"
            subject = f"Subject {i:02d}"
            uid = conn.execute("insert into auth.users (email) values (%s) returning id", (email,)).fetchone()[0]
            conn.execute("insert into ci.users (id, email, pw) values (%s, %s, %s)", (uid, email, pw(password)))
            conn.execute("update profiles set role = 'teacher', full_name = %s where id = %s", (name, uid))
            teachers.append({"i": i, "uid": str(uid), "email": email, "password": password, "name": name, "subject": subject,
                             "classes": [classes[(i - 1 + k) % len(classes)] for k in range(3)]})
        out["teachers"] = len(teachers)

        # the classes and the children in them
        per_class: dict = {}
        n = 0
        for j, cid in enumerate(classes):
            names = []
            for _k in range(a.per_class):
                n += 1
                code = f"S{n:04d}"
                name = f"Student {n:04d}"
                conn.execute("insert into students (code, class_id, grade_id, display_name, display_name_en) values (%s, %s, %s, %s, %s)",
                             (code, cid, f"g{j + 1:02d}", name, name))
                names.append({"code": code, "name": name})
            per_class[cid] = names
            conn.execute("insert into school_settings (key, value) values (%s, %s) on conflict (key) do update set value = excluded.value",
                         ("grade_scale", json.dumps([{"min": 85, "ar": "ممتاز", "en": "Excellent"}, {"min": 75, "ar": "جيد جدًا", "en": "Very good"},
                                                     {"min": 65, "ar": "جيد", "en": "Good"}, {"min": 50, "ar": "مقبول", "en": "Pass"},
                                                     {"min": 0, "ar": "ضعيف", "en": "Needs work"}])))
        out["students"] = n

        # who teaches what: each teacher three classes, and the school's class timetable names them on a lesson of each,
        # which is what lets a teacher link himself to a class (the server checks the name on the lessons)
        slots = [(d, str(p)) for d in ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday") for p in range(1, 9)]
        used: dict = {}
        for t in teachers:
            for cid in t["classes"]:
                conn.execute("insert into teacher_classes (teacher_id, class_id, subject, teacher_name) values (%s, %s, %s, %s) on conflict do nothing",
                             (t["uid"], cid, t["subject"], t["name"]))
                k = used.get(cid, 0)
                used[cid] = k + 1
                day, period = slots[k % len(slots)]
                conn.execute("insert into class_timetable (class_id, day, period, subject, teacher, start_time, end_time) "
                             "values (%s, %s, %s, %s, %s, '08:15', '08:55') on conflict do nothing",
                             (cid, day, period, t["subject"], t["name"]))

        # a few announcements, and one for the staff only
        for title, audience in (("First day of term", "all"), ("Exam timetable", "parents"), ("Staff meeting on Sunday", "staff")):
            conn.execute("insert into announcements (title, body, audience, starts_on) values (%s, %s, %s, current_date - 3)", (title, "Made-up text for the test.", audience))

        # the run needs to know, per teacher, the class names and the children in them (to build each teacher's own folder)
        out["accounts"] = [{"email": t["email"], "password": t["password"], "name": t["name"], "subject": t["subject"],
                            "classes": [{"id": cid, "students": [s["name"] for s in per_class[cid]]} for cid in t["classes"]]} for t in teachers]

    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
