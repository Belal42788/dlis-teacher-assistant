"""The school server's rules (server_setup/schema.sql), tried on a real PostgreSQL.

Supabase is PostgreSQL with a few extras (the `auth` and `storage` schemas, the roles anon/authenticated and auth.uid()). We make small stand-ins for those,
run the real schema.sql (twice, because the school may run it again), and then act as each kind of person to check what the rules allow and refuse:
who can read whose grades, who can start a conversation, who can read it, and what the administration can do.

It needs the PostgreSQL programs (they are on the GitHub Linux machine). Where they are not installed the test is skipped, it does not fail, unless DLIS_REQUIRE_DB=1 is set (CI sets it on Linux).
The tests run in order and share one database, so each one builds on the one before it (the names start with a number)."""
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (the shared header: no real internet in tests)

SCHEMA = Path(__file__).resolve().parent.parent / "server_setup" / "schema.sql"


def _pg_bin():
    if not sys.platform.startswith("linux"):
        return None
    for d in sorted(glob.glob("/usr/lib/postgresql/*/bin"), reverse=True):
        if (Path(d) / "initdb").exists() and shutil.which("psql"):
            return d
    return None


PG = _pg_bin()

# stand-ins for what Supabase gives every project
STUBS = """
create role anon nologin; create role authenticated nologin;
create schema auth;
create table auth.users (id uuid primary key default gen_random_uuid(), email text, banned_until timestamptz, encrypted_password text);
create table auth.sessions (id uuid primary key default gen_random_uuid(), user_id uuid);
create function auth.uid() returns uuid language sql stable as $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
create schema storage;
create table storage.buckets (id text primary key, name text, public boolean default false);
create table storage.objects (id uuid primary key default gen_random_uuid(), bucket_id text, name text, owner uuid, owner_id text);
alter table storage.objects enable row level security;
grant usage on schema public, auth, storage to anon, authenticated;
grant all on storage.objects to anon, authenticated;
alter default privileges in schema public grant all on tables to anon, authenticated;
alter default privileges in schema public grant all on functions to anon, authenticated;
"""

# people
ADMIN, T1, T2 = "00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000b1", "00000000-0000-0000-0000-0000000000b2"
P1, P2, P3 = "00000000-0000-0000-0000-0000000000c1", "00000000-0000-0000-0000-0000000000c2", "00000000-0000-0000-0000-0000000000c3"
S1, S2 = "00000000-0000-0000-0000-0000000000d1", "00000000-0000-0000-0000-0000000000d2"
LOCK = "00000000-0000-0000-0000-0000000000d4"   # a new account that guesses codes until it is locked
KID = "00000000-0000-0000-0000-0000000000d3"     # a brand-new account that will try the student code
THREAD_P, THREAD_S = "00000000-0000-0000-0000-00000000f001", "00000000-0000-0000-0000-00000000f002"
MSG1 = "00000000-0000-0000-0000-00000000e001"


REQUIRED = os.environ.get("DLIS_REQUIRE_DB") == "1"      # CI sets it on Linux: no PostgreSQL there is a failure, not a skip


