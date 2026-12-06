# db.py
# ------------------------------------------------------------
# Database layer: connection handling and every SQL query the
# app runs. No HTML, no routing — just Postgres (Supabase) access.
#
# The schema lives in db/schema.sql. Sign-in is handled by
# Supabase Auth (see auth.py); this file only reads and writes
# our own tables.
# ------------------------------------------------------------
import logging
import os
import threading
from datetime import date, datetime, timedelta

import psycopg2
from psycopg2 import errors
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

STATUSES = ("confirmed", "completed", "cancelled", "no_show", "pending", "declined", "blocked")
STATUS_LABELS = {"confirmed": "Confirmed", "completed": "Completed", "cancelled": "Cancelled",
                 "no_show": "No-show", "pending": "Awaiting approval", "declined": "Declined",
                 "blocked": "Unavailable"}
# Admins do not book. They block a resource instead: it is out of use for
# a reason (maintenance, an exam...) and nobody can book it then.
BLOCK_REASONS = ("Maintenance", "Cleaning", "IT or AV work", "Health and safety", "Exam", "Timetabled teaching",
                 "Staff training", "Open day", "University event", "Other")
# How many requests one person may have waiting for approval at once.
MAX_PENDING_REQUESTS = 3
# The campus is open all day, every day. Change these two numbers to
# bring back fixed opening hours (for example 8 and 20).
OPEN_HOUR, CLOSE_HOUR = 0, 24
PARALLEL_READS = 2


# ---------------- connection handling ----------------
# A small pool keeps a few connections open, so each page does not
# pay the cost of a fresh network handshake with Supabase.
_pool = None
_pool_lock = threading.Lock()
_POOL_MAX = 5
_POOL_KEEP = PARALLEL_READS   # one ready connection for each read a page runs at the same time
_MAX_ATTEMPTS = _POOL_MAX + 1


def _get_pool():
    global _pool
    with _pool_lock:
        if _pool is None:
            url = os.environ.get("DATABASE_URL")
            if not url:
                raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and fill it in.")
            try:
                _pool = ThreadedConnectionPool(
                    # Two are kept open and reused, because opening a connection to
                    # Supabase takes far longer than a query. Only two, because Supabase
                    # limits the total and every teammate's copy of the app holds its own.
                    _POOL_KEEP, _POOL_MAX, dsn=url, cursor_factory=RealDictCursor, connect_timeout=15,
                    keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3,
                )
            except psycopg2.Error:
                # Log that it failed, but never the connection string (it holds the password).
                logger.error("Could not connect to the database. Check DATABASE_URL in .env.")
                raise
        return _pool


def _run(sql, params=None, fetch=None):
    """Run one statement in its own transaction.

    fetch: "all" -> list of rows, "one" -> a single row or None,
           None  -> number of rows affected.
    Rows are dictionaries keyed by column name.
    If Supabase has closed an idle connection we throw it away and
    try again on another one. Every connection in the pool may have
    gone stale after a long idle spell, so we allow one try per
    pooled connection plus one for a brand new connection.
    """
    pool = _get_pool()
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        con = pool.getconn()
        try:
            with con:                       # commits, or rolls back on error
                with con.cursor() as cur:
                    cur.execute(sql, params or ())
                    if fetch == "all":
                        return cur.fetchall()
                    if fetch == "one":
                        return cur.fetchone()
                    return cur.rowcount
        except psycopg2.Error as exc:
            # A dropped connection does not always arrive as OperationalError
            # (it can be a plain DatabaseError), so also check con.closed.
            dropped = con.closed or isinstance(
                exc, (psycopg2.OperationalError, psycopg2.InterfaceError))
            if not dropped:
                raise                       # a real SQL error: rule broken, bad value...
            pool.putconn(con, close=True)
            con = None
            if attempt == _MAX_ATTEMPTS:
                raise
            logger.warning("Database connection was closed; reconnecting.")
        finally:
            if con is not None:
                pool.putconn(con)


def warm_up():
    """Open the pool's kept connections and check they still work, so the
    next sign-in or page does not wait for a handshake with Supabase.
    Called once at start-up and then every minute in the background:
    Supabase drops connections left idle, and reconnecting during a
    sign-in is what made it slow."""
    pool = _get_pool()
    held = [pool.getconn() for _ in range(_POOL_KEEP)]   # take them all, so each one is checked
    for i, con in enumerate(held):
        try:
            with con, con.cursor() as cur:
                cur.execute("SELECT 1")
        except psycopg2.Error:
            pool.putconn(con, close=True)        # it had gone stale: swap in a fresh one
            held[i] = pool.getconn()
    for con in held:
        pool.putconn(con)


# ---------------- lookups ----------------
def list_types():
    return _run("SELECT type_id, name, icon FROM resource_types ORDER BY name", fetch="all")


def type_names():
    return [t["name"] for t in list_types()]


def list_departments():
    return _run("SELECT department_id, name FROM departments ORDER BY name", fetch="all")


# ---------------- people ----------------
def get_profile(user_id):
    return _run(
        """SELECT p.user_id::text AS user_id, p.university_id, p.first_name, p.last_name,
                  p.role, p.course, p.is_senior, d.name AS department
           FROM profiles p LEFT JOIN departments d ON d.department_id = p.department_id
           WHERE p.user_id = %s""",
        (user_id,), fetch="one",
    )


