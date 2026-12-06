"""Sign-in and permissions, tested through the real routes.

The database and the Supabase sign-in service are replaced with small
stand-ins, so these tests need no network and change no data.
"""
from datetime import date, timedelta
from urllib.parse import unquote_plus

import pytest
import types
from starlette.testclient import TestClient

import main
import ui

STUDENT = {"user_id": "student-1", "university_id": "U1", "first_name": "Alex", "last_name": "Chen",
           "role": "student", "department": "Computer Science", "course": "MSc"}
STAFF = {"user_id": "staff-1", "university_id": "S1", "first_name": "Sam", "last_name": "Okafor",
         "role": "staff", "department": "Library and Learning Resources", "course": None}
ADMIN = {"user_id": "admin-1", "university_id": "A1", "first_name": "Jordan", "last_name": "Patel",
         "role": "admin", "department": "Library and Learning Resources", "course": None}
NO_ADMIN = "Only an admin can do that."
TOMORROW = (date.today() + timedelta(days=1)).isoformat()


@pytest.fixture(autouse=True)
def activity(monkeypatch):
    """Record what would go in the activity log instead of writing to the database."""
    log = Recorder()
    monkeypatch.setattr(main, "log_activity", log)
    # Freeing a slot offers it to the waitlist, which is database work: record it instead.
    monkeypatch.setattr(main, "_freed", Recorder())
    monkeypatch.setattr(main, "_refresh_waitlist", Recorder())
    monkeypatch.setattr(main, "_sweep_no_shows", Recorder())
    monkeypatch.setattr(main, "my_waitlist", lambda *a, **kw: [])
    monkeypatch.setattr(main, "offers_for", lambda user_id: [])
    # Database reads the Requests page and the menu badge make.
    monkeypatch.setattr(main, "booking_records", lambda ids: {})
    monkeypatch.setattr(main, "count_all_pending", lambda: 0)
    main._signin_failures.clear()                                   # wrong-password counts start fresh
    main._checkin_failures.clear()                                  # and so do wrong room codes
    monkeypatch.setattr(main, "activity_today", lambda: {"made": 0, "cancelled": 0, "decisions": 0, "security": 0})
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])         # holds nothing else, unless a test says so
    main._offers_cache.clear()
    return log


@pytest.fixture
def client():
    return TestClient(main.app, follow_redirects=False, raise_server_exceptions=False)


@pytest.fixture
def sign_in_as(client, monkeypatch):
    def _sign_in(profile):
        monkeypatch.setattr(main.auth, "sign_in", lambda email, password: {"user_id": profile["user_id"],
                                                                           "access_token": "token"})
        monkeypatch.setattr(main, "get_profile", lambda user_id: profile)
        r = client.post("/signin", data={"email": "someone@example.com", "password": "pw"})
        assert r.status_code == 303 and r.headers["location"] == "/"
    return _sign_in


def where(response):
    """The redirect target, with the message decoded so it can be read."""
    assert response.status_code == 303
    return unquote_plus(response.headers["location"])


class Recorder:
    """Stands in for a database function and remembers how it was called."""
    def __init__(self, result=None):
        self.calls, self.kwargs, self.result = [], [], result

    def __call__(self, *args, **kwargs):
        self.calls.append(args)
        self.kwargs.append(kwargs)
        return self.result


# ---------------- signing in ----------------
@pytest.mark.parametrize("path", ["/", "/bookings", "/resources", "/availability", "/reports", "/account"])
def test_signed_out_visitor_is_sent_to_sign_in(client, path):
    assert where(client.get(path)).startswith("/signin?next=")


def test_wrong_password_and_unknown_email_give_the_same_message(client, monkeypatch):
    # Wrong password: Supabase says no.
    monkeypatch.setattr(main.auth, "sign_in", lambda e, p: None)
    wrong_password = where(client.post("/signin", data={"email": "a@example.com", "password": "x"}))
    # Password accepted, but there is no profile for this person.
    monkeypatch.setattr(main.auth, "sign_in", lambda e, p: {"user_id": "ghost", "access_token": "t"})
    monkeypatch.setattr(main, "get_profile", lambda user_id: None)
    no_profile = where(client.post("/signin", data={"email": "a@example.com", "password": "x"}))

    assert "Email or password is incorrect." in wrong_password
    assert wrong_password == no_profile


def test_sign_in_never_redirects_to_another_site(client, monkeypatch):
    monkeypatch.setattr(main.auth, "sign_in", lambda e, p: {"user_id": "student-1", "access_token": "t"})
    monkeypatch.setattr(main, "get_profile", lambda user_id: STUDENT)
    r = client.post("/signin", data={"email": "a@example.com", "password": "x", "next": "//evil.example"})
    assert where(r) == "/"


def test_sign_in_service_down_shows_a_friendly_message(client, monkeypatch):
    def down(email, password):
        raise main.auth.AuthUnavailable("offline")
    monkeypatch.setattr(main.auth, "sign_in", down)
    assert "unavailable" in where(client.post("/signin", data={"email": "a@example.com", "password": "x"}))


def test_sign_out_ends_the_session(client, sign_in_as):
    sign_in_as(STUDENT)
    client.post("/signout")
    assert where(client.get("/bookings")).startswith("/signin")


# ---------------- only admins see the analytics ----------------
@pytest.mark.parametrize("who", [STUDENT, STAFF])
def test_students_and_staff_cannot_open_reports(client, sign_in_as, who):
    sign_in_as(who)
    assert NO_ADMIN in where(client.get("/reports"))


@pytest.mark.parametrize("path", ["/reports/week/2026-11-23", "/reports/hour/10", "/reports/month/2026-12",
                                  "/reports/jump?d=2026-12-08", "/reports/busiest?days=7&which=weekends",
                                  "/reports/type?name=Study+Room", "/reports/building?name=Library"])
@pytest.mark.parametrize("who", [STUDENT, STAFF])
def test_students_and_staff_cannot_open_a_report_breakdown(client, sign_in_as, path, who):
    sign_in_as(who)
    assert where(client.get(path)).startswith("/?msg=")


def test_jump_to_a_date_opens_that_week_or_month(client, sign_in_as):
    sign_in_as(ADMIN)
    assert where(client.get("/reports/jump?d=2026-12-08")) == "/reports/week/2026-12-08"
    assert where(client.get("/reports/jump?d=2026-12-08&view=month")) == "/reports/month/2026-12"
    assert "valid date" in where(client.get("/reports/jump?d=someday"))


@pytest.mark.parametrize("path", ["/reports/week/not-a-date", "/reports/hour/24", "/reports/hour/abc",
                                  "/reports/building?name=", "/reports/month/2026-13", "/reports/month/soon"])
def test_nonsense_breakdown_addresses_go_back_to_reports(client, sign_in_as, path):
    sign_in_as(ADMIN)
    assert "could not be found" in where(client.get(path))


@pytest.mark.parametrize("who", [STUDENT, STAFF])
def test_only_admins_create_edit_or_delete_resources(client, sign_in_as, monkeypatch, who):
    sign_in_as(who)
    created, updated, deleted = Recorder(), Recorder(), Recorder(True)
    monkeypatch.setattr(main, "create_resource", created)
    monkeypatch.setattr(main, "update_resource", updated)
    monkeypatch.setattr(main, "delete_resource", deleted)
    form = {"resource_name": "Sneaky Room", "resource_type": "Study Room", "capacity": "4"}

    assert NO_ADMIN in where(client.get("/resources/new"))
    assert NO_ADMIN in where(client.post("/resources/new", data=form))
    assert NO_ADMIN in where(client.post("/resources/1/edit", data=form))
    assert NO_ADMIN in where(client.post("/resources/1/delete"))
    assert created.calls == updated.calls == deleted.calls == []


# ---------------- changing a booking's status ----------------
def booking(owner, status="confirmed"):
    return {"booking_id": 7, "user_id": owner, "status": status, "resource_id": 3,
            "resource_name": "Camera Kit 1", "user_name": "Alex Chen",
            "booking_date": TOMORROW, "start_time": "10:00", "end_time": "12:00"}


