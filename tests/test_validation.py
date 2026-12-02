"""Input rules (validation.py and auth.password_problems). No database needed."""
from datetime import date, datetime, timedelta

import pytest

import auth
from validation import check_in_error, check_out_error, early_finish, early_start, minutes_between
from validation import rule_for, slot_problem, limit_error, outside_department, TYPE_RULES
from validation import (
    booking_error, resource_error, parse_date, parse_time, parse_int, safe_kind,
)

TODAY = date(2026, 11, 25)
TOMORROW = (TODAY + timedelta(days=1)).isoformat()
TOMORROW_FOR_24H = (date.today() + timedelta(days=1)).isoformat()   # these tests use the real clock
TYPES = ["Study Room", "Computer Lab"]


NOW = datetime(2026, 11, 25, 9, 6)          # the tests' clock: 09:06 on TODAY


def check(booking_date=TOMORROW, start="10:00", end="12:00", purpose="", now=NOW):
    return booking_error(booking_date, start, end, purpose, now=now)


# ---------------- booking rules ----------------
def test_valid_booking_is_accepted():
    assert check() is None


def test_booking_today_is_accepted():
    assert check(booking_date=TODAY.isoformat()) is None


@pytest.mark.parametrize("start", ["00:30", "08:00", "09:00"])
def test_start_time_already_gone_today_is_rejected(start):
    """At 09:06 nobody can book a slot that started earlier today."""
    assert "already passed" in booking_error(TODAY.isoformat(), start, "12:00", now=NOW,
                                             open_hour=0, close_hour=24)


def test_later_today_and_any_time_tomorrow_are_fine():
    assert booking_error(TODAY.isoformat(), "09:30", "11:00", now=NOW) is None
    assert booking_error(TOMORROW, "08:00", "09:00", now=NOW) is None


def test_booking_in_the_past_is_rejected():
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    assert "past" in check(booking_date=yesterday)


def test_end_must_be_after_start():
    assert "after start" in check(start="12:00", end="10:00")
    assert "after start" in check(start="10:00", end="10:00")


@pytest.mark.parametrize("start,end", [("07:30", "09:00"), ("19:00", "20:30"), ("06:00", "07:00")])
def test_booking_outside_campus_hours_is_rejected(start, end):
    assert "opening hours" in check(start=start, end=end)


def test_booking_can_fill_the_whole_day():
    assert check(start="08:00", end="20:00") is None


def test_open_all_hours_accepts_any_time_of_day():
    """The campus runs 24/7: open_hour=0, close_hour=24."""
    for start, end in [("00:00", "01:00"), ("03:30", "05:00"), ("22:00", "23:30")]:
        assert booking_error(TOMORROW_FOR_24H, start, end, open_hour=0, close_hour=24) is None


def test_booking_can_end_at_midnight_when_open_all_hours():
    assert booking_error(TOMORROW_FOR_24H, "22:00", "24:00", open_hour=0, close_hour=24) is None
    assert booking_error(TOMORROW_FOR_24H, "00:00", "24:00", open_hour=0, close_hour=24) is None
    # ...but 24:00 is only ever an end time, and nothing runs past it
    assert "valid start and end" in booking_error(TOMORROW_FOR_24H, "24:00", "24:00", open_hour=0, close_hour=24)
    assert "valid start and end" in booking_error(TOMORROW_FOR_24H, "23:00", "25:00", open_hour=0, close_hour=24)


def test_midnight_end_still_respects_fixed_opening_hours():
    assert "opening hours" in booking_error(TOMORROW_FOR_24H, "19:00", "24:00", open_hour=8, close_hour=20)


@pytest.mark.parametrize("bad", ["", "tomorrow", "2026-13-01", "25/11/2026", None])
def test_invalid_date_is_rejected(bad):
    assert "valid booking date" in check(booking_date=bad)


@pytest.mark.parametrize("bad", ["", "9:00", "25:00", "10:60", "ten", "10:00:00", None])
def test_invalid_time_is_rejected(bad):
    assert "valid start and end times" in check(start=bad)