# ---------------- resources ----------------
_RESOURCE_SELECT = """
    SELECT r.resource_id, r.resource_name, r.type_id, t.name AS resource_type, t.icon,
           r.department_id, d.name AS department,
           r.building, r.room_code, r.capacity, r.notes, r.is_active, r.floor, r.features
    FROM resources r JOIN resource_types t ON t.type_id = r.type_id
    LEFT JOIN departments d ON d.department_id = r.department_id
"""


def list_resources(active_only=False, rtype=""):
    q = _RESOURCE_SELECT + " WHERE TRUE"
    p = []
    if active_only:
        q += " AND r.is_active"
    if rtype:
        q += " AND t.name = %s"
        p.append(rtype)
    q += " ORDER BY r.resource_name"
    return _run(q, p, fetch="all")


def get_resource(rid):
    return _run(_RESOURCE_SELECT + " WHERE r.resource_id = %s", (rid,), fetch="one")


def create_resource(resource_name, resource_type, building, room_code, capacity, notes, is_active=True,
                    department_id=None, floor="", features=""):
    _run(
        """INSERT INTO resources (resource_name, type_id, building, room_code, capacity, notes, is_active,
                                  department_id, floor, features)
           VALUES (%s, (SELECT type_id FROM resource_types WHERE name = %s), %s, %s, %s, %s, %s, %s, %s, %s)""",
        (resource_name, resource_type, building, room_code, capacity, notes, bool(is_active),
         department_id, floor or "", features or ""),
    )


def update_resource(rid, resource_name, resource_type, building, room_code, capacity, notes, is_active=True,
                    department_id=None, floor=None, features=None):
    """Save a room's details. floor and features left as None keep their
    current values; department_id is always saved (None: no owner, open to all)."""
    _run(
        """UPDATE resources SET resource_name = %s,
                  type_id = (SELECT type_id FROM resource_types WHERE name = %s),
                  building = %s, room_code = %s, capacity = %s, notes = %s, is_active = %s,
                  department_id = %s, floor = COALESCE(%s, floor), features = COALESCE(%s, features)
           WHERE resource_id = %s""",
        (resource_name, resource_type, building, room_code, capacity, notes, bool(is_active),
         department_id, floor, features, rid),
    )


def set_resource_active(rid, active):
    _run("UPDATE resources SET is_active = %s WHERE resource_id = %s", (bool(active), rid))


def future_bookings_for(rid, now=None):
    """Bookings and requests for a room that have not finished yet: what
    closing the room would leave stranded."""
    now = now or datetime.now()
    return _run(
        _BOOKING_SELECT + """ WHERE b.resource_id = %s AND s.code IN ('confirmed', 'pending')
               AND (b.booking_date > %s OR (b.booking_date = %s AND (b.end_time > %s OR b.end_time = '00:00')))
             ORDER BY b.booking_date, b.start_time""",
        (rid, now.date(), now.date(), now.strftime("%H:%M")), fetch="all")


def delete_resource(rid):
    """Delete a resource. Returns False if it still has bookings: the
    database refuses, so booking history is never wiped by accident."""
    try:
        _run("DELETE FROM resources WHERE resource_id = %s", (rid,))
        return True
    except errors.ForeignKeyViolation:
        return False


# ---------------- bookings ----------------
# Dates and times are returned as text ('2026-11-25', '09:00') so the
# pages can show and compare them without further conversion.
_BOOKING_SELECT = """
    SELECT b.booking_id, b.resource_id, b.user_id::text AS user_id,
           b.booking_date::text AS booking_date,
           to_char(b.start_time, 'HH24:MI') AS start_time,
           to_char(b.end_time, 'HH24:MI') AS end_time,
           b.purpose, s.code AS status,
           to_char(b.checked_in, 'HH24:MI')  AS checked_in,
           to_char(b.checked_out, 'HH24:MI') AS checked_out,
           to_char(b.booked_end, 'HH24:MI')  AS booked_end,
           to_char(b.booked_start, 'HH24:MI') AS booked_start, b.attendees, p.role AS user_role,
           b.decision_note, b.created_at,
           r.resource_name, r.building, r.room_code, t.name AS resource_type, t.icon,
           p.first_name || ' ' || p.last_name AS user_name, p.university_id,
           rd.name AS resource_department, ud.name AS user_department
    FROM bookings b
    JOIN resources r        ON r.resource_id = b.resource_id
    JOIN resource_types t   ON t.type_id = r.type_id
    JOIN booking_statuses s ON s.status_id = b.status_id
    JOIN profiles p         ON p.user_id = b.user_id
    LEFT JOIN departments rd ON rd.department_id = r.department_id
    LEFT JOIN departments ud ON ud.department_id = p.department_id
"""