def test_student_can_cancel_their_own_booking(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "Booking cancelled." in where(client.post("/bookings/7/status?to=cancelled"))
    assert changed.calls == [(7, "cancelled")]


def test_student_cannot_cancel_someone_elses_booking(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("someone-else"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "only cancel your own" in where(client.post("/bookings/7/status?to=cancelled"))
    assert changed.calls == []


def test_student_cannot_mark_a_booking_completed(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "only cancel your own" in where(client.post("/bookings/7/status?to=completed"))
    assert changed.calls == []


def test_staff_cannot_cancel_someone_elses_booking(client, sign_in_as, monkeypatch):
    # The stakeholder's fairness point: staff no longer act as admins.
    sign_in_as(STAFF)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "only cancel your own" in where(client.post("/bookings/7/status?to=cancelled"))
    assert "only cancel your own" in where(client.post("/bookings/7/status?to=completed"))
    assert changed.calls == []


def test_staff_can_cancel_their_own_booking(client, sign_in_as, monkeypatch):
    sign_in_as(STAFF)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("staff-1"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "Booking cancelled." in where(client.post("/bookings/7/status?to=cancelled"))


def test_admin_can_complete_any_booking(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "Booking marked completed." in where(client.post("/bookings/7/status?to=completed"))
    assert changed.calls == [(7, "completed")]


def test_unknown_status_is_refused(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "not a valid booking status" in where(client.post("/bookings/7/status?to=deleted"))
    assert changed.calls == []


# ---------------- making a booking ----------------
@pytest.fixture
def booking_form(sign_in_as, monkeypatch):
    """Signed in as a student, with one bookable resource and nothing booked."""
    sign_in_as(STUDENT)
    created = Recorder(True)
    monkeypatch.setattr(main, "get_resource", lambda rid: ROOM)
    monkeypatch.setattr(main, "has_clash", lambda *a: False)
    monkeypatch.setattr(main, "create_booking", created)
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])       # holds nothing else at that time
    monkeypatch.setattr(main, "count_pending", lambda user_id: 0)
    monkeypatch.setattr(main, "count_mine_on", lambda *a: 0)      # nothing else booked that day
    return created


# A study room in the library (open 24 hours, up to 4 hours, open to every department).
ROOM = {"resource_id": 3, "resource_name": "Study Room A", "is_active": True,
        "resource_type": "Study Room", "department": "Library and Learning Resources"}
# A camera owned by Media and Communication (09:00-21:00, up to 2 hours, once a day).
CAMERA = {"resource_id": 3, "resource_name": "Camera Kit 1", "is_active": True,
          "resource_type": "Specialist Equipment", "department": "Media and Communication"}
LAB = {**CAMERA, "resource_name": "AI Lab 1", "resource_type": "Computer Lab",
       "department": "Computer Science"}


def test_booking_is_saved_under_the_signed_in_person(client, booking_form):
    r = client.post("/bookings/new", data={"resource_id": "3", "booking_date": TOMORROW,
                                           "start_time": "10:00", "end_time": "12:00", "purpose": "Study"})
    assert "Booking confirmed." in where(r)
    assert booking_form.calls == [(3, "student-1", TOMORROW, "10:00", "12:00", "Study")]


def test_booking_in_the_past_is_not_saved(client, booking_form):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    r = client.post("/bookings/new", data={"resource_id": "3", "booking_date": yesterday,
                                           "start_time": "10:00", "end_time": "12:00"})
    assert "cannot be in the past" in where(r)
    assert booking_form.calls == []


def test_clashing_booking_is_not_saved(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "has_clash", lambda *a: True)
    r = client.post("/bookings/new", data={"resource_id": "3", "booking_date": TOMORROW,
                                           "start_time": "10:00", "end_time": "12:00"})
    assert "already booked" in where(r)
    assert booking_form.calls == []


def test_inactive_resource_cannot_be_booked(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: {**ROOM, "is_active": False})
    r = client.post("/bookings/new", data={"resource_id": "3", "booking_date": TOMORROW,
                                           "start_time": "10:00", "end_time": "12:00"})
    assert "not available to book" in where(r)
    assert booking_form.calls == []


# ---------------- one person, several resources at the same time ----------------
HELD = {"booking_id": 1, "resource_id": 9, "resource_name": "Study Room A", "status": "confirmed",
        "start_time": "09:00", "end_time": "14:00"}
SECOND = {"resource_id": "3", "booking_date": TOMORROW, "start_time": "10:00", "end_time": "12:00"}


def test_ordinary_booking_is_confirmed_straight_away(client, booking_form):
    client.post("/bookings/new", data={**SECOND, "purpose": "Study"})
    assert booking_form.kwargs == [{"status": "confirmed"}]


def test_second_resource_at_the_same_time_becomes_a_request(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [HELD])
    r = client.post("/bookings/new", data={**SECOND, "purpose": "Filming in the study room"})
    assert "Request sent" in where(r) and "Study Room A 09:00–14:00" in where(r)
    assert booking_form.kwargs == [{"status": "pending"}]


def test_a_request_must_say_why(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [HELD])
    r = client.post("/bookings/new", data={**SECOND, "purpose": "  "})
    assert "say in Purpose why you need both" in where(r)
    assert booking_form.calls == []


def test_same_resource_cannot_be_requested_twice(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [{**HELD, "resource_id": 3, "status": "pending"}])
    r = client.post("/bookings/new", data={**SECOND, "purpose": "Again"})
    assert "already booked or requested this resource" in where(r)
    assert booking_form.calls == []


def test_requests_are_capped_so_nobody_can_queue_for_everything(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [HELD])
    monkeypatch.setattr(main, "count_pending", lambda user_id: main.MAX_PENDING_REQUESTS)
    r = client.post("/bookings/new", data={**SECOND, "purpose": "One more"})
    assert "requests awaiting approval" in where(r)
    assert booking_form.calls == []


def test_staff_follow_the_one_at_a_time_rule_too(client, booking_form, sign_in_as, monkeypatch):
    sign_in_as(STAFF)
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [HELD])
    r = client.post("/bookings/new", data={**SECOND, "purpose": "Open day"})
    assert "Request sent" in where(r)
    assert booking_form.kwargs == [{"status": "pending"}]


def test_admins_do_not_book(client, booking_form, sign_in_as):
    # The admin oversees bookings; they block resources rather than book them.
    sign_in_as(ADMIN)
    assert where(client.get("/bookings/new?resource_id=3")).startswith("/blocks/new?resource_id=3")
    r = client.post("/bookings/new", data={**SECOND, "purpose": "Open day"})
    assert "Admins do not make bookings" in where(r)
    assert booking_form.calls == []


# ---------------- admins blocking a resource ----------------
BLOCK = {"rid": "3", "booking_date": TOMORROW, "start_time": "08:00", "end_time": "18:00",
         "reason": "Maintenance", "details": "Projector repair"}
BLOCK_ROOM = {**ROOM, "building": "Library", "room_code": "LIB-101", "capacity": 6, "notes": "", "icon": "",
              "features": ""}


@pytest.fixture
def blocking(monkeypatch, booking_form):
    """One room, nothing in the way, and the reads the block form makes."""
    in_way = []
    monkeypatch.setattr(main, "list_resources", lambda **kw: [BLOCK_ROOM])
    monkeypatch.setattr(main, "bookings_in_the_way_many", lambda *a: in_way)
    monkeypatch.setattr(main, "booked_resource_ids", lambda *a, **kw: set())
    monkeypatch.setattr(main, "blocked_resources", lambda *a, **kw: {})
    booking_form.in_way = in_way
    return booking_form


def test_admin_can_block_a_resource(client, blocking, sign_in_as):
    sign_in_as(ADMIN)
    r = client.post("/blocks/new", data=BLOCK)
    assert "Study Room A blocked 08:00–18:00" in where(r)
    assert blocking.calls == [(3, "admin-1", TOMORROW, "08:00", "18:00", "Maintenance: Projector repair")]
    assert blocking.kwargs == [{"status": "blocked"}]


def test_block_ignores_opening_hours_and_length_limits(client, blocking, sign_in_as):
    sign_in_as(ADMIN)
    r = client.post("/blocks/new", data={**BLOCK, "start_time": "00:00", "end_time": "24:00", "details": ""})
    assert "blocked 00:00–24:00" in where(r)
    assert blocking.calls[0][-1] == "Maintenance"


def test_cannot_block_over_another_block(client, blocking, sign_in_as):
    sign_in_as(ADMIN)
    blocking.in_way.append({**booking("admin-1", "blocked"), "university_id": "A1"})
    r = client.post("/blocks/new", data=BLOCK)
    assert r.status_code == 200 and "already blocked" in r.text
    assert blocking.calls == []


def test_blocking_a_booked_room_asks_first_then_cancels_with_the_reason(client, blocking, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    blocking.in_way.append({**booking("student-1"), "university_id": "U1"})
    changed = Recorder()
    monkeypatch.setattr(main, "set_booking_status", changed)
    r = client.post("/blocks/new", data=BLOCK)
    assert "This cancels 1 booking" in r.text and "Alex Chen" in r.text      # shown first
    assert blocking.calls == [] and changed.calls == []                      # nothing done yet
    r = client.post("/blocks/new", data={**BLOCK, "confirm": "1"})
    assert changed.calls == [(7, "cancelled")]
    assert changed.kwargs == [{"note": "Cancelled by an admin: Maintenance: Projector repair"}]
    assert len(blocking.calls) == 1 and "1 booking cancelled" in where(r)


def test_block_needs_a_known_reason(client, blocking, sign_in_as):
    sign_in_as(ADMIN)
    r = client.post("/blocks/new", data={**BLOCK, "reason": "Because"})
    assert "Choose a reason" in r.text and blocking.calls == []


def test_other_needs_details(client, blocking, sign_in_as):
    sign_in_as(ADMIN)
    r = client.post("/blocks/new", data={**BLOCK, "reason": "Other", "details": ""})
    assert "with Other, the details are what everyone sees" in r.text and blocking.calls == []


def test_a_block_can_repeat_and_cover_several_rooms(client, blocking, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_resources", lambda **kw: [BLOCK_ROOM, {**BLOCK_ROOM, "resource_id": 4,
                                                                         "resource_name": "Study Room B"}])
    until = (date.today() + timedelta(days=15)).isoformat()
    client.post("/blocks/new", data={**BLOCK, "rid": ["3", "4"], "repeat": "weekly", "until": until})
    days = {c[2] for c in blocking.calls}
    assert len(blocking.calls) == 6 and len(days) == 3          # 2 rooms x 3 weeks


def test_block_dates():
    d = date(2026, 12, 7)
    assert main._block_dates(d.isoformat(), "", "") == ["2026-12-07"]
    assert main._block_dates(d.isoformat(), "daily", "2026-12-09") == ["2026-12-07", "2026-12-08", "2026-12-09"]
    assert main._block_dates(d.isoformat(), "weekly", "2026-12-21") == ["2026-12-07", "2026-12-14", "2026-12-21"]
    assert len(main._block_dates(d.isoformat(), "daily", "2027-12-31")) == main.MAX_BLOCK_DAYS


def test_editing_a_block_refuses_to_run_over_bookings(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "get_booking", lambda bid: {**booking("admin-1", "blocked"), "purpose": "Exam",
                                                          "building": "", "room_code": ""})
    monkeypatch.setattr(main, "bookings_in_the_way", lambda *a, **kw: [booking("student-1")])
    saved = Recorder(True)
    monkeypatch.setattr(main, "update_block", saved)
    r = client.post("/blocks/7/edit", data={"booking_date": TOMORROW, "start_time": "09:00", "end_time": "13:00",
                                            "reason": "Exam", "details": ""})
    assert "overlaps 1 booking" in where(r) and saved.calls == []
    monkeypatch.setattr(main, "bookings_in_the_way", lambda *a, **kw: [])
    r = client.post("/blocks/7/edit", data={"booking_date": TOMORROW, "start_time": "09:00", "end_time": "13:00",
                                            "reason": "Exam", "details": "MSc"})
    assert "Block updated" in where(r) and saved.calls == [(7, TOMORROW, "09:00", "13:00", "Exam: MSc")]


@pytest.mark.parametrize("who", [STUDENT, STAFF])
def test_only_admins_can_block(client, booking_form, sign_in_as, who):
    sign_in_as(who)
    assert NO_ADMIN in where(client.get("/blocks/new"))
    assert NO_ADMIN in where(client.post("/blocks/new", data=BLOCK))
    assert booking_form.calls == []


def test_admin_can_remove_a_block(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("admin-1", "blocked"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "Block removed." in where(client.post("/bookings/7/status?to=cancelled"))
    assert changed.calls == [(7, "cancelled")]


def test_staff_cannot_remove_a_block(client, sign_in_as, monkeypatch):
    sign_in_as(STAFF)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("admin-1", "blocked"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "Only an admin can remove a block." in where(client.post("/bookings/7/status?to=cancelled"))
    assert changed.calls == []


def test_a_booking_cannot_be_turned_into_a_block(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "not a valid booking status" in where(client.post("/bookings/7/status?to=blocked"))
    assert changed.calls == []


# ---------------- rules for each kind of resource ----------------
def test_specialist_equipment_cannot_be_booked_outside_its_hours(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: LAB)
    r = client.post("/bookings/new", data={**SECOND, "start_time": "22:00", "end_time": "23:00",
                                           "purpose": "Late"})
    assert "opening hours (08:00–22:00)" in where(r)
    assert booking_form.calls == []


def test_booking_longer_than_the_types_limit_is_refused(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: LAB)
    r = client.post("/bookings/new", data={**SECOND, "start_time": "09:00", "end_time": "15:00",
                                           "purpose": "All day"})
    assert "up to 2 hours at a time" in where(r)
    assert booking_form.calls == []


def test_daily_limit_per_resource(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: LAB)
    monkeypatch.setattr(main, "count_mine_on", lambda *a: 1)
    r = client.post("/bookings/new", data={**SECOND, "purpose": "Again"})
    assert "once a day" in where(r)
    assert booking_form.calls == []


def test_study_room_has_no_closing_time(client, booking_form):
    r = client.post("/bookings/new", data={**SECOND, "start_time": "22:00", "end_time": "24:00",
                                           "purpose": "Late revision"})
    assert "Booking confirmed." in where(r)


# ---------------- booking outside your own department ----------------
def test_another_departments_resource_becomes_a_request(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: CAMERA)
    r = client.post("/bookings/new", data={**SECOND, "purpose": "Filming for my dissertation"})
    assert "Request sent" in where(r) and "belongs to Media and Communication" in where(r)
    assert booking_form.kwargs == [{"status": "pending"}]


def test_another_departments_resource_needs_a_reason(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: CAMERA)
    r = client.post("/bookings/new", data={**SECOND, "purpose": ""})
    assert "say in Purpose why you need it" in where(r)
    assert booking_form.calls == []


def test_own_departments_resource_is_confirmed(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: LAB)     # the student is in Computer Science
    r = client.post("/bookings/new", data={**SECOND, "purpose": "Coursework"})
    assert "Booking confirmed." in where(r)


@pytest.mark.parametrize("who", [STUDENT, STAFF])
def test_only_an_admin_can_approve_a_request(client, sign_in_as, monkeypatch, who):
    sign_in_as(who)
    approved, changed = Recorder(True), Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1", "pending"))
    monkeypatch.setattr(main, "approve_booking", approved)
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "only cancel your own" in where(client.post("/bookings/7/status?to=confirmed"))
    assert approved.calls == changed.calls == []


def test_student_can_withdraw_their_own_request(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1", "pending"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "Request withdrawn." in where(client.post("/bookings/7/status?to=cancelled"))
    assert changed.calls == [(7, "cancelled")]


def test_admin_can_approve_a_request(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    approved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1", "pending"))
    monkeypatch.setattr(main, "approve_booking", approved)
    assert "Request approved." in where(client.post("/bookings/7/status?to=confirmed"))
    assert approved.calls == [(7,)]


def test_approval_fails_if_someone_else_took_the_resource(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1", "pending"))
    monkeypatch.setattr(main, "approve_booking", lambda bid: False)
    assert "has since been booked by someone else" in where(client.post("/bookings/7/status?to=confirmed"))


def test_admin_can_decline_a_request(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1", "pending"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "Request declined." in where(client.post("/bookings/7/status?to=declined"))
    assert changed.calls == [(7, "declined")]


def test_an_ordinary_booking_cannot_be_approved_or_declined(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1", "confirmed"))
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "Only a request awaiting approval" in where(client.post("/bookings/7/status?to=declined"))
    assert changed.calls == []


# ---------------- checking in and out ----------------
def todays(owner, **changes):
    """A confirmed booking for today that covers the whole day, so check-in is always open."""
    return {**booking(owner), "booking_date": date.today().isoformat(), "start_time": "00:00",
            "end_time": "24:00", "checked_in": None, "checked_out": None, "booked_end": None, **changes}


def test_student_can_check_in_to_their_own_booking(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    saved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("student-1"))
    monkeypatch.setattr(main, "check_in", saved)
    assert "Checked in to Camera Kit 1" in where(client.post("/bookings/7/checkin", data={"code": room_code_now()}))
    assert saved.calls and saved.calls[0][0] == 7


@pytest.mark.parametrize("who", [STUDENT, STAFF])
def test_cannot_check_in_to_someone_elses_booking(client, sign_in_as, monkeypatch, who):
    sign_in_as(who)
    saved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("someone-else"))
    monkeypatch.setattr(main, "check_in", saved)
    assert "only check in and out of your own" in where(client.post("/bookings/7/checkin"))
    assert saved.calls == []


def test_admin_can_check_someone_in_at_the_desk(client, sign_in_as, monkeypatch):
    # At the desk an admin has seen the person, so no room code is needed.
    sign_in_as(ADMIN)
    saved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("student-1"))
    monkeypatch.setattr(main, "check_in", saved)
    assert "Checked in to Camera Kit 1" in where(client.post("/bookings/7/checkin"))


def test_checking_out_early_hands_the_rest_back(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    saved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("student-1", checked_in="00:01"))
    monkeypatch.setattr(main, "check_out", saved)
    message = where(client.post("/bookings/7/checkout", data={"back": "/"}))
    assert message.startswith("/?msg=Checked out of Camera Kit 1") and "now free for someone else" in message
    bid, clock, new_end = saved.calls[0]
    assert bid == 7 and new_end == clock                           # the booking ends when they left


def test_cannot_check_out_without_checking_in(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    saved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("student-1"))
    monkeypatch.setattr(main, "check_out", saved)
    assert "Check in first." in where(client.post("/bookings/7/checkout"))
    assert saved.calls == []


def test_check_in_never_redirects_somewhere_unexpected(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("student-1"))
    monkeypatch.setattr(main, "check_in", Recorder(True))
    r = client.post("/bookings/7/checkin", data={"back": "https://evil.example", "code": room_code_now()})
    assert where(r).startswith("/bookings?")


# ---------------- the room code at check-in ----------------
def room_code_now(rid=3):
    """The code showing on that resource's screen right now (resource 3 in these tests)."""
    return main.checkin_codes.room_code(main.CHECKIN_SECRET, rid)


def test_check_in_needs_the_room_code(client, sign_in_as, monkeypatch, activity):
    sign_in_as(STUDENT)
    saved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("student-1"))
    monkeypatch.setattr(main, "check_in", saved)
    wrong = f"{(int(room_code_now()) + 1) % 10000:04d}"
    for attempt in ("", "12a4", wrong):
        assert "That code is not right" in where(client.post("/bookings/7/checkin", data={"code": attempt}))
    assert saved.calls == []
    assert activity.calls[-1][1] == "booking.checkin_failed"


def test_another_rooms_code_does_not_work(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    saved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("student-1"))
    monkeypatch.setattr(main, "check_in", saved)
    other = room_code_now(rid=99)
    if other != room_code_now():                       # (they match about once in 10,000)
        client.post("/bookings/7/checkin", data={"code": other})
        assert saved.calls == []


def test_too_many_wrong_codes_locks_check_in(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    saved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("student-1"))
    monkeypatch.setattr(main, "check_in", saved)
    wrong = f"{(int(room_code_now()) + 5000) % 10000:04d}"
    for _ in range(main.CHECKIN_TRIES):
        client.post("/bookings/7/checkin", data={"code": wrong})
    # Even the right code is refused until the lock-out ends, so codes cannot be guessed.
    assert "Too many wrong codes" in where(client.post("/bookings/7/checkin", data={"code": room_code_now()}))
    assert saved.calls == []


def test_check_in_page_asks_for_the_code(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_booking", lambda bid: {**todays("student-1"), "building": "Media Centre",
                                                          "room_code": "MC-KIT1"})
    page = client.get("/bookings/7/checkin").text
    assert 'name="code"' in page and "4-digit code on the screen" in page


@pytest.mark.parametrize("who", [STUDENT])
def test_students_cannot_open_a_room_display(client, sign_in_as, who):
    sign_in_as(who)
    assert "Only staff and admins" in where(client.get("/resources/3/display"))
    assert "Only staff and admins" in where(client.get("/resources/3/code"))


def test_staff_can_open_the_room_display(client, sign_in_as, monkeypatch):
    sign_in_as(STAFF)
    monkeypatch.setattr(main, "get_resource", lambda rid: {**ROOM, "building": "Library", "room_code": "LIB-101"})
    monkeypatch.setattr(main, "slots_for", lambda rid, d: [])
    page = client.get("/resources/3/display").text
    assert "Check-in code" in page and "Study Room A" in page
    data = client.get("/resources/3/code").json()
    assert len(data["code"]) == 4 and data["code"].isdigit() and 1 <= data["left"] <= 20


def test_nonsense_form_values_do_not_crash(client, booking_form):
    r = client.post("/bookings/new", data={"resource_id": "abc", "booking_date": "soon",
                                           "start_time": "late", "end_time": ""})
    assert "not available to book" in where(r)
    assert booking_form.calls == []


# ---------------- when the database is down ----------------
def test_database_failure_shows_an_error_page_not_a_crash(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)

    def broken(*args, **kwargs):
        raise RuntimeError("connection refused: secret-host")
    monkeypatch.setattr(main, "list_bookings", broken)

    r = client.get("/bookings")
    assert r.status_code == 500
    assert "Something went wrong" in r.text
    assert "secret-host" not in r.text      # technical details stay in the server log


# ---------------- the week calendar ----------------
def _week_rows():
    today = date.today().isoformat()
    base = {"building": "Library", "room_code": "LIB-101", "resource_type": "Study Room",
            "booking_date": today, "checked_in": None, "checked_out": None, "booked_end": None,
            "university_id": "U9", "resource_department": "Library and Learning Resources",
            "user_department": "Computer Science"}
    return [
        {**base, "booking_id": 1, "resource_id": 3, "resource_name": "Study Room A", "user_id": "student-1",
         "user_name": "Alex Chen", "start_time": "22:00", "end_time": "23:00", "purpose": "My revision",
         "status": "confirmed"},
        {**base, "booking_id": 2, "resource_id": 3, "resource_name": "Study Room A", "user_id": "other-9",
         "user_name": "Secret Person", "start_time": "20:00", "end_time": "21:00", "purpose": "Private reason",
         "status": "confirmed"},
        {**base, "booking_id": 3, "resource_id": 3, "resource_name": "Study Room A", "user_id": "other-9",
         "user_name": "Secret Person", "start_time": "18:00", "end_time": "19:00", "purpose": "Hidden request",
         "status": "pending"},
        {**base, "booking_id": 4, "resource_id": 3, "resource_name": "Study Room A", "user_id": "admin-1",
         "user_name": "Jordan Patel", "start_time": "06:00", "end_time": "07:00", "purpose": "Maintenance",
         "status": "blocked"},
    ]


@pytest.fixture
def week(monkeypatch):
    room = {**ROOM, "building": "Library", "room_code": "LIB-101", "capacity": 6, "notes": "", "icon": "",
            "department_id": 1}
    monkeypatch.setattr(main, "list_resources", lambda **kw: [room])
    monkeypatch.setattr(main, "bookings_between", lambda first, last: _week_rows())
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])


def test_students_see_others_bookings_without_names(client, sign_in_as, week):
    sign_in_as(STUDENT)
    page = client.get(f"/book?view=week&rid={ROOM['resource_id']}").text
    assert "Secret Person" not in page and "Private reason" not in page
    assert "Booked" in page and "My revision" in page           # their own booking in full
    assert "Hidden request" not in page                          # someone else's request is not shown
    assert "Maintenance" in page                                 # a block says why to everyone


def test_staff_see_who_booked_but_not_others_requests(client, sign_in_as, week):
    sign_in_as(STAFF)
    page = client.get(f"/book?view=week&rid={ROOM['resource_id']}").text
    assert "Secret Person" in page and "Private reason" in page
    assert "Hidden request" not in page
    assert "to=cancelled" not in page.split("d-2")[1].split("</template>")[0]   # cannot cancel someone else's


def test_admins_can_act_from_the_calendar(client, sign_in_as, week):
    sign_in_as(ADMIN)
    page = client.get(f"/book?view=week&rid={ROOM['resource_id']}").text
    assert "Hidden request" in page and "Approve" in page and "Remove block" in page
    assert 'data-new-url="/blocks/new?resource_id=' in page     # an empty slot starts a block


def test_actions_from_the_calendar_return_to_it(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1"))
    monkeypatch.setattr(main, "set_booking_status", Recorder())
    r = client.post("/bookings/7/status?to=cancelled&back=/book?view=week%26week=2026-12-07")
    assert where(r).startswith("/book?view=week&week=2026-12-07&msg=Booking cancelled.")
    r = client.post("/bookings/7/status?to=cancelled&back=https://evil.example")
    assert where(r).startswith("/bookings?")


def test_a_clicked_slot_opens_the_booking_form_there(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_resource", lambda rid: {**ROOM, "building": "Library", "room_code": "LIB-101",
                                                           "capacity": 6, "icon": "", "floor": ""})
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    page = client.get(f"/bookings/new?resource_id=3&d={TOMORROW}&at=14:30").text
    assert f'value="{TOMORROW}"' in page and 'value="14:30"' in page and 'value="15:30"' in page
    assert "Confirm your booking" in page and "Study Room A" in page
    # No room chosen yet (a click on the whole-campus week): go and pick one for that time.
    r = client.get(f"/bookings/new?d={TOMORROW}&at=14:30")
    assert where(r) == f"/book?view=list&d={TOMORROW}&start=14:30&end=15:30"


def test_a_slot_in_the_past_is_ignored():
    from datetime import datetime as dt
    now = dt(2026, 12, 2, 10, 0)
    assert main._slot_from("2026-12-02", "09:00", now) is None
    assert main._slot_from("2026-12-02", "11:00", now) == ("2026-12-02", "11:00", "12:00")
    assert main._slot_from("2026-12-02", "11:15", now) is None          # only :00 and :30
    assert main._slot_from("2026-12-02", "23:30", now) == ("2026-12-02", "23:30", "24:00")


# ---------------- menus ----------------
def test_students_do_not_see_the_admin_menus(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "list_resources", lambda **kw: [])
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])
    page = client.get("/book?d=2000-01-01").text                  # (a past date: no database search runs)
    assert "Book a room" in page and "Waitlist" in page
    assert "Activity log" not in page and 'href="/requests"' not in page and 'href="/reports"' not in page


def test_admins_see_manage_but_not_new_booking(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_resources", lambda **kw: [])
    page = client.get("/book?d=2000-01-01").text
    assert "Activity log" in page and 'href="/requests"' in page and "Block a resource" in page
    assert 'href="/bookings/new"' not in page


# ---------------- Find a space ----------------
def _space(rid, name, cap, rtype="Study Room", building="Library", dept="Library and Learning Resources", notes=""):
    return {"resource_id": rid, "resource_name": name, "capacity": cap, "resource_type": rtype, "building": building,
            "room_code": f"R{rid}", "department": dept, "notes": notes, "icon": "", "is_active": True}


def test_find_lists_free_spaces_that_fit_best_first(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "list_resources", lambda **kw: [
        _space(1, "Big Hall", 40), _space(2, "Snug Room", 4), _space(3, "Pod", 1), _space(4, "Taken Room", 4),
        _space(5, "Camera", 1, rtype="Specialist Equipment")])
    monkeypatch.setattr(main, "booked_resource_ids", lambda *a, **kw: {4})
    monkeypatch.setattr(main, "blocked_resources", lambda *a, **kw: {})
    monkeypatch.setattr(main, "slots_on", lambda d: {})
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])
    page = client.get(f"/book?view=list&d={TOMORROW}&start=10:00&end=12:00&people=3").text
    assert page.index("Snug Room") < page.index("Big Hall")           # smallest that fits first
    assert "Pod" not in page.split("Left out")[0] and "Taken Room" not in page.split("Left out")[0]
    assert "2 too small" in page and "1 already booked" in page        # the pod and the camera; the taken room
    assert f"/bookings/new?resource_id=2&amp;d={TOMORROW}&amp;at=10:00&amp;until=12:00" in page


def test_find_step_free_filter(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "list_resources", lambda **kw: [
        _space(1, "Stairs Room", 4), _space(2, "Level Room", 4, notes="Step-free access")])
    monkeypatch.setattr(main, "booked_resource_ids", lambda *a, **kw: set())
    monkeypatch.setattr(main, "blocked_resources", lambda *a, **kw: {})
    monkeypatch.setattr(main, "slots_on", lambda d: {})
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])
    page = client.get(f"/book?view=list&d={TOMORROW}&start=10:00&end=11:00&people=1&access=1").text
    assert "Level Room" in page and "Stairs Room" not in page


def test_find_rejects_a_time_in_the_past(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "list_resources", lambda **kw: [])
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    assert "cannot be in the past" in client.get(f"/book?view=list&d={yesterday}&start=10:00&end=11:00").text


# ---------------- changing a booking ----------------
def _mine_tomorrow(owner="student-1", **changes):
    return {**booking(owner), "booking_date": TOMORROW, "purpose": "Study", "checked_in": None,
            "user_department": "Computer Science", "resource_department": "Library and Learning Resources",
            "building": "Library", "room_code": "LIB-101", **changes}


@pytest.fixture
def editing(sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    saved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: _mine_tomorrow())
    monkeypatch.setattr(main, "get_resource", lambda rid: ROOM)
    monkeypatch.setattr(main, "count_mine_on", lambda *a, **kw: 0)
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: False)
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    monkeypatch.setattr(main, "count_pending", lambda user_id: 0)
    monkeypatch.setattr(main, "update_booking", saved)
    return saved


MOVE = {"resource_id": "3", "booking_date": TOMORROW, "start_time": "14:00", "end_time": "16:00", "purpose": "Study"}


def test_owner_can_move_their_booking(client, editing, activity):
    r = client.post("/bookings/7/edit", data=MOVE)
    assert "Booking changed" in where(r)
    assert editing.calls == [(7, 3, TOMORROW, "14:00", "16:00", "Study", "confirmed")]
    assert activity.calls[-1][1] == "booking.changed"


def test_moving_to_another_departments_resource_makes_it_a_request(client, editing, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: CAMERA)
    r = client.post("/bookings/7/edit", data={**MOVE, "end_time": "15:00", "purpose": "Filming"})
    assert "needs an admin's approval" in where(r)
    assert editing.calls[0][-1] == "pending"