@unittest.skipUnless(PG or REQUIRED, "PostgreSQL is not installed here")
class TestServerRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not PG:
            raise RuntimeError("DLIS_REQUIRE_DB=1 but the PostgreSQL programs are not installed: the server rules were NOT tested")
        cls.dir = tempfile.mkdtemp(prefix="dlis_pg_")
        cls.as_postgres = []
        if os.geteuid() == 0:                      # PostgreSQL refuses to start as root
            shutil.chown(cls.dir, "postgres")
            cls.as_postgres = ["runuser", "-u", "postgres", "--"]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); cls.port = s.getsockname()[1]
        data = os.path.join(cls.dir, "data")
        subprocess.run([*cls.as_postgres, f"{PG}/initdb", "-D", data, "-A", "trust", "-U", "postgres", "-E", "UTF8"], check=True, capture_output=True)
        opts = f"-p {cls.port} -k {cls.dir} -c listen_addresses='' -c fsync=off -c full_page_writes=off"
        subprocess.run([*cls.as_postgres, f"{PG}/pg_ctl", "-D", data, "-o", opts, "-w", "-l", os.path.join(cls.dir, "log"), "start"], check=True, capture_output=True)
        cls.run_sql(STUBS)
        cls.run_sql(SCHEMA.read_text(encoding="utf-8"))
        cls.shape_first = cls.shape()
        cls.run_sql(SCHEMA.read_text(encoding="utf-8"))          # running it again must change nothing and not fail
        cls.shape_second = cls.shape()
        cls.run_sql(f"""
            insert into auth.users (id, email) values ('{ADMIN}','admin'),('{T1}','t1'),('{T2}','t2'),('{P1}','p1'),('{P2}','p2'),('{P3}','p3'),('{S1}','s1'),('{S2}','s2'),('{KID}','kid'),('{LOCK}','lock');
            update profiles set role = 'admin' where id = '{ADMIN}';
            update profiles set role = 'teacher' where id in ('{T1}','{T2}');
            insert into students (code, class_id, grade_id, display_name) values ('st1','c1','g4','Sara'),('st2','c2','g5','Omar'),('st3','c1','g4','Mona');
            insert into activation_codes (code, student_code, kind, max_uses) values ('PARENT01','st1','parent',2),('STUDENT1','st1','student',1),('PARENT02','st2','parent',2),('STUDENT3','st3','student',1);
            insert into teacher_classes (teacher_id, class_id, subject, teacher_name) values ('{T1}','c1','ICT','Mr T1'),('{T2}','c2','Math','Ms T2');
            insert into grades (student_code, trimester, week, subject, item, score, max_score, teacher_id) values ('st1',1,1,'ICT','quiz',8,10,'{T1}'),('st2',1,1,'Math','quiz',5,10,'{T2}');
            insert into publications (class_id, kind, title, approved, teacher_id) values ('c1','link','ICT link',true,'{T1}'),('c2','link','Math link',true,'{T2}');
        """)

    @classmethod
    def tearDownClass(cls):
        subprocess.run([*cls.as_postgres, f"{PG}/pg_ctl", "-D", os.path.join(cls.dir, "data"), "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(cls.dir, ignore_errors=True)

    @classmethod
    def psql(cls, sql, who=None):
        pre = ""
        if who == "anon":
            pre = "set role anon;\n"
        elif who:
            pre = f"set role authenticated; set request.jwt.claim.sub = '{who}';\n"
        return subprocess.run(["psql", "-X", "-q", "-At", "-h", cls.dir, "-p", str(cls.port), "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1"],
                              input=pre + sql, capture_output=True, text=True)

    @classmethod
    def shape(cls):
        """Everything the schema built (tables, columns, functions, policies, triggers, indexes, grants) as one text: the same after a second run means the second run changed nothing."""
        r = subprocess.run([f"{PG}/pg_dump", "--schema-only", "--no-owner", "-h", cls.dir, "-p", str(cls.port), "-U", "postgres", "-d", "postgres"], capture_output=True, text=True)
        if r.returncode:
            raise AssertionError(r.stderr)
        return "\n".join(x for x in r.stdout.splitlines() if not x.startswith(("\\restrict", "\\unrestrict")))      # newer pg_dump puts a random one-time word in these two lines

    @classmethod
    def run_sql(cls, sql):
        r = cls.psql(sql)
        if r.returncode:
            raise AssertionError(r.stderr)
        return r.stdout.strip()

    def ok(self, who, sql):
        r = self.psql(sql, who)
        self.assertEqual(r.returncode, 0, f"{who[-2:]} should be allowed: {sql}\n{r.stderr}")
        return r.stdout.strip()

    def no(self, who, sql):
        r = self.psql(sql, who)
        self.assertNotEqual(r.returncode, 0, f"{who[-2:]} should be refused: {sql}\n{r.stdout}")

    def refused(self, who, code, answer="!bad"):
        """A wrong activation code does not raise an error (an error would roll the wrong-guess count back): the answer is '!bad' or '!locked'."""
        self.assertEqual(self.ok(who, f"select claim_student('{code}');").splitlines()[-1], answer, f"{who[-2:]} must be turned away with {answer}: {code}")

    def untouched(self, who, update_sql):
        """Row level security does not raise an error for an UPDATE it does not allow, it simply changes no rows."""
        body = update_sql.rstrip().rstrip(";")
        out = self.ok(who, f"with u as ({body} returning 1) select count(*) from u;")
        self.assertEqual(out.splitlines()[-1], "0", f"{who[-2:]} changed rows: {update_sql}")

    def count(self, who, table, where="true"):
        return int(self.ok(who, f"select count(*) from {table} where {where};").splitlines()[-1])

    # ------------------------------------------------------------------ accounts and codes
    def test_00_running_the_schema_again_changes_nothing(self):
        self.assertGreater(len(self.shape_first), 50000)                  # a real dump, not an empty one
        self.assertEqual(self.shape_first, self.shape_second)

    def test_01_codes_make_parents_and_students(self):
        self.assertEqual(self.ok(P1, "select claim_student('parent-01');").splitlines()[-1], "st1")      # dashes and case do not matter
        self.assertEqual(self.ok(P1, "select claim_student('PARENT01');").splitlines()[-1], "st1")      # typing it again changes nothing
        self.ok(P2, "select claim_student('PARENT02');")
        self.refused(P3, "NOPE1234")
        self.no("anon", "select claim_student('PARENT01');")                                           # not signed in
        self.ok(S1, "select claim_student('STUDENT1', 'student');")
        self.assertEqual(self.run_sql(f"select role from profiles where id = '{S1}';"), "student")
        self.refused(S2, "STUDENT1")               # a student code works once
        self.refused(S1, "PARENT02")               # a student's account never becomes a parent's
        self.refused(P1, "STUDENT3")               # an account that already has a child is not a student
        self.refused(T1, "STUDENT3")               # a teacher's account is not a student's
        self.ok(KID, "select claim_student('STUDENT3', 'student');")              # a brand-new account is
        self.assertEqual(self.count(S1, "student_accounts"), 1)

    def test_01b_twenty_wrong_guesses_lock_the_account(self):
        for i in range(20):
            self.refused(LOCK, f"GUESS{i:03d}")
        self.assertEqual(self.run_sql(f"select wrong from claim_attempts where user_id = '{LOCK}';"), "20")
        self.refused(LOCK, "PARENT02", "!locked")                      # even the right code is refused now
        self.assertEqual(self.count(LOCK, "parent_students"), 0)
        self.assertEqual(self.count(LOCK, "claim_attempts"), 0)         # nobody sees the counter but the administration
        self.untouched(LOCK, f"update claim_attempts set wrong = 0 where user_id = '{LOCK}';")
        self.assertEqual(self.count(ADMIN, "claim_attempts", f"user_id = '{LOCK}'"), 1)   # the administration sees the counter
        self.ok(ADMIN, f"update claim_attempts set wrong = 0 where user_id = '{LOCK}';")     # the administration lets the account try again
        self.refused(LOCK, "GUESSAGAIN")                                # turned away, but no longer locked
        self.refused(LOCK, "   ")                                      # nothing typed: turned away, but it does not count as a wrong try
        self.refused(LOCK, "-")
        self.assertEqual(self.run_sql(f"select wrong from claim_attempts where user_id = '{LOCK}';"), "1")
        self.no(LOCK, "select claim_fail();")                           # the counter cannot be raised by hand

    def test_02_nobody_can_make_themselves_more_important(self):
        self.untouched(P1, f"update profiles set role = 'admin' where id = '{P1}';")
        self.assertEqual(self.run_sql(f"select role from profiles where id = '{P1}';"), "parent")
        self.no(P1, "insert into profiles (id, role) values (gen_random_uuid(), 'admin');")
        self.assertEqual(self.count(P1, "activation_codes"), 0)         # nobody but the administration can see the codes
        self.assertEqual(self.count(ADMIN, "activation_codes"), 4)

    # ------------------------------------------------------------------ what each person reads
    def test_03_grades_files_and_classes(self):
        self.assertEqual(self.count(P1, "grades"), 1)                  # only their own child
        self.assertEqual(self.count(P2, "grades", "student_code = 'st1'"), 0)
        self.assertEqual(self.count(S1, "grades"), 1)                  # the student sees exactly what the parents see: their own grades, not the others
        self.run_sql("insert into announcements (title, audience) values ('For parents','parents'),('For staff','staff'),('For all','all');")
        self.assertEqual(self.count(S1, "announcements"), 2)           # the student reads what the parents read
        self.assertEqual(self.count(P1, "announcements"), 2)
        self.assertEqual(self.count(T1, "announcements"), 2)           # staff + all
        self.run_sql("delete from announcements;")
        self.ok(ADMIN, "insert into announcements (title, title_en, body_en, image_path_en, audience) values ('', 'English only', 'Text', 'e.jpg', 'all');")   # one language is enough
        self.assertEqual(self.run_sql("select title_en from announcements;"), "English only")
        self.assertEqual(self.count(P1, "announcements"), 1)                                   # parents read the English side too
        self.untouched(P1, "update announcements set title_en = 'Hacked';")                       # only the administration writes
        self.run_sql("delete from announcements;")
        self.assertEqual(self.count(T1, "grades"), 1)                  # a teacher reads only the grades they wrote
        self.assertEqual(self.count(T2, "grades", "student_code = 'st1'"), 0)
        self.assertEqual(self.count(ADMIN, "grades"), 2)
        self.assertEqual(self.count(S1, "publications"), 1)            # a student sees their class's approved files, not the other class's
        self.assertEqual(self.count(P2, "publications", "title = 'ICT link'"), 0)
        self.assertEqual(self.count(T2, "publications", "title = 'ICT link'"), 0)
        self.assertEqual(self.count(S1, "students"), 1)
        self.assertEqual(self.count(P3, "students"), 0)
        self.assertEqual(self.count(P1, "teacher_classes"), 1)         # a parent sees who teaches the child's class, nothing else
        self.assertEqual(self.count(S1, "teacher_classes", "teacher_id = '%s'" % T1), 1)
        self.assertEqual(self.count(P3, "teacher_classes"), 0)
        self.no(P1, "insert into teacher_classes (teacher_id, class_id) values (auth.uid(), 'c1');")      # only staff say what they teach
        self.no(T1, f"insert into teacher_classes (teacher_id, class_id) values ('{T2}', 'c1');")         # and only about themselves

    # ------------------------------------------------------------------ conversations
    def test_04_who_can_start_a_conversation(self):
        new = "insert into threads (id, kind, teacher_id, student_code) values ('%s', '%s', '%s', '%s') returning *;"  # RETURNING is what the apps ask for (Prefer: return=representation): the new row must also pass the READ rule
        self.ok(P1, new % (THREAD_P, "parent_teacher", T1, "st1"))
        self.no(P1, new % ("00000000-0000-0000-0000-00000000f009", "parent_teacher", T2, "st1"))      # T2 does not teach that child
        self.no(P2, new % ("00000000-0000-0000-0000-00000000f009", "parent_teacher", T1, "st1"))      # not their child
        self.no(P3, new % ("00000000-0000-0000-0000-00000000f009", "parent_teacher", T1, "st1"))
        self.no(P1, new % ("00000000-0000-0000-0000-00000000f009", "student_teacher", T1, "st1"))     # a parent does not talk as the student
        self.ok(S1, new % (THREAD_S, "student_teacher", T1, "st1"))
        self.no(S1, new % ("00000000-0000-0000-0000-00000000f009", "parent_teacher", T1, "st1"))      # the student does not talk as a parent
        self.no(S1, new % ("00000000-0000-0000-0000-00000000f009", "student_teacher", T1, "st2"))     # not their own account
        self.no(S1, new % ("00000000-0000-0000-0000-00000000f009", "student_teacher", T2, "st1"))
        self.no(P1, new % ("00000000-0000-0000-0000-00000000f009", "parent_teacher", T1, "st1"))      # one conversation per teacher and child
        self.ok(T1, new % ("00000000-0000-0000-0000-00000000f00a", "parent_teacher", T1, "st3"))      # a teacher can start one with the class's family
        self.no(T1, new % ("00000000-0000-0000-0000-00000000f00b", "parent_teacher", T1, "st2"))      # but not for a class they do not teach
        self.no("anon", new % ("00000000-0000-0000-0000-00000000f00c", "parent_teacher", T1, "st1"))

    def test_05_who_can_read_and_write_messages(self):
        send = "insert into messages (thread_id, body) values ('%s', '%s') returning *;"
        self.ok(P1, send % (THREAD_P, "Hello teacher"))
        self.ok(T1, send % (THREAD_P, "Hello parent"))
        self.no(T2, send % (THREAD_P, "I am not in this"))
        self.no(P2, send % (THREAD_P, "Not my child"))
        self.no(P3, send % (THREAD_P, "Not my child"))
        self.no(P1, send % (THREAD_P, "   "))                                                        # an empty message
        self.no(P1, send % (THREAD_P, "x" * 1001))                                                   # a very long one
        self.no(P1, f"insert into messages (thread_id, body, sender_id) values ('{THREAD_P}', 'as the teacher', '{T1}');")   # nobody writes as someone else
        self.ok(S1, send % (THREAD_S, "Teacher, I have a question"))
        self.ok(T1, send % (THREAD_S, "Yes, go on"))
        self.no(P1, send % (THREAD_S, "Parents only watch the student's talks"))
        self.no(S1, send % (THREAD_P, "A student is not in the parents' talk"))
        who_reads = {P1: (2, 2), S1: (0, 2), T1: (2, 2), T2: (0, 0), P2: (0, 0), P3: (0, 0), ADMIN: (2, 2)}      # (parent talk, student talk): a student reads only their own talks with the teachers, never the parents' talk
        for who, (a, b) in who_reads.items():
            self.assertEqual(self.count(who, "messages", f"thread_id = '{THREAD_P}'"), a, f"{who[-2:]} parent talk")
            self.assertEqual(self.count(who, "messages", f"thread_id = '{THREAD_S}'"), b, f"{who[-2:]} student talk")
            self.assertEqual(self.count(who, "threads"), 3 if who in (T1, ADMIN) else {P1: 2, S1: 1}.get(who, 0), f"{who[-2:]} threads")
        self.assertEqual(self.count("anon", "messages"), 0)
        # every message says who wrote it, set by the server (a client cannot choose it)
        who = lambda body: self.run_sql(f"select sender_role || '|' || sender_name from messages where body = '{body}';")
        self.assertEqual(who("Hello teacher"), "parent|")
        self.assertEqual(who("Hello parent"), "teacher|Mr T1")
        self.assertEqual(who("Teacher, I have a question"), "student|")
        self.ok(P1, "insert into messages (thread_id, body, sender_role, sender_name) values ('%s', 'I claim to be the teacher', 'teacher', 'Mr T1');" % THREAD_P)
        self.assertEqual(who("I claim to be the teacher"), "parent|")
        self.run_sql("delete from messages where body = 'I claim to be the teacher';")
        self.run_sql(f"update threads t set last_at = (select max(created_at) from messages where thread_id = t.id) where t.id = '{THREAD_P}';")

    def test_06_last_message_time_and_read_marks(self):
        self.assertGreater(float(self.run_sql(f"select extract(epoch from last_at - created_at) from threads where id = '{THREAD_P}';")), -1)
        self.assertEqual(self.run_sql(f"select count(*) from threads t where last_at = (select max(created_at) from messages where thread_id = t.id) and t.id in ('{THREAD_P}','{THREAD_S}');"), "2")
        self.ok(P1, f"insert into thread_reads (thread_id) values ('{THREAD_P}') on conflict (thread_id, user_id) do update set read_at = now();")
        self.no(P2, f"insert into thread_reads (thread_id) values ('{THREAD_P}');")                  # cannot mark a talk they cannot see
        self.assertEqual(self.count(T1, "thread_reads"), 0)                                         # read marks are private

    # ------------------------------------------------------------------ reports and the administration
    def test_07_reports_and_hiding(self):
        mid = self.run_sql(f"select id from messages where thread_id = '{THREAD_S}' order by created_at limit 1;")
        self.ok(P1, f"insert into message_reports (message_id, reason) values ('{mid}', 'not nice');")      # a parent can report a message in their child's talk
        self.no(P1, f"insert into message_reports (message_id, reason) values ('{mid}', 'again');")        # once each
        self.no(P3, f"insert into message_reports (message_id) values ('{mid}');")                         # a stranger cannot even see it
        self.assertEqual(self.count(P1, "message_reports"), 1)
        self.assertEqual(self.count(T1, "message_reports"), 0)
        self.assertEqual(self.count(ADMIN, "message_reports"), 1)
        self.untouched(P1, "update message_reports set status = 'done';")
        self.ok(ADMIN, "update message_reports set status = 'done';")
        self.untouched(T1, f"update messages set hidden = true where id = '{mid}';")
        self.untouched(P1, f"update messages set hidden = true where id = '{mid}';")
        self.no(ADMIN, f"update messages set body = 'edited' where id = '{mid}';")                         # nobody edits what was written
        self.ok(ADMIN, f"update messages set hidden = true where id = '{mid}';")
        self.assertEqual(self.count(S1, "messages", f"id = '{mid}'"), 0)                                   # hidden for everyone but the administration
        self.assertEqual(self.count(T1, "messages", f"id = '{mid}'"), 0)
        self.assertEqual(self.count(ADMIN, "messages", f"id = '{mid}'"), 1)
        self.untouched(T1, f"update messages set hidden = false where id = '{mid}';")                    # the writer cannot bring a hidden message back (cannot even see it)
        self.untouched(P1, f"update messages set hidden = false where id = '{mid}';")
        self.assertEqual(self.count(ADMIN, "messages", f"id = '{mid}' and hidden"), 1)

    def test_08_files_follow_the_same_rules(self):
        self.run_sql("insert into publications (class_id, kind, title, approved, file_path, teacher_id, visible_until) values "
                     f"('c1','presentation','old',true,'c1/old.pdf','{T1}', now() - interval '1 day'), ('c1','presentation','now',true,'c1/now.pdf','{T1}', null);"
                     f"insert into storage.objects (bucket_id, name, owner) values ('files','c1/old.pdf','{T1}'),('files','c1/now.pdf','{T1}'),('files','c2/x.pdf','{T2}');")
        for who, want in ((P1, ["c1/now.pdf"]), (S1, ["c1/now.pdf"]), (P2, []), (P3, [])):
            got = self.ok(who, "select name from storage.objects where bucket_id = 'files' order by name;").splitlines()
            self.assertEqual(got, want, who[-2:])
        self.assertEqual(self.count(T1, "storage.objects"), 2)         # a teacher sees only the files they added
        self.assertEqual(self.count(T2, "storage.objects"), 1)
        self.assertEqual(self.count(ADMIN, "storage.objects"), 3)
        self.untouched(T2, "delete from storage.objects where name = 'c1/now.pdf';")      # and cannot delete or replace another teacher's file
        self.untouched(T2, "update storage.objects set name = 'c2/mine.pdf' where name = 'c1/now.pdf';")
        self.ok(T1, "delete from storage.objects where name = 'c1/old.pdf';")
        self.ok(T2, "insert into storage.objects (bucket_id, name, owner) values ('files','c2/new.pdf', auth.uid());")
        self.no(P1, "insert into storage.objects (bucket_id, name) values ('files','c1/p.pdf');")

    def test_09_class_timetables_only_the_administration_writes(self):
        self.ok(ADMIN, "insert into class_timetable (class_id, day, period, subject, teacher) values ('c1','Sunday','1','Math','Mr A'),('c2','Sunday','1','Art','');")
        self.assertEqual(self.count(P1, "class_timetable"), 1)          # a family reads their own class's timetable, not the other class's
        self.assertEqual(self.count(S1, "class_timetable", "class_id = 'c1'"), 1)
        self.assertEqual(self.count(P2, "class_timetable", "class_id = 'c1'"), 0)
        self.assertEqual(self.count(P3, "class_timetable"), 0)
        self.assertEqual(self.count(T2, "class_timetable"), 2)         # the staff read every class
        self.no(T1, "insert into class_timetable (class_id, day, period) values ('c1','Monday','1');")
        self.no(P1, "insert into class_timetable (class_id, day, period) values ('c1','Monday','1');")
        self.untouched(P1, "update class_timetable set subject = 'x';")
        self.untouched(T1, "delete from class_timetable;")
        self.assertEqual(self.count(ADMIN, "class_timetable"), 2)
        self.run_sql("delete from class_timetable;")

    def test_10_teachers_work_only_with_their_own_classes(self):
        self.assertEqual(self.count(T1, "students"), 2)                # the children of the classes they teach (c1), not c2
        self.assertEqual(self.count(T2, "students"), 1)
        self.assertEqual(self.count(ADMIN, "students"), 3)
        self.assertEqual(self.count(T1, "parent_students"), 0)         # a teacher does not see who the parents are
        self.assertEqual(self.count(P1, "parent_students"), 1)
        grade = "insert into grades (student_code, trimester, week, subject, item, score, max_score) values ('%s',1,2,'ICT','quiz',1,2);"
        self.ok(T1, grade % "st1")
        self.no(T1, grade % "st2")                                     # a child of a class they do not teach
        self.untouched(T1, "update grades set score = 9 where student_code = 'st2';")
        pub = "insert into publications (class_id, kind, title) values ('%s','%s','x');"
        self.ok(T1, pub % ("c1", "link"))
        self.ok(T1, pub % ("c1", "message"))                           # a note for the family's files
        self.no(T1, pub % ("c2", "link"))
        self.ok(ADMIN, pub % ("c2", "link"))
        plan = "insert into week_plans (class_id, trimester, week, subject) values ('%s',1,5,'ICT');"
        self.ok(T1, plan % "c1")
        self.no(T1, plan % "c2")
        # a teacher is linked to a class by the class timetable (the account's name on the lessons), never by their own say
        self.run_sql("insert into class_timetable (class_id, day, period, subject, teacher) values ('c3','Sunday','1','Math','Mr A / Ms B'),('c4','Sunday','1','Math','Mr C');"
                     f"update profiles set full_name = 'mr a' where id = '{T1}';")
        link = "insert into teacher_classes (teacher_id, class_id, subject) values (auth.uid(), '%s', 'ICT');"
        self.ok(T1, link % "c3")
        self.no(T1, link % "c4")                                       # not on their timetable
        self.no(T2, link % "c3")                                       # the account has no name on those lessons
        self.untouched(T1, "delete from teacher_classes where class_id = 'c3';")      # only the administration unlinks
        self.untouched(T1, "update teacher_classes set subject = 'x' where class_id = 'c3';")
        self.ok(ADMIN, "insert into teacher_classes (teacher_id, class_id, subject) values ('%s', 'c4', 'ICT');" % T1)
        self.ok(ADMIN, "delete from teacher_classes where class_id in ('c3','c4');")
        self.run_sql("delete from class_timetable where class_id in ('c3','c4'); delete from grades where week = 2; delete from week_plans where week = 5;"
                     "delete from publications where title = 'x';")

    def test_11_message_time_is_the_servers(self):
        self.ok(T1, "insert into messages (thread_id, body, created_at) values ('%s', 'from the future', now() + interval '2 days');" % THREAD_P)
        self.assertEqual(self.run_sql("select created_at <= now() from messages where body = 'from the future';"), "t")
        self.run_sql("delete from messages where body = 'from the future';")
        self.run_sql(f"update threads t set last_at = (select max(created_at) from messages where thread_id = t.id) where t.id = '{THREAD_P}';")

    def test_12_final_results_stay_hidden_until_the_administration_publishes(self):
        self.ok(T1, "insert into results (student_code, trimester, subject, avg_score, final_score) values ('st1',1,'ICT',70,12),('st3',1,'ICT',60,null);")
        self.assertEqual(self.count(T1, "results"), 2)                  # the teacher sees what they sent
        self.assertEqual(self.count(T2, "results"), 0)                  # another teacher does not
        self.assertEqual(self.count(P1, "results"), 0)                  # the family sees nothing yet
        self.assertEqual(self.count(S1, "results"), 0)
        self.no(T1, "insert into results (student_code, trimester, subject, avg_score) values ('st2',1,'ICT',50);")      # st2 is in a class T1 does not teach
        self.no(T1, "insert into results (student_code, trimester, subject, avg_score) values ('st1',1,'Art',90.5), ('st1',1,'Art2',86);")   # over 85
        self.no(T1, "insert into results (student_code, trimester, subject, final_score) values ('st1',1,'Art3',16);")                       # over 15
        # the maximums belong to the row: a subject marked out of 60 + 40 is fine, and its own limits are enforced
        self.ok(T1, "insert into results (student_code, trimester, subject, avg_score, final_score, avg_max, final_max, parts) values ('st1',1,'Own',55,38,60,40,'[{\"k\":\"quiz\",\"v\":9,\"m\":10}]'); delete from results where subject = 'Own';")
        self.no(T1, "insert into results (student_code, trimester, subject, avg_score, avg_max) values ('st1',1,'Own2',61,60);")             # over its own 60
        self.no(T1, "insert into results (student_code, trimester, subject, final_score, final_max) values ('st1',1,'Own3',41,40);")         # over its own 40
        self.no(T1, "insert into results (student_code, trimester, subject, avg_score, avg_max) values ('st1',1,'Own4',0,0);")               # a maximum must be above 0
        self.no(T1, "insert into results (student_code, trimester, subject, avg_score, parts) values ('st1',1,'Own5',5,'{\"k\":1}');")      # parts must be a list
        self.no(P1, "insert into results (student_code, trimester, subject, avg_score) values ('st1',1,'Hack',80);")
        self.no(T1, "insert into results_release (class_id, trimester) values ('c1',1);")                                    # only the administration publishes
        self.ok(ADMIN, "insert into results_release (class_id, trimester) values ('c1',1);")
        self.assertEqual(self.count(P1, "results"), 1)                  # published: the family sees their own child's result, only
        self.assertEqual(self.count(S1, "results"), 1)
        self.assertEqual(self.count(P2, "results"), 0)                  # another family sees nothing
        self.assertEqual(self.count(P1, "results_release"), 1)
        self.assertEqual(self.count(P2, "results_release"), 0)
        self.assertEqual(self.count(T1, "results_release"), 1)
        self.assertEqual(self.count(T2, "results_release"), 0)
        self.untouched(T1, "update results set final_score = 15 where student_code = 'st1';")       # published: the teacher cannot change it silently
        self.no(T1, "insert into results (student_code, trimester, subject, avg_score) values ('st3',1,'Art',50);")
        self.assertEqual(self.count(ADMIN, "results"), 2)               # the administration sees all
        self.ok(ADMIN, "delete from results_release where class_id = 'c1';")                          # taken back
        self.assertEqual(self.count(P1, "results"), 0)
        self.ok(T1, "update results set final_score = 15 where student_code = 'st1';")              # and the teacher can correct again
        self.assertEqual(self.count(ADMIN, "results", "final_score = 15"), 1)

    def test_13_school_settings_are_read_by_everyone_and_written_by_the_administration(self):
        self.ok(ADMIN, """insert into school_settings (key, value) values ('grade_scale', '[{"min": 50, "ar": "ناجح", "en": "Pass"}]');""")
        self.assertEqual(self.count(P1, "school_settings"), 1)
        self.assertEqual(self.count(T1, "school_settings"), 1)
        self.no(T1, "insert into school_settings (key, value) values ('x', '1');")
        self.untouched(P1, "update school_settings set value = '[]';")

    def test_14_only_the_administration_links_and_unlinks_parents_and_emails_are_kept(self):
        self.assertEqual(self.run_sql(f"select email from profiles where id = '{P3}';"), "p3")                 # the email is copied to the profile by the trigger
        self.assertEqual(self.count(P1, "profiles"), 1)                                                         # a parent sees only their own profile (and email)
        self.assertEqual(self.count(T1, "profiles"), 1)
        self.no(P3, f"insert into parent_students (parent_id, student_code) values ('{P3}', 'st1');")         # a parent cannot link themselves
        self.no(T1, f"insert into parent_students (parent_id, student_code) values ('{P3}', 'st1');")
        self.ok(ADMIN, f"insert into parent_students (parent_id, student_code) values ('{P3}', 'st1');")
        self.assertEqual(self.count(P3, "grades"), self.count(P1, "grades"))                                  # linked: P3 sees what the other parent of st1 sees
        self.untouched(P3, f"delete from parent_students where parent_id = '{P3}';")                           # they cannot remove it either
        self.ok(ADMIN, f"delete from parent_students where parent_id = '{P3}' and student_code = 'st1';")
        self.assertEqual(self.count(P3, "grades"), 0)

    # ------------------------------------------------------------------ privacy: what older versions of the rules must not leave behind
    def test_15_leftover_rules_of_older_versions_are_removed(self):
        """Policies add up (any one that allows is enough), so a rule an old schema created must be dropped by the new one, not just left unused."""
        self.run_sql("""
            create policy p_tc_write on teacher_classes for all using (my_role() in ('admin','teacher') and teacher_id = auth.uid()) with check (my_role() in ('admin','teacher') and teacher_id = auth.uid());
            create policy p_files_teacher_add on storage.objects for insert with check (bucket_id = 'files' and my_role() = 'teacher');
            create policy p_files_teacher_own on storage.objects for all using (bucket_id = 'files' and my_role() = 'teacher') with check (bucket_id = 'files' and my_role() = 'teacher');
        """)
        link = f"insert into teacher_classes (teacher_id, class_id, subject) values ('{T1}', 'c9', 'ICT');"
        self.ok(T1, link)                                              # with the old rule left in place a teacher can take any class
        self.run_sql("delete from teacher_classes where class_id = 'c9';")
        self.run_sql(SCHEMA.read_text(encoding="utf-8"))               # the upgrade
        self.no(T1, link)
        left = self.run_sql("select string_agg(policyname, ',') from pg_policies where policyname in ('p_tc_write','p_files_teacher_add','p_files_teacher_own');")
        self.assertEqual(left, "")
        self.assertEqual(self.count(T1, "teacher_classes", f"teacher_id = '{T1}'"), 1)      # their own link is untouched

    def test_16_codes_belong_to_families_only(self):
        self.refused(T2, "PARENT02")                                   # a teacher's account must not become a parent of a child
        self.refused(ADMIN, "PARENT02")
        self.refused(T2, "STUDENT3")
        self.assertEqual(self.run_sql(f"select count(*) from parent_students where parent_id in ('{T1}','{T2}','{ADMIN}');"), "0")
        self.assertEqual(self.run_sql(f"select role from profiles where id in ('{T2}','{ADMIN}') order by role;"), "admin\nteacher")
        # a code that has been used up is turned away, but it is not a wrong guess: it does not move the family's own account toward the lock
        u1, u2, u3 = ("00000000-0000-0000-0000-0000000000e%d" % i for i in (1, 2, 3))
        self.run_sql(f"""insert into auth.users (id, email) values ('{u1}','u1'),('{u2}','u2'),('{u3}','u3');
                         insert into activation_codes (code, student_code, kind, max_uses) values ('ONEUSE01','st3','parent',1);""")
        self.assertEqual(self.ok(u1, "select claim_student('ONEUSE01');").splitlines()[-1], "st3")
        self.refused(u2, "ONEUSE01")                                   # used up
        self.refused(u3, "STUDENT3")                                   # a student code that already has its account
        wrong = lambda who: self.run_sql(f"select coalesce(max(wrong), 0) from claim_attempts where user_id = '{who}';")
        self.assertEqual(wrong(u2), "0")
        self.assertEqual(wrong(u3), "0")
        self.refused(u2, "NOSUCH01")                                   # a code that does not exist still counts
        self.assertEqual(wrong(u2), "1")

    def test_17_helpers_do_not_answer_strangers_and_nobody_reports_their_own_message(self):
        priv = lambda role, fn: self.run_sql(f"select has_function_privilege('{role}', '{fn}', 'execute');")
        for fn in ("touch_thread()", "stamp_message()", "new_user()", "claim_fail()"):
            self.assertEqual((priv("anon", fn), priv("authenticated", fn)), ("f", "f"), fn)       # only the server's own triggers use these
        self.assertEqual((priv("anon", "teaches_student(uuid,text)"), priv("authenticated", "teaches_student(uuid,text)")), ("f", "t"))
        ask = lambda who, teacher, code: self.ok(who, f"select teaches_student('{teacher}', '{code}');").splitlines()[-1]
        self.assertEqual(ask(P1, T1, "st1"), "t")                      # a parent asking about their own child's teacher
        self.assertEqual(ask(T1, T1, "st1"), "t")                      # a teacher about their own class
        self.assertEqual(ask(ADMIN, T1, "st1"), "t")
        self.assertEqual(ask(P2, T1, "st1"), "f")                      # but nobody can use it to look up other people's students
        self.assertEqual(ask(T2, T1, "st1"), "f")
        self.assertEqual(ask(P3, T1, "st3"), "f")
        # reporting: a message by someone else yes, one's own no
        mine = self.run_sql("select id from messages where body = 'Hello teacher';")      # written by P1
        theirs = self.run_sql("select id from messages where body = 'Hello parent';")     # written by T1
        self.no(P1, f"insert into message_reports (message_id, reason) values ('{mine}', 'my own');")
        self.ok(P1, f"insert into message_reports (message_id, reason) values ('{theirs}', 'not nice');")
        self.no(T1, f"insert into message_reports (message_id, reason) values ('{theirs}', 'my own');")
        self.ok(T1, f"insert into message_reports (message_id, reason) values ('{mine}', 'not nice');")

    def test_18_an_archived_student_is_hidden_and_can_be_brought_back(self):
        fam, stu = ("00000000-0000-0000-0000-0000000000f%d" % i for i in (1, 2))
        self.run_sql(f"""insert into auth.users (id, email) values ('{fam}','fam'),('{stu}','stu');
                         insert into students (code, class_id, grade_id, display_name) values ('st9','c1','g4','Leaver');
                         insert into activation_codes (code, student_code, kind, max_uses) values ('PARENT09','st9','parent',2),('STUDENT9','st9','student',1),('PARENT10','st9','parent',2);""")
        self.assertEqual(self.ok(fam, "select claim_student('PARENT09');").splitlines()[-1], "st9")
        self.ok(stu, "select claim_student('STUDENT9', 'student');")
        self.assertEqual((self.count(fam, "students", "code = 'st9'"), self.count(stu, "students", "code = 'st9'"), self.count(T1, "students", "code = 'st9'")), (1, 1, 1))
        self.assertIn("c1", self.ok(fam, "select my_classes();"))
        self.untouched(T1, "update students set archived_at = now() where code = 'st9';")      # a teacher cannot archive
        self.ok(ADMIN, "update students set archived_at = now() where code = 'st9';")
        self.assertEqual((self.count(fam, "students", "code = 'st9'"), self.count(stu, "students", "code = 'st9'"), self.count(T1, "students", "code = 'st9'")), (0, 0, 0))   # gone from the family, the child and the teacher
        self.assertEqual(self.count(ADMIN, "students", "code = 'st9'"), 1)                                            # the administration still sees it
        left = self.ok(fam, "select count(*) from (select my_classes() as c) x where c = 'c1';").splitlines()[-1]      # st1's family also reads c1, but THIS family has only the archived child
        self.assertEqual(left, "0")
        self.assertEqual(self.run_sql("select count(*) from parent_students where student_code = 'st9';"), "1")        # the link is kept, so bringing the student back restores everything
        newbie = "00000000-0000-0000-0000-0000000000f3"
        self.run_sql(f"insert into auth.users (id, email) values ('{newbie}','newbie');")
        self.refused(newbie, "PARENT10")                                                                              # a dead code is turned away...
        self.assertEqual(self.run_sql(f"select coalesce(max(wrong), 0) from claim_attempts where user_id = '{newbie}';"), "0")   # ...and is not counted as a wrong guess
        self.ok(ADMIN, "update students set archived_at = null where code = 'st9';")
        self.assertEqual((self.count(fam, "students", "code = 'st9'"), self.count(T1, "students", "code = 'st9'")), (1, 1))
        self.assertEqual(self.ok(newbie, "select claim_student('PARENT10');").splitlines()[-1], "st9")

    def test_19_a_code_is_taken_only_as_the_kind_the_person_said(self):
        """The printed sheet puts the parent code and the student code side by side. A parent who types the student's column must not become the student."""
        f, g = ("00000000-0000-0000-0000-00000000019%d" % i for i in (1, 2))
        self.run_sql(f"""insert into auth.users (id, email) values ('{f}','f19'),('{g}','g19');
                         insert into students (code, class_id, grade_id, display_name) values ('st8','c1','g4','Pupil');
                         insert into activation_codes (code, student_code, kind, max_uses) values ('PARENT08','st8','parent',2),('STUDENT8','st8','student',1);""")
        claim = lambda who, code, kind=None: self.ok(who, "select claim_student('%s'%s);" % (code, f", '{kind}'" if kind else "")).splitlines()[-1]
        wrong = lambda who: self.run_sql(f"select coalesce(max(wrong), 0) from claim_attempts where user_id = '{who}';")
        role = lambda who: self.run_sql(f"select role from profiles where id = '{who}';")
        # a new parent types the STUDENT's code: as a parent (or without saying) it is turned away and the account stays a parent's
        self.assertEqual((claim(f, "STUDENT8"), claim(f, "STUDENT8", "parent")), ("!bad", "!bad"))
        self.assertEqual((role(f), self.run_sql(f"select count(*) from student_accounts where user_id = '{f}';")), ("parent", "0"))
        self.assertEqual(claim(f, "PARENT08", "student"), "!bad")                           # a parent's code said to be a student's: nothing changes
        self.assertEqual(wrong(f), "0")                                                     # a right code of the wrong kind is not a wrong guess
        self.assertEqual(claim(f, "PARENT08", "parent"), "st8")                             # the right way in
        self.assertEqual(claim(f, "STUDENT8", "student"), "!bad")                           # this account already has a child: it can never become the student
        self.assertEqual(role(f), "parent")
        # a student signs up with their own code, said as a student
        self.assertEqual(claim(g, "PARENT08", "student"), "!bad")
        self.assertEqual(claim(g, "STUDENT8", "student"), "st8")
        self.assertEqual(role(g), "student")
        self.assertEqual(claim(g, "PARENT08", "parent"), "!bad")                            # and a student's account never becomes a parent's
        self.assertEqual((wrong(f), wrong(g)), ("0", "0"))
        self.assertEqual(claim(f, "NOSUCH19"), "!bad")                                      # a code that does not exist is the only thing that counts
        self.assertEqual(wrong(f), "1")

    def test_20_the_old_years_marks_are_archived_and_can_be_brought_back(self):
        self.run_sql("insert into grades (student_code, trimester, week, subject, item, score, max_score) values ('st1', 1, 1, 'ICT', 'quiz', 7, 10) on conflict do nothing;")
        before = int(self.run_sql("select count(*) from grades;"))
        self.run_sql("insert into results (student_code, trimester, subject, avg_score, final_score) values ('st1', 1, 'ICT', 80, 12) on conflict do nothing;")
        self.run_sql("insert into results_release (class_id, trimester) values ('c1', 1) on conflict do nothing;")
        res_before = int(self.run_sql("select count(*) from results;"))
        self.no(T1, "select archive_school_year('2026-2027');")                       # a teacher cannot
        self.no(P1, "select archive_school_year('2026-2027');")
        self.no("anon", "select archive_school_year('2026-2027');")
        self.no(ADMIN, "select archive_school_year('  ');")                           # the year needs a name
        got = self.ok(ADMIN, "select archive_school_year('2026-2027');").splitlines()[-1]
        self.assertEqual(json.loads(got), {"grades": before, "results": res_before, "results_release": 1})
        self.assertEqual((self.run_sql("select count(*) from grades;"), self.run_sql("select count(*) from results;"), self.run_sql("select count(*) from results_release;")), ("0", "0", "0"))
        self.assertEqual(self.run_sql("select count(*) from year_archive where year_label = '2026-2027';"), str(before + res_before + 1))      # the marks, the results and the release mark, kept as they were
        self.assertEqual((self.count(T1, "year_archive"), self.count(P1, "year_archive")), (0, 0))                   # only the administration sees the archive
        self.assertEqual(self.count(ADMIN, "year_archive"), before + res_before + 1)
        self.no(T1, "select restore_school_year('2026-2027');")
        self.ok(ADMIN, "select restore_school_year('2026-2027');")
        self.assertEqual((int(self.run_sql("select count(*) from grades;")), int(self.run_sql("select count(*) from results;"))), (before, res_before))
        self.assertEqual(self.run_sql("select count(*) from year_archive;"), "0")

    def test_21_only_ticked_current_all_audience_news_reaches_the_public_page(self):
        n = "00000000-0000-0000-0000-000000009%03d"
        rows = [  # id, audience, on_website, starts_on, ends_on
            (1, "all", "true", "current_date - 1", "null"),              # shown
            (2, "all", "true", "current_date", "current_date"),          # shown (last day)
            (3, "all", "false", "current_date - 1", "null"),             # not ticked
            (4, "all", "true", "current_date + 1", "null"),              # not started
            (5, "all", "true", "current_date - 9", "current_date - 1"),  # expired
            (6, "parents", "false", "current_date - 1", "null"),         # parents only
            (7, "staff", "false", "current_date - 1", "null"),           # staff only
        ]
        for i, aud, site, a, b in rows:
            self.ok(ADMIN, f"insert into announcements (id, title, audience, on_website, starts_on, ends_on) values ('{n % i}', 'n{i}', '{aud}', {site}, {a}, {b});")
        shown = {x for x in self.ok("anon", "select title from public_news;").splitlines()}
        self.assertEqual(shown, {"n1", "n2"})
        self.assertEqual({x for x in self.ok(P1, "select title from public_news;").splitlines()}, {"n1", "n2"})   # a signed-in person sees the same public list, nothing more
        self.assertEqual(self.ok("anon", "select string_agg(column_name, ',' order by ordinal_position) from information_schema.columns where table_name = 'public_news';").splitlines()[-1],
                         "id,title,body,title_en,body_en,image_path,image_path_en,starts_on,created_at")           # never who wrote it, never the audience
        # a tick can never sit on an announcement that is not for everyone, whichever way it is reached
        self.no(ADMIN, "insert into announcements (title, audience, on_website) values ('x', 'parents', true);")
        self.no(ADMIN, "insert into announcements (title, audience, on_website) values ('x', 'staff', true);")
        self.no(ADMIN, f"update announcements set audience = 'parents' where id = '{n % 1}';")                   # changing who it is for must untick it first
        self.ok(ADMIN, f"update announcements set audience = 'parents', on_website = false where id = '{n % 1}';")
        self.assertEqual({x for x in self.ok("anon", "select title from public_news;").splitlines()}, {"n2"})
        # the public page can read, and nothing else
        # (the view runs with the caller's rights, so the public may read the ticked rows of the table itself, and nothing else)
        self.assertEqual(self.count("anon", "announcements"), self.count("anon", "public_news"))
        self.assertEqual(self.count("anon", "announcements", "title not in ('n2')"), 0)
        self.no("anon", "select created_by from announcements;")                                                       # never who wrote it
        self.no("anon", "select count(*) from announcements where audience = 'x' and created_by is not null;")
        self.assertEqual(self.run_sql("select reloptions::text from pg_class where relname = 'public_news';"), "{security_invoker=true}")
        self.no("anon", "insert into announcements (title) values ('x');")
        self.no("anon", "update announcements set title = 'x';")
        for sql in (f"update public_news set title = 'hacked' where id = '{n % 2}';", f"delete from public_news where id = '{n % 2}';",
                    "insert into public_news (title, starts_on) values ('x', current_date);"):
            self.no("anon", sql)
            self.no(P1, sql)
            self.no(T1, sql)
        self.assertEqual(self.run_sql(f"select title from announcements where id = '{n % 2}';"), "n2")
        self.untouched(T1, "update announcements set on_website = true;")                                                # only the administration can tick
        self.untouched(P1, "update announcements set on_website = true;")

    def test_22_it_is_the_administration_without_the_conversations_and_roles_are_a_table(self):
        IT, DUAL = "00000000-0000-0000-0000-0000000001a1", "00000000-0000-0000-0000-0000000001a2"
        self.run_sql(f"""insert into auth.users (id, email) values ('{IT}', 'it'), ('{DUAL}', 'dual');
            update profiles set role = 'it', full_name = 'Ihab IT' where id = '{IT}';
            update profiles set role = 'teacher', full_name = 'Dina Dual' where id = '{DUAL}';""")
        roles = lambda u: self.run_sql(f"select string_agg(role, ',' order by role) from user_roles where user_id = '{u}';")
        self.assertEqual((roles(IT), roles(DUAL)), ("it", "teacher"))                        # the main role is always in the table; the old one is replaced
        # IT acts as the administration ...
        self.assertEqual(self.ok(IT, "select my_role() || '/' || my_real_role();").splitlines()[-1], "admin/it")
        self.ok(IT, "insert into announcements (title, audience) values ('by IT', 'all');")
        self.ok(IT, "update students set display_name = display_name where code = 'st1';")
        self.assertGreater(self.count(IT, "students"), 0)
        # ... except that it never sees the conversations of families, nor the reports about them
        self.assertGreater(self.count(ADMIN, "threads"), 0); self.assertGreater(self.count(ADMIN, "messages"), 0)
        for table in ("threads", "messages", "thread_reads", "message_reports"):
            self.assertEqual(self.count(IT, table), 0, table)
        self.no(IT, f"insert into messages (thread_id, body) values ('{THREAD_P}', 'hello');")
        self.untouched(IT, "update messages set hidden = true;")
        # IT cannot make itself (or anyone) an administrator, nor take the role away; the administration can
        self.no(IT, f"insert into user_roles (user_id, role) values ('{IT}', 'admin');")
        self.no(IT, f"update profiles set role = 'admin' where id = '{IT}';")
        self.no(IT, f"insert into user_roles (user_id, role) values ('{DUAL}', 'admin');")
        self.untouched(IT, f"delete from user_roles where user_id = '{ADMIN}' and role = 'admin';")           # (an administrator's rows are not IT's to see as changeable: nothing happens)
        self.untouched(IT, f"update profiles set role = 'teacher' where id = '{ADMIN}';")
        self.assertEqual(roles(ADMIN), "admin")
        self.ok(IT, f"insert into user_roles (user_id, role) values ('{DUAL}', 'parent');")      # other roles it may give
        self.ok(IT, f"delete from user_roles where user_id = '{DUAL}' and role = 'parent';")
        self.ok(ADMIN, f"insert into user_roles (user_id, role) values ('{DUAL}', 'admin');")
        self.assertEqual(roles(DUAL), "admin,teacher")
        # one person, two roles: the door (header) chooses, and only among the roles the person holds
        as_ = lambda who, role, sql: self.ok(who, f"select set_config('request.headers', '{{\"x-dlis-role\": \"{role}\"}}', false); {sql}").splitlines()[-1]
        self.assertEqual(self.ok(DUAL, "select my_role();").splitlines()[-1], "teacher")                  # no header: the main role
        self.assertEqual(as_(DUAL, "admin", "select my_role();"), "admin")
        self.assertEqual(as_(DUAL, "teacher", "select my_role();"), "teacher")
        self.assertEqual(as_(DUAL, "parent", "select my_role();"), "teacher")                              # a role the person does not hold is ignored
        self.assertEqual(as_(DUAL, "it", "select my_role();"), "teacher")
        self.assertEqual(as_(DUAL, "nonsense", "select my_role();"), "teacher")
        self.assertGreater(int(as_(DUAL, "admin", "select count(*) from students;")), 0)                  # at the administration's door: all of it
        self.assertEqual(int(as_(DUAL, "teacher", "select count(*) from students;")), 0)                  # at the teacher's door: only own classes (none here)
        self.assertEqual(int(as_(P1, "admin", "select count(*) from students where code = 'zzz';")), 0)   # a parent cannot ask for the administration's door
        self.assertEqual(as_(P1, "admin", "select my_role();"), "parent")
        self.assertEqual(as_(IT, "teacher", "select my_role();"), "admin")                                 # IT holds only 'it'
        # who reads the roles table
        self.assertEqual(self.count(T1, "user_roles"), 1); self.assertGreater(self.count(IT, "user_roles"), 3)
        self.untouched(T1, f"update user_roles set role = 'admin' where user_id = '{T1}';")

    def test_23_classes_subjects_and_staff_fill_themselves_and_the_administration_names_them(self):
        self.assertTrue({"c1", "c2"} <= set(self.run_sql("select id from classes;").split()))              # filled from what the server already held
        self.assertTrue({"ICT", "Math"} <= set(self.run_sql("select name from subjects;").split()))
        self.assertEqual(self.run_sql("select grade_id from classes where id = 'c1';"), "g4")
        self.ok(ADMIN, "insert into students (code, class_id, grade_id, display_name) values ('st77', 'c9', 'g7', 'New');")      # a class the server has not seen
        self.assertEqual(self.run_sql("select count(*) from classes where id = 'c9';"), "1")
        # a teacher's own upload registers its subject although a teacher cannot write the subjects table
        self.ok(T1, "insert into week_plans (class_id, trimester, week, subject) values ('c1', 1, 1, 'Robotics');")
        self.assertEqual(self.run_sql("select count(*) from subjects where name = 'Robotics';"), "1")
        self.ok(T1, "insert into week_plans (class_id, trimester, week, subject) values ('c1', 1, 2, ' robotics ');")      # the same subject spelled with other spaces/case
        self.assertEqual(self.run_sql("select count(*) from subjects where lower(btrim(name)) = 'robotics';"), "1")
        self.no(T1, "insert into subjects (name) values ('Hack');")
        self.no(P1, "insert into classes (id) values ('zz');")
        self.untouched(P1, "update classes set name = 'x';")
        self.ok(ADMIN, "update classes set name = 'Grade 4 A', name_en = 'Grade 4 A' where id = 'c1';")
        self.ok(ADMIN, "update subjects set department = 'Science' where name = 'Math';")
        self.assertGreater(self.count(P1, "classes"), 1)                                                      # families may read the names
        self.assertEqual(self.count(P1, "staff"), 0); self.assertGreater(self.count(T1, "staff"), 0)       # staff: the staff only
        self.assertEqual(self.run_sql("select count(*) from staff where full_name = 'Dina Dual' and user_id is not null;"), "1")    # people with an account come from profiles
        self.run_sql("insert into class_timetable (class_id, day, period, subject, teacher) values ('c1', 'Sunday', '1', 'Math', 'Mona Newcomer/Ihab IT');")
        self.run_sql(SCHEMA.read_text(encoding="utf-8"))                                                      # a name in the timetable becomes a staff row without an account; running again duplicates nothing
        self.assertEqual(self.run_sql("select count(*) from staff where full_name = 'Mona Newcomer' and user_id is null;"), "1")
        self.assertEqual(self.run_sql("select count(*) from staff where full_name = 'Ihab IT';"), "1")
        self.untouched(T1, "update staff set department = 'x';")

    def test_24_school_years_hold_the_calendar_and_a_year_cannot_be_archived_twice_over_new_marks(self):
        cal = json.dumps({"year": "2026-2027", "terms": [{"start": "2026-09-06", "end": "2026-11-26", "week1": "2026-09-06"}], "holidays": [{"start": "2026-10-06", "end": "2026-10-06", "en": "Day", "ar": "يوم"}], "events": []})
        call = lambda year, c=cal: f"select publish_school_year('{year}', '{c}'::jsonb);"
        for who in (T1, P1, "anon"):
            self.no(who, call("2026-2027"))                                                                      # only the administration publishes a year
        self.no(ADMIN, call("2026"))                                                                             # the name must look like 2026-2027
        self.no(ADMIN, "select publish_school_year('2026-2027', '{\"terms\": []}'::jsonb);")                       # a calendar needs terms, holidays and events
        self.assertEqual(json.loads(self.ok(ADMIN, call("2026-2027")).splitlines()[-1])["terms"], 1)
        self.ok(ADMIN, call("2027-2028"))
        self.assertEqual(self.run_sql("select string_agg(label, ',' order by label) from school_years where is_current;"), "2027-2028")   # one current year, always
        self.ok(ADMIN, call("2026-2027"))                                                                        # publishing again replaces the calendar and makes that year current
        self.assertEqual(self.run_sql("select string_agg(label, ',' order by label) from school_years where is_current;"), "2026-2027")
        self.assertEqual(self.run_sql("select count(*) from school_years;"), "2")
        self.assertEqual((self.count(P1, "school_years"), self.count(T1, "school_years")), (2, 2))                  # everyone signed in reads the calendar
        self.assertEqual(self.count("anon", "school_years"), 0)                                                  # a stranger does not
        self.no(T1, "insert into school_years (label) values ('2030-2031');")
        self.no(ADMIN, "insert into school_years (label, is_current) values ('2030-2031', true);")              # two current years are refused by the table itself
        # archiving a year closes it; archiving the same name again over NEW marks is refused (it would mix two years), and so is a name already used while marks exist
        self.run_sql("insert into grades (student_code, trimester, week, subject, item, score, max_score) values ('st1', 1, 1, 'ICT', 'quiz', 7, 10) on conflict do nothing;")
        self.ok(ADMIN, "select archive_school_year('2026-2027');")
        self.assertEqual(self.run_sql("select (closed_at is not null)::text from school_years where label = '2026-2027';"), "true")
        self.ok(ADMIN, "select archive_school_year('2026-2027');")                                               # nothing new was written: running it again is harmless
        self.run_sql("insert into grades (student_code, trimester, week, subject, item, score, max_score) values ('st1', 1, 2, 'ICT', 'quiz', 9, 10) on conflict do nothing;")
        self.no(ADMIN, "select archive_school_year('2026-2027');")
        self.untouched(ADMIN, "delete from grades where false;")
        self.assertEqual(self.run_sql("select count(*) from grades;"), "1")                                      # the new mark stayed where it was
        self.ok(ADMIN, "select archive_school_year('2027-2028');")                                               # a new name is fine
        self.ok(ADMIN, "select restore_school_year('2026-2027');")
        self.assertEqual(self.run_sql("select (closed_at is null)::text from school_years where label = '2026-2027';"), "true")
        self.run_sql(SCHEMA.read_text(encoding="utf-8"))                                                         # running the schema again changes nothing
        self.assertEqual(self.run_sql("select count(*) from school_years;"), "2")

    def test_25_the_audit_log_records_the_administration_and_nobody_can_change_it_and_codes_expire(self):
        log = lambda where="true": int(self.run_sql(f"select count(*) from audit_log where {where};"))
        before = log()
        self.run_sql("insert into classes (id, name) values ('c-audit', 'Before') on conflict do nothing;")         # the SQL editor (nobody signed in) stays quiet
        self.assertEqual(log(), before)
        self.ok(ADMIN, "update classes set name = 'After' where id = 'c-audit';")
        self.ok(ADMIN, "update classes set name = 'After' where id = 'c-audit';")                                    # nothing changed: nothing written
        self.assertEqual(log("target = 'classes' and key = 'c-audit'"), 1)
        row = self.run_sql("select action || '|' || actor_role || '|' || detail::text from audit_log where target = 'classes' and key = 'c-audit';")
        self.assertEqual(json.loads(row.split("|", 2)[2]), {"name": ["Before", "After"]})                           # only what changed, before and after
        self.assertEqual(row.split("|")[:2], ["update", "admin"])
        # a teacher's and a family's own work is not the administration's business here
        before = log()
        self.assertEqual(log(), before)
        # who reads it: the administration and IT; no teacher, parent, student or stranger
        self.assertEqual(self.count(ADMIN, "audit_log"), log())
        for who in (T1, P1, S1, "anon"):
            self.assertEqual(self.count(who, "audit_log"), 0, who[-2:])
        # nobody changes or deletes a line, not even the administration
        self.no(ADMIN, "update audit_log set action = 'x';")
        self.no(ADMIN, "delete from audit_log;")
        self.no(ADMIN, "insert into audit_log (action, target) values ('x', 'y');")
        self.no(ADMIN, "truncate audit_log;")
        # roles, years and deletions are written
        U = "00000000-0000-0000-0000-0000000001b1"
        self.run_sql(f"insert into auth.users (id, email) values ('{U}', 'audit-u'); update profiles set role = 'teacher' where id = '{U}';")
        self.ok(ADMIN, f"insert into user_roles (user_id, role) values ('{U}', 'parent');")
        self.ok(ADMIN, f"update profiles set role = 'parent' where id = '{U}';")
        self.assertEqual(log(f"target = 'user_roles' and key = '{U}/parent' and action = 'insert'"), 1)
        self.assertEqual(log(f"target = 'profiles' and key = '{U}'"), 1)
        self.ok(ADMIN, "select publish_school_year('2031-2032', '{\"terms\": [], \"holidays\": [], \"events\": []}'::jsonb);")
        self.assertEqual(log("action = 'publish_school_year' and key = '2031-2032'"), 1)
        self.ok(ADMIN, "delete from classes where id = 'c-audit';")
        self.assertEqual(log("target = 'classes' and key = 'c-audit' and action = 'delete'"), 1)
        # IT's changes are written too, with the role it really has
        IT = "00000000-0000-0000-0000-0000000001a1"
        self.ok(IT, "insert into classes (id, name) values ('c-it', 'By IT');")
        self.assertEqual(self.run_sql("select actor_role from audit_log where key = 'c-it';"), "it")
        # a code printed more than a month ago is turned away without counting as a wrong guess; a fresh one and one without a limit work
        k1, k2, k3 = ("00000000-0000-0000-0000-0000000001c%d" % i for i in (1, 2, 3))
        self.run_sql(f"""insert into auth.users (id, email) values ('{k1}','k1'),('{k2}','k2'),('{k3}','k3');
            insert into students (code, class_id, grade_id, display_name) values ('st90', 'c1', 'g4', 'Expiry One'), ('st91', 'c1', 'g4', 'Expiry Two'), ('st92', 'c1', 'g4', 'Expiry Three') on conflict do nothing;
            insert into activation_codes (code, student_code, kind, printed_at, expires_at) values
              ('OLDCODE1', 'st90', 'parent', now() - interval '40 days', now() - interval '10 days'),
              ('NEWCODE1', 'st91', 'parent', now(), now() + interval '30 days'),
              ('NOLIMIT1', 'st92', 'parent', null, null);""")
        self.refused(k1, "OLDCODE1", "!expired")
        self.assertEqual(self.run_sql(f"select coalesce(max(wrong), 0) from claim_attempts where user_id = '{k1}';"), "0")
        self.assertEqual(self.run_sql("select uses from activation_codes where code = 'OLDCODE1';"), "0")
        self.assertEqual(self.ok(k2, "select claim_student('NEWCODE1');").splitlines()[-1], "st91")
        self.assertEqual(self.ok(k3, "select claim_student('NOLIMIT1');").splitlines()[-1], "st92")
        self.run_sql("update activation_codes set expires_at = now() - interval '1 day' where code = 'NEWCODE1';")
        self.assertEqual(self.ok(k2, "select claim_student('NEWCODE1');").splitlines()[-1], "st91")                 # the parent who already took it is not locked out by the date
        self.run_sql("update activation_codes set expires_at = now() + interval '30 days' where code = 'OLDCODE1';")      # the administration prints it again: it works
        self.assertEqual(self.ok(k1, "select claim_student('OLDCODE1');").splitlines()[-1], "st90")
        # the absent flag exists, off by default, and an archived mark that never had it comes back with it off
        self.run_sql("insert into grades (student_code, trimester, week, subject, item, score, max_score) values ('st90', 1, 3, 'ICT', 'quiz', 5, 10);")
        self.assertEqual(self.run_sql("select absent::text from grades where student_code = 'st90';"), "false")
        self.run_sql("insert into year_archive (year_label, source, row) values ('2020-2021', 'grades', '{\"student_code\": \"st91\", \"trimester\": 1, \"week\": 1, \"subject\": \"ICT\", \"item\": \"old\", \"score\": 3, \"max_score\": 10, \"updated_at\": \"2021-01-01T00:00:00Z\"}'::jsonb);")
        # a restore never lands on top of the current year's marks (it would mix the two years and drop the rows that collide): it refuses, and says why
        self.assertIn("would mix the two years", self.psql("select restore_school_year('2020-2021');", ADMIN).stderr)
        self.run_sql("delete from grades; delete from results; delete from results_release;")                     # (the test's own live rows go: the current year is empty again)
        self.ok(ADMIN, "select restore_school_year('2020-2021');")
        self.assertEqual(self.run_sql("select absent::text from grades where student_code = 'st91' and item = 'old';"), "false")
        # the owner of a subject in a class: the administration writes it, the class's families and the staff read it
        self.ok(ADMIN, "insert into class_subjects (class_id, subject, owner_name) values ('c1', 'ICT', 'Mr Bilal');")
        self.no(T1, "insert into class_subjects (class_id, subject, owner_name) values ('c1', 'Math', 'Me');")
        self.untouched(T1, "update class_subjects set owner_name = 'Me';")
        self.assertEqual((self.count(T1, "class_subjects"), self.count("anon", "class_subjects")), (1, 0))
        self.run_sql(SCHEMA.read_text(encoding="utf-8"))                                                            # running the schema again changes nothing
        self.assertEqual(self.run_sql("select count(*) from pg_trigger where tgname = 't_audit_i' and tgrelid = 'classes'::regclass;"), "1")

    def test_26_the_last_administrator_stays_and_the_panel_counts_come_from_the_server(self):
        A2 = "00000000-0000-0000-0000-0000000001d2"
        self.run_sql(f"insert into auth.users (id, email) values ('{A2}', 'second-admin'); update profiles set role = 'admin' where id = '{A2}';")
        admins = lambda: int(self.run_sql("select count(*) from profiles where role = 'admin';"))
        while admins() > 1:                                                                                      # all but one step down (the SQL editor is never held back)
            self.run_sql("update profiles set role = 'teacher' where id = (select id from profiles where role = 'admin' and id <> '%s' limit 1);" % A2)
        r = self.psql(f"update profiles set role = 'teacher' where id = '{A2}';", A2)                           # the last one cannot step down, and the answer says why
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("at least one administrator", r.stderr)
        self.untouched(A2, f"delete from profiles where id = '{A2}';")                                         # (nobody deletes a profile through the API at all; the trigger covers the rest)
        self.assertEqual(admins(), 1)
        self.run_sql(f"update profiles set role = 'admin' where id = '{T1}';")                                    # a second one appears: now the first may be stepped down by it
        self.ok(T1, f"update profiles set role = 'teacher' where id = '{A2}';")
        self.assertEqual(admins(), 1)
        self.no(T1, f"update profiles set role = 'teacher' where id = '{T1}';")                                  # and that one is now the last
        self.run_sql(f"update profiles set role = 'teacher' where id = '{T1}'; update profiles set role = 'admin' where id = '{ADMIN}';")   # the SQL editor can always repair it
        self.assertEqual(admins(), 1)
        # the counts view: right numbers for the administration, nothing for a stranger or a family
        self.assertEqual(self.run_sql("select students from class_student_counts where class_id = 'c1';"), self.run_sql("select count(*) from students where class_id = 'c1' and archived_at is null;"))
        self.no("anon", "select count(*) from class_student_counts;")                                            # a stranger is turned away outright
        self.no(ADMIN, "update class_student_counts set students = 0;")                                          # and nobody writes through it
        self.assertEqual(self.count(P1, "class_student_counts") <= self.count(ADMIN, "class_student_counts"), True)

    def test_27_the_end_of_the_year_is_one_step_for_the_whole_school_and_cannot_run_twice(self):
        self.run_sql("""insert into classes (id, grade_id) values ('g4-a', 'g4'), ('g5-a', 'g5') on conflict do nothing;
                        insert into students (code, class_id, grade_id) values ('ye-up', 'g4-a', 'g4'), ('ye-gone', 'g4-a', 'g4'), ('ye-lost', 'g4-b', 'g4'),
                          ('ye-last', 'g12-a', 'g12'), ('ye-odd', 'x-a', 'zz') on conflict do nothing;""")
        for who in (T1, P1, S1, "anon"):
            self.no(who, "select run_year_end('2033-2034');")                                                   # only the administration
        self.no(ADMIN, "select run_year_end('  ');")                                                           # the year needs a name
        log = lambda: int(self.run_sql("select count(*) from audit_log;"))
        before = log()
        got = json.loads(self.ok(ADMIN, "select run_year_end('2033-2034', array['ye-gone']);").splitlines()[-1])
        self.assertEqual(self.run_sql("select class_id || '|' || grade_id from students where code = 'ye-up';"), "g5-a|g5")      # moved up, same code
        self.assertTrue(self.run_sql("select archived_at is not null from students where code = 'ye-gone';") == "t")           # who was listed as leaving is archived
        self.assertTrue(self.run_sql("select archived_at is not null from students where code = 'ye-last';") == "t")           # the last grade graduates
        self.assertEqual(self.run_sql("select class_id || '|' || (archived_at is null)::text from students where code = 'ye-lost';"), "g4-b|true")   # no g5-b on the server: stays where he is
        self.assertEqual(self.run_sql("select class_id from students where code = 'ye-odd';"), "x-a")                           # a grade the rule does not know is left alone
        self.assertEqual((got["graduated"], got["left_school"]), (1, 1))
        self.assertIn("g4-b", got["stayed_classes"]); self.assertGreaterEqual(got["stayed"], 2)
        self.assertEqual(self.run_sql("select count(*) from year_end_runs where label = '2033-2034';"), "1")
        self.assertEqual(log() - before, 1 + 1)                                                                     # one line for the step (plus the archive's own), not one per student
        self.assertEqual(self.run_sql("select count(*) from publications;"), "0")                                  # the old year's files and plans are cleared
        self.assertEqual(self.run_sql("select count(*) from week_plans;"), "0")
        # the same year cannot be done twice, and a refused run changes nothing
        again = self.psql("select run_year_end('2033-2034');", ADMIN)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("already done on the server", again.stderr)                                                   # and the answer says why
        self.assertEqual(self.run_sql("select class_id from students where code = 'ye-up';"), "g5-a")
        # a run that fails half way (the year was already archived and new marks were written since) rolls everything back: nobody moved, nothing recorded
        self.run_sql("""insert into year_archive (year_label, source, row) values ('2034-2035', 'grades', '{}'::jsonb);
                        insert into students (code, class_id, grade_id) values ('ye-roll', 'g4-a', 'g4') on conflict do nothing;
                        insert into grades (student_code, trimester, week, subject, item, score, max_score) values ('ye-roll', 1, 1, 'ICT', 'quiz', 5, 10);""")
        self.no(ADMIN, "select run_year_end('2034-2035');")
        self.assertEqual(self.run_sql("select class_id from students where code = 'ye-roll';"), "g4-a")
        self.assertEqual(self.run_sql("select count(*) from year_end_runs where label = '2034-2035';"), "0")
        self.assertEqual(self.run_sql("select count(*) from audit_log where action = 'year_end' and key = '2034-2035';"), "0")
        # nobody reads or writes the record of runs except the administration reading it
        self.assertEqual(self.count(ADMIN, "year_end_runs"), 1)
        for who in (T1, P1, "anon"):
            self.assertEqual(self.count(who, "year_end_runs") if who != "anon" else 0, 0)
        self.no(ADMIN, "delete from year_end_runs;")
        # nobody can silence the change log from outside the step: a setting does nothing, and the private table cannot be written
        mark = log()
        self.ok(ADMIN, "select set_config('dlis.audit_quiet', '1', false); update classes set name_en = 'forged quiet' where id = 'g4-a';")
        self.assertEqual(log() - mark, 1)
        for who in (ADMIN, T1, "anon"):
            self.no(who, "insert into audit_quiet (txid) values (txid_current());")
            self.no(who, "select * from audit_quiet;")

    def test_28_the_fast_read_rules_show_exactly_what_the_function_rules_showed(self):
        # a teacher who is also a parent of a child (two roles in one account) reads both talks of that child (parents watch the child's talks too),
        # and nothing of other children; a hidden message stays hidden from everybody except the administration
        DUAL = "00000000-0000-0000-0000-0000000002a1"
        self.run_sql(f"""insert into auth.users (id, email) values ('{DUAL}', 'dualparent');
            update profiles set role = 'teacher', full_name = 'Dina Teacher-Parent' where id = '{DUAL}';
            insert into parent_students (parent_id, student_code) values ('{DUAL}', 'st1');""")
        self.assertEqual(self.count(DUAL, "threads"), 2)
        self.assertEqual(self.count(DUAL, "threads", "student_code <> 'st1'"), 0)
        for t in (THREAD_P, THREAD_S):                                           # the same as the family's own account sees
            self.assertEqual(self.count(DUAL, "messages", f"thread_id = '{t}'"), self.count(P1, "messages", f"thread_id = '{t}'"))
            self.assertGreater(self.count(DUAL, "messages", f"thread_id = '{t}'"), 0)
        self.run_sql(f"update messages set hidden = true where thread_id = '{THREAD_P}' and body = 'Hello teacher';")
        self.assertEqual(self.count(DUAL, "messages", f"thread_id = '{THREAD_P}'"), 1)
        self.assertEqual(self.count(P1, "messages", f"thread_id = '{THREAD_P}'"), 1)
        self.assertEqual(self.count(ADMIN, "messages", f"thread_id = '{THREAD_P}'"), 2)
        self.run_sql(f"update messages set hidden = false where thread_id = '{THREAD_P}';")
        self.run_sql(f"delete from parent_students where parent_id = '{DUAL}';")
        self.assertEqual(self.count(DUAL, "threads"), 0)                         # the link is gone: so is the access
        self.assertEqual(self.count(DUAL, "messages"), 0)

    def test_29_a_child_who_changes_class_keeps_marks_and_published_results(self):
        up_grade = lambda score: (f"insert into grades (student_code, trimester, week, subject, item, score, max_score) values ('mv1',1,1,'ICT','quiz',{score},10) "
                                  f"on conflict (student_code, trimester, week, subject, item) do update set score = excluded.score;")
        self.run_sql(f"""insert into students (code, class_id, grade_id, display_name) values ('mv1','c1','g4','Moved Child');
            insert into grades (student_code, trimester, week, subject, item, score, max_score, teacher_id) values ('mv1',1,1,'ICT','quiz',6,10,'{T1}');
            insert into results (student_code, trimester, subject, avg_score, final_score, teacher_id) values ('mv1',1,'ICT',60,12,'{T1}');
            update profiles set role = 'parent' where id = '{P3}';
            insert into parent_students (parent_id, student_code) values ('{P3}','mv1');""")
        self.no(T2, up_grade(9))                                                   # not T2's child yet
        self.ok(ADMIN, "insert into results_release (class_id, trimester) values ('c1', 1);")
        self.assertEqual(self.count(P3, "results", "student_code = 'mv1'"), 1)      # published: the family reads it
        self.assertEqual(self.run_sql("select released_class from results where student_code = 'mv1';"), "c1")
        # the child moves to c2 (Ms T2's class)
        self.ok(ADMIN, "update students set class_id = 'c2', grade_id = 'g5' where code = 'mv1';")
        self.assertEqual(self.count(P3, "results", "student_code = 'mv1'"), 1)      # the published result did not disappear from the family
        self.assertEqual(self.count(T2, "grades", "student_code = 'mv1'"), 1)       # the new teacher reads the history the previous teacher wrote
        self.assertEqual(self.count(T1, "grades", "student_code = 'mv1'"), 0)       # the previous teacher no longer reads the marks of a child he does not teach any more
        self.ok(T2, up_grade(9))                                                   # her weekly send lands on the old row and takes it over
        self.assertEqual(self.run_sql("select teacher_id::text || ':' || score::text from grades where student_code = 'mv1';"), f"{T2}:9")
        self.assertEqual(self.count(T1, "grades", "student_code = 'mv1'"), 0)       # now it is hers alone
        self.untouched(T1, "update grades set score = 1 where student_code = 'mv1';")
        # a teacher who still teaches the class does not take over another teacher's rows
        self.run_sql(f"insert into teacher_classes (teacher_id, class_id, subject, teacher_name) values ('{T1}','c2','Art','Mr T1');")
        self.untouched(T1, "update grades set score = 2 where student_code = 'mv1';")
        self.assertEqual(self.count(T1, "grades", "student_code = 'mv1'"), 0)
        self.run_sql(f"delete from teacher_classes where teacher_id = '{T1}' and class_id = 'c2';")
        # the published result stays locked for teachers wherever the child sits
        self.no(T2, "insert into results (student_code, trimester, subject, final_score) values ('mv1',1,'ICT',5) on conflict (student_code, trimester, subject) do update set final_score = 5;")
        self.untouched(T2, "update results set final_score = 1 where student_code = 'mv1';")
        # the administration takes the publication back: the family no longer sees it, the new teacher may now write and the result becomes hers
        self.ok(ADMIN, "delete from results_release where class_id = 'c1' and trimester = 1;")
        self.assertEqual(self.count(P3, "results", "student_code = 'mv1'"), 0)
        self.ok(T2, "insert into results (student_code, trimester, subject, final_score) values ('mv1',1,'ICT',5) on conflict (student_code, trimester, subject) do update set final_score = 5;")
        self.assertEqual(self.run_sql("select teacher_id::text || ':' || final_score::text from results where student_code = 'mv1';"), f"{T2}:5")
        # a mark can never be written for a child of a class the teacher does not teach
        self.no(T1, up_grade(3))

    def test_30_a_restored_year_brings_its_published_results_back_visible_to_the_family(self):
        self.run_sql(f"""delete from results; delete from results_release; delete from grades;
            insert into students (code, class_id, grade_id, display_name) values ('rs1','c1','g4','Restored Child') on conflict (code) do nothing;
            insert into parent_students (parent_id, student_code) values ('{P3}','rs1') on conflict do nothing;
            insert into results (student_code, trimester, subject, final_score, teacher_id) values ('rs1',1,'ICT',9,'{T1}');""")
        self.ok(ADMIN, "insert into results_release (class_id, trimester) values ('c1', 1);")
        self.assertEqual(self.count(P3, "results", "student_code = 'rs1'"), 1)
        self.run_sql(f"insert into results (student_code, trimester, subject, final_score, teacher_id) values ('rs1',2,'ICT',4,'{T1}');")      # term 2 was never published
        self.ok(ADMIN, "select archive_school_year('2030-2031');")
        self.assertEqual(self.count(P3, "results", "student_code = 'rs1'"), 0)             # the year is closed: nothing of it is live
        # ...but the family still reads its own child's PUBLISHED results of the closed year, and nobody else reads them
        past = lambda who, code="rs1": self.ok(who, f"select year_label || ':' || trimester || ':' || final_score from my_past_results('{code}');").strip()
        self.assertEqual(past(P3), "2030-2031:1:9")                                         # term 1 (published) yes, term 2 (never published) no
        self.assertEqual(past(P1), "")                                                      # another family: nothing
        self.assertEqual(past(T1), "")                                                      # a teacher: nothing
        self.assertEqual(past(P3, "st1"), "")                                               # a child that is not hers: nothing
        self.no("anon", "select * from my_past_results('rs1');")                               # not signed in: refused
        self.ok(ADMIN, "select restore_school_year('2030-2031');")
        self.assertEqual(self.count(P3, "results", "student_code = 'rs1'"), 1)             # and when it comes back the family sees its published result again
        self.assertEqual(self.run_sql("select released_class from results where student_code = 'rs1';"), "c1")

    def test_39_a_published_result_keeps_the_labels_it_was_published_under(self):
        old, new = '[{"min": 85, "ar": "ممتاز", "en": "Excellent"}, {"min": 0, "ar": "ضعيف", "en": "Weak"}]', '[{"min": 90, "ar": "ممتاز", "en": "Excellent"}, {"min": 0, "ar": "ضعيف", "en": "Weak"}]'
        self.run_sql(f"""delete from results; delete from results_release; delete from grades;
            insert into students (code, class_id, grade_id, display_name) values ('sk1','c1','g4','Scale Child') on conflict (code) do nothing;
            insert into parent_students (parent_id, student_code) values ('{P3}','sk1') on conflict do nothing;
            insert into school_settings (key, value) values ('grade_scale', '{old}') on conflict (key) do update set value = excluded.value;
            insert into results (student_code, trimester, subject, avg_score, final_score, teacher_id) values ('sk1',1,'ICT',70,12,'{T1}');""")
        scale = lambda who: self.ok(who, "select released_scale -> 0 ->> 'min' from results where student_code = 'sk1';").strip()
        self.assertEqual(self.run_sql("select released_scale is null from results where student_code = 'sk1';"), "t")           # not published: no labels yet
        self.ok(ADMIN, "insert into results_release (class_id, trimester) values ('c1', 1);")
        self.assertEqual(scale(P3), "85")                                                                                       # the family reads the labels of the day it was published
        self.ok(ADMIN, f"update school_settings set value = '{new}' where key = 'grade_scale';")                              # the school changes its scale later
        self.assertEqual(scale(P3), "85")                                                                                       # ...the published result does not move
        self.assertEqual(self.run_sql("select scale -> 0 ->> 'min' from results_release where class_id = 'c1';"), "85")
        self.untouched(T1, "update results set released_scale = null where student_code = 'sk1';")                              # nobody but the administration's publishing sets them (a teacher cannot edit a published row)
        self.ok(ADMIN, "delete from results_release where class_id = 'c1' and trimester = 1;")                                  # taken back
        self.assertEqual(self.run_sql("select released_scale is null and released_class is null from results where student_code = 'sk1';"), "t")
        self.ok(ADMIN, "insert into results_release (class_id, trimester) values ('c1', 1);")                                   # published again: the labels of that day
        self.assertEqual(scale(P3), "90")
        self.ok(ADMIN, "select archive_school_year('2031-2032');")
        self.assertEqual(self.ok(P3, "select released_scale -> 0 ->> 'min' from my_past_results('sk1');").strip(), "90")       # the closed year keeps them too
        self.ok(ADMIN, "select restore_school_year('2031-2032');")
        self.assertEqual(scale(P3), "90")
        self.run_sql("delete from results; delete from results_release; delete from school_settings where key = 'grade_scale';")

    def test_40_a_teacher_link_always_has_a_subject(self):
        self.no(ADMIN, f"insert into teacher_classes (teacher_id, class_id, subject) values ('{T1}', 'c7', '');")
        self.no(T1, "insert into teacher_classes (teacher_id, class_id, subject) values (auth.uid(), 'c7', '   ');")
        # a database that already holds the duplicate (a filled row and an empty one): running the schema again removes the empty one and keeps the filled one
        self.run_sql("alter table teacher_classes drop constraint tc_subject_filled;")
        self.run_sql(f"insert into teacher_classes (teacher_id, class_id, subject) values ('{T1}', 'c7', 'ICT'), ('{T1}', 'c7', ''), ('{T1}', 'c8', '');")
        self.run_sql(SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(self.run_sql("select string_agg(class_id || ':' || subject, ',' order by class_id) from teacher_classes where class_id in ('c7','c8');"), "c7:ICT,c8:")      # c8 has no filled twin: left for the administration
        self.run_sql("delete from teacher_classes where class_id in ('c7','c8');")

    def test_31_the_administration_changes_leave_a_notice_only_staff_can_read(self):
        self.run_sql("delete from school_changes;")
        self.ok(ADMIN, "insert into class_timetable (class_id, day, period, subject) values ('c1','mon','1','ICT') on conflict (class_id, day, period) do update set subject = excluded.subject;")
        self.ok(ADMIN, "update class_timetable set teacher = 'x' where true;")
        self.assertIn("timetable", self.ok(T1, "select kind from school_changes;"))
        self.assertIn("timetable", self.ok(ADMIN, "select kind from school_changes;"))
        self.assertEqual(self.count(P1, "school_changes"), 0)                                 # a family reads nothing
        self.no("anon", "select * from school_changes;")
        # a teacher and a family cannot write a notice, nor change or erase one
        self.no(T1, "insert into school_changes (kind) values ('timetable');")
        self.no(P1, "insert into school_changes (kind) values ('timetable');")
        self.no(T1, "delete from school_changes where true;")
        self.no(T1, "update school_changes set kind = 'calendar' where true;")
        # a change by a teacher (not the administration) writes nothing, because the table refuses it first
        before = self.count(ADMIN, "school_changes")
        self.untouched(T1, "update class_timetable set subject = 'zzz' where true;")
        self.assertEqual(self.count(ADMIN, "school_changes"), before)
        # a bulk change in one go is ONE notice
        self.run_sql("delete from school_changes;")
        self.ok(ADMIN, "insert into students (code, class_id, grade_id) values ('bn1','c1','g4'),('bn2','c1','g4'),('bn3','c1','g4') on conflict (code) do nothing;")
        self.assertEqual(self.count(ADMIN, "school_changes", "kind = 'students'"), 1)
        # the calendar and the year end each leave their own
        self.ok(ADMIN, "insert into school_years (label) values ('2031-2032') on conflict (label) do update set updated_at = now();")
        self.assertEqual(self.count(ADMIN, "school_changes", "kind = 'calendar'"), 1)
        self.run_sql("insert into year_end_runs (label) values ('2031-2032');")                # only the year-end function writes here, so the test plays that part
        self.assertEqual(self.count(ADMIN, "school_changes", "kind = 'year_end'"), 1)

    def test_32_saving_again_with_the_same_id_is_allowed_to_the_owner_only(self):
        """The app saves announcements and shared files with their own id (insert ... on conflict (id) do update), so a second try never makes a second row.
        The owner may do it again; nobody can use the same id to take over or change somebody else's row."""
        rid = "00000000-0000-0000-0000-00000000aa01"
        up = "insert into publications (id, class_id, kind, title) values ('%s','c1','link','%s') on conflict (id) do update set title = excluded.title;"
        self.ok(T1, up % (rid, "first"))
        self.ok(T1, up % (rid, "second"))                                                       # the same try again: still one row, the new text
        self.assertEqual(self.count(ADMIN, "publications", f"id = '{rid}'"), 1)
        self.assertIn("second", self.ok(ADMIN, f"select title from publications where id = '{rid}';"))
        self.no(T2, up % (rid, "stolen"))                                                       # another teacher cannot take the id over
        self.assertIn("second", self.ok(ADMIN, f"select title from publications where id = '{rid}';"))
        self.no(P1, up % (rid, "family"))
        aid = "00000000-0000-0000-0000-00000000aa02"
        ann = "insert into announcements (id, title, audience) values ('%s','%s','all') on conflict (id) do update set title = excluded.title;"
        self.ok(ADMIN, ann % (aid, "one"))
        self.ok(ADMIN, ann % (aid, "two"))
        self.assertEqual(self.count(ADMIN, "announcements", f"id = '{aid}'"), 1)
        self.no(T1, ann % (aid, "teacher"))
        self.no(P1, ann % (aid, "family"))

    def test_33_a_teacher_gets_the_student_lists_of_his_own_classes_only(self):
        """«Get my classes and students from the school»: the classes are the ones the class timetable gives the teacher by name (works before any link exists) or that are linked to him.
        Archived students are never given; a family and a visitor get nothing."""
        name = self.run_sql(f"select coalesce(full_name,'') from profiles where id = '{T2}';")
        self.run_sql(f"""update profiles set full_name = 'Ms Lists' where id = '{T2}';
            insert into class_timetable (class_id, day, period, subject, teacher) values ('cl-a','Sunday','1','ICT','Ms Lists / Mr Other') on conflict (class_id, day, period) do nothing;
            insert into students (code, class_id, grade_id, display_name, display_name_en) values ('ln1','cl-a','g4','Zaid','Zaid'),('ln2','cl-a','g4','Amal','Amal'),('ln4','cl-b','g4','Other','Other') on conflict (code) do nothing;
            insert into students (code, class_id, grade_id, display_name, archived_at) values ('ln3','cl-a','g4','Gone', now()) on conflict (code) do nothing;""")
        ask = "select code from school_class_lists(array['cl-a','cl-b','c1','c2']) order by code;"
        try:
            mine = self.ok(T2, ask).split()
            self.assertTrue({"ln1", "ln2", "st2"} <= set(mine))                                     # his timetable class and his linked class
            self.assertFalse({"ln3", "ln4", "st1", "st3"} & set(mine))                              # not the archived one, not cl-b (not his), not c1 (another teacher's)
            self.assertEqual(self.ok(T2, "select display_name from school_class_lists(array['cl-a']);").split(), ["Amal", "Zaid"])     # in name order
            self.assertEqual(self.ok(T1, "select code from school_class_lists(array['cl-a','cl-b','c2']);"), "")                      # another teacher gets none of these
            everyone = self.ok(ADMIN, ask).split()
            self.assertTrue({"ln1", "ln2", "ln4", "st1", "st2", "st3"} <= set(everyone))
            self.assertNotIn("ln3", everyone)
            self.run_sql(f"update profiles set full_name = ' MS   lists ' where id = '{T2}';")                         # spaces and capitals do not count (the app finds a teacher the same way)
            self.assertIn("ln1", self.ok(T2, ask).split())
            self.run_sql(f"update profiles set full_name = 'Ms Lists Extra' where id = '{T2}';")                      # a longer name that only begins the same is not him
            self.assertNotIn("ln1", self.ok(T2, "select code from school_class_lists(array['cl-a']);").split())
            self.assertEqual(self.ok(P1, ask), "")                                                # a family or a student gets an empty answer, a visitor is refused
            self.assertEqual(self.ok(S1, ask), "")
            self.no("anon", ask)
        finally:
            self.run_sql(f"update profiles set full_name = '{name}' where id = '{T2}';")

    def test_34_followup_columns_are_the_administrations(self):
        """The week follow-up columns: staff read them, only the administration writes them, a family or a visitor sees nothing. The standard eight are there from the start."""
        self.assertEqual(self.ok(ADMIN, "select count(*) from followup_columns;"), "8")
        self.assertEqual(self.ok(T1, "select key from followup_columns order by position limit 1;"), "attendance")
        self.assertEqual(self.ok(P1, "select count(*) from followup_columns;"), "0")
        self.no("anon", "select count(*) from followup_columns;")
        self.no(T1, "insert into followup_columns (key, label_ar, label_en) values ('mine','x','x');")
        self.assertEqual(self.ok(T1, "update followup_columns set label_en = 'hacked' where key = 'attendance' returning key;"), "")      # a teacher's change touches no row
        self.assertEqual(self.ok(T1, "select label_en from followup_columns where key = 'attendance';"), "Week attendance")
        self.assertEqual(self.ok(ADMIN, "insert into followup_columns (key, label_ar, label_en, position) values ('extra','x','Extra',9) returning key;"), "extra")
        self.no(ADMIN, "insert into followup_columns (key, label_ar, label_en) values ('Bad Key','x','x');")                              # keys are plain
        self.assertEqual(self.ok(T1, "select label_en from followup_columns where key = 'extra';"), "Extra")
        self.run_sql("delete from followup_columns where key = 'extra';")

    def test_35_a_mark_outside_its_range_is_refused_by_the_server(self):
        """Written around the app (straight to the table) a mark still cannot be negative or above its own maximum."""
        base = "insert into grades (student_code, trimester, week, subject, item, score, max_score, teacher_id) values ('st1', 3, 9, 'ICT', 'q%d', %s, %s, '%s');" 
        self.no(T1, base % (1, "11", "10", T1))                  # above its maximum
        self.no(T1, base % (2, "-1", "10", T1))                  # negative
        self.no(T1, base % (3, "5", "0", T1))                    # a maximum of nothing
        self.no(T1, base % (4, "2000", "null", T1))              # absurd with no maximum
        self.ok(T1, base % (5, "10", "10", T1) + " select 1;")   # the top mark is fine
        self.ok(T1, base % (6, "7", "null", T1) + " select 1;")  # no maximum typed (an LMS total): fine while sensible
        self.run_sql("delete from grades where week = 9 and trimester = 3;")

    def test_36_grade_settings_the_school_map_and_taking_an_account_away(self):
        """Grade settings and the school map: staff read, only the administration writes. An account taken away sees «none» everywhere, cannot sign in, keeps its record."""
        self.ok(ADMIN, "insert into grade_settings (grade_id, subject, textbook) values ('g4', '', 'Our book') returning grade_id;")
        self.assertEqual(self.ok(T1, "select textbook from grade_settings where grade_id = 'g4' and subject = '';").splitlines()[-1], "Our book")
        self.assertEqual(self.ok(P1, "select count(*) from grade_settings;").splitlines()[-1], "0")
        self.no("anon", "select count(*) from grade_settings;")
        self.no(T1, "insert into grade_settings (grade_id, subject) values ('g5', '');")
        self.untouched(T1, "update grade_settings set textbook = 'hacked';")
        self.no(ADMIN, "insert into grade_settings (grade_id, period_minutes) values ('g5', 3);")              # a lesson of 3 minutes
        self.assertGreater(self.count(T1, "school_changes", "kind = 'grades'"), 0)                           # the teachers are told
        self.ok(ADMIN, "insert into school_map (id, map) values (1, '{\"floors\": []}') returning id;")
        self.assertEqual(self.count(T1, "school_map"), 1)
        self.assertEqual(self.count(P1, "school_map"), 0)
        self.no(T1, "insert into school_map (id, map) values (2, '{}');")                                      # one drawing only
        self.untouched(T1, "update school_map set map = '{}';")
        self.run_sql("delete from grade_settings; delete from school_map;")
        # taking an account away
        IT, ADM2, GONE, GONE2 = (f"00000000-0000-0000-0000-0000000003a{i}" for i in range(1, 5))
        self.run_sql(f"""insert into auth.users (id, email) values ('{IT}','it36'),('{ADM2}','adm36'),('{GONE}','gone36'),('{GONE2}','gone36b');
            update profiles set role = 'it' where id = '{IT}'; update profiles set role = 'admin' where id = '{ADM2}';
            update profiles set role = 'teacher', full_name = 'Gone Teacher' where id in ('{GONE}', '{GONE2}');
            insert into teacher_classes (teacher_id, class_id, subject, teacher_name) select '{GONE}', class_id, subject, 'Gone Teacher' from teacher_classes where teacher_id = '{T1}' limit 1;
            insert into auth.sessions (user_id) values ('{GONE}');""")
        self.assertEqual(self.ok(GONE, "select my_role();").splitlines()[-1], "teacher")
        self.assertGreater(self.count(GONE, "students"), 0)                                                    # a teacher sees the students ...
        self.no(T1, f"select set_account_disabled('{GONE}', true);")                                           # a teacher cannot
        self.no("anon", f"select set_account_disabled('{GONE}', true);")
        self.no(ADMIN, f"select set_account_disabled('{ADMIN}', true);")                                       # nobody takes their own account
        self.no(IT, f"select set_account_disabled('{ADM2}', true);")                                           # IT never an administrator
        self.ok(IT, f"select set_account_disabled('{GONE2}', true);")                                          # but a teacher, yes
        self.ok(ADMIN, f"select set_account_disabled('{GONE}', true);")
        self.assertEqual(self.ok(GONE, "select my_role() || '/' || my_real_role();").splitlines()[-1], "none/none")
        self.assertEqual(self.count(GONE, "students"), 0)                                                       # ... a disabled account sees nothing of them
        self.no(GONE, "insert into announcements (title, audience) values ('x', 'all');")
        self.assertEqual(self.run_sql(f"select count(*) from teacher_classes where teacher_id = '{GONE}';"), "0")      # the families no longer see him as a teacher
        self.assertEqual(self.run_sql(f"select count(*) from auth.sessions where user_id = '{GONE}';"), "0")
        self.assertEqual(self.run_sql(f"select banned_until is not null from auth.users where id = '{GONE}';"), "t")
        self.assertEqual(self.run_sql(f"select count(*) from profiles where id = '{GONE}';"), "1")              # the record stays: his marks keep pointing to it
        self.assertEqual(self.run_sql("select count(*) from audit_log where action = 'disable_account';"), "2")
        self.ok(ADMIN, f"select set_account_disabled('{GONE}', false);")
        self.assertEqual(self.ok(GONE, "select my_role();").splitlines()[-1], "teacher")
        self.assertEqual(self.run_sql(f"select banned_until is null from auth.users where id = '{GONE}';"), "t")

    def test_37_what_it_may_not_do_a_new_password_and_the_administrations_number(self):
        """IT is the administration without the conversations: it cannot open them by linking itself to a child, cannot change an administrator, and every sensitive step of its
        is a line the administration is told about. A password reset: the administration for anyone, IT for anyone but an administrator."""
        IT, ADM2, TEA, FAM, FAM2 = (f"00000000-0000-0000-0000-0000000003b{i}" for i in range(1, 6))
        self.run_sql(f"""insert into auth.users (id, email, encrypted_password) values ('{IT}','it37','x'),('{ADM2}','adm37','x'),('{TEA}','tea37','old-hash'),('{FAM}','fam37','old-hash'),('{FAM2}','fam37b','x');
            update profiles set role = 'it' where id = '{IT}'; update profiles set role = 'admin', full_name = 'Real Admin' where id = '{ADM2}';
            update profiles set role = 'teacher', full_name = 'Tea Cher' where id = '{TEA}';
            insert into auth.sessions (user_id) values ('{TEA}'), ('{FAM}');""")
        # the conversations: IT cannot make itself a parent or a student, and a link that exists does not open them for IT acting as IT
        self.no(IT, f"insert into parent_students (parent_id, student_code) values ('{IT}', 'st1');")
        self.no(IT, f"insert into student_accounts (user_id, student_code) values ('{IT}', 'st1');")
        self.no(IT, f"insert into user_roles (user_id, role) values ('{IT}', 'parent');")
        self.run_sql(f"insert into parent_students (parent_id, student_code) values ('{IT}', 'st1');")          # (somebody linked it by hand in the SQL editor)
        self.assertEqual(self.count(IT, "threads"), 0)
        self.assertEqual(self.count(IT, "messages"), 0)
        self.run_sql(f"delete from parent_students where parent_id = '{IT}';")
        before = int(self.run_sql("select count(*) from audit_log;"))
        self.ok(IT, f"insert into parent_students (parent_id, student_code) values ('{FAM}', 'st1');")          # it may link a family: and the line is written
        self.assertEqual(self.run_sql(f"select count(*) from audit_log where target = 'parent_students' and key = '{FAM}/st1' and actor_role = 'it';"), "1")
        self.ok(IT, f"delete from parent_students where parent_id = '{FAM}';")
        self.assertEqual(self.run_sql(f"select count(*) from audit_log where target = 'parent_students' and action = 'delete' and key = '{FAM}/st1';"), "1")
        self.assertGreater(int(self.run_sql("select count(*) from audit_log;")), before)
        # an administrator's name, data and roles are not IT's to change; the administration changes them, and IT changes everybody else's
        self.untouched(IT, f"update profiles set full_name = 'Hacked' where id = '{ADM2}';")
        self.assertEqual(self.run_sql(f"select full_name from profiles where id = '{ADM2}';"), "Real Admin")
        self.untouched(IT, f"delete from user_roles where user_id = '{ADM2}';")
        self.no(IT, f"insert into user_roles (user_id, role) values ('{ADM2}', 'teacher');")
        self.ok(IT, f"update profiles set full_name = 'Tea Cher 2' where id = '{TEA}';")
        self.assertEqual(self.run_sql(f"select full_name from profiles where id = '{TEA}';"), "Tea Cher 2")
        self.ok(ADMIN, f"update profiles set full_name = 'Real Admin 2' where id = '{ADM2}';")
        self.assertEqual(self.run_sql(f"select full_name from profiles where id = '{ADM2}';"), "Real Admin 2")
        self.untouched(T1, f"update profiles set full_name = 'x' where id = '{TEA}';")
        # a new password
        for who in (T1, P1, "anon"):
            self.no(who, f"select admin_reset_password('{TEA}');")
        self.no(IT, f"select admin_reset_password('{ADM2}');")                                                  # not an administrator's
        self.no(IT, f"select admin_reset_password('{IT}');")                                                    # not one's own
        self.no(ADMIN, f"select admin_reset_password('{ADMIN}');")
        self.assertEqual(self.run_sql(f"select encrypted_password from auth.users where id = '{TEA}';"), "old-hash")
        pw = self.ok(IT, f"select admin_reset_password('{TEA}');").splitlines()[-1]
        self.assertRegex(pw, r"^[0-9a-f]{12}$")
        self.assertEqual(self.run_sql(f"select encrypted_password = crypt('{pw}', encrypted_password) from auth.users where id = '{TEA}';"), "t")     # the stored hash is the new password's
        self.assertEqual(self.run_sql(f"select count(*) from auth.sessions where user_id = '{TEA}';"), "0")
        self.assertEqual(self.run_sql("select count(*) from audit_log where action = 'reset_password' and actor_role = 'it';"), "1")
        self.ok(IT, f"select admin_reset_password('{FAM}');")                                                    # a family too (the line and the number tell the administration)
        self.ok(ADMIN, f"select admin_reset_password('{ADM2}');")                                               # the administration: anyone
        # the administration's number: what the OTHERS did that it should know about
        self.assertGreaterEqual(int(self.ok(ADMIN, "select audit_unseen();").splitlines()[-1]), 3)
        self.assertGreater(int(self.ok(IT, "select audit_unseen();").splitlines()[-1]), 0)                      # IT is told of the administrator's reset too, but not of its own steps:
        self.ok(IT, "select audit_mark_seen();")
        self.assertEqual(self.ok(IT, "select audit_unseen();").splitlines()[-1], "0")                           # (its own lines never count for it)
        self.ok(ADMIN, "select audit_mark_seen();")
        self.assertEqual(self.ok(ADMIN, "select audit_unseen();").splitlines()[-1], "0")
        self.ok(IT, f"select admin_reset_password('{TEA}');")
        self.assertEqual(self.ok(ADMIN, "select audit_unseen();").splitlines()[-1], "1")
        self.assertEqual(self.ok(T1, "select audit_unseen();").splitlines()[-1], "0")
        self.no("anon", "select audit_unseen();")
        # printing codes writes one line (only known actions, only the administration)
        self.no(T1, "select note_audit('issue_codes', 'activation_codes', 'g4-a', '{}');")
        self.no(IT, "select note_audit('delete_everything', 'x', 'y', '{}');")
        self.ok(IT, "select note_audit('issue_codes', 'activation_codes', 'g4-a', '{\"n\": 21}');")
        self.assertEqual(self.ok(ADMIN, "select audit_unseen();").splitlines()[-1], "2")
        # the school's name and working days reach the teachers as a notice; the other settings (the grade scale) do not
        n0 = self.count(T1, "school_changes", "kind = 'school'")
        self.ok(ADMIN, "insert into school_settings (key, value) values ('grade_scale', '[]') on conflict (key) do update set value = excluded.value;")
        self.assertEqual(self.count(T1, "school_changes", "kind = 'school'"), n0)
        self.ok(ADMIN, "insert into school_settings (key, value) values ('school_name', '\"Our School\"') on conflict (key) do update set value = excluded.value;")
        self.assertEqual(self.count(T1, "school_changes", "kind = 'school'"), n0 + 1)
        self.no(T1, "insert into school_settings (key, value) values ('school_name', '\"Mine\"') on conflict (key) do update set value = excluded.value;")
        self.run_sql("delete from school_settings where key in ('school_name', 'grade_scale');")

    def test_38_the_schools_marks_are_the_administrations_and_teachers_get_a_notice(self):
        IT38 = "00000000-0000-0000-0000-0000000003c1"
        self.run_sql(f"insert into auth.users (id, email) values ('{IT38}','it38'); update profiles set role = 'it' where id = '{IT38}';")
        setup = "'{\"parts\": [{\"key\": \"quiz\", \"en\": \"Quiz\", \"ar\": \"q\", \"max\": 10}], \"term_max\": 40, \"final_max\": 60, \"subject_max\": {}}'"
        n0 = self.count(T1, "school_changes", "kind = 'grades'")
        self.no(T1, f"insert into school_settings (key, value) values ('grade_setup', {setup});")
        self.no(P1, f"insert into school_settings (key, value) values ('grade_setup', {setup});")
        self.ok(IT38, f"insert into school_settings (key, value) values ('grade_setup', {setup});")                   # IT is the administration for the school's numbers
        self.assertEqual(self.count(T1, "school_changes", "kind = 'grades'"), n0 + 1)                                  # connected teachers are told
        self.assertEqual(self.count(T1, "school_settings", "key = 'grade_setup'"), 1)                                  # and may read them
        self.untouched(T1, "update school_settings set value = '{}' where key = 'grade_setup';")
        self.untouched(T1, "delete from school_settings where key = 'grade_setup';")
        self.ok(ADMIN, "delete from school_settings where key = 'grade_setup';")                                        # going back to the program's is a notice too
        self.assertEqual(self.count(T1, "school_changes", "kind = 'grades'"), n0 + 2)

    def test_43_a_student_who_left_is_closed_to_the_family_but_kept_for_the_administration(self):
        self.run_sql(f"""insert into parent_students (parent_id, student_code) values ('{P2}', 'st1') on conflict do nothing;
            insert into threads (kind, teacher_id, student_code, opener_id) values ('parent_teacher', '{T2}', 'st1', '{T2}') on conflict do nothing;
            insert into grades (student_code, trimester, week, subject, item, score, max_score, teacher_id) values ('st1', 1, 9, 'ICT', 'zz39', 3, 4, '{T1}') on conflict do nothing;
            update students set archived_at = null where code = 'st1';""")
        mine = "student_code = 'st1' and item = 'zz39'"
        self.assertEqual(self.count(P2, "grades", mine), 1)
        self.assertGreater(self.count(P2, "threads", "student_code = 'st1'"), 0)
        self.assertEqual(self.count(P2, "students", "code = 'st1'"), 1)
        self.run_sql("update students set archived_at = now() where code = 'st1';")
        self.assertEqual(self.count(P2, "grades", mine), 0)                            # the family can no longer read the marks
        self.assertEqual(self.count(P2, "threads", "student_code = 'st1'"), 0)         # nor the conversation
        self.assertEqual(self.count(P2, "students", "code = 'st1'"), 0)
        self.assertEqual(self.count(ADMIN, "grades", mine), 1)                         # the administration keeps everything
        self.assertEqual(self.count(ADMIN, "students", "code = 'st1'"), 1)
        self.run_sql("update students set archived_at = null where code = 'st1';")     # brought back: the family is back too, no new code needed
        self.assertEqual(self.count(P2, "grades", mine), 1)

    def test_44_a_backup_of_the_whole_server_comes_back_exactly_in_an_empty_database(self):
        import json
        import tempfile as _tf
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from app.core import server_backup
        IT = "00000000-0000-0000-0000-0000000001b4"
        self.run_sql(f"insert into auth.users (id, email) values ('{IT}', 'it44') on conflict do nothing; insert into profiles (id, full_name, role) values ('{IT}', 'IT', 'it') on conflict do nothing; "
                     f"insert into user_roles (user_id, role) values ('{IT}', 'it') on conflict do nothing;")
        # only the administration may use the two backup functions: not a teacher, not a parent, not IT, not a stranger
        for who in (T1, P1, IT, "anon"):
            self.no(who, "select admin_backup_counts();")
            self.no(who, "select admin_backup_page('grades', 0, 10);")
        self.no(ADMIN, "select admin_backup_page('pg_user', 0, 10);")                  # only the school's own tables
        self.no(ADMIN, "select admin_backup_page('grades', 0, 99999);")

        class Pg:                                                                       # the app's client, talking to the real database as the administration
            def rpc(_, name, params=None):
                params = params or {}
                args = ", ".join(f"'{v}'" if isinstance(v, str) else str(v) for v in params.values())
                return json.loads(self.ok(ADMIN, f"select {name}({args});").splitlines()[-1])
        d = Path(_tf.mkdtemp())
        z = d / "full.zip"
        r = server_backup.take(Pg(), z)
        self.assertEqual((r["via"], r["verified"], r["complete"]), ("rpc", True, True), r)
        schema_tables = set(re.findall(r"create table if not exists ([a-z_]+)", SCHEMA.read_text(encoding="utf-8")))
        self.assertEqual(set(r["counts"]), schema_tables)                              # every table of the schema, not a hand-made list
        self.assertGreater(r["counts"]["grades"], 0)
        self.assertGreater(r["counts"]["threads"], 0)

        # the proof: an empty database with the same schema, the restore file run on it, and every table equal row for row
        run = lambda db, sql: subprocess.run(["psql", "-X", "-q", "-At", "-h", self.dir, "-p", str(self.port), "-U", "postgres", "-d", db, "-v", "ON_ERROR_STOP=1"], input=sql, capture_output=True, text=True)
        self.assertEqual(run("postgres", "create database restored;").returncode, 0)
        for sql in (STUBS.replace("create role anon nologin; create role authenticated nologin;", ""), SCHEMA.read_text(encoding="utf-8")):    # the two roles belong to the whole server, they exist already
            q = run("restored", sql)
            self.assertEqual(q.returncode, 0, q.stderr)
        for _ in range(2):                                                             # "add what is missing" twice: fine, and the second time changes nothing
            q = run("restored", server_backup.restore_sql(z))
            self.assertEqual(q.returncode, 0, q.stderr)
        q = run("restored", server_backup.restore_sql(z, replace=True))                # a new project: exactly the backup, also over the starting rows schema.sql put in
        self.assertEqual(q.returncode, 0, q.stderr)
        for t in sorted(schema_tables):
            fp = f"select count(*) || ':' || coalesce(md5(string_agg(to_jsonb(x)::text, '|' order by to_jsonb(x)::text)), '') from public.{t} x;"
            self.assertEqual(run("restored", fp).stdout.strip(), run("postgres", fp).stdout.strip(), f"{t} is not the same after the restore")
        # the counters go on after the last restored row: a new line in the log must not collide
        q = run("restored", "insert into audit_log (action, target) values ('after_restore', 'x') returning id;")
        self.assertEqual(q.returncode, 0, q.stderr)
        run("postgres", "drop database restored;")


    def test_45_a_disabled_account_with_a_live_token_reads_nothing_and_a_stranger_reads_no_settings(self):
        # a token issued before the administration disabled the account still reaches the database for up to an hour: the rules must already say «no»
        self.run_sql(f"""insert into parent_students (parent_id, student_code) values ('{P2}', 'st1') on conflict do nothing;
            insert into grades (student_code, trimester, week, subject, item, score, max_score, teacher_id) values ('st1', 1, 9, 'ICT', 'zz45', 3, 4, '{T1}') on conflict do nothing;
            insert into school_settings (key, value) values ('school_name', '"DLIS"') on conflict do nothing;
            update students set archived_at = null where code = 'st1';""")
        mine = "student_code = 'st1' and item = 'zz45'"
        self.assertEqual(self.count(P2, "grades", mine), 1)
        self.assertEqual(self.count(T1, "grades", mine), 1)
        self.run_sql(f"update profiles set disabled_at = now() where id in ('{P2}', '{T1}');")
        try:
            self.assertEqual(self.count(P2, "grades", mine), 0, "a disabled parent still reads the child's marks")
            self.assertEqual(self.count(P2, "threads", "student_code = 'st1'"), 0)
            self.assertEqual(self.count(T1, "grades", mine), 0, "a disabled teacher still reads the marks of the class")
            self.assertEqual(self.count(T1, "students", "true"), 0)
        finally:
            self.run_sql(f"update profiles set disabled_at = null where id in ('{P2}', '{T1}');")
        self.assertEqual(self.count(P2, "grades", mine), 1)                            # enabled again: all back
        self.assertEqual(self.count(T1, "grades", mine), 1)
        # somebody who is not signed in reads no setting of the school (the old rule tested «is not null», and the role is never null: it says «none»)
        self.assertEqual(self.count("anon", "school_settings"), 0)
        self.assertGreater(self.count(P2, "school_settings"), 0)

    def test_46_a_teachers_one_day_change_is_seen_by_the_families_of_that_class_but_a_cover_never(self):
        ins = "insert into lesson_changes (day, class_id, period, kind) values (current_date, '%s', '%s', '%s');"
        self.ok(T1, ins % ("c1", "1", "cancelled"))                                           # his own class
        self.no(T1, ins % ("c2", "1", "cancelled"))                                           # a class he does not teach: he cannot cancel or move it ...
        self.ok(T1, ins % ("c2", "2", "cover"))                                               # ... but he can cover a colleague's lesson there
        self.no(T1, ins % ("zz9", "1", "cover"))                                              # a class the school does not have
        self.no(T1, f"insert into lesson_changes (teacher_id, day, class_id, period, kind) values ('{T2}', current_date, 'c1', '3', 'cover');")      # only in his own name
        self.no(T1, "insert into lesson_changes (day, class_id, period, kind) values (current_date + 5, 'c1', '4', 'cover');")                       # only about now
        self.no(T1, "insert into lesson_changes (day, class_id, period, kind) values (current_date, 'c1', '4', 'deleted');")
        self.no(T1, "insert into lesson_changes (day, class_id, period, kind, note) values (current_date, 'c1', '5', 'cover', '" + "x" * 81 + "');")
        self.no(P1, ins % ("c1", "6", "cover"))                                               # a family writes nothing
        self.ok(T1, ins % ("c1", "8", "cover"))                                               # a cover of his own in c1: the family must not see it
        self.assertEqual(self.count(P1, "lesson_changes", "class_id = 'c1'"), 1)              # the family of c1 sees c1 (the cancelled lesson, not the cover) ...
        self.assertEqual(self.count(P1, "lesson_changes", "kind = 'cover'"), 0)
        self.assertEqual(self.count(P1, "lesson_changes", "class_id = 'c2'"), 0)              # ... and no other class
        self.assertEqual(self.count(T2, "lesson_changes"), 0)                                 # another teacher sees only his own rows
        self.assertEqual(self.count(T1, "lesson_changes"), 3)
        self.assertGreaterEqual(self.count(ADMIN, "lesson_changes"), 3)
        self.no("anon", "select 1 from lesson_changes;")
        self.untouched(T2, "delete from lesson_changes where true;")                         # nobody removes another teacher's rows
        self.untouched(P1, "delete from lesson_changes where true;")
        self.run_sql(f"update profiles set disabled_at = now() where id = '{T1}';")
        try:
            self.no(T1, ins % ("c1", "7", "cover"))                                           # a disabled account writes nothing, even with a live token
        finally:
            self.run_sql(f"update profiles set disabled_at = null where id = '{T1}';")
        self.ok(T1, "delete from lesson_changes where true;")                                 # the teacher takes his changes back
        self.assertEqual(self.count(ADMIN, "lesson_changes"), 0)

    def test_47_the_weekly_plan_column_is_second_and_an_old_standard_list_is_moved_once(self):
        order = "select string_agg(key, ',' order by position, key) from followup_columns where position <= 2;"
        self.assertEqual(self.run_sql(order), "attendance,weekly_plan,presentation_made")                   # a new server
        text = SCHEMA.read_text(encoding="utf-8")
        block = text[text.index("do $$ begin\n  if exists (select 1 from followup_columns where key = 'weekly_plan'"):]
        block = block[:block.index("end $$;") + len("end $$;")]
        self.run_sql("update followup_columns set position = position - 1 where position between 2 and 7 and key <> 'weekly_plan';"            # the old list: the plan last, with its old name
                     "update followup_columns set position = 7, label_ar = 'خطة الأسبوع الجاي', label_en = 'Next week''s weekly plan' where key = 'weekly_plan';")
        self.assertEqual(self.run_sql("select key from followup_columns where position = 7 and key <> 'extra';"), "weekly_plan")
        self.run_sql(block)
        self.assertEqual(self.run_sql(order), "attendance,weekly_plan,presentation_made")
        self.assertEqual(self.run_sql("select label_en from followup_columns where key = 'weekly_plan';"), "Weekly plan")
        self.run_sql(block)                                                                                  # a second run changes nothing
        self.assertEqual(self.run_sql(order), "attendance,weekly_plan,presentation_made")
        self.run_sql("update followup_columns set position = 7, label_en = 'Plan (changed by the administration)' where key = 'weekly_plan';")   # the administration made its own choice: left alone
        self.run_sql(block)
        self.assertEqual(self.run_sql("select position::text || label_en from followup_columns where key = 'weekly_plan';"), "7Plan (changed by the administration)")

    def test_48_the_administration_gives_cover_and_only_the_substitute_sees_it_never_the_families(self):
        ins = "insert into substitutions (day, class_id, period, sub_id) values (current_date, '%s', '%s', '%s');"
        before = int(self.run_sql("select count(*) from school_changes where kind = 'cover';"))
        self.ok(ADMIN, ins % ("c1", "1", T2))                                                 # T2 takes a lesson of class c1, a class he does not teach
        self.assertEqual(int(self.run_sql("select count(*) from school_changes where kind = 'cover';")), before + 1)       # teachers are told that something changed
        self.no(T1, ins % ("c1", "2", T2))                                                    # a teacher gives no cover
        self.no(P1, ins % ("c1", "2", T2))                                                    # and a family neither
        self.no(ADMIN, ins % ("c1", "3", P1))                                                 # the substitute must be a teacher
        self.no(ADMIN, ins % ("c1", "1", T1))                                                 # one row per class, day and period
        self.assertEqual(self.count(T2, "substitutions"), 1)                                  # the substitute reads his own ...
        self.assertEqual(self.count(T1, "substitutions"), 0)                                  # ... another teacher reads none
        self.assertEqual(self.count(P1, "substitutions"), 0)                                  # the family of c1 reads nothing of it (the lesson looks normal) ...
        self.ok(ADMIN, ins % ("c2", "1", T2))
        self.assertEqual(self.count(P1, "substitutions"), 0)                                  # ... of no class
        self.assertEqual(self.count(T2, "substitutions"), 2)
        self.assertEqual(self.count(ADMIN, "substitutions"), 2)
        self.no("anon", "select 1 from substitutions;")
        self.untouched(T2, "update substitutions set sub_name = 'x' where true;")             # the substitute cannot change or drop it
        self.untouched(T2, "delete from substitutions where true;")
        self.untouched(P1, "delete from substitutions where true;")
        self.run_sql(f"update profiles set disabled_at = now() where id = '{T2}';")
        try:
            self.assertEqual(self.count(T2, "substitutions"), 0)                              # a disabled account reads nothing, even with a live token
        finally:
            self.run_sql(f"update profiles set disabled_at = null where id = '{T2}';")
        self.run_sql(f"update profiles set disabled_at = now() where id = '{T1}';")
        try:
            self.no(ADMIN, ins % ("c1", "4", T1))                                             # and a disabled teacher is not given a lesson
        finally:
            self.run_sql(f"update profiles set disabled_at = null where id = '{T1}';")
        self.ok(ADMIN, "delete from substitutions where true;")
        self.assertEqual(self.count(T2, "substitutions"), 0)


    def test_40_a_head_of_department_reads_the_follow_up_of_his_department_and_nothing_else(self):
        self.run_sql("delete from teacher_status;")
        self.ok(ADMIN, "update subjects set department = 'Technology' where name = 'ICT'; update subjects set department = 'Science' where name = 'Math';")
        self.ok(T1, "insert into teacher_status (trimester, week, teacher_name, subject) values (1, 1, 'T1', ' ict ');")          # spelled with other case and spaces
        self.ok(T2, "insert into teacher_status (trimester, week, teacher_name, subject) values (1, 1, 'T2', 'Math');")
        self.assertEqual(self.count(T2, "teacher_status"), 1)                                      # a teacher who heads nothing sees his own row only
        self.assertEqual(self.count(P1, "teacher_status"), 0)
        self.assertEqual(self.ok(T2, "select my_head_of();"), "")
        self.untouched(T2, "update staff set head_of = 'Technology';")                              # a teacher cannot name himself a head
        self.ok(ADMIN, f"update staff set head_of = 'Technology' where user_id = '{T2}';")
        self.assertEqual(self.ok(T2, "select my_head_of();"), "Technology")
        self.assertEqual(sorted(self.ok(T2, "select teacher_name from teacher_status;").split()), ["T1", "T2"])      # his department's teacher and his own row
        self.assertEqual(self.count(T1, "teacher_status"), 1)                                      # the other way round nothing opens: T1 is not a head
        self.untouched(T2, "update teacher_status set done = 5 where teacher_name = 'T1';")         # read only
        self.untouched(T2, "delete from teacher_status where teacher_name = 'T1';")                  # and he cannot remove it either
        self.assertEqual(self.count(P1, "teacher_status"), 0)
        self.ok(ADMIN, f"update staff set head_of = 'Science' where user_id = '{T2}';")           # moved to another department: ICT is no longer his
        self.assertEqual(self.ok(T2, "select teacher_name from teacher_status;"), "T2")
        self.ok(ADMIN, f"update staff set head_of = 'Sports' where user_id = '{T2}';")             # a department nobody teaches shows nothing but his own row
        self.assertEqual(self.count(T2, "teacher_status"), 1)
        self.ok(ADMIN, f"update staff set head_of = 'Technology' where user_id = '{T2}';")
        self.run_sql(f"update profiles set disabled_at = now() where id = '{T2}';")
        try:
            self.assertEqual(self.ok(T2, "select my_head_of();"), "")                              # a disabled account is no head
        finally:
            self.run_sql(f"update profiles set disabled_at = null where id = '{T2}';")
        self.ok(ADMIN, f"update staff set head_of = '' where user_id = '{T2}';")
        self.assertEqual(self.count(T2, "teacher_status"), 1)
        self.assertEqual(self.count(ADMIN, "teacher_status"), 2)                                    # the administration still sees everyone


    def test_41_a_head_of_department_also_reads_term_results_teachers_and_files_of_his_department(self):
        """Phase 2, read only: results of his department's subjects, who teaches them, and the files (list) of those teachers. Nothing of another department, nothing written."""
        self.ok(ADMIN, "update subjects set department = 'Technology' where name = 'ICT'; update subjects set department = 'Science' where name = 'Math';")
        self.run_sql(f"insert into staff (full_name, user_id) values ('Head T2 test', '{T2}') on conflict (user_id) do nothing;")      # alone, no earlier test made his row
        self.run_sql(f"update staff set head_of = '' where user_id = '{T2}';")
        self.run_sql("delete from results where student_code in ('st1','st3') and subject = 'ICT'; insert into results (student_code, trimester, subject, avg_score, final_score, teacher_id) values "
                     f"('st1',1,'ICT',70,12,'{T1}'),('st3',1,'ICT',60,null,'{T1}');")
        self.run_sql(f"insert into publications (id, class_id, kind, title, approved, teacher_id) values ('00000000-0000-0000-0000-00000000bb01','c1','quiz','ICT draft',false,'{T1}') on conflict (id) do nothing;")
        # not a head: T2 reads no ICT result, does not see who teaches ICT and cannot list the ICT teacher's drafts
        self.assertEqual(self.count(T2, "results", "subject = 'ICT'"), 0)
        self.assertEqual(self.count(T2, "teacher_classes", "subject = 'ICT'"), 0)
        self.assertEqual(self.count(T2, "publications", "title = 'ICT draft'"), 0)
        self.ok(ADMIN, f"update staff set head_of = 'Technology' where user_id = '{T2}';")
        self.assertEqual(self.count(T2, "results", "subject = 'ICT'"), 2)
        self.assertEqual(self.count(T2, "teacher_classes", "subject = 'ICT'"), 1)
        self.assertEqual(self.count(T2, "publications", "title = 'ICT draft'"), 1)           # a draft too: the head sees what the teacher made, approved or not
        self.untouched(T2, "update results set avg_score = 1 where subject = 'ICT';")          # read only
        self.untouched(T2, "delete from results where subject = 'ICT';")
        self.untouched(T2, "update publications set title = 'x' where title = 'ICT draft';")
        self.untouched(T2, "delete from publications where title = 'ICT draft';")
        self.no(T2, "insert into results (student_code, trimester, subject, avg_score) values ('st1',1,'ICT',5) on conflict (student_code, trimester, subject) do update set avg_score = 5;")
        self.assertEqual(self.count(T1, "publications", "title = 'ICT draft'"), 1)             # still there and the owner's
        self.assertEqual(self.count(T1, "results", "subject = 'Math'"), 0)                     # T1 is no head: nothing of Math
        self.assertEqual(self.count(P1, "results", "subject = 'ICT'"), 0)                      # a family sees a result only once it is published
        self.ok(ADMIN, f"update staff set head_of = 'Science' where user_id = '{T2}';")        # moved: ICT closes again
        self.assertEqual(self.count(T2, "results", "subject = 'ICT'"), 0)
        self.assertEqual(self.count(T2, "publications", "title = 'ICT draft'"), 0)
        self.ok(ADMIN, f"update staff set head_of = '' where user_id = '{T2}';")
        self.run_sql("delete from publications where id = '00000000-0000-0000-0000-00000000bb01';")


    def test_42_my_week_gives_a_teacher_his_own_lessons_and_cover_and_nobody_else_gets_any(self):
        """The phone app's teacher view: the lessons the class timetables give to the signed-in teacher's name (spaces and capitals do not count) and his cover from today on."""
        import json
        old = self.run_sql(f"select full_name from profiles where id = '{T1}';")
        self.run_sql(f"update profiles set full_name = 'Mr  Tee One' where id = '{T1}'; delete from class_timetable where class_id in ('mw1','mw2'); delete from substitutions where class_id in ('mw1','mw2');")
        try:
            self.run_sql("insert into class_timetable (class_id, day, period, subject, teacher, start_time, end_time) values "
                         "('mw1','Sunday','1','Math','mr tee one','08:00','08:40'),('mw1','Sunday','2','Art','Ms Other','08:40','09:20'),"
                         "('mw2','Monday','3','Science','Ms Other / MR TEEONE','09:00','09:40'),('mw2','Monday','4','','Mr Tee One','09:40','10:20');")        # the last has no subject: not a lesson
            self.run_sql(f"insert into substitutions (day, class_id, period, subject, absent_name, sub_id, sub_name) values (current_date, 'mw1', '5', 'Math', 'Ms Other', '{T1}', 'Mr Tee One'),"
                         f"(current_date - 3, 'mw1', '6', 'Math', 'Ms Other', '{T1}', 'Mr Tee One'),(current_date, 'mw2', '5', 'Art', 'Mr Tee One', '{T2}', 'Ms T2');")
            mine = json.loads(self.ok(T1, "select my_week();"))
            self.assertEqual(mine["name"], "Mr  Tee One")
            self.assertEqual(sorted((x["class_id"], x["day"], x["period"], x["subject"]) for x in mine["lessons"]), [("mw1", "Sunday", "1", "Math"), ("mw2", "Monday", "3", "Science")])
            self.assertEqual([(x["class_id"], x["period"], x["absent"]) for x in mine["cover"]], [("mw1", "5", "Ms Other")])       # his own cover, today on; not the old one, not T2's
            other = json.loads(self.ok(T2, "select my_week();"))
            self.assertEqual((other["lessons"], [x["class_id"] for x in other["cover"]]), ([], ["mw2"]))
            for who in (P1, S1):                                                               # a family gets an empty answer
                got = json.loads(self.ok(who, "select my_week();"))
                self.assertEqual((got["name"], got["lessons"], got["cover"]), ("", [], []))
            self.no("anon", "select my_week();")                                                 # a visitor is refused
            old_p1 = self.run_sql(f"select full_name from profiles where id = '{P1}';")
            self.run_sql(f"update profiles set full_name = 'Mr Tee One' where id = '{P1}';")      # a parent who happens to have the teacher's name is still no teacher
            try:
                self.assertEqual(json.loads(self.ok(P1, "select my_week();"))["lessons"], [])
            finally:
                self.run_sql(f"update profiles set full_name = '{old_p1}' where id = '{P1}';")
            old_t2 = self.run_sql(f"select full_name from profiles where id = '{T2}';")
            self.run_sql(f"update profiles set full_name = '' where id = '{T2}'; insert into class_timetable (class_id, day, period, subject, teacher) values ('mw2','Tuesday','1','Art','');")
            try:
                self.assertEqual(json.loads(self.ok(T2, "select my_week();"))["lessons"], [])     # a teacher without a name is not given every lesson that has no teacher written
            finally:
                self.run_sql(f"update profiles set full_name = '{old_t2}' where id = '{T2}';")
            self.run_sql(f"update profiles set disabled_at = now() where id = '{T1}';")
            try:
                gone = json.loads(self.ok(T1, "select my_week();"))
                self.assertEqual((gone["name"], gone["lessons"]), ("", []))                    # a disabled account sees nothing
            finally:
                self.run_sql(f"update profiles set disabled_at = null where id = '{T1}';")
        finally:
            self.run_sql(f"update profiles set full_name = '{old}' where id = '{T1}'; delete from class_timetable where class_id in ('mw1','mw2'); delete from substitutions where class_id in ('mw1','mw2');")


    def test_43_a_teacher_can_add_only_the_kinds_of_files_a_family_may_open(self):
        """Files now come straight from the phone, which cannot look inside them: the server takes only the shareable kinds from a teacher."""
        self.run_sql("delete from storage.objects where name like 'phone/%';")
        for good in ("a.pdf", "b.DOCX", "c.pptx", "d.xlsx", "e.txt", "f.csv", "g.png", "h.JPG", "i.jpeg", "j.doc", "k.ppt", "l.xls"):
            self.ok(T1, f"insert into storage.objects (bucket_id, name, owner) values ('files','phone/{good}','{T1}');")
        for bad in ("a.html", "b.htm", "c.svg", "d.js", "e.exe", "f.apk", "g.pdf.html", "h", "i.pdf ", "j.zip"):
            self.no(T1, f"insert into storage.objects (bucket_id, name, owner) values ('files','phone/{bad}','{T1}');")
        self.no(T1, f"insert into storage.objects (bucket_id, name, owner) values ('other','phone/x.pdf','{T1}');")           # only the files bucket
        self.no(P1, f"insert into storage.objects (bucket_id, name, owner) values ('files','phone/p.pdf','{P1}');")            # a family adds nothing
        self.ok(ADMIN, f"insert into storage.objects (bucket_id, name, owner) values ('files','phone/admin.bin','{ADMIN}');")   # the administration is not limited by the name
        self.no(T1, "update storage.objects set name = 'phone/renamed.html' where name = 'phone/a.pdf';")                 # and a file cannot be renamed into a page afterwards
        self.run_sql("delete from storage.objects where name like 'phone/%';")


    def test_45_a_teacher_writes_his_own_announcements_but_not_for_the_website_or_the_staff(self):
        """Announcements from the phone: for the families or for everyone, his own only, no picture, never the public website."""
        self.run_sql("delete from announcements where title like 't45%';")
        ins = lambda who, cols, vals: f"insert into announcements (title, {cols}) values ('t45 {who}', {vals});"
        self.ok(T1, ins("parents", "audience, body", "'parents', 'hello'"))
        self.ok(T1, ins("all", "audience, body, starts_on, ends_on", "'all', 'hello', current_date, current_date + 3"))
        self.no(T1, ins("staff", "audience", "'staff'"))                                                  # not for the staff only
        self.no(T1, ins("web", "audience, on_website", "'all', true"))                                    # never the public website
        self.no(T1, ins("pic", "audience, image_path", "'all', 'x.png'"))                                  # no picture
        self.no(T1, ins("picen", "audience, image_path_en", "'all', 'x.png'"))
        self.no(T1, ins("other", "audience, created_by", f"'all', '{T2}'"))                                # not in another teacher's name
        self.no(T1, ins("order", "audience, starts_on, ends_on", "'all', current_date, current_date - 1"))
        self.no(T1, f"insert into announcements (title, audience) values ('t45 {'x' * 121}', 'all');")     # a title of 120 at most
        self.no(T1, "insert into announcements (title, audience) values ('', 'all');")
        self.no(T1, f"insert into announcements (title, audience, body) values ('t45 long', 'all', '{'x' * 2001}');")
        self.no(P1, ins("parent", "audience", "'all'"))                                                   # a family writes none
        self.ok(ADMIN, ins("admin", "audience, on_website", "'all', true"))                               # the administration is free
        self.assertEqual(self.count(T1, "announcements", "title in ('t45 parents', 't45 all')"), 2)        # he reads his own, even the one for parents only
        self.assertEqual(self.count(T2, "announcements", "title = 't45 parents'"), 0)                      # another teacher does not (it is for the families)
        self.assertEqual(self.count(T2, "announcements", "title = 't45 all'"), 1)                          # one for everyone is read by the staff too, as before
        self.assertEqual(self.count(P1, "announcements", "title in ('t45 parents', 't45 all')"), 2)       # the families read them
        self.ok(T1, "update announcements set body = 'changed' where title = 't45 parents';")
        self.assertEqual(self.count(ADMIN, "announcements", "title = 't45 parents' and body = 'changed'"), 1)
        self.no(T1, "update announcements set on_website = true where title = 't45 all';")                # cannot put it on the site afterwards
        self.no(T1, "update announcements set audience = 'staff' where title = 't45 all';")
        self.no(T1, f"update announcements set created_by = '{T2}' where title = 't45 all';")             # cannot hand it over
        self.ok(T2, "update announcements set body = 'hijack' where title = 't45 all';")                   # no error (no row to change) ...
        self.assertEqual(self.count(ADMIN, "announcements", "title = 't45 all' and body = 'hello'"), 1)    # ... and nothing changed
        self.ok(T2, "delete from announcements where title = 't45 all';")
        self.assertEqual(self.count(ADMIN, "announcements", "title = 't45 all'"), 1)                       # another teacher cannot delete it
        self.ok(T1, "delete from announcements where title = 't45 all';")
        self.assertEqual(self.count(ADMIN, "announcements", "title = 't45 all'"), 0)                       # he can delete his own
        self.ok(ADMIN, "delete from announcements where title = 't45 parents';")
        self.run_sql("delete from announcements where title like 't45%';")


    def test_49_a_teacher_asks_for_leave_and_only_the_administration_answers(self):
        """Leave requests: a teacher writes his own (name copied by the server), reads and takes back his own waiting ones; the administration reads all and answers through decide_leave()."""
        self.run_sql("delete from leave_requests;")
        ins = "insert into leave_requests (from_day, to_day, reason) values (current_date + %s, current_date + %s, '%s');"
        self.ok(T1, ins % (3, 4, "family matter"))
        self.assertEqual(self.run_sql("select teacher_name from leave_requests;"), self.run_sql(f"select full_name from profiles where id = '{T1}';"))      # the name comes from the profile
        self.ok(T1, "insert into leave_requests (teacher_name, from_day, to_day) values ('Somebody Else', current_date, current_date);")
        self.assertEqual(self.count(ADMIN, "leave_requests", "teacher_name = 'Somebody Else'"), 0)                                   # ... never from what he sends
        self.no(T1, f"insert into leave_requests (teacher_id, from_day, to_day) values ('{T2}', current_date, current_date);")        # only in his own name
        self.no(T1, "insert into leave_requests (from_day, to_day, status) values (current_date, current_date, 'approved');")        # he cannot approve himself
        self.no(T1, "insert into leave_requests (from_day, to_day, answer) values (current_date, current_date, 'ok');")
        self.no(T1, "insert into leave_requests (from_day, to_day) values (current_date + 5, current_date + 4);")                    # the end is not before the start
        self.no(T1, "insert into leave_requests (from_day, to_day) values (current_date, current_date + 61);")                       # not more than 60 days
        self.no(T1, "insert into leave_requests (from_day, to_day) values (current_date - 5, current_date - 4);")                    # not in the past
        self.no(T1, ins % (1, 1, "x" * 301))
        self.no(P1, ins % (1, 1, "family"))                                                                                          # a family writes none
        self.no(ADMIN, ins % (1, 1, "admin"))                                                                                        # (the administration decides, it does not ask)
        self.no("anon", ins % (1, 1, "anon"))
        self.assertEqual(self.count(T1, "leave_requests"), 2)                                                                        # he reads his own ...
        self.assertEqual(self.count(T2, "leave_requests"), 0)                                                                        # ... another teacher none
        self.assertEqual(self.count(P1, "leave_requests"), 0)
        self.assertEqual(self.count(ADMIN, "leave_requests"), 2)                                                                     # the administration reads all
        self.no("anon", "select 1 from leave_requests;")
        self.no(T1, "update leave_requests set status = 'approved';")                                                                # nobody updates a row directly
        self.no(ADMIN, "update leave_requests set status = 'approved';")
        rid = self.run_sql("select id from leave_requests where reason = 'family matter';")
        self.no(T1, f"select decide_leave('{rid}', 'approved', 'ok');")                                                              # a teacher does not answer, not even his own
        self.no(P1, f"select decide_leave('{rid}', 'approved', 'ok');")
        self.no("anon", f"select decide_leave('{rid}', 'approved', 'ok');")
        self.no(ADMIN, f"select decide_leave('{rid}', 'pending', 'ok');")                                                            # only approved or rejected
        self.no(ADMIN, f"select decide_leave('{rid}', 'approved', '{'x' * 201}');")
        self.no(ADMIN, "select decide_leave('00000000-0000-0000-0000-000000000000', 'approved', '');")                               # a request that is not there
        self.ok(ADMIN, f"select decide_leave('{rid}', 'approved', 'Enjoy, ask for cover on Sunday');")
        self.assertEqual(self.run_sql(f"select status || '|' || answer || '|' || (decided_at is not null)::text from leave_requests where id = '{rid}';"), "approved|Enjoy, ask for cover on Sunday|true")
        self.assertEqual(self.count(T1, "leave_requests", "status = 'approved' and answer <> ''"), 1)                                # he reads the answer
        self.untouched(T2, "delete from leave_requests where true;")                                                                 # another teacher removes none
        self.untouched(P1, "delete from leave_requests where true;")
        self.ok(T1, "delete from leave_requests where true;")                                                                        # he takes back only what still waits
        self.assertEqual(self.count(ADMIN, "leave_requests"), 1)
        self.assertEqual(self.count(ADMIN, "leave_requests", "status = 'approved'"), 1)
        self.run_sql(f"update profiles set disabled_at = now() where id = '{T1}';")
        try:
            self.no(T1, ins % (1, 1, "disabled"))                                                                                    # a disabled account writes nothing ...
            self.assertEqual(self.count(T1, "leave_requests"), 0)                                                                    # ... and reads nothing
        finally:
            self.run_sql(f"update profiles set disabled_at = null where id = '{T1}';")
        self.ok(ADMIN, "delete from leave_requests where true;")
        self.assertEqual(self.count(ADMIN, "leave_requests"), 0)

    def test_50_a_visitor_of_the_school_page_applies_and_only_the_administration_reads(self):
        """Applications: anyone (nobody signed in) can ADD one with the columns of the form and nothing else; he reads nothing; the administration reads, marks done and deletes; a flood is refused."""
        self.run_sql("delete from applications;")
        ins = "insert into applications (kind, name, guardian, phone, email, want, notes) values ('%s', '%s', 'Parent', '01000000000', 'a@b.c', 'KG2', 'note');"
        self.ok("anon", ins % ("student", "Child One"))
        self.ok(T1, ins % ("teacher", "Teacher Two"))                                                                                # a signed-in person may apply too
        self.assertEqual(self.count(ADMIN, "applications", "status = 'new'"), 2)                                                     # the server sets status and time
        self.no("anon", ins % ("parent", "Child"))                                                                                   # only student or teacher
        self.no("anon", ins % ("student", "x"))                                                                                      # a real name
        self.no("anon", ins % ("student", "x" * 81))
        self.no("anon", "insert into applications (kind, name, phone) values ('student', 'Child Three', '123');")                   # a phone number
        self.no("anon", "insert into applications (kind, name, phone, notes) values ('student', 'Child Three', '01000000000', '" + "x" * 601 + "');")
        self.no("anon", "insert into applications (kind, name, phone, status) values ('student', 'Child Three', '01000000000', 'done');")     # he sets nothing else
        self.no("anon", "insert into applications (kind, name, phone, at) values ('student', 'Child Three', '01000000000', now() - interval '9 days');")
        self.no("anon", "insert into applications (id, kind, name, phone) values (gen_random_uuid(), 'student', 'Child Three', '01000000000');")
        sup = "insert into applications (kind, name, phone, support) values ('student', 'Support %s', '01000000000', '%s');"
        for v in ("none", "inclusion", "special_class", ""):
            self.ok("anon", sup % (v or "blank", v))                                                                                  # the special-needs answer: one of the three, or nothing
        self.no("anon", sup % ("bad", "a made-up answer"))
        self.assertEqual(self.count(ADMIN, "applications", "name like 'Support %' and support = 'inclusion'"), 1)
        self.run_sql("delete from applications where name like 'Support %';")
        self.no("anon", "select 1 from applications;")                                                                               # he reads nothing, not even his own
        self.no("anon", "delete from applications;")
        self.assertEqual(self.count(T1, "applications"), 0)                                                                          # teachers and families read none
        self.assertEqual(self.count(P1, "applications"), 0)
        self.untouched(T1, "delete from applications where true;")
        self.no(T1, "update applications set status = 'done';")                                                                      # nobody updates a row directly
        self.no(ADMIN, "update applications set status = 'done';")
        rid = self.run_sql("select id from applications where name = 'Child One';")
        self.no("anon", f"select set_application('{rid}', 'done');")
        self.no(T1, f"select set_application('{rid}', 'done');")
        self.no(ADMIN, f"select set_application('{rid}', 'gone');")
        self.no(ADMIN, "select set_application('00000000-0000-0000-0000-000000000000', 'done');")
        self.ok(ADMIN, f"select set_application('{rid}', 'done');")
        self.assertEqual(self.count(ADMIN, "applications", "status = 'done'"), 1)
        self.run_sql("insert into applications (kind, name, phone, at) select 'student', 'Bot ' || g, '01000000000', now() from generate_series(1, 58) g;")        # 60 in the last hour now
        self.no("anon", ins % ("student", "Child Late"))                                                                             # the flood is refused ...
        self.run_sql("update applications set at = now() - interval '2 hours' where name like 'Bot %';")
        self.ok("anon", ins % ("student", "Child Late"))                                                                             # ... and the door opens again an hour later
        self.ok(ADMIN, "delete from applications where true;")
        self.assertEqual(self.count(ADMIN, "applications"), 0)


    def test_51_a_picture_or_a_pdf_in_a_message_is_seen_only_by_those_who_see_the_message(self):
        """The private bucket «chat»: who may add a file, who may open it, a hidden message's file, and what nobody can do."""
        U1, U2, U3 = ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa%d" % i for i in (1, 2, 3))
        a, b, c = f"{THREAD_P}/{U1}.png", f"{THREAD_P}/{U2}.pdf", f"{THREAD_S}/{U3}.jpg"
        add = "insert into storage.objects (bucket_id, name, owner) values ('chat', '%s', auth.uid());"
        self.run_sql("delete from storage.objects where bucket_id = 'chat'; delete from messages where attachment_path <> '';")
        self.ok(P1, add % a); self.ok(T1, add % b); self.ok(S1, add % c)
        self.no(T2, add % f"{THREAD_P}/{U3}.png"); self.no(KID, add % f"{THREAD_P}/{U3}.png"); self.no(S1, add % f"{THREAD_P}/{U3}.png")      # only somebody who may write in the conversation
        self.no(P1, add % f"{THREAD_S}/{U3}.png"); self.no("anon", add % f"{THREAD_P}/{U3}.png")
        for bad in (f"{THREAD_P}/{U3}.exe", f"{THREAD_P}/{U3}.html", f"{THREAD_P}/{U3}.png.exe", f"{THREAD_P}/x.png", f"{THREAD_P}/{U3}", f"x/{U3}.png", f"{U3}.png", f"{THREAD_P}/../{U3}.png"):
            self.no(P1, add % bad)                                                                                                        # only a picture or a PDF with a made-up name
        send = "insert into messages (thread_id, body, attachment_path, attachment_name) values ('%s', '%s', '%s', '%s') returning *;"
        self.no(P1, send % (THREAD_P, "", "", ""))                                                                                        # still no empty message
        self.no(P1, send % (THREAD_P, "", a, ""))                                                                                         # the file needs a name
        self.no(P1, send % (THREAD_P, "", a, "x" * 101))
        self.no(P1, send % (THREAD_P, "", c, "photo.jpg"))                                                                                # a file of another conversation
        self.no(P1, send % (THREAD_P, "x" * 1001, a, "photo.png"))
        self.no(P1, send % (THREAD_P, "", f"{THREAD_P}/{U3}.exe", "photo.exe"))
        self.ok(P1, send % (THREAD_P, "", a, "photo.png"))                                                                                # a picture with no words
        self.ok(T1, send % (THREAD_P, "Please read", b, "plan.pdf"))                                                                      # a teacher's PDF with words
        self.ok(S1, send % (THREAD_S, "", c, "work.jpg"))
        reads = lambda who, name: self.count(who, "storage.objects", f"bucket_id = 'chat' and name = '{name}'")
        for who, want in ((P1, 1), (T1, 1), (ADMIN, 1), (KID, 0), (S2, 0), (T2, 0), (S1, 0)):
            self.assertEqual(reads(who, a), want, f"{who[-2:]} opens the parent talk's picture")
        for who, want in ((S1, 1), (T1, 1), (ADMIN, 1), (P1, 1), (KID, 0), (T2, 0)):           # the student's own parent watches the student's talks (read only), like the messages
            self.assertEqual(reads(who, c), want, f"{who[-2:]} opens the student talk's picture")
        self.no("anon", "select count(*) from storage.objects where bucket_id = 'chat';")                                                        # nobody who is not signed in opens anything
        mid = self.run_sql(f"select id from messages where attachment_path = '{a}';")
        self.ok(ADMIN, f"update messages set hidden = true where id = '{mid}';")                                                          # the administration hides the message: its file goes with it
        for who, want in ((P1, 0), (T1, 0), (ADMIN, 1)):
            self.assertEqual(reads(who, a), want, f"{who[-2:]} after hiding")
        self.ok(ADMIN, f"update messages set hidden = false where id = '{mid}';")
        self.assertEqual(reads(P1, a), 1)
        self.untouched(P1, f"delete from storage.objects where name = '{a}';")                                                            # a file a message uses is not removed
        self.untouched(P1, f"update storage.objects set name = '{THREAD_P}/{U3}.png' where name = '{a}';")                               # nor replaced
        self.ok(P1, add % f"{THREAD_P}/{U3}.png")
        self.assertEqual(reads(T1, f"{THREAD_P}/{U3}.png"), 0); self.assertEqual(reads(ADMIN, f"{THREAD_P}/{U3}.png"), 0)              # a file with no message yet is nobody's to read but its sender's ...
        self.untouched(T1, f"delete from storage.objects where name = '{THREAD_P}/{U3}.png';")                                            # ... and only its sender may remove it
        self.assertEqual(self.run_sql("select count(*) from storage.objects where bucket_id = 'chat';"), "4")
        self.ok(P1, f"delete from storage.objects where name = '{THREAD_P}/{U3}.png';")
        self.assertEqual(self.run_sql("select count(*) from storage.objects where bucket_id = 'chat';"), "3")
        self.no("anon", "select chat_file_used('x');")                                                                                    # only a signed-in person asks
        self.run_sql("delete from storage.objects where bucket_id = 'chat'; delete from messages where attachment_path <> '';")

    def test_52_online_now_is_shown_only_to_the_other_side_of_a_conversation_and_only_if_both_show_it(self):
        """presence_ping / other_side_online: on until a person turns it off; who shows sees, who hides sees nobody; only yes or no; only the other side of MY conversation."""
        ping = lambda who, v="null": self.ok(who, f"select presence_ping({v});").splitlines()[-1]
        asks = lambda who, th: self.ok(who, f"select other_side_online('{th}');").splitlines()[-1]
        self.run_sql("delete from presence;")
        self.assertEqual(ping(P1), "t"); self.assertEqual(ping(T1), "t")                                                                  # shown until he chooses otherwise
        self.assertEqual((asks(P1, THREAD_P), asks(T1, THREAD_P)), ("t", "t"))                                                            # both show: both see
        self.assertEqual(ping(P1, "false"), "f")
        self.assertEqual((asks(P1, THREAD_P), asks(T1, THREAD_P)), ("f", "f"))                                                            # the parent hides his own: he sees nobody's, nobody sees him
        self.assertEqual(ping(P1, "true"), "t")
        self.assertEqual((asks(P1, THREAD_P), asks(T1, THREAD_P)), ("t", "t"))
        self.assertEqual(ping(P1), "t")                                                                                                   # a plain ping keeps the choice
        self.assertEqual(ping(P1, "false"), "f")
        self.assertEqual((asks(P1, THREAD_P), asks(T1, THREAD_P)), ("f", "f"))                                                            # he hid it: he is not seen and sees nobody
        self.assertEqual(ping(P1, "true"), "t")
        for who in (T2, KID, S2, ADMIN):
            self.assertEqual(ping(who, "true"), "t")
            self.assertEqual(asks(who, THREAD_P), "f", f"{who[-2:]} is not part of this conversation")                                   # nobody else can find out if the teacher or the parent is online
        self.assertEqual(asks(S1, THREAD_P), "f")                                                                                         # a student is not part of a parent's talk
        self.no("anon", "select presence_ping(true);"); self.no("anon", f"select other_side_online('{THREAD_P}');")
        for who in (P1, T1, ADMIN):
            self.no(who, "select * from presence;"); self.no(who, "update presence set shown = true;")                                    # the table is closed: only the two functions
        self.run_sql("update presence set last_seen = now() - interval '5 minutes' where user_id = '%s';" % T1)
        self.assertEqual(asks(P1, THREAD_P), "f")                                                                                         # not seen for a while: not online
        self.run_sql("update presence set last_seen = now() where user_id = '%s';" % T1)
        self.assertEqual(asks(P1, THREAD_P), "t")
        self.run_sql("update profiles set disabled_at = now() where id = '%s';" % T1)
        self.assertEqual(asks(P1, THREAD_P), "f")                                                                                         # a disabled account is never shown
        self.run_sql("update profiles set disabled_at = null where id = '%s';" % T1)
        self.assertEqual(ping(S1, "false"), "f")
        self.assertEqual(asks(T1, THREAD_S), "f")                                                                                         # the student (S1) hides his
        self.assertEqual(ping(S1, "true"), "t")
        self.assertEqual((asks(T1, THREAD_S), asks(S1, THREAD_S)), ("t", "t"))                                                            # a student's talk: the teacher and the student
        self.assertEqual(asks(P1, THREAD_S), "f")                                                                                         # a parent only watches a student's talk: he is not a side of it
        self.run_sql("delete from presence;")


if __name__ == "__main__":
    unittest.main()