def list_bookings(upcoming=None, user_id=None, limit=None, search="", status="", on_date=None,
                  skip_blocked=False, offset=0):
    """upcoming=True: confirmed bookings and requests awaiting approval,
    from today on, soonest first. upcoming=False: everything else (history),
    newest first. user_id narrows it to one person; search matches the
    room, its code, or the person's name or university ID; status is one
    status code; on_date one day; skip_blocked leaves out admin blocks."""
    q = _BOOKING_SELECT + " WHERE TRUE"
    p = []
    if upcoming is True:
        q += " AND b.booking_date >= %s AND s.code IN ('confirmed', 'pending')"
        p.append(date.today())
    elif upcoming is False:
        q += " AND NOT (b.booking_date >= %s AND s.code IN ('confirmed', 'pending'))"
        p.append(date.today())
    if user_id:
        q += " AND b.user_id = %s"
        p.append(user_id)
    if search:
        q += """ AND (r.resource_name ILIKE %s OR r.room_code ILIKE %s
                      OR (p.first_name || ' ' || p.last_name) ILIKE %s OR p.university_id ILIKE %s)"""
        like = f"%{search}%"
        p += [like] * 4
    if status:
        q += " AND s.code = %s"
        p.append(status)
    if on_date:
        q += " AND b.booking_date = %s"
        p.append(on_date)
    if skip_blocked:
        # Admins never book rooms, so anything in an admin's name is a block,
        # including a block that was removed (it is kept as cancelled).
        q += " AND s.code <> 'blocked' AND COALESCE(p.role, '') <> 'admin'"
    order = "ASC" if upcoming else "DESC"
    q += f" ORDER BY b.booking_date {order}, b.start_time {order}"
    if limit is not None:
        q += " LIMIT %s OFFSET %s"
        p += [limit, offset]
    return _run(q, p, fetch="all")


def bookings_on(day):
    """Everything booked across campus on one day, in time order (not
    cancelled, declined or still only a request)."""
    return _run(
        _BOOKING_SELECT + """ WHERE b.booking_date = %s AND s.code IN ('confirmed', 'completed', 'no_show')
             ORDER BY b.start_time, r.resource_name""",
        (day,), fetch="all",
    )


def bookings_between(first, last):
    """Every booking, block and request from `first` to `last` (inclusive),
    in time order, for the week calendar. Who may see what is decided by
    the page, not here."""
    return _run(
        _BOOKING_SELECT + """ WHERE b.booking_date BETWEEN %s AND %s
               AND s.code IN ('confirmed', 'completed', 'no_show', 'blocked', 'pending')
             ORDER BY b.booking_date, b.start_time, r.resource_name""",
        (first, last), fetch="all",
    )


def get_booking(bid):
    return _run(_BOOKING_SELECT + " WHERE b.booking_id = %s", (bid,), fetch="one")


def bookings_by_ids(ids):
    """Several bookings at once (for lists built from the activity log)."""
    ids = [i for i in ids if i]
    if not ids:
        return []
    return _run(_BOOKING_SELECT + " WHERE b.booking_id = ANY(%s)", (list(ids),), fetch="all")


def has_clash(resource_id, booking_date, start_time, end_time, exclude_id=None):
    """True if a confirmed booking or a block for this resource overlaps the slot."""
    q = """SELECT COUNT(*) AS n FROM bookings
           WHERE resource_id = %s AND booking_date = %s AND status_id IN (1, 7)
             AND NOT (end_time <= %s OR start_time >= %s)"""
    p = [resource_id, booking_date, start_time, end_time]
    if exclude_id is not None:
        q += " AND booking_id <> %s"
        p.append(exclude_id)
    return _run(q, p, fetch="one")["n"] > 0


def booked_resource_ids(booking_date, start_time, end_time, exclude_id=None):
    """IDs of every resource with a confirmed booking overlapping the slot.

    Lets the booking form show which rooms are free at the chosen time,
    in one query rather than one has_clash() call per resource.
    exclude_id leaves out one booking (the one being edited)."""
    rows = _run(
        """SELECT DISTINCT resource_id FROM bookings
           WHERE booking_date = %s AND status_id IN (1, 7)
             AND NOT (end_time <= %s OR start_time >= %s)
             AND (%s::bigint IS NULL OR booking_id <> %s::bigint)""",
        (booking_date, start_time, end_time, exclude_id, exclude_id), fetch="all",
    )
    return {r["resource_id"] for r in rows}


def blocked_resources(booking_date, start_time, end_time):
    """Resources an admin has blocked during the slot, with the reason:
    {resource_id: "Maintenance: ..."}. The booking form shows these as
    "Unavailable" rather than "Booked", so nobody thinks a person took them."""
    rows = _run(
        """SELECT resource_id, purpose FROM bookings
           WHERE booking_date = %s AND status_id = 7
             AND NOT (end_time <= %s OR start_time >= %s)
           ORDER BY start_time""",
        (booking_date, start_time, end_time), fetch="all",
    )
    out = {}
    for r in rows:
        out.setdefault(r["resource_id"], r["purpose"] or "Unavailable")
    return out


def create_booking(resource_id, user_id, booking_date, start_time, end_time, purpose, status="confirmed",
                   attendees=None):
    """Create a booking. status="pending" makes it a request for an admin to
    approve instead; status="blocked" is an admin taking the resource out of
    use. Returns False if the database's no-overlap rule rejects it
    (someone took the slot a moment earlier)."""
    if status not in ("confirmed", "pending", "blocked"):
        raise ValueError(f"A new booking cannot start as {status!r}")
    try:
        _run(
            """INSERT INTO bookings (resource_id, user_id, booking_date, start_time, end_time,
                                     purpose, status_id, attendees)
               VALUES (%s, %s, %s, %s, %s, %s, (SELECT status_id FROM booking_statuses WHERE code = %s), %s)""",
            (resource_id, user_id, booking_date, start_time, end_time, purpose, status, attendees),
        )
        return True
    except errors.ExclusionViolation:
        return False