def test_the_booking_being_changed_does_not_clash_with_itself(client, editing, monkeypatch):
    seen = {}
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: seen.update(kw) or False)
    monkeypatch.setattr(main, "count_mine_on", lambda *a, **kw: seen.update(count=kw) or 0)
    client.post("/bookings/7/edit", data=MOVE)
    assert seen["exclude_id"] == 7 and seen["count"]["exclude_id"] == 7


def test_edit_still_applies_the_rules(client, editing, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: LAB)
    r = client.post("/bookings/7/edit", data={**MOVE, "start_time": "09:00", "end_time": "15:00"})
    assert "up to 2 hours" in where(r)
    assert editing.calls == []


def test_cannot_change_someone_elses_booking(client, editing, monkeypatch):
    monkeypatch.setattr(main, "get_booking", lambda bid: _mine_tomorrow(owner="someone-else"))
    assert "cannot be changed" in where(client.post("/bookings/7/edit", data=MOVE))
    assert "cannot be changed" in where(client.get("/bookings/7/edit"))
    assert editing.calls == []


def test_cannot_change_a_booking_already_checked_into(client, editing, monkeypatch):
    monkeypatch.setattr(main, "get_booking", lambda bid: _mine_tomorrow(checked_in="09:00"))
    assert "cannot be changed" in where(client.post("/bookings/7/edit", data=MOVE))


def test_admin_can_change_anyones_booking(client, editing, sign_in_as, activity):
    sign_in_as(ADMIN)
    assert "Booking changed" in where(client.post("/bookings/7/edit", data=MOVE))
    assert "(for Alex Chen)" in activity.calls[-1][2]


# ---------------- requests and the activity log ----------------
@pytest.mark.parametrize("who", [STUDENT, STAFF])
@pytest.mark.parametrize("path", ["/activity", "/blocks"])
def test_admin_pages_are_admin_only(client, sign_in_as, who, path):
    sign_in_as(who)
    assert NO_ADMIN in where(client.get(path))


def test_students_cannot_open_requests(client, sign_in_as):
    sign_in_as(STUDENT)
    assert "Only an admin or senior staff can do that." in where(client.get("/requests"))
    assert "Only an admin or senior staff can do that." in where(client.post("/requests/approve-all"))


def test_requests_page_explains_why_each_needs_approval(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    req = {**_mine_tomorrow(status="pending"), "resource_name": "Camera Kit 1", "user_name": "Alex Chen",
           "university_id": "U1", "resource_department": "Media and Communication"}
    monkeypatch.setattr(main, "list_pending", lambda: [req])
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: False)
    monkeypatch.setattr(main, "list_activity", lambda **kw: [])
    page = client.get("/requests").text
    assert "Another department&#x27;s room" in page or "Another department's room" in page
    assert "Computer Science → Media and Communication" in page            # on the tag's hover text
    assert "back=%2Frequests" in page                                 # decisions come back here
    assert "Camera Kit 1" not in client.get("/requests?reason=second").text


def test_decisions_and_cancellations_are_logged(client, sign_in_as, monkeypatch, activity):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "get_booking", lambda bid: {**booking("student-1", "pending"), "purpose": "x"})
    monkeypatch.setattr(main, "set_booking_status", Recorder())
    client.post("/bookings/7/status?to=declined")
    assert activity.calls[-1][1] == "request.declined" and "Camera Kit 1" in activity.calls[-1][2]


def test_sign_in_is_logged(client, sign_in_as, activity):
    sign_in_as(STUDENT)
    assert activity.calls[0][:2] == ("student-1", "signin.ok")


def test_activity_page_lists_entries(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_activity", lambda **kw: [
        {"at": "2026-12-02 10:00", "actor": "Jordan Patel", "actor_role": "admin", "action": "request.approved",
         "details": "Camera Kit 1 · Thu 03 Dec 10:00–12:00 (for Alex Chen)", "booking_id": 7, "actor_id": "admin-1"}])
    page = client.get("/activity?kind=request&q=Alex").text
    assert "Approved" in page and "Camera Kit 1" in page
    assert "/bookings/7/panel" in page and "person=admin-1" in page    # opens the booking; filters to the person


# ---------------- demo mode: the room screen beside the check-in box ----------------
def test_demo_mode_shows_the_room_screen_on_the_check_in_page(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "DEMO_ROOM_SCREEN", True)
    monkeypatch.setattr(main, "get_booking", lambda bid: {**todays("student-1"), "building": "Media Centre",
                                                          "room_code": "MC-KIT1"})
    page = client.get("/bookings/7/checkin").text
    assert "the screen by the room" in page and 'id="demo-code"' in page
    assert all(ch in page for ch in room_code_now())
    data = client.get("/bookings/7/screen").json()
    assert data["code"] == room_code_now() or len(data["code"]) == 4


def test_without_demo_mode_the_code_is_only_on_the_room_screen(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "DEMO_ROOM_SCREEN", False)
    monkeypatch.setattr(main, "get_booking", lambda bid: {**todays("student-1"), "building": "Media Centre",
                                                          "room_code": "MC-KIT1"})
    assert 'id="demo-code"' not in client.get("/bookings/7/checkin").text
    assert client.get("/bookings/7/screen").status_code == 404


def test_demo_screen_is_only_for_your_own_booking(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "DEMO_ROOM_SCREEN", True)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("someone-else"))
    assert client.get("/bookings/7/screen").status_code == 404


# ---------------- waitlist ----------------
@pytest.fixture
def waitlisting(sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    joined = Recorder(41)
    monkeypatch.setattr(main, "get_resource", lambda rid: ROOM)
    monkeypatch.setattr(main, "count_mine_on", lambda *a, **kw: 0)
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: True)       # the slot is taken
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    monkeypatch.setattr(main, "count_waits", lambda user_id: 0)
    monkeypatch.setattr(main, "join_waitlist", joined)
    monkeypatch.setattr(main, "get_wait", lambda wid: {"wait_id": wid, "position": 2, "resource_name": "Study Room A",
                                                       "booking_date": TOMORROW, "start_time": "10:00",
                                                       "end_time": "12:00", "user_id": "student-1", "status": "waiting"})
    return joined


WAIT = {"rid": "3", "d": TOMORROW, "start": "10:00", "end": "12:00", "purpose": "Revision"}


def test_student_can_join_the_waitlist_for_a_taken_slot(client, waitlisting, activity):
    r = client.post("/waitlist/join", data=WAIT)
    assert "You are number 2 in the queue" in where(r)
    assert waitlisting.calls == [(3, "student-1", TOMORROW, "10:00", "12:00", "Revision")]
    assert activity.calls[-1][1] == "waitlist.joined"


def test_a_free_slot_goes_straight_to_booking(client, waitlisting, monkeypatch):
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: False)
    r = client.get(f"/waitlist/join?rid=3&d={TOMORROW}&start=10:00&end=12:00")
    assert where(r).startswith(f"/bookings/new?resource_id=3&d={TOMORROW}&at=10:00&until=12:00")
    assert waitlisting.calls == []


def test_waitlist_follows_the_same_rules(client, waitlisting, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: LAB)
    assert "up to 2 hours" in where(client.post("/waitlist/join", data={**WAIT, "start": "09:00", "end": "15:00"}))
    monkeypatch.setattr(main, "get_resource", lambda rid: CAMERA)
    assert "needs an admin's approval" in where(client.post("/waitlist/join", data=WAIT))
    monkeypatch.setattr(main, "get_resource", lambda rid: ROOM)
    monkeypatch.setattr(main, "count_waits", lambda user_id: main.MAX_WAITS)
    assert f"already waiting for {main.MAX_WAITS} slots" in where(client.post("/waitlist/join", data=WAIT))
    assert waitlisting.calls == []


def test_admins_do_not_join_waitlists(client, waitlisting, sign_in_as):
    sign_in_as(ADMIN)
    assert "Admins do not book" in where(client.post("/waitlist/join", data=WAIT))


def test_a_taken_slot_on_the_booking_form_offers_the_waitlist(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: True)
    r = client.post("/bookings/new", data={**SECOND, "purpose": "Study"})
    assert "join the waitlist" in where(r) and "taken=1" in where(r)


def _offer(**changes):
    return {"wait_id": 41, "user_id": "student-1", "status": "offered", "resource_id": 3,
            "resource_name": "Study Room A", "booking_date": TOMORROW, "start_time": "10:00", "end_time": "12:00",
            "purpose": "Revision", "offer_until": "10:15", "minutes_left": 12, "position": 1, **changes}


def test_claiming_an_offer_books_the_slot(client, sign_in_as, monkeypatch, activity):
    sign_in_as(STUDENT)
    made, status = Recorder(True), Recorder(True)
    monkeypatch.setattr(main, "get_wait", lambda wid: _offer())
    monkeypatch.setattr(main, "create_booking", made)
    monkeypatch.setattr(main, "set_wait_status", status)
    monkeypatch.setattr(main, "get_resource", lambda rid: ROOM)
    monkeypatch.setattr(main, "count_mine_on", lambda *a: 0)
    assert "Booked from the waitlist" in where(client.post("/waitlist/41/claim"))
    assert made.calls == [(3, "student-1", TOMORROW, "10:00", "12:00", "Revision")]
    assert status.calls == [(41, "claimed")] and activity.calls[-1][1] == "waitlist.claimed"


def test_cannot_claim_someone_elses_or_an_expired_offer(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    made = Recorder(True)
    monkeypatch.setattr(main, "create_booking", made)
    monkeypatch.setattr(main, "get_wait", lambda wid: _offer(user_id="someone-else"))
    assert "not found" in where(client.post("/waitlist/41/claim"))
    monkeypatch.setattr(main, "get_wait", lambda wid: _offer(status="expired"))
    assert "expired" in where(client.post("/waitlist/41/claim"))
    assert made.calls == []


def test_saying_no_thanks_passes_the_offer_on(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_wait", lambda wid: _offer())
    monkeypatch.setattr(main, "set_wait_status", Recorder(True))
    assert "offered to the next person" in where(client.post("/waitlist/41/leave"))
    assert main._freed.calls == [(3, TOMORROW)]


def test_dashboard_shows_an_offer_to_claim(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "offers_for", lambda user_id: [_offer()])
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])
    monkeypatch.setattr(main, "most_booked", lambda n, role=None: [])
    monkeypatch.setattr(main, "bookings_between", lambda a, b: [])
    page = client.get("/").text
    assert "Study Room A is free" in page and "/waitlist/41/claim" in page


def test_cancelling_a_booking_offers_it_to_the_waitlist(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_booking", lambda bid: booking("student-1"))
    monkeypatch.setattr(main, "set_booking_status", Recorder())
    client.post("/bookings/7/status?to=cancelled")
    assert main._freed.calls == [(3, TOMORROW)]


def test_calendar_panel_offers_the_waitlist_for_a_taken_slot(client, sign_in_as, week):
    sign_in_as(STUDENT)
    page = client.get(f"/book?view=week&rid={ROOM['resource_id']}").text
    panel = page.split('id="d-2"')[1].split("</template>")[0]     # someone else's booking
    assert "Join waitlist" in panel or _week_rows()[1]["end_time"] <= main.datetime.now().strftime("%H:%M")



# ---------------- checking in early ----------------
def _soon(**changes):
    """Today's booking starting in about ten minutes."""
    now = main.datetime.now()
    start = now + main.timedelta(minutes=10)
    end = now + main.timedelta(minutes=70)
    if start.date() != now.date() or end.date() != now.date():
        pytest.skip("Too close to midnight to test an early check-in.")
    return {**todays("student-1"), "start_time": start.strftime("%H:%M"), "end_time": end.strftime("%H:%M"), **changes}


def test_early_check_in_to_a_free_room_moves_the_start(client, sign_in_as, monkeypatch, activity):
    sign_in_as(STUDENT)
    saved = Recorder(True)
    soon = _soon()                       # built here, so near midnight the test skips (not inside the app)
    monkeypatch.setattr(main, "get_booking", lambda bid: soon)
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: False)          # nobody has the room before
    monkeypatch.setattr(main, "check_in", saved)
    r = client.post("/bookings/7/checkin", data={"code": room_code_now()})
    assert "Checked in early" in where(r)
    bid, clock, new_start = saved.calls[0]
    assert new_start == clock                                               # booking now starts on arrival
    assert "early, booking now starts" in activity.calls[-1][2]


def test_no_early_check_in_while_the_room_is_in_use(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    saved = Recorder(True)
    soon = _soon()                       # built here, so near midnight the test skips (not inside the app)
    monkeypatch.setattr(main, "get_booking", lambda bid: soon)
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: True)           # someone is still in there
    monkeypatch.setattr(main, "check_in", saved)
    assert "still using the room" in where(client.post("/bookings/7/checkin", data={"code": room_code_now()}))
    assert saved.calls == []


def test_the_free_check_ignores_your_own_booking(monkeypatch):
    seen = {}
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: seen.update(args=a, kw=kw) or False)
    b = _soon()
    assert main._room_free_before(b) is True
    assert seen["kw"]["exclude_id"] == 7 and seen["args"][3] == b["start_time"]


# ---------------- teaching spaces (staff only) ----------------
HALL = {"resource_id": 3, "resource_name": "Lecture Theatre 3", "is_active": True, "capacity": 120,
        "resource_type": "Lecture Hall", "department": "Library and Learning Resources"}
CLASSROOM = {**HALL, "resource_name": "Classroom C1", "resource_type": "Classroom", "capacity": 40,
             "department": "Computer Science"}
LECTURE = {"resource_id": "3", "booking_date": TOMORROW, "start_time": "10:00", "end_time": "13:00",
           "purpose": "Week 9 lecture", "attendees": "90"}


def test_staff_book_a_lecture_hall_for_three_hours(client, booking_form, sign_in_as, monkeypatch):
    sign_in_as(STAFF)
    monkeypatch.setattr(main, "get_resource", lambda rid: HALL)
    assert "Booking confirmed." in where(client.post("/bookings/new", data=LECTURE))
    assert booking_form.kwargs == [{"status": "confirmed", "attendees": 90}]


def test_students_cannot_book_a_lecture_hall(client, booking_form, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: HALL)
    assert "only be booked by staff" in where(client.post("/bookings/new", data=LECTURE))
    assert booking_form.calls == []


def test_class_too_big_for_the_room_is_refused(client, booking_form, sign_in_as, monkeypatch):
    sign_in_as(STAFF)
    monkeypatch.setattr(main, "get_resource", lambda rid: HALL)
    assert "will not fit" in where(client.post("/bookings/new", data={**LECTURE, "attendees": "150"}))
    assert "Enter the class size" in where(client.post("/bookings/new", data={**LECTURE, "attendees": ""}))
    assert booking_form.calls == []


def test_another_departments_classroom_is_a_request_for_staff(client, booking_form, sign_in_as, monkeypatch):
    sign_in_as(STAFF)                                                   # Library staff
    monkeypatch.setattr(main, "get_resource", lambda rid: CLASSROOM)    # Computer Science's room
    r = client.post("/bookings/new", data={**LECTURE, "attendees": "30"})
    assert "Request sent" in where(r)
    assert booking_form.kwargs == [{"status": "pending", "attendees": 30}]


def test_students_do_not_see_teaching_spaces_on_the_booking_form(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    room = {**ROOM, "building": "Library", "room_code": "LIB-101", "capacity": 6, "notes": "", "icon": ""}
    hall = {**HALL, "resource_id": 9, "building": "Library", "room_code": "LIB-LT3", "notes": "", "icon": ""}
    monkeypatch.setattr(main, "list_resources", lambda **kw: [room, hall])
    monkeypatch.setattr(main, "booked_resource_ids", lambda *a, **kw: set())
    monkeypatch.setattr(main, "blocked_resources", lambda *a, **kw: {})
    monkeypatch.setattr(main, "slots_on", lambda d: {})
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])
    search = f"/book?d={TOMORROW}&start=10:00&end=11:00"
    page = client.get(search).text
    assert "Study Room A" in page and "Lecture Theatre 3" not in page
    sign_in_as(STAFF)
    assert "Lecture Theatre 3" in client.get(search).text
    # Students cannot reach the confirm step for one either.
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_resource", lambda rid: hall)
    assert "can only be booked by staff" in where(client.get("/bookings/new?resource_id=9"))


def test_staff_still_cannot_cancel_someone_elses_lecture_booking(client, sign_in_as, monkeypatch):
    sign_in_as(STAFF)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: {**booking("other-staff"), "resource_name": "Lecture Theatre 3"})
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "only cancel your own" in where(client.post("/bookings/7/status?to=cancelled"))
    assert changed.calls == []


# ---------------- no-shows ----------------
def _released(**changes):
    return {"booking_id": 7, "resource_id": 3, "user_id": "student-1", "booking_date": TOMORROW,
            "resource_name": "Study Room A", "start_time": "10:00", "booked_until": "12:00", "end_time": "10:20",
            **changes}


def test_admin_marks_a_no_show_and_the_slot_is_offered_on(client, sign_in_as, monkeypatch, activity):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "mark_no_show", lambda bid: _released())
    r = client.post("/bookings/7/noshow")
    assert "marked as a no-show" in where(r) and "from 10:20, is free again" in where(r)
    assert activity.calls[-1][1] == "booking.no_show" and "marked by an admin" in activity.calls[-1][2]
    assert main._freed.calls == [(3, TOMORROW)]


def test_a_booking_that_has_not_started_cannot_be_marked(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "mark_no_show", lambda bid: None)
    assert "has started and has not been checked into" in where(client.post("/bookings/7/noshow"))


@pytest.mark.parametrize("who", [STUDENT, STAFF])
def test_only_admins_mark_no_shows(client, sign_in_as, monkeypatch, who):
    sign_in_as(who)
    marked = Recorder(_released())
    monkeypatch.setattr(main, "mark_no_show", marked)
    assert NO_ADMIN in where(client.post("/bookings/7/noshow"))
    assert marked.calls == []


def test_automatic_release_is_logged_as_the_system_and_offers_the_slot(monkeypatch, activity):
    # One booking still running (ends early, so the rest is offered on) and one already over.
    for row in [_released(), _released(booking_id=8, end_time="12:00")]:
        main._note_released(row)
    assert [c[0] for c in activity.calls] == [None, None]                   # done by the system
    assert "nobody checked in within 15 minutes" in activity.calls[0][2]
    assert main._freed.calls == [(3, TOMORROW)]                             # only the one still running


# ---------------- room information panel ----------------
def _room(**changes):
    return {"resource_id": 3, "resource_name": "Oculus OC0.03", "resource_type": "Lecture Hall", "icon": "🏛️",
            "building": "Oculus", "floor": "Ground floor", "room_code": "OC0.03", "capacity": 250,
            "department": "Central Teaching Spaces", "notes": "Tiered lecture theatre", "is_active": True,
            "features": "Projector, Lecture capture, Step-free access", **changes}


@pytest.fixture
def info(monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: _room())
    monkeypatch.setattr(main, "slots_for", lambda rid, d: [
        {"start_time": "09:00", "end_time": "10:00", "user_name": "Dr Someone", "blocked": False, "purpose": ""}])


def test_room_info_shows_details_and_the_campus_map(client, sign_in_as, info):
    sign_in_as(STAFF)
    page = client.get("/resources/3/info").text
    for text in ("Oculus OC0.03", "250 people", "Ground floor", "Lecture capture", "Step-free access",
                 "Open campus map", "use.mazemap.com", "Book this room", "Dr Someone"):
        assert text in page, text
    assert 'target="_blank"' in page and "noopener" in page


def test_room_info_keeps_who_booked_private_from_students(client, sign_in_as, info):
    sign_in_as(STUDENT)
    page = client.get("/resources/3/info").text
    assert "Dr Someone" not in page and "Booked" in page
    assert "Staff only" in page and "Book this room" not in page          # a lecture theatre


