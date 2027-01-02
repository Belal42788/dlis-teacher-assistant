-- DLIS Teacher Assistant: free Supabase server, one-time setup.
-- Supabase dashboard -> SQL Editor -> New query -> paste ALL of this -> Run.
--
-- WHAT IS IN THIS FILE, in order (each part starts with a line  -- ==== <title>; the test tests/test_schema_index.py keeps this list true):
--    1. accounts and roles
--    2. announcements and students
--    3. the weekly marks, approved files and week plans
--    4. storage for the approved files
--    5. activation codes: linking a family to a child
--    6. what the administration sees about each teacher's week
--    7. talking to each other
--    8. indexes for the questions the app asks most
--    9. the classes' own timetables
--   10. teachers work only with their own classes
--   11. final results (per student, subject and trimester)
--   12. the school years
--   13. the archive of a finished school year
--   14. the school's public page: news
--   15. roles: who may change them
--   16. classes, subjects and staff
--   17. the audit log
--   18. taking an account away (and giving it back)
--   19. the school's grade settings (period length, textbook, LMS stage name, age band)
--   20. the school map (one drawing for the whole school)
--   21. a new password for someone who cannot get in (the administration for anyone, IT for anyone but an administrator)
--   22. the log lines the administration is told about
--   23. the end of the school year on the server
--   24. what the administration changed (for the teachers' "update now" notice)
--   25. cover for an absent teacher
--   26. one-day changes to a lesson
--   27. «get my classes and students from the school»
--   28. the columns of the week follow-up
--   29. a backup that is complete
--   30. department heads
--   31. my week: a teacher's own lessons and cover, for the phone
--   32. files a teacher adds from the phone
--   33. announcements a teacher writes from the phone
--   34. leave requests
--   35. applications (school website)
--   36. a picture or a PDF in a message
--   37. «online now» in a conversation
--   38. the special-needs question on the student application
--
-- Running it again is safe: every part can be run any number of times and changes nothing the second time (tests/test_rls.py proves it on a real PostgreSQL).

-- ============================================================ accounts and roles
create table if not exists profiles (
  id uuid primary key references auth.users on delete cascade,
  role text not null default 'parent' check (role in ('admin','teacher','parent')),
  full_name text not null default '',
  created_at timestamptz not null default now()
);

-- the kinds of account: the administration ('admin'), the school's IT ('it'), teachers, parents and students (from Grade 1; KG children use their parents' account)
alter table profiles drop constraint if exists profiles_role_check;
alter table profiles add constraint profiles_role_check check (role in ('admin','it','teacher','parent','student'));

-- One person, one account, a small table of the roles that person may act as (a teacher who is also a parent, an administrator who also teaches).
-- profiles.role stays the person's MAIN role; user_roles lists every role they may use. The app/site door chooses which one a request acts as by sending the header
-- x-dlis-role; a role the person does not hold is ignored (their main role is used), so the header can never give more than the table does.
create table if not exists user_roles (
  user_id uuid not null references auth.users on delete cascade,
  role text not null check (role in ('admin','it','teacher','parent','student')),
  created_at timestamptz not null default now(),
  primary key (user_id, role)
);
-- an account the administration took away (a teacher who left): it stays as a record (the marks keep pointing to it) but every rule below sees «none»
alter table profiles add column if not exists disabled_at timestamptz;
create or replace function my_real_role() returns text language sql stable security definer set search_path = public as
$$ select case when exists (select 1 from profiles where id = auth.uid() and disabled_at is not null) then 'none' else coalesce(
     (select ur.role from user_roles ur where ur.user_id = auth.uid()
        and ur.role = nullif(nullif(current_setting('request.headers', true), '')::json ->> 'x-dlis-role', '') limit 1),
     (select role from profiles where id = auth.uid()),
     'none') end $$;
-- the role every rule below speaks of: the school's IT is treated as the administration EXCEPT where my_real_role() is asked (the conversations of families: IT never sees them)
create or replace function my_role() returns text language sql stable security definer set search_path = public as
$$ select case my_real_role() when 'it' then 'admin' else my_real_role() end $$;

-- false for an account the administration disabled. The roles above already see «none» for it; this is for the rules that look at the person's own links
-- (their children, their classes, their conversations): a token that was issued before the account was disabled keeps working until it expires, and without
-- this check it would still read those rows for up to an hour.
create or replace function account_active() returns boolean language sql stable security definer set search_path = public as
$$ select not exists (select 1 from profiles where id = auth.uid() and disabled_at is not null) $$;

-- is this person an administrator (main role or one of their roles)? IT may not change an administrator's data, roles or password
create or replace function is_admin_person(p_user uuid) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from profiles where id = p_user and role = 'admin') or exists (select 1 from user_roles where user_id = p_user and role = 'admin') $$;

-- the sign-in email, so the administration can find a parent to link to a student (the email itself lives in a table only the server reads)
alter table profiles add column if not exists email text not null default '';
update profiles p set email = u.email from auth.users u where u.id = p.id and p.email = '' and u.email is not null;

-- every new account starts as a parent; the school promotes teachers/admins in the dashboard (Table editor -> profiles)
create or replace function new_user() returns trigger language plpgsql security definer set search_path = public as
$$ begin insert into profiles (id, email) values (new.id, coalesce(new.email, '')) on conflict do nothing; return new; end $$;
drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users for each row execute function new_user();

-- ============================================================ announcements and students
-- announcements: only the administration writes them
create table if not exists announcements (
  id uuid primary key default gen_random_uuid(),
  title text not null, body text not null default '',
  audience text not null check (audience in ('staff','parents','all')),
  starts_on date not null default current_date, ends_on date,
  created_by uuid references auth.users default auth.uid(), created_at timestamptz not null default now()
);

alter table announcements add column if not exists image_path text not null default '';
-- the English side of an announcement (title / body / picture are the Arabic side). One of the two sides is enough: readers see the other one when theirs is empty.
alter table announcements add column if not exists title_en text not null default '';
alter table announcements add column if not exists body_en text not null default '';
alter table announcements add column if not exists image_path_en text not null default '';

-- students: a code instead of a name goes to parents; the name stays here only if the school wants it
create table if not exists students (
  code text primary key, class_id text not null, grade_id text not null default '', display_name text not null default ''
);
-- the English spelling of the name, so a family that reads the portal in English sees the name in English
alter table students add column if not exists display_name_en text not null default '';
-- a student who left (or was missing from the last list) is ARCHIVED, never deleted: the record, the codes, the links and the chats stay so the administration can bring them back.
-- Families and teachers no longer see an archived student; the administration still does.
alter table students add column if not exists archived_at timestamptz;
create table if not exists parent_students (
  parent_id uuid not null references auth.users on delete cascade,
  student_code text not null references students(code) on delete cascade,
  primary key (parent_id, student_code)
);

-- a student's own login (from Grade 1): one account per student, linked by a code the school prints
create table if not exists student_accounts (
  user_id uuid primary key references auth.users on delete cascade,
  student_code text not null unique references students(code) on delete cascade
);

-- ============================================================ the weekly marks, approved files and week plans
create table if not exists grades (
  student_code text not null references students(code) on delete cascade,
  trimester int not null, week int not null default 0, subject text not null, item text not null,
  score numeric, max_score numeric, updated_at timestamptz not null default now(),
  teacher_id uuid references auth.users default auth.uid(),
  primary key (student_code, trimester, week, subject, item)
);
alter table grades add column if not exists teacher_id uuid references auth.users default auth.uid();
-- absent: the student was away (the mark, if any, is kept and still counted); families will see it
alter table grades add column if not exists absent boolean not null default false;

-- a mark is never negative and never above its own maximum (the app checks too, this is for anything written around the app). NOT VALID: rows already there are left alone, every new or changed row is checked.
alter table grades drop constraint if exists grades_marks_fit;
alter table grades add constraint grades_marks_fit check (
  score is null or (score >= 0 and score <= 1000 and (max_score is null or (max_score > 0 and max_score <= 1000 and score <= max_score)))) not valid;

-- A teacher reads and writes only their OWN grades, files and week plans (policies below); the administration sees all.
-- files and links the teacher approved for parents (presentations, quizzes, revision sheets, videos, sites)
create table if not exists publications (
  id uuid primary key default gen_random_uuid(),
  class_id text not null, kind text not null,
  title text not null, url text not null default '', file_path text not null default '',
  approved boolean not null default false, visible_from timestamptz, visible_until timestamptz,
  teacher_id uuid references auth.users default auth.uid(), created_at timestamptz not null default now()
);

