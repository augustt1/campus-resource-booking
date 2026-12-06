-- ============================================================
-- Campus Resource Booking — database schema (Supabase / Postgres)
--
-- How to apply: Supabase dashboard -> SQL Editor -> paste -> Run.
-- Safe to run more than once: every statement is "if not exists"
-- or "on conflict do nothing".
--
-- Sign-in is handled by Supabase Auth (the built-in auth.users
-- table). Passwords are never stored in our own tables; `profiles`
-- holds the university details for each signed-in person.
-- ============================================================

-- Needed for the "no double-booking" rule on bookings below.
create extension if not exists btree_gist;


-- ---------------- Lookup tables ----------------

create table if not exists departments (
    department_id  integer generated always as identity primary key,
    name           text not null unique
);

create table if not exists resource_types (
    type_id  integer generated always as identity primary key,
    name     text not null unique,
    icon     text not null default '📦'
);

create table if not exists booking_statuses (
    status_id  smallint primary key,
    code       text not null unique,     -- used in code: 'confirmed', 'cancelled', ...
    label      text not null             -- shown to people: 'Confirmed', 'No show', ...
);


-- ---------------- People ----------------

-- One row per account. user_id is the Supabase Auth user's id, so
-- deleting the account in Auth removes the profile with it.
create table if not exists profiles (
    user_id        uuid primary key references auth.users (id) on delete cascade,
    university_id  text not null unique,                 -- student or staff number
    first_name     text not null,
    last_name      text not null,
    role           text not null default 'student'
                   check (role in ('student', 'staff', 'admin')),
    department_id  integer references departments (department_id),
    course         text,                                 -- students only; null for staff
    created_at     timestamptz not null default now()
);
-- Senior staff look after their department's rooms and equipment: they
-- approve or decline requests for them and see who is waiting for them.
-- Only meaningful for staff; students and admins leave it false.
alter table profiles add column if not exists is_senior boolean not null default false;


-- ---------------- Resources ----------------

create table if not exists resources (
    resource_id    integer generated always as identity primary key,
    resource_name  text not null,
    type_id        integer not null references resource_types (type_id),
    department_id  integer references departments (department_id),   -- owning department
    building       text not null default '',
    room_code      text not null default '',
    capacity       integer not null default 1 check (capacity > 0),
    notes          text not null default '',
    is_active      boolean not null default true,
    floor          text not null default '',      -- e.g. 'Ground floor'
    features       text not null default ''       -- comma-separated: 'Projector, Hearing loop, ...'
);

-- For a database created before rooms had floors and features: add them.
alter table resources add column if not exists floor    text not null default '';
alter table resources add column if not exists features text not null default '';


-- ---------------- Bookings ----------------

create table if not exists bookings (
    booking_id    bigint generated always as identity primary key,
    -- "restrict": a resource with bookings cannot be deleted, so history
    -- (and the analytics built on it) is never wiped by accident.
    -- Retire a resource by setting is_active = false instead.
    resource_id   integer not null references resources (resource_id) on delete restrict,
    user_id       uuid not null references profiles (user_id) on delete cascade,
    booking_date  date not null,
    start_time    time not null,
    end_time      time not null,
    purpose       text not null default '',
    status_id     smallint not null default 1 references booking_statuses (status_id),
    created_at    timestamptz not null default now(),

    -- Check-in and check-out (campus clock time). When someone leaves
    -- early, end_time becomes the time they left and booked_end keeps
    -- what they originally booked, so the hours handed back can be reported.
    checked_in    time,
    checked_out   time,
    booked_end    time,
    booked_start  time,          -- original start, when someone checked in early to a free room
    attendees     integer check (attendees > 0),   -- class size, for teaching spaces

    constraint bookings_end_after_start check (end_time > start_time),

    -- No double-booking, enforced by the database itself: two CONFIRMED
    -- bookings (or blocks) for the same resource may not overlap in time. The app
    -- also checks first so it can show a friendly message; this is the
    -- safety net if two people submit at the same moment.
    constraint bookings_no_overlap exclude using gist (
        resource_id with =,
        tsrange(booking_date + start_time, booking_date + end_time) with &&
    ) where (status_id in (1, 7))
);

-- For a database created before check-in existed: add the columns.
alter table bookings add column if not exists checked_in  time;
alter table bookings add column if not exists checked_out time;
alter table bookings add column if not exists booked_end  time;
alter table bookings add column if not exists booked_start time;
alter table bookings add column if not exists attendees integer check (attendees > 0);
-- Why an admin declined a request (shown to the person who asked).
alter table bookings add column if not exists decision_note text;

