"""How many families can the school server (PostgreSQL + our row-level-security rules) serve at the same time?
It builds a school of made-up data on a real PostgreSQL (the same one the RLS tests use), then plays what the families' site really does, as parents, many at once:
  open     = the site opening (profile, children, timetable, marks, files, plans, news, teachers, conversations)   -> once per visit
  unread   = the "new message?" check the open site makes every 20 seconds                                          -> the main background load
  chat     = a conversation that is open and refreshes every 3 seconds
  send     = a parent sending a message
It prints, for each, how many it finished per second and how long one took (average and the slowest 5%), with 10, 40 and 120 families asking at once.
Nothing here is real school data.   Run:  python scripts/stress_db.py [--scale 1] [--seconds 8]      (scale 1 = about 240 students like the school; 3 = 720)
The numbers are for THIS machine's PostgreSQL. Supabase's free plan is a small shared computer, so read them as a way to find what is slow and to compare changes, not as a promise.
"""
import argparse, os, re, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import test_rls as R

ap = argparse.ArgumentParser()
ap.add_argument("--scale", type=float, default=1.0)
ap.add_argument("--seconds", type=int, default=8)
ap.add_argument("--explain", action="store_true", help="only show how PostgreSQL runs the heavy queries for one parent (to look for what is slow)")
a = ap.parse_args()
if not R.PG:
    sys.exit("PostgreSQL programs are not installed here.")
S = R.TestServerRules
S.dir = tempfile.mkdtemp(prefix="dlis_stress_")
S.as_postgres = []
if os.geteuid() == 0:
    import shutil
    shutil.chown(S.dir, "postgres"); S.as_postgres = ["runuser", "-u", "postgres", "--"]
import socket
with socket.socket() as s:
    s.bind(("127.0.0.1", 0)); S.port = s.getsockname()[1]