-- the kinds the apps send (a message is a note shown in the family's files); re-running this keeps the list current
alter table publications drop constraint if exists publications_kind_check;
alter table publications add constraint publications_kind_check check (kind in ('presentation','quiz','revision','link','other','message'));
alter table publications add column if not exists note text not null default '';
alter table publications add column if not exists trimester int;
alter table publications add column if not exists week int;
alter table publications add column if not exists body text not null default '';

-- the week plan shown to parents (homework, extra material, quiz alerts) - never the lesson plan
create table if not exists week_plans (
  class_id text not null, trimester int not null, week int not null,
  homework jsonb not null default '[]', material jsonb not null default '[]', quiz_alerts jsonb not null default '[]',
  approved boolean not null default false, updated_at timestamptz not null default now(),
  subject text not null default '', teacher_id uuid references auth.users default auth.uid(),
  primary key (class_id, trimester, week, subject)
);
alter table week_plans add column if not exists subject text not null default '';
alter table week_plans add column if not exists teacher_id uuid references auth.users default auth.uid();
do $$ begin
  if not exists (select 1 from pg_constraint c join pg_attribute a on a.attrelid = c.conrelid and a.attnum = any (c.conkey)
                 where c.conrelid = 'week_plans'::regclass and c.contype = 'p' and a.attname = 'subject') then
    alter table week_plans drop constraint week_plans_pkey;
    alter table week_plans add primary key (class_id, trimester, week, subject);
  end if;
end $$;

alter table profiles enable row level security;       alter table announcements enable row level security;
alter table students enable row level security;       alter table parent_students enable row level security;
alter table grades enable row level security;         alter table publications enable row level security;
alter table week_plans enable row level security;     alter table student_accounts enable row level security;

create or replace function my_classes() returns setof text language sql stable security definer set search_path = public as
$$ select s.class_id from students s join parent_students p on p.student_code = s.code where p.parent_id = auth.uid() and s.archived_at is null and account_active()
   union select s.class_id from students s join student_accounts a on a.student_code = s.code where a.user_id = auth.uid() and s.archived_at is null and account_active() $$;

drop policy if exists p_profiles_self on profiles;   create policy p_profiles_self on profiles for select using (id = (select auth.uid()) or (select my_role()) = 'admin');
-- the administration (and IT) change people's rows, but IT never an administrator's (name, data, roles)
drop policy if exists p_profiles_admin on profiles;
create policy p_profiles_admin on profiles for update using ((select my_role()) = 'admin' and ((select my_real_role()) = 'admin' or not is_admin_person(id)));

drop policy if exists p_ann_read on announcements;
create policy p_ann_read on announcements for select using (
  (select my_role()) = 'admin'
  or ((select my_role()) = 'teacher' and audience in ('staff','all') and starts_on <= current_date and (ends_on is null or ends_on >= current_date))
  or ((select my_role()) = 'parent' and audience in ('parents','all') and starts_on <= current_date and (ends_on is null or ends_on >= current_date))
  or ((select my_role()) = 'student' and audience in ('parents','all') and starts_on <= current_date and (ends_on is null or ends_on >= current_date)));
drop policy if exists p_ann_write on announcements;  create policy p_ann_write on announcements for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');

-- (who reads the students and the parent links, and who writes grades, files and plans for a class: see the last section of this file)
drop policy if exists p_students_write on students;  create policy p_students_write on students for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');
drop policy if exists p_sa_read on student_accounts;  create policy p_sa_read on student_accounts for select using (user_id = (select auth.uid()) or (select my_role()) = 'admin');
drop policy if exists p_sa_write on student_accounts; create policy p_sa_write on student_accounts for all using ((select my_role()) = 'admin' and ((select my_real_role()) = 'admin' or user_id <> (select auth.uid())))
  with check ((select my_role()) = 'admin' and ((select my_real_role()) = 'admin' or user_id <> (select auth.uid())));     -- IT may link a family, never itself (that would open the conversations)
drop policy if exists p_ps_write on parent_students; create policy p_ps_write on parent_students for all using ((select my_role()) = 'admin' and ((select my_real_role()) = 'admin' or parent_id <> (select auth.uid())))
  with check ((select my_role()) = 'admin' and ((select my_real_role()) = 'admin' or parent_id <> (select auth.uid())));

drop policy if exists p_pub_read on publications;
create policy p_pub_read on publications for select using (
  (select my_role()) = 'admin' or ((select my_role()) = 'teacher' and teacher_id = (select auth.uid()))
  or (approved and class_id in (select my_classes()) and (visible_from is null or visible_from <= now()) and (visible_until is null or visible_until >= now())));

drop policy if exists p_wp_read on week_plans;
create policy p_wp_read on week_plans for select using ((select my_role()) = 'admin' or ((select my_role()) = 'teacher' and teacher_id = (select auth.uid())) or (approved and class_id in (select my_classes())));

-- ============================================================ storage for the approved files
-- private storage for the approved files
insert into storage.buckets (id, name, public) values ('files', 'files', false) on conflict do nothing;
drop policy if exists p_files_parent on storage.objects;
create policy p_files_parent on storage.objects for select using (bucket_id = 'files' and (select my_role()) in ('parent','student') and name in (select file_path from publications where approved and class_id in (select my_classes())
  and (visible_from is null or visible_from <= now()) and (visible_until is null or visible_until >= now())));

-- public pictures for announcements (only the administration uploads)
insert into storage.buckets (id, name, public) values ('announce', 'announce', true) on conflict do nothing;
drop policy if exists p_announce_admin on storage.objects;
create policy p_announce_admin on storage.objects for all using (bucket_id = 'announce' and (select my_role()) = 'admin') with check (bucket_id = 'announce' and (select my_role()) = 'admin');

-- ============================================================ activation codes: linking a family to a child
-- activation codes: the school prints one per student; the parent types it in the portal to link their account to the child
create table if not exists activation_codes (
  code text primary key, student_code text not null references students(code) on delete cascade,
  used_by uuid references auth.users, used_at timestamptz, created_at timestamptz not null default now(),
  uses int not null default 0, max_uses int not null default 2
);
alter table activation_codes add column if not exists uses int not null default 0;
alter table activation_codes add column if not exists max_uses int not null default 2;
alter table activation_codes add column if not exists kind text not null default 'parent';
-- a printed code works for one month from the day it was printed (null = no limit, e.g. the codes printed before this existed); the app sets both when it prints
alter table activation_codes add column if not exists printed_at timestamptz;
alter table activation_codes add column if not exists expires_at timestamptz;
alter table activation_codes drop constraint if exists activation_codes_kind_check;
alter table activation_codes add constraint activation_codes_kind_check check (kind in ('parent','student'));
alter table activation_codes enable row level security;
drop policy if exists p_codes_admin on activation_codes;
create policy p_codes_admin on activation_codes for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');

-- wrong guesses of activation codes, per account: after 20 the account is locked until the administration clears the row.
-- (A wrong code cannot raise an error: the error would roll the count back. So the function answers '!bad' or '!locked' instead.)
create table if not exists claim_attempts (user_id uuid primary key references auth.users on delete cascade, wrong int not null default 0, last_at timestamptz not null default now());
alter table claim_attempts enable row level security;
drop policy if exists p_claim_attempts_admin on claim_attempts;
create policy p_claim_attempts_admin on claim_attempts for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');

create or replace function claim_fail() returns text language plpgsql security definer set search_path = public as
$$
begin
  insert into claim_attempts (user_id, wrong) values (auth.uid(), 1)
    on conflict (user_id) do update set wrong = claim_attempts.wrong + 1, last_at = now();
  return '!bad';
end $$;
revoke all on function claim_fail() from public, anon, authenticated;

-- p_as = what the person says the code is for ('parent' or 'student'). A student's code turns the account into that student's own login for good, so it is taken only
-- when the person said "student"; a parent who typed the wrong column of the printed sheet is turned away and nothing changes.
drop function if exists claim_student(text);
create or replace function claim_student(p_code text, p_as text default null) returns text language plpgsql security definer set search_path = public as
$$
declare v activation_codes%rowtype; me text; n int;
begin
  if auth.uid() is null then raise exception 'not signed in'; end if;
  if replace(btrim(coalesce(p_code, '')), '-', '') = '' then return '!bad'; end if;      -- nothing typed: not a wrong try
  select wrong into n from claim_attempts where user_id = auth.uid();
  if coalesce(n, 0) >= 20 then return '!locked'; end if;
  select * into v from activation_codes where code = upper(replace(trim(p_code), '-', '')) for update;
  if not found then return claim_fail(); end if;                       -- only a code that does not exist counts toward the lock
  if exists (select 1 from students where code = v.student_code and archived_at is not null) then return '!bad'; end if;      -- the student left: the code is dead
  me := my_role();
  if me not in ('parent', 'student') then return '!bad'; end if;      -- a teacher's or the administration's account never takes a code
  if v.kind = 'student' then                                          -- the student's own code: a brand-new account becomes that student's login
    if exists (select 1 from student_accounts where user_id = auth.uid() and student_code = v.student_code) then return v.student_code; end if;
    if p_as is distinct from 'student' then return '!bad'; end if;    -- typed as a parent's code: nothing changes
    if v.expires_at is not null and v.expires_at < now() then return '!expired'; end if;      -- printed more than a month ago: the administration prints a new one (not a wrong guess)
    if me <> 'parent' or exists (select 1 from parent_students where parent_id = auth.uid()) then return '!bad'; end if;
    if v.uses >= v.max_uses or exists (select 1 from student_accounts where student_code = v.student_code) then return '!bad'; end if;
    update activation_codes set uses = uses + 1, used_by = auth.uid(), used_at = now() where code = v.code;
    insert into student_accounts (user_id, student_code) values (auth.uid(), v.student_code);
    update profiles set role = 'student' where id = auth.uid();
    return v.student_code;
  end if;
  if p_as = 'student' then return '!bad'; end if;                     -- said it is a student's code but it is a parent's
  if me = 'student' then return '!bad'; end if;                       -- a student's account never becomes a parent's
  if exists (select 1 from parent_students where parent_id = auth.uid() and student_code = v.student_code) then
    return v.student_code;                                            -- the same parent typing it again: nothing changes
  end if;
  if v.expires_at is not null and v.expires_at < now() then return '!expired'; end if;
  if v.uses >= v.max_uses then return '!bad'; end if;                 -- usually two parents per child; a used-up code is not a wrong guess
  update activation_codes set uses = uses + 1, used_by = auth.uid(), used_at = now() where code = v.code;
  insert into parent_students (parent_id, student_code) values (auth.uid(), v.student_code) on conflict do nothing;
  return v.student_code;
end $$;
revoke all on function claim_student(text, text) from public, anon;
grant execute on function claim_student(text, text) to authenticated;

-- ============================================================ what the administration sees about each teacher's week
-- what the administration sees about each teacher's week (numbers only, never the files)
create table if not exists teacher_status (
  teacher_id uuid not null default auth.uid() references auth.users on delete cascade,
  trimester int not null, week int not null,
  teacher_name text not null default '', subject text not null default '',
  done int not null default 0, total int not null default 0, progress_percent int not null default 0,
  items jsonb not null default '[]', updated_at date not null default current_date,
  primary key (teacher_id, trimester, week)
);
alter table teacher_status enable row level security;
drop policy if exists p_ts_read on teacher_status;
create policy p_ts_read on teacher_status for select using ((select my_role()) = 'admin' or teacher_id = (select auth.uid()));
drop policy if exists p_ts_write on teacher_status;
create policy p_ts_write on teacher_status for all using ((select my_role()) in ('admin','teacher') and teacher_id = (select auth.uid())) with check ((select my_role()) in ('admin','teacher') and teacher_id = (select auth.uid()));


-- ============================================================ talking to each other
-- Who teaches which class (sent by the teacher's app from the timetable; no student names). Parents and students of that class can read it to pick a teacher.
create table if not exists teacher_classes (
  teacher_id uuid not null default auth.uid() references auth.users on delete cascade,
  class_id text not null, subject text not null default '', teacher_name text not null default '',
  primary key (teacher_id, class_id, subject)
);
alter table teacher_classes enable row level security;
drop policy if exists p_tc_read on teacher_classes;
create policy p_tc_read on teacher_classes for select using ((select my_role()) = 'admin' or teacher_id = (select auth.uid()) or class_id in (select my_classes()));

-- one conversation per teacher, per child, per kind: parents <-> teacher ('parent_teacher') or the student <-> teacher ('student_teacher')
create table if not exists threads (
  id uuid primary key default gen_random_uuid(),
  kind text not null check (kind in ('parent_teacher','student_teacher')),
  teacher_id uuid not null references auth.users on delete cascade,
  student_code text not null references students(code) on delete cascade,
  opener_id uuid not null default auth.uid() references auth.users on delete cascade,
  created_at timestamptz not null default now(), last_at timestamptz not null default now(),
  unique (teacher_id, student_code, kind)
);
create table if not exists messages (
  id uuid primary key default gen_random_uuid(),
  thread_id uuid not null references threads on delete cascade,
  sender_id uuid default auth.uid() references auth.users on delete set null,
  body text not null check (char_length(btrim(body)) between 1 and 1000),
  hidden boolean not null default false,
  created_at timestamptz not null default now()
);
-- who wrote it, filled by the server (nobody can fake it): 'teacher' / 'parent' / 'student' / 'admin', plus the teacher's name
alter table messages add column if not exists sender_role text not null default '';
alter table messages add column if not exists sender_name text not null default '';
create table if not exists thread_reads (
  thread_id uuid not null references threads on delete cascade, user_id uuid not null default auth.uid() references auth.users on delete cascade,
  read_at timestamptz not null default now(), primary key (thread_id, user_id)
);
create table if not exists message_reports (
  id uuid primary key default gen_random_uuid(),
  message_id uuid not null references messages on delete cascade, reporter_id uuid not null default auth.uid() references auth.users on delete cascade,
  reason text not null default '', status text not null default 'open' check (status in ('open','done')), created_at timestamptz not null default now(),
  unique (message_id, reporter_id)
);
create index if not exists i_msg_thread on messages (thread_id, created_at);
create index if not exists i_thr_teacher on threads (teacher_id, last_at desc);
create index if not exists i_thr_student on threads (student_code);
alter table threads enable row level security;   alter table messages enable row level security;
alter table thread_reads enable row level security;   alter table message_reports enable row level security;

-- The students a parent / a student account may see: a student who has left (archived) is no longer theirs. The link stays, so the administration can bring the student back.
create or replace function parent_codes() returns setof text language sql stable security definer set search_path = public as
$$ select p.student_code from parent_students p join students s on s.code = p.student_code where p.parent_id = auth.uid() and s.archived_at is null and account_active() $$;
create or replace function student_codes() returns setof text language sql stable security definer set search_path = public as
$$ select a.student_code from student_accounts a join students s on s.code = a.student_code where a.user_id = auth.uid() and s.archived_at is null and account_active() $$;
create or replace function is_parent_of(p_student text) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from parent_students p join students s on s.code = p.student_code where p.parent_id = auth.uid() and p.student_code = p_student and s.archived_at is null and account_active()) $$;
create or replace function is_student_account(p_student text) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from student_accounts a join students s on s.code = a.student_code where a.user_id = auth.uid() and a.student_code = p_student and s.archived_at is null and account_active()) $$;
create or replace function teaches_student(p_teacher uuid, p_student text) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from teacher_classes tc join students s on s.class_id = tc.class_id where tc.teacher_id = p_teacher and s.code = p_student)
   and (my_real_role() = 'admin' or p_teacher = auth.uid() or is_parent_of(p_student) or is_student_account(p_student)) $$;      -- answers only about the caller's own child or own teaching: it is not a way to look up other people's students

-- who may READ a conversation: its teacher, the child's parents (both kinds of talk), the child (only the child's own talks with the teachers), and the administration
-- thread_can_see looks only at the values it is given (it never reads the threads table), so the rule can be applied to a row that is being inserted:
-- INSERT ... RETURNING (what the apps do) checks the READ rule on the new row before the row exists, and a rule that searched the table would not find it.
create or replace function thread_can_see(p_teacher uuid, p_student text, p_kind text) returns boolean language sql stable security definer set search_path = public as
$$ select my_real_role() = 'admin' or (p_teacher = auth.uid() and account_active()) or is_parent_of(p_student) or (p_kind = 'student_teacher' and is_student_account(p_student)) $$;
create or replace function thread_visible(p_thread uuid) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from threads t where t.id = p_thread and thread_can_see(t.teacher_id, t.student_code, t.kind)) $$;
-- who may WRITE in it: the teacher; the parents in a parent talk; the student in a student talk (parents only watch those)
create or replace function thread_writable(p_thread uuid) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from threads t where t.id = p_thread and (
     (t.teacher_id = auth.uid() and account_active() and my_real_role() in ('teacher','admin'))
     or (t.kind = 'parent_teacher' and my_real_role() = 'parent' and is_parent_of(t.student_code))
     or (t.kind = 'student_teacher' and my_real_role() = 'student' and is_student_account(t.student_code)))) $$;
create or replace function message_visible(p_message uuid) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from messages m where m.id = p_message and thread_visible(m.thread_id)) $$;

-- The read rules for threads and messages are written as plain expressions, not as a function call per row: a function that runs once for every row of a big
-- table made the lists slow (it cannot be planned as one query). Here the planner evaluates the caller's id and role once, and looks the family links up
-- as a set. The rule is the same as thread_can_see above (which stays for inserts and for thread_writable).
drop policy if exists p_thr_read on threads;
create policy p_thr_read on threads for select using (
  (teacher_id = (select auth.uid()) and (select account_active()))
  or (select my_real_role()) = 'admin'
  or ((select my_real_role()) <> 'it' and student_code in (select parent_codes()))      -- a link opens a conversation for everyone but IT acting as IT (it holds a parent role only through the parent door, where it acts as a parent)
  or ((select my_real_role()) <> 'it' and kind = 'student_teacher' and student_code in (select student_codes())));
drop function if exists thread_can_see(uuid, text);               -- the first version did not look at the kind of talk
drop policy if exists p_thr_new on threads;
create policy p_thr_new on threads for insert with check (
  opener_id = (select auth.uid()) and teaches_student(teacher_id, student_code) and (
    ((select my_real_role()) in ('teacher','admin') and teacher_id = (select auth.uid()))
    or (kind = 'parent_teacher' and (select my_real_role()) = 'parent' and is_parent_of(student_code))
    or (kind = 'student_teacher' and (select my_real_role()) = 'student' and is_student_account(student_code))));

drop policy if exists p_msg_read on messages;
create policy p_msg_read on messages for select using (
  ((select my_real_role()) = 'admin' or thread_id in (select t.id from threads t))       -- threads: only the conversations the caller may read (p_thr_read)
  and (not hidden or (select my_real_role()) = 'admin'));