# ---------------- one person, several resources at once ----------------
# Anyone may hold several bookings, but not several at the SAME time
# without a member of staff agreeing: otherwise one person could take
# every room for an afternoon. An overlapping booking is saved as a
# "pending" request. A request does not reserve the slot.
def my_overlaps(user_id, booking_date, start_time, end_time):
    """This person's confirmed bookings and open requests that overlap the slot."""
    return _run(
        _BOOKING_SELECT + """ WHERE b.user_id = %s AND b.booking_date = %s
               AND s.code IN ('confirmed', 'pending')
               AND NOT (b.end_time <= %s OR b.start_time >= %s)
             ORDER BY b.start_time""",
        (user_id, booking_date, start_time, end_time), fetch="all",
    )


def count_mine_on(user_id, resource_id, booking_date, exclude_id=None):
    """How many bookings and requests this person already has for one
    resource on one day (not counting cancelled or declined ones), for
    the per-day limit. exclude_id leaves out the booking being edited."""
    return _run(
        """SELECT COUNT(*) AS n FROM bookings
           WHERE user_id = %s AND resource_id = %s AND booking_date = %s
             AND status_id IN (1, 2, 4, 5)
             AND (%s::bigint IS NULL OR booking_id <> %s::bigint)""",
        (user_id, resource_id, booking_date, exclude_id, exclude_id), fetch="one",
    )["n"]


def count_pending(user_id):
    """How many of this person's requests are still waiting, from today on."""
    return _run(
        """SELECT COUNT(*) AS n FROM bookings
           WHERE user_id = %s AND status_id = 5 AND booking_date >= %s""",
        (user_id, date.today()), fetch="one",
    )["n"]


def list_pending():
    """Every request waiting for approval, the slot starting soonest first."""
    return _run(
        _BOOKING_SELECT + """ WHERE s.code = 'pending' AND b.booking_date >= %s
             ORDER BY b.booking_date, b.start_time, b.created_at""",
        (date.today(),), fetch="all",
    )


def approve_booking(bid):
    """Turn a request into a confirmed booking. Returns False if the
    resource has been booked by someone else in the meantime."""
    try:
        return _run(
            "UPDATE bookings SET status_id = 1 WHERE booking_id = %s AND status_id = 5", (bid,)) == 1
    except errors.ExclusionViolation:
        return False


# ---------------- checking in and out ----------------
# People check in when they arrive and out when they leave. Leaving
# early ends the booking there and then, which frees the resource for
# whoever wants it next. The rules for WHEN this is allowed live in
# validation.py; these two functions only save the result.
def check_in(bid, clock, new_start=None):
    """Record the arrival time ('10:02'). new_start is given when they arrive
    early to a free room: the booking then starts from their arrival, so
    nobody else can book that gap, and the original start is kept in
    booked_start. False if it was not a confirmed booking still waiting to
    be checked into, or the early minutes have just been booked by someone."""
    try:
        if new_start:
            return _run(
                """UPDATE bookings SET checked_in = %s, booked_start = start_time, start_time = %s
                   WHERE booking_id = %s AND status_id = 1 AND checked_in IS NULL""",
                (clock, new_start, bid)) == 1
        return _run(
            """UPDATE bookings SET checked_in = %s
               WHERE booking_id = %s AND status_id = 1 AND checked_in IS NULL""",
            (clock, bid)) == 1
    except errors.ExclusionViolation:
        return False


def check_out(bid, clock, new_end=None):
    """Record the leaving time and mark the booking completed, which
    releases the resource. new_end is the earlier finish when they left
    before the booked end; the original end is kept in booked_end."""
    if new_end:
        return _run(
            """UPDATE bookings SET checked_out = %s, booked_end = end_time, end_time = %s, status_id = 2
               WHERE booking_id = %s AND status_id = 1 AND checked_in IS NOT NULL AND checked_out IS NULL""",
            (clock, new_end, bid)) == 1
    return _run(
        """UPDATE bookings SET checked_out = %s, status_id = 2
           WHERE booking_id = %s AND status_id = 1 AND checked_in IS NOT NULL AND checked_out IS NULL""",
        (clock, bid)) == 1


def list_blocks(since=None):
    """Every block from `since` (default today) on, soonest first."""
    return _run(
        _BOOKING_SELECT + """ WHERE s.code = 'blocked' AND b.booking_date >= %s
             ORDER BY b.booking_date, b.start_time""",
        (since or date.today(),), fetch="all",
    )


def bookings_in_the_way(resource_id, booking_date, start_time, end_time, exclude_id=None):
    """Bookings, requests and blocks that overlap a slot on one resource:
    what a new block would have to cancel (or, for a block, cannot override)."""
    return _run(
        _BOOKING_SELECT + """ WHERE b.resource_id = %s AND b.booking_date = %s
               AND s.code IN ('confirmed', 'pending', 'blocked')
               AND NOT (b.end_time <= %s OR b.start_time >= %s)
               AND (%s::bigint IS NULL OR b.booking_id <> %s::bigint)
             ORDER BY b.start_time""",
        (resource_id, booking_date, start_time, end_time, exclude_id, exclude_id), fetch="all")


