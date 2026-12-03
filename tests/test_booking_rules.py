"""Database rules for campus-resource-booking: the SQL in db.py and
analytics.py, run against the real Supabase (Postgres) database.

Nothing these tests create is kept: each test runs inside a transaction
that is rolled back at the end (see the temp_db fixture in conftest.py).
They are skipped automatically when DATABASE_URL is not set.

Run with:
    pytest tests/test_booking_rules.py -v
"""
from datetime import date, timedelta

import pytest

import analytics
import db

TOMORROW = (date.today() + timedelta(days=1)).isoformat()


# ---------------------------------------------------------------------
# Resource CRUD
# ---------------------------------------------------------------------

def test_create_resource_appears_in_list(temp_db):
    db.create_resource("Study Room Z", "Study Room", "Library", "LIB-999", 6, "")
    names = [r["resource_name"] for r in db.list_resources()]
    assert "Study Room Z" in names


def test_update_resource_changes_fields(room):
    db.update_resource(room["resource_id"], "Lab Renamed", "Computer Lab", "Engineering",
                       "ENG-998", 12, "moved", is_active=False)
    updated = db.get_resource(room["resource_id"])
    assert updated["resource_name"] == "Lab Renamed"
    assert updated["resource_type"] == "Computer Lab"
    assert updated["room_code"] == "ENG-998"
    assert updated["capacity"] == 12
    assert updated["is_active"] is False


def test_inactive_resource_is_hidden_from_bookable_list(room):
    db.update_resource(room["resource_id"], room["resource_name"], room["resource_type"],
                       room["building"], room["room_code"], room["capacity"], room["notes"], is_active=False)
    bookable = [r["resource_id"] for r in db.list_resources(active_only=True)]
    assert room["resource_id"] not in bookable


def test_delete_resource_removes_it(room):
    assert db.delete_resource(room["resource_id"]) is True
    remaining_ids = [r["resource_id"] for r in db.list_resources()]
    assert room["resource_id"] not in remaining_ids


def test_resource_with_bookings_cannot_be_deleted(room, student_id):
    """Booking history must survive, so the database refuses the delete."""
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Project work")
    assert db.delete_resource(room["resource_id"]) is False
    assert db.get_resource(room["resource_id"]) is not None


def test_database_rejects_zero_capacity(temp_db):
    import psycopg2
    with pytest.raises(psycopg2.errors.CheckViolation):
        db.create_resource("Broken Room", "Study Room", "Library", "LIB-000", 0, "")


# ---------------------------------------------------------------------
# Booking clash detection (core business rule)
# ---------------------------------------------------------------------