drop policy if exists p_msg_send on messages;
create policy p_msg_send on messages for insert with check (sender_id = (select auth.uid()) and not hidden and thread_writable(thread_id));
drop policy if exists p_msg_hide on messages;
create policy p_msg_hide on messages for update using ((select my_real_role()) = 'admin') with check ((select my_real_role()) = 'admin');
revoke update on messages from anon, authenticated;
grant update (hidden) on messages to authenticated;          -- the administration can hide a message; nobody can edit what was written

create or replace function touch_thread() returns trigger language plpgsql security definer set search_path = public as
$$ begin update threads set last_at = new.created_at where id = new.thread_id; return new; end $$;
create or replace function stamp_message() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  new.sender_role := my_real_role();
  new.created_at := now();                                   -- the time is the server's: an app cannot date a message in the future (that would hide the ones after it)
  new.sender_name := case when my_real_role() in ('teacher','admin')
    then coalesce(nullif((select full_name from profiles where id = auth.uid()), ''), (select max(teacher_name) from teacher_classes where teacher_id = auth.uid() and teacher_name <> ''), '') else '' end;
  return new;
end $$;
drop trigger if exists on_message_stamp on messages;
create trigger on_message_stamp before insert on messages for each row execute function stamp_message();
drop trigger if exists on_message_sent on messages;
create trigger on_message_sent after insert on messages for each row execute function touch_thread();

-- functions are open to everyone by default (Supabase hands EXECUTE to anon and authenticated): close what an app has no reason to call
revoke all on function touch_thread() from public, anon, authenticated;
revoke all on function stamp_message() from public, anon, authenticated;
revoke all on function new_user() from public, anon, authenticated;
revoke all on function teaches_student(uuid, text) from public, anon;
grant execute on function teaches_student(uuid, text) to authenticated;

drop policy if exists p_tr_own on thread_reads;
create policy p_tr_own on thread_reads for all using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()) and thread_visible(thread_id));

drop policy if exists p_rep_new on message_reports;
create policy p_rep_new on message_reports for insert with check (reporter_id = (select auth.uid()) and message_visible(message_id)
  and not exists (select 1 from messages m where m.id = message_id and m.sender_id = (select auth.uid())));      -- nobody reports their own message
drop policy if exists p_rep_read on message_reports;
create policy p_rep_read on message_reports for select using ((select my_real_role()) = 'admin' or reporter_id = (select auth.uid()));
drop policy if exists p_rep_done on message_reports;
create policy p_rep_done on message_reports for update using ((select my_real_role()) = 'admin') with check ((select my_real_role()) = 'admin');

-- ============================================================ indexes for the questions the app asks most
-- indexes for the questions the app asks most (by class, by student, by parent)
create index if not exists i_students_class on students (class_id);
create index if not exists i_pub_class on publications (class_id, created_at desc);
create index if not exists i_ps_student on parent_students (student_code);
create index if not exists i_codes_student on activation_codes (student_code);
create index if not exists i_wp_class on week_plans (class_id, trimester desc, week desc);
create index if not exists i_ann_dates on announcements (starts_on desc);
create index if not exists i_msg_created on messages (created_at desc);
create index if not exists i_thr_last on threads (last_at desc);
create index if not exists i_grades_teacher on grades (teacher_id);
create index if not exists i_tc_class on teacher_classes (class_id);
create index if not exists i_sa_student on student_accounts (student_code);
create index if not exists i_pub_teacher on publications (teacher_id);
create index if not exists i_wp_teacher on week_plans (teacher_id);
create index if not exists i_rep_status on message_reports (status, created_at);

-- ============================================================ the classes' own timetables
-- Written by the administration (one row per class, day and period); read by the staff and by the families of that class.
create table if not exists class_timetable (
  class_id text not null, day text not null, period text not null,
  subject text not null default '', teacher text not null default '',
  start_time text not null default '', end_time text not null default '',
  primary key (class_id, day, period)
);
alter table class_timetable enable row level security;
drop policy if exists p_ctt_read on class_timetable;
create policy p_ctt_read on class_timetable for select using ((select my_role()) in ('admin','teacher') or class_id in (select my_classes()));
drop policy if exists p_ctt_write on class_timetable;
create policy p_ctt_write on class_timetable for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');

-- ============================================================ teachers work only with their own classes
-- A teacher is linked to a class by the administration's class timetable (the name on the lessons is the account's name), or by the administration directly.
-- Everything a teacher reads or writes about children (students, grades, files, plans, messages) is limited to the classes they are linked to.
create or replace function my_taught_classes() returns setof text language sql stable security definer set search_path = public as
$$ select class_id from teacher_classes where teacher_id = auth.uid() and account_active() $$;
create or replace function my_timetable_classes() returns setof text language sql stable security definer set search_path = public as
$$ select distinct t.class_id from class_timetable t, (select lower(regexp_replace(full_name, '\s', '', 'g')) as me from profiles where id = auth.uid() and disabled_at is null) p
   where p.me <> '' and p.me = any (select lower(regexp_replace(x, '\s', '', 'g')) from unnest(regexp_split_to_array(t.teacher, '\s*[,/&;+]\s*')) x) $$;      -- spaces and capitals do not count: the app finds a teacher in the same way

drop policy if exists p_tc_write on teacher_classes;      -- the first version let a teacher link themselves to ANY class; a leftover policy would still allow it (policies add up)
drop policy if exists p_tc_ins on teacher_classes;
create policy p_tc_ins on teacher_classes for insert with check ((select my_role()) = 'teacher' and teacher_id = (select auth.uid()) and class_id in (select my_timetable_classes()));
drop policy if exists p_tc_admin on teacher_classes;
create policy p_tc_admin on teacher_classes for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');
-- One link per teacher, class and subject: an empty-subject row next to a filled one is a duplicate (the family would see the teacher twice). Clean up, then refuse new ones.
delete from teacher_classes t where btrim(t.subject) = '' and exists (select 1 from teacher_classes o where o.teacher_id = t.teacher_id and o.class_id = t.class_id and btrim(o.subject) <> '');
alter table teacher_classes drop constraint if exists tc_subject_filled;
alter table teacher_classes add constraint tc_subject_filled check (btrim(subject) <> '') not valid;   -- "not valid": rows that were already there are not checked, new ones are

drop policy if exists p_students_read on students;
create policy p_students_read on students for select using ((select my_role()) = 'admin' or (archived_at is null and (
  ((select my_role()) = 'teacher' and class_id in (select my_taught_classes()))
  or code in (select parent_codes()) or code in (select student_codes()))));
drop policy if exists p_ps_read on parent_students;
create policy p_ps_read on parent_students for select using (parent_id = (select auth.uid()) or (select my_role()) = 'admin');

-- A child who changes class keeps the marks the previous teacher wrote. Those rows belong to a teacher who no longer teaches the child; the teacher who teaches the child now
-- may read them and take them over (the next send of that week or term writes over them and they become his). A row is "mine to work with" when I teach the child's class
-- and its owner is me, nobody, or a teacher who no longer teaches that class. Another teacher who still teaches the class keeps his own rows apart.
create or replace function grade_row_mine(p_student text, p_owner uuid) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from students s join teacher_classes me on me.class_id = s.class_id and me.teacher_id = auth.uid() where s.code = p_student and account_active())
   and (p_owner is null or p_owner = auth.uid()
        or not exists (select 1 from students s join teacher_classes o on o.class_id = s.class_id and o.teacher_id = p_owner where s.code = p_student)) $$;
revoke all on function grade_row_mine(text, uuid) from public, anon;  grant execute on function grade_row_mine(text, uuid) to authenticated;
-- a teacher's write always leaves the row owned by that teacher (also when the send lands on a row of the previous teacher: the "take over")
create or replace function own_the_row() returns trigger language plpgsql security definer set search_path = public as
$$ begin if auth.uid() is not null and my_role() = 'teacher' then new.teacher_id := auth.uid(); end if; return new; end $$;
revoke all on function own_the_row() from public, anon, authenticated;
drop trigger if exists t_own_grades on grades;
create trigger t_own_grades before insert or update on grades for each row execute function own_the_row();

drop policy if exists p_grades_read on grades;
create policy p_grades_read on grades for select using ((select my_role()) = 'admin' or ((select my_role()) = 'teacher' and grade_row_mine(student_code, teacher_id)) or student_code in (select parent_codes())
  or student_code in (select student_codes()));

drop policy if exists p_grades_write on grades;
create policy p_grades_write on grades for all
  using ((select my_role()) = 'admin' or ((select my_role()) = 'teacher' and grade_row_mine(student_code, teacher_id)))
  with check ((select my_role()) = 'admin' or ((select my_role()) = 'teacher' and teacher_id = (select auth.uid()) and student_code in (select code from students where class_id in (select my_taught_classes()))));
drop policy if exists p_pub_write on publications;
create policy p_pub_write on publications for all
  using ((select my_role()) = 'admin' or ((select my_role()) = 'teacher' and teacher_id = (select auth.uid()) and class_id in (select my_taught_classes())))
  with check ((select my_role()) = 'admin' or ((select my_role()) = 'teacher' and teacher_id = (select auth.uid()) and class_id in (select my_taught_classes())));
drop policy if exists p_wp_write on week_plans;
create policy p_wp_write on week_plans for all
  using ((select my_role()) = 'admin' or ((select my_role()) = 'teacher' and teacher_id = (select auth.uid()) and class_id in (select my_taught_classes())))
  with check ((select my_role()) = 'admin' or ((select my_role()) = 'teacher' and teacher_id = (select auth.uid()) and class_id in (select my_taught_classes())));

-- the files: a teacher adds files and reads, replaces or deletes only their own; the administration does everything
drop policy if exists p_files_staff on storage.objects;
drop policy if exists p_files_teacher_add on storage.objects;      -- older versions of the teacher's file rules: dropped so only the rule below applies
drop policy if exists p_files_teacher_own on storage.objects;
drop policy if exists p_files_admin on storage.objects;
create policy p_files_admin on storage.objects for all using (bucket_id = 'files' and (select my_role()) = 'admin') with check (bucket_id = 'files' and (select my_role()) = 'admin');
drop policy if exists p_files_teacher on storage.objects;
create policy p_files_teacher on storage.objects for all
  using (bucket_id = 'files' and (select my_role()) = 'teacher' and (owner = (select auth.uid()) or owner_id = (select auth.uid())::text))
  with check (bucket_id = 'files' and (select my_role()) = 'teacher');