def update_block(bid, booking_date, start_time, end_time, purpose):
    """Move or re-word a block. False if the new time overlaps something."""
    try:
        return _run(
            """UPDATE bookings SET booking_date = %s, start_time = %s, end_time = %s, purpose = %s
               WHERE booking_id = %s AND status_id = 7""",
            (booking_date, start_time, end_time, purpose, bid)) == 1
    except errors.ExclusionViolation:
        return False


def update_booking(bid, resource_id, booking_date, start_time, end_time, purpose, status="confirmed",
                   attendees=None):
    """Change a booking's resource, date, times and purpose. status becomes
    "pending" when the change now needs an admin's approval. Returns False
    if the database's no-overlap rule refuses the new slot. Check-in
    details are cleared, because it is now a different booking."""
    if status not in ("confirmed", "pending"):
        raise ValueError(f"An edited booking cannot become {status!r}")
    try:
        return _run(
            """UPDATE bookings SET resource_id = %s, booking_date = %s, start_time = %s, end_time = %s,
                      purpose = %s, status_id = (SELECT status_id FROM booking_statuses WHERE code = %s),
                      attendees = %s, checked_in = NULL, checked_out = NULL, booked_end = NULL
               WHERE booking_id = %s AND status_id IN (1, 5) AND checked_in IS NULL""",
            (resource_id, booking_date, start_time, end_time, purpose, status, attendees, bid)) == 1
    except errors.ExclusionViolation:
        return False


# ---------------- waitlist ----------------
# A queue for a slot that is already taken. Rows go waiting -> offered ->
# claimed, or waiting/offered -> expired or left. The rules for who may
# join, and the offering itself, live in main.py; these only store it.
MAX_WAITS = 3          # places one person may hold in waitlists at once

_WAIT_SELECT = """
    SELECT w.wait_id, w.resource_id, w.user_id::text AS user_id,
           w.booking_date::text AS booking_date,
           to_char(w.start_time, 'HH24:MI') AS start_time,
           to_char(w.end_time, 'HH24:MI') AS end_time,
           w.purpose, w.status, w.created_at,
           to_char(w.offer_expires AT TIME ZONE 'Europe/London', 'HH24:MI') AS offer_until,
           GREATEST(0, CEIL(EXTRACT(EPOCH FROM (w.offer_expires - now())) / 60))::int AS minutes_left,
           GREATEST(0, EXTRACT(EPOCH FROM (w.offer_expires - now())))::int AS seconds_left, w.note,
           r.resource_name, r.building, r.room_code, t.name AS resource_type,
           p.first_name || ' ' || p.last_name AS user_name,
           (SELECT COUNT(*) FROM waitlist o
             WHERE o.resource_id = w.resource_id AND o.booking_date = w.booking_date
               AND o.status IN ('waiting', 'offered') AND (o.created_at, o.wait_id) < (w.created_at, w.wait_id)
               AND NOT (o.end_time <= w.start_time OR o.start_time >= w.end_time)) + 1 AS position
    FROM waitlist w
    JOIN resources r ON r.resource_id = w.resource_id
    JOIN resource_types t ON t.type_id = r.type_id
    JOIN profiles p ON p.user_id = w.user_id
"""


def join_waitlist(resource_id, user_id, booking_date, start_time, end_time, purpose=""):
    """Add someone to the queue for a slot. Returns the new wait_id, or None
    if they are already waiting for an overlapping slot on that resource."""
    row = _run(
        """INSERT INTO waitlist (resource_id, user_id, booking_date, start_time, end_time, purpose)
           SELECT %s, %s, %s, %s, %s, %s
           WHERE NOT EXISTS (
               SELECT 1 FROM waitlist WHERE resource_id = %s AND user_id = %s AND booking_date = %s
                 AND status IN ('waiting', 'offered') AND NOT (end_time <= %s OR start_time >= %s))
           RETURNING wait_id""",
        (resource_id, user_id, booking_date, start_time, end_time, purpose,
         resource_id, user_id, booking_date, start_time, end_time), fetch="one")
    return row["wait_id"] if row else None


def get_wait(wait_id):
    return _run(_WAIT_SELECT + " WHERE w.wait_id = %s", (wait_id,), fetch="one")


def my_waitlist(user_id, active=True, limit=20):
    """This person's places: active ones (waiting or offered) or past ones."""
    statuses = ("waiting", "offered") if active else ("claimed", "expired", "left")
    return _run(_WAIT_SELECT + """ WHERE w.user_id = %s AND w.status = ANY(%s)
                ORDER BY w.booking_date, w.start_time LIMIT %s""",
                (user_id, list(statuses), limit), fetch="all")


def count_waits(user_id):
    return _run("""SELECT COUNT(*) AS n FROM waitlist
                   WHERE user_id = %s AND status IN ('waiting', 'offered') AND booking_date >= %s""",
                (user_id, date.today()), fetch="one")["n"]


def waiting_for(resource_id, booking_date):
    """Everyone still waiting for this resource on this day, first in first."""
    return _run(_WAIT_SELECT + """ WHERE w.resource_id = %s AND w.booking_date = %s AND w.status = 'waiting'
                ORDER BY w.created_at, w.wait_id""", (resource_id, booking_date), fetch="all")