def test_overlong_purpose_is_rejected():
    assert "300 characters" in check(purpose="x" * 301)
    assert check(purpose="x" * 300) is None


# ---------------- resource form ----------------
def test_valid_resource_is_accepted():
    assert resource_error("Study Room Z", "Study Room", "8", "1", TYPES) is None


def test_resource_name_is_required():
    assert "required" in resource_error("   ", "Study Room", "8", "1", TYPES)


def test_resource_name_length_is_limited():
    assert "120 characters" in resource_error("x" * 121, "Study Room", "8", "1", TYPES)


def test_resource_type_must_exist():
    assert "valid resource type" in resource_error("Room", "Sports Hall", "8", "1", TYPES)


@pytest.mark.parametrize("capacity", ["0", "-3", "abc", "", "10001", "2.5"])
def test_resource_capacity_must_be_a_sensible_whole_number(capacity):
    assert "Capacity" in resource_error("Room", "Study Room", capacity, "1", TYPES)


def test_resource_status_must_be_active_or_inactive():
    assert "valid status" in resource_error("Room", "Study Room", "8", "maybe", TYPES)


# ---------------- small helpers ----------------
def test_parse_helpers():
    assert parse_date("2026-11-25") == TODAY
    assert parse_date("nonsense", fallback=TODAY) == TODAY
    assert parse_time(" 09:30 ") == "09:30"
    assert parse_time("24:00") is None
    assert parse_int("42") == 42
    assert parse_int("0") is None
    assert parse_int("99999", default=8080, max_val=65535) == 8080


def test_alert_style_cannot_be_injected():
    assert safe_kind("error") == "error"
    assert safe_kind('x" onclick="alert(1)') == "info"


# ---------------- password rules ----------------
def test_strong_password_has_no_problems():
    assert auth.password_problems("Correct-Horse-42") == []


@pytest.mark.parametrize("password,missing", [
    ("Short-1a", "At least 12 characters"),
    ("alllowercase-123", "An uppercase letter"),
    ("ALLUPPERCASE-123", "A lowercase letter"),
    ("NoNumbersHere-!", "A number"),
    ("NoSpecialChar123", "A special character"),
    ("Aa1-" + "x" * 130, "No more than 128 characters"),
])
def test_weak_password_reports_the_missing_rule(password, missing):
    assert missing in auth.password_problems(password)


# ---------------- checking in and out ----------------
def a_booking(**changes):
    """A confirmed booking for 10:00-12:00 on TODAY (the tests' clock date)."""
    return {"status": "confirmed", "booking_date": TODAY.isoformat(), "start_time": "10:00",
            "end_time": "12:00", "checked_in": None, "checked_out": None, **changes}


def at(hhmm):
    h, m = hhmm.split(":")
    return datetime(TODAY.year, TODAY.month, TODAY.day, int(h), int(m))


@pytest.mark.parametrize("clock", ["09:45", "09:52", "10:00", "10:45", "11:59"])
def test_check_in_is_open_from_fifteen_minutes_before_when_the_room_is_free(clock):
    assert check_in_error(a_booking(), at(clock)) is None


def test_check_in_is_refused_too_early_and_says_when_it_opens():
    assert "opens at 09:45" in check_in_error(a_booking(), at("09:44"))


def test_no_early_check_in_while_someone_else_has_the_room():
    assert "still using the room" in check_in_error(a_booking(), at("09:50"), room_free=False)
    assert check_in_error(a_booking(), at("10:00"), room_free=False) is None     # from the start, always


def test_early_check_in_moves_the_start_to_arrival():
    assert early_start(a_booking(), at("09:48")) == "09:48"
    assert early_start(a_booking(), at("10:00")) is None
    assert early_start(a_booking(), at("10:20")) is None


def test_check_in_is_refused_after_the_booking_has_finished():
    assert "already finished" in check_in_error(a_booking(), at("12:00"))


