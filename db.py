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
from datetime import date

import psycopg2
from psycopg2 import errors
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

STATUSES = ("confirmed", "completed", "cancelled", "no_show", "pending", "declined")
STATUS_LABELS = {"confirmed": "Confirmed", "completed": "Completed", "cancelled": "Cancelled",
                 "no_show": "No show", "pending": "Awaiting approval", "declined": "Declined"}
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
                  p.role, p.course, d.name AS department
           FROM profiles p LEFT JOIN departments d ON d.department_id = p.department_id
           WHERE p.user_id = %s""",
        (user_id,), fetch="one",
    )


# ---------------- resources ----------------
_RESOURCE_SELECT = """
    SELECT r.resource_id, r.resource_name, r.type_id, t.name AS resource_type, t.icon,
           r.department_id, r.building, r.room_code, r.capacity, r.notes, r.is_active
    FROM resources r JOIN resource_types t ON t.type_id = r.type_id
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


def create_resource(resource_name, resource_type, building, room_code, capacity, notes, is_active=True):
    _run(
        """INSERT INTO resources (resource_name, type_id, building, room_code, capacity, notes, is_active)
           VALUES (%s, (SELECT type_id FROM resource_types WHERE name = %s), %s, %s, %s, %s, %s)""",
        (resource_name, resource_type, building, room_code, capacity, notes, bool(is_active)),
    )


def update_resource(rid, resource_name, resource_type, building, room_code, capacity, notes, is_active=True):
    _run(
        """UPDATE resources SET resource_name = %s,
                  type_id = (SELECT type_id FROM resource_types WHERE name = %s),
                  building = %s, room_code = %s, capacity = %s, notes = %s, is_active = %s
           WHERE resource_id = %s""",
        (resource_name, resource_type, building, room_code, capacity, notes, bool(is_active), rid),
    )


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
           r.resource_name, r.building, r.room_code, t.name AS resource_type, t.icon,
           p.first_name || ' ' || p.last_name AS user_name, p.university_id
    FROM bookings b
    JOIN resources r        ON r.resource_id = b.resource_id
    JOIN resource_types t   ON t.type_id = r.type_id
    JOIN booking_statuses s ON s.status_id = b.status_id
    JOIN profiles p         ON p.user_id = b.user_id
"""


def list_bookings(upcoming=None, user_id=None, limit=None):
    """upcoming=True: confirmed bookings and requests awaiting approval,
    from today on. upcoming=False: everything else (history).
    user_id narrows it to one person."""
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
    q += " ORDER BY b.booking_date " + ("ASC" if upcoming else "DESC") + ", b.start_time ASC"
    if limit is not None:
        q += " LIMIT %s"
        p.append(limit)
    return _run(q, p, fetch="all")


def bookings_on(day):
    """Everything booked across campus on one day, in time order (not
    cancelled, declined or still only a request)."""
    return _run(
        _BOOKING_SELECT + """ WHERE b.booking_date = %s AND s.code IN ('confirmed', 'completed', 'no_show')
             ORDER BY b.start_time, r.resource_name""",
        (day,), fetch="all",
    )


def get_booking(bid):
    return _run(_BOOKING_SELECT + " WHERE b.booking_id = %s", (bid,), fetch="one")


def has_clash(resource_id, booking_date, start_time, end_time, exclude_id=None):
    """True if a confirmed booking for this resource overlaps the slot."""
    q = """SELECT COUNT(*) AS n FROM bookings
           WHERE resource_id = %s AND booking_date = %s AND status_id = 1
             AND NOT (end_time <= %s OR start_time >= %s)"""
    p = [resource_id, booking_date, start_time, end_time]
    if exclude_id is not None:
        q += " AND booking_id <> %s"
        p.append(exclude_id)
    return _run(q, p, fetch="one")["n"] > 0


def booked_resource_ids(booking_date, start_time, end_time):
    """IDs of every resource with a confirmed booking overlapping the slot.

    Lets the booking form show which rooms are free at the chosen time,
    in one query rather than one has_clash() call per resource."""
    rows = _run(
        """SELECT DISTINCT resource_id FROM bookings
           WHERE booking_date = %s AND status_id = 1
             AND NOT (end_time <= %s OR start_time >= %s)""",
        (booking_date, start_time, end_time), fetch="all",
    )
    return {r["resource_id"] for r in rows}


def create_booking(resource_id, user_id, booking_date, start_time, end_time, purpose, status="confirmed"):
    """Create a booking. status="pending" makes it a request for staff to
    approve instead. Returns False if the database's no-overlap rule
    rejects it (someone took the slot a moment earlier)."""
    if status not in ("confirmed", "pending"):
        raise ValueError(f"A new booking cannot start as {status!r}")
    try:
        _run(
            """INSERT INTO bookings (resource_id, user_id, booking_date, start_time, end_time,
                                     purpose, status_id)
               VALUES (%s, %s, %s, %s, %s, %s, (SELECT status_id FROM booking_statuses WHERE code = %s))""",
            (resource_id, user_id, booking_date, start_time, end_time, purpose, status),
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


def count_pending(user_id):
    """How many of this person's requests are still waiting, from today on."""
    return _run(
        """SELECT COUNT(*) AS n FROM bookings
           WHERE user_id = %s AND status_id = 5 AND booking_date >= %s""",
        (user_id, date.today()), fetch="one",
    )["n"]


def list_pending():
    """Every request waiting for approval, oldest first, so staff deal with them in turn."""
    return _run(
        _BOOKING_SELECT + """ WHERE s.code = 'pending' AND b.booking_date >= %s
             ORDER BY b.created_at""",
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
def check_in(bid, clock):
    """Record the arrival time ('10:02'). False if it was not a confirmed
    booking still waiting to be checked into."""
    return _run(
        """UPDATE bookings SET checked_in = %s
           WHERE booking_id = %s AND status_id = 1 AND checked_in IS NULL""",
        (clock, bid)) == 1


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


def set_booking_status(bid, status):
    if status not in STATUSES:
        raise ValueError(f"Invalid booking status: {status!r}")
    _run(
        "UPDATE bookings SET status_id = (SELECT status_id FROM booking_statuses WHERE code = %s) WHERE booking_id = %s",
        (status, bid),
    )


def slots_on(d):
    """Every confirmed slot on one day, grouped by resource:
    {resource_id: [{"start_time", "end_time", "user_name"}, ...]}.
    One query for the whole Availability page, instead of one per resource."""
    rows = _run(
        """SELECT b.resource_id,
                  to_char(b.start_time, 'HH24:MI') AS start_time,
                  to_char(b.end_time, 'HH24:MI') AS end_time,
                  p.first_name || ' ' || p.last_name AS user_name
           FROM bookings b JOIN profiles p ON p.user_id = b.user_id
           WHERE b.booking_date = %s AND b.status_id = 1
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
                  p.first_name || ' ' || p.last_name AS user_name
           FROM bookings b JOIN profiles p ON p.user_id = b.user_id
           WHERE b.resource_id = %s AND b.booking_date = %s AND b.status_id = 1
           ORDER BY b.start_time""",
        (resource_id, d), fetch="all",
    )