def offer_overlaps(resource_id, booking_date, start_time, end_time):
    """True if someone already holds a live offer for an overlapping slot."""
    return _run("""SELECT COUNT(*) AS n FROM waitlist
                   WHERE resource_id = %s AND booking_date = %s AND status = 'offered'
                     AND offer_expires > now() AND NOT (end_time <= %s OR start_time >= %s)""",
                (resource_id, booking_date, start_time, end_time), fetch="one")["n"] > 0


def make_offer(wait_id, minutes):
    return _run("""UPDATE waitlist SET status = 'offered', offer_expires = now() + make_interval(mins => %s)
                   WHERE wait_id = %s AND status = 'waiting'""", (minutes, wait_id)) == 1


def set_wait_status(wait_id, status, only_if=("waiting", "offered"), note=None):
    if note is not None:
        return _run("UPDATE waitlist SET status = %s, note = %s WHERE wait_id = %s AND status = ANY(%s)",
                    (status, note, wait_id, list(only_if))) == 1
    return _run("UPDATE waitlist SET status = %s WHERE wait_id = %s AND status = ANY(%s)",
                (status, wait_id, list(only_if))) == 1


def waitlist_odds(resource_ids, days=30):
    """{resource_id: (places, claimed)} over the last `days` days: how often
    waiting for each room has paid off."""
    if not resource_ids:
        return {}
    rows = _run("""SELECT resource_id, COUNT(*) AS places, COUNT(*) FILTER (WHERE status = 'claimed') AS claimed
                   FROM waitlist WHERE resource_id = ANY(%s) AND created_at >= now() - make_interval(days => %s)
                     AND status IN ('claimed', 'expired', 'left')
                   GROUP BY resource_id""", (list(resource_ids), days), fetch="all")
    return {r["resource_id"]: (r["places"], r["claimed"]) for r in rows}


def expire_offers():
    """Close offers nobody claimed in time, and places for slots that have
    ended. Returns the (resource_id, booking_date) pairs whose offer lapsed,
    so the next person in that queue can be offered the slot."""
    lapsed = _run("""UPDATE waitlist SET status = 'expired'
                     WHERE status = 'offered' AND offer_expires <= now()
                     RETURNING resource_id, booking_date::text AS booking_date""", fetch="all")
    _run("""UPDATE waitlist SET status = 'expired'
            WHERE status IN ('waiting', 'offered')
              AND (booking_date < %s OR (booking_date = %s AND end_time <= %s))""",
         (date.today(), date.today(), datetime.now().strftime("%H:%M")))
    return {(r["resource_id"], r["booking_date"]) for r in lapsed}


def offers_for(user_id):
    """Live offers this person can claim right now."""
    return _run(_WAIT_SELECT + """ WHERE w.user_id = %s AND w.status = 'offered' AND w.offer_expires > now()
                ORDER BY w.offer_expires""", (user_id,), fetch="all")


_IN_DEPARTMENT = " AND r.department_id = (SELECT department_id FROM departments WHERE name = %s)"


def waitlist_demand(days=30, limit=10, department=None):
    """Which resources people queued for most: evidence of unmet demand.
    With a department, only that department's rooms (for its senior staff)."""
    return _run("""SELECT r.resource_name AS label, COUNT(*) AS value,
                          COUNT(*) FILTER (WHERE w.status = 'claimed') AS claimed
                   FROM waitlist w JOIN resources r ON r.resource_id = w.resource_id
                   WHERE w.created_at >= now() - make_interval(days => %s)""" + (_IN_DEPARTMENT if department else "") + """
                   GROUP BY r.resource_name ORDER BY value DESC, label LIMIT %s""",
                (days, department, limit) if department else (days, limit), fetch="all")


def all_waiting(department=None):
    """Every live place in every queue, for admins; with a department,
    only the queues for that department's rooms (for its senior staff)."""
    return _run(_WAIT_SELECT + " WHERE w.status IN ('waiting', 'offered')" + (_IN_DEPARTMENT if department else "")
                + " ORDER BY w.booking_date, w.start_time, w.created_at",
                (department,) if department else None, fetch="all")


# ---------------- activity log ----------------
# A record of who did what: bookings made, changed, cancelled, approved,
# blocks, resource changes and sign-ins. Admins read it on the Activity
# page, so every decision can be checked afterwards (fairness, and
# accountability for admin power).
ACTIVITY_KINDS = {
    "booking": "Bookings", "request": "Requests", "block": "Blocks",
    "resource": "Resources", "signin": "Sign-ins",
}


def log_activity(actor_id, action, details="", booking_id=None, resource_id=None):
    """Record one action, e.g. ("booking.cancelled", "Study Room A, Thu 3 Dec 09:00-11:00").
    Never lets a logging problem stop the action itself."""
    try:
        _run("""INSERT INTO activity_log (actor_id, action, details, booking_id, resource_id)
                VALUES (%s, %s, %s, %s, %s)""",
             (actor_id, action, details[:500], booking_id, resource_id))
    except psycopg2.Error:
        logger.warning("Could not write to the activity log (%s).", action)


SECURITY_ACTIONS = ("signin.failed", "signin.paused", "booking.checkin_failed", "booking.checkin_paused")
EXPORT_ACTIONS = ("report.exported", "account.exported")
KEEP_SIGNINS_DAYS = 90      # sign-in records are kept this long ...
KEEP_ACTIVITY_DAYS = 365    # ... and everything else this long