data = os.path.join(S.dir, "data")
subprocess.run([*S.as_postgres, f"{R.PG}/initdb", "-D", data, "-A", "trust", "-U", "postgres", "-E", "UTF8"], check=True, capture_output=True)
opts = f"-p {S.port} -k {S.dir} -c listen_addresses='' -c max_connections=400 -c shared_buffers=128MB -c fsync=off"
subprocess.run([*S.as_postgres, f"{R.PG}/pg_ctl", "-D", data, "-o", opts, "-w", "-l", os.path.join(S.dir, "log"), "start"], check=True, capture_output=True)
try:
    S.run_sql(R.STUBS); S.run_sql(R.SCHEMA.read_text(encoding="utf-8"))
    n_students, n_classes, n_teachers = int(240 * a.scale), 13, int(34 * a.scale)
    S.run_sql(f"""
    insert into auth.users (id, email) select gen_random_uuid(), 'p' || g from generate_series(1, {int(n_students * 1.4)}) g;
    insert into auth.users (id, email) select gen_random_uuid(), 't' || g from generate_series(1, {n_teachers}) g;
    update profiles set role = 'teacher' where id in (select id from auth.users where email like 't%');
    create table lt_parents as select row_number() over () - 1 as i, u.id as uid, 's' || (((row_number() over () - 1) % {n_students}) + 1) as code from auth.users u where u.email like 'p%';
    create table lt_teachers as select row_number() over () - 1 as i, id as uid from auth.users where email like 't%';
    insert into students (code, class_id, grade_id, display_name) select 's' || g, 'c' || (g % {n_classes}), 'g' || (g % {n_classes}), 'Student ' || g from generate_series(1, {n_students}) g;
    insert into parent_students (parent_id, student_code) select uid, code from lt_parents;
    insert into teacher_classes (teacher_id, class_id, subject, teacher_name)
      select t.uid, 'c' || (c % {n_classes}), 'Subject ' || (t.i % 9), 'Teacher ' || t.i from lt_teachers t, generate_series(t.i, t.i + 3) c on conflict do nothing;
    insert into class_timetable select 'c' || c, d, p::text, 'Subject ' || ((c + p) % 9), 'Teacher', '08:15', '08:55'
      from generate_series(0, {n_classes - 1}) c, unnest(array['Sunday','Monday','Tuesday','Wednesday','Thursday']) d, generate_series(1, 8) p;
    insert into grades (student_code, trimester, week, subject, item, score, max_score, teacher_id)
      select 's' || s, 1 + (w / 13), 1 + (w % 13), 'Subject ' || j, 'quiz' || k, 7, 10, (select uid from lt_teachers limit 1)
      from generate_series(1, {n_students}) s, generate_series(0, 38) w, generate_series(0, 8) j, generate_series(1, 2) k;
    insert into publications (class_id, kind, title, approved, teacher_id) select 'c' || (g % {n_classes}), 'link', 'Item ' || g, true, (select uid from lt_teachers limit 1) from generate_series(1, {n_classes * 40}) g;
    insert into week_plans (class_id, trimester, week, subject, approved, teacher_id)
      select 'c' || c, 1 + (w / 13), 1 + (w % 13), 'Subject ' || j, true, (select uid from lt_teachers limit 1) from generate_series(0, {n_classes - 1}) c, generate_series(0, 38) w, generate_series(0, 8) j;
    insert into announcements (title, body, audience) select 'News ' || g, 'text', 'all' from generate_series(1, 40) g;
    """)
    S.run_sql("""
    insert into threads (kind, teacher_id, student_code, opener_id)
      select 'parent_teacher', tc.teacher_id, st.code, tc.teacher_id from students st join lateral (select teacher_id from teacher_classes where class_id = st.class_id order by random() limit 2) tc on true where random() < .5 on conflict do nothing;
    alter table messages disable trigger all;
    insert into messages (thread_id, sender_id, body, created_at)
      select t.id, case when g % 2 = 0 then t.teacher_id else (select parent_id from parent_students where student_code = t.student_code limit 1) end, 'hello ' || g, now() - (g || ' minutes')::interval
      from threads t, generate_series(1, 14) g;
    alter table messages enable trigger all;
    create table lt_threads as select row_number() over () - 1 as i, id from threads;
    analyze;""")
    c = S.run_sql("select (select count(*) from students) || ' students, ' || (select count(*) from grades) || ' marks, ' || (select count(*) from threads) || ' threads, ' || (select count(*) from messages) || ' messages';")
    print("school:", c)
    if a.explain:
        who = S.run_sql("select uid::text || '|' || code from lt_parents where i = 5;").split("|")
        for q in ("select * from grades where student_code = '%s'" % who[1], "select * from week_plans where class_id = 'c%d'" % (int(who[1][1:]) % n_classes),
                  "select * from messages where thread_id in (select id from threads where student_code = '%s')" % who[1]):
            print("\n" + q); print(S.run_sql(f"begin; set local role authenticated; select set_config('request.jwt.claim.sub', '{who[0]}', true); explain (analyze, costs off, timing off) {q}; rollback;").split("\n", 1)[1][:2500])
        sys.exit(0)
    pick = "select uid::text as uid, code, (select class_id from students where code = lt_parents.code) as cls from lt_parents where i = :i \\gset\n"
    head = "\\set i random(0, %d)\n%s begin;\nset local role authenticated;\nselect set_config('request.jwt.claim.sub', ':uid', true);\n" % (int(n_students * 1.4) - 1, pick)
    unread = ("select id, kind, teacher_id, last_at from threads where student_code = ':code' order by last_at desc;\n"
              "select thread_id, read_at from thread_reads where thread_id in (select id from threads where student_code = ':code');\n"
              "select id, thread_id, sender_id, sender_role, sender_name, body, created_at from messages where thread_id in (select id from threads where student_code = ':code') order by created_at desc limit 80;\n")
    scripts = {
        "open": head + ("select role from profiles limit 1;\nselect student_code from parent_students;\nselect * from students where code = ':code';\n"
                        "select day, period, subject, teacher, start_time, end_time from class_timetable where class_id = ':cls';\n"
                        "select trimester, week, subject, item, score, max_score from grades where student_code = ':code';\n"
                        "select id, kind, title, url, file_path, created_at from publications where class_id = ':cls' order by created_at desc;\n"
                        "select trimester, week, subject, homework, material, quiz_alerts from week_plans where class_id = ':cls' order by trimester desc, week desc;\n"
                        "select title, body, starts_on, image_path, created_at from announcements order by starts_on desc limit 20;\n"
                        "select teacher_id, subject, teacher_name from teacher_classes where class_id = ':cls';\n") + unread + "commit;\n",
        "unread": head + unread + "commit;\n",
        "chat": head + "select id as tid from threads where student_code = ':code' limit 1 \\gset\nselect id, sender_id, sender_role, sender_name, body, created_at from messages where thread_id = ':tid' order by created_at desc limit 50;\ncommit;\n",
        "send": head + "select id as tid from threads where student_code = ':code' limit 1 \\gset\ninsert into messages (thread_id, body) values (':tid', 'a reply from a parent') returning *;\ncommit;\n",
    }
    rows = []
    for name, body in scripts.items():
        f = Path(S.dir) / f"{name}.sql"; f.write_text(body)
        for clients in (10, 40, 120):
            r = subprocess.run([f"{R.PG}/pgbench", "-h", S.dir, "-p", str(S.port), "-U", "postgres", "-n", "-f", str(f), "-c", str(clients), "-j", "2", "-T", str(a.seconds), "-l", *(["-r"] if os.environ.get("STRESS_STATEMENTS") else []), "--log-prefix", str(Path(S.dir) / "lg"), "postgres"],
                               capture_output=True, text=True, env={**os.environ, "PGOPTIONS": ""})
            if os.environ.get("STRESS_STATEMENTS") and clients == 10:
                print(f"--- {name}: milliseconds per statement (10 at once)"); print(r.stdout[r.stdout.find("statement latencies"):])
            m = re.search(r"tps = ([\d.]+)", r.stdout); avg = re.search(r"latency average = ([\d.]+) ms", r.stdout); fail = re.search(r"number of failed transactions: (\d+)", r.stdout)
            lat = []
            for lg in Path(S.dir).glob("lg*"):
                lat += [int(x.split()[2]) / 1000 for x in lg.read_text().splitlines() if len(x.split()) > 2]; lg.unlink()
            lat.sort()
            if not m:
                print(name, clients, "FAILED:", r.stderr[-300:]); continue
            rows.append((name, clients, float(m[1]), float(avg[1]) if avg else 0, lat[int(len(lat) * .95)] if lat else 0, int(fail[1]) if fail else 0))
    print(f"\n{'what':8}{'at once':>9}{'done/sec':>10}{'avg ms':>9}{'slowest 5% ms':>15}{'failed':>8}")
    for n, c_, tps, avg, p95, f_ in rows:
        print(f"{n:8}{c_:>9}{tps:>10.0f}{avg:>9.1f}{p95:>15.1f}{f_:>8}")
    # what the numbers mean for a school: families that are looking at the site at the same moment
    op = {c_: tps for n, c_, tps, *_ in rows if n == "open"}; un = {c_: tps for n, c_, tps, *_ in rows if n == "unread"}
    if op and un:
        best_un = max(un.values()); best_op = max(op.values())
        print(f"\nBackground load: each open site asks 'new message?' every 20 s, so {best_un:.0f} checks/s could be served = about {best_un * 20:.0f} families keeping the site open at once")
        print(f"                 (and {best_op:.0f} site openings per second = {best_op * 60:.0f} families opening it in one minute, e.g. when a teacher posts something big).")
finally:
    subprocess.run([*S.as_postgres, f"{R.PG}/pg_ctl", "-D", data, "-m", "immediate", "stop"], capture_output=True)
