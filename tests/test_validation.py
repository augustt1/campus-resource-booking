"""Input rules (validation.py and auth.password_problems). No database needed."""
from datetime import date, datetime, timedelta

import pytest

import auth
from validation import check_in_error, check_out_error, early_finish, minutes_between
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
    assert "campus hours" in check(start=start, end=end)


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
    assert "campus hours" in booking_error(TOMORROW_FOR_24H, "19:00", "24:00", open_hour=8, close_hour=20)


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


@pytest.mark.parametrize("clock", ["09:50", "10:00", "10:45", "11:59"])
def test_check_in_is_open_from_ten_minutes_before_until_the_end(clock):
    assert check_in_error(a_booking(), at(clock)) is None


def test_check_in_is_refused_too_early_and_says_when_it_opens():
    assert "opens at 09:50" in check_in_error(a_booking(), at("09:49"))


def test_check_in_is_refused_after_the_booking_has_finished():
    assert "already finished" in check_in_error(a_booking(), at("12:00"))


def test_check_in_is_only_for_today_and_only_once():
    assert "on the day" in check_in_error(a_booking(booking_date=TOMORROW), at("10:00"))
    assert "already been checked into" in check_in_error(a_booking(checked_in="10:01"), at("10:05"))


@pytest.mark.parametrize("status", ["pending", "cancelled", "completed", "declined", "no_show"])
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