def list_activity(kind="", search="", limit=200, offset=0, actions=None, exclude_actions=None, actor_id=None,
                  frm=None, to=None):
    """Most recent first. kind: one of ACTIVITY_KINDS (the part before the dot);
    actions / exclude_actions: exact action names to keep or leave out;
    actor_id: one person; frm / to: dates (UK time); search: part of a name or detail."""
    q = """SELECT a.log_id, to_char(a.at AT TIME ZONE 'Europe/London', 'YYYY-MM-DD HH24:MI') AS at,
                  a.action, a.details, a.booking_id, a.actor_id::text AS actor_id,
                  COALESCE(p.first_name || ' ' || p.last_name, 'System') AS actor,
                  COALESCE(p.role, 'automatic') AS actor_role
           FROM activity_log a LEFT JOIN profiles p ON p.user_id = a.actor_id WHERE TRUE"""
    params = []
    if kind in ACTIVITY_KINDS:
        q += " AND split_part(a.action, '.', 1) = %s"
        params.append(kind)
    if actions:
        q += " AND a.action = ANY(%s)"
        params.append(list(actions))
    if exclude_actions:
        q += " AND NOT (a.action = ANY(%s))"
        params.append(list(exclude_actions))
    if actor_id:
        q += " AND a.actor_id::text = %s"
        params.append(actor_id)
    if frm:
        q += " AND (a.at AT TIME ZONE 'Europe/London')::date >= %s"
        params.append(frm)
    if to:
        q += " AND (a.at AT TIME ZONE 'Europe/London')::date <= %s"
        params.append(to)
    if search:
        q += " AND (a.details ILIKE %s OR (p.first_name || ' ' || p.last_name) ILIKE %s)"
        params += [f"%{search}%", f"%{search}%"]
    q += " ORDER BY a.at DESC, a.log_id DESC LIMIT %s OFFSET %s"
    params += [limit, offset]
    return _run(q, params, fetch="all")


def activity_today():
    """Today's headline numbers for the Activity log."""
    return _run(
        """SELECT COUNT(*) FILTER (WHERE action = 'booking.created') AS made,
                  COUNT(*) FILTER (WHERE action = 'booking.cancelled') AS cancelled,
                  COUNT(*) FILTER (WHERE action IN ('request.approved', 'request.declined')) AS decisions,
                  COUNT(*) FILTER (WHERE action = ANY(%s)) AS security
           FROM activity_log WHERE (at AT TIME ZONE 'Europe/London')::date = (now() AT TIME ZONE 'Europe/London')::date""",
        (list(SECURITY_ACTIONS),), fetch="one")


def purge_old_activity():
    """Delete what is past its keeping time: sign-ins after 90 days, the rest
    after a year. Returns how many rows went."""
    return _run(
        """DELETE FROM activity_log
           WHERE (split_part(action, '.', 1) = 'signin' AND at < now() - make_interval(days => %s))
              OR at < now() - make_interval(days => %s)""",
        (KEEP_SIGNINS_DAYS, KEEP_ACTIVITY_DAYS))


# ---------------- no-shows ----------------
# A confirmed booking nobody has checked into NO_SHOW_AFTER minutes after
# it started is released: it becomes a no-show, and if it is still running
# it now ends there and then, so the rest of the slot is free for others
# (and the waitlist). The original end is kept in booked_end.
NO_SHOW_AFTER = 15

_RELEASED = """RETURNING booking_id, resource_id, user_id::text AS user_id, booking_date::text AS booking_date,
                         (SELECT r.resource_name FROM resources r WHERE r.resource_id = bookings.resource_id)
                             AS resource_name,
                         to_char(start_time, 'HH24:MI') AS start_time,
                         to_char(COALESCE(booked_end, end_time), 'HH24:MI') AS booked_until,
                         to_char(end_time, 'HH24:MI') AS end_time"""


def release_no_shows(now=None, after=NO_SHOW_AFTER):
    """Release today's bookings that nobody checked into in time. Returns
    the released rows (to log them and offer the slots to the waitlist)."""
    now = now or datetime.now()
    clock = now.strftime("%H:%M")
    cutoff = (now - timedelta(minutes=after)).strftime("%H:%M")
    if now.hour * 60 + now.minute < after:
        return []                                   # nothing today can be 15 minutes late yet
    # Still running: end it now, so the rest of the slot is free.
    running = _run(
        """UPDATE bookings SET status_id = 4, booked_end = end_time, end_time = %s
           WHERE booking_date = %s AND status_id = 1 AND checked_in IS NULL
             AND start_time <= %s AND end_time > %s AND start_time < %s
           """ + _RELEASED,
        (clock, now.date(), cutoff, clock, clock), fetch="all")
    # Already over: just record that nobody came.
    over = _run(
        """UPDATE bookings SET status_id = 4
           WHERE booking_date = %s AND status_id = 1 AND checked_in IS NULL
             AND start_time <= %s AND end_time <= %s
           """ + _RELEASED,
        (now.date(), cutoff, clock), fetch="all")
    return running + over


