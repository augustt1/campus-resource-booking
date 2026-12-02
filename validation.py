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
        return f"Bookings must fall within opening hours ({open_hour:02d}:00–{close_hour:02d}:00)."
    if len((purpose or "").strip()) > MAX_PURPOSE:
        return f"Purpose must be {MAX_PURPOSE} characters or fewer."
    return None


# ---------------- rules for each kind of resource ----------------
# Different resources need different rules (stakeholder meeting): a
# study room can be open all night, but specialist equipment is only
# handed out while staff are there, and labs are capped at short
# sessions so everyone on a large course gets a turn (IMC 105 seats 40,
# but 134 students need it, so nobody may take it for six hours).
class Rule:
    def __init__(self, open_hour, close_hour, max_hours, per_day, staff_only=False, max_days_ahead=None):
        self.open_hour, self.close_hour = open_hour, close_hour
        self.max_hours = max_hours      # longest single booking
        self.per_day = per_day          # bookings one person may hold for one resource on one day
        self.staff_only = staff_only    # teaching spaces: staff book them, students do not
        self.max_days_ahead = max_days_ahead   # how far ahead it can be booked (None: no limit)

    @property
    def always_open(self):
        return (self.open_hour, self.close_hour) == (0, 24)

    @property
    def hours_text(self):
        return "Open 24 hours" if self.always_open else f"{self.open_hour:02d}:00–{self.close_hour:02d}:00"

    @property
    def summary(self):
        """'09:00–21:00 · up to 2 hours · twice a day' for the booking form."""
        text = f"{self.hours_text} · up to {self.max_hours:g} hour{'s' if self.max_hours != 1 else ''} · " \
               f"{_how_often(self.per_day)} a day"
        return text + " · staff only" if self.staff_only else text


def _how_often(n):
    """'once', 'twice', '3 times'."""
    return {1: "once", 2: "twice"}.get(n, f"{n} times")


TYPE_RULES = {
    "Study Room":               Rule(0, 24, 4, 2),
    "Group-Work Space":         Rule(0, 24, 3, 2),
    "Computer Lab":             Rule(8, 22, 2, 1),
    "Specialist Equipment":     Rule(9, 21, 2, 1),
    "Academic Support Session": Rule(9, 17, 1, 1),
    # Teaching spaces (stakeholder: lecture halls and classrooms). Only staff
    # book them, for lectures and classes: longer slots, weeks in advance, and
    # the class must fit the room. Students never compete with a lecture.
    "Lecture Hall":             Rule(8, 21, 4, 2, staff_only=True, max_days_ahead=84),
    "Classroom":                Rule(8, 21, 4, 3, staff_only=True, max_days_ahead=84),
}
TEACHING_TYPES = tuple(name for name, rule in TYPE_RULES.items() if rule.staff_only)
DEFAULT_RULE = Rule(0, 24, 4, 2)    # a type added later, until it is given its own rule


def rule_for(resource_type):
    return TYPE_RULES.get(resource_type, DEFAULT_RULE)


def slot_problem(rule, start_time, end_time):
    """A short reason ('Closed', 'Max 2 hrs') why this slot cannot be
    booked on a resource with this rule, or None when it can. Used to
    grey out resources on the booking form."""
    start, end = parse_time(start_time), parse_time(end_time, end_of_day=True)
    if not (start and end) or end <= start:
        return None
    if not (f"{rule.open_hour:02d}:00" <= start and end <= f"{rule.close_hour:02d}:00"):
        return "Closed"
    if _mins(end) - _mins(start) > rule.max_hours * 60:
        return f"Max {rule.max_hours:g} hr{'s' if rule.max_hours != 1 else ''}"
    return None


def limit_error(resource_type, start_time, end_time, already_today):
    """Check a booking against its resource type's length and daily limits.
    already_today: how many bookings this person already holds for this
    resource on that day. Returns a message, or None if it is allowed."""
    rule = rule_for(resource_type)
    minutes = _mins(end_time) - _mins(start_time)
    if minutes > rule.max_hours * 60:
        return (f"{resource_type} can be booked for up to {rule.max_hours:g} "
                f"hour{'s' if rule.max_hours != 1 else ''} at a time, so others get a turn.")
    if already_today >= rule.per_day:
        times = _how_often(rule.per_day)
        return f"You can book this {resource_type.lower()} {times} a day. Choose another day or another resource."
    return None


def teaching_error(resource_type, role, booking_date, class_size, capacity, today=None):
    """Extra rules for staff-only teaching spaces, and the class-size check.

    role: 'student', 'staff' or 'admin'. class_size: the number given on the
    form ('' when not asked). Returns a message, or None if it is allowed."""
    rule = rule_for(resource_type)
    today = today or date.today()
    if rule.staff_only and role == "student":
        return f"{resource_type}s are for teaching and can only be booked by staff."
    day = parse_date(booking_date)
    if rule.max_days_ahead and day and (day - today).days > rule.max_days_ahead:
        weeks = rule.max_days_ahead // 7
        return f"{resource_type}s can be booked up to {weeks} weeks ahead."
    size = parse_int(class_size, default=None, min_val=0, max_val=100_000) if str(class_size or "").strip() else None
    if str(class_size or "").strip() and (size is None or size < 1):
        return "Class size must be a whole number of at least 1."
    if rule.staff_only and size is None:
        return "Enter the class size, so we can check the room is big enough."
    if size is not None and capacity and size > capacity:
        return f"That room holds {capacity}; a class of {size} will not fit. Choose a larger room."
    return None