-- For a database created before blocks existed: make the no-overlap
-- rule cover them too.
alter table bookings drop constraint if exists bookings_no_overlap;
alter table bookings add constraint bookings_no_overlap exclude using gist (
    resource_id with =,
    tsrange(booking_date + start_time, booking_date + end_time) with &&
) where (status_id in (1, 7));

-- For a database created before the admin role existed: allow it.
alter table profiles drop constraint if exists profiles_role_check;
alter table profiles add constraint profiles_role_check check (role in ('student', 'staff', 'admin'));

create index if not exists idx_bookings_resource_date on bookings (resource_id, booking_date);
create index if not exists idx_bookings_user          on bookings (user_id);
create index if not exists idx_bookings_date          on bookings (booking_date);


-- ---------------- Waitlist ----------------
-- A queue for a slot that is already taken. When the slot frees (a
-- cancellation, an early check-out, a removed block, a moved booking) the
-- first person waiting is offered it for a few minutes; if they do not
-- claim it, it goes to the next.
create table if not exists waitlist (
    wait_id        bigint generated always as identity primary key,
    resource_id    integer not null references resources (resource_id) on delete cascade,
    user_id        uuid not null references profiles (user_id) on delete cascade,
    booking_date   date not null,
    start_time     time not null,
    end_time       time not null,
    purpose        text not null default '',
    status         text not null default 'waiting'
                   check (status in ('waiting', 'offered', 'claimed', 'expired', 'left')),
    created_at     timestamptz not null default now(),
    offer_expires  timestamptz,
    constraint waitlist_end_after_start check (end_time > start_time)
);
-- Why an admin removed someone from a queue (shown to them).
alter table waitlist add column if not exists note text;
create index if not exists idx_waitlist_slot on waitlist (resource_id, booking_date, status);
create index if not exists idx_waitlist_user on waitlist (user_id, status);


-- ---------------- Activity log ----------------
-- Who did what and when: bookings made, changed, cancelled, approved or
-- declined, blocks, resource changes and sign-ins. Read by admins.
create table if not exists activity_log (
    log_id      bigint generated always as identity primary key,
    at          timestamptz not null default now(),
    actor_id    uuid references profiles (user_id) on delete set null,
    action      text not null,               -- e.g. 'booking.cancelled'
    details     text not null default '',
    booking_id  bigint,
    resource_id integer
);
create index if not exists idx_activity_at on activity_log (at desc);


-- ---------------- Privacy: lock the tables down ----------------
-- Row Level Security with no policies means nobody can read or write
-- these tables through Supabase's public API key. Only our Python
-- server, which connects with the database password, can reach them.

alter table departments      enable row level security;
alter table resource_types   enable row level security;
alter table booking_statuses enable row level security;
alter table profiles         enable row level security;
alter table resources        enable row level security;
alter table bookings         enable row level security;
alter table activity_log     enable row level security;
alter table waitlist         enable row level security;


-- ---------------- Fixed reference data ----------------

insert into booking_statuses (status_id, code, label) values
    (1, 'confirmed', 'Confirmed'),
    (2, 'completed', 'Completed'),
    (3, 'cancelled', 'Cancelled'),
    (4, 'no_show',   'No show'),
    -- A request that needs an admin's approval, because the person already holds
    -- another resource at that time or it belongs to another department.
    -- Only status 1 (confirmed) reserves a slot.
    (5, 'pending',   'Awaiting approval'),
    (6, 'declined',  'Declined'),
    -- An admin has taken the resource out of use (maintenance, an exam...).
    -- It reserves the slot like a booking but is not counted as demand.
    (7, 'blocked',   'Unavailable')
on conflict (status_id) do nothing;

-- The five kinds of resource named in the assessment scenario.
insert into resource_types (name, icon) values
    ('Study Room',               '📖'),
    ('Computer Lab',             '💻'),
    ('Specialist Equipment',     '🎥'),
    ('Academic Support Session', '🎓'),
    ('Group-Work Space',         '👥'),
    -- Teaching spaces, booked by staff for lectures and classes.
    ('Lecture Hall',             '🏛️'),
    ('Classroom',                '🏫')
on conflict (name) do nothing;

insert into departments (name) values
    ('Library and Learning Resources'),
    ('Engineering'),
    ('Computer Science'),
    ('Business School'),
    ('Media and Communication'),
    ('WMG'),
    -- Centrally timetabled rooms belong to no single department: open to all.
    ('Central Teaching Spaces')
on conflict (name) do nothing;


-- ============================================================
-- OPTIONAL — remove the table left over from the old project.
-- This permanently deletes its rows and cannot be undone.
-- Remove the two dashes below and run this line on its own.
-- ============================================================
-- drop table if exists "User Accounts";