def mark_no_show(bid, now=None):
    """An admin marks one booking as a no-show (it must have started and not
    been checked into). Frees the rest of the slot if it is still running.
    Returns the released row, or None."""
    now = now or datetime.now()
    clock = now.strftime("%H:%M")
    row = _run(
        """UPDATE bookings SET status_id = 4,
                  booked_end = CASE WHEN booking_date = %(today)s AND end_time > %(clock)s THEN end_time END,
                  end_time = CASE WHEN booking_date = %(today)s AND end_time > %(clock)s
                                  THEN %(clock)s::time ELSE end_time END
           WHERE booking_id = %(bid)s AND status_id = 1 AND checked_in IS NULL
             AND (booking_date < %(today)s OR (booking_date = %(today)s AND start_time < %(clock)s))
           """ + _RELEASED,
        {"today": now.date(), "clock": clock, "bid": bid}, fetch="one")
    return row


def set_booking_status(bid, status, note=None):
    """Change a booking's status. note: why a request was declined (kept
    with the booking, so the person who asked can read it)."""
    if status not in STATUSES:
        raise ValueError(f"Invalid booking status: {status!r}")
    if note is not None:
        _run("""UPDATE bookings SET status_id = (SELECT status_id FROM booking_statuses WHERE code = %s),
                    decision_note = %s WHERE booking_id = %s""", (status, note, bid))
        return
    _run(
        "UPDATE bookings SET status_id = (SELECT status_id FROM booking_statuses WHERE code = %s) WHERE booking_id = %s",
        (status, bid),
    )


EXPIRED_NOTE = "Not decided in time"


def expire_requests(now=None):
    """Close requests whose slot has already started without a decision:
    they are declined with a note, instead of waiting forever. Returns them."""
    now = now or datetime.now()
    return _run(
        """UPDATE bookings b SET status_id = 6, decision_note = %s
           FROM resources r, profiles p
           WHERE r.resource_id = b.resource_id AND p.user_id = b.user_id
             AND b.status_id = 5 AND (b.booking_date < %s OR (b.booking_date = %s AND b.start_time <= %s))
           RETURNING b.booking_id, b.resource_id, b.user_id::text AS user_id, r.resource_name,
                     b.booking_date::text AS booking_date, to_char(b.start_time, 'HH24:MI') AS start_time,
                     to_char(b.end_time, 'HH24:MI') AS end_time, p.first_name || ' ' || p.last_name AS user_name""",
        (EXPIRED_NOTE, now.date(), now.date(), now.strftime("%H:%M")), fetch="all")


def booking_records(user_ids):
    """How reliable each person has been: their bookings, no-shows and
    cancellations so far, in one query. {user_id: {...}}."""
    if not user_ids:
        return {}
    rows = _run(
        """SELECT b.user_id::text AS user_id,
                  COUNT(*) FILTER (WHERE s.code IN ('confirmed', 'completed', 'no_show')) AS bookings,
                  COUNT(*) FILTER (WHERE s.code = 'no_show') AS no_shows,
                  COUNT(*) FILTER (WHERE s.code = 'cancelled') AS cancelled
           FROM bookings b JOIN booking_statuses s ON s.status_id = b.status_id
           WHERE b.user_id::text = ANY(%s) AND b.booking_date <= %s
           GROUP BY b.user_id""",
        (list(user_ids), date.today()), fetch="all")
    return {r["user_id"]: r for r in rows}


def count_all_pending():
    """Requests waiting for an admin, for the menu badge."""
    return _run("SELECT COUNT(*) AS n FROM bookings WHERE status_id = 5 AND booking_date >= %s",
                (date.today(),), fetch="one")["n"]


def slots_on(d):
    """Every confirmed slot on one day, grouped by resource:
    {resource_id: [{"start_time", "end_time", "user_name"}, ...]}.
    One query for the whole Availability page, instead of one per resource."""
    rows = _run(
        """SELECT b.resource_id,
                  to_char(b.start_time, 'HH24:MI') AS start_time,
                  to_char(b.end_time, 'HH24:MI') AS end_time,
                  p.first_name || ' ' || p.last_name AS user_name,
                  b.status_id = 7 AS blocked, b.purpose, b.user_id
           FROM bookings b JOIN profiles p ON p.user_id = b.user_id
           WHERE b.booking_date = %s AND b.status_id IN (1, 7)
           ORDER BY b.start_time""",
        (d,), fetch="all",
    )
    by_resource = {}
    for r in rows:
        by_resource.setdefault(r["resource_id"], []).append(r)
    return by_resource


def slots_for(resource_id, d):
    return _run(
        """SELECT to_char(b.start_time, 'HH24:MI') AS start_time,
                  to_char(b.end_time, 'HH24:MI') AS end_time,
                  p.first_name || ' ' || p.last_name AS user_name,
                  b.status_id = 7 AS blocked, b.purpose
           FROM bookings b JOIN profiles p ON p.user_id = b.user_id
           WHERE b.resource_id = %s AND b.booking_date = %s AND b.status_id IN (1, 7)
           ORDER BY b.start_time""",
        (resource_id, d), fetch="all",
    )


def bookings_in_the_way_many(resource_ids, first, last, start_time, end_time):
    """Everything overlapping start-end on any of these resources, on any day
    from first to last: one query for a block over several rooms and days."""
    if not resource_ids:
        return []
    return _run(
        _BOOKING_SELECT + """ WHERE b.resource_id = ANY(%s) AND b.booking_date BETWEEN %s AND %s
               AND s.code IN ('confirmed', 'pending', 'blocked')
               AND NOT (b.end_time <= %s OR b.start_time >= %s)
             ORDER BY b.booking_date, b.start_time""",
        (list(resource_ids), first, last, start_time, end_time), fetch="all")