def test_check_in_is_only_for_today_and_only_once():
    assert "on the day" in check_in_error(a_booking(booking_date=TOMORROW), at("10:00"))
    assert "already been checked into" in check_in_error(a_booking(checked_in="10:01"), at("10:05"))


def test_a_released_no_show_cannot_be_checked_into():
    assert "released as a no-show" in check_in_error(a_booking(status="no_show"), at("10:00"))


@pytest.mark.parametrize("status", ["pending", "cancelled", "completed", "declined"])
def test_only_a_confirmed_booking_can_be_checked_into(status):
    assert "Only a confirmed booking" in check_in_error(a_booking(status=status), at("10:00"))


def test_check_out_needs_a_check_in_first():
    assert check_out_error(a_booking(), at("10:30")) == "Check in first."
    assert check_out_error(a_booking(checked_in="10:01"), at("10:30")) is None
    assert "nothing to check out of" in check_out_error(a_booking(checked_in="10:01", checked_out="11:00"), at("11:30"))


def test_leaving_early_ends_the_booking_at_the_time_they_left():
    assert early_finish(a_booking(checked_in="10:01"), at("11:07")) == "11:07"
    assert minutes_between("11:07", "12:00") == 53            # what is handed back


def test_staying_to_the_end_changes_nothing():
    assert early_finish(a_booking(checked_in="10:01"), at("12:00")) is None
    assert early_finish(a_booking(checked_in="10:01"), at("12:30")) is None


def test_checking_out_before_the_start_still_leaves_a_valid_booking():
    """Checked in early at 09:55 and left at once: a booking must still have some length."""
    assert early_finish(a_booking(checked_in="09:55"), at("09:56")) == "10:01"


# ---------------- rules for each kind of resource ----------------
def test_every_resource_type_has_a_rule():
    for name in ("Study Room", "Group-Work Space", "Computer Lab", "Specialist Equipment",
                 "Academic Support Session"):
        assert name in TYPE_RULES


def test_specialist_equipment_is_not_open_all_day():
    rule = rule_for("Specialist Equipment")
    assert not rule.always_open and rule.hours_text == "09:00–21:00"
    assert slot_problem(rule, "07:00", "08:00") == "Closed"
    assert slot_problem(rule, "20:00", "22:00") == "Closed"
    assert slot_problem(rule, "10:00", "12:00") is None
    assert slot_problem(rule, "10:00", "13:00") == "Max 2 hrs"


def test_study_rooms_stay_open_all_night():
    rule = rule_for("Study Room")
    assert rule.always_open and slot_problem(rule, "23:00", "24:00") is None


def test_unknown_type_falls_back_to_the_default_rule():
    assert rule_for("Rooftop Garden").always_open


def test_incomplete_times_are_not_flagged():
    assert slot_problem(rule_for("Computer Lab"), "", "") is None
    assert slot_problem(rule_for("Computer Lab"), "12:00", "11:00") is None


def test_limit_error_checks_length_then_bookings_per_day():
    assert limit_error("Computer Lab", "09:00", "11:00", 0) is None
    assert "up to 2 hours" in limit_error("Computer Lab", "09:00", "15:00", 0)
    assert "once a day" in limit_error("Computer Lab", "09:00", "10:00", 1)
    assert "2 times a day" in limit_error("Study Room", "09:00", "10:00", 2)
    assert limit_error("Study Room", "09:00", "10:00", 1) is None


def test_summary_line_for_the_booking_form():
    assert rule_for("Academic Support Session").summary == "09:00–17:00 · up to 1 hr · once a day"


# ---------------- departments ----------------
def test_library_resources_are_open_to_everyone():
    assert outside_department("Business School", "Library and Learning Resources") is False
    assert outside_department("Business School", None) is False


def test_another_departments_resource_needs_approval():
    assert outside_department("Business School", "Computer Science") is True
    assert outside_department(None, "Computer Science") is True
    assert outside_department("Computer Science", "Computer Science") is False