def test_room_info_for_a_missing_room(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_resource", lambda rid: None)
    assert client.get("/resources/999/info").status_code == 404


# ---------------- the resource picker on the booking form ----------------
def test_picker_has_search_filters_and_best_matches_first(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)                                  # Computer Science
    def space(rid, name, cap, dept="Library and Learning Resources", building="Library", features=""):
        return {"resource_id": rid, "resource_name": name, "resource_type": "Study Room", "capacity": cap,
                "building": building, "room_code": f"R{rid}", "department": dept, "notes": "", "icon": "",
                "is_active": True, "features": features}
    monkeypatch.setattr(main, "list_resources", lambda **kw: [
        space(1, "Big Room", 10), space(2, "Small Room", 2, features="Whiteboard"),
        space(3, "Business Room", 1, dept="Business School", building="Business School")])
    import ui
    page = main.to_xml(ui.ResourcePicker(main.list_resources(),
                                         approval={3}))                 # the Business School room needs approval
    for part in ('class="rp-input rp-search"', 'class="rp-input rp-building"', 'class="rp-input rp-people"',
                 'class="rp-freeonly"', 'data-view="list"', 'data-view="cards"', 'class="rp-more"'):
        assert part in page, part
    assert 'data-search="small room library r2 study room whiteboard' in page      # searchable text
    # Own-department (no approval) first, then smallest: Small Room, Big Room, then Business Room.
    assert page.index("Small Room") < page.index("Big Room") < page.index("Business Room")


# ---------------- Book a room (one page: list, day, week) ----------------
@pytest.fixture
def campus(monkeypatch):
    def space(rid, name, cap, building="Library", rtype="Study Room"):
        return {"resource_id": rid, "resource_name": name, "resource_type": rtype, "capacity": cap,
                "building": building, "room_code": f"R{rid}", "department": "Library and Learning Resources",
                "notes": "", "icon": "", "is_active": True, "features": "Whiteboard", "floor": "Ground floor"}
    rooms = [space(1, "Snug Room", 4), space(2, "Big Room", 12), space(3, "Busy Room", 4)]
    monkeypatch.setattr(main, "list_resources", lambda **kw: rooms)
    monkeypatch.setattr(main, "booked_resource_ids", lambda *a, **kw: {3})
    monkeypatch.setattr(main, "blocked_resources", lambda *a, **kw: {})
    monkeypatch.setattr(main, "slots_on", lambda d: {
        1: [{"start_time": "15:00", "end_time": "16:00", "user_name": "X", "blocked": False, "purpose": ""}],
        3: [{"start_time": "09:00", "end_time": "13:00", "user_name": "Y", "blocked": False, "purpose": ""}]})
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [
        {"resource_id": 2, "status": "completed"}, {"resource_id": 2, "status": "confirmed"}])
    return rooms


def test_book_list_shows_free_until_and_hides_booked_rooms(client, sign_in_as, campus):
    sign_in_as(STUDENT)
    page = client.get(f"/book?d={TOMORROW}&start=10:00&end=12:00&people=3").text
    assert "Free until 15:00" in page                                   # Snug Room's next booking
    assert "Busy Room" not in page.split("Left out")[0]                 # booked: hidden by default
    assert "Show booked too" in page
    results = page.split('class="rc-list bl-list rc"')[1]
    assert results.index("Snug Room") < results.index("Big Room")       # smallest that fits first
    assert "Book again:" in page and "/bookings/new?resource_id=2" in page     # rooms you book most


def test_book_list_can_show_booked_rooms_with_the_waitlist(client, sign_in_as, campus):
    sign_in_as(STUDENT)
    page = client.get(f"/book?d={TOMORROW}&start=10:00&end=12:00&taken=1").text
    assert "Busy Room" in page and "until 13:00" in page and "Join waitlist" in page


def test_book_list_suggests_other_times_when_nothing_is_free(client, sign_in_as, campus, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "booked_resource_ids", lambda *a, **kw: {1, 2, 3})
    page = client.get(f"/book?d={TOMORROW}&start=10:00&end=12:00").text
    assert "Nothing free then" in page and "1 hour later" in page and "Same time tomorrow" in page


def test_day_and_week_views_share_the_search(client, sign_in_as, campus, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "bookings_between", lambda a, b: [])
    day = client.get(f"/book?view=day&d={TOMORROW}&q=snug").text
    assert "Snug Room" in day and "Big Room" not in day
    week = client.get(f"/book?view=week&d={TOMORROW}&q=big").text
    assert 'aria-current="true">Week' in week and "Big Room" in week and "Snug Room" not in week
    assert '<option value="2" selected>Big Room' in week          # one room at a time, never all at once


@pytest.mark.parametrize("old,new", [
    ("/find?d=2026-12-03&people=4", "/book?view=list&d=2026-12-03&people=4"),
    ("/availability", "/book?view=day"),
    ("/availability?view=week&rid=3", "/book?view=week&rid=3"),
    ("/calendar?week=2026-12-07", "/book?view=week&week=2026-12-07"),
])
def test_old_pages_redirect_to_book_a_room(client, sign_in_as, old, new):
    sign_in_as(STUDENT)
    assert where(client.get(old)) == new


def test_students_find_rooms_on_book_a_room_not_resources(client, sign_in_as):
    sign_in_as(STUDENT)
    assert where(client.get("/resources")) == "/book?view=list"


# ---------------- the dashboard calendar (different for each role) ----------------
def _cal_rows():
    today = date.today().isoformat()
    base = {"building": "Library", "room_code": "LIB-101", "resource_type": "Study Room", "booking_date": today,
            "checked_in": None, "checked_out": None, "booked_end": None, "university_id": "U9", "attendees": None,
            "user_department": "Computer Science", "start_time": "10:00", "end_time": "11:00", "purpose": ""}
    return [
        {**base, "booking_id": 1, "resource_id": 3, "resource_name": "Mine Room", "user_id": "student-1",
         "user_name": "Alex Chen", "status": "confirmed", "resource_department": "Library and Learning Resources"},
        {**base, "booking_id": 2, "resource_id": 4, "resource_name": "Library Room", "user_id": "other-9",
         "user_name": "Lib User", "status": "confirmed", "resource_department": "Library and Learning Resources"},
        {**base, "booking_id": 3, "resource_id": 5, "resource_name": "Engineering Room", "user_id": "other-8",
         "user_name": "Eng User", "status": "pending", "resource_department": "Engineering", "building": "Engineering"},
        {**base, "booking_id": 4, "resource_id": 6, "resource_name": "Blocked Room", "user_id": "admin-1",
         "user_name": "Jordan Patel", "status": "blocked", "purpose": "Maintenance",
         "resource_department": "Library and Learning Resources"},
    ]


@pytest.fixture
def cal(monkeypatch):
    monkeypatch.setattr(main, "bookings_between", lambda a, b: _cal_rows())
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])
    monkeypatch.setattr(main, "list_pending", lambda: [])
    monkeypatch.setattr(main, "list_resources", lambda **kw: [{"building": "Library"}, {"building": "Engineering"}])


def test_student_calendar_shows_only_their_own_and_their_waitlist(client, sign_in_as, cal, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "my_waitlist", lambda *a, **kw: [
        {"booking_date": date.today().isoformat(), "start_time": "12:00", "resource_name": "Queued Room",
         "status": "waiting", "position": 2}])
    card = client.get("/calendar/mine?view=week").text
    assert "Mine Room" in card and "Queued Room" in card and "#2 in the queue" in card
    for other in ("Library Room", "Engineering Room", "Blocked Room", "Lib User"):
        assert other not in card
    assert "My calendar" in card and 'data-panel="/bookings/1/panel' in card


def test_staff_can_add_their_departments_rooms(client, sign_in_as, cal):
    sign_in_as(STAFF)                                     # Library staff
    assert "Library Room" not in client.get("/calendar/mine?view=week").text
    card = client.get("/calendar/mine?view=week&dept=1").text
    assert "Library Room" in card and "Lib User" in card  # staff see who booked
    assert "Engineering Room" not in card                 # another department's request


def test_admin_calendar_shows_everything_with_layers(client, sign_in_as, cal):
    sign_in_as(ADMIN)
    card = client.get("/calendar/mine?view=week").text
    assert "Campus calendar" in card
    for name in ("Mine Room", "Library Room", "Engineering Room", "/bookings/4/panel"):
        assert name in card, name
    hidden = client.get("/calendar/mine?view=week&layers=bookings,requests").text
    assert "/bookings/4/panel" not in hidden and "Engineering Room" in hidden
    only_eng = client.get("/calendar/mine?view=week&building=Engineering").text
    assert "Engineering Room" in only_eng and "Library Room" not in only_eng


def test_admin_month_view_is_a_heatmap_with_requests_and_blocks(client, sign_in_as, cal):
    sign_in_as(ADMIN)
    card = client.get("/calendar/mine?view=month").text
    assert "heat" in card and ">1 request<" in card and ">1 closed<" in card       # labelled pills
    assert 'class="mc-pill req"' in card and "mc-mark" not in card
    day = client.get(f"/calendar/mine?view=month&day={date.today().isoformat()}").text
    assert "Block a resource on this day" in day and "Library Room" in day


def test_calendar_moves_by_week_and_month_in_place(client, sign_in_as, cal):
    sign_in_as(STUDENT)
    card = client.get("/calendar/mine?view=week").text
    assert 'data-nav="prev"' in card and 'data-nav="next"' in card and "data-fragment=" in card
    assert "/book?view=list&amp;d=" in card                 # "+" books a room on that day


def test_next_booking_line(client, sign_in_as, cal, monkeypatch):
    sign_in_as(STUDENT)
    later = (main.datetime.now() + main.timedelta(hours=3)).replace(second=0)
    if later.date() != date.today():
        pytest.skip("Too close to midnight.")
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [
        {"status": "confirmed", "booking_date": later.date().isoformat(), "start_time": later.strftime("%H:%M"),
         "end_time": "23:59", "resource_name": "Study Room A", "checked_in": None}])
    monkeypatch.setattr(main, "most_booked", lambda n, role=None: [])
    page = client.get("/").text                                   # the next booking sits in the banner now
    assert "Next: Study Room A" in page and "Check-in opens" in page


def test_booking_side_panel_respects_privacy(client, sign_in_as, monkeypatch):
    rows = {r["booking_id"]: r for r in _cal_rows()}
    monkeypatch.setattr(main, "get_booking", lambda bid: rows.get(bid))
    monkeypatch.setattr(main, "get_resource", lambda rid: {"capacity": 6, "features": "Whiteboard", "floor": "Ground floor"})
    sign_in_as(STUDENT)
    other = client.get("/bookings/2/panel").text
    assert "Booked" in other and "Lib User" not in other and "Open campus map" in other
    assert client.get("/bookings/3/panel").status_code == 404     # someone else's request
    sign_in_as(ADMIN)
    req = client.get("/bookings/3/panel").text
    assert "Eng User" in req and "Approve" in req and "Decline" in req


# ---------------- final dashboard and help ----------------
def test_help_and_privacy_is_readable_before_signing_in(client):
    page = client.get("/help")
    assert page.status_code == 200
    for text in ("Booking a room", "Lecture Hall", "Staff only", "Privacy", "Who booked it, and why",
                 "Supabase Auth", "activity log", "no-show"):
        assert text in page.text, text


def test_no_dark_mode_or_classic_switch_any_more(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    page = client.get("/help").text
    assert "Dark mode" not in page and "Classic look" not in page and 'href="/help"' in page


@pytest.fixture
def dash(monkeypatch):
    monkeypatch.setattr(main, "bookings_between", lambda a, b: [])
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])
    monkeypatch.setattr(main, "most_booked", lambda n, role=None: [
        {"resource_id": 3, "resource_name": "Study Room A", "building": "Library", "room_code": "LIB-101",
         "resource_type": "Study Room", "icon": ""},
        {"resource_id": 9, "resource_name": "Lecture Theatre 3", "building": "Library", "room_code": "LIB-LT3",
         "resource_type": "Lecture Hall", "icon": ""}])
    monkeypatch.setattr(main, "slots_on", lambda d: {3: [{"start_time": "00:00", "end_time": "23:59",
                                                         "user_name": "X", "blocked": False, "purpose": ""}]})
    monkeypatch.setattr(main, "today_snapshot", lambda: {"in_use_now": 1, "resources": 153, "checked_in_now": 0,
                                                         "bookings_today": 3, "still_to_come": 1, "last_7_days": 9,
                                                         "change": 2})
    monkeypatch.setattr(main, "list_pending", lambda: [])
    monkeypatch.setattr(main, "list_resources", lambda **kw: [])


def test_student_dashboard_is_calendar_and_popular_rooms(client, sign_in_as, dash):
    sign_in_as(STUDENT)
    page = client.get("/").text
    assert "My calendar" in page and "Popular right now" in page and "In use until 23:59" in page
    assert "Lecture Theatre 3" not in page                       # staff-only room hidden from students
    for gone in ("My upcoming bookings", "Most in-demand resources", "Today's availability"):
        assert gone not in page, gone


def test_staff_dashboard_has_no_campus_schedule(client, sign_in_as, dash):
    sign_in_as(STAFF)
    page = client.get("/").text
    assert "My calendar" in page and "Today's schedule" not in page and "Lecture Theatre 3" in page


def test_admin_dashboard_is_tiles_calendar_and_requests(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    page = client.get("/").text
    assert "Campus at a glance" in page and "Campus calendar" in page
    for gone in ("Bookings per week", "Busiest times of day", "Today's schedule", "Blocked times",
                 "Most in-demand", "Popular right now", "Waiting for your decision"):
        assert f"<h3>{gone}" not in page, gone                     # (card titles; menus may still link)
    req = {**_cal_rows()[2], "booking_date": TOMORROW}
    monkeypatch.setattr(main, "list_pending", lambda: [req])
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    page = client.get("/").text
    assert "Waiting for your decision · 1" in page and "Room belongs to another department" in page and "back=/" in page


def test_check_in_sits_on_the_next_booking_line(client, sign_in_as, dash, monkeypatch):
    sign_in_as(STUDENT)
    now = main.datetime.now()
    if now.hour >= 23:
        pytest.skip("Too close to midnight.")
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [
        {**todays("student-1"), "start_time": "00:00", "end_time": "23:59", "resource_name": "Study Room A"}])
    page = client.get("/").text
    assert "Next: Study Room A" in page and "/bookings/7/checkin" in page and 'id="now-card"' not in page


# ---------------- Book a room: finishing touches ----------------
def test_day_view_book_starts_at_the_first_free_hour():
    rule = main.rule_for("Study Room")
    later = (date.today() + timedelta(days=3)).isoformat()
    busy = [{"start_time": "00:00", "end_time": "10:00"}, {"start_time": "10:30", "end_time": "12:00"}]
    assert main._first_free(busy, rule, later) == ("12:00", "13:00")       # 10:00-10:30 is too short
    assert main._first_free([{"start_time": "00:00", "end_time": "24:00"}], rule, later) is None


def test_booking_length_reads_as_words():
    assert main._length_text(120) == "2 hours"
    assert main._length_text(90) == "1 hour 30 min"
    assert main._length_text(30) == "30 minutes"


def test_admins_find_rooms_rather_than_book_them(client, sign_in_as, monkeypatch):
    monkeypatch.setattr(main, "list_resources", lambda **kw: [])
    sign_in_as(ADMIN)
    page = client.get("/book?view=day").text
    assert "<title>Find a room" in page and "My bookings" not in page
    assert 'href="/bookings" class="nav-link' in page          # one item, so a plain link, not a menu


def test_a_clash_with_your_own_booking_offers_a_clear_slot(monkeypatch):
    held = [{"start_time": "15:27", "end_time": "17:30"}]
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: False)
    monkeypatch.setattr(main, "blocked_resources", lambda *a, **kw: {})
    monkeypatch.setattr(main, "_my_overlaps", lambda session, d, s, e: held if s < "17:30" else [])
    later = (date.today() + timedelta(days=3)).isoformat()
    room = {"resource_id": 9}
    rule = main.rule_for("Study Room")
    assert main._clear_slot({}, room, rule, later, "17:00", "19:00", held) == ("17:30", "19:30")


# ---------------- My bookings ----------------
def _b(**kw):
    base = {"booking_id": 1, "resource_id": 3, "user_id": "student-1", "booking_date": date.today().isoformat(),
            "start_time": "09:00", "end_time": "10:00", "status": "confirmed", "purpose": "", "checked_in": None,
            "checked_out": None, "booked_end": None, "booked_start": None}
    return {**base, **kw}


def test_a_past_confirmed_booking_reads_as_ended():
    old = _b(booking_date=(date.today() - timedelta(days=2)).isoformat())
    assert main._has_ended(old)
    assert "Ended · no check-in" in main.to_xml(main._status_badge(old))
    assert "Ended" in main.to_xml(main._status_badge({**old, "checked_in": "09:02"}))
    soon = _b(booking_date=(date.today() + timedelta(days=1)).isoformat())
    assert not main._has_ended(soon) and "Confirmed" in main.to_xml(main._status_badge(soon))


def test_dates_read_as_today_and_tomorrow():
    assert main._day_label(date.today().isoformat()) == "Today"
    assert main._day_label((date.today() + timedelta(days=1)).isoformat()) == "Tomorrow"


def test_staff_see_their_own_bookings_first(client, sign_in_as, monkeypatch):
    calls = []
    monkeypatch.setattr(main, "list_bookings", lambda **kw: calls.append(kw) or [])
    sign_in_as(STAFF)
    page = client.get("/bookings").text
    assert "My bookings" in page and all(c["user_id"] == STAFF["user_id"] for c in calls)
    calls.clear()
    page = client.get("/bookings?who=everyone&q=alex").text
    assert "Everyone" in page and all(c["user_id"] is None and c["search"] == "alex" for c in calls)
    assert all(c["skip_blocked"] for c in calls)                 # blocks have their own page


# ---------------- Requests: finishing touches ----------------
def _req(i, rid, start, end, who="Alex Chen"):
    return {**_mine_tomorrow(status="pending"), "booking_id": i, "resource_id": rid, "start_time": start,
            "end_time": end, "user_name": who, "university_id": "U1", "resource_department": "WMG",
            "resource_name": "IMC 105", "user_id": f"u{i}"}


def test_requests_for_the_same_room_and_time_are_flagged():
    a, b, c = _req(1, 5, "10:00", "12:00"), _req(2, 5, "11:00", "13:00", "Priya Shah"), _req(3, 5, "12:00", "14:00")
    clashes = main._request_clashes([a, b, c])
    assert clashes[1] == [b] and clashes[3] == [b] and clashes[2] == [a, c]


def test_a_decline_keeps_its_reason(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "get_booking", lambda bid: {**booking("student-1", "pending"), "purpose": "x"})
    rec = Recorder()
    monkeypatch.setattr(main, "set_booking_status", rec)
    client.post("/bookings/7/status?to=declined", data={"pick": "Room needed for teaching", "note": ""})
    assert rec.calls[-1] == (7, "declined") and rec.kwargs[-1] == {"note": "Room needed for teaching"}
    client.post("/bookings/7/status?to=declined", data={"pick": "Room now taken", "note": "Exam that day"})
    assert rec.kwargs[-1]["note"] == "Exam that day"                    # their own words win


def test_approve_all_skips_clashes(client, sign_in_as, monkeypatch, activity):
    sign_in_as(ADMIN)
    pending = [_req(1, 5, "10:00", "12:00"), _req(2, 5, "11:00", "13:00"), _req(3, 6, "10:00", "12:00")]
    monkeypatch.setattr(main, "list_pending", lambda: pending)
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: False)
    approved = []
    monkeypatch.setattr(main, "approve_booking", lambda bid: approved.append(bid) or True)
    r = client.post("/requests/approve-all")
    assert approved == [3] and "Approved 1 request. 2 skipped" in where(r)