-- ============================================================ final results (per student, subject and trimester)
-- avg_score = the term work (the average of the weekly marks, out of avg_max); final_score = the final exam mark the teacher writes (out of final_max).
-- The two maximums belong to each row (the school's own, or the subject's): nothing is fixed at 85 / 15 / 100 any more. parts = what the certificate prints
-- in its part columns: [{"k": key, "ar": name, "en": name, "v": the student's average in the part, "m": the part's mark}].
-- Families see a result only after the administration publishes the class for that trimester (results_release).
create table if not exists results (
  student_code text not null references students(code) on delete cascade,
  trimester int not null, subject text not null,
  avg_score numeric, final_score numeric,
  teacher_id uuid references auth.users default auth.uid(), updated_at timestamptz not null default now(),
  primary key (student_code, trimester, subject)
);
-- for a server made before the maximums moved into the rows: add them (old rows were out of 85 and 15), and drop the old fixed limits
alter table results add column if not exists avg_max numeric not null default 85;
alter table results add column if not exists final_max numeric not null default 15;
alter table results add column if not exists parts jsonb;
-- the class the result was published under: the family keeps seeing its child's published result when the child later moves to another class (release is decided per class, visibility follows the result)
alter table results add column if not exists released_class text;
-- the grade labels the result was published under (a copy of the school's scale at that moment)
alter table results add column if not exists released_scale jsonb;
alter table results drop constraint if exists results_avg_score_check;
alter table results drop constraint if exists results_final_score_check;
alter table results drop constraint if exists results_marks_fit;
alter table results add constraint results_marks_fit check (
  avg_max > 0 and avg_max <= 1000 and final_max > 0 and final_max <= 1000
  and (avg_score is null or (avg_score >= 0 and avg_score <= avg_max))
  and (final_score is null or (final_score >= 0 and final_score <= final_max))
  and (parts is null or (jsonb_typeof(parts) = 'array' and jsonb_array_length(parts) <= 12)));
create table if not exists results_release (
  class_id text not null, trimester int not null,
  released_at timestamptz not null default now(), released_by uuid references auth.users default auth.uid(),
  primary key (class_id, trimester)
);
alter table results_release add column if not exists scale jsonb;
-- small settings for the whole school, written by the administration (for now: "grade_scale", the labels Excellent / Very good / ...)
create table if not exists school_settings (key text primary key, value jsonb not null, updated_at timestamptz not null default now());
create index if not exists i_results_teacher on results (teacher_id);
alter table results enable row level security;  alter table results_release enable row level security;  alter table school_settings enable row level security;

create or replace function mark_results_released() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  if tg_op = 'INSERT' then
    -- a result keeps the grade labels (Excellent, Very good ...) the class was published under: changing the school's scale later does not relabel what families were already told
    update results set released_class = new.class_id,
           released_scale = coalesce(new.scale, (select value from school_settings where key = 'grade_scale'))
     where trimester = new.trimester and released_class is null and student_code in (select code from students where class_id = new.class_id);
    update results_release set scale = (select value from school_settings where key = 'grade_scale')
     where class_id = new.class_id and trimester = new.trimester and scale is null;                    -- a publishing that did not carry the labels gets the ones of today
  else
    update results set released_class = null, released_scale = null where released_class = old.class_id and trimester = old.trimester;
  end if;
  return null;
end $$;
revoke all on function mark_results_released() from public, anon, authenticated;
drop trigger if exists t_mark_released on results_release;
create trigger t_mark_released after insert or delete on results_release for each row execute function mark_results_released();
-- results that were published before this column existed
update results r set released_class = rr.class_id from students s join results_release rr on rr.class_id = s.class_id where s.code = r.student_code and rr.trimester = r.trimester and r.released_class is null;
-- results published before the scale was kept with them: the school's scale of today becomes the one they were published under
update results_release set scale = (select value from school_settings where key = 'grade_scale') where scale is null;
update results r set released_scale = coalesce(rr.scale, (select value from school_settings where key = 'grade_scale'))
  from students s join results_release rr on rr.class_id = s.class_id
 where s.code = r.student_code and rr.trimester = r.trimester and r.released_class is not null and r.released_scale is null;
drop trigger if exists t_own_results on results;
create trigger t_own_results before insert or update on results for each row execute function own_the_row();

drop policy if exists p_release_read on results_release;
create policy p_release_read on results_release for select using (
  (select my_role()) = 'admin'
  or ((select my_role()) = 'teacher' and class_id in (select my_taught_classes()))
  or class_id in (select my_classes()));
drop policy if exists p_release_write on results_release;
create policy p_release_write on results_release for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');

drop policy if exists p_results_read on results;
create policy p_results_read on results for select using (
  (select my_role()) = 'admin'
  or ((select my_role()) = 'teacher' and grade_row_mine(student_code, teacher_id))
  or ((released_class is not null
       or exists (select 1 from students s join results_release r on r.class_id = s.class_id and r.trimester = results.trimester where s.code = results.student_code))
      and (student_code in (select parent_codes())
           or student_code in (select student_codes()))));
drop policy if exists p_results_write on results;
create policy p_results_write on results for all
  using ((select my_role()) = 'admin' or ((select my_role()) = 'teacher' and grade_row_mine(student_code, teacher_id)
    and released_class is null
    and not exists (select 1 from students s join results_release r on r.class_id = s.class_id and r.trimester = results.trimester where s.code = results.student_code)))
  with check ((select my_role()) = 'admin' or ((select my_role()) = 'teacher' and teacher_id = (select auth.uid())
    and student_code in (select code from students where class_id in (select my_taught_classes()))
    and released_class is null
    and not exists (select 1 from students s join results_release r on r.class_id = s.class_id and r.trimester = results.trimester where s.code = results.student_code)));

drop policy if exists p_settings_read on school_settings;
create policy p_settings_read on school_settings for select using ((select my_role()) <> 'none');      -- my_role() is never null (it says «none»), so the old test let a person who is not signed in read it too
drop policy if exists p_settings_write on school_settings;
create policy p_settings_write on school_settings for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');

-- ============================================================ the school years
-- THE SCHOOL YEARS: one row per year, with the year's calendar (terms, holidays, events: the same shape the parents' site reads) and which year is the current one.
-- The live tables (grades, results...) always hold the current year; a finished year lives in year_archive under its label (below), so a mark is never mixed between years.
create table if not exists school_years (
  label text primary key check (label ~ '^[0-9]{4}-[0-9]{4}$'),
  calendar jsonb not null default '{}'::jsonb,
  is_current boolean not null default false,
  closed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create unique index if not exists school_years_one_current on school_years (is_current) where is_current;
alter table school_years enable row level security;
drop policy if exists p_school_years_read on school_years;
create policy p_school_years_read on school_years for select using ((select my_role()) is not null and (select my_role()) <> 'none');
drop policy if exists p_school_years_write on school_years;
create policy p_school_years_write on school_years for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');

-- Publishing a year (the administration, or IT): saves its calendar and makes it the current year in one step, so there is never "no current year" or two.
create or replace function publish_school_year(p_label text, p_calendar jsonb) returns jsonb language plpgsql security definer set search_path = public as
$$
begin
  if my_role() is distinct from 'admin' then raise exception 'administration only'; end if;
  if p_label !~ '^[0-9]{4}-[0-9]{4}$' then raise exception 'the year must look like 2026-2027'; end if;
  if jsonb_typeof(p_calendar -> 'terms') is distinct from 'array' or jsonb_typeof(p_calendar -> 'holidays') is distinct from 'array' or jsonb_typeof(p_calendar -> 'events') is distinct from 'array' then
    raise exception 'the calendar needs terms, holidays and events';
  end if;
  perform audit_event('publish_school_year', 'school_years', p_label, '{}'::jsonb);
  update school_years set is_current = false where is_current and label <> p_label;
  insert into school_years (label, calendar, is_current) values (p_label, p_calendar, true)
    on conflict (label) do update set calendar = excluded.calendar, is_current = true, updated_at = now();
  return jsonb_build_object('label', p_label, 'terms', jsonb_array_length(p_calendar -> 'terms'), 'holidays', jsonb_array_length(p_calendar -> 'holidays'), 'events', jsonb_array_length(p_calendar -> 'events'));
end $$;
revoke all on function publish_school_year(text, jsonb) from public, anon;
grant execute on function publish_school_year(text, jsonb) to authenticated;

-- ============================================================ the archive of a finished school year
-- ARCHIVE OF A FINISHED SCHOOL YEAR: at the end of the year the marks and final results are moved out of the live tables into year_archive (one row each, kept as they were),
-- so the new year starts empty and the old year can be brought back. Only the administration can do either, and only through these two functions.
create table if not exists year_archive (
  id bigserial primary key,
  year_label text not null,
  source text not null check (source in ('grades', 'results', 'results_release')),
  row jsonb not null,
  archived_at timestamptz not null default now()
);
create index if not exists year_archive_label on year_archive (year_label, source);
alter table year_archive enable row level security;
drop policy if exists p_year_archive_admin on year_archive;
create policy p_year_archive_admin on year_archive for select using ((select my_role()) = 'admin');

create or replace function archive_school_year(p_label text) returns jsonb language plpgsql security definer set search_path = public as
$$
declare g int; r int; rr int;
begin
  if my_role() is distinct from 'admin' then raise exception 'administration only'; end if;
  if btrim(coalesce(p_label, '')) = '' then raise exception 'the year needs a name'; end if;
  -- a year that is already archived must not take this year's new marks under the same name (running it again when nothing new was written is still fine)
  if exists (select 1 from year_archive where year_label = p_label) and (exists (select 1 from grades) or exists (select 1 from results) or exists (select 1 from results_release)) then
    raise exception 'the year % is already archived and new marks were written since: give the new year its own name', p_label;
  end if;
  with moved as (delete from grades where true returning *) insert into year_archive (year_label, source, row) select p_label, 'grades', to_jsonb(moved) from moved;
  get diagnostics g = row_count;
  with moved as (delete from results where true returning *) insert into year_archive (year_label, source, row) select p_label, 'results', to_jsonb(moved) from moved;
  get diagnostics r = row_count;
  with moved as (delete from results_release where true returning *) insert into year_archive (year_label, source, row) select p_label, 'results_release', to_jsonb(moved) from moved;
  get diagnostics rr = row_count;
  update school_years set closed_at = coalesce(closed_at, now()) where label = p_label;
  perform audit_event('archive_school_year', 'school_years', p_label, jsonb_build_object('grades', g, 'results', r, 'results_release', rr));
  return jsonb_build_object('grades', g, 'results', r, 'results_release', rr);
end $$;

-- The family keeps its own child's published results of the years that were closed (the live results table holds only the current year). Only the parent or the student of THAT child,
-- only results that were published (released_class is set when the administration publishes), and nothing else of the archive.
drop function if exists my_past_results(text);
create or replace function my_past_results(p_student text)
returns table (year_label text, trimester int, subject text, avg_score numeric, final_score numeric, avg_max numeric, final_max numeric, released_scale jsonb)
language sql stable security definer set search_path = public as
$$ select a.year_label, (a.row ->> 'trimester')::int, a.row ->> 'subject', (a.row ->> 'avg_score')::numeric, (a.row ->> 'final_score')::numeric,
          coalesce((a.row ->> 'avg_max')::numeric, 85), coalesce((a.row ->> 'final_max')::numeric, 15), a.row -> 'released_scale'
   from year_archive a
   where a.source = 'results' and a.row ->> 'student_code' = p_student and a.row ->> 'released_class' is not null
     and (is_parent_of(p_student) or is_student_account(p_student))
   order by a.year_label desc, 2, 3 $$;
revoke all on function my_past_results(text) from public, anon;
grant execute on function my_past_results(text) to authenticated;

create or replace function restore_school_year(p_label text) returns jsonb language plpgsql security definer set search_path = public as
$$
declare g int; r int; rr int;
begin
  if my_role() is distinct from 'admin' then raise exception 'administration only'; end if;
  -- the archive goes back into the live tables, which hold the CURRENT year: with this year's marks already there it would mix the two years (and drop the rows that collide). It refuses instead.
  if exists (select 1 from grades) or exists (select 1 from results) or exists (select 1 from results_release) then
    raise exception 'the current year already has marks or results: restoring % now would mix the two years', p_label;
  end if;
  insert into grades select x.* from jsonb_populate_recordset(null::grades, (select coalesce(jsonb_agg(row || jsonb_build_object('absent', coalesce((row ->> 'absent')::boolean, false))), '[]'::jsonb) from year_archive where year_label = p_label and source = 'grades')) x on conflict do nothing;
  get diagnostics g = row_count;
  insert into results select x.* from jsonb_populate_recordset(null::results, (select coalesce(jsonb_agg(row), '[]'::jsonb) from year_archive where year_label = p_label and source = 'results')) x on conflict do nothing;
  get diagnostics r = row_count;
  insert into results_release select x.* from jsonb_populate_recordset(null::results_release, (select coalesce(jsonb_agg(row), '[]'::jsonb) from year_archive where year_label = p_label and source = 'results_release')) x on conflict do nothing;
  get diagnostics rr = row_count;
  delete from year_archive where year_label = p_label;
  update school_years set closed_at = null where label = p_label;
  perform audit_event('restore_school_year', 'school_years', p_label, '{}'::jsonb);
  return jsonb_build_object('grades', g, 'results', r, 'results_release', rr);
end $$;
revoke all on function archive_school_year(text) from public, anon;
revoke all on function restore_school_year(text) from public, anon;
grant execute on function archive_school_year(text) to authenticated;
grant execute on function restore_school_year(text) to authenticated;

-- ============================================================ the school's public page: news
-- The school's public page shows its news from here (the landing page, before anyone signs in).
-- Nothing reaches it unless the administration ticked "show on the website" AND the announcement is for everyone ('all') AND it is current.
-- Two separate locks, so a mistake in one is not enough:
--   1. the table refuses on_website = true on an announcement that is not for everyone (a check), and
--   2. the view repeats both tests in its own where clause. The view runs with the CALLER's rights (security_invoker, as Supabase's advisor asks), and
--      the public may read only announcements that pass the same two tests (policy p_ann_public_read) and only the columns the view shows, never who wrote it.
alter table announcements add column if not exists on_website boolean not null default false;
alter table announcements drop constraint if exists announcements_site_needs_all;
alter table announcements add constraint announcements_site_needs_all check (not on_website or audience = 'all');

-- the public (not signed in, or signed in without a role) may read an announcement only when it is ticked for the website, for everyone, and current
drop policy if exists p_ann_public_read on announcements;
create policy p_ann_public_read on announcements for select to anon, authenticated using (
  on_website is true and audience = 'all'
  and starts_on <= current_date and (ends_on is null or ends_on >= current_date));
-- the anonymous visitor gets only the columns the view shows plus the four the tests above need (never created_by)
revoke all on announcements from anon;
grant select (id, title, body, title_en, body_en, image_path, image_path_en, starts_on, ends_on, created_at, on_website, audience) on announcements to anon;

create or replace view public_news with (security_invoker = true) as
select id, title, body, title_en, body_en, image_path, image_path_en, starts_on, created_at
from announcements
where on_website is true
  and audience = 'all'
  and starts_on <= current_date
  and (ends_on is null or ends_on >= current_date);

