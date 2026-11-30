# validation.py
# ------------------------------------------------------------
# Input checks for forms. Pure functions: no database, no HTML,
# no web framework, so every rule can be unit tested directly
# (see tests/test_validation.py).
#
# Each *_error function returns a message to show the person,
# or None when the input is fine.
# ------------------------------------------------------------
import re
from datetime import date, datetime

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
END_OF_DAY = "24:00"

MAX_NAME = 120
MAX_PURPOSE = 300
MAX_CAPACITY = 10_000
ALERT_KINDS = ("info", "ok", "warn", "error")


def parse_date(raw, fallback=None):
    """'2026-11-25' -> date. Anything else -> fallback."""
    if not raw or not isinstance(raw, str):
        return fallback
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return fallback


def parse_time(raw, end_of_day=False):
    """'09:30' -> '09:30'. Anything that is not a real HH:MM time -> None.

    end_of_day=True also accepts '24:00', meaning midnight at the END of
    the day, so a booking can run right up to the end of a 24-hour day.
    """
    if not raw or not isinstance(raw, str):
        return None
    value = raw.strip()
    if end_of_day and value == END_OF_DAY:
        return value
    return value if TIME_RE.match(value) else None


def parse_int(raw, default=None, min_val=1, max_val=100_000):
    """A whole number between min_val and max_val, otherwise default."""
    if raw is None or raw == "":
        return default
    try:
        num = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return num if min_val <= num <= max_val else default


def safe_kind(kind, default="info"):
    """Only allow the alert styles the pages know about."""
    return kind if kind in ALERT_KINDS else default


def booking_error(booking_date, start_time, end_time, purpose="",
                  today=None, open_hour=8, close_hour=20, now=None):
    """Check the date, times and purpose of a proposed booking.

    `now` is the current date and time (tests pass a fixed one). A booking
    for today must start later than now: nobody can book the 00:30 slot
    at nine in the morning.
    """
    now = now or datetime.now()
    today = today or now.date()
    day = parse_date(booking_date)
    start = parse_time(start_time)
    end = parse_time(end_time, end_of_day=True)

    if day is None:
        return "Choose a valid booking date."
    if start is None or end is None:
        return "Choose valid start and end times."
    if day < today:
        return "Booking date cannot be in the past."
    if end <= start:
        return "End time must be after start time."
    if day == today and start < now.strftime("%H:%M"):
        return "That start time has already passed today. Choose a later time."
    if not (f"{open_hour:02d}:00" <= start and end <= f"{close_hour:02d}:00"):
        return f"Bookings must fall within campus hours ({open_hour:02d}:00–{close_hour:02d}:00)."
    if len((purpose or "").strip()) > MAX_PURPOSE:
        return f"Purpose must be {MAX_PURPOSE} characters or fewer."
    return None


def resource_error(resource_name, resource_type, capacity, is_active, valid_types):
    """Check the fields of the add/edit resource form."""
    name = (resource_name or "").strip()
    if not name:
        return "Resource name is required."
    if len(name) > MAX_NAME:
        return f"Resource name must be {MAX_NAME} characters or fewer."
    if resource_type not in valid_types:
        return "Choose a valid resource type."
    if parse_int(capacity, max_val=MAX_CAPACITY) is None:
        return f"Capacity must be a whole number between 1 and {MAX_CAPACITY:,}."
    if str(is_active) not in ("0", "1"):
        return "Choose a valid status."
    return None


# ---------------- checking in and out ----------------
CHECK_IN_OPENS = 10      # minutes before the start time that check-in opens


def _mins(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _clock(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def check_in_error(booking, now=None):
    """Why this booking cannot be checked into right now, or None if it can."""
    now = now or datetime.now()
    if booking["status"] != "confirmed":
        return "Only a confirmed booking can be checked into."
    if booking.get("checked_in"):
        return "This booking has already been checked into."
    if booking["booking_date"] != now.date().isoformat():
        return "You can only check in on the day of the booking."
    clock = now.hour * 60 + now.minute
    opens = max(_mins(booking["start_time"]) - CHECK_IN_OPENS, 0)
    if clock < opens:
        return f"Check-in opens at {_clock(opens)}, {CHECK_IN_OPENS} minutes before the booking starts."
    if clock >= _mins(booking["end_time"]):
        return "This booking has already finished."
    return None


def check_out_error(booking, now=None):
    """Why this booking cannot be checked out of right now, or None if it can."""
    now = now or datetime.now()
    if booking["status"] != "confirmed" or booking.get("checked_out"):
        return "This booking is not in use, so there is nothing to check out of."
    if not booking.get("checked_in"):
        return "Check in first."
    if booking["booking_date"] != now.date().isoformat():
        return "You can only check out on the day of the booking."
    return None


def early_finish(booking, now=None):
    """If someone checks out now, the time their booking should end at
    ('11:07'), or None when they stayed to the end. Never earlier than a
    minute after the start, because a booking must have some length."""
    now = now or datetime.now()
    clock = now.hour * 60 + now.minute
    start, end = _mins(booking["start_time"]), _mins(booking["end_time"])
    if clock >= end:
        return None
    return _clock(max(clock, start + 1))


def minutes_between(earlier, later):
    """Whole minutes from one 'HH:MM' time to a later one (never negative)."""
    return max(_mins(later) - _mins(earlier), 0)