def test_request_cards_show_clashes_and_a_quick_decline(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_pending", lambda: [_req(1, 5, "10:00", "12:00"), _req(2, 5, "11:00", "13:00", "Priya Shah")])
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: False)
    monkeypatch.setattr(main, "list_activity", lambda **kw: [])
    page = client.get("/requests").text
    assert "2 overlapping requests for" in page and "Priya Shah" in page   # grouped in one box
    assert "Room needed for teaching" in page and "Approve all" not in page   # nothing clean to approve in bulk


def test_requests_page_with_nothing_waiting(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_pending", lambda: [])
    monkeypatch.setattr(main, "list_activity", lambda **kw: [])
    r = client.get("/requests")
    assert r.status_code == 200 and "Nothing is waiting" in r.text


def test_blocked_times_splits_current_from_earlier(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    past = (date.today() - timedelta(days=3)).isoformat()
    blocks = [{**booking("admin-1", "blocked"), "booking_date": past, "purpose": "Exam: MSc", "building": "",
               "room_code": "", "user_name": "Jordan Patel"},
              {**booking("admin-1", "blocked"), "booking_id": 8, "purpose": "Other: Open day", "building": "",
               "room_code": "", "user_name": "Jordan Patel"}]
    monkeypatch.setattr(main, "list_blocks", lambda since=None: blocks)
    page = client.get("/blocks").text
    current, earlier = page.split("Earlier")[0], page.split("Earlier")[1]
    assert "Open day" in current and "/blocks/8/edit" in current and "data-confirm=" in current
    assert "MSc" in earlier and "/blocks/7/edit" not in earlier     # finished blocks cannot be edited


def test_reports_export_a_csv(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    row = {"booking_id": 1, "booking_date": TOMORROW, "start_time": "09:00", "end_time": "11:00",
           "resource_name": "Study Room A", "building": "Library", "room_code": "LIB-101", "resource_type": "Study Room",
           "user_name": "Alex Chen", "university_id": "U1", "role": "student", "purpose": "Revision, chapter 2",
           "outcome": "upcoming", "hours": 2.0}
    monkeypatch.setattr(main, "deep_dive", lambda *a, **kw: {"rows": [row], "title": "Last 30 days"})
    r = client.get("/reports/export?kind=period&value=30")
    assert r.headers["content-type"].startswith("text/csv")
    assert 'filename="bookings-period-last-30-days.csv"' in r.headers["content-disposition"]
    assert '"Revision, chapter 2",Still to come,2' in r.text            # commas in a purpose stay in one cell


@pytest.mark.parametrize("who", [STUDENT, STAFF])
def test_only_admins_can_export_reports(client, sign_in_as, who):
    sign_in_as(who)
    assert NO_ADMIN in where(client.get("/reports/export?kind=period&value=30"))


@pytest.mark.parametrize("kind", ["week", "month", "hour", "type", "building", "period"])
def test_every_breakdown_kind_has_a_layout(client, sign_in_as, monkeypatch, kind):
    """Each kind of report page renders (a new kind once crashed for want of a layout)."""
    sign_in_as(ADMIN)
    row = {"booking_id": 1, "booking_date": TOMORROW, "start_time": "09:00", "end_time": "11:00",
           "resource_name": "Study Room A", "building": "Library", "room_code": "LIB-101",
           "resource_type": "Study Room", "user_name": "Alex Chen", "university_id": "U1", "purpose": "",
           "outcome": "upcoming", "status": "confirmed"}
    d = {"kind": kind, "title": "T", "period": "P", "rows": [row], "total": 1, "kept": 1, "hours": 2.0,
         "average_hours": 2.0, "people": 1, "cancelled": 0, "cancellation_rate": 0, "no_show": 0, "no_show_rate": 0,
         "by_status": [("upcoming", 1)], "by_weekday": [{"label": "Mon", "value": 1}],
         "by_hour": [{"label": "09:00", "value": 1}], "by_type": [("Study Room", 1, 2.0)],
         "by_building": [("Library", 1, 2.0)], "top_resources": [("Study Room A", 1, 2.0)],
         "top_people": [("Alex Chen", 1, "U1 · student")], "busiest_day": "Mon", "peak_hour": "09:00",
         "by_week": [{"label": "30 Nov", "value": 1}], "first": date.today(), "last": date.today(),
         "by_date": [{"label": "Mon 30", "value": 1, "date": TOMORROW}]}
    html = main._breakdown_page({}, d)
    assert "Every booking" in main.to_xml(html)


# ---------------- Rooms and room displays ----------------
def test_room_display_never_shows_who_booked(monkeypatch):
    from datetime import datetime as dt
    now = dt(2026, 12, 2, 10, 0)
    monkeypatch.setattr(main, "slots_for", lambda rid, d: [
        {"start_time": "09:00", "end_time": "11:00", "user_name": "Alex Chen", "blocked": False, "purpose": "Revision"},
        {"start_time": "13:00", "end_time": "14:00", "user_name": "Sam Okafor", "blocked": False, "purpose": ""}])
    now_text, later = main._display_status(3, now)
    assert now_text == "In use until 11:00" and later == "13:00–14:00"
    assert "Alex" not in now_text + later and "Revision" not in now_text + later
    monkeypatch.setattr(main, "slots_for", lambda rid, d: [
        {"start_time": "09:00", "end_time": "12:00", "user_name": "Jordan Patel", "blocked": True,
         "purpose": "Maintenance"}])
    assert main._display_status(3, now)[0] == "Out of use until 12:00: Maintenance"
    monkeypatch.setattr(main, "slots_for", lambda rid, d: [])
    assert main._display_status(3, now)[0].startswith("Free for the rest of the day")


def _admin_room(**kw):
    return {**ROOM, "building": "Library", "room_code": "LIB-101", "capacity": 6, "notes": "", "icon": "",
            "features": "Whiteboard", "floor": "Ground floor", "department_id": 1, **kw}


def test_closing_a_room_with_bookings_asks_first(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "get_resource", lambda rid: _admin_room(is_active=True))
    monkeypatch.setattr(main, "future_bookings_for", lambda rid: [{**booking("student-1"), "university_id": "U1"}])
    switched, changed = Recorder(), Recorder()
    monkeypatch.setattr(main, "set_resource_active", switched)
    monkeypatch.setattr(main, "set_booking_status", changed)
    r = client.post("/resources/3/active?on=0")
    assert "This cancels 1 booking" in r.text and switched.calls == [] and changed.calls == []
    r = client.post("/resources/3/active?on=0", data={"confirm": "1"})
    assert switched.calls == [(3, False)] and changed.calls == [(7, "cancelled")]
    assert changed.kwargs == [{"note": "Room closed by an admin"}] and "1 booking cancelled" in where(r)


def test_deleting_a_booked_room_offers_inactive_instead(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "get_resource", lambda rid: _admin_room(is_active=True))
    monkeypatch.setattr(main, "delete_resource", lambda rid: False)
    r = client.post("/resources/3/delete")
    assert r.status_code == 200 and "Make it inactive instead" in r.text and "/resources/3/active?on=0" in r.text


def test_room_form_saves_department_floor_and_features(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "get_resource", lambda rid: _admin_room(is_active=True))
    monkeypatch.setattr(main, "list_departments", lambda: [{"department_id": 4, "name": "WMG"}])
    monkeypatch.setattr(main, "type_names", lambda: ["Study Room"])
    monkeypatch.setattr(main, "future_bookings_for", lambda rid: [])
    saved = Recorder()
    monkeypatch.setattr(main, "update_resource", saved)
    r = client.post("/resources/3/edit", data={
        "resource_name": "Study Room A", "resource_type": "Study Room", "capacity": "6", "building": "Library",
        "floor": "First floor", "room_code": "LIB-101", "notes": "", "is_active": "1", "department_id": "4",
        "feature": ["Projector", "Step-free access", "Not a real choice"], "features_other": "PCs x4, Projector"})
    assert "saved" in where(r)
    assert saved.kwargs[0] == {"department_id": 4, "floor": "First floor",
                               "features": "Projector, Step-free access, PCs x4"}


def test_room_displays_are_for_admins_only(client, sign_in_as, monkeypatch):
    monkeypatch.setattr(main, "list_resources", lambda **kw: [_admin_room(is_active=True)])
    monkeypatch.setattr(main, "_room_usage", lambda days=30: {})
    sign_in_as(STAFF)
    assert where(client.get("/resources")).startswith("/book")              # staff: basics only
    assert "Room displays" not in client.get("/bookings").text
    sign_in_as(ADMIN)
    page = client.get("/resources").text
    assert 'href="/resources/3/display"' in page and ">Display<" in page    # on each Rooms row



# ---------------- Sign in and Account ----------------
def test_sign_in_pauses_after_five_wrong_passwords(client, monkeypatch, activity):
    tries = []
    monkeypatch.setattr(main.auth, "sign_in", lambda email, password: tries.append(email) or None)
    for _ in range(5):
        assert "Email or password is incorrect" in where(client.post("/signin", data={"email": "a@x.com",
                                                                                     "password": "nope"}))
    r = client.post("/signin", data={"email": "a@x.com", "password": "nope"})
    assert "Too many attempts" in where(r) and len(tries) == 5        # the sixth never reaches the sign-in service
    assert "Too many attempts" not in where(client.post("/signin", data={"email": "b@x.com", "password": "nope"}))
    logged = [c for c in activity.calls if c[1] in ("signin.failed", "signin.paused")]
    assert logged and all("a…@x.com" in c[2] or "b…@x.com" in c[2] for c in logged)
    assert not any("nope" in c[2] for c in activity.calls)           # never the password


def test_a_wrong_password_keeps_the_email_but_not_in_the_address(client, monkeypatch):
    monkeypatch.setattr(main.auth, "sign_in", lambda email, password: None)
    r = client.post("/signin", data={"email": "alex@uni.ac.uk", "password": "nope"})
    assert "alex" not in r.headers["location"]                        # personal data stays out of URLs
    assert 'value="alex@uni.ac.uk"' in client.get(r.headers["location"]).text


def test_sessions_last_eight_hours(client, monkeypatch):
    monkeypatch.setattr(main.auth, "sign_in", lambda email, password: {"user_id": "student-1", "access_token": "t"})
    monkeypatch.setattr(main, "get_profile", lambda user_id: STUDENT)
    r = client.post("/signin", data={"email": "someone@example.com", "password": "pw"})
    assert "Max-Age=28800" in r.headers["set-cookie"]               # 8 hours, not FastHTML's default year


def test_download_my_data_has_only_my_bookings(client, sign_in_as, monkeypatch, activity):
    sign_in_as(STUDENT)
    asked = []
    monkeypatch.setattr(main, "list_bookings", lambda **kw: asked.append(kw) or [
        {**booking("student-1"), "building": "Library", "room_code": "LIB-101", "purpose": "Revision"}])
    monkeypatch.setattr(main, "my_waitlist", lambda *a, **kw: [])
    r = client.get("/account/export")
    assert r.headers["content-type"].startswith("text/csv") and "Revision" in r.text and "Alex" in r.text
    assert all(kw["user_id"] == "student-1" for kw in asked)
    assert activity.calls[-1][1] == "account.exported"


def test_signed_out_people_cannot_download_data(client):
    r = client.get("/account/export")
    assert r.status_code == 303 and "/signin" in r.headers["location"]


# ---------------- check in, check out and editing: finishing touches ----------------
def test_clearing_cookies_does_not_reset_wrong_codes(client, sign_in_as, monkeypatch, activity):
    sign_in_as(STUDENT)
    saved = Recorder(True)
    monkeypatch.setattr(main, "get_booking", lambda bid: todays("student-1"))
    monkeypatch.setattr(main, "check_in", saved)
    wrong = f"{(int(room_code_now()) + 5000) % 10000:04d}"
    for _ in range(main.CHECKIN_TRIES):
        client.post("/bookings/7/checkin", data={"code": wrong})
    client.cookies.clear()                                       # a fresh browser...
    sign_in_as(STUDENT)
    r = client.post("/bookings/7/checkin", data={"code": room_code_now()})
    assert "Too many wrong codes" in where(r) and saved.calls == []   # ...is still paused
    assert activity.calls[-1][1] == "booking.checkin_paused"


@pytest.mark.parametrize("path,ok", [
    ("/resources?status=active", True), ("/reports/week/2026-11-30", True), ("/reports", True),
    ("/bookings?who=everyone", True), ("//evil.example", False), ("https://evil.example", False),
])
def test_return_pages(path, ok):
    assert (main._back(path) == path) == ok


def test_check_out_asks_first():
    b = {**todays("student-1"), "checked_in": "09:00", "end_time": "23:59"}
    buttons = main._attendance_buttons(b)
    html = main.to_xml(buttons[0]) if buttons else ""
    assert not buttons or ("data-confirm=" in html and "will be free for others" in html)


def test_editing_checks_the_slot_without_clashing_with_itself(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_booking", lambda bid: {**_mine_tomorrow(), "resource_name": "Study Room A",
                                                          "building": "Library", "room_code": "LIB-101"})
    monkeypatch.setattr(main, "get_resource", lambda rid: {**ROOM, "department": "Library and Learning Resources"})
    asked = []
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: asked.append(kw) or False)
    monkeypatch.setattr(main, "blocked_resources", lambda *a, **kw: {})
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [_mine_tomorrow()])   # only the booking itself
    r = client.get(f"/bookings/check?resource_id=3&booking_date={TOMORROW}&start_time=11:00&end_time=12:00&exclude=7")
    assert "still free" in r.text and asked[0]["exclude_id"] == 7
    assert 'class="overlap-list"></span>' in r.text and 'data-request=""' in r.text   # not a request: no clash with itself
    assert "→" in r.text                                                    # before and after are shown


def test_edit_page_has_a_room_box_and_a_cancel_section(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_booking", lambda bid: {**_mine_tomorrow(), "resource_name": "Study Room A",
                                                          "building": "Library", "room_code": "LIB-101"})
    room = {**ROOM, "building": "Library", "room_code": "LIB-101", "capacity": 6, "notes": "", "icon": "",
            "department": "Library and Learning Resources", "features": "", "floor": ""}
    monkeypatch.setattr(main, "list_resources", lambda **kw: [room])
    monkeypatch.setattr(main, "get_resource", lambda rid: room)
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: False)
    monkeypatch.setattr(main, "blocked_resources", lambda *a, **kw: {})
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    page = client.get("/bookings/7/edit").text
    assert '<select name="resource_id"' in page and "Cancel this booking" in page and "data-confirm=" in page
    assert "Booking Date" not in page and ">Date<" in page



# ---------------- Activity log: finishing touches ----------------
def _log_entry(**kw):
    return {"at": "2026-12-02 10:00", "actor": "Alex Chen", "actor_role": "student", "action": "signin.ok",
            "details": "", "booking_id": None, "actor_id": "student-1", **kw}


def test_activity_opens_on_important_without_routine_sign_ins(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    asked = []
    monkeypatch.setattr(main, "list_activity", lambda **kw: asked.append(kw) or [])
    client.get("/activity")
    assert asked[0]["exclude_actions"] == ["signin.ok"]
    client.get("/activity?view=security")
    assert set(asked[1]["actions"]) == set(main.SECURITY_ACTIONS)
    client.get("/activity?view=all&person=student-1&frm=2026-12-01&to=2026-12-02")
    assert asked[2]["actor_id"] == "student-1" and str(asked[2]["frm"]) == "2026-12-01"


def test_security_entries_stand_out_and_automatic_ones_say_so(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_activity", lambda **kw: [
        _log_entry(action="signin.failed", actor="System", actor_role="automatic", actor_id=None,
                   details="Wrong email or password for stu…@example.com"),
        _log_entry(action="request.expired", actor="System", actor_role="automatic", actor_id=None)])
    page = client.get("/activity?view=all").text
    assert "security-row" in page and "badge security" in page and "Sign-in failed" in page
    assert "Automatic" in page and "Expired" in page


def test_activity_pages_fifty_at_a_time(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_activity", lambda **kw: [_log_entry(action="booking.created")] * kw["limit"])
    page = client.get("/activity").text
    assert "Show 50 more" in page and "limit=100" in page


def test_activity_csv_is_logged(client, sign_in_as, monkeypatch, activity):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_activity", lambda **kw: [_log_entry(action="booking.created", details="Room, 10:00")])
    r = client.get("/activity/export?view=booking")
    assert r.headers["content-type"].startswith("text/csv") and '"Room, 10:00"' in r.text
    assert activity.calls[-1][1] == "report.exported" and "Activity log (Bookings)" in activity.calls[-1][2]



# ---------------- Waitlist: finishing touches ----------------
def test_claiming_while_holding_something_else_is_a_request(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    made = Recorder(True)
    monkeypatch.setattr(main, "get_wait", lambda wid: _offer())
    monkeypatch.setattr(main, "create_booking", made)
    monkeypatch.setattr(main, "set_wait_status", Recorder(True))
    monkeypatch.setattr(main, "get_resource", lambda rid: ROOM)
    monkeypatch.setattr(main, "count_mine_on", lambda *a: 0)
    monkeypatch.setattr(main, "count_pending", lambda uid: 0)
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [HELD])
    assert "Claim as a request" in where(client.post("/waitlist/41/claim")) and made.calls == []
    r = client.post("/waitlist/41/claim", data={"as_request": "1"})
    assert "Request sent from the waitlist" in where(r) and made.kwargs == [{"status": "pending"}]


def test_live_offers_show_on_every_page(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "offers_for", lambda user_id: [{**_offer(), "seconds_left": 600}])
    page = client.get("/help").text
    assert "Study Room A is free" in page and 'data-countdown="600"' in page and "10:00</span> left" in page
    assert 'class="nav-count"' in page                                    # and a count on the menu


REAL_SWEEP = main._sweep_no_shows          # kept before the fixtures swap it for a recorder


def test_offers_pass_on_in_the_background(monkeypatch):
    """The background check moves lapsed offers on, without anyone opening the Waitlist page."""
    moved = Recorder()
    monkeypatch.setattr(main, "_refresh_waitlist", moved)
    monkeypatch.setattr(main, "release_no_shows", lambda: [])
    monkeypatch.setattr(main, "expire_requests", lambda: [])
    monkeypatch.setattr(main, "purge_old_activity", lambda: 0)
    REAL_SWEEP(force=True)
    assert moved.calls == [()]


def test_admin_can_remove_a_place_with_a_reason(client, sign_in_as, monkeypatch, activity):
    sign_in_as(ADMIN)
    status = Recorder(True)
    monkeypatch.setattr(main, "get_wait", lambda wid: {**_offer(), "status": "waiting", "user_name": "Alex Chen"})
    monkeypatch.setattr(main, "set_wait_status", status)
    assert "Say why" in where(client.post("/waitlist/41/remove", data={"note": " "}))
    r = client.post("/waitlist/41/remove", data={"note": "Duplicate place"})
    assert "Alex Chen removed" in where(r) and status.kwargs[-1] == {"note": "Duplicate place"}
    assert activity.calls[-1][1] == "waitlist.removed"


# ---------------- Help and privacy: kept in step with the app ----------------
def test_help_numbers_come_from_the_settings(client, monkeypatch):
    monkeypatch.setattr(main, "IDLE_MINUTES", 7)
    monkeypatch.setattr(main, "KEEP_SIGNINS_DAYS", 45)
    page = client.get("/help").text
    assert "signed out after 7 minutes of inactivity" in page and "45 days" in page
    assert "1 hours" not in page and "Up to 12 weeks ahead" in page              # lecture halls and classrooms
    assert "never who booked it" in page and "Download my data" in page
    for anchor in ("booking", "approval", "checking-in", "changes", "waitlist", "signing-in", "privacy"):
        assert f'href="#{anchor}"' in page and f'id="{anchor}"' in page


def test_help_has_a_section_for_your_role(client, sign_in_as):
    sign_in_as(ADMIN)
    assert "For admins" in client.get("/help").text
    sign_in_as(STAFF)
    page = client.get("/help").text
    assert "For staff" in page and "For admins" not in page


# ---------------- side panels: finishing touches ----------------
def test_next_free_reads_naturally():
    from datetime import datetime as dt
    rule = main.rule_for("Study Room")                      # open all day
    at = dt(2026, 12, 2, 10, 0)
    s = lambda a, b: {"start_time": a, "end_time": b}
    assert main._next_free([], rule, at) == "Free for the rest of the day"
    assert main._next_free([s("14:00", "15:00")], rule, at) == "Free now until 14:00"
    assert main._next_free([s("09:00", "11:00"), s("11:00", "12:00"), s("15:00", "16:00")], rule, at) \
        == "Next free: 12:00–15:00"
    lab = main.rule_for("Computer Lab")                     # 08:00-22:00
    assert main._next_free([], lab, dt(2026, 12, 2, 23, 0)) == "Closed for the rest of today"


def test_an_ended_booking_offers_book_again_not_check_out(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    b = {**_mine_tomorrow(), "booking_date": yesterday, "checked_in": "10:01", "resource_name": "Study Room A",
         "building": "Library", "room_code": "LIB-101", "resource_type": "Study Room", "university_id": "U1",
         "user_name": "Alex Chen"}
    monkeypatch.setattr(main, "get_booking", lambda bid: b)
    monkeypatch.setattr(main, "get_resource", lambda rid: {**ROOM, "features": "", "floor": "", "capacity": 4})
    page = client.get("/bookings/7/panel").text
    assert "Book again" in page and "Check out" not in page and "Confirmed" not in page
    assert "Finished at" not in page and 'loading="lazy"' in page   # the time is in the header; map loads lazily


def test_room_info_speaks_to_the_reader(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    room = {**ROOM, "building": "IMC", "room_code": "IMC1.05", "capacity": 40, "notes": "", "icon": "💻",
            "features": "Projector", "floor": "First floor", "department": "WMG", "is_active": True,
            "resource_type": "Computer Lab"}
    monkeypatch.setattr(main, "get_resource", lambda rid: room)
    monkeypatch.setattr(main, "slots_for", lambda rid, d: [])
    page = client.get("/resources/3/info").text
    assert "you would need an admin's approval" in page and "No step-free access listed" in page
    assert "💻 Computer Lab" not in page                                 # the icon is in the header only


# ---------------- Dashboard: second pass ----------------
def test_nothing_coming_up_is_not_nothing_booked(client, sign_in_as, dash, monkeypatch):
    sign_in_as(STUDENT)
    past = {**_mine_tomorrow(), "booking_date": (date.today() - timedelta(days=2)).isoformat(), "status": "completed",
            "resource_name": "Study Room A"}
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [past])
    page = client.get("/").text
    assert "Nothing coming up" in page and "Book Study Room A again" in page and "Nothing booked yet" not in page
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])
    assert "Nothing booked yet" in client.get("/").text