# ---------------- departments ----------------
# Library and Learning Resources, and centrally timetabled rooms, serve everyone. Resources owned by a
# department (a WMG lab, a Business School room) are for that
# department's people; anyone else must give a reason and wait for an
# admin to approve, e.g. a WBS student asking for an applied AI lab.
SHARED_DEPARTMENTS = ("Library and Learning Resources", "Central Teaching Spaces")


def outside_department(user_department, resource_department):
    """True if booking this resource means stepping outside your own department."""
    if not resource_department or resource_department in SHARED_DEPARTMENTS:
        return False
    return user_department != resource_department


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
# You may check in up to CHECK_IN_EARLY minutes before your booking, but
# only if nobody is using the room in that time: you cannot walk into a
# room someone else still has. If the room is busy, check-in opens at your
# start time.
CHECK_IN_EARLY = 15
CHECK_IN_OPENS = CHECK_IN_EARLY          # older name, kept for anything still using it


def _mins(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _clock(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def check_in_error(booking, now=None, room_free=True):
    """Why this booking cannot be checked into right now, or None if it can.

    room_free: whether the room is empty from now until the booking starts
    (the page works this out). Early check-in needs it to be."""
    now = now or datetime.now()
    if booking["status"] == "no_show":
        return ("This booking was released as a no-show because nobody checked in in time, "
                "so the room could be used by someone else.")
    if booking["status"] != "confirmed":
        return "Only a confirmed booking can be checked into."
    if booking.get("checked_in"):
        return "This booking has already been checked into."
    if booking["booking_date"] != now.date().isoformat():
        return "You can only check in on the day of the booking."
    clock = now.hour * 60 + now.minute
    start = _mins(booking["start_time"])
    opens = max(start - CHECK_IN_EARLY, 0)
    if clock < opens:
        return (f"Check-in opens at {_clock(opens)}, {CHECK_IN_EARLY} minutes before your booking, "
                "if the room is free then.")
    if clock < start and not room_free:
        return (f"Someone is still using the room before your booking, so check-in opens at "
                f"{booking['start_time']}.")
    if clock >= _mins(booking["end_time"]):
        return "This booking has already finished."
    return None


def early_start(booking, now=None):
    """If someone checks in before their booking starts, the time their
    booking should now start from ('12:48'); otherwise None."""
    now = now or datetime.now()
    clock = now.hour * 60 + now.minute
    return _clock(clock) if clock < _mins(booking["start_time"]) else None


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


# ---------------- laying out the week calendar ----------------
def assign_lanes(items):
    """Side-by-side placement for one day's calendar entries.

    items: (start_minutes, end_minutes) pairs. Returns one (lane, lanes)
    pair per item, in the same order: entries that overlap in time get
    different lanes, and every entry in an overlapping group shares the
    same number of lanes, so they split the column width evenly."""
    # Earliest first; of two starting together, the longer goes on the left.
    order = sorted(range(len(items)), key=lambda i: (items[i][0], -items[i][1]))
    lane_of, group_of = {}, {}
    groups, lane_ends, group, group_end = [], [], [], -1
    for i in order:
        start, end = items[i]
        if start >= group_end:                 # nothing still running: a new group starts
            if group:
                groups.append(group)
            group, lane_ends, group_end = [], [], -1
        lane = next((n for n, e in enumerate(lane_ends) if e <= start), None)
        if lane is None:
            lane = len(lane_ends)
            lane_ends.append(end)
        else:
            lane_ends[lane] = end
        lane_of[i] = lane
        group.append(i)
        group_end = max(group_end, end)
    if group:
        groups.append(group)
    for g in groups:
        width = max(lane_of[i] for i in g) + 1
        for i in g:
            group_of[i] = width
    return [(lane_of[i], group_of[i]) for i in range(len(items))]


# ---------------- Find a space ----------------
def rank_spaces(resources, people, building="", department=None):
    """Order resources that are free and big enough, best match first.

    The best match is the smallest space that still fits everyone, so a
    pair of students is offered a study room before a 40-seat lab. Ties go
    to the preferred building, then to the person's own department (no
    approval needed), then by name. resources: dicts with capacity,
    building, department and resource_name."""
    return sorted(
        (r for r in resources if r["capacity"] >= people),
        key=lambda r: (r["capacity"] - people,
                       bool(building) and r["building"] != building,
                       outside_department(department, r.get("department")),
                       r["resource_name"]),
    )