def test_has_clash_detects_overlapping_booking(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Project work")
    # 11:00-13:00 overlaps the 10:00-12:00 booking
    assert db.has_clash(room["resource_id"], TOMORROW, "11:00", "13:00") is True


def test_has_clash_allows_non_overlapping_booking(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Project work")
    # Back-to-back is fine
    assert db.has_clash(room["resource_id"], TOMORROW, "12:00", "13:00") is False
    assert db.has_clash(room["resource_id"], TOMORROW, "08:00", "10:00") is False


def test_has_clash_is_per_resource_and_per_day(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Project work")
    day_after = (date.today() + timedelta(days=2)).isoformat()
    assert db.has_clash(room["resource_id"], day_after, "10:00", "12:00") is False

    db.create_resource("Pytest Room 2", "Study Room", "Test Building", "T-002", 4, "")
    other = [r for r in db.list_resources() if r["resource_name"] == "Pytest Room 2"][0]
    assert db.has_clash(other["resource_id"], TOMORROW, "10:00", "12:00") is False


def test_has_clash_ignores_cancelled_bookings(room, student_id):
    """A cancelled booking should free up the slot for a new booking."""
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Project work")
    created = [b for b in db.list_bookings(upcoming=True) if b["resource_id"] == room["resource_id"]][0]

    db.set_booking_status(created["booking_id"], "cancelled")

    assert db.has_clash(room["resource_id"], TOMORROW, "10:00", "12:00") is False
    assert db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Rebooked") is True


def test_booked_resource_ids_lists_only_resources_taken_for_that_slot(room, student_id):
    """The booking form uses this to grey out rooms that are already taken."""
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Project work")
    assert room["resource_id"] in db.booked_resource_ids(TOMORROW, "11:00", "13:00")
    # Back-to-back, or a different day, leaves the room free
    assert room["resource_id"] not in db.booked_resource_ids(TOMORROW, "12:00", "13:00")
    day_after = (date.today() + timedelta(days=2)).isoformat()
    assert room["resource_id"] not in db.booked_resource_ids(day_after, "10:00", "12:00")


def test_booking_can_run_up_to_midnight(room, student_id):
    """Open 24/7: the database stores an end time of 24:00 and still spots clashes with it."""
    assert db.create_booking(room["resource_id"], student_id, TOMORROW, "22:00", "24:00", "Late session") is True
    mine = [b for b in db.list_bookings(upcoming=True) if b["resource_id"] == room["resource_id"]][0]
    assert (mine["start_time"], mine["end_time"]) == ("22:00", "24:00")
    assert db.has_clash(room["resource_id"], TOMORROW, "23:00", "24:00") is True
    assert db.has_clash(room["resource_id"], TOMORROW, "20:00", "22:00") is False


# ---------------- requests for a second resource at the same time ----------------
def test_my_overlaps_finds_what_the_person_already_holds(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "09:00", "14:00", "Study")
    # Only this test's room counts: the shared database may hold demo bookings for this student too.
    mine = lambda s, e: [b["resource_name"] for b in db.my_overlaps(student_id, TOMORROW, s, e)
                         if b["resource_id"] == room["resource_id"]]
    assert mine("10:00", "12:00") == ["Pytest Room"]
    # Back-to-back is not an overlap, so no approval is needed
    assert mine("14:00", "15:00") == []


def test_a_request_does_not_reserve_the_slot(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Need both", status="pending")
    assert db.has_clash(room["resource_id"], TOMORROW, "10:00", "12:00") is False
    assert room["resource_id"] not in db.booked_resource_ids(TOMORROW, "10:00", "12:00")
    assert db.count_pending(student_id) >= 1
    assert room["resource_id"] in [b["resource_id"] for b in db.list_pending()]


def test_approving_a_request_confirms_it(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Need both", status="pending")
    request = [b for b in db.list_pending() if b["resource_id"] == room["resource_id"]][0]
    assert db.approve_booking(request["booking_id"]) is True
    assert db.get_booking(request["booking_id"])["status"] == "confirmed"
    assert db.has_clash(room["resource_id"], TOMORROW, "10:00", "12:00") is True
    assert db.approve_booking(request["booking_id"]) is False      # already decided


def test_request_cannot_be_approved_once_the_resource_is_taken(room, student_id):
    """First confirmed booking wins: the database refuses to approve a clash."""
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Need both", status="pending")
    request = [b for b in db.list_pending() if b["resource_id"] == room["resource_id"]][0]
    db.create_booking(room["resource_id"], student_id, TOMORROW, "11:00", "13:00", "Someone else got in first")
    assert db.approve_booking(request["booking_id"]) is False
    assert db.get_booking(request["booking_id"])["status"] == "pending"


def test_requests_are_left_out_of_the_reports(room, student_id):
    before = analytics.kpis()["total_bookings"]
    db.create_booking(room["resource_id"], student_id, date.today().isoformat(), "10:00", "12:00",
                      "Need both", status="pending")
    assert analytics.kpis()["total_bookings"] == before


def test_database_itself_blocks_a_double_booking(room, student_id):
    """Safety net: even if the app's own check is skipped (two people
    submitting at the same moment), the database refuses the overlap."""
    assert db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "First") is True
    assert db.create_booking(room["resource_id"], student_id, TOMORROW, "11:00", "13:00", "Second") is False

    confirmed = [b for b in db.list_bookings(upcoming=True) if b["resource_id"] == room["resource_id"]]
    assert len(confirmed) == 1


# ---------------------------------------------------------------------
# Booking status and visibility
# ---------------------------------------------------------------------

def test_cancelled_booking_appears_in_history(room, student_id):
    """Regression test for the bug where cancelling/completing a future
    booking made it vanish from both the upcoming and history views."""
    future_date = (date.today() + timedelta(days=3)).isoformat()
    db.create_booking(room["resource_id"], student_id, future_date, "09:00", "10:00", "Meeting")
    created = [b for b in db.list_bookings(upcoming=True) if b["resource_id"] == room["resource_id"]][0]

    db.set_booking_status(created["booking_id"], "cancelled")

    upcoming_ids = [b["booking_id"] for b in db.list_bookings(upcoming=True)]
    history_ids = [b["booking_id"] for b in db.list_bookings(upcoming=False)]
    assert created["booking_id"] not in upcoming_ids
    assert created["booking_id"] in history_ids, (
        "Cancelled future booking should still be visible in booking history"
    )


def test_invalid_status_is_refused():
    with pytest.raises(ValueError):
        db.set_booking_status(1, "deleted")


def test_students_only_see_their_own_bookings(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Mine")
    mine = db.list_bookings(upcoming=True, user_id=student_id)
    assert mine and all(b["user_id"] == student_id for b in mine)

    nobody = "00000000-0000-0000-0000-000000000000"
    assert db.list_bookings(upcoming=True, user_id=nobody) == []


def test_availability_slots_show_confirmed_bookings_only(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Keep")
    db.create_booking(room["resource_id"], student_id, TOMORROW, "14:00", "15:00", "Drop")
    drop = [b for b in db.list_bookings(upcoming=True)
            if b["resource_id"] == room["resource_id"] and b["start_time"] == "14:00"][0]
    db.set_booking_status(drop["booking_id"], "cancelled")

    slots = db.slots_for(room["resource_id"], TOMORROW)
    assert [(s["start_time"], s["end_time"]) for s in slots] == [("10:00", "12:00")]


# ---------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------

def test_kpis_count_a_new_booking(room, student_id):
    before = analytics.kpis()
    db.create_booking(room["resource_id"], student_id, date.today().isoformat(), "10:00", "12:00", "Counted")
    after = analytics.kpis()
    assert after["total_bookings"] == before["total_bookings"] + 1
    assert after["booked_hours"] == pytest.approx(before["booked_hours"] + 2, abs=0.11)
    assert 0 <= after["utilisation_rate"] <= 100


def test_by_building_has_the_columns_the_reports_page_reads(room, student_id):
    """Regression test for the Reports page crash (it read columns that
    the query did not return)."""
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "One")
    rows = analytics.by_building()
    test_row = [r for r in rows if r["label"] == "Test Building"][0]
    assert test_row["value"] == 1 and test_row["cancelled"] == 0


def test_weekly_trend_always_returns_every_week(temp_db):
    trend = analytics.weekly_trend(8)
    assert len(trend) == 8
    # "start" is the week's Monday, used to link each bar to its own breakdown
    assert all(set(week) == {"label", "value", "start"} for week in trend)


def test_most_booked_is_limited_and_sorted(temp_db):
    top = analytics.most_booked(3)
    assert len(top) <= 3
    counts = [r["bookings"] for r in top]
    assert counts == sorted(counts, reverse=True)


# ---------------- the staff dashboard figures ----------------
def test_today_snapshot_counts_what_is_in_use_and_still_to_come(room, student_id):
    from datetime import datetime
    today = date.today()
    noon = datetime(today.year, today.month, today.day, 12, 0)
    before = analytics.today_snapshot(now=noon)
    db.create_booking(room["resource_id"], student_id, today.isoformat(), "11:00", "13:00", "Running at noon")
    db.create_booking(room["resource_id"], student_id, today.isoformat(), "15:00", "16:00", "Later today")
    after = analytics.today_snapshot(now=noon)
    assert after["in_use_now"] == before["in_use_now"] + 1
    assert after["still_to_come"] == before["still_to_come"] + 1
    assert after["bookings_today"] == before["bookings_today"] + 2
    assert after["last_7_days"] == before["last_7_days"] + 2
    assert after["change"] == after["last_7_days"] - after["previous_7_days"]


def test_hourly_demand_covers_the_whole_day_and_counts_running_bookings(room, student_id):
    before = {h["label"]: h["value"] for h in analytics.hourly_demand()}
    db.create_booking(room["resource_id"], student_id, date.today().isoformat(), "22:00", "24:00", "Late")
    after = {h["label"]: h["value"] for h in analytics.hourly_demand()}
    assert list(after) == [f"{h:02d}:00" for h in range(24)]
    assert after["22:00"] == before["22:00"] + 1 and after["23:00"] == before["23:00"] + 1
    assert after["21:00"] == before["21:00"]


def test_bookings_on_lists_the_day_in_time_order(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "14:00", "15:00", "Second")
    db.create_booking(room["resource_id"], student_id, TOMORROW, "09:00", "10:00", "First")
    db.create_booking(room["resource_id"], student_id, TOMORROW, "11:00", "12:00", "Only a request", status="pending")
    mine = [b["purpose"] for b in db.bookings_on(TOMORROW) if b["resource_id"] == room["resource_id"]]
    assert mine == ["First", "Second"]


# ---------------- the in-depth breakdown behind a chart bar ----------------
def test_deep_dive_for_a_week_adds_up(room, student_id):
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    before = analytics.deep_dive("week", today)
    db.create_booking(room["resource_id"], student_id, today.isoformat(), "22:00", "24:00", "Late session")
    after = analytics.deep_dive("week", today)
    assert after["kept"] == before["kept"] + 1
    assert after["hours"] == round(before["hours"] + 2, 1)
    assert after["title"].startswith("Week of") and after["period"].startswith(monday.strftime("%a %d %b"))
    # seven days, and they add up to the bookings that went ahead
    assert len(after["by_date"]) == 7 and sum(d["value"] for d in after["by_date"]) == after["kept"]
    assert sum(d["value"] for d in after["by_weekday"]) == after["kept"]
    hours = {h["label"]: h["value"] for h in after["by_hour"]}
    was = {h["label"]: h["value"] for h in before["by_hour"]}
    assert hours["22:00"] == was["22:00"] + 1 and hours["23:00"] == was["23:00"] + 1 and hours["21:00"] == was["21:00"]


def test_deep_dive_for_a_building_counts_cancellations_but_not_requests(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "09:00", "10:00", "Kept")
    db.create_booking(room["resource_id"], student_id, TOMORROW, "11:00", "12:00", "To cancel")
    db.create_booking(room["resource_id"], student_id, TOMORROW, "14:00", "15:00", "Only a request", status="pending")
    cancel = [b for b in db.list_bookings(upcoming=True) if b["purpose"] == "To cancel"][0]
    db.set_booking_status(cancel["booking_id"], "cancelled")
    d = analytics.deep_dive("building", "Test Building")
    assert (d["total"], d["kept"], d["cancelled"]) == (2, 1, 1)
    assert d["cancellation_rate"] == 50.0 and d["people"] == 1
    assert d["top_resources"] == [("Pytest Room", 1, 1.0)]
    assert dict(d["by_status"]) == {"upcoming": 1, "cancelled": 1}     # tomorrow's booking is still to come
    assert len(d["by_week"]) == 8


def test_deep_dive_for_an_hour_only_includes_bookings_running_then(room, student_id):
    before = analytics.deep_dive("hour", 3)["kept"]
    db.create_booking(room["resource_id"], student_id, date.today().isoformat(), "02:30", "03:30", "Overlaps 03:00")
    db.create_booking(room["resource_id"], student_id, date.today().isoformat(), "04:00", "05:00", "Does not")
    assert analytics.deep_dive("hour", 3)["kept"] == before + 1


def test_deep_dive_with_no_bookings_is_empty_not_an_error(temp_db):
    d = analytics.deep_dive("building", "A building that does not exist")
    assert d["rows"] == [] and d["kept"] == 0 and d["average_hours"] == 0.0 and d["busiest_day"] == "—"


# ---------------- looking at other weeks and months ----------------
def test_weekly_trend_can_include_the_weeks_ahead(room, student_id):
    in_two_weeks = date.today() + timedelta(days=14)
    before = analytics.weekly_trend(8, ahead=4)
    db.create_booking(room["resource_id"], student_id, in_two_weeks.isoformat(), "10:00", "11:00", "Booked ahead")
    after = analytics.weekly_trend(8, ahead=4)
    assert len(after) == 12
    assert after[9]["value"] == before[9]["value"] + 1          # 8 past weeks, so index 9 is two weeks ahead
    assert [w["value"] for w in after[:9]] == [w["value"] for w in before[:9]]


def test_deep_dive_for_a_month_has_a_bar_for_every_day(room, student_id):
    d = analytics.deep_dive("month", date(2028, 2, 10))            # February in a leap year
    assert d["title"] == "February 2028" and len(d["by_date"]) == 29
    assert d["by_date"][0]["date"] == "2028-02-01" and d["by_date"][-1]["date"] == "2028-02-29"
    assert d["first"] == date(2028, 2, 1) and d["last"] == date(2028, 2, 29)


def test_deep_dive_for_a_future_week_shows_bookings_made_in_advance(room, student_id):
    far = date.today() + timedelta(days=70)
    assert analytics.deep_dive("week", far)["kept"] == 0
    db.create_booking(room["resource_id"], student_id, far.isoformat(), "10:00", "12:00", "Well ahead")
    d = analytics.deep_dive("week", far)
    assert d["kept"] == 1 and d["hours"] == 2.0
    assert d["first"].weekday() == 0 and d["first"] <= far <= d["last"]


# ---------------- busiest times: choosing the period and the days ----------------
def _saturday_and_monday():
    """The most recent Saturday and Monday that are not in the future."""
    today = date.today()
    sat = today - timedelta(days=(today.weekday() - 5) % 7)
    mon = today - timedelta(days=today.weekday())
    return sat, mon


def test_hourly_demand_can_be_limited_to_weekdays_or_weekends(room, student_id):
    sat, mon = _saturday_and_monday()
    at_3 = lambda which: {h["label"]: h["value"] for h in analytics.hourly_demand(30, which)}["03:00"]
    before = {w: at_3(w) for w in ("all", "weekdays", "weekends")}
    db.create_booking(room["resource_id"], student_id, sat.isoformat(), "03:00", "04:00", "Saturday")
    db.create_booking(room["resource_id"], student_id, mon.isoformat(), "03:00", "04:00", "Monday")
    assert at_3("all") == before["all"] + 2
    assert at_3("weekdays") == before["weekdays"] + 1
    assert at_3("weekends") == before["weekends"] + 1


def test_hourly_demand_period_decides_how_far_back_it_looks(room, student_id):
    at_3 = lambda days: {h["label"]: h["value"] for h in analytics.hourly_demand(days)}["03:00"]
    before = {d: at_3(d) for d in (7, 30, 90, 0)}
    long_ago = (date.today() - timedelta(days=60)).isoformat()
    db._run("""INSERT INTO bookings (resource_id, user_id, booking_date, start_time, end_time, status_id)
               VALUES (%s, %s, %s, '03:00', '04:00', 2)""", (room["resource_id"], student_id, long_ago))
    assert (at_3(7), at_3(30)) == (before[7], before[30])            # too old for these
    assert (at_3(90), at_3(0)) == (before[90] + 1, before[0] + 1)    # inside 90 days and all time


def test_clicking_an_hour_gives_the_same_number_the_chart_showed(temp_db):
    for days, which in [(7, "all"), (30, "weekdays"), (0, "weekends")]:
        on_chart = {h["label"]: h["value"] for h in analytics.hourly_demand(days, which)}["10:00"]
        assert analytics.deep_dive("hour", 10, days=days, which=which)["kept"] == on_chart


def test_unknown_period_or_day_filter_falls_back_to_the_default():
    # The busiest-times chart opens on the last 7 days, as the stakeholder asked.
    assert analytics.clean_period("365", "bank holidays") == (7, "all")
    assert analytics.clean_period("0", "weekends") == (0, "weekends")
    assert analytics.clean_period(None, None) == (7, "all")


# ---------------- turning the charts into findings ----------------
TYPES = [{"label": "Study Room", "value": 60}, {"label": "Computer Lab", "value": 30},
         {"label": "Specialist Equipment", "value": 10}]
USAGE = [{"resource_name": "Study Room A", "bookings": 12}, {"resource_name": "VR Headset 2", "bookings": 0}]
HOURS = [{"label": f"{h:02d}:00", "value": 9 if h == 14 else 1} for h in range(24)]
K = {"total_bookings": 100, "no_show_rate": 12.0, "left_early": 0, "hours_handed_back": 0}


def test_insights_name_the_most_and_least_booked_types():
    found = analytics.insights(TYPES, USAGE, HOURS, K)
    titles = [f["title"] for f in found]
    # Most important first: empty rooms held by no-shows, then unused rooms, then demand.
    assert titles[0].startswith("12% of bookings were not attended")
    assert "1 of 2 resources were not booked" in titles[1]
    assert titles[2].startswith("Study Room is the most booked type (60%")
    assert any(t.startswith("Specialist Equipment is the least booked type (10%") for t in titles)
    assert any("busiest hour is 14:00–15:00" in t for t in titles)
    assert all(f["link"] for f in found if "busiest" in f["title"] or "type" in f["title"])


def test_low_check_in_rate_comes_first():
    found = analytics.insights(TYPES, USAGE, HOURS, {**K, "started": 20, "check_in_rate": 10.0})
    assert found[0]["title"] == "Only 10% of bookings were checked into"


def test_outcomes_split_past_confirmed_bookings():
    from datetime import datetime as dt
    now = dt(2026, 12, 2, 12, 0)
    past = {"status": "confirmed", "booking_date": "2026-12-01", "start_time": "09:00", "end_time": "10:00"}
    assert analytics.outcome_of(past, now) == "not_checked_in"
    assert analytics.outcome_of({**past, "checked_in": "09:01"}, now) == "checked_in"
    assert analytics.outcome_of({**past, "booking_date": "2026-12-03"}, now) == "upcoming"
    assert analytics.outcome_of({**past, "status": "no_show"}, now) == "no_show"


def test_change_against_the_previous_period():
    assert analytics.change(12, 10) == 20 and analytics.change(5, 10) == -50 and analytics.change(3, 0) is None


def test_insights_with_no_data_say_nothing():
    empty_k = {"total_bookings": 0, "no_show_rate": 0, "left_early": 0, "hours_handed_back": 0}
    assert analytics.insights([], [], [{"label": "00:00", "value": 0}], empty_k) == []


def test_slots_on_groups_a_days_confirmed_slots_by_resource(room, student_id):
    """The Availability page reads the whole day in one query."""
    db.create_booking(room["resource_id"], student_id, TOMORROW, "13:00", "14:00", "Later")
    db.create_booking(room["resource_id"], student_id, TOMORROW, "09:00", "10:00", "Earlier")
    db.create_booking(room["resource_id"], student_id, TOMORROW, "11:00", "12:00", "A request", status="pending")
    mine = db.slots_on(TOMORROW)[room["resource_id"]]
    assert [(s["start_time"], s["end_time"]) for s in mine] == [("09:00", "10:00"), ("13:00", "14:00")]
    # the same slots the per-resource query gives
    one = db.slots_for(room["resource_id"], TOMORROW)
    assert [(s["start_time"], s["end_time"], s["user_name"]) for s in mine] == \
           [(s["start_time"], s["end_time"], s["user_name"]) for s in one]


# ---------------- checking in and out ----------------
def _mine(room):
    return [b for b in db.list_bookings(upcoming=None) if b["resource_id"] == room["resource_id"]][0]


def test_check_in_is_recorded_once(room, student_id):
    db.create_booking(room["resource_id"], student_id, date.today().isoformat(), "10:00", "12:00", "Study")
    bid = _mine(room)["booking_id"]
    assert db.check_in(bid, "10:02") is True
    assert db.get_booking(bid)["checked_in"] == "10:02"
    assert db.check_in(bid, "10:30") is False                      # already checked in
    assert db.get_booking(bid)["checked_in"] == "10:02"


def test_checking_out_early_frees_the_resource_and_keeps_what_was_booked(room, student_id):
    today = date.today().isoformat()
    db.create_booking(room["resource_id"], student_id, today, "10:00", "12:00", "Study")
    bid = _mine(room)["booking_id"]
    assert db.has_clash(room["resource_id"], today, "11:30", "12:00") is True
    db.check_in(bid, "10:02")
    assert db.check_out(bid, "11:07", new_end="11:07") is True
    b = db.get_booking(bid)
    assert (b["status"], b["end_time"], b["booked_end"], b["checked_out"]) == ("completed", "11:07", "12:00", "11:07")
    # the rest of the slot can now be booked by someone else
    assert db.has_clash(room["resource_id"], today, "11:30", "12:00") is False
    assert db.create_booking(room["resource_id"], student_id, today, "11:30", "12:00", "Next person") is True
    assert db.check_out(bid, "11:20", new_end="11:20") is False     # cannot check out twice


def test_check_out_without_checking_in_is_refused(room, student_id):
    db.create_booking(room["resource_id"], student_id, date.today().isoformat(), "10:00", "12:00", "Study")
    bid = _mine(room)["booking_id"]
    assert db.check_out(bid, "11:00", new_end="11:00") is False
    assert db.get_booking(bid)["status"] == "confirmed"


def test_reports_count_check_ins_and_the_time_handed_back(room, student_id):
    before = analytics.kpis()
    db.create_booking(room["resource_id"], student_id, date.today().isoformat(), "10:00", "12:00", "Study")
    bid = _mine(room)["booking_id"]
    db.check_in(bid, "10:02")
    db.check_out(bid, "11:30", new_end="11:30")
    after = analytics.kpis()
    assert after["checked_in"] == before["checked_in"] + 1
    assert after["left_early"] == before["left_early"] + 1
    assert after["hours_handed_back"] == round(before["hours_handed_back"] + 0.5, 1)
    assert after["booked_hours"] == round(before["booked_hours"] + 1.5, 1)     # only the time actually used


# ---------------- blocks: an admin taking a resource out of use ----------------
def test_a_block_reserves_the_slot_like_a_booking(room, student_id):
    assert db.create_booking(room["resource_id"], student_id, TOMORROW, "09:00", "17:00", "Maintenance",
                             status="blocked") is True
    assert db.has_clash(room["resource_id"], TOMORROW, "12:00", "13:00") is True
    assert room["resource_id"] in db.booked_resource_ids(TOMORROW, "12:00", "13:00")
    # The database's own rule refuses a booking on top of a block.
    assert db.create_booking(room["resource_id"], student_id, TOMORROW, "12:00", "13:00", "Sneaky") is False
    slot = db.slots_on(TOMORROW)[room["resource_id"]][0]
    assert slot["blocked"] is True and slot["purpose"] == "Maintenance"
    assert [b["purpose"] for b in db.list_blocks() if b["resource_id"] == room["resource_id"]] == ["Maintenance"]
    # The booking form names it as out of use, not as booked by someone.
    assert db.blocked_resources(TOMORROW, "12:00", "13:00")[room["resource_id"]] == "Maintenance"
    assert room["resource_id"] not in db.blocked_resources(TOMORROW, "17:00", "18:00")


def test_a_block_is_not_counted_as_demand(room, student_id):
    usage = lambda: {u["resource_name"]: u["bookings"] for u in analytics.resource_usage(30)}["Pytest Room"]
    by_type = lambda: {t["label"]: t["value"] for t in analytics.bookings_by_type()}.get("Study Room", 0)
    before = (usage(), by_type())
    db.create_booking(room["resource_id"], student_id, date.today().isoformat(), "00:00", "00:30",
                      "Exam", status="blocked")
    assert (usage(), by_type()) == before


# ---------------- changing a booking, and the activity log ----------------
def test_update_booking_moves_it_and_frees_the_old_slot(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "09:00", "10:00", "Before")
    bid = [b for b in db.list_bookings(upcoming=True) if b["resource_id"] == room["resource_id"]][0]["booking_id"]
    # Its own slot does not count as taken while it is being edited.
    assert room["resource_id"] not in db.booked_resource_ids(TOMORROW, "09:00", "10:00", exclude_id=bid)
    assert db.count_mine_on(student_id, room["resource_id"], TOMORROW, exclude_id=bid) == 0
    assert db.update_booking(bid, room["resource_id"], TOMORROW, "13:00", "14:00", "After") is True
    assert db.has_clash(room["resource_id"], TOMORROW, "09:00", "10:00") is False
    assert db.get_booking(bid)["start_time"] == "13:00" and db.get_booking(bid)["purpose"] == "After"


def test_update_booking_refuses_a_taken_slot(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "09:00", "10:00", "Mine")
    db.create_booking(room["resource_id"], student_id, TOMORROW, "11:00", "12:00", "Other")
    first = [b for b in db.list_bookings(upcoming=True) if b["purpose"] == "Mine"][0]["booking_id"]
    assert db.update_booking(first, room["resource_id"], TOMORROW, "11:30", "12:30", "Mine") is False


def test_activity_log_records_and_filters(temp_db, student_id):
    db.log_activity(student_id, "booking.created", "Pytest Room · test entry")
    db.log_activity(student_id, "signin.ok", "Signed in as student")
    mine = db.list_activity(kind="booking", search="Pytest Room")
    assert mine and mine[0]["details"] == "Pytest Room · test entry" and mine[0]["action"] == "booking.created"
    assert all(a["action"].startswith("signin") for a in db.list_activity(kind="signin", limit=5))


# ---------------- waitlist ----------------
@pytest.fixture
def other_id(temp_db, student_id):
    """A second person (any profile that is not the student)."""
    row = db._run("SELECT user_id::text AS user_id FROM profiles WHERE user_id::text <> %s LIMIT 1",
                  (student_id,), fetch="one")
    if not row:
        pytest.skip("Needs a second profile. Run db/seed.py first.")
    return row["user_id"]


def test_waitlist_queue_order_and_no_duplicates(room, student_id, other_id):
    first = db.join_waitlist(room["resource_id"], other_id, TOMORROW, "10:00", "12:00", "Revision")
    second = db.join_waitlist(room["resource_id"], student_id, TOMORROW, "11:00", "12:00", "")
    assert first and second
    assert db.get_wait(first)["position"] == 1 and db.get_wait(second)["position"] == 2
    # Joining again for an overlapping slot does nothing.
    assert db.join_waitlist(room["resource_id"], other_id, TOMORROW, "11:00", "11:30") is None
    assert db.count_waits(other_id) >= 1


def test_freed_slot_is_offered_to_the_first_person_then_claimed(room, student_id, other_id):
    import main
    db.create_booking(room["resource_id"], student_id, TOMORROW, "10:00", "12:00", "Holding it")
    held = [b for b in db.list_bookings(upcoming=True) if b["resource_id"] == room["resource_id"]][0]
    wid = db.join_waitlist(room["resource_id"], other_id, TOMORROW, "10:00", "12:00", "Group work")
    main._offer_freed(room["resource_id"], TOMORROW)
    assert db.get_wait(wid)["status"] == "waiting"            # still booked, so nothing to offer
    db.set_booking_status(held["booking_id"], "cancelled")
    main._offer_freed(room["resource_id"], TOMORROW)
    offered = db.get_wait(wid)
    assert offered["status"] == "offered" and 14 <= offered["minutes_left"] <= 15
    assert [o["wait_id"] for o in db.offers_for(other_id)] == [wid]
    # Only one live offer for the same slot at a time.
    later = db.join_waitlist(room["resource_id"], student_id, TOMORROW, "10:00", "12:00")
    main._offer_freed(room["resource_id"], TOMORROW)
    assert db.get_wait(later)["status"] == "waiting"


def test_unclaimed_offer_expires_and_passes_on(room, student_id, other_id):
    import main
    first = db.join_waitlist(room["resource_id"], other_id, TOMORROW, "10:00", "12:00")
    second = db.join_waitlist(room["resource_id"], student_id, TOMORROW, "10:00", "12:00")
    main._offer_freed(room["resource_id"], TOMORROW)          # free from the start: offered to the first
    assert db.get_wait(first)["status"] == "offered"
    db._run("UPDATE waitlist SET offer_expires = now() - interval '1 minute' WHERE wait_id = %s", (first,))
    main._refresh_waitlist()
    assert db.get_wait(first)["status"] == "expired"
    assert db.get_wait(second)["status"] == "offered"


def test_waitlist_demand_counts_queues(room, student_id):
    db.join_waitlist(room["resource_id"], student_id, TOMORROW, "10:00", "12:00")
    assert any(d["label"] == "Pytest Room" and d["value"] == 1 for d in db.waitlist_demand(limit=100))


def test_checking_in_early_moves_the_start_and_keeps_the_original(room, student_id):
    db.create_booking(room["resource_id"], student_id, TOMORROW, "13:00", "14:00", "Early bird")
    bid = [b for b in db.list_bookings(upcoming=True) if b["purpose"] == "Early bird"][0]["booking_id"]
    assert db.check_in(bid, "12:48", new_start="12:48") is True
    b = db.get_booking(bid)
    assert (b["start_time"], b["booked_start"], b["checked_in"]) == ("12:48", "13:00", "12:48")
    assert db.has_clash(room["resource_id"], TOMORROW, "12:50", "12:55") is True     # the gap is now taken


# ---------------- no-shows ----------------
def _at(hhmm, day=None):
    from datetime import datetime as dt
    d = day or date.today()
    h, m = hhmm.split(":")
    return dt(d.year, d.month, d.day, int(h), int(m))


def _booking_id(purpose):
    return [b for b in db.list_bookings(upcoming=None) if b["purpose"] == purpose][0]["booking_id"]


def test_nobody_checked_in_after_fifteen_minutes_frees_the_rest(room, student_id):
    today = date.today().isoformat()
    db.create_booking(room["resource_id"], student_id, today, "10:00", "12:00", "Missed it")
    assert [r for r in db.release_no_shows(now=_at("10:14"))
            if r["resource_id"] == room["resource_id"]] == []                   # still within 15 minutes
    released = [r for r in db.release_no_shows(now=_at("10:16")) if r["resource_id"] == room["resource_id"]]
    assert len(released) == 1 and released[0]["end_time"] == "10:16" and released[0]["booked_until"] == "12:00"
    b = db.get_booking(_booking_id("Missed it"))
    assert (b["status"], b["end_time"], b["booked_end"]) == ("no_show", "10:16", "12:00")
    assert db.has_clash(room["resource_id"], today, "10:30", "12:00") is False     # free for someone else


def test_a_checked_in_booking_is_never_released(room, student_id):
    today = date.today().isoformat()
    db.create_booking(room["resource_id"], student_id, today, "10:00", "12:00", "Here on time")
    db.check_in(_booking_id("Here on time"), "10:05")
    db.release_no_shows(now=_at("11:00"))
    assert db.get_booking(_booking_id("Here on time"))["status"] == "confirmed"


def test_a_finished_booking_nobody_came_to_keeps_its_times(room, student_id):
    today = date.today().isoformat()
    db.create_booking(room["resource_id"], student_id, today, "09:00", "10:00", "Never came")
    db.release_no_shows(now=_at("11:00"))
    b = db.get_booking(_booking_id("Never came"))
    assert (b["status"], b["end_time"], b["booked_end"]) == ("no_show", "10:00", None)


def test_admin_can_mark_a_started_booking_as_a_no_show(room, student_id):
    today = date.today().isoformat()
    db.create_booking(room["resource_id"], student_id, today, "10:00", "12:00", "Marked by hand")
    bid = _booking_id("Marked by hand")
    assert db.mark_no_show(bid, now=_at("09:59")) is None                  # has not started yet
    row = db.mark_no_show(bid, now=_at("10:05"))
    assert row and row["end_time"] == "10:05" and row["resource_name"] == "Pytest Room"
    assert db.mark_no_show(bid, now=_at("10:06")) is None                  # only once


def test_old_activity_is_deleted_on_schedule(temp_db, student_id):
    """Sign-ins go after 90 days, everything else after a year (all inside the test's transaction)."""
    for action, days in (("signin.ok", 100), ("signin.ok", 10), ("booking.created", 100), ("booking.created", 400)):
        db._run("INSERT INTO activity_log (actor_id, action, details, at) VALUES (%s, %s, %s, now() - make_interval(days => %s))",
                (student_id, action, f"pytest-retention-{days}", days))
    db.purge_old_activity()
    left = {(a["action"], a["details"]) for a in db.list_activity(search="pytest-retention", limit=50,
                                                                  exclude_actions=None)}
    assert left == {("signin.ok", "pytest-retention-10"), ("booking.created", "pytest-retention-100")}