def test_banner_shows_requests_and_waitlist_chips(client, sign_in_as, dash, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [{**_mine_tomorrow(), "status": "pending"}])
    monkeypatch.setattr(main, "my_waitlist", lambda *a, **kw: [{**_offer(), "status": "waiting"}])
    page = client.get("/").text
    assert "1 request waiting" in page and "Waiting for 1 room" in page


def test_admin_sees_what_needs_them(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "activity_today", lambda: {"made": 0, "cancelled": 0, "decisions": 0, "security": 2})
    page = client.get("/").text
    assert "Campus at a glance" in page and "Needs you" in page and "2 security alerts" in page
    assert "Needs attention" not in page and "things need you" not in page and 'class="stat-flag' not in page


def test_glance_is_all_clear_when_nothing_needs_doing(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "activity_today", lambda: {"made": 0, "cancelled": 0, "decisions": 0, "security": 0})
    page = client.get("/").text
    assert "All clear" in page and "nothing needs you right now" in page and 'class="nu-chip' not in page


def test_a_room_closed_for_maintenance_is_not_a_job(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "activity_today", lambda: {"made": 0, "cancelled": 0, "decisions": 0, "security": 0})
    block = {**booking("admin-1", "blocked"), "booking_date": date.today().isoformat(), "start_time": "00:00",
             "end_time": "23:59", "purpose": "Maintenance: lights", "resource_name": "AI Lab 1"}
    monkeypatch.setattr(main, "list_blocks", lambda since=None: [block])
    page = client.get("/").text
    assert "All clear" in page
    if main.datetime.now().strftime("%H:%M") < "23:59":
        assert "1\u00a0room\u00a0closed" in page.replace("&nbsp;", "\u00a0")    # kept on one line


def _pending_req(bid, start, end, made_days_ago=0):
    return {**booking(f"user-{bid}", "pending"), "booking_id": bid, "resource_id": 5, "resource_name": "IMC 105",
            "start_time": start, "end_time": end, "user_department": None, "resource_department": None,
            "university_id": "U1", "purpose": "", "user_role": "student",
            "created_at": main.datetime.now() - timedelta(days=made_days_ago)}


def test_needs_you_finds_clashes_and_old_requests():
    now = main.datetime.now()
    t = {"no_shows_today": 0}
    jobs = main._needs_you({}, t, [_pending_req(1, "10:00", "11:00", 3), _pending_req(2, "10:30", "11:30")], now)
    titles = [j["title"] for j in jobs]
    assert "2 requests clash" in titles and "1 request waiting 2+ days" in titles
    assert all(j["about"] == "requests" for j in jobs)
    # Decide one of them and both jobs go away by themselves.
    assert main._needs_you({}, t, [_pending_req(2, "10:30", "11:30")], now) == []


def test_needs_you_orders_urgent_first_and_flags_the_right_tile(monkeypatch):
    monkeypatch.setattr(main, "activity_today", lambda: {"security": 3})
    jobs = main._needs_you({}, {"no_shows_today": 2}, [_pending_req(1, "10:00", "11:00", 3)], main.datetime.now())
    assert [j["tone"] for j in jobs] == ["risk", "warn", "warn"]
    assert jobs[0]["about"] == "security" and jobs[-1]["about"] == "today"
    assert "\u2011" in jobs[-1]["title"]                 # "no-shows" never splits at the hyphen


def test_seen_hides_a_job_until_something_new_happens(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    count = {"n": 2}
    monkeypatch.setattr(main, "activity_today", lambda: {"made": 0, "cancelled": 0, "decisions": 0,
                                                         "security": count["n"]})
    assert "2 security alerts" in client.get("/").text
    client.post("/attention/seen", data={"key": "security:2"})
    page = client.get("/").text
    assert "2 security alerts" not in page and "All clear" in page
    count["n"] = 3                                         # a new alert: it comes back
    assert "3 security alerts" in client.get("/").text


def test_only_admins_can_mark_jobs_seen(client, sign_in_as):
    sign_in_as(STUDENT)
    r = client.post("/attention/seen", data={"key": "security:2"})
    assert r.status_code in (302, 303) and "/attention" not in r.headers.get("location", "")


def test_requests_page_filters_clashes_and_old(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_pending", lambda: [_pending_req(1, "10:00", "11:00", 3), _pending_req(2, "10:30", "11:30"),
                                                       {**_pending_req(3, "15:00", "16:00"), "resource_id": 9}])
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    monkeypatch.setattr(main, "has_clash", lambda *a: False)
    monkeypatch.setattr(main, "booking_records", lambda ids: {})
    monkeypatch.setattr(main, "list_activity", lambda **kw: [])
    page = client.get("/requests?reason=clash").text
    assert "Clashing (2)" in page and "Waiting 2+ days (1)" in page
    assert page.count('class="rq-row') == 2
    assert client.get("/requests?reason=old").text.count('class="rq-row') == 1


def test_greeting_fits_the_time_of_day():
    from datetime import datetime as dt
    assert main._greeting(dt(2026, 12, 2, 9)) == "Good morning"
    assert main._greeting(dt(2026, 12, 2, 14)) == "Good afternoon"
    assert main._greeting(dt(2026, 12, 2, 20)) == "Good evening"


@pytest.mark.parametrize("who", [STUDENT, STAFF])
def test_profile_menu_does_not_repeat_my_bookings(client, sign_in_as, monkeypatch, who):
    sign_in_as(who)
    person = {**who, "email": "someone@example.com"}
    menu = main.to_xml(main.ui.ProfileMenu(person))
    assert "My bookings" not in menu and "Account" in menu and "Help and privacy" in menu
    assert 'href="/bookings"' in main.to_xml(main.ui.NavBar(person, "/"))   # still in the top bar


# ---- Week view cap: busy days show 8, the rest behind "+N more" / Expand ----

def _busy_day(n, day=None):
    base = _cal_rows()[1]
    day = day or TOMORROW
    return [{**base, "booking_id": 100 + i, "resource_id": 200 + i, "resource_name": f"Room {i}",
             "booking_date": day, "start_time": f"{8 + i // 2:02d}:{30 * (i % 2):02d}",
             "end_time": f"{9 + i // 2:02d}:{30 * (i % 2):02d}"} for i in range(n)]


def test_a_busy_day_shows_eight_and_offers_the_rest(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "bookings_between", lambda a, b: _busy_day(12))
    page = client.get(f"/?cal=1&view=week&from={TOMORROW}").text
    assert page.count("mc-more-item") == 4 + page.count(".mc-more-item")      # 4 hidden entries (plus CSS)
    assert "+4 more" in page and "Expand calendar" in page and "Collapse calendar" in page


def test_a_quiet_week_has_no_cap_or_expand_button(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "bookings_between", lambda a, b: _busy_day(8))
    page = client.get(f"/?cal=1&view=week&from={TOMORROW}").text
    assert 'class="mc-day-more' not in page and 'mc-expand"' not in page and 'mc-more-item"' not in page


def test_today_starts_at_what_is_on_now():
    today = date.today().isoformat()
    rows = _busy_day(12, day=today)
    now = main.datetime.combine(date.today(), main.datetime.min.time()).replace(hour=11, minute=10)
    shown = main._cal_shown(list(range(12)), rows, today, now=now)
    # Rows 0-4 ended by 11:10, so the day would open at row 5; it starts at row 4
    # instead so that a full 8 still show (rows 4-11).
    assert shown == set(range(4, 12))
    early = now.replace(hour=9, minute=40)                  # rows 0-1 over: opens at row 2
    assert main._cal_shown(list(range(12)), rows, today, now=early) == set(range(2, 10))
    late = now.replace(hour=23)
    assert main._cal_shown(list(range(12)), rows, today, now=late) == set(range(4, 12))   # the last 8
    blocked = [{**rows[0], "status": "blocked", "start_time": "00:00", "end_time": "23:59"}] + rows[1:]
    assert main._cal_shown(list(range(12)), blocked, today, now=now) == set(range(4, 12))   # a block is not "now"
    other = main._cal_shown(list(range(12)), _busy_day(12), today, now=now)
    assert other == set(range(8))                                                   # other days: the first 8


# ---- Calendar filters live behind one Filters button ----