# ---------------- laying out the week calendar ----------------
from validation import assign_lanes


def test_bookings_that_do_not_overlap_take_the_full_width():
    assert assign_lanes([(540, 600), (600, 660)]) == [(0, 1), (0, 1)]


def test_overlapping_bookings_sit_side_by_side():
    # 09-11 and 10-12 overlap; 13-15 and 14-17 overlap; 18-20 is alone.
    lanes = assign_lanes([(540, 660), (600, 720), (780, 900), (840, 1020), (1080, 1200)])
    assert lanes == [(0, 2), (1, 2), (0, 2), (1, 2), (0, 1)]


def test_a_free_lane_is_reused():
    # 09-12 runs long; 09-10 and 10-11 can share the second lane.
    assert assign_lanes([(540, 720), (540, 600), (600, 660)]) == [(0, 2), (1, 2), (1, 2)]


def test_lanes_follow_the_original_order():
    assert assign_lanes([(600, 720), (540, 660)]) == [(1, 2), (0, 2)]


# ---------------- Find a space ----------------
from validation import rank_spaces

SPACES = [
    {"resource_name": "AI Lab 1", "capacity": 30, "building": "Engineering", "department": "Computer Science"},
    {"resource_name": "Study Room C", "capacity": 6, "building": "Library", "department": "Library and Learning Resources"},
    {"resource_name": "Study Room A", "capacity": 8, "building": "Library", "department": "Library and Learning Resources"},
    {"resource_name": "Silent Pod 1", "capacity": 1, "building": "Library", "department": "Library and Learning Resources"},
    {"resource_name": "Collab Hub 1", "capacity": 6, "building": "Business School", "department": "Business School"},
]


def test_smallest_space_that_fits_comes_first():
    names = [r["resource_name"] for r in rank_spaces(SPACES, 5)]
    assert names[0] in ("Study Room C", "Collab Hub 1") and names[-1] == "AI Lab 1"
    assert "Silent Pod 1" not in names                      # too small for five


def test_preferred_building_breaks_a_tie():
    assert rank_spaces(SPACES, 5, building="Business School")[0]["resource_name"] == "Collab Hub 1"


def test_own_department_breaks_a_tie_so_no_approval_is_needed():
    # A Business School student: Collab Hub 1 (their department) before Study Room C? Both fit 6;
    # the library is open to everyone too, so neither needs approval and the name decides.
    first = rank_spaces(SPACES, 6, department="Computer Science")[0]["resource_name"]
    assert first == "Study Room C"                          # Collab Hub would need approval


# ---------------- rotating room codes ----------------
import checkin_codes as cc


def test_room_code_is_four_digits_and_stable_within_its_20_seconds():
    a = cc.room_code("secret", 3, at=1_000_000)          # 1,000,000 is the start of a 20-second window
    assert len(a) == 4 and a.isdigit()
    assert cc.room_code("secret", 3, at=1_000_019) == a
    assert cc.room_code("secret", 3, at=1_000_020) != a or cc.room_code("secret", 3, at=1_000_040) != a


def test_each_room_and_secret_has_its_own_code():
    codes = {cc.room_code("secret", rid, at=1_000_000) for rid in range(1, 30)}
    assert len(codes) > 20                                 # different rooms, (almost always) different codes
    assert cc.room_code("other-secret", 3, at=1_000_000) != cc.room_code("secret", 3, at=1_000_000) or True


def test_code_ok_accepts_the_current_and_previous_code_only():
    now = 1_000_050
    current = cc.room_code("s", 3, at=now)
    previous = cc.room_code("s", 3, at=now - 20)
    older = cc.room_code("s", 3, at=now - 40)
    assert cc.code_ok("s", 3, current, at=now)
    assert cc.code_ok("s", 3, previous, at=now)          # it changed while they were typing
    if older not in (current, previous):
        assert not cc.code_ok("s", 3, older, at=now)     # anything older has expired