-- (create or replace keeps the view's setting only when it is stated, so it is stated again here for a server that already has the older view)
alter view public_news set (security_invoker = true);
-- Supabase gives every new object in this schema full rights to the public roles. A plain view like this one can be written through:
-- leaving those rights would let anyone on the internet change or delete announcements. Only reading is given back.
revoke all on public_news from public, anon, authenticated;
grant select on public_news to anon, authenticated;
notify pgrst, 'reload schema';

-- ============================================================ roles: who may change them
-- Roles: who may change them
-- The school's IT may do everything the administration does EXCEPT read the conversations of families (see my_real_role above), so IT must never be able to
-- make itself an administrator: only an administrator can give, take away or change the 'admin' role, in either table that holds it.
alter table user_roles enable row level security;
drop policy if exists p_roles_read on user_roles;
create policy p_roles_read on user_roles for select using (user_id = (select auth.uid()) or (select my_role()) = 'admin');
drop policy if exists p_roles_write on user_roles;
create policy p_roles_write on user_roles for all
  using ((select my_role()) = 'admin' and ((select my_real_role()) = 'admin' or (user_id <> (select auth.uid()) and not is_admin_person(user_id))))
  with check ((select my_role()) = 'admin' and ((select my_real_role()) = 'admin' or (user_id <> (select auth.uid()) and not is_admin_person(user_id))));      -- IT gives no role to itself and changes none of an administrator's

create or replace function guard_admin_role() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  if auth.uid() is not null and my_real_role() is distinct from 'admin' then          -- the SQL editor and the server itself (no signed-in person) are not held back
    if (tg_op <> 'DELETE' and new.role = 'admin' and (tg_op = 'INSERT' or tg_table_name = 'user_roles' or new.role is distinct from old.role))
       or (tg_op <> 'INSERT' and old.role = 'admin' and (tg_op = 'DELETE' or tg_table_name = 'user_roles' or new.role is distinct from old.role)) then
      raise exception 'only the administration can give or take away the administration role';
    end if;
  end if;
  return case when tg_op = 'DELETE' then old else new end;
end $$;
drop trigger if exists t_guard_admin_profiles on profiles;
create trigger t_guard_admin_profiles before insert or update of role or delete on profiles for each row execute function guard_admin_role();
drop trigger if exists t_guard_admin_roles on user_roles;
create trigger t_guard_admin_roles before insert or update or delete on user_roles for each row execute function guard_admin_role();

-- the school always keeps at least one administrator: the last one cannot be demoted or removed by a signed-in person (the SQL editor can, so a mistake is never a dead end)
create or replace function guard_last_admin() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  if auth.uid() is not null and old.role = 'admin' and (tg_op = 'DELETE' or new.role is distinct from 'admin')
     and not exists (select 1 from profiles where role = 'admin' and id <> old.id) then
    raise exception 'the school must keep at least one administrator';
  end if;
  return case when tg_op = 'DELETE' then old else new end;
end $$;
drop trigger if exists t_guard_last_admin on profiles;
create trigger t_guard_last_admin before update of role or delete on profiles for each row execute function guard_last_admin();
revoke all on function guard_last_admin() from public, anon, authenticated;

-- the main role in profiles is always one of the person's roles in user_roles
create or replace function sync_profile_role() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  insert into user_roles (user_id, role) values (new.id, new.role) on conflict do nothing;
  if tg_op = 'UPDATE' and old.role is distinct from new.role then delete from user_roles where user_id = new.id and role = old.role; end if;
  return new;
end $$;
drop trigger if exists t_profile_role on profiles;
create trigger t_profile_role after insert or update of role on profiles for each row execute function sync_profile_role();
insert into user_roles (user_id, role) select id, role from profiles on conflict do nothing;
revoke all on function guard_admin_role() from public, anon, authenticated;
revoke all on function sync_profile_role() from public, anon, authenticated;

-- ============================================================ classes, subjects and staff
-- Classes, subjects, staff: one row for each, so they can be named, grouped, renamed and archived in one place.
-- The apps still send a class id and a subject as plain text (that does not change); a row for it is made the first time it is seen, and the administration then
-- gives it a name, a stage, a department, or archives it. Nothing here deletes or blocks anything the apps already do.
create table if not exists classes (
  id text primary key,                                       -- the same text the apps send as class_id (for example g4-a)
  name text not null default '', name_en text not null default '',
  grade_id text not null default '',
  archived_at timestamptz, created_at timestamptz not null default now()
);
create table if not exists subjects (
  id uuid primary key default gen_random_uuid(),
  name text not null,                                        -- as the apps send it
  name_ar text not null default '', name_en text not null default '',
  department text not null default '',                       -- the head of a department sees the subjects of his department
  archived_at timestamptz, created_at timestamptz not null default now()
);
create unique index if not exists subjects_name_key on subjects (lower(btrim(name)));
create table if not exists staff (
  id uuid primary key default gen_random_uuid(),
  full_name text not null, full_name_en text not null default '',
  user_id uuid unique references auth.users on delete set null,      -- the account of this person, once they have one
  department text not null default '',
  archived_at timestamptz, created_at timestamptz not null default now()
);
create unique index if not exists staff_name_key on staff (lower(regexp_replace(btrim(full_name), '\s+', ' ', 'g')));
alter table classes enable row level security;  alter table subjects enable row level security;  alter table staff enable row level security;
drop policy if exists p_classes_read on classes;   create policy p_classes_read on classes for select using ((select my_role()) <> 'none');
drop policy if exists p_classes_write on classes;  create policy p_classes_write on classes for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');
drop policy if exists p_subjects_read on subjects;  create policy p_subjects_read on subjects for select using ((select my_role()) <> 'none');
drop policy if exists p_subjects_write on subjects; create policy p_subjects_write on subjects for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');
drop policy if exists p_staff_read on staff;   create policy p_staff_read on staff for select using ((select my_role()) in ('admin', 'teacher'));
drop policy if exists p_staff_write on staff;  create policy p_staff_write on staff for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');

create or replace function register_class() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  if coalesce(new.class_id, '') <> '' then insert into classes (id) values (new.class_id) on conflict do nothing; end if;
  return new;
end $$;
create or replace function register_subject() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  if btrim(coalesce(new.subject, '')) <> '' then insert into subjects (name) values (btrim(new.subject)) on conflict do nothing; end if;
  return new;
end $$;
do $$ declare t text; begin
  foreach t in array array['students', 'class_timetable', 'teacher_classes', 'week_plans', 'publications', 'results_release'] loop
    execute format('drop trigger if exists t_register_class on %I', t);
    execute format('create trigger t_register_class before insert or update of class_id on %I for each row execute function register_class()', t);
  end loop;
  foreach t in array array['class_timetable', 'teacher_classes', 'week_plans', 'results'] loop
    execute format('drop trigger if exists t_register_subject on %I', t);
    execute format('create trigger t_register_subject before insert or update of subject on %I for each row execute function register_subject()', t);
  end loop;
end $$;
revoke all on function register_class() from public, anon, authenticated;
revoke all on function register_subject() from public, anon, authenticated;

-- a new teacher/administration account takes the staff row of the same name (made from the timetable) or gets its own
create or replace function sync_staff() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  if new.role in ('admin', 'it', 'teacher') and btrim(new.full_name) <> '' and not exists (select 1 from staff where user_id = new.id) then
    update staff set user_id = new.id where user_id is null
      and lower(regexp_replace(btrim(full_name), '\s+', ' ', 'g')) = lower(regexp_replace(btrim(new.full_name), '\s+', ' ', 'g'));
    if not found then insert into staff (full_name, user_id) values (btrim(new.full_name), new.id) on conflict do nothing; end if;
  end if;
  return new;
end $$;
drop trigger if exists t_profile_staff on profiles;
create trigger t_profile_staff after insert or update of role, full_name on profiles for each row execute function sync_staff();
revoke all on function sync_staff() from public, anon, authenticated;

-- fill them from what the server already holds (safe to run again)
insert into classes (id) select class_id from (
  select class_id from students union select class_id from class_timetable union select class_id from teacher_classes
  union select class_id from week_plans union select class_id from publications union select class_id from results_release) x
  where coalesce(class_id, '') <> '' on conflict do nothing;
update classes c set grade_id = s.g from (select class_id, max(grade_id) g from students where grade_id <> '' group by class_id) s where s.class_id = c.id and c.grade_id = '';
insert into subjects (name) select distinct btrim(subject) from (
  select subject from class_timetable union all select subject from teacher_classes union all select subject from week_plans
  union all select subject from results union all select subject from grades) x
  where btrim(coalesce(subject, '')) <> '' on conflict do nothing;
insert into staff (full_name, user_id) select btrim(full_name), id from profiles where role in ('admin', 'it', 'teacher') and btrim(full_name) <> '' on conflict do nothing;
insert into staff (full_name) select n from (select distinct btrim(unnest(string_to_array(teacher, '/'))) n from class_timetable) x
  where n <> '' on conflict do nothing;                       -- teachers who are in the timetable but have no account yet

-- ============================================================ the audit log
-- AUDIT LOG: who in the administration (or IT) changed what, and when. Read by the administration and IT only; nobody can change or delete a line.
-- Only changes made by a signed-in administration/IT account are written (teachers' marks and parents' actions are not, and neither is the SQL editor, so a bulk fix there stays quiet).
create table if not exists audit_log (
  id bigint generated always as identity primary key,
  at timestamptz not null default now(),
  actor uuid, actor_name text not null default '', actor_role text not null default '',
  action text not null, target text not null, key text not null default '', detail jsonb not null default '{}'::jsonb
);
create index if not exists audit_log_at on audit_log (at desc);
alter table audit_log enable row level security;
drop policy if exists p_audit_read on audit_log;
create policy p_audit_read on audit_log for select using ((select my_role()) = 'admin');
revoke insert, update, delete, truncate on audit_log from anon, authenticated;

create or replace function audit_event(p_action text, p_target text, p_key text, p_detail jsonb) returns void language plpgsql security definer set search_path = public as
$$ begin
  if my_role() is distinct from 'admin' then return; end if;
  insert into audit_log (actor, actor_name, actor_role, action, target, key, detail)
    values (auth.uid(), coalesce((select full_name from profiles where id = auth.uid()), ''), my_real_role(), p_action, p_target, coalesce(p_key, ''), coalesce(p_detail, '{}'::jsonb));
end $$;
revoke all on function audit_event(text, text, text, jsonb) from public, anon, authenticated;

-- ============================================================ taking an account away (and giving it back)
-- Only the administration or IT, never one's own account, and IT never an administrator's. The person cannot sign in any more (the auth service refuses a banned account and the sessions are
-- ended); the marks and messages they wrote stay under their id; their links to classes are removed so the families no longer see them as a teacher to write to. Enabling it again
-- gives the sign-in back; the teacher takes his classes from the school again.
create or replace function set_account_disabled(p_user uuid, p_disabled boolean) returns void language plpgsql security definer set search_path = public as
$$
declare target text;
begin
  if my_role() is distinct from 'admin' then raise exception 'only the administration can do this' using errcode = '42501'; end if;
  if p_user = auth.uid() then raise exception 'you cannot disable your own account' using errcode = '42501'; end if;
  select role into target from profiles where id = p_user;
  if target is null then raise exception 'this account is not on the school server' using errcode = 'P0002'; end if;
  if (target = 'admin' or exists (select 1 from user_roles where user_id = p_user and role = 'admin')) and my_real_role() <> 'admin' then
    raise exception 'IT cannot disable an administrator' using errcode = '42501';
  end if;
  update profiles set disabled_at = case when p_disabled then now() else null end where id = p_user;
  update auth.users set banned_until = case when p_disabled then 'infinity'::timestamptz else null end where id = p_user;
  if p_disabled then
    delete from teacher_classes where teacher_id = p_user;
    delete from auth.sessions where user_id = p_user;
  end if;
  perform audit_event(case when p_disabled then 'disable_account' else 'enable_account' end, 'profiles', p_user::text, '{}'::jsonb);
end $$;
revoke all on function set_account_disabled(uuid, boolean) from public, anon;
grant execute on function set_account_disabled(uuid, boolean) to authenticated;

-- ============================================================ the school's grade settings (period length, textbook, LMS stage name, age band)
-- The administration writes them once per grade (and per subject when the textbook differs: subject '' = every subject); a teacher who works with the school takes them
-- instead of typing his own. Staff read; only the administration (and IT) write; families and anonymous nobody.
create table if not exists grade_settings (
  grade_id text not null check (length(grade_id) between 1 and 20),
  subject text not null default '' check (length(subject) <= 60),
  period_minutes integer check (period_minutes between 5 and 240),
  textbook text not null default '' check (length(textbook) <= 120),
  lms_stage_name text not null default '' check (length(lms_stage_name) <= 80),
  age_band text check (age_band in ('KG','LOWER_PRIMARY','UPPER_PRIMARY','PREPARATORY','SECONDARY')),
  updated_at timestamptz not null default now(),
  primary key (grade_id, subject)
);
alter table grade_settings enable row level security;
drop policy if exists p_gs_read on grade_settings;
create policy p_gs_read on grade_settings for select using ((select my_role()) in ('admin','teacher'));
drop policy if exists p_gs_write on grade_settings;
create policy p_gs_write on grade_settings for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');
revoke all on grade_settings from anon;

-- ============================================================ the school map (one drawing for the whole school)
-- The administration (or IT) draws it in the teacher app; a connected teacher only looks at it. One row (id = 1). Staff read; only the administration writes.
create table if not exists school_map (
  id integer primary key default 1 check (id = 1),
  map jsonb not null check (pg_column_size(map) < 400000),
  updated_at timestamptz not null default now()
);
alter table school_map enable row level security;
drop policy if exists p_map_read on school_map;
create policy p_map_read on school_map for select using ((select my_role()) in ('admin','teacher'));
drop policy if exists p_map_write on school_map;
create policy p_map_write on school_map for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');
revoke all on school_map from anon;

-- ============================================================ a new password for someone who cannot get in (the administration for anyone, IT for anyone but an administrator)
-- The server makes a one-time password and shows it to the person who asked; the account's sessions end. Never one's own account (that is done in the account's own settings).
-- Every use is a line in the log and counts in the other administrators' «new changes» number, because whoever knows the password can sign in as that person.
create extension if not exists pgcrypto;
create or replace function admin_reset_password(p_user uuid) returns text language plpgsql security definer set search_path = public, extensions as
$$
declare pw text; target text;
begin
  if my_role() is distinct from 'admin' then raise exception 'only the administration can do this' using errcode = '42501'; end if;
  if p_user = auth.uid() then raise exception 'you cannot reset your own password here' using errcode = '42501'; end if;
  select role into target from profiles where id = p_user;
  if target is null then raise exception 'this account is not on the school server' using errcode = 'P0002'; end if;
  if is_admin_person(p_user) and my_real_role() <> 'admin' then raise exception 'IT cannot reset an administrator''s password' using errcode = '42501'; end if;
  pw := substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);
  update auth.users set encrypted_password = crypt(pw, gen_salt('bf', 10)) where id = p_user;
  delete from auth.sessions where user_id = p_user;
  perform audit_event('reset_password', 'profiles', p_user::text, '{}'::jsonb);
  return pw;
end $$;
revoke all on function admin_reset_password(uuid) from public, anon;
grant execute on function admin_reset_password(uuid) to authenticated;

-- ============================================================ the log lines the administration is told about
-- the log lines the administration is told about: who linked or unlinked a family, gave a role, took or gave back an account, reset a password, printed codes
create table if not exists audit_seen (user_id uuid primary key references auth.users on delete cascade, seen_id bigint not null default 0);
alter table audit_seen enable row level security;
revoke all on audit_seen from public, anon, authenticated;
create or replace function audit_unseen() returns integer language plpgsql stable security definer set search_path = public as
$$ begin
  if my_role() is distinct from 'admin' then return 0; end if;
  return (select count(*)::int from audit_log l
          where l.id > coalesce((select seen_id from audit_seen where user_id = auth.uid()), 0) and l.actor is distinct from auth.uid()
            and (l.action in ('reset_password', 'disable_account', 'enable_account', 'issue_codes', 'reissue_code') or l.target in ('parent_students', 'student_accounts', 'user_roles')));
end $$;
create or replace function audit_mark_seen() returns void language plpgsql security definer set search_path = public as
$$ begin
  if my_role() is distinct from 'admin' then return; end if;
  insert into audit_seen (user_id, seen_id) select auth.uid(), coalesce(max(id), 0) from audit_log
    on conflict (user_id) do update set seen_id = excluded.seen_id;
end $$;
-- the teacher app writes one line when it prints or reissues activation codes (the codes themselves are many rows and are not each a line)
create or replace function note_audit(p_action text, p_target text, p_key text, p_detail jsonb) returns void language plpgsql security definer set search_path = public as
$$ begin
  if my_role() is distinct from 'admin' then raise exception 'only the administration can do this' using errcode = '42501'; end if;
  if p_action not in ('issue_codes', 'reissue_code') then raise exception 'unknown action' using errcode = '22023'; end if;
  perform audit_event(p_action, left(coalesce(p_target, ''), 60), left(coalesce(p_key, ''), 60), coalesce(p_detail, '{}'::jsonb));
end $$;
revoke all on function audit_unseen(), audit_mark_seen(), note_audit(text, text, text, jsonb) from public, anon;
grant execute on function audit_unseen(), audit_mark_seen(), note_audit(text, text, text, jsonb) to authenticated;

-- one trigger function for every audited table; the arguments are the key columns (joined with /). An update writes only the columns that changed: {column: [before, after]}.
-- who may silence the per-row lines: only a function that can write this private table (nobody signed in can: no rights, row security on, no policy). A setting anyone could change would not be safe.
create table if not exists audit_quiet (txid bigint primary key);
alter table audit_quiet enable row level security;
revoke all on audit_quiet from public, anon, authenticated;
create or replace function audit_row() returns trigger language plpgsql security definer set search_path = public as
$$
declare r jsonb; o jsonb; c text; k text := ''; d jsonb;
begin
  if my_role() is distinct from 'admin' then return null; end if;
  if exists (select 1 from audit_quiet where txid = txid_current()) then return null; end if;       -- a bulk step (the end of the year) writes ONE line of its own instead of one per student
  r := case when tg_op = 'DELETE' then to_jsonb(old) else to_jsonb(new) end;
  o := case when tg_op = 'UPDATE' then to_jsonb(old) else null end;
  foreach c in array tg_argv loop k := k || case when k = '' then '' else '/' end || coalesce(r ->> c, ''); end loop;
  if tg_op = 'UPDATE' then
    select coalesce(jsonb_object_agg(e.key, jsonb_build_array(o -> e.key, e.value)), '{}'::jsonb) into d from jsonb_each(r) e
      where (o -> e.key) is distinct from e.value and e.key not in ('updated_at', 'calendar');
    if d = '{}'::jsonb then return null; end if;
  else
    d := r - 'updated_at' - 'calendar';
  end if;
  perform audit_event(lower(tg_op), tg_table_name, k, d);
  return null;
end $$;
revoke all on function audit_row() from public, anon, authenticated;

do $$
declare t record; args text;
begin
  for t in select * from (values ('user_roles', 'user_id,role'), ('classes', 'id'), ('subjects', 'id'), ('staff', 'id'), ('school_years', 'label'), ('students', 'code'),
                                 ('class_timetable', 'class_id,day,period'), ('announcements', 'id'), ('school_settings', 'key'), ('teacher_classes', 'teacher_id,class_id,subject'), ('grade_settings', 'grade_id,subject'), ('school_map', 'id'), ('parent_students', 'parent_id,student_code'), ('student_accounts', 'user_id,student_code')) v(tbl, keys)
  loop
    args := array_to_string(array(select quote_literal(x) from unnest(string_to_array(t.keys, ',')) x), ', ');
    execute format('drop trigger if exists t_audit_i on %I', t.tbl);
    execute format('drop trigger if exists t_audit_u on %I', t.tbl);
    execute format('drop trigger if exists t_audit_d on %I', t.tbl);
    execute format('create trigger t_audit_i after insert on %I for each row execute function audit_row(%s)', t.tbl, args);
    execute format('create trigger t_audit_u after update on %I for each row when (old.* is distinct from new.*) execute function audit_row(%s)', t.tbl, args);
    execute format('create trigger t_audit_d after delete on %I for each row execute function audit_row(%s)', t.tbl, args);
  end loop;
end $$;
-- a change of someone's main role (the new accounts of every family are not written: that would be noise)
drop trigger if exists t_audit_role on profiles;
create trigger t_audit_role after update of role on profiles for each row when (old.role is distinct from new.role) execute function audit_row('id');

-- who is the owner of a subject in a class, as a name shown to the families and on the certificate (the administration sets it; any teacher assigned to the class still writes the marks)
create table if not exists class_subjects (
  class_id text not null, subject text not null, owner_name text not null default '',
  primary key (class_id, subject)
);
alter table class_subjects enable row level security;
drop policy if exists p_class_subjects_read on class_subjects;
create policy p_class_subjects_read on class_subjects for select using ((select my_role()) in ('admin', 'teacher') or class_id in (select my_classes()));
drop policy if exists p_class_subjects_write on class_subjects;
create policy p_class_subjects_write on class_subjects for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');
drop trigger if exists t_audit_i on class_subjects; drop trigger if exists t_audit_u on class_subjects; drop trigger if exists t_audit_d on class_subjects;
create trigger t_audit_i after insert on class_subjects for each row execute function audit_row('class_id', 'subject');
create trigger t_audit_u after update on class_subjects for each row when (old.* is distinct from new.*) execute function audit_row('class_id', 'subject');
create trigger t_audit_d after delete on class_subjects for each row execute function audit_row('class_id', 'subject');

-- how many students each class has (for the administration panel): counted by the server, so the panel does not read every student
create or replace view class_student_counts with (security_invoker = true) as
  select class_id, count(*)::int as students from students where archived_at is null group by class_id;
revoke all on class_student_counts from public, anon, authenticated;
grant select on class_student_counts to authenticated;

notify pgrst, 'reload schema';

-- ============================================================ the end of the school year on the server
-- THE END OF THE SCHOOL YEAR ON THE SERVER, in one step that happens completely or not at all (a plain function is one transaction).
-- Only the administration. It moves EVERY student up one grade (kg1 -> kg2 -> g1 ... g12), keeping the class letter and the code, so the families stay linked;
-- the students you listed as leaving and the last grade are archived (kept, hidden, can be brought back); a student whose next class does not exist (or is archived) stays where he is and is reported;
-- this year's published files and week plans are cleared (their paths are handed back so the app can remove the stored files); the marks and results are archived (archive_school_year).
-- year_end_runs makes the same year impossible to run twice, from any computer.
create table if not exists year_end_runs (
  label text primary key, run_at timestamptz not null default now(), run_by uuid default auth.uid(),
  moved int not null default 0, graduated int not null default 0, left_school int not null default 0, stayed int not null default 0
);
alter table year_end_runs enable row level security;
drop policy if exists p_year_end_runs_read on year_end_runs;
create policy p_year_end_runs_read on year_end_runs for select using ((select my_role()) = 'admin');
revoke all on year_end_runs from public, anon, authenticated;
grant select on year_end_runs to authenticated;

create or replace function run_year_end(p_label text, p_leaving text[] default '{}') returns jsonb language plpgsql security definer set search_path = public as
$$
declare
  grades text[] := array['kg1','kg2','g1','g2','g3','g4','g5','g6','g7','g8','g9','g10','g11','g12'];
  r record; i int; nxt_class text;
  moved int := 0; grads int := 0; lft int := 0; stuck int := 0; stuck_classes text[] := '{}';
  pubs int; files jsonb; marks jsonb;
begin
  if my_role() is distinct from 'admin' then raise exception 'administration only'; end if;
  if btrim(coalesce(p_label, '')) = '' then raise exception 'the year needs a name'; end if;
  if exists (select 1 from year_end_runs where label = p_label) then raise exception 'the end of the year % was already done on the server', p_label; end if;
  insert into audit_quiet (txid) values (txid_current()) on conflict do nothing;
  for r in select code, class_id, grade_id from students where archived_at is null order by code loop
    if r.code = any(coalesce(p_leaving, '{}')) then
      update students set archived_at = now() where code = r.code; lft := lft + 1; continue;
    end if;
    i := array_position(grades, r.grade_id);
    if i is null then
      stuck := stuck + 1; stuck_classes := stuck_classes || r.class_id; continue;                            -- a grade this rule does not know: left alone
    end if;
    if i = array_length(grades, 1) then
      update students set archived_at = now() where code = r.code; grads := grads + 1; continue;
    end if;
    nxt_class := grades[i + 1] || '-' || regexp_replace(r.class_id, '^.*-', '');                            -- the letter stays
    if exists (select 1 from classes where id = nxt_class and archived_at is null) then
      update students set class_id = nxt_class, grade_id = grades[i + 1] where code = r.code; moved := moved + 1;
    else
      stuck := stuck + 1; stuck_classes := stuck_classes || r.class_id;
    end if;
  end loop;
  select coalesce(jsonb_agg(distinct file_path), '[]'::jsonb), count(*) into files, pubs from publications;
  files := coalesce((select jsonb_agg(f) from jsonb_array_elements(files) f where f <> '""'::jsonb and f <> 'null'::jsonb), '[]'::jsonb);
  delete from publications where true;
  delete from week_plans where true;
  marks := archive_school_year(p_label);
  insert into year_end_runs (label, moved, graduated, left_school, stayed) values (p_label, moved, grads, lft, stuck);
  delete from audit_quiet where txid = txid_current();
  perform audit_event('year_end', 'school_years', p_label, jsonb_build_object('moved', moved, 'graduated', grads, 'left_school', lft, 'stayed', stuck, 'publications', pubs));
  return jsonb_build_object('moved', moved, 'graduated', grads, 'left_school', lft, 'stayed', stuck,
    'stayed_classes', (select coalesce(jsonb_agg(distinct x), '[]'::jsonb) from unnest(stuck_classes) x), 'publications', pubs, 'paths', files, 'marks', marks);
end $$;
revoke all on function run_year_end(text, text[]) from public, anon;
grant execute on function run_year_end(text, text[]) to authenticated;

-- ============================================================ what the administration changed (for the teachers' "update now" notice)
-- One line each time the administration changes the timetable, the calendar, the student lists or closes a year. It holds no names or details, only WHAT kind of thing changed and WHEN,
-- so a connected teacher's app can say "the administration changed the timetable" and offer to take it. Only the triggers write here; staff read; families and anonymous nobody.
create table if not exists school_changes (
  id bigserial primary key,
  at timestamptz not null default now(),
  kind text not null check (kind in ('timetable','calendar','students','year_end','grades','school','cover')),
  txid bigint not null default txid_current()
);
create index if not exists i_school_changes_tx on school_changes (txid, kind);
alter table school_changes drop constraint if exists school_changes_kind_check;
alter table school_changes add constraint school_changes_kind_check check (kind in ('timetable','calendar','students','year_end','grades','school','cover'));
alter table school_changes enable row level security;
drop policy if exists p_school_changes_read on school_changes;
create policy p_school_changes_read on school_changes for select using ((select my_role()) in ('admin','teacher'));
revoke all on school_changes from public, anon, authenticated;
revoke all on sequence school_changes_id_seq from public, anon, authenticated;
grant select on school_changes to authenticated;
create or replace function note_school_change() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  -- fires for each row that REALLY changed (a refused or empty write leaves no notice); one line per kind per transaction, so 300 students changed at once is one notice, not 300
  insert into school_changes (kind) select tg_argv[0] where not exists (select 1 from school_changes where kind = tg_argv[0] and txid = txid_current());
  return null;
end $$;
revoke all on function note_school_change() from public, anon, authenticated;
drop trigger if exists tg_note_timetable on class_timetable;
create trigger tg_note_timetable after insert or update or delete on class_timetable for each row execute function note_school_change('timetable');
drop trigger if exists tg_note_calendar on school_years;
create trigger tg_note_calendar after insert or update or delete on school_years for each row execute function note_school_change('calendar');
drop trigger if exists tg_note_students on students;
create trigger tg_note_students after insert or update or delete on students for each row execute function note_school_change('students');
drop trigger if exists tg_note_grades on grade_settings;
create trigger tg_note_grades after insert or update or delete on grade_settings for each row execute function note_school_change('grades');
-- the school's name and working days are two rows of school_settings (the other rows there, like the grade scale, are not a notice)
create or replace function note_school_basics() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  if (case when tg_op = 'DELETE' then old.key else new.key end) in ('school_name', 'working_days') then
    insert into school_changes (kind) select 'school' where not exists (select 1 from school_changes where kind = 'school' and txid = txid_current());
  elsif (case when tg_op = 'DELETE' then old.key else new.key end) = 'grade_setup' then          -- the school's marks (parts, term and final maximum) travel with the grade settings
    insert into school_changes (kind) select 'grades' where not exists (select 1 from school_changes where kind = 'grades' and txid = txid_current());
  end if;
  return null;
end $$;
revoke all on function note_school_basics() from public, anon, authenticated;
drop trigger if exists tg_note_school on school_settings;
create trigger tg_note_school after insert or update or delete on school_settings for each row execute function note_school_basics();
-- ============================================================ cover for an absent teacher
-- The administration says: on this day, in this class, in this period, THIS teacher takes the lesson. One row per class, day and period.
-- The substitute reads his own rows (they appear on his Today and he gets a notice); the families read none of it (they see the normal lesson, with no sign of the absence or the cover); only the administration writes.
create table if not exists substitutions (
  day date not null, class_id text not null check (length(class_id) between 1 and 40), period text not null check (length(period) between 1 and 12),
  subject text not null default '' check (length(subject) <= 60),
  absent_name text not null default '' check (length(absent_name) <= 80),
  sub_id uuid not null references auth.users on delete cascade,
  sub_name text not null default '' check (length(sub_name) <= 80),
  at timestamptz not null default now(),
  primary key (day, class_id, period)
);
create index if not exists i_subst_sub on substitutions (sub_id, day);
alter table substitutions enable row level security;
drop policy if exists p_subst_read on substitutions;
create policy p_subst_read on substitutions for select using ((select my_role()) = 'admin' or (sub_id = (select auth.uid()) and account_active()));      -- the families read nothing of it: a cover lesson looks like any other lesson to them
drop policy if exists p_subst_write on substitutions;
create policy p_subst_write on substitutions for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin' and sub_id in (select id from profiles where disabled_at is null and role in ('teacher','admin')));
revoke all on substitutions from public, anon, authenticated;
grant select, insert, update, delete on substitutions to authenticated;
drop trigger if exists tg_note_cover on substitutions;
create trigger tg_note_cover after insert or update or delete on substitutions for each row execute function note_school_change('cover');

drop trigger if exists tg_note_year_end on year_end_runs;
create trigger tg_note_year_end after insert on year_end_runs for each row execute function note_school_change('year_end');

-- ============================================================ one-day changes to a lesson
-- A teacher who cancels, moves or covers a lesson for TODAY tells the school server, so the families of that class see it on the timetable.
-- Per row: in class `class_id`, on `day`, the lesson of `period` is  cancelled  /  moved (a lesson now sits in this period; `from_period` says where it came from)  /  cover (a colleague's lesson taken over).
-- A teacher writes and removes only his own rows, for yesterday, today and tomorrow (clock differences), and cancels or moves only the classes he teaches. Families read their own class (cancelled and moved only, never a cover).
create table if not exists lesson_changes (
  teacher_id uuid not null default auth.uid() references auth.users on delete cascade,
  day date not null, class_id text not null check (length(class_id) between 1 and 40), period text not null check (length(period) between 1 and 12),
  kind text not null check (kind in ('cancelled','moved','cover')),
  from_period text not null default '' check (length(from_period) <= 12),
  subject text not null default '' check (length(subject) <= 60),
  teacher_name text not null default '' check (length(teacher_name) <= 80),
  note text not null default '' check (length(note) <= 80),
  primary key (teacher_id, day, class_id, period, kind)
);
create index if not exists i_lc_class on lesson_changes (class_id, day);
alter table lesson_changes enable row level security;
drop policy if exists p_lc_read on lesson_changes;
create policy p_lc_read on lesson_changes for select using ((select my_role()) = 'admin' or teacher_id = (select auth.uid()) or (class_id in (select my_classes()) and kind <> 'cover'));      -- a family sees cancelled and moved lessons, never a cover
drop policy if exists p_lc_ins on lesson_changes;
create policy p_lc_ins on lesson_changes for insert with check (
  (select my_role()) in ('teacher','admin') and account_active() and teacher_id = (select auth.uid())
  and day between current_date - 1 and current_date + 1
  and class_id in (select id from classes)
  and (kind = 'cover' or (select my_role()) = 'admin' or class_id in (select my_taught_classes()) or class_id in (select my_timetable_classes())));
drop policy if exists p_lc_del on lesson_changes;
create policy p_lc_del on lesson_changes for delete using ((select my_role()) = 'admin' or teacher_id = (select auth.uid()));
revoke all on lesson_changes from public, anon, authenticated;
grant select, insert, delete on lesson_changes to authenticated;

-- ============================================================ «get my classes and students from the school»
-- A teacher who works with the school does not type classes or students: the app takes them from here. The classes are the ones the administration's class timetable gives the teacher
-- (by name), or that are already linked to him. Works before the first link exists (a new computer), and a teacher gets no other class. Archived students are not given.
create or replace function school_class_lists(p_classes text[]) returns table(code text, class_id text, display_name text, display_name_en text)
language sql stable security definer set search_path = public as
$$ select s.code, s.class_id, s.display_name, s.display_name_en from students s
   where s.archived_at is null and s.class_id = any (p_classes)
     and ((select my_real_role()) in ('admin','it')
          or ((select my_real_role()) = 'teacher' and (s.class_id in (select my_timetable_classes()) or s.class_id in (select my_taught_classes()))))
   order by s.class_id, s.display_name, s.code $$;
revoke all on function school_class_lists(text[]) from public, anon, authenticated;
grant execute on function school_class_lists(text[]) to authenticated;

-- ============================================================ the columns of the week follow-up
-- The administration decides which jobs the weekly follow-up tracks (attendance, lesson plan sent, quiz made ...). Every connected teacher gets exactly this list and cannot change it;
-- a teacher who works alone keeps his own list in the app. `key` is stable (teachers' marks and the administration's view are matched on it), the labels are what people read.
create table if not exists followup_columns (
  key text primary key check (key ~ '^[a-z0-9_]{1,40}$'),
  label_ar text not null default '', label_en text not null default '',
  position int not null default 0,
  created_at timestamptz not null default now()
);
alter table followup_columns enable row level security;
drop policy if exists p_fc_read on followup_columns;
create policy p_fc_read on followup_columns for select using ((select my_role()) in ('admin','teacher'));
drop policy if exists p_fc_write on followup_columns;
create policy p_fc_write on followup_columns for all using ((select my_role()) = 'admin') with check ((select my_role()) = 'admin');
revoke all on followup_columns from anon;
-- the standard eight, only the first time (a later deletion by the administration is not undone by running this file again)
insert into followup_columns (key, label_ar, label_en, position)
select * from (values
  ('attendance', 'حضور الأسبوع', 'Week attendance', 0),
  ('weekly_plan', 'الخطة الأسبوعية', 'Weekly plan', 1),
  ('presentation_made', 'البريزنتيشن: اتعملت', 'Presentation: made', 2),
  ('presentation_lms', 'البريزنتيشن: اترفعت على الـ LMS', 'Presentation: on the LMS', 3),
  ('lesson_plan_made', 'خطة الدرس: اتعملت', 'Lesson plan: made', 4),
  ('lesson_plan_sent', 'خطة الدرس: اتبعتت لمستر شريف', 'Lesson plan: sent to Mr Sherif', 5),
  ('quiz_made', 'الكويز: اتعمل', 'Quiz: made', 6),
  ('quiz_sent', 'الكويز: اتبعت لمستر شريف', 'Quiz: sent to Mr Sherif', 7)) v(key, label_ar, label_en, position)
where not exists (select 1 from followup_columns);
-- a server that already has the old standard list (the plan was last and called "Next week's weekly plan"): the same list in the new order and name, once.
-- If the administration changed that column or its place, nothing happens here.
do $$ begin
  if exists (select 1 from followup_columns where key = 'weekly_plan' and position = 7 and label_en = 'Next week''s weekly plan') then
    update followup_columns set position = position + 1 where position between 1 and 6 and key <> 'weekly_plan';
    update followup_columns set position = 1, label_ar = 'الخطة الأسبوعية', label_en = 'Weekly plan' where key = 'weekly_plan';
  end if;
end $$;

-- ============================================================ a backup that is complete
-- The administration's backup reads EVERY table of the school server through these two functions, not through the tables' own rules (those would hide rows from
-- an account, so a backup made that way could be silently incomplete). Only the administration account may call them; nobody else (not IT, not anon).
create or replace function admin_backup_counts() returns jsonb language plpgsql stable security definer set search_path = public as
$$
declare out jsonb := '{}'::jsonb; r record; n bigint;
begin
  if my_real_role() is distinct from 'admin' then raise exception 'only the administration can do this' using errcode = '42501'; end if;
  for r in select tablename from pg_tables where schemaname = 'public' order by tablename loop
    execute format('select count(*) from public.%I', r.tablename) into n;
    out := out || jsonb_build_object(r.tablename, n);
  end loop;
  return out;
end $$;
create or replace function admin_backup_page(p_table text, p_offset int, p_limit int) returns jsonb language plpgsql stable security definer set search_path = public as
$$
declare out jsonb;
begin
  if my_real_role() is distinct from 'admin' then raise exception 'only the administration can do this' using errcode = '42501'; end if;
  if not exists (select 1 from pg_tables where schemaname = 'public' and tablename = p_table) then raise exception 'no such table' using errcode = '22023'; end if;
  if p_limit is null or p_limit < 1 or p_limit > 2000 or p_offset is null or p_offset < 0 then raise exception 'bad page' using errcode = '22023'; end if;
  execute format('select coalesce(jsonb_agg(to_jsonb(t)), ''[]''::jsonb) from (select * from public.%I order by ctid offset %s limit %s) t', p_table, p_offset, p_limit) into out;
  return out;
end $$;
revoke all on function admin_backup_counts() from public, anon;
revoke all on function admin_backup_page(text, int, int) from public, anon;
grant execute on function admin_backup_counts() to authenticated;
grant execute on function admin_backup_page(text, int, int) to authenticated;

-- ============================================================ department heads
-- A head of department reads (never writes) the weekly follow-up of the teachers of his department. The administration says who heads which department
-- (staff.head_of, one of the departments written on the subjects); a teacher belongs to a department through the subject he teaches (subjects.department).
alter table staff add column if not exists head_of text not null default '';

-- the department this account heads (empty: none, or the account is disabled)
create or replace function my_head_of() returns text language sql stable security definer set search_path = public as
$$ select coalesce((select btrim(s.head_of) from staff s where s.user_id = auth.uid() and account_active() limit 1), '') $$;

-- may this account read what a teacher of this subject sends? (he heads the department the subject belongs to)
create or replace function head_sees_subject(p_subject text) returns boolean language sql stable security definer set search_path = public as
$$ select my_head_of() <> '' and exists (select 1 from subjects s
     where lower(btrim(s.name)) = lower(btrim(coalesce(p_subject, ''))) and btrim(s.department) <> '' and lower(btrim(s.department)) = lower(my_head_of())) $$;

revoke all on function my_head_of() from public, anon;
revoke all on function head_sees_subject(text) from public, anon;
grant execute on function my_head_of() to authenticated;
grant execute on function head_sees_subject(text) to authenticated;

-- may this account read what this teacher made? (the teacher teaches a subject of the department he heads)
create or replace function head_sees_teacher(p_teacher uuid) returns boolean language sql stable security definer set search_path = public as
$$ select my_head_of() <> '' and exists (select 1 from teacher_classes tc where tc.teacher_id = p_teacher and head_sees_subject(tc.subject)) $$;
revoke all on function head_sees_teacher(uuid) from public, anon;
grant execute on function head_sees_teacher(uuid) to authenticated;

-- the follow-up numbers (never the files): the administration, the teacher himself, and the head of the department of that subject
drop policy if exists p_ts_read on teacher_status;
create policy p_ts_read on teacher_status for select using (
  (select my_role()) = 'admin' or teacher_id = (select auth.uid()) or ((select my_role()) = 'teacher' and head_sees_subject(subject)));

-- phase 2, still read only: the same head also reads the term results of his department's subjects, the list of who teaches them, and the files (list only) of those teachers.
-- (These replace the policies written earlier in this file and add one more way to read; everything else is as before.)
drop policy if exists p_results_read on results;
create policy p_results_read on results for select using (
  (select my_role()) = 'admin'
  or ((select my_role()) = 'teacher' and (grade_row_mine(student_code, teacher_id) or head_sees_subject(subject)))
  or ((released_class is not null
       or exists (select 1 from students s join results_release r on r.class_id = s.class_id and r.trimester = results.trimester where s.code = results.student_code))
      and (student_code in (select parent_codes())
           or student_code in (select student_codes()))));
drop policy if exists p_tc_read on teacher_classes;
create policy p_tc_read on teacher_classes for select using (
  (select my_role()) = 'admin' or teacher_id = (select auth.uid()) or class_id in (select my_classes())
  or ((select my_role()) = 'teacher' and head_sees_subject(subject)));
drop policy if exists p_pub_read on publications;
create policy p_pub_read on publications for select using (
  (select my_role()) = 'admin' or ((select my_role()) = 'teacher' and (teacher_id = (select auth.uid()) or head_sees_teacher(teacher_id)))
  or (approved and class_id in (select my_classes()) and (visible_from is null or visible_from <= now()) and (visible_until is null or visible_until >= now())));

-- ============================================================ my week: a teacher's own lessons and cover, for the phone
-- The teacher's view in the phone app shows his own week without downloading the whole school's timetable: the lessons the class timetables give to HIS name (spaces and capitals do not
-- count, the same match as my_timetable_classes) and the cover lessons the administration gave him from today on. One answer; reading only. A family, a disabled account and a visitor get nothing.
create or replace function my_week() returns jsonb language sql stable security definer set search_path = public as
$$ with me as (select full_name, lower(regexp_replace(full_name, '\s', '', 'g')) as k from profiles where id = auth.uid() and disabled_at is null and role in ('teacher', 'admin'))
   select jsonb_build_object(
     'name', coalesce((select full_name from me), ''),
     'lessons', coalesce((select jsonb_agg(jsonb_build_object('day', t.day, 'period', t.period, 'class_id', t.class_id, 'subject', t.subject, 'start', t.start_time, 'end', t.end_time)
                                           order by t.day, t.period, t.class_id)
                          from class_timetable t, me
                          where me.k <> '' and t.subject <> ''
                            and me.k = any (select lower(regexp_replace(x, '\s', '', 'g')) from unnest(regexp_split_to_array(t.teacher, '\s*[,/&;+]\s*')) x)), '[]'::jsonb),
     'cover', coalesce((select jsonb_agg(jsonb_build_object('day', s.day, 'period', s.period, 'class_id', s.class_id, 'subject', s.subject, 'absent', s.absent_name) order by s.day, s.period)
                        from substitutions s, me where s.sub_id = auth.uid() and s.day >= current_date), '[]'::jsonb)) $$;
revoke all on function my_week() from public, anon;
grant execute on function my_week() to authenticated;

-- ============================================================ files a teacher adds from the phone
-- The teacher program looks inside a file before it uploads it (a Word file that is really a program, a picture that does not open). A phone sends the file straight to the server and cannot,
-- so the server now takes from a teacher only the kinds of files a family may open (the same list the program shares: Word, PowerPoint, Excel, PDF, text, csv, pictures) and, where the
-- server supports it, nothing over 15 MB. A page, a script or a program is refused whoever sends it. (The administration is not limited by the name.)
drop policy if exists p_files_teacher on storage.objects;
create policy p_files_teacher on storage.objects for all
  using (bucket_id = 'files' and (select my_role()) = 'teacher' and (owner = (select auth.uid()) or owner_id = (select auth.uid())::text))
  with check (bucket_id = 'files' and (select my_role()) = 'teacher' and name ~* '\.(docx|pptx|xlsx|pdf|doc|ppt|xls|txt|csv|png|jpe?g)$');
do $$ begin
  if exists (select 1 from information_schema.columns where table_schema = 'storage' and table_name = 'buckets' and column_name = 'file_size_limit') then
    update storage.buckets set file_size_limit = 15 * 1024 * 1024 where id = 'files';
  end if;
end $$;

-- ============================================================ announcements a teacher writes from the phone
-- Until now only the administration wrote announcements. A teacher may now write his own: for the families, or for everyone in the school. He sees, changes and deletes ONLY his own;
-- he cannot put one on the public website, cannot add a picture, and cannot write one for the staff only. The administration still does everything (and can delete any of them).
drop policy if exists p_ann_teacher on announcements;
create policy p_ann_teacher on announcements for all
  using ((select my_role()) = 'teacher' and created_by = (select auth.uid()))
  with check ((select my_role()) = 'teacher' and created_by = (select auth.uid())
    and audience in ('parents', 'all') and on_website is false and image_path = '' and image_path_en = ''
    and char_length(title) between 1 and 120 and char_length(body) <= 2000 and char_length(title_en) <= 120 and char_length(body_en) <= 2000
    and (ends_on is null or ends_on >= starts_on));

-- ============================================================ leave requests
-- A teacher asks the administration for leave (from the program or from the phone): the days and a short reason. He reads his own requests and takes back one that is still waiting.
-- The administration reads all of them and answers each: approved or rejected, with a short note the teacher reads. Nobody changes a row any other way: the answer goes through decide_leave().
-- The name is copied from the teacher's profile by the server (a teacher cannot write another name).
create table if not exists leave_requests (
  id uuid primary key default gen_random_uuid(),
  teacher_id uuid not null default auth.uid() references auth.users on delete cascade,
  teacher_name text not null default '' check (length(teacher_name) <= 80),
  from_day date not null, to_day date not null,
  reason text not null default '' check (length(reason) <= 300),
  status text not null default 'pending' check (status in ('pending', 'approved', 'rejected')),
  answer text not null default '' check (length(answer) <= 200),
  at timestamptz not null default now(),
  decided_at timestamptz,
  check (to_day >= from_day and to_day - from_day <= 60)
);
create index if not exists i_leave_teacher on leave_requests (teacher_id, from_day desc);
create index if not exists i_leave_status on leave_requests (status, at);
create or replace function leave_set_name() returns trigger language plpgsql security definer set search_path = public as
$$ begin new.teacher_name := left(coalesce((select full_name from profiles where id = new.teacher_id), ''), 80); return new; end $$;
revoke all on function leave_set_name() from public, anon, authenticated;
drop trigger if exists tg_leave_name on leave_requests;
create trigger tg_leave_name before insert on leave_requests for each row execute function leave_set_name();
alter table leave_requests enable row level security;
drop policy if exists p_leave_read on leave_requests;
create policy p_leave_read on leave_requests for select using ((select my_role()) = 'admin' or (teacher_id = (select auth.uid()) and account_active()));
drop policy if exists p_leave_ins on leave_requests;
create policy p_leave_ins on leave_requests for insert with check (
  (select my_role()) = 'teacher' and teacher_id = (select auth.uid()) and account_active()
  and status = 'pending' and answer = '' and decided_at is null and from_day >= current_date - 1);
drop policy if exists p_leave_del on leave_requests;
create policy p_leave_del on leave_requests for delete using ((select my_role()) = 'admin' or (teacher_id = (select auth.uid()) and status = 'pending' and account_active()));
revoke all on leave_requests from public, anon, authenticated;
grant select, insert, delete on leave_requests to authenticated;
create or replace function decide_leave(p_id uuid, p_status text, p_answer text) returns void language plpgsql security definer set search_path = public as
$$ begin
  if (select my_role()) is distinct from 'admin' or not account_active() then raise exception 'only the administration can do this' using errcode = '42501'; end if;
  if p_status not in ('approved', 'rejected') or char_length(coalesce(p_answer, '')) > 200 then raise exception 'bad answer' using errcode = '22023'; end if;
  update leave_requests set status = p_status, answer = coalesce(p_answer, ''), decided_at = now() where id = p_id;
  if not found then raise exception 'no such request' using errcode = 'P0002'; end if;
end $$;
revoke all on function decide_leave(uuid, text, text) from public, anon;
grant execute on function decide_leave(uuid, text, text) to authenticated;

-- ============================================================ applications (school website)
-- A family asks for a place for a child, or a teacher asks for a job, from the public school page: nobody is signed in. The visitor can only ADD a row (the columns below, nothing else); he can read nothing.
-- The administration reads all of them, marks one done, and deletes one it no longer needs. The server refuses a flood (60 new rows in an hour), so a bot cannot fill the table.
create table if not exists applications (
  id uuid primary key default gen_random_uuid(),
  kind text not null check (kind in ('student', 'teacher')),
  name text not null check (char_length(name) between 2 and 80),
  guardian text not null default '' check (char_length(guardian) <= 80),
  phone text not null check (char_length(phone) between 6 and 30),
  email text not null default '' check (char_length(email) <= 100),
  want text not null default '' check (char_length(want) <= 80),
  notes text not null default '' check (char_length(notes) <= 600),
  status text not null default 'new' check (status in ('new', 'done')),
  at timestamptz not null default now()
);
create index if not exists i_apply_status on applications (status, at desc);
create or replace function apply_not_a_flood() returns trigger language plpgsql security definer set search_path = public as
$$ begin
  if (select count(*) from applications where at > now() - interval '1 hour') >= 60 then raise exception 'too many applications, try again later' using errcode = '54000'; end if;
  return new;
end $$;
revoke all on function apply_not_a_flood() from public, anon, authenticated;
drop trigger if exists tg_apply_flood on applications;
create trigger tg_apply_flood before insert on applications for each row execute function apply_not_a_flood();
alter table applications enable row level security;
drop policy if exists p_apply_ins on applications;
create policy p_apply_ins on applications for insert to anon, authenticated with check (true);
drop policy if exists p_apply_read on applications;
create policy p_apply_read on applications for select to authenticated using ((select my_role()) = 'admin' and account_active());
drop policy if exists p_apply_del on applications;
create policy p_apply_del on applications for delete to authenticated using ((select my_role()) = 'admin' and account_active());
revoke all on applications from public, anon, authenticated;
grant insert (kind, name, guardian, phone, email, want, notes) on applications to anon, authenticated;
grant select, delete on applications to authenticated;
create or replace function set_application(p_id uuid, p_status text) returns void language plpgsql security definer set search_path = public as
$$ begin
  if (select my_role()) is distinct from 'admin' or not account_active() then raise exception 'only the administration can do this' using errcode = '42501'; end if;
  if p_status not in ('new', 'done') then raise exception 'bad status' using errcode = '22023'; end if;
  update applications set status = p_status where id = p_id;
  if not found then raise exception 'no such application' using errcode = 'P0002'; end if;
end $$;
revoke all on function set_application(uuid, text) from public, anon;
grant execute on function set_application(uuid, text) to authenticated;

-- ============================================================ a picture or a PDF in a message
-- A message may carry one picture (png, jpg) or one PDF, up to 5 MB, in the private bucket «chat». The file's name is <thread id>/<new id>.<png|jpg|jpeg|pdf>: only somebody who may WRITE in that
-- conversation can add it, and only somebody who may READ the message (so not a family after the administration hid it) can open it. Nobody changes or replaces a file; the one who added
-- it may remove it while no message uses it yet (a send that failed). The message keeps its 1000-character text, which may now be empty when there is a file.
alter table messages add column if not exists attachment_path text not null default '';
alter table messages add column if not exists attachment_name text not null default '';
alter table messages drop constraint if exists messages_body_check;
alter table messages add constraint messages_body_check check (char_length(btrim(body)) between 1 and 1000 or (attachment_path <> '' and char_length(body) <= 1000));
alter table messages drop constraint if exists messages_attachment_ok;
alter table messages add constraint messages_attachment_ok check (attachment_path = '' or (
  attachment_path ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(png|jpg|jpeg|pdf)$'
  and split_part(attachment_path, '/', 1) = thread_id::text and char_length(btrim(attachment_name)) between 1 and 100));
insert into storage.buckets (id, name, public) values ('chat', 'chat', false) on conflict do nothing;
do $$ begin
  if exists (select 1 from information_schema.columns where table_schema = 'storage' and table_name = 'buckets' and column_name = 'file_size_limit') then
    update storage.buckets set file_size_limit = 5 * 1024 * 1024 where id = 'chat';
  end if;
  if exists (select 1 from information_schema.columns where table_schema = 'storage' and table_name = 'buckets' and column_name = 'allowed_mime_types') then
    update storage.buckets set allowed_mime_types = array['image/png', 'image/jpeg', 'application/pdf'] where id = 'chat';
  end if;
end $$;
create or replace function chat_file_used(p_name text) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from messages m where m.attachment_path = p_name) $$;
revoke all on function chat_file_used(text) from public, anon;
grant execute on function chat_file_used(text) to authenticated;
drop policy if exists p_chat_add on storage.objects;
create policy p_chat_add on storage.objects for insert to authenticated with check (bucket_id = 'chat' and case
  when name ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(png|jpg|jpeg|pdf)$'
  then thread_writable(split_part(name, '/', 1)::uuid) else false end);
drop policy if exists p_chat_read on storage.objects;
create policy p_chat_read on storage.objects for select to authenticated using (bucket_id = 'chat' and (
  name in (select attachment_path from messages)                                                                                  -- the messages the caller may read (p_msg_read)
  or ((owner = (select auth.uid()) or owner_id = (select auth.uid())::text) and not chat_file_used(name))));                       -- or a file he added that no message uses yet (he must see it to remove it)
drop policy if exists p_chat_del on storage.objects;
create policy p_chat_del on storage.objects for delete to authenticated using (bucket_id = 'chat' and (owner = (select auth.uid()) or owner_id = (select auth.uid())::text) and not chat_file_used(name));

-- ============================================================ «online now» in a conversation
-- Each person chooses for himself whether he shows when he is online (off until he turns it on). Someone who shows it sees the other side's too; someone who hides it sees nobody's.
-- Only the other person in a conversation you are part of can learn it, and only as yes/no (never the time). The table itself has no policy: it is read and written only by the two functions.
create table if not exists presence (
  user_id uuid primary key references auth.users on delete cascade,
  last_seen timestamptz not null default now(),
  shown boolean not null default false
);
alter table presence enable row level security;
revoke all on presence from anon, authenticated;
create or replace function presence_ping(p_shown boolean default null) returns boolean language sql volatile security definer set search_path = public as
$$ insert into presence (user_id, last_seen, shown) values (auth.uid(), now(), coalesce(p_shown, false))
   on conflict (user_id) do update set last_seen = now(), shown = coalesce(p_shown, presence.shown)
   returning shown $$;
create or replace function other_side_online(p_thread uuid) returns boolean language sql stable security definer set search_path = public as
$$ select coalesce((select shown from presence where user_id = auth.uid()), false)
   and thread_writable(p_thread)
   and exists (select 1 from threads t join presence pr on pr.shown and pr.last_seen > now() - interval '150 seconds' and pr.user_id <> auth.uid()
     join profiles pf on pf.id = pr.user_id and pf.disabled_at is null
     where t.id = p_thread and exists (select 1 from students s where s.code = t.student_code and s.archived_at is null) and (
       (t.teacher_id <> auth.uid() and pr.user_id = t.teacher_id)
       or (t.teacher_id = auth.uid() and ((t.kind = 'parent_teacher' and pr.user_id in (select parent_id from parent_students where student_code = t.student_code))
                                      or (t.kind = 'student_teacher' and pr.user_id in (select user_id from student_accounts where student_code = t.student_code)))))) $$;
revoke all on function presence_ping(boolean) from public, anon;
revoke all on function other_side_online(uuid) from public, anon;
grant execute on function presence_ping(boolean) to authenticated;
grant execute on function other_side_online(uuid) to authenticated;

-- ============================================================ the special-needs question on the student application
-- A student's application says whether the child has special needs and which kind of place the family asks for: '' (not asked: an application made before this, or a teacher's),
-- 'none', 'inclusion' (in the ordinary class) or 'special_class' (a class of its own).
alter table applications add column if not exists support text not null default '';
alter table applications drop constraint if exists applications_support_ok;
alter table applications add constraint applications_support_ok check (support in ('', 'none', 'inclusion', 'special_class'));
grant insert (support) on applications to anon, authenticated;