def test_admin_calendar_has_a_filters_button(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_resources", lambda **kw: [{"building": "Library"}, {"building": "Oculus"}])
    card = client.get("/calendar/mine?view=week").text
    assert 'class="cal-filters"' in card and "Filters" in card and 'class="cf-count"' not in card
    assert card.count('class="cf-row"') == 3 and "Blocks (out of use)" in card and 'class="rp-input cf-building"' in card
    assert 'class="cf-summary"' not in card and "chip-row mc-extras" not in card


def test_active_filters_show_a_count_and_say_what_is_shown(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_resources", lambda **kw: [{"building": "Library"}])
    card = client.get("/calendar/mine?view=week&layers=bookings,requests&building=Library").text
    assert '<span class="cf-count">2</span>' in card
    assert "Showing bookings and requests · Library only" in card and 'class="cf-reset"' in card


def test_staff_filter_is_their_department(client, sign_in_as, dash):
    sign_in_as(STAFF)
    card = client.get("/calendar/mine?view=week&dept=1").text
    assert "My department&#x27;s rooms" in card or "My department's rooms" in card
    assert '<span class="cf-count">1</span>' in card and "cf-building" not in card


def test_students_have_no_filters_button(client, sign_in_as, dash):
    sign_in_as(STUDENT)
    assert 'class="cal-filters"' not in client.get("/calendar/mine?view=week").text


# ---- Final dashboard pass: wording that is true and clear ----

def test_decision_list_says_soonest_first_and_flags_clashes(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    a = {**_pending_req(1, "10:00", "12:00"), "user_name": "Callum Rahman"}
    b = {**_pending_req(2, "11:00", "13:00"), "user_name": "Kofi Adeyemi"}
    monkeypatch.setattr(main, "list_pending", lambda: [a, b])
    monkeypatch.setattr(main, "my_overlaps", lambda *x: [])
    page = client.get("/").text
    assert "Soonest first" in page and "Oldest first" not in page
    assert "Clashes with Kofi Adeyemi" in page and "Clashes with Callum Rahman" in page


def test_in_use_tile_says_nothing_is_running(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    snap = main.today_snapshot()
    monkeypatch.setattr(main, "today_snapshot", lambda: {**snap, "in_use_now": 0, "checked_in_now": 0})
    page = client.get("/").text
    assert "Nothing running right now" in page and "resources with a booking running" not in page


def test_one_old_request_is_not_called_the_oldest():
    jobs = main._needs_you({}, {"no_shows_today": 0}, [_pending_req(1, "10:00", "11:00", 3)], main.datetime.now())
    assert jobs[0]["title"] == "1 request waiting 2+ days" and jobs[0]["detail"].startswith("Asked ")
    two = main._needs_you({}, {"no_shows_today": 0},
                          [_pending_req(1, "10:00", "11:00", 3), {**_pending_req(2, "15:00", "16:00", 4), "resource_id": 9}],
                          main.datetime.now())
    assert two[0]["title"] == "2 requests waiting 2+ days" and two[0]["detail"].startswith("Oldest asked ")


def test_today_offers_earlier_bookings_at_the_top(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    today = date.today().isoformat()
    rows = _busy_day(12, day=today)
    monkeypatch.setattr(main, "bookings_between", lambda a, b: rows)
    now = main.datetime.now()
    shown = main._cal_shown(list(range(12)), rows, today)
    page = client.get(f"/?cal=1&view=week&from={today}").text
    earlier, later = min(shown), 12 - max(shown) - 1
    if earlier:
        page = page.replace("&nbsp;", "\u00a0")
        assert f"+{earlier} earlier" in page and page.index(f"+{earlier} earlier") < page.index("Room\u00a00<")
    if later:
        assert f"+{later} more" in page


def test_booking_panel_says_status_and_place_once(client, sign_in_as, monkeypatch):
    rows = {r["booking_id"]: r for r in _cal_rows()}
    monkeypatch.setattr(main, "get_booking", lambda bid: rows.get(bid))
    monkeypatch.setattr(main, "get_resource", lambda rid: {"capacity": 6, "features": "Whiteboard", "floor": "Ground floor"})
    sign_in_as(ADMIN)
    panel = client.get("/bookings/2/panel").text
    assert "<dt>Status</dt>" not in panel                          # the badge under the title says it
    assert panel.count("Library · Ground floor · LIB-101") == 1    # the Where row, with the floor
    assert "up to 4 hours · twice a day" in panel                  # Study Room: 4 hours, twice a day
    detail = main._calendar_detail(rows[2], ADMIN, True, True, "/")
    assert "Status" in main.to_xml(detail)                            # the fallback pop-up keeps its status row


# ---- Second dashboard check ----

def test_request_panel_wording_and_clash(client, sign_in_as, monkeypatch):
    rows = {r["booking_id"]: r for r in _cal_rows()}
    req = {**rows[3], "booking_date": TOMORROW}
    rival = {**req, "booking_id": 9, "user_name": "Kofi Adeyemi", "start_time": "10:30", "end_time": "11:30"}
    monkeypatch.setattr(main, "get_booking", lambda bid: req if bid == 3 else rows.get(bid))
    monkeypatch.setattr(main, "get_resource", lambda rid: {"capacity": 6, "features": "", "floor": ""})
    monkeypatch.setattr(main, "list_pending", lambda: [req, rival])
    sign_in_as(ADMIN)
    panel = client.get("/bookings/3/panel").text
    assert "Requested by" in panel and "Booked by" not in panel
    assert "Room&#x27;s department" in panel or "Room's department" in panel
    assert "This is a request. The room isn" in panel and "Clashes with Kofi Adeyemi" in panel


def test_block_panel_wording(client, sign_in_as, monkeypatch):
    rows = {r["booking_id"]: r for r in _cal_rows()}
    monkeypatch.setattr(main, "get_booking", lambda bid: rows.get(bid))
    monkeypatch.setattr(main, "get_resource", lambda rid: {"capacity": 6, "features": "", "floor": ""})
    sign_in_as(ADMIN)
    panel = client.get("/bookings/4/panel").text
    assert "so nobody can book it at this time" in panel and "booked then" not in panel


def test_week_count_is_bookings_only(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    busy = _busy_day(5) + [{**_busy_day(1)[0], "booking_id": 999, "status": "pending"},
                           {**_busy_day(1)[0], "booking_id": 998, "status": "blocked"}]
    monkeypatch.setattr(main, "bookings_between", lambda a, b: busy)
    page = client.get(f"/?cal=1&view=week&from={TOMORROW}").text
    assert 'title="5 bookings on this day"' in page


def test_month_day_list_shows_eight_then_show_all(client, sign_in_as, dash, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "bookings_between", lambda a, b: _busy_day(12))
    page = client.get(f"/?cal=1&view=month&from={TOMORROW}&day={TOMORROW}").text
    assert "Show all 12" in page and "Lighter to darker: quieter to busier" in page
    assert "No-show</span>" not in page.split('class="wcal-legend"')[1][:800]


def test_calendar_names_keep_their_number():
    assert main._keep_tail("Collaboration Hub 1") == "Collaboration Hub 1"
    assert main._keep_tail("Library Study Room 3.04") == "Library Study Room\u00a03.04"
    assert main._keep_tail("Humanities H0.52") == "Humanities H0.52"        # long codes may move down whole
    assert main._keep_tail("Maths and Stats Drop-in") == "Maths and Stats Drop\u2011in"
    assert main._keep_tail("Library") == "Library"



def test_a_future_booking_cannot_be_marked_completed(client, sign_in_as, monkeypatch):
    rows = {r["booking_id"]: r for r in _cal_rows()}
    future = {**rows[2], "booking_date": TOMORROW}
    monkeypatch.setattr(main, "get_booking", lambda bid: future)
    monkeypatch.setattr(main, "get_resource", lambda rid: {"capacity": 6, "features": "", "floor": ""})
    sign_in_as(ADMIN)
    panel = client.get("/bookings/2/panel").text
    assert "Cancel booking" in panel and "Mark completed" not in panel


def test_no_show_is_hyphenated_and_blocks_say_out_of_use(client, sign_in_as, dash, monkeypatch):
    assert main.STATUS_LABELS["no_show"] == "No-show"
    sign_in_as(ADMIN)
    rows = _cal_rows()
    monkeypatch.setattr(main, "bookings_between", lambda a, b: rows)
    page = client.get("/?cal=1&view=week").text
    assert "· Out of use" in page and "· Unavailable" not in page



def test_hover_text_matches_the_panel_for_an_ended_booking():
    ended = {**_cal_rows()[1], "booking_date": "2020-01-01", "status": "confirmed", "checked_in": None}
    assert main._status_word(ended) == "Ended · no check-in"
    assert main._status_word({**ended, "checked_in": "10:01"}) == "Ended"
    assert main._status_word({**ended, "status": "blocked"}) == "Out of use"



# ---- Signed out after 30 minutes of inactivity ----

def _clock(monkeypatch, start=1_000_000.0):
    import time as _t
    now = [start]
    monkeypatch.setattr(main, "time", types.SimpleNamespace(time=lambda: now[0], sleep=_t.sleep))
    return now


def test_idle_for_thirty_minutes_signs_you_out(client, sign_in_as, dash, monkeypatch):
    now = _clock(monkeypatch)
    sign_in_as(STUDENT)
    assert client.get("/").status_code == 200
    now[0] += 29 * 60                                      # 29 minutes later: still signed in
    assert client.get("/").status_code == 200
    now[0] += 29 * 60                                      # each visit restarts the clock
    assert client.get("/").status_code == 200
    now[0] += 30 * 60 + 1                                  # then just over 30 minutes idle
    r = client.get("/")
    assert r.status_code == 303 and "/signin" in r.headers["location"] and "inactivity" in r.headers["location"]
    assert client.get("/").headers["location"].startswith("/signin")     # really signed out


def test_using_the_page_keeps_you_signed_in(client, sign_in_as, dash, monkeypatch):
    now = _clock(monkeypatch)
    sign_in_as(STUDENT)
    now[0] += 4 * 60
    assert client.post("/alive").status_code == 204        # the page says it is being used
    now[0] += 4 * 60
    assert client.get("/").status_code == 200


def test_sign_in_page_and_help_say_the_same_time(client):
    assert "signed out after 30 minutes of inactivity" in client.get("/signin").text
    assert "signed out after 30 minutes of inactivity" in client.get("/help").text



def test_requests_page_new_wording(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_pending", lambda: [])
    monkeypatch.setattr(main, "list_activity", lambda **kw: [
        {"at": "2026-11-30 10:00", "action": "request.expired", "details": "old style", "booking_id": 5, "actor": "System"}])
    monkeypatch.setattr(main, "bookings_by_ids", lambda ids: [
        {"booking_id": 5, "resource_name": "Robotics Lab 1", "booking_date": "2026-11-30", "start_time": "10:00",
         "end_time": "11:00", "user_name": "Xin Dimitrov", "decision_note": "Not decided in time"}])
    page = client.get("/requests").text
    assert "Bookings that need an admin" in page and "Soonest first" in page
    assert "One request can need approval for both reasons" not in page and "Second resource" not in page
    assert "Robotics Lab 1 · Mon 30 Nov 10:00–11:00 (for Xin Dimitrov) · Not decided in time" in page
    assert ">Automatic<" in page and ">System<" not in page


# ---- Block a resource: rooms grouped by building ----

def test_block_form_groups_rooms_by_building(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    rooms = [{"resource_id": 1, "resource_name": "Silent Pod 1", "building": "Library", "room_code": "LIB-G04",
              "resource_type": "Study Room", "capacity": 1, "icon": "", "notes": "", "is_active": True},
             {"resource_id": 2, "resource_name": "Business School WBS0.004", "building": "Business School",
              "room_code": "WBS0.004", "resource_type": "Classroom", "capacity": 30, "icon": "", "notes": "",
              "is_active": True}]
    monkeypatch.setattr(main, "list_resources", lambda **kw: rooms)
    monkeypatch.setattr(main, "_booked_for", lambda *a: set())
    monkeypatch.setattr(main, "_blocked_for", lambda *a: {})
    page = client.get("/blocks/new?rid=1").text
    assert page.count('class="rc-building"') == 2 and ">Library<" in page and ">Business School<" in page
    assert "Select all" in page and ">Study rooms<" in page and ">Classrooms<" in page
    assert ">Room info<" in page and ">Info<" not in page and "Quick" not in page
    assert ">LIB-G04 · Study Room<" in page and ">Classroom<" in page          # the code is not repeated
    assert "1 chosen" in page and "Nobody can book them during the block" in page
    assert page.index('name="reason"') < page.index('name="repeat"')            # no gap before Reason


def test_block_repeats_weekdays_and_every_two_weeks():
    # Mon 7 Dec 2026 to Sun 20 Dec 2026
    weekdays = main._block_dates("2026-12-07", "weekdays", "2026-12-20")
    assert len(weekdays) == 10 and "2026-12-12" not in weekdays and "2026-12-13" not in weekdays
    assert main._block_dates("2026-12-07", "fortnightly", "2026-12-31") == ["2026-12-07", "2026-12-21"]
    assert main._block_dates("2026-12-07", "nonsense", "2026-12-31") == ["2026-12-07"]
    assert "Cleaning" in main.BLOCK_REASONS and "Staff training" in main.BLOCK_REASONS


def test_a_block_can_repeat_for_half_a_year():
    days = main._block_dates("2027-01-04", "weekly", "2027-07-05")        # every week for six months
    assert len(days) == 27 and days[-1] == "2027-07-05"
    assert len(main._block_dates("2027-01-04", "daily", "2027-06-30")) == 178


# ---- Blocked times: repeating blocks, removing, menu count ----

def _blk(bid, day, made="2026-12-02 10:00", rid=3):
    return {**booking("admin-1", "blocked"), "booking_id": bid, "resource_id": rid, "booking_date": day,
            "start_time": "09:00", "end_time": "13:00", "purpose": "Exam: January assessments",
            "user_name": "Morgan Hale", "created_at": main.datetime.fromisoformat(made),
            "building": "Engineering", "room_code": "F1.07", "resource_name": "Engineering F1.07",
            "resource_type": "Lecture Hall"}


def test_repeating_block_shows_as_one_row(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    weekly = [_blk(10 + i, (date(2027, 1, 5) + timedelta(days=7 * i)).isoformat()) for i in range(4)]
    single = _blk(99, "2027-01-08", made="2026-12-01 09:00", rid=4)
    monkeypatch.setattr(main, "list_blocks", lambda since=None: weekly + [single])
    page = client.get("/blocks").text
    assert "Every week · Tue · 09:00–13:00" in page and "05 Jan – 26 Jan · 4 days left" in page
    assert "Remove all 4" in page and "Just Tue 05 Jan" in page and "/blocks/series/remove" in page
    assert ">Blocked by<" in page and "Blocked days still to come" in page
    assert ">Lecture Hall<" in page                       # the name already says the building and code
    assert 'data-confirm="Remove this block?"' in page and "return confirm(" not in page


def test_repeat_words():
    assert main._repeat_words(["2027-01-04", "2027-01-05", "2027-01-06"]) == "Every day"
    assert main._repeat_words(["2027-01-04", "2027-01-18"]) == "Every 2 weeks · Mon"
    assert main._repeat_words(["2027-01-08", "2027-01-11", "2027-01-12"]) == "Every weekday"
    assert main._repeat_words(["2027-01-04", "2027-01-09"]) == "2 dates"


def test_remove_every_day_of_a_repeating_block(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    days = {10 + i: _blk(10 + i, (date(2027, 1, 5) + timedelta(days=7 * i)).isoformat()) for i in range(3)}
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: days.get(bid))
    monkeypatch.setattr(main, "set_booking_status", changed)
    monkeypatch.setattr(main, "_freed", lambda *a: None)
    monkeypatch.setattr(main, "log_activity", lambda *a, **k: None)
    r = client.post("/blocks/series/remove", data={"ids": "10,11,12", "back": "/blocks"})
    assert "Block removed from 3 days" in where(r) and [c[0] for c in changed.calls] == [10, 11, 12]


def test_blocked_times_has_a_grey_count_in_the_menu(monkeypatch):
    now = main.datetime.now()
    monkeypatch.setattr(main, "list_blocks", lambda since=None: [_blk(1, "2027-01-05"), _blk(2, "2027-01-12")])
    assert main._nav_info({"role": "admin"}) == {"/blocks": 2}
    assert main._nav_info({"role": "student"}) == {}
    html = main.to_xml(main.ui.NavBar({**ADMIN, "email": "a@b.c"}, "/"))
    assert 'class="nav-count info"' in html


# ---------------- Waitlist (admin): grouped by slot ----------------
def _wait(wid, pos, name, rid=3, status="waiting", purpose="Group project meeting"):
    return {"wait_id": wid, "resource_id": rid, "resource_name": f"Room {rid}", "building": "Library",
            "room_code": f"LIB{rid}", "booking_date": TOMORROW, "start_time": "10:00", "end_time": "12:00",
            "position": pos, "user_name": name, "purpose": purpose, "status": status, "offer_until": "14:20"}


@pytest.fixture
def admin_waitlist(sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    waits = [_wait(1, 1, "Ola Ade", status="offered"), _wait(2, 2, "Ben Ray", purpose=""), _wait(3, 1, "Cy Dee", rid=4)]
    monkeypatch.setattr(main, "all_waiting", lambda: waits)
    monkeypatch.setattr(main, "waitlist_demand", lambda **kw: [
        {"label": "Room 3", "value": 2, "claimed": 0}, {"label": "Room 4", "value": 2, "claimed": 1},
        {"label": "Room 5", "value": 1, "claimed": 0}])
    return waits


def test_admin_waitlist_groups_people_under_each_slot(client, admin_waitlist):
    page = client.get("/waitlist").text
    assert page.count('class="wl-slot"') == 2
    assert "2 in queue" in page and "1 in queue" in page
    assert page.index("Ola Ade") < page.index("Ben Ray") < page.index("Cy Dee")
    assert page.count("Remove…") == 3


def test_admin_waitlist_shows_the_numbers(client, admin_waitlist):
    page = client.get("/waitlist").text
    for label in ("People waiting", "Slots", "Offered now", "Got a slot"):
        assert label in page
    assert "with someone queuing" in page and f"{main.OFFER_MINUTES} minutes to claim" in page


def test_admin_waitlist_badges_only_offers(client, admin_waitlist):
    page = client.get("/waitlist").text
    assert "Offered until 14:20" in page
    assert ">Waiting<" not in page


def test_admin_waitlist_chart_words(client, admin_waitlist):
    page = client.get("/waitlist").text
    assert "No one got a slot" in page and "1 got a slot" in page and "got it" not in page
    assert "How many people queued for each room, and how many got a slot" in page


def test_tied_top_bars_are_all_picked_out():
    html = str(ui.HBarChart([("A", 2), ("B", 2), ("C", 1)]))
    assert html.count("hbar-row top") == 2
    assert "hbar-row top" not in str(ui.HBarChart([("A", 2), ("B", 2)]))   # all tied: none stand out
    assert str(ui.HBarChart([("A", 1)])).count("hbar-row top") == 1


# ---------------- Rooms (admin): grouped by building, like Block a resource ----------------
@pytest.fixture
def rooms_page(sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    rooms = [_admin_room(resource_id=1, resource_name="Business School WBS0.004", building="Business School",
                         room_code="WBS0.004", resource_type="Classroom", is_active=True, department="Business School"),
             _admin_room(resource_id=2, resource_name="Camera Kit 1", building="Media Centre", room_code="MC-KIT1",
                         resource_type="Specialist Equipment", is_active=True, department=None),
             _admin_room(resource_id=3, resource_name="Old Store", building="Media Centre", room_code="MC-9",
                         resource_type="Classroom", is_active=False, department=None)]
    monkeypatch.setattr(main, "list_resources", lambda **kw: rooms)
    monkeypatch.setattr(main, "_room_usage", lambda days=30: {1: (4, 2.5)})
    return rooms


def test_rooms_are_grouped_by_building(client, rooms_page):
    page = client.get("/resources").text
    assert page.count('class="rc-building"') == 2
    assert "1 room" in page and "2 rooms · 1 unused · 1 out of use" in page
    assert "Ground floor · Classroom" in page                      # WBS0.004 is in the name, so not repeated
    assert "MC-KIT1 · Ground floor · Specialist Equipment" in page
    assert 'data-type="Specialist Equipment"' in page and ">Equipment<" in page


def test_rooms_stats_and_filter_links(client, rooms_page):
    page = client.get("/resources").text
    for label in ("Active", "Out of use", "Unused", "Busiest room"):
        assert label in page
    assert 'href="/resources?status=inactive"' in page and 'href="/resources?unused=1"' in page
    assert "Business School WBS0.004" in page.split("Busiest room")[1].split("All rooms")[0]


def test_rooms_filters_start_from_the_address(client, rooms_page):
    page = client.get("/resources?unused=1&rtype=Classroom").text
    assert 'data-show="unused" aria-pressed="true"' in page
    assert 'data-type="Classroom" aria-pressed="true"' in page


def test_switching_a_room_off_asks_but_switching_on_does_not(client, rooms_page):
    page = client.get("/resources").text
    assert "Take Camera Kit 1 out of use?" in page
    assert "Take Old Store out of use?" not in page                # already off: turning it on needs no question


# ---------------- Add / edit a room: sections, chips, building picker ----------------
@pytest.fixture
def room_form(sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_resources", lambda **kw: [_admin_room(building="Library"),
                                                             _admin_room(building="Oculus")])
    monkeypatch.setattr(main, "list_departments", lambda: [{"department_id": 1, "name": "Library"}])
    monkeypatch.setattr(main, "type_names", lambda: ["Classroom", "Study Room"])
    made = Recorder()
    monkeypatch.setattr(main, "create_resource", made)
    return made


ROOM_FORM = {"resource_name": "Study Room 9", "resource_type": "Study Room", "capacity": "4",
             "department_id": "", "floor": "Third floor", "room_code": "LIB3.09", "notes": "",
             "feature": ["Projector", "Wi-Fi"], "features_other": ""}


def test_add_room_form_has_sections_chips_and_rules(client, room_form):
    page = client.get("/resources/new").text
    for words in ("What it is", "Where it is", "Features", "Description", "Everyone sees this in Room info",
                  "Students and staff can book it as soon as you add it.", "Choose a type", "Add room",
                  "Can be booked", "A new building…", 'class="feat-chip"'):
        assert words in page
    assert "Study Room booking rules:" in page                # sent to the page for the rules line
    assert page.index(">Library<") < page.index(">Oculus<")


def test_add_room_with_a_new_building_and_switched_off(client, room_form):
    r = client.post("/resources/new", data={**ROOM_FORM, "building_pick": main.NEW_BUILDING,
                                            "building_new": "Science Hub", "is_active": "0"})
    assert "Study Room 9 added" in where(r)
    args, kw = room_form.calls[0], room_form.kwargs[0]
    assert args[2] == "Science Hub" and args[6] is False and kw["features"] == "Projector, Wi-Fi"


def test_add_room_with_an_existing_building_can_be_booked(client, room_form):
    client.post("/resources/new", data={**ROOM_FORM, "building_pick": "Oculus",
                                        "is_active": ["0", "1"]})        # the hidden 0, then the ticked switch
    args = room_form.calls[0]
    assert args[2] == "Oculus" and args[6] is True


def test_edit_room_page_moves_display_to_the_top(client, room_form, monkeypatch):
    monkeypatch.setattr(main, "get_resource", lambda rid: _admin_room(is_active=True))
    page = client.get("/resources/3/edit").text
    assert "Save changes" in page and "Delete this room" in page and "Remove this room" not in page
    assert page.index("Open check-in display") < page.index("What it is")
    assert "Changes show straight away in Find a room and Room info." in page


# ---------------- Activity log: grouped blocks, plain names, view chips ----------------
def test_activity_groups_a_block_series_into_one_row(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    days = ["Tue 09 Feb", "Mon 08 Feb", "Wed 10 Feb"]
    monkeypatch.setattr(main, "list_activity", lambda **kw: [
        _log_entry(at="2026-12-02 23:38", action="block.created", resource_id=3,
                   details=f"Lab 1 · {d} 00:00–24:00 · Maintenance") for d in days] + [
        _log_entry(at="2026-12-02 23:30", action="block.created", details="Lab 2 · Fri 12 Feb 09:00–11:00 · Exam")])
    page = client.get("/activity?view=all").text
    assert "Lab 1 · 3 days, Mon 08 Feb to Wed 10 Feb, 00:00–24:00 · Maintenance" in page
    assert "show days" in page and page.count(">Blocked<") == 2           # the series, and the one-off
    assert "Lab 2 · Fri 12 Feb 09:00–11:00 · Exam" in page


def test_activity_names_who_did_it_plainly(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_activity", lambda **kw: [
        _log_entry(action="signin.failed", actor="System", actor_role="automatic", actor_id=None,
                   details="Wrong email or password for stu…@example.com"),
        _log_entry(action="booking.no_show", actor="System", actor_role="automatic", actor_id=None),
        _log_entry(action="resource.updated", details="Camera Kit 1 (inactive)"),
        _log_entry(action="resource.updated", details="Camera Kit 1 (active)"),
        _log_entry(action="resource.updated", details="Camera Kit 1 (Specialist Equipment, active)")])
    page = client.get("/activity?view=all").text
    assert "Unknown person" in page and "Not signed in" in page and "System" in page and "🕒" not in page
    assert "Room switched off" in page and "Camera Kit 1: can&#x27;t be booked" in page.replace("'", "&#x27;")
    assert "Room switched on" in page and "Camera Kit 1: can be booked again" in page
    assert "Camera Kit 1 (Specialist Equipment, active)" in page          # a form edit keeps its own words


def test_activity_views_are_chips(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    monkeypatch.setattr(main, "list_activity", lambda **kw: [])
    page = client.get("/activity?view=block&q=lab").text
    assert 'class="log-views"' in page and 'value="block" name="view"' in page
    assert 'href="/activity?view=security&amp;q=lab"' in page or 'href="/activity?view=security&q=lab"' in page
    assert "Showing 0 · click a booking to open it" in page and "so far" not in page


# ---------------- Reports: plain wording and tidy numbers ----------------
def test_insights_have_no_shape_marks():
    html = str(ui.Insights([{"title": "T", "detail": "D", "tone": "down"}, {"title": "U", "detail": "E", "tone": ""}]))
    assert "▼" not in html and "▲" not in html and 'class="mark"' not in html


def test_stat_keeps_a_word_unit_on_the_same_line():
    html = str(ui.Stat("Decided in", "10.9", unit="hours"))
    assert "10.9 " in html or "10.9&nbsp;" in html
    assert " " not in str(ui.Stat("Rate", "9.8", unit="%"))


def test_long_bar_lists_show_the_top_eight_first():
    rows = [(f"B{i}", 20 - i) for i in range(15)]
    parts = main._capped_bars(rows)
    html = "".join(str(p) for p in parts)
    assert "bars-capped" in html and "Show all 15" in html
    assert len(main._capped_bars(rows[:9])) == 1                 # nine fit: no button for just one more


def test_least_booked_type_says_share_of_bookings():
    import analytics, inspect
    src = inspect.getsource(analytics)
    assert "% of bookings)" in src and "unused=1&sort=name" not in src


def test_reports_all_time_is_not_turned_into_30_days():
    assert main._report_days("0") == 0 and main._report_days("7") == 7 and main._report_days("5") == 30



# ---------------- Find a room: the same search card as Rooms ----------------
def test_find_a_room_uses_the_rooms_style_search(client, sign_in_as, campus):
    sign_in_as(STUDENT)
    page = client.get(f"/book?d={TOMORROW}&start=10:00&end=12:00&rtype=Study+Room").text
    for words in (">When<", ">Rooms<", "Step-free only", "Show booked too", "All types", "1 hour", "2 hours",
                  'placeholder="Any"', 'class="rc-building"'):
        assert words in page
    assert 'value="Study Room" checked' in page or 'checked value="Study Room"' in page or \
        ('value="Study Room"' in page and "checked" in page.split('value="Study Room"')[1][:40])
    assert "1 hr" not in page and "2 hrs" not in page and "Free all evening" not in page
    assert 'class="badge confirmed">Free<' not in page.split("<main")[1].split("<script")[0]   # no badge per row


def test_find_a_room_groups_free_rooms_by_building(client, sign_in_as, campus):
    sign_in_as(STUDENT)
    page = client.get(f"/book?d={TOMORROW}&start=10:00&end=12:00").text
    assert "free of" in page and 'class="rc-bname"' in page


# ---------------- Bookings list: chips, day headings, asking before cancelling ----------------
def _listed(i, day, owner="student-1", status="confirmed"):
    return {**booking(owner, status), "booking_id": i, "booking_date": day, "building": "Library",
            "room_code": "L1", "purpose": "", "university_id": "U1", "checked_in": None, "decision_note": None}


@pytest.fixture
def bookings_page(sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    later = (date.today() + timedelta(days=2)).isoformat()
    upcoming = [_listed(i, TOMORROW) for i in range(1, 4)] + [_listed(i, later) for i in range(4, 34)]
    asked = []

    def fake(upcoming=None, **kw):
        asked.append(kw)
        return list(upcoming_rows) if upcoming else []
    upcoming_rows = upcoming
    monkeypatch.setattr(main, "list_bookings", fake)
    return asked


def test_bookings_upcoming_has_day_headings_and_pages(client, bookings_page):
    page = client.get("/bookings").text
    assert "Tomorrow · 3 bookings" in page and "30 bookings" in page
    assert "Show 8 more" in page and "soon=50" in page


def test_bookings_status_is_chips(client, bookings_page):
    page = client.get("/bookings?status=pending").text
    assert 'class="log-views"' in page and ">Requests<" in page and ">No-show<" in page
    assert bookings_page[0]["status"] == "pending"


def test_cancelling_someone_elses_booking_asks_first(client, bookings_page):
    page = client.get("/bookings").text
    assert "Cancel Alex Chen&#x27;s booking?" in page or "Cancel Alex Chen's booking?" in page
    assert "They&#x27;ll see it was cancelled." in page or "They'll see it was cancelled." in page
    assert "btn btn-danger btn-sm" not in page.split("<main")[1]


def test_bookings_history_leaves_out_admin_blocks():
    import inspect, db
    assert "<> 'admin'" in inspect.getsource(db.list_bookings)


# ---------------- Booking form: request wording, purpose hint, edit page ----------------
def _form_room(**kw):
    return {**ROOM, "building": "Library", "room_code": "LIB-101", "capacity": 6, "icon": "", "floor": "", **kw}


def test_confirm_page_has_a_subtitle_and_purpose_hint(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_resource", lambda rid: _form_room())
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    page = client.get(f"/bookings/new?resource_id=3&d={TOMORROW}&at=14:00").text
    assert "Confirm your booking" in page and "Check the time, then confirm." in page
    assert 'placeholder="Group revision for the stats exam"' in page


def test_a_room_needing_approval_is_a_request_said_once(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "get_resource", lambda rid: _form_room(department="Business School"))
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    page = client.get(f"/bookings/new?resource_id=3&d={TOMORROW}&at=14:00").text
    assert "<title>Request this room" in page and "Request booking" in page
    room_box = page.split('class="book-room"')[1].split("</form>")[0].split('class="form-grid"')[0]
    assert "needs admin approval" not in room_box                       # said once, in the yellow box
    assert "belongs to Business School. Say in Purpose why you need it" in page


def test_edit_page_says_back_and_names_the_booking_when_cancelling(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    b = {**_mine_tomorrow(), "building": "Library", "room_code": "L1", "user_role": "student"}
    monkeypatch.setattr(main, "get_booking", lambda bid: b)
    monkeypatch.setattr(main, "get_resource", lambda rid: _form_room())
    monkeypatch.setattr(main, "list_resources", lambda **kw: [_form_room()])
    monkeypatch.setattr(main, "my_overlaps", lambda *a: [])
    page = client.get("/bookings/7/edit").text
    assert ">Back<" in page and "Cancel changes" not in page
    assert f"Camera Kit 1, {main._pretty_date(TOMORROW, '%a %d %b')} 10:00–12:00. This cannot be undone." in page


# ---------------- Staff calendar: an "All of campus" option, to look at only ----------------
def test_staff_can_look_at_the_whole_campus_but_only_look(client, sign_in_as, cal):
    sign_in_as(STAFF)
    card = client.get("/calendar/mine?view=week&dept=all").text
    assert "All of campus" in card and "Everything across campus, to look at only" in card
    assert "Library Room" in card and "/bookings/4/panel" in card          # others' bookings and blocks
    assert "Engineering Room" not in card                                   # someone else's request stays private
    assert "Campus calendar" not in card and "Needs you" not in card and "cf-building" not in card
    assert 'data-dept="all"' in card


def test_students_get_no_campus_option(client, sign_in_as, cal):
    sign_in_as(STUDENT)
    card = client.get("/calendar/mine?view=week&dept=all").text
    assert "All of campus" not in card and "Library Room" not in card


# ---------------- Account: course only for students, tiles open filtered lists ----------------
def test_account_hides_course_for_staff_and_links_to_privacy(client, sign_in_as, monkeypatch):
    sign_in_as(STAFF)
    monkeypatch.setattr(main, "list_bookings", lambda **kw: [])
    monkeypatch.setattr(main, "my_waitlist", lambda *a, **kw: [])
    page = client.get("/account").text
    assert "Not applicable" not in page and ">Course<" not in page
    assert 'href="/help#privacy"' in page and f"signed out after {main.IDLE_MINUTES} minutes" in page
    assert 'href="/bookings?status=no_show"' in page and 'href="/bookings?status=pending"' in page


def test_my_bookings_can_show_only_no_shows(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    asked = []
    monkeypatch.setattr(main, "list_bookings", lambda **kw: asked.append(kw) or [])
    page = client.get("/bookings?status=no_show").text
    assert asked[0]["status"] == "no_show" and "Showing only your no-shows." in page and "Show all my bookings" in page
    assert ">Upcoming<" not in page                                       # a no-show is always in the past


# ---------------- Change password: house layout, rules beside the fields ----------------
def test_change_password_page_layout_and_rules(client, sign_in_as):
    sign_in_as(STUDENT)
    page = client.get("/account/password").text
    assert "Pick one you don&#x27;t use anywhere else." in page or "Pick one you don't use anywhere else." in page
    assert 'class="pw-grid"' in page and 'href="/account"' in page and ">Back<" in page
    assert "Both new passwords match" in page and 'data-check="match"' in page
    assert "No more than 128 characters" not in page                       # still checked, just not listed
    assert "Signed in as Alex Chen" in page


def test_a_very_long_password_is_still_refused(client, sign_in_as):
    sign_in_as(STUDENT)
    long = "Aa1!" * 40
    r = client.post("/account/password", data={"current_password": "x", "new_password": long,
                                               "confirm_password": long})
    assert "no more than 128 characters" in where(r)


# ---------------- Help and privacy: matches the app as it is now ----------------
def test_help_describes_the_current_booking_page(client, sign_in_as):
    sign_in_as(STAFF)
    page = client.get("/help").text
    assert "Choose Step-free only" in page and "Rooms are grouped by building" in page
    assert "type or building" not in page and "Tick Step-free access" not in page
    assert "all of campus, to look at only" in page and "Times a day" in page
    assert '>Approval<' in page and "When it needs approval" not in page
    assert f"Last updated {main.HELP_UPDATED}" in page


def test_week_calendar_names_wrap_for_everyone():
    assert ".mc-week .mc-what{white-space:normal" in ui.CSS if hasattr(ui, "CSS") else True
    import inspect
    assert 'in {rem // 60} hr {rem % 60} min' in inspect.getsource(main)


def test_empty_waitlist_points_to_book_a_room_without_a_placeholder_heading(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "my_waitlist", lambda *a, **kw: [])
    monkeypatch.setattr(main, "waitlist_odds", lambda ids: {})
    page = client.get("/waitlist").text
    assert "Nothing here yet" not in page and "turn on Show booked too" in page
    assert 'href="/book?taken=1"' in page


def test_waitlist_odds_say_person_for_one(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "my_waitlist", lambda *a, **kw: [] if kw.get("active") is False else [
        {"wait_id": 1, "resource_id": 3, "resource_name": "Pod", "building": "Library", "room_code": "L1",
         "booking_date": TOMORROW, "start_time": "10:00", "end_time": "11:00", "status": "waiting",
         "position": 2, "minutes_left": 0, "seconds_left": 0}])
    monkeypatch.setattr(main, "waitlist_odds", lambda ids: {3: (1, 1)})
    page = client.get("/waitlist").text
    assert "freed for 1 of 1 person who waited" in page and "1 of 1 people" not in page


def test_a_room_line_that_only_repeats_the_name_is_left_out():
    assert "cell-sub" not in str(ui.Cell("Humanities H0.52", "Humanities H0.52"))
    assert "cell-sub" in str(ui.Cell("Silent Pod 1", "Library LIB-G04"))


# ---------------- Door screen and check-in: no repeats, calmer notes ----------------
def test_door_screen_does_not_repeat_the_name_and_reads_cleanly(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    room = _admin_room(resource_name="Humanities H0.52", building="Humanities", room_code="H0.52", is_active=True)
    monkeypatch.setattr(main, "get_resource", lambda rid: room)
    monkeypatch.setattr(main, "_display_status", lambda rid: ("Free for the rest of the day. Book it in Campus Booking.",
                                                              "Nothing else today"))
    page = client.get("/resources/3/display").text
    assert page.count("Humanities H0.52") == 2                              # the title and the heading only
    assert 'class="where"' not in page and ": book it" not in page


def test_too_early_check_in_is_a_note_not_an_error(client, sign_in_as, monkeypatch):
    sign_in_as(STUDENT)
    monkeypatch.setattr(main, "_attendance_target", lambda s, bid: (booking("student-1"), None))
    monkeypatch.setattr(main, "_check_in_problem", lambda b: "Check-in opens at 09:45, 15 minutes before your booking.")
    r = client.get("/bookings/7/checkin")
    assert "kind=info" in r.headers["location"]


# ---------------- Final check: one hour, calm wording ----------------
def test_hours_say_hour_for_one():
    assert main._hours(1) == "1 hour" and main._hours(3.5) == "3.5 hours" and main._hours(0) == "0 hours"


def test_final_wording_has_no_old_phrases():
    import inspect
    src = inspect.getsource(main)
    for old in ("e.g. projector", "Show booked rooms too", ": nobody checked in", '"You got it"',
                "to free the time you do not use", "Unspecified"):
        assert old not in src, old



# ---------------- senior staff decide requests for their own department's rooms ----------------
CS_STAFF = {**STAFF, "user_id": "staff-cs", "department": "Computer Science", "is_senior": True, "senior": True}
CS_JUNIOR = {**STAFF, "user_id": "staff-cs2", "department": "Computer Science", "is_senior": False}


def _request_for(room_dept, owner="student-2"):
    return {**booking(owner, "pending"), "resource_department": room_dept, "user_department": "Business School",
            "purpose": "Group project", "university_id": "U2"}


@pytest.mark.parametrize("to,expect", [("confirmed", "Request approved."), ("declined", "Request declined.")])
def test_staff_can_decide_a_request_for_their_departments_room(client, sign_in_as, monkeypatch, activity, to, expect):
    sign_in_as(CS_STAFF)
    approved, changed = Recorder(True), Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: _request_for("Computer Science"))
    monkeypatch.setattr(main, "approve_booking", approved)
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert expect in where(client.post(f"/bookings/7/status?to={to}"))
    assert (approved.calls if to == "confirmed" else [c[:2] for c in changed.calls]) == \
        ([(7,)] if to == "confirmed" else [(7, "declined")])


@pytest.mark.parametrize("room_dept,owner", [
    ("Media and Communication", "student-2"),          # another department's room
    ("Library and Learning Resources", "student-2"),   # a shared space: admins only
    (None, "student-2"),                               # no department at all
    ("Computer Science", "staff-cs"),                  # their own request
])
def test_staff_cannot_decide_other_requests(client, sign_in_as, monkeypatch, room_dept, owner):
    sign_in_as(CS_STAFF)
    approved, changed = Recorder(True), Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: _request_for(room_dept, owner))
    monkeypatch.setattr(main, "approve_booking", approved)
    monkeypatch.setattr(main, "set_booking_status", changed)
    client.post("/bookings/7/status?to=confirmed")
    client.post("/bookings/7/status?to=declined")
    assert approved.calls == []
    assert all(c[1] not in ("confirmed", "declined") for c in changed.calls)


def test_staff_cannot_cancel_a_confirmed_booking_in_their_department(client, sign_in_as, monkeypatch):
    sign_in_as(CS_STAFF)
    changed = Recorder()
    monkeypatch.setattr(main, "get_booking",
                        lambda bid: {**booking("student-2"), "resource_department": "Computer Science"})
    monkeypatch.setattr(main, "set_booking_status", changed)
    assert "only cancel your own" in where(client.post("/bookings/7/status?to=cancelled"))
    assert changed.calls == []


def test_staff_requests_page_lists_only_their_departments_rooms(client, sign_in_as, monkeypatch):
    sign_in_as(CS_STAFF)
    mine = {**_request_for("Computer Science"), "booking_id": 7, "resource_name": "AI Lab 1"}
    other = {**_request_for("Media and Communication"), "booking_id": 8, "resource_name": "Camera Kit 9"}
    monkeypatch.setattr(main, "list_pending", lambda: [mine, other])
    monkeypatch.setattr(main, "list_activity", lambda **kw: [])
    monkeypatch.setattr(main, "my_overlaps", lambda *a, **kw: [])
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: False)
    monkeypatch.setattr(main, "booking_records", lambda ids: {})
    page = client.get("/requests").text
    assert "AI Lab 1" in page and "Camera Kit 9" not in page


def test_staff_see_requests_in_their_menu(client, sign_in_as, monkeypatch):
    sign_in_as(CS_STAFF)
    monkeypatch.setattr(main, "list_pending", lambda: [_request_for("Computer Science")])
    assert main._nav_badges(CS_STAFF).get("/requests") == 1
    assert main._nav_badges({**STUDENT}).get("/requests") is None


# ---------------- only SENIOR staff decide; they see it on the dashboard and the waitlist ----------------
def test_staff_who_are_not_senior_cannot_decide_requests(client, sign_in_as, monkeypatch):
    sign_in_as(CS_JUNIOR)
    approved, changed = Recorder(True), Recorder()
    monkeypatch.setattr(main, "get_booking", lambda bid: _request_for("Computer Science"))
    monkeypatch.setattr(main, "approve_booking", approved)
    monkeypatch.setattr(main, "set_booking_status", changed)
    client.post("/bookings/7/status?to=confirmed")
    client.post("/bookings/7/status?to=declined")
    assert approved.calls == []
    assert all(c[1] not in ("confirmed", "declined") for c in changed.calls)


def test_staff_who_are_not_senior_have_no_requests_page(client, sign_in_as, monkeypatch):
    sign_in_as(CS_JUNIOR)
    assert "Only an admin or senior staff" in where(client.get("/requests"))
    assert "Only an admin or senior staff" in where(client.post("/requests/approve-all"))
    monkeypatch.setattr(main, "list_pending", lambda: [_request_for("Computer Science")])
    assert main._nav_badges({**CS_JUNIOR, "senior": False}).get("/requests") is None


def test_requests_menu_item_is_for_senior_staff_only():
    from ui import _may_see
    assert _may_see("senior", CS_STAFF)
    assert not _may_see("senior", {**CS_JUNIOR, "senior": False})
    assert not _may_see("senior", STUDENT)
    assert not _may_see("senior", ADMIN)          # admins have Requests under Manage


@pytest.fixture
def quiet_dashboard(monkeypatch):
    """The reads the dashboard makes for a member of staff, with nothing in them."""
    monkeypatch.setattr(main, "_my_calendar", lambda session, cal: main.Div("calendar"))
    monkeypatch.setattr(main, "_popular_now", lambda session: None)
    monkeypatch.setattr(main, "_hero_status", lambda session: None)
    monkeypatch.setattr(main, "my_overlaps", lambda *a, **kw: [])
    monkeypatch.setattr(main, "has_clash", lambda *a, **kw: False)


def test_senior_staff_dashboard_has_the_admins_requests_card(client, sign_in_as, monkeypatch, quiet_dashboard):
    sign_in_as(CS_STAFF)
    mine = {**_request_for("Computer Science"), "booking_id": 7, "resource_name": "AI Lab 1", "user_name": "Ben Baker"}
    other = {**_request_for("Media and Communication"), "booking_id": 8, "resource_name": "Camera Kit 9"}
    monkeypatch.setattr(main, "list_pending", lambda: [mine, other])
    page = client.get("/").text
    assert "Waiting for your decision · 1" in page and "AI Lab\xa01" in page and "Camera Kit" not in page
    assert "/bookings/7/status?to=confirmed&amp;back=/" in page and "/bookings/7/status?to=declined&amp;back=/" in page
    assert "Computer Science rooms and equipment" in page


def test_senior_staff_dashboard_says_when_nothing_is_waiting(client, sign_in_as, monkeypatch, quiet_dashboard):
    sign_in_as(CS_STAFF)
    monkeypatch.setattr(main, "list_pending", lambda: [])
    assert "Nothing waiting. Requests for your department" in client.get("/").text


def test_other_staff_dashboard_has_no_requests_card(client, sign_in_as, monkeypatch, quiet_dashboard):
    sign_in_as(CS_JUNIOR)
    monkeypatch.setattr(main, "list_pending", lambda: [_request_for("Computer Science")])
    assert "Waiting for your decision" not in client.get("/").text


def _queued(name, who, pos):
    return {"wait_id": pos, "resource_id": 3, "booking_date": TOMORROW, "start_time": "10:00", "end_time": "12:00",
            "status": "waiting", "position": pos, "user_name": who, "purpose": "Group project",
            "resource_name": name, "building": "Engineering", "room_code": "ENG-204", "offer_until": None}


def test_senior_staff_see_who_is_waiting_for_their_departments_rooms(client, sign_in_as, monkeypatch):
    sign_in_as(CS_STAFF)
    asked = Recorder([_queued("AI Lab 1", "Ben Baker", 1), _queued("AI Lab 1", "Lucy Li", 2)])
    demand = Recorder([])
    monkeypatch.setattr(main, "all_waiting", asked)
    monkeypatch.setattr(main, "waitlist_demand", demand)
    monkeypatch.setattr(main, "waitlist_odds", lambda ids: {})
    page = client.get("/waitlist").text
    assert asked.calls == [("Computer Science",)] and demand.kwargs[0]["department"] == "Computer Science"
    assert "Waiting for Computer Science rooms" in page and "Ben Baker" in page and "Lucy Li" in page
    assert "Remove from the queue" not in page          # removing people stays with admins
    assert "Your own places" in page


def test_other_staff_see_only_their_own_waitlist(client, sign_in_as, monkeypatch):
    sign_in_as(CS_JUNIOR)
    asked = Recorder([])
    monkeypatch.setattr(main, "all_waiting", asked)
    monkeypatch.setattr(main, "waitlist_odds", lambda ids: {})
    page = client.get("/waitlist").text
    assert asked.calls == [] and "Waiting for Computer Science rooms" not in page


def test_admin_waitlist_still_shows_every_queue(client, sign_in_as, monkeypatch):
    sign_in_as(ADMIN)
    asked, demand = Recorder([_queued("AI Lab 1", "Ben Baker", 1)]), Recorder([])
    monkeypatch.setattr(main, "all_waiting", asked)
    monkeypatch.setattr(main, "waitlist_demand", demand)
    page = client.get("/waitlist").text
    assert asked.calls == [()] and "Everyone waiting" in page and "Remove from the queue" in page