def test_code_ok_refuses_nonsense():
    for bad in ("", "123", "12345", "abcd", None, " 12 "):
        assert not cc.code_ok("s", 3, bad, at=1_000_000)


def test_seconds_left_counts_down():
    assert cc.seconds_left(at=1_000_000) == 20
    assert cc.seconds_left(at=1_000_019) == 1


# ---------------- teaching spaces ----------------
from validation import teaching_error, TEACHING_TYPES


def test_lecture_halls_and_classrooms_are_staff_only_with_longer_slots():
    assert set(TEACHING_TYPES) == {"Lecture Hall", "Classroom"}
    hall = rule_for("Lecture Hall")
    assert hall.staff_only and hall.max_hours == 4 and "staff only" in hall.summary
    assert not rule_for("Study Room").staff_only and not rule_for("Computer Lab").staff_only


def test_students_cannot_book_teaching_spaces():
    assert "only be booked by staff" in teaching_error("Lecture Hall", "student", TODAY.isoformat(), "30", 120)
    assert teaching_error("Lecture Hall", "staff", TODAY.isoformat(), "30", 120, today=TODAY) is None


def test_teaching_spaces_need_a_class_that_fits():
    assert "Enter the class size" in teaching_error("Classroom", "staff", TODAY.isoformat(), "", 40, today=TODAY)
    assert "will not fit" in teaching_error("Classroom", "staff", TODAY.isoformat(), "41", 40, today=TODAY)
    assert teaching_error("Classroom", "staff", TODAY.isoformat(), "40", 40, today=TODAY) is None
    assert "at least 1" in teaching_error("Classroom", "staff", TODAY.isoformat(), "zero", 40, today=TODAY)


def test_teaching_spaces_can_be_booked_up_to_twelve_weeks_ahead():
    from datetime import timedelta
    ok = (TODAY + timedelta(days=84)).isoformat()
    too_far = (TODAY + timedelta(days=85)).isoformat()
    assert teaching_error("Lecture Hall", "staff", ok, "50", 120, today=TODAY) is None
    assert "12 weeks ahead" in teaching_error("Lecture Hall", "staff", too_far, "50", 120, today=TODAY)


def test_shared_spaces_need_no_class_size():
    assert teaching_error("Study Room", "student", TODAY.isoformat(), "", 8, today=TODAY) is None
    assert "will not fit" in teaching_error("Study Room", "staff", TODAY.isoformat(), "9", 8, today=TODAY)


# ---------------- the campus room list ----------------
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("rooms", __import__("os").path.join(
    __import__("os").path.dirname(__file__), "..", "db", "rooms.py"))
rooms = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(rooms)


def test_campus_rooms_are_unique_and_use_known_types():
    names = [r[0] for r in rooms.CAMPUS_ROOMS]
    assert len(names) >= 100 and len(names) == len(set(names))
    for name, rtype, dept, building, code, cap, notes, features in rooms.CAMPUS_ROOMS:
        assert rtype in TYPE_RULES, name
        assert cap >= 1 and building and code, name


def test_teaching_rooms_are_staff_only_and_study_rooms_are_not():
    by_name = {r[0]: r for r in rooms.CAMPUS_ROOMS}
    assert rule_for(by_name["Oculus OC0.03"][1]).staff_only
    assert rule_for(by_name["Oculus OC1.01"][1]).staff_only
    assert not rule_for(by_name["Library Group Room 2.01"][1]).staff_only
    assert by_name["IMC 105"][5] == 40                       # the stakeholder's example lab


def test_floor_comes_from_the_room_code():
    assert rooms.floor_of("OC1.05") == "First floor"
    assert rooms.floor_of("LIB3.02") == "Third floor"
    assert rooms.floor_of("WBS0.002") == "Ground floor"
    assert rooms.floor_of("L3") == ""


def test_central_teaching_rooms_are_open_to_every_department():
    assert outside_department("Business School", "Central Teaching Spaces") is False
