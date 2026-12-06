# main.py
# ------------------------------------------------------------
# Application entry point and route handlers.
#
# Access control: everyone must sign in (Supabase Auth, see auth.py).
# Each account is a "student", "staff" or "admin" (the `profiles` table).
#   student - books, changes and cancels their own bookings only, and
#             sees a slot as "Booked" without seeing who booked it.
#   staff   - the same rights over their own bookings, and can see who
#             has booked what. They cannot change anyone else's booking:
#             the stakeholder flagged that as a fairness risk.
#   admin   - the highest authority: approves or declines requests,
#             manages any booking and the resources, and sees the
#             analytics. Admins do not make bookings of their own: they
#             block a resource (maintenance, an exam...) instead, which
#             keeps it free of bookings but is not counted as demand.
# ------------------------------------------------------------
import json
import re
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import quote_plus

from dotenv import load_dotenv
from fasthtml.common import *

import auth
import ui
import checkin_codes
from validation import (check_in_error, check_out_error, early_finish, early_start, minutes_between,
                        CHECK_IN_EARLY, rule_for, slot_problem, limit_error, outside_department, rank_spaces,
                        teaching_error, TYPE_RULES, SHARED_DEPARTMENTS)
from validation import parse_date, parse_time, parse_int, safe_kind, booking_error, resource_error, MAX_CAPACITY, MAX_NAME
from db import (
    OPEN_HOUR, CLOSE_HOUR, PARALLEL_READS, STATUSES, STATUS_LABELS, MAX_PENDING_REQUESTS, type_names, get_profile,
    list_resources, get_resource, create_resource, update_resource, delete_resource, set_resource_active,
    future_bookings_for, list_departments,
    BLOCK_REASONS, list_blocks, bookings_in_the_way, bookings_in_the_way_many, update_block,
    bookings_between, list_bookings, get_booking, has_clash, booked_resource_ids, blocked_resources, create_booking, count_mine_on, warm_up,
    update_booking, log_activity, list_activity, ACTIVITY_KINDS, activity_today, purge_old_activity,
    SECURITY_ACTIONS, EXPORT_ACTIONS, KEEP_SIGNINS_DAYS, KEEP_ACTIVITY_DAYS,
    NO_SHOW_AFTER, release_no_shows, mark_no_show,
    MAX_WAITS, join_waitlist, get_wait, my_waitlist, count_waits, waiting_for, offer_overlaps, make_offer,
    set_wait_status, expire_offers, offers_for, waitlist_demand, all_waiting, waitlist_odds,
    set_booking_status, slots_for, slots_on, check_in, check_out, my_overlaps, count_pending, list_pending, approve_booking,
    expire_requests, booking_records, count_all_pending, EXPIRED_NOTE, bookings_by_ids,
)
from analytics import (kpis, bookings_by_type, weekly_trend, most_booked, by_building,
                       today_snapshot, hourly_demand, deep_dive, clean_period, PERIODS, DAY_FILTERS,
                       resource_usage, insights, utilisation, turned_away, request_stats, blocked_hours,
                       by_department, change, OUTCOMES)
from ui import (
    Page, Alert, Card, Stat, StatsRow, StatusBadge, Cell, DataTable, DetailList,
    WeekCalendar, CalendarDialog,
    Field, SelectField, TextArea_, ResourcePicker, OverlapNotice, DepartmentNotice, ListingCard, ColumnChart, HBarChart, Insights,
)

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Pages that can be opened without signing in.
PUBLIC_PATHS = [r"/signin", r"/help", r"/favicon\.ico"]


IDLE_MINUTES = 30         # signed out after this long without using the app (shared library PCs)
ui.IDLE_SECONDS = IDLE_MINUTES * 60


def require_sign_in(req, sess):
    """Runs before every page: visitors who are not signed in are sent
    to the sign-in page, and brought back afterwards. Anyone who has not
    used the app for IDLE_MINUTES is signed out first."""
    nxt = quote_plus(req.url.path)
    user, now = sess.get("user"), time.time()
    if user and now - sess.get("seen", now) > IDLE_MINUTES * 60:
        sess.clear()
        return RedirectResponse(f"/signin?next={nxt}&kind=info&msg="
                                + quote_plus(f"You were signed out after {IDLE_MINUTES} minutes of inactivity."),
                                status_code=303)
    if not user:
        return RedirectResponse(f"/signin?next={nxt}", status_code=303)
    sess["seen"] = now


def error_page(req, exc):
    """Shown instead of a bare "Internal Server Error" when a page fails,
    for example because the database cannot be reached. The details go
    to the server log, never to the person's screen."""
    logger.error("Unhandled error on %s %s", req.method, req.url.path, exc_info=exc)
    user = req.scope.get("session", {}).get("user")
    page = Page(
        "Something went wrong",
        Alert("We could not load this page right now. Nothing you entered has been lost "
              "elsewhere; please try again in a moment.", "error"),
        A("Back to dashboard", href="/", cls="btn btn-ghost"),
        active="", user=user,
    )
    return HTMLResponse("<!doctype html>" + to_xml(page), status_code=500)


def keep_connections_warm():
    """Start a background thread that keeps the database and sign-in
    connections open, checking them once a minute. Supabase closes idle
    connections; without this the first sign-in after a quiet spell had
    to reconnect to both, which is why sign-in was slow in the demo."""
    if "PYTEST_CURRENT_TEST" in os.environ:
        return                              # tests use their own connections

    def loop():
        while True:
            try:
                warm_up()
                auth.warm_up()
                _sweep_no_shows(force=True)     # release bookings nobody turned up for
            except Exception:               # never let this thread stop the app
                logger.warning("Could not refresh the database connection; will retry in a minute.")
            time.sleep(60)

    threading.Thread(target=loop, name="keep-warm", daemon=True).start()


# The secret behind each room's rotating check-in code. Set CHECKIN_SECRET
# in .env; without it, the session secret is used.
CHECKIN_SECRET = os.environ.get("CHECKIN_SECRET") or os.environ.get("SESSION_SECRET") or "dev-only"
# Demo mode: the check-in page also shows a copy of the room's screen, so a
# whole check-in can be shown in one window during a presentation. Set
# DEMO_ROOM_SCREEN=0 in .env for real use, where the code is only on the
# screen by the room.
DEMO_ROOM_SCREEN = os.environ.get("DEMO_ROOM_SCREEN", "1").strip().lower() not in ("0", "false", "no", "off")
CHECKIN_TRIES = 5          # wrong codes allowed per booking in ...
CHECKIN_LOCKOUT = 300      # ... this many seconds, so codes cannot be guessed


SESSION_HOURS = 8
SIGNIN_TRIES = 5           # wrong passwords allowed for one email in ...
SIGNIN_WINDOW = 600        # ... this many seconds, before sign-in pauses for it
_signin_failures = {}      # email -> times of recent wrong attempts (kept in memory)
_signin_lock = threading.Lock()


def _signin_paused(email, now=None):
    """True while this email has had too many wrong passwords recently."""
    now = now or time.time()
    with _signin_lock:
        recent = [t for t in _signin_failures.get(email, []) if now - t < SIGNIN_WINDOW]
        _signin_failures[email] = recent
        return len(recent) >= SIGNIN_TRIES


def _signin_failed(email, now=None):
    with _signin_lock:
        _signin_failures.setdefault(email, []).append(now or time.time())


def _mask_email(email):
    """'student@example.com' -> 'stu…@example.com', for the activity log."""
    name, _, domain = (email or "").partition("@")
    return (name[:3] + "…" if len(name) > 3 else name[:1] + "…") + ("@" + domain if domain else "")


app, rt = fast_app(
    hdrs=(),
    on_startup=[keep_connections_warm],
    before=Beforeware(require_sign_in, skip=PUBLIC_PATHS),
    secret_key=os.environ.get("SESSION_SECRET"),
    # Sign people out after 8 hours, so a shared library PC does not stay signed in for a year.
    max_age=SESSION_HOURS * 3600,
    exception_handlers={Exception: error_page},
)


@rt("/alive")
def post(session):
    """Moving the mouse or typing on a page counts as activity: the page
    calls this at most once a minute (the check before every page records it)."""
    return Response(status_code=204)


# ---------------- helpers ----------------
def _ask(title, text="", yes="Confirm", no="Cancel", danger=True, alt=None):
    """Attributes for a form that asks before it is sent, in the app's own
    pop-up (not the browser's). alt: (label, form id) for a second choice,
    e.g. remove just one day of a repeating block."""
    attrs = {"data-confirm": title, "data-confirm-text": text, "data-confirm-yes": yes, "data-confirm-no": no,
             "data-confirm-tone": "danger" if danger else "primary"}
    if alt:
        attrs.update({"data-confirm-alt": alt[0], "data-confirm-alt-form": alt[1]})
    return attrs


def current_user(session):
    return session.get("user")


def _role(session):
    user = session.get("user")
    return user["role"] if user else None


def is_admin(session):
    """Admins hold the highest authority: approvals, any booking, resources, analytics."""
    return _role(session) == "admin"


def is_staff(session):
    """University staff, including admins: they may see who booked what."""
    return _role(session) in ("staff", "admin")


def admin_only(session, redirect_to="/"):
    if not is_admin(session):
        return go(redirect_to, "Only an admin can do that.", "error")
    return None


def is_senior(session):
    """Senior staff look after their department's rooms and equipment: they
    decide requests for them and see who is waiting for them. Kept in the
    session from sign-in; looked up once for a session that started before."""
    user = session.get("user") or {}
    if user.get("role") != "staff":
        return False
    if "senior" not in user:
        profile = get_profile(user.get("user_id")) or {}
        user = {**user, "senior": bool(profile.get("is_senior"))}
        session["user"] = user
    return bool(user["senior"])


def can_decide(session, booking):
    """Who may approve or decline a request: an admin, or a senior member of
    staff when the room or equipment belongs to their own department (so
    admins need not handle every request). Never their own request, and
    never a shared space, which has no department to look after it."""
    if is_admin(session):
        return True
    if not is_senior(session):
        return False
    dept = booking.get("resource_department")
    me = (session.get("user") or {}).get("user_id")
    return (bool(dept) and dept not in SHARED_DEPARTMENTS and dept == _department(session)
            and booking.get("user_id") != me)


def _my_requests_to_decide(session, pending):
    """The requests this person may decide: all of them for an admin, only
    their department's rooms for senior staff, none for anyone else."""
    return pending if is_admin(session) else [b for b in pending if can_decide(session, b)]


def _department(session):
    """The signed-in person's department. Kept in the session from sign-in;
    looked up once for a session that started before it was stored."""
    user = session.get("user") or {}
    if "department" not in user:
        profile = get_profile(user.get("user_id")) or {}
        user = {**user, "department": profile.get("department")}
        session["user"] = user
    return user["department"]


def go(path, msg="", kind="ok"):
    """Redirect, optionally carrying a message to show on the next page."""
    if msg:
        path += ("&" if "?" in path else "?") + f"msg={quote_plus(msg)}&kind={safe_kind(kind)}"
    return RedirectResponse(path, status_code=303)


def _hours(s, e):
    """Length of a slot in hours. Works for an end time of '24:00' too."""
    try:
        h0, m0 = (int(x) for x in s.split(":"))
        h1, m1 = (int(x) for x in e.split(":"))
        return max(((h1 * 60 + m1) - (h0 * 60 + m0)) / 60, 0)
    except (AttributeError, TypeError, ValueError):
        return 0.0


def _safe_next(path):
    """Only follow 'next' links that stay inside this site."""
    ok = isinstance(path, str) and path.startswith("/") and not path.startswith("//")
    return path if ok else "/"


def _pretty_date(iso, fmt="%a %d %b %Y"):
    try:
        return datetime.fromisoformat(iso).strftime(fmt)
    except (TypeError, ValueError):
        return str(iso)


# ---------------- Sign in / sign out ----------------
@rt("/signin")
def get(session, msg: str = "", kind: str = "error", next: str = "/"):
    if current_user(session):
        return go(_safe_next(next))
    # The email comes back from the session, never the address bar (personal data stays out of URLs).
    email = session.pop("signin_email", "")
    form = Form(
        Div(
            Field("email", value=email, type="email", autocomplete="username", required=True,
                  autofocus=not email, label="University email"),
            Field("password", type="password", autocomplete="current-password", required=True,
                  autofocus=bool(email), label="Password"),
            cls="form-grid",
        ),
        Hidden(name="next", value=next),
        Button("Sign in", cls="btn btn-primary"),
        method="post", action="/signin",
    )
    return Page(
        "Sign in",
        Div(
            Div(Span(I(), I(), I(), cls="brand-shapes big", aria_hidden="true"),
                H1("Campus Booking"),
                P("Book study rooms, labs and equipment across campus.", cls="muted"), cls="auth-hero"),
            Alert(msg, kind) if msg else None,
            Card("Sign in", form),
            Details(Summary("Forgot your password?"),
                    Div(P("Accounts are issued by the university, so passwords are reset by Learning Resources: "
                          "ask at the Library help desk with your university ID. Nobody will ever email you a link "
                          "asking for your password.", cls="muted"),
                        A("More about signing in →", href="/help#signing-in", cls="af-more"), cls="af-box"),
                    cls="auth-forgot"),
            P(f"You're signed out after {IDLE_MINUTES} minutes of inactivity.",
              Br(), A("How it works and your privacy", href="/help"), cls="auth-note"),
            cls="auth-wrap",
        ),
        active="/signin", bare=True,
    )


@rt("/signin")
def post(session, email: str = "", password: str = "", next: str = "/"):
    email = email.strip().lower()
    back = f"/signin?next={quote_plus(next)}"
    session["signin_email"] = email[:200]
    if not email or not password:
        return go(back, "Enter your email and password.", "error")
    if _signin_paused(email):
        # The same words for every email, so this never reveals which emails have accounts.
        log_activity(None, "signin.paused", f"Too many wrong passwords for {_mask_email(email)}")
        return go(back, f"Too many attempts. Wait {SIGNIN_WINDOW // 60} minutes and try again, "
                  "or ask Learning Resources to reset your password.", "error")
    try:
        result = auth.sign_in(email, password)
    except auth.AuthUnavailable:
        return go(back, "Sign-in is unavailable right now. Please try again shortly.", "error")

    profile = get_profile(result["user_id"]) if result else None
    if not profile:
        _signin_failed(email)
        log_activity(None, "signin.failed", f"Wrong email or password for {_mask_email(email)}")
        # One message for every failure, so nobody can discover which emails have accounts.
        return go(back, "Email or password is incorrect.", "error")

    session.pop("signin_email", None)
    with _signin_lock:
        _signin_failures.pop(email, None)
    session["user"] = {
        "user_id": profile["user_id"],
        "first_name": profile["first_name"],
        "last_name": profile["last_name"],
        "email": email,
        "role": profile["role"],
        "department": profile["department"],
        "senior": profile["role"] == "staff" and bool(profile.get("is_senior")),
    }
    session["seen"] = time.time()
    log_activity(profile["user_id"], "signin.ok", f'Signed in as {profile["role"]}')
    return go(_safe_next(next))


@rt("/signout")
def post(session):
    session.clear()
    return go("/signin", "You have signed out.", "info")


# ---------------- Account ----------------
def _term_start(today=None):
    """The first day of the current university term (Sep, Jan or Apr)."""
    today = today or date.today()
    month = 9 if today.month >= 9 else 4 if today.month >= 4 else 1
    return today.replace(month=month, day=1)


@rt("/account")
def get(session, msg: str = "", kind: str = "info"):
    user = current_user(session)
    profile = get_profile(user["user_id"])
    details = DetailList([
        ("Name", f'{profile["first_name"]} {profile["last_name"]}'),
        ("Email", user["email"]),
        ("University ID", profile["university_id"]),
        ("Role", profile["role"].title()),
        ("Department", profile["department"]),
    ] + ([("Course", profile["course"])] if profile["role"] == "student" else []))
    glance = None
    if user["role"] != "admin":
        got = _together(mine=lambda: list_bookings(user_id=user["user_id"], limit=500),
                        waits=lambda: my_waitlist(user["user_id"]))
        term = _term_start().isoformat()
        this_term = [b for b in got["mine"] if b["booking_date"] >= term]
        kept = [b for b in this_term if b["status"] in ("confirmed", "completed", "no_show")]
        glance = Card("Your bookings at a glance", StatsRow(
            Stat("This term", len(kept), unit="bookings", note=f'since {_pretty_date(term, "%d %b")}',
                 href="/bookings"),
            Stat("No-shows", sum(1 for b in this_term if b["status"] == "no_show"),
                 note="booked but never checked in", href="/bookings?status=no_show"),
            Stat("Requests waiting", sum(1 for b in got["mine"] if b["status"] == "pending"
                                         and not _has_ended(b)), note="for an admin to decide",
                 href="/bookings?status=pending"),
            Stat("Waitlist places", len(got["waits"]), note="slots you are queuing for", href="/waitlist"),
        ))
    return Page(
        "Account",
        Alert(msg, kind) if msg else None,
        glance,
        Card("Your details", details, hint="Managed by the university"),
        Div(Card("Security",
                 P(f"Change the password you use to sign in. You're signed out after {IDLE_MINUTES} minutes "
                   "of inactivity.", cls="muted", style="margin-bottom:14px"),
                 A("Change password", href="/account/password", cls="btn btn-ghost")),
            Card("Your data",
                 P("Download everything Campus Booking stores about you: your details, every booking and "
                   "request, and your waitlist places, as a spreadsheet (CSV).", cls="muted",
                   style="margin-bottom:14px"),
                 A("Download my data", href="/account/export", cls="btn btn-ghost"),
                 A("What we store and who can see it", href="/help#privacy", cls="back-link",
                   style="margin-left:12px")),
            cls="two-col"),
        subtitle="Your profile, your data and your sign-in.",
        active="", user=user,
    )


@rt("/account/export")
def get(session):
    """Everything stored about the signed-in person, as one CSV file."""
    import csv, io
    user = current_user(session)
    profile = get_profile(user["user_id"])
    got = _together(mine=lambda: list_bookings(user_id=user["user_id"], limit=5000),
                    waits=lambda: my_waitlist(user["user_id"]),
                    past=lambda: my_waitlist(user["user_id"], active=False, limit=500))
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Your details"])
    for k, v in (("Name", f'{profile["first_name"]} {profile["last_name"]}'), ("Email", user["email"]),
                 ("University ID", profile["university_id"]), ("Role", profile["role"]),
                 ("Department", profile["department"] or ""), ("Course", profile.get("course") or "")):
        w.writerow([k, v])
    w.writerow([])
    w.writerow(["Your bookings and requests"])
    w.writerow(["Date", "Start", "End", "Resource", "Building", "Room", "Purpose", "Status", "Checked in",
                "Checked out", "Class size", "Decision note"])
    for b in got["mine"]:
        w.writerow([b["booking_date"], b["start_time"], b["end_time"], b["resource_name"], b["building"],
                    b["room_code"], b["purpose"] or "", b["status"], b.get("checked_in") or "",
                    b.get("checked_out") or "", b.get("attendees") or "", b.get("decision_note") or ""])
    w.writerow([])
    w.writerow(["Your waitlist places"])
    w.writerow(["Date", "Start", "End", "Resource", "Status"])
    for x in got["waits"] + got["past"]:
        w.writerow([x["booking_date"], x["start_time"], x["end_time"], x["resource_name"], x["status"]])
    log_activity(user["user_id"], "account.exported", "Downloaded their own data")
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="my-campus-booking-data.csv"'})


@rt("/account/password")
def get(session, msg: str = "", kind: str = "error"):
    user = current_user(session)
    # The 128-character limit is still checked, but not listed: nobody gets near it.
    shown = [(rule, c) for rule, c in zip(auth.PASSWORD_RULES, ["len>=12", "len<=128", "upper", "lower", "digit",
                                                                 "special"]) if c != "len<=128"]
    shown.append(("Both new passwords match", "match"))
    form = Form(
        Div(
            Div(Field("current_password", type="password", autocomplete="current-password", required=True,
                      label="Current password"),
                Field("new_password", type="password", autocomplete="new-password", required=True,
                      label="New password"),
                Field("confirm_password", type="password", autocomplete="new-password", required=True,
                      label="Confirm new password"),
                Div(Button("Update password", cls="btn btn-primary"),
                    A("Back", href="/account", cls="btn btn-ghost"), cls="pw-actions"),
                cls="pw-fields"),
            Div(P("Your new password needs", cls="pw-rules-head"),
                Ul(*[Li(rule, data_check=c) for rule, c in shown], cls="rules", id="pw-rules"),
                cls="pw-rules-box", aria_live="polite"),
            cls="pw-grid"),
        method="post", action="/account/password",
    )
    name = f'{user.get("first_name", "")} {user.get("last_name", "")}'.strip()
    return Page(
        "Change password",
        Alert(msg, kind) if msg else None,
        Card("Choose a new password", form, hint=f"Signed in as {name}" if name else None),
        subtitle="Pick one you don't use anywhere else. You stay signed in after changing it.",
        active="", user=user,
    )


@rt("/account/password")
def post(session, current_password: str = "", new_password: str = "", confirm_password: str = ""):
    user = current_user(session)
    back = "/account/password"
    if not current_password or not new_password:
        return go(back, "Fill in every field.", "error")
    if new_password != confirm_password:
        return go(back, "The two new passwords do not match.", "error")
    if new_password == current_password:
        return go(back, "Your new password must be different from the current one.", "error")
    problems = auth.password_problems(new_password)
    if problems:
        return go(back, "Your new password still needs: " + ", ".join(p.lower() for p in problems) + ".", "error")
    try:
        # Prove it really is the account owner by checking the current password first.
        result = auth.sign_in(user["email"], current_password)
        if not result:
            return go(back, "Your current password is incorrect.", "error")
        if not auth.change_password(result["access_token"], new_password):
            return go(back, "The password could not be changed. Please try again.", "error")
    except auth.AuthUnavailable:
        return go(back, "The sign-in service is unavailable right now. Please try again shortly.", "error")
    return go("/account", "Your password has been changed.", "ok")


# ---------------- Dashboard ----------------
def _length(minutes):
    """90 -> '1 hr 30 min'."""
    hours, mins = divmod(minutes, 60)
    return " ".join(x for x in (f"{hours} hr" if hours else "", f"{mins} min" if mins else "") if x) or "0 min"


def _attendance(b):
    """A short line about check-in for one booking, or None if there is nothing to say."""
    early = f' (early; booked from {b["booked_start"]})' if b.get("booked_start") else ""
    if b.get("status") == "no_show":
        if b.get("booked_end"):
            return f'Released at {b["end_time"]} because nobody checked in'
        return "Nobody checked in"
    if b.get("booked_end"):
        back = minutes_between(b["end_time"], b["booked_end"])
        return f'Left early at {b["checked_out"]}, {_length(back)} handed back'
    if b.get("checked_out"):
        return f'Checked in {b["checked_in"]}{early}, out {b["checked_out"]}'
    if b.get("checked_in"):
        return f'Checked in at {b["checked_in"]}{early}'
    return None


def _room_free_before(b, now=None):
    """Whether nobody has this booking's room from now until it starts."""
    now = now or datetime.now()
    clock = now.strftime("%H:%M")
    if b["booking_date"] != now.date().isoformat() or clock >= b["start_time"]:
        return True
    return not has_clash(b["resource_id"], b["booking_date"], clock, b["start_time"], exclude_id=b["booking_id"])


def _check_in_problem(b, now=None):
    """Why this booking cannot be checked into now, or None. Up to 15 minutes
    early is allowed only while the room is free (one database check, made
    only when someone is actually early)."""
    now = now or datetime.now()
    return check_in_error(b, now) or check_in_error(b, now, room_free=_room_free_before(b, now))


def _attendance_buttons(b, back="/bookings"):
    """Check in / Check out buttons for a booking, when either is allowed right now."""
    def button(action, label, style):
        return Form(Button(label, cls=f"btn {style} btn-sm"), Hidden(name="back", value=back), method="post",
                    action=f'/bookings/{b["booking_id"]}/{action}', style="display:inline")
    if not _check_in_problem(b):
        return [A("Check in", href=f'/bookings/{b["booking_id"]}/checkin?back={quote_plus(back)}',
                  cls="btn btn-primary btn-sm")]
    if not check_out_error(b):
        form = button("checkout", "Check out", "btn-primary")
        now = datetime.now().strftime("%H:%M")
        left = minutes_between(now, "24:00" if b["end_time"] == "00:00" else b["end_time"])
        form.attrs.update(_ask(f'Check out of {b["resource_name"]} now?',
                               f"The remaining {_length(left)} will be free for others." if left > 0 else "",
                               "Check out", danger=False))
        return [form]
    return []


def _together(**jobs):
    """Run several independent database reads at the same time and hand
    back their results by name. Each read is a trip to Supabase, so a page
    that needs six of them takes about half as long as doing them one
    after another. Each uses one of the pool's ready connections, so
    this never runs more at once than the pool keeps open."""
    with ThreadPoolExecutor(max_workers=PARALLEL_READS) as pool:
        running = {name: pool.submit(job) for name, job in jobs.items()}
        return {name: task.result() for name, task in running.items()}


def _week_chart(weeks=8, ahead=4, data=None):
    """Bookings per week as bars: the past weeks, this week (still in
    progress) and the coming weeks, which show what is already booked."""
    data = data if data is not None else weekly_trend(weeks, ahead)
    return ColumnChart(
        data, soft_from=weeks - 1, links=[f'/reports/week/{w["start"]}' for w in data],
        tip=lambda lbl, v: f"Week of {lbl}<br><b>{v:g}</b> booking{'s' if v != 1 else ''}",
        note=Span(Span(cls="key"), "This week so far and the weeks ahead (booked in advance). "
                                   "Click a bar for the full breakdown."),
    )


def _period_nav(kind, first):
    """Step through weeks or months, or jump straight to any date."""
    if kind == "week":
        prev, nxt = first - timedelta(days=7), first + timedelta(days=7)
        address = lambda d: f"/reports/week/{d.isoformat()}"
        other = A("View whole month", href=f"/reports/month/{first.strftime('%Y-%m')}", cls="btn btn-ghost")
    else:
        prev = (first - timedelta(days=1)).replace(day=1)
        nxt = (first + timedelta(days=32)).replace(day=1)
        address = lambda d: f"/reports/month/{d.strftime('%Y-%m')}"
        other = None
    return Div(
        A(f"← Previous {kind}", href=address(prev), cls="btn btn-ghost"),
        A(f"This {kind}", href=address(date.today()), cls="btn btn-ghost"),
        A(f"Next {kind} →", href=address(nxt), cls="btn btn-ghost"),
        other,
        Span(cls="spacer"),
        _jump_form(first, kind),
        cls="period-nav",
    )


def _jump_form(day, view="week"):
    """A date picker that opens the week (or month) containing the chosen date."""
    return Form(
        Field("d", value=day.isoformat(), type="date", label="Jump to a date"),
        Hidden(name="view", value=view),
        Button("Go", cls="btn btn-primary"),
        cls="period-nav", style="margin:0", method="get", action="/reports/jump",
    )


def _busiest_card(days=7, which="all", page="/reports", data=None):
    """Busiest times of day, with buttons to change the period and to
    look at weekdays or weekends only. `page` is where the buttons lead
    when JavaScript is off; with it on, only this card is redrawn."""
    days, which = clean_period(days, which)

    def chip(label, d, w):
        query = f"days={d}&which={w}"
        return A(label, href=f"{page}?{query}#busiest", cls="chip",
                 data_fragment=f"/reports/busiest?{query}&page={quote_plus(page)}",
                 aria_current="true" if (d, w) == (days, which) else None)

    def tip(lbl, v):
        end = f"{(int(lbl[:2]) + 1) % 24:02d}:00"
        return f"{lbl}–{end if end != '00:00' else '24:00'}<br><b>{v:g}</b> booking{'s' if v != 1 else ''} in progress"

    # On Reports the period picker at the top of the page sets the period,
    # so this card only chooses which days of the week to count.
    controls = Div(
        Div(*[chip(label, days, key) for key, (label, _) in DAY_FILTERS.items()],
            cls="chip-group", role="group", aria_label="Days of the week"),
        cls="chip-row",
    )
    chart = ColumnChart(
        data if data is not None else hourly_demand(days, which), show_values=False, label_every=3, tip=tip,
        links=[f"/reports/hour/{h}?days={days}&which={which}" for h in range(24)],
        note="Number of bookings running during each hour. Click a bar for the full breakdown.",
    )
    shown = PERIODS[days] + ("" if which == "all" else f", {DAY_FILTERS[which][0].lower()}")
    return Card("Busiest times of day", controls, chart, hint=shown, id="busiest")


def _admin_overview(session, now=None):
    """The admin's first card, "Campus at a glance": four figures for the state
    of campus, then "Needs you", the jobs to sort out. Returns the card and the
    waiting requests (the dashboard lists those further down)."""
    now = now or datetime.now()
    got = _together(today=today_snapshot, pending=list_pending, blocks=list_blocks)
    t, pending = got["today"], got["pending"]
    jobs = [j for j in _needs_you(session, t, pending, now) if not j.get("hidden")]
    closed = len({b["resource_id"] for b in got["blocks"] if _is_now(b, now)})
    waiting = len(pending)
    change = t["change"]
    trend = ("Same as the week before" if change == 0 else
             f'{"▲" if change > 0 else "▼"} {abs(change)} {"more" if change > 0 else "fewer"} than the week before')
    in_use_note = (f'{t["checked_in_now"]} checked in, {t["in_use_now"] - t["checked_in_now"]} not yet'
                   if t["in_use_now"] else "Nothing running right now")
    if closed:
        in_use_note += f' · {closed}\u00a0room{"s" if closed != 1 else ""}\u00a0closed'
    tiles = StatsRow(
        Stat("In use right now", t["in_use_now"], unit=f'of {t["resources"]}', note=in_use_note,
             href="/book?view=day"),
        Stat("Bookings today", t["bookings_today"],
             note=f'{t["still_to_come"]} still to come' if t["still_to_come"] else "None still to come"),
        Stat("Awaiting your approval", waiting,
             note="Review requests" if waiting else "Nothing waiting",
             tone="warn" if waiting else "", href="/requests"),
        Stat("Last 7 days", t["last_7_days"], unit="bookings", note=trend,
             note_tone="up" if change > 0 else "down" if change < 0 else "", href="/reports?days=7"),
    )
    card = Div(
        Div(H3("Campus at a glance"), cls="card-head"),
        Div(tiles, _needs_you_panel(jobs), cls="card-body"),
        # Coming back with the browser's Back button shows the page as it
        # was; reload it so the figures and jobs are current. Seen reloads
        # the page: keep it where it was instead of jumping.
        Script("addEventListener('pageshow',function(e){if(e.persisted)location.reload();});"
               "document.querySelectorAll('.nu-form').forEach(function(f){f.addEventListener('submit',"
               "function(){sessionStorage.setItem('glanceY',String(scrollY));});});"
               "var y=sessionStorage.getItem('glanceY');if(y!==null){sessionStorage.removeItem('glanceY');"
               "addEventListener('DOMContentLoaded',function(){scrollTo(0,+y);});}"),
        cls="card glance", id="glance")
    return card, pending


ATTN_STARTS_WITHIN = timedelta(hours=2)
ATTN_OLD_AFTER = timedelta(days=2)


def _seen_today(session):
    """The jobs this admin has marked Seen today (they reset each day)."""
    seen = session.get("attn_seen") or {}
    return set(seen.get("keys", [])) if seen.get("day") == date.today().isoformat() else set()


def _needs_you(session, t, pending, now):
    """What an admin has to sort out, most urgent first. Each job is a dict:
    tone (risk/warn), title, detail, href, about (which figure it belongs to)
    and key (set for jobs that can be marked Seen: the count is part of the
    key, so a new alert brings the job back). A job disappears by itself once
    it is dealt with, because everything is worked out from the data."""
    seen = _seen_today(session)
    jobs = []
    try:
        alerts = activity_today()["security"]
    except Exception:
        alerts = 0
    if alerts:
        jobs.append(dict(hidden=f"security:{alerts}" in seen, tone="risk", title=f'{alerts} security alert{"s" if alerts != 1 else ""}',
                         detail="Wrong passwords or room codes today", about="security", key=f"security:{alerts}",
                         href=_activity_url(view="security", frm=now.date().isoformat())))
    today, clock = now.date().isoformat(), now.strftime("%H:%M")
    soon = (now + ATTN_STARTS_WITHIN).strftime("%H:%M")
    starting = [b for b in pending if b["booking_date"] == today and clock <= b["start_time"] <= soon]
    if starting:
        b = starting[0]
        jobs.append(dict(tone="risk", title=f'{len(starting)} request{"s" if len(starting) != 1 else ""} '
                                            f'start{"s" if len(starting) == 1 else ""} soon',
                         detail=f'{b["resource_name"]} at {b["start_time"]}', about="requests",
                         href=f'/requests#rq-{b["booking_id"]}'))
    clashing = [b for b in pending if _request_clashes(pending)[b["booking_id"]]]
    if clashing:
        b = clashing[0]
        jobs.append(dict(tone="warn", title=f"{len(clashing)} requests clash",
                         detail=f'{b["resource_name"]} · {_day_label(b["booking_date"])} {b["start_time"]}',
                         about="requests", href="/requests?reason=clash"))
    old = _old_requests(pending, now)
    if old:
        oldest = min(old, key=lambda b: b["created_at"])
        jobs.append(dict(tone="warn", title=f'{len(old)} request{"s" if len(old) != 1 else ""} waiting 2+ days',
                         detail=f'{"Oldest asked" if len(old) > 1 else "Asked"} {_asked_on(oldest["created_at"])}',
                         about="requests",
                         href="/requests?reason=old"))
    no_shows = t.get("no_shows_today") or 0
    if no_shows:
        jobs.append(dict(hidden=f"noshow:{no_shows}" in seen, tone="warn", title=f'{no_shows} no\u2011show{"s" if no_shows != 1 else ""} today',
                         detail="Nobody checked in", about="today", key=f"noshow:{no_shows}",
                         href=f"/bookings?status=no_show&d={today}"))
    return jobs


def _old_requests(pending, now=None):
    """Requests asked more than two days ago and still undecided."""
    now = now or datetime.now()
    out = []
    for b in pending:
        ts = b.get("created_at")
        if not ts:
            continue
        ref = datetime.now(ts.tzinfo) if getattr(ts, "tzinfo", None) and now.tzinfo is None else now
        if ref - ts > ATTN_OLD_AFTER:
            out.append(b)
    return out


def _asked_on(ts):
    return ts.strftime("%a %d %b") if ts else ""


def _needs_you_panel(jobs):
    """The grey panel under the figures: a chip per job, or All clear."""
    if not jobs:
        return Div(Span(cls="glance-dot ok"), Strong("All clear"),
                   Span(" · nothing needs you right now", cls="muted"), cls="needs-you clear")

    def chip(j):
        seen = Form(Hidden(name="key", value=j["key"]),
                    Button("×", cls="nu-seen", title="Seen: hide until tomorrow", aria_label=f'Mark "{j["title"]}" as seen'),
                    method="post", action="/attention/seen", cls="nu-form") if j.get("key") else None
        return Div(A(Span(cls=f'glance-dot {j["tone"]}'),
                     Span(Span(j["title"], cls="nu-title"), Span(j["detail"], cls="nu-detail"), cls="nu-text"),
                     href=j["href"], cls="nu-link"),
                   seen, cls=f'nu-chip {j["tone"]}')
    return Div(Div(Strong("Needs you"), Span(str(len(jobs)), cls="nu-count"), cls="nu-head"),
               Div(*[chip(j) for j in jobs], cls="nu-grid"), cls="needs-you")


@rt("/attention/seen")
def post(session, key: str = ""):
    """Hide a Needs you job (security alerts, no-shows) until tomorrow."""
    guard = admin_only(session, "/")
    if guard:
        return guard
    keys = _seen_today(session)
    if key and len(key) <= 40 and key.split(":")[0] in ("security", "noshow"):
        keys.add(key)
    session["attn_seen"] = {"day": date.today().isoformat(), "keys": sorted(keys)[-20:]}
    return RedirectResponse("/", status_code=303)


def _requests_card(pending, hint="Soonest first"):
    """The requests waiting for a decision, with quick Approve and Decline.
    The same card for admins (every request) and senior staff (their
    department's rooms and equipment)."""
    def act(b, to, label, style):
        return Form(Button(label, cls=f"btn {style} btn-sm"), method="post", style="display:inline",
                    action=f'/bookings/{b["booking_id"]}/status?to={to}&back=/')
    rows = []
    clashes = _request_clashes(pending)
    for b in pending[:5]:
        others, other_dept = _request_reasons(b)
        why = ("Room belongs to another department" if other_dept else "") + (" · " if other_dept and others else "") + \
              ("Already has another room booked at\u00a0this\u00a0time" if others else "")
        # Two requests for the same room at the same time: approving one rules out the other.
        rivals = clashes.get(b["booking_id"]) or []
        clash = (Div(Strong("Clashes with " + " and ".join(r["user_name"] for r in rivals[:2])
                            + (f" and {len(rivals) - 2} more" if len(rivals) > 2 else "")), cls="rq-clash")
                 if rivals else None)
        rows.append(Tr(Cell(_keep_tail(b["resource_name"]), f'{_pretty_date(b["booking_date"], "%a %d %b")} '
                                                f'{b["start_time"]}\u2011{b["end_time"]}'.replace(" ", "\u00a0")),
                       Cell(b["user_name"], b["purpose"] or "No reason given"),
                       Td(clash, why or "—", cls="cell-sub"),
                       Td(Div(act(b, "confirmed", "Approve", "btn-primary"), act(b, "declined", "Decline", "btn-danger"),
                              cls="row-actions", style="flex-wrap:nowrap"))))
    more = len(pending) - len(rows)
    return Card(f"Waiting for your decision · {len(pending)}",
                DataTable(["Booking", "Requested by", "Why it needs approval", ""], rows,
                          empty_msg="Nothing waiting. Requests for your department's rooms appear here."),
                P(A(f"See all {len(pending)} on Requests →" if more > 0 else "Open Requests →", href="/requests",
                    cls="arrow-link"),
                  cls="cal-more", style="padding:0 16px 14px"),
                hint=hint, flush=True)


def _popular_now(session):
    """The most-booked rooms this person can book, with whether each is free now."""
    user = current_user(session)
    rooms = [r for r in (most_booked(8, role=user["role"]) or most_booked(8))
             if not (rule_for(r["resource_type"]).staff_only and user["role"] == "student")][:3]
    if not rooms:
        return None
    today, now = date.today().isoformat(), datetime.now().strftime("%H:%M")
    slots = slots_on(today)
    cards = []
    for r in rooms:
        mine = slots.get(r["resource_id"], [])
        current = next((s for s in mine if s["start_time"] <= now < s["end_time"]), None)
        if current:
            state, tone = f'In use until {current["end_time"]}', "cancelled"
        else:
            state = _next_free(mine, rule_for(r["resource_type"]))
            tone = "confirmed" if state.startswith("Free") else "completed"
        cards.append(ListingCard(
            icon=r["icon"], title=r["resource_name"], meta=f'{r["building"]} {r["room_code"]} · {r["resource_type"]}',
            body=Span(state, cls=f"badge {tone}"),
            action=Div(A("Book", href=f'/bookings/new?resource_id={r["resource_id"]}', cls="btn btn-primary btn-sm"),
                       _info_button(r, label="Info"), cls="row-actions")))
    return Card("Popular right now", Div(*cards, cls="listing-grid"),
                hint=f'The rooms {"staff" if user["role"] == "staff" else "students"} book most')


@rt("/")
def get(req, session, msg: str = "", kind: str = "info", days: str = "", which: str = ""):
    _sweep_no_shows()
    cal = _cal_from_request(req)                 # the calendar's view and dates (when JavaScript is off)
    user = current_user(session)
    admin = is_admin(session)
    blocks = [Alert(msg, kind)] if msg else []
    if admin:
        # What an admin needs to act on today: anything urgent, the numbers,
        # the campus calendar, and any requests waiting. Trends live on Reports.
        glance, pending = _admin_overview(session)
        blocks += [glance, _my_calendar(session, cal)]
        if pending:
            blocks.append(_requests_card(pending))
        actions = [_new_action(session), A("Reports", href="/reports", cls="btn btn-ghost")]
    else:
        _refresh_waitlist()
        blocks += _offer_banner(offers_for(user["user_id"]))     # a slot you were waiting for is free
        blocks.append(_my_calendar(session, cal))
        if is_senior(session):
            # Senior staff decide requests for their department's rooms, with
            # the same card the admin has.
            blocks.append(_requests_card(_my_requests_to_decide(session, list_pending()),
                                         hint=f"{_department(session)} rooms and equipment · soonest first"))
        blocks.append(_popular_now(session))
        actions = [_hero_status(session), _new_action(session)]   # your next booking sits in the banner
    return Page(
        f'{_greeting()}, {user["first_name"]}', *blocks,
        subtitle=_pretty_date(date.today().isoformat(), "%A %d %B"),
        active="/", user=user, hero=True, actions=actions,
    )


# ---------------- The dashboard calendar ----------------
# One card, different for each role:
#   student - their own bookings, requests and waitlist places
#   staff   - the same, plus (switch) everything in their department's rooms
#   admin   - the whole campus: bookings, blocks and requests (each a layer
#             that can be hidden), a building filter, and a month heatmap
# Week or month, moved with the arrows (or the keyboard's left/right) and
# redrawn in place: only this card changes, the page stays where it is.
CAL_LAYERS = {"bookings": "Bookings", "blocks": "Blocks", "requests": "Requests"}
# A shape as well as a colour for every status, so it reads without colour.
CAL_SHAPES = {"confirmed": "sq", "completed": "sq", "pending": "tri", "no_show": "ci", "blocked": "blk",
              "wait": "ring"}


def _cal_state(view="", frm="", day="", dept="", layers="", building=""):
    """Tidy the calendar's settings from the address."""
    view = view if view in ("week", "month") else "week"
    anchor = parse_date(frm) or date.today()
    first = anchor - timedelta(days=anchor.weekday()) if view == "week" else anchor.replace(day=1)
    chosen = [x for x in (layers or "").split(",") if x in CAL_LAYERS] or list(CAL_LAYERS)
    # dept: "" just mine, "1" my department's rooms too, "all" everything (staff, view only)
    return {"view": view, "from": first, "day": parse_date(day), "dept": dept == "1", "campus": dept == "all",
            "layers": chosen, "building": building.strip()[:60]}


def _cal_query(st, **changes):
    v = {**st, **changes}
    parts = [f'view={v["view"]}', f'from={v["from"].isoformat()}']
    if v.get("day"):
        parts.append(f'day={v["day"].isoformat()}')
    if v.get("campus"):
        parts.append("dept=all")
    elif v.get("dept"):
        parts.append("dept=1")
    if set(v["layers"]) != set(CAL_LAYERS):
        parts.append("layers=" + ",".join(v["layers"]))
    if v.get("building"):
        parts.append(f'building={quote_plus(v["building"])}')
    return "&".join(parts)


def _cal_link(label, st, cls="btn btn-ghost btn-sm", nav=None, current=None, pressed=None, **changes):
    q = _cal_query(st, **changes)
    return A(label, href=f"/?cal=1&{q}", data_fragment=f"/calendar/mine?{q}", cls=cls, data_nav=nav,
             aria_current="true" if current else None,
             aria_pressed=None if pressed is None else ("true" if pressed else "false"))


_CHECK = NotStr('<svg viewBox="0 0 12 12" width="10" height="10" fill="none" aria-hidden="true">'
               '<path d="M2.5 6.2l2.2 2.3 4.8-5" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
               'stroke-linejoin="round"/></svg>')
_SLIDERS = NotStr('<svg viewBox="0 0 16 16" width="14" height="14" fill="none" aria-hidden="true" class="cf-icon">'
                  '<path d="M2 4h7M13 4h1M2 12h2M8 12h6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
                  '<circle cx="11" cy="4" r="2" stroke="currentColor" stroke-width="1.6"/>'
                  '<circle cx="6" cy="12" r="2" stroke="currentColor" stroke-width="1.6"/></svg>')
CAL_FILTER_ROWS = (("bookings", "Bookings"), ("requests", "Requests"), ("blocks", "Blocks (out of use)"))


def _cal_filters(st, staff, admin, buildings=()):
    """The calendar's Filters button: a small panel of tick boxes (and, for
    admins, the building). Returns the button and, when a filter is on, a
    line saying what is shown (admins only)."""
    def row(label, on, swatch=None, **changes):
        return _cal_link(Span(Span(_CHECK if on else "", cls="cf-box" + (" on" if on else "")),
                              Span(cls=f"cf-sw {swatch}") if swatch else None, Span(label), cls="cf-label"),
                         st, cls="cf-row", pressed=on, **changes)
    rows, count, said = [], 0, []
    if admin:
        for key, label in CAL_FILTER_ROWS:
            on = key in st["layers"]
            rest = [x for x in st["layers"] if x != key] if on else st["layers"] + [key]
            rows.append(row(label, on, swatch=key, layers=rest or [key]))
        base = _cal_query({**st, "building": ""})
        building = Div(Div("Building", cls="cf-sec"),
                       Select(Option("All buildings", value=""),
                              *[Option(b, value=b, selected=b == st["building"]) for b in buildings],
                              cls="rp-input cf-building", aria_label="Building",
                              data_fragment_base=f"/calendar/mine?{base}"))
        if set(st["layers"]) != set(CAL_LAYERS):
            count += 1
            names = [label.split(" (")[0].lower() for key, label in CAL_FILTER_ROWS if key in st["layers"]]
            said.append("Showing " + (" and ".join(names) if len(names) < 3 else ", ".join(names)))
        if st["building"]:
            count += 1
            said.append(f'{st["building"]} only')
    else:
        if staff:
            # Staff can look at the whole campus, but only look: no admin tools come with it.
            rows.append(row("My department's rooms", st["dept"] and not st["campus"], dept=not st["dept"], campus=False))
            rows.append(row("All of campus", st["campus"], campus=not st["campus"], dept=False))
        else:
            rows.append(row("My department's rooms", st["dept"], dept=not st["dept"]))
        building = None
        count += 1 if (st["dept"] or st["campus"]) else 0
    reset = _cal_link("Reset", st, cls="cf-reset", layers=list(CAL_LAYERS), building="", dept=False, campus=False)
    button = Details(
        Summary(_SLIDERS, "Filters", Span(str(count), cls="cf-count") if count else None,
                cls="cf-button" + (" active" if count else ""), aria_label=f"Filters{f', {count} on' if count else ''}"),
        Div(Div("Show", cls="cf-sec"), Div(*rows, cls="cf-rows"), building,
            Div(reset, Button("Done", type="button", cls="cf-done"), cls="cf-foot"), cls="cf-panel"),
        cls="cal-filters")
    line = Div(" · ".join(said) + " · ", _cal_link("Reset", st, cls="cf-reset", layers=list(CAL_LAYERS), building=""),
               cls="cf-summary") if said else None
    return button, line


def _cal_range(st):
    """The days the card shows: a week, or the month padded to whole weeks."""
    first = st["from"]
    if st["view"] == "week":
        return [first + timedelta(days=i) for i in range(7)]
    start = first - timedelta(days=first.weekday())
    nxt = (first + timedelta(days=32)).replace(day=1)
    end = nxt - timedelta(days=1)
    end += timedelta(days=6 - end.weekday())
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _cal_items(session, days, st):
    """The bookings this person's calendar shows, and their waitlist places."""
    user = current_user(session)
    staff, admin = is_staff(session), is_admin(session)
    me, mydept = user["user_id"], _department(session)
    out = []
    for b in bookings_between(days[0].isoformat(), days[-1].isoformat()):
        mine = b["user_id"] == me
        if admin:
            layer = "blocks" if b["status"] == "blocked" else "requests" if b["status"] == "pending" else "bookings"
            if layer not in st["layers"] or (st["building"] and b["building"] != st["building"]):
                continue
        elif mine:
            pass
        elif staff and st.get("campus") and b["status"] != "pending":
            pass                                  # staff: the whole campus, to look at only
        elif staff and st["dept"] and b.get("resource_department") == mydept and b["status"] != "pending":
            pass                                  # staff: their department's rooms, if switched on
        else:
            continue
        out.append(b)
    waits = [] if admin else [w for w in my_waitlist(me) if days[0].isoformat() <= w["booking_date"]
                              <= days[-1].isoformat()]
    return out, waits


def _keep_tail(name):
    """'Collaboration Hub 1' with a non-breaking space before a last part
    that is a short number ('1', '2.01'), so it never sits alone
    on the next line; ordinary words still wrap normally."""
    name = name.replace("-", "\u2011")              # "Drop-in" never splits at its hyphen
    head, _, tail = name.rpartition(" ")
    return f"{head}\u00a0{tail}" if head and len(tail) <= 4 and any(ch.isdigit() for ch in tail) else name


def _cal_entry(b, user, staff, admin, compact=False):
    """One booking on the calendar: a button that opens the side panel."""
    mine = b["user_id"] == user["user_id"]
    shape = CAL_SHAPES.get(b["status"], "sq")
    who = "" if mine or not (staff or admin) or b["status"] == "blocked" else b["user_name"]
    label = "Out of use" if b["status"] == "blocked" else b["resource_name"]
    return Button(Span(cls=f"mc-shape {shape}", aria_hidden="true"),
                  Span(b["start_time"], cls="mc-time"),
                  Span(_keep_tail(label if not compact else b["resource_name"]), cls="mc-what"),
                  Span(who, cls="mc-who") if who and not compact else None,
                  type="button", cls=f'mc-item s-{b["status"]}' + (" mine" if mine else "")
                  + (" over" if _has_ended(b) else ""),
                  data_panel=f'/bookings/{b["booking_id"]}/panel?back=/',
                  title=f'{b["resource_name"]}, {b["start_time"]}–{b["end_time"]}'
                        + (f" · {b['user_name']}" if who else "")
                        + f' · {_status_word(b)}')


DAY_TAGS = {"pending": "Request", "no_show": "No-show", "blocked": "Closed"}


def _day_row(b, user, staff, admin):
    """One booking in a month day's list: a light row with a status stripe,
    the room, where and until when, and (for staff) who booked it."""
    mine = b["user_id"] == user["user_id"]
    who = "" if mine or not (staff or admin) or b["status"] == "blocked" else b["user_name"]
    name = "Out of use: " + b["resource_name"] if b["status"] == "blocked" else b["resource_name"]
    tag = DAY_TAGS.get(b["status"])
    meta = " · ".join(x for x in (b.get("building"), f'until {b["end_time"]}') if x)
    return Button(
        Span(Span(_keep_tail(name), Span(tag, cls=f'dl-tag s-{b["status"]}') if tag else None, cls="dl-name"),
             Span(meta, cls="dl-meta"), cls="dl-text"),
        Span(who or ("You" if mine else ""), cls="dl-who"),
        type="button", cls=f'dl-row s-{b["status"]}' + (" over" if _has_ended(b) else ""),
        data_panel=f'/bookings/{b["booking_id"]}/panel?back=/',
        title=f'{b["resource_name"]}, {b["start_time"]}–{b["end_time"]}'
              + (f" · {b['user_name']}" if who else "") + f' · {_status_word(b)}')


def _day_wait(w):
    return A(Span(Span(w["resource_name"], Span("Waitlist", cls="dl-tag s-wait"), cls="dl-name"),
                  Span(f'until {w["end_time"]}' if w.get("end_time") else "", cls="dl-meta"), cls="dl-text"),
             Span("offered" if w["status"] == "offered" else f'waiting #{w["position"]}', cls="dl-who"),
             href="/waitlist", cls="dl-row s-wait", title="Waitlist place")


def _day_list(bookings, waits, user, staff, admin, cap=None):
    """A month day's bookings grouped under hour headings. The first `cap`
    rows show; the rest (and any hour left empty) wait for "Show all"."""
    rows = [(b["start_time"], _day_row(b, user, staff, admin)) for b in bookings]
    rows += [(w["start_time"], _day_wait(w)) for w in waits]
    rows.sort(key=lambda x: x[0])
    cap = CAL_DAY_CAP if cap is None else cap
    groups, n = [], 0
    for hour in sorted({t[:2] for t, _ in rows}):
        items = []
        for t, row in rows:
            if t[:2] != hour:
                continue
            if n >= cap:
                row.attrs["class"] += " mc-more-item"
            items.append(row)
            n += 1
        hidden = all("mc-more-item" in r.attrs["class"] for r in items)
        groups.append(Div(Div(f"{hour}:00", cls="dl-hour"), Div(*items, cls="dl-rows"),
                          cls="dl-group" + (" dl-more" if hidden else "")))
    return Div(*groups, cls="dl-list"), len(rows)


def _status_word(b):
    """The status as the side panel's badge says it, for hover text."""
    if b["status"] == "blocked":
        return "Out of use"
    if b["status"] == "confirmed" and _has_ended(b):
        return "Ended" if b.get("checked_in") else "Ended · no check-in"
    return STATUS_LABELS.get(b["status"], b["status"])


def _cal_wait(w):
    return A(Span(cls="mc-shape ring", aria_hidden="true"), Span(w["start_time"], cls="mc-time"),
             Span(w["resource_name"], cls="mc-what"),
             Span("Offered to you" if w["status"] == "offered" else f'#{w["position"]} in the queue', cls="mc-who"),
             href="/waitlist", cls="mc-item s-wait", title="Waitlist place")


def _greeting(now=None):
    h = (now or datetime.now()).hour
    return "Good morning" if h < 12 else "Good afternoon" if h < 18 else "Good evening"


def _hero_status(session):
    """The banner line: your next booking (with Check in when it is open), or
    what to do, plus small chips for requests, waitlist places and offers."""
    user = current_user(session)
    line = _next_line(session)
    got = _together(mine=lambda: list_bookings(user_id=user["user_id"], limit=200),
                    waits=lambda: my_waitlist(user["user_id"]))
    pending = sum(1 for b in got["mine"] if b["status"] == "pending" and not _has_ended(b))
    offers = sum(1 for w in got["waits"] if w["status"] == "offered")
    waiting = len(got["waits"]) - offers
    chips = [A(f'{pending} request{"s" if pending != 1 else ""} waiting', href="/bookings", cls="hero-chip")
             if pending else None,
             A(f'{offers} offer{"s" if offers != 1 else ""} to claim', href="/waitlist", cls="hero-chip hot")
             if offers else None,
             A(f'Waiting for {waiting} room{"s" if waiting != 1 else ""}', href="/waitlist", cls="hero-chip")
             if waiting else None]
    if line is None:
        kept = [b for b in got["mine"] if b["status"] in ("confirmed", "completed", "no_show")]
        if kept:
            last = max(kept, key=lambda b: (b["booking_date"], b["start_time"]))
            line = Div(Strong("Nothing coming up. "),
                       A(f'Book {last["resource_name"]} again', href=f'/bookings/new?resource_id={last["resource_id"]}'),
                       " or ", A("find a room", href="/book"), ".", cls="hero-next")
        else:
            line = Div(Strong("Nothing booked yet. "), A("Find a room", href="/book"),
                       " to get started.", cls="hero-next")
    return Div(line, Div(*[c for c in chips if c], cls="hero-chips") if any(chips) else None, cls="hero-status")


def _next_line(session):
    """'Next: Study Room A in 2 h 15 min. Check-in opens 09:45' (or the admin's day)."""
    user = current_user(session)
    now = datetime.now()
    if is_admin(session):
        return None                    # the admin's "Today on campus" tiles already say this
    clock = now.strftime("%H:%M")
    upcoming = [b for b in list_bookings(upcoming=True, user_id=user["user_id"], limit=10)
                if b["status"] == "confirmed" and (b["booking_date"] > now.date().isoformat()
                                                   or b["end_time"] > clock)]
    if not upcoming:
        return None
    b = upcoming[0]
    start = datetime.fromisoformat(f'{b["booking_date"]}T{b["start_time"]}')
    if start <= now:
        when = f'now, until {b["end_time"]}'
    else:
        mins = int((start - now).total_seconds() // 60)
        days, rem = divmod(mins, 24 * 60)
        when = (f"in {days} day{'s' if days != 1 else ''}" if days else
                f"in {rem // 60} hr {rem % 60} min" if rem >= 60 else f"in {rem} min")
    opens = (start - timedelta(minutes=CHECK_IN_EARLY)).strftime("%H:%M")
    extra = ("" if b.get("checked_in") else
             f" Check-in opens {opens}." if start > now else " Check in now.")
    on = f' ({_pretty_date(b["booking_date"], "%a %d %b")} {b["start_time"]})' if start - now > timedelta(days=1) else ""
    # Check in / Check out right here when it is open (this used to be a separate card).
    buttons = _attendance_buttons(b, back="/")
    if b.get("checked_in") and buttons:
        extra = f" You checked in at {b['checked_in']}. Check out when you leave, so the time you don't use is freed for others."
    return Div(Strong(f'Next: {b["resource_name"]} '), f"{when}{on}.{extra}", *buttons,
               cls="hero-next" + (" ready" if buttons else ""))


CAL_DAY_CAP = 8      # bookings shown per day in the week view before "+N more"


def _cal_shown(entries, bookings, today_iso, cap=CAL_DAY_CAP, now=None):
    """Which entries a day shows before "+N more": the first `cap`. For today,
    start at the first booking still to finish, so the column shows what is
    on now and next rather than what is already over."""
    if len(entries) <= cap:
        return set(range(len(entries)))
    start = 0
    if bookings and bookings[0]["booking_date"] == today_iso:
        # (an all-day out-of-use block does not count: it is "on" all day)
        start = next((i for i, b in enumerate(bookings)
                      if b["status"] != "blocked" and not _has_ended(b, now)), len(bookings))
        start = max(0, min(start, len(entries) - cap))
    return set(range(start, start + cap))


def _my_calendar(session, st):
    user = current_user(session)
    staff, admin = is_staff(session), is_admin(session)
    days = _cal_range(st)
    items, waits = _cal_items(session, days, st)
    today = date.today()
    by_day = {}
    for b in items:
        by_day.setdefault(b["booking_date"], []).append(b)
    waits_by_day = {}
    for w in waits:
        waits_by_day.setdefault(w["booking_date"], []).append(w)
    first = st["from"]
    if st["view"] == "week":
        prev, nxt = first - timedelta(days=7), first + timedelta(days=7)
        title = f'{days[0].strftime("%d %b")} – {days[-1].strftime("%d %b %Y")}'
    else:
        prev = (first - timedelta(days=1)).replace(day=1)
        nxt = (first + timedelta(days=32)).replace(day=1)
        title = first.strftime("%B %Y")

    def new_link(d):
        if admin:
            return A("+", href=f"/blocks/new?d={d.isoformat()}", cls="mc-add", title="Block a resource on this day",
                     aria_label=f'Block a resource on {d.strftime("%A %d %B")}')
        return A("+", href=f"/book?view=list&d={d.isoformat()}", cls="mc-add", title="Book a room on this day",
                 aria_label=f'Book a room on {d.strftime("%A %d %B")}')

    # Staff and admins filter the calendar from one Filters button.
    filters, filter_line = (None, None)
    if staff:
        buildings = sorted({r["building"] for r in list_resources(active_only=True) if r["building"]}) if admin else ()
        filters, filter_line = _cal_filters(st, staff, admin, buildings)
    controls = Div(
        _cal_link("‹", st, nav="prev", **{"from": prev, "day": None}),
        _cal_link("Today", st, **{"from": today, "day": None}),
        _cal_link("›", st, nav="next", **{"from": nxt, "day": None}),
        H3(title, cls="mc-title"),
        Span(cls="spacer"),
        filters,
        # Switching between week and month keeps today in view when it is showing
        # (a week starting Mon 30 Nov should open December, not November).
        Div(*[_cal_link(label, st, cls="", view=v, current=v == st["view"],
                        **{"day": None, "from": today if days[0] <= today <= days[-1] else
                           (st["from"] if st["view"] == "month" else st["from"] + timedelta(days=3))})
              for v, label in (("week", "Week"), ("month", "Month"))],
            cls="cal-toggle mc-views", role="group", aria_label="Week or month"),
        cls="mc-bar")

    capped_week = False
    if st["view"] == "week":
        cols = []
        for d in days:
            iso = d.isoformat()
            # Admins see a whole campus a day, so entries stay short (who is on hover and in the panel).
            day_bookings = sorted(by_day.get(iso, []), key=lambda x: x["start_time"])
            entries = [_cal_entry(b, user, staff, admin, compact=admin) for b in day_bookings]
            entries += [_cal_wait(w) for w in waits_by_day.get(iso, [])]
            # Bookings only (as in the month view): requests and blocks have their own marks.
            count = sum(1 for b in by_day.get(iso, []) if b["status"] in ("confirmed", "completed", "no_show"))
            # A busy day shows CAL_DAY_CAP entries; the rest are marked "more"
            # and hidden until the day, or the whole week, is expanded.
            shown = _cal_shown(entries, day_bookings, today.isoformat())
            hidden = len(entries) - len(shown)
            # Hidden entries before the shown ones (today, once the morning is
            # over) are offered at the top as "earlier"; the rest at the bottom.
            earlier = min(shown) if hidden else 0
            later = hidden - earlier

            def day_more(n, word, where):
                return Button(f"+{n} {word}", type="button", cls=f"mc-day-more {where}",
                              title="Expand the calendar to show every booking this week")
            for i, e in enumerate(entries):
                if i not in shown:
                    e.attrs["class"] = e.attrs.get("class", "") + " mc-more-item"
            capped_week = capped_week or hidden > 0
            cls = "mc-col" + (" today" if d == today else "") + (" weekend" if d.weekday() >= 5 else "") \
                + (" past" if d < today else "")
            cols.append(Div(
                Div(Span(d.strftime("%a"), cls="mc-dow"), Span(str(d.day), cls="mc-num"),
                    Span(f"{count}", cls="mc-count", title=f'{count} booking{"s" if count != 1 else ""} on this day')
                    if admin and count else None,
                    cls="mc-head"),
                day_more(earlier, "earlier", "top") if earlier else None,
                Div(*entries, cls="mc-items") if entries else Div("Free", cls="mc-free"),
                day_more(later, "more", "bottom") if later else None,
                new_link(d) if d >= today else None,
                cls=cls))
        body = Div(*cols, cls="mc-week" + (" campus" if admin else ""))
        if capped_week:
            # One switch for the whole week; the choice is kept on this computer.
            body = Div(body, Div(Button(Span("Expand calendar", cls="when-closed"), Span("Collapse calendar", cls="when-open"),
                                        type="button", cls="btn btn-ghost btn-sm mc-expand", aria_expanded="false"),
                                 cls="mc-expand-row"))
    else:
        cells = []
        counts = {iso: len([b for b in bs if b["status"] in ("confirmed", "completed", "no_show")])
                  for iso, bs in by_day.items()}
        peak = max(counts.values(), default=0)
        for d in days:
            iso = d.isoformat()
            bs = sorted(by_day.get(iso, []), key=lambda x: x["start_time"])
            inside = d.month == first.month
            cls = "mc-cell" + ("" if inside else " out") + (" today" if d == today else "") \
                + (" weekend" if d.weekday() >= 5 else "") + (" chosen" if st["day"] == d else "")
            if admin:
                n = counts.get(iso, 0)
                level = 0 if not n else 1 + min(3, int(3 * n / max(peak, 1)))
                reqs = sum(1 for b in bs if b["status"] == "pending")
                blks = sum(1 for b in bs if b["status"] == "blocked")
                inner = [Span(f"{n} booking{'s' if n != 1 else ''}", cls="mc-heatnum") if n else None,
                         # Labelled pills (not bare symbols): each opens that day's list.
                         Div(_cal_link(f'{reqs} request{"s" if reqs != 1 else ""}', st, cls="mc-pill req",
                                       day=d, **{"from": first}) if reqs else None,
                             _cal_link(f"{blks} closed", st, cls="mc-pill closed", day=d, **{"from": first})
                             if blks else None, cls="mc-pills") if reqs or blks else None]
                cls += f" heat{level}"
            else:
                shown = [_cal_entry(b, user, staff, admin, compact=True) for b in bs[:2]]
                shown += [_cal_wait(w) for w in waits_by_day.get(iso, [])][:max(0, 2 - len(shown))]
                more = len(bs) + len(waits_by_day.get(iso, [])) - len(shown)
                inner = shown + ([Span(f"+{more} more", cls="mc-more")] if more > 0 else [])
            cells.append(Div(
                _cal_link(str(d.day), st, cls="mc-daylink", day=d, **{"from": first}),
                *[x for x in inner if x is not None],
                cls=cls))
        heads = [Div(x, cls="mc-dowh") for x in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")]
        body = Div(*heads, *cells, cls="mc-month")

    day_panel = None
    if st["view"] == "month" and st["day"]:
        iso = st["day"].isoformat()
        day_b = sorted(by_day.get(iso, []), key=lambda x: x["start_time"])
        listing, total = _day_list(day_b, waits_by_day.get(iso, []), user, staff, admin)
        show_all = (Button(Span(f"Show all {total}", cls="when-closed"), Span("Show fewer", cls="when-open"),
                           type="button", cls="btn btn-ghost btn-sm mc-day-all")
                    if total > CAL_DAY_CAP else None)
        booked = sum(1 for b in day_b if b["status"] in ("confirmed", "completed", "no_show"))
        asked = sum(1 for b in day_b if b["status"] == "pending")
        summary = " · ".join(x for x in (
            f'{booked} booking{"s" if booked != 1 else ""}' if booked else None,
            f'{asked} request{"s" if asked != 1 else ""}' if asked else None) if x)
        day_panel = Div(
            Div(Strong(st["day"].strftime("%A %d %B")), Span(f" · {summary}", cls="dl-sum") if summary else None,
                Span(cls="spacer"),
                A("Find a room for this day" if not admin else "Block a resource on this day",
                  href=(f"/blocks/new?d={iso}" if admin else f"/book?view=list&d={iso}"), cls="btn btn-ghost btn-sm"),
                cls="mc-bar"),
            listing if total else P("Nothing on this day.", cls="muted"),
            Div(show_all, cls="mc-expand-row") if show_all else None,
            cls="mc-dayview")

    present = {CAL_SHAPES.get(b["status"], "sq") for b in items} | ({"ring"} if waits else set())
    keys = [("sq", "Booked"), ("tri", "Awaiting approval"), ("ci", "No-show"), ("blk", "Out of use"),
            ("ring", "Waitlist")]
    if admin and st["view"] == "month":
        # The admin's month is shaded by how busy each day is; requests and blocks are counted.
        # (requests and closed rooms are labelled on each day, so need no key)
        keys = [("heat", "Lighter to darker: quieter to busier")]
        present = {"heat"}
    legend = Div(*[Span(Span(cls=f"mc-shape {k}"), label) for k, label in keys if k in present],
                 Span("Faded: already over" if any(d < today for d in days) else None),
                 Span("Click anything for details · ← → to move"), cls="wcal-legend")
    heading = "Campus calendar" if admin else "My calendar"
    hint = ("Everything across campus" if admin else
            "Everything across campus, to look at only" if st.get("campus") and staff else
            "Your bookings and your department's rooms" if st["dept"] else "Your bookings, requests and waitlist")
    return Div(
        Div(H3(heading), Span(hint, cls="card-hint"), cls="card-head"),
        Div(controls,
            filter_line,
            body, day_panel, legend, cls="card-body"),
        cls="card mycal", id="mycal", data_view=st["view"],
        data_dept="all" if st.get("campus") else "1" if st["dept"] else "",
        data_layers=",".join(st["layers"]),
    )


def _cal_from_request(req):
    q = req.query_params                         # ("from" is a Python keyword, so read it here)
    return _cal_state(q.get("view", ""), q.get("from", ""), q.get("day", ""), q.get("dept", ""),
                      q.get("layers", ""), q.get("building", ""))


@rt("/calendar/mine")
def get(req, session):
    """Just the dashboard calendar card, for its buttons to swap in."""
    return HTMLResponse(to_xml(_my_calendar(session, _cal_from_request(req))))


def _plus(label):
    """A button label with a drawn plus sign. The font's own "+" sits below
    the middle of the text, so it never lines up with the words."""
    return (NotStr('<svg class="btn-plus" viewBox="0 0 12 12" width="11" height="11" fill="none" aria-hidden="true">'
                   '<path d="M6 1v10M1 6h10" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>'),
            label)


def _new_action(session):
    """The main button: admins block a resource; everyone else books one."""
    if is_admin(session):
        return A(*_plus("Block a resource"), href="/blocks/new", cls="btn btn-primary")
    return A(*_plus("Book a room"), href="/book", cls="btn btn-primary")


# ---------------- Resources ----------------
FEATURE_CHOICES = ["Projector", "Large screen", "Whiteboard", "Lecture capture", "Microphone", "Hearing loop",
                   "Video-call kit", "Movable furniture", "Power sockets", "Wi-Fi", "Step-free access"]


def _room_usage(days=30):
    """{resource_id: (bookings, utilisation %)} for the last `days` days."""
    out = {}
    for u in resource_usage(days):
        rule = rule_for(u["resource_type"])
        open_hours = (rule.close_hour - rule.open_hour) * days
        out[u["resource_id"]] = (u["bookings"], round(u["hours"] / open_hours * 100, 1) if open_hours else 0.0)
    return out


def _active_switch(r, back):
    """A small on/off switch. Turning a room off checks its future bookings first."""
    on = r["is_active"]
    return Form(Button(Span(cls="knob"), Span("Active" if on else "Inactive", cls="sr"),
                       cls="switch" + (" on" if on else ""), role="switch", aria_checked="true" if on else "false",
                       title="Make inactive" if on else "Make active",
                       aria_label=f'{r["resource_name"]}: {"active" if on else "inactive"}. Change it.'),
                Hidden(name="back", value=back),
                method="post", action=f'/resources/{r["resource_id"]}/active?on={"0" if on else "1"}',
                style="display:inline",
                **(_ask(f'Take {r["resource_name"]} out of use?', "Nobody can book it until you turn it back on.",
                        "Take out of use", no="Keep it in use") if on else {}))


@rt("/resources")
def get(session, msg: str = "", kind: str = "info", rtype: str = "", q: str = "", status: str = "",
        unused: str = ""):
    # Students and staff find rooms on Book a room; admins get every room,
    # grouped by building like Block a resource, with each room's door screen.
    if not is_admin(session):
        return RedirectResponse("/book?view=list" + (f"&rtype={quote_plus(rtype)}" if rtype else ""), status_code=303)
    user = current_user(session)
    got = _together(rooms=lambda: list_resources(), usage=_room_usage)
    usage, every = got["usage"], got["rooms"]
    rtype = rtype if rtype in {r["resource_type"] for r in every} else ""
    show = "inactive" if status == "inactive" else ("unused" if unused else "")

    def used(r):
        return usage.get(r["resource_id"], (0, 0.0))

    def row(r):
        n, rate = used(r)
        name = r["resource_name"]
        code = r["room_code"] if r["room_code"] and r["room_code"] not in name else ""
        open_to_all = r["department"] and not outside_department(None, r["department"])
        return Div(
            Span(r["icon"], cls="rp-icon", aria_hidden="true"),
            Div(Div(name, cls="rc-name"),
                Div(" · ".join(x for x in (code, r.get("floor"), r["resource_type"]) if x), cls="rc-meta")),
            Span(f'{r["capacity"]} seat{"s" if r["capacity"] != 1 else ""}', cls="rm-seats"),
            Div(Div(r["department"] or "No department", cls="rm-dept"),
                Span("open to everyone", cls="badge confirmed tag") if open_to_all else None),
            Div(Div(f'{n} booking{"s" if n != 1 else ""}', cls="rm-n"),
                Div(f"{rate:g}% used", cls="rc-meta") if n else Div("unused", cls="rc-meta rm-unused")),
            _active_switch(r, "/resources"),
            Div(_info_button(r, label="Info"),
                A("Display", href=f'/resources/{r["resource_id"]}/display', target="_blank", cls="btn btn-ghost btn-sm",
                  title="Open the check-in code screen for the screen by this room (new tab)"),
                A("Edit", href=f'/resources/{r["resource_id"]}/edit', cls="btn btn-ghost btn-sm"), cls="rm-acts"),
            cls="rm-row" + ("" if r["is_active"] else " off"), data_type=r["resource_type"],
            data_unused="1" if r["is_active"] and not n else "", data_off="" if r["is_active"] else "1",
            data_search=" ".join(str(x) for x in (name, r["building"], r["room_code"], r["resource_type"],
                                                  r["department"], r.get("features")) if x).lower())

    by_building = {}
    for r in sorted(every, key=lambda r: (r["building"] or "Other", r["resource_name"])):
        by_building.setdefault(r["building"] or "Other", []).append(r)
    groups = []
    for building, rooms in by_building.items():
        idle = sum(1 for r in rooms if r["is_active"] and not used(r)[0])
        off = sum(1 for r in rooms if not r["is_active"])
        notes = [f'{len(rooms)} room{"s" if len(rooms) != 1 else ""}'] + ([f"{idle} unused"] if idle else []) \
            + ([f"{off} out of use"] if off else [])
        groups.append(Details(Summary(Span(building, cls="rc-bname"), Span(" · ".join(notes), cls="rc-bcount"),
                                      cls="rc-bhead"),
                              Div(*[row(r) for r in rooms], cls="rc-rows"), cls="rc-building"))

    types_here = {r["resource_type"] for r in every}
    chips = [Button("All types", type="button", cls="chip rc-type", data_type="",
                    aria_pressed="false" if rtype else "true")]
    chips += [Button(label, type="button", cls="chip rc-type", data_type=t, aria_pressed="true" if t == rtype else "false")
              for t, label in ROOM_TYPE_CHIPS if t in types_here]
    shows = [Button("Unused only", type="button", cls="chip rm-show", data_show="unused",
                    aria_pressed="true" if show == "unused" else "false"),
             Button("Out of use only", type="button", cls="chip rm-show", data_show="off",
                    aria_pressed="true" if show == "inactive" else "false")]

    active = [r for r in every if r["is_active"]]
    idle_all = sum(1 for r in active if not used(r)[0])
    busiest = max(active, key=lambda r: used(r)[0], default=None)
    tiles = StatsRow(
        Stat("Active", len(active), note="can be booked"),
        Stat("Out of use", len(every) - len(active), note="switched off", href="/resources?status=inactive"),
        Stat("Unused", idle_all, note="no bookings in 30 days", href="/resources?unused=1"),
        Stat("Busiest room", used(busiest)[0] if busiest else 0, unit="bookings",
             note=busiest["resource_name"] if busiest and used(busiest)[0] else "no bookings in 30 days"))
    rooms_box = Div(
        Div(Label("Search", _for="rm-search"), Span(f"{len(every)} rooms", cls="rm-count muted"), cls="rc-head"),
        Div(Input(type="search", id="rm-search", cls="rp-input", value=q.strip()[:60],
                  placeholder="Search rooms, buildings, codes or features…", aria_label="Search rooms"),
            *shows, cls="rm-searchrow", role="group", aria_label="Search and show"),
        Div(*chips, cls="rc-types", role="group", aria_label="Room type"),
        Div(*groups, cls="rc-list"),
        P("No rooms match. Try another type or search.", cls="muted rc-none", hidden=True),
        cls="rc rm field", id="rooms-list")
    return Page(
        "Rooms", *([Alert(msg, kind)] if msg else []), tiles,
        Card("All rooms", rooms_box, hint="Switch a room off to stop bookings. Its history stays."),
        subtitle="Every bookable room and piece of equipment: add, edit, or take one out of use.",
        active="/resources", user=user,
        actions=[A(*_plus("Add a room"), href="/resources/new", cls="btn btn-primary")],
    )


# ---------------- Room information (the side panel) ----------------
# "More info" on any room opens a panel at the side with everything about
# it: what it is for, capacity, equipment, accessibility, the booking rules,
# what is booked today, and a link to find it on the campus map.
MAZEMAP_URL = ("https://use.mazemap.com/#v=1&config=Warwick&campusid=2188&zlevel=1"
               "&center=-1.562224,52.380625&zoom=13.2")


def _room_info(r, session):
    user = current_user(session)
    staff, admin = is_staff(session), is_admin(session)
    rule = rule_for(r["resource_type"])
    today = date.today().isoformat()
    now = datetime.now().strftime("%H:%M")
    slots = slots_for(r["resource_id"], today)
    features = [f.strip() for f in (r.get("features") or "").split(",") if f.strip()]
    step_free = any("step-free" in f.lower() for f in features)
    needs_ok = not admin and outside_department(_department(session), r.get("department"))
    staff_only = rule.staff_only and user["role"] == "student"
    busy_now = next((s for s in slots if s["start_time"] <= now < s["end_time"]), None)

    if staff_only:
        book = Span("Staff only: for lectures and classes", cls="badge completed")
    elif admin:
        book = A("Block this room", href=f'/blocks/new?resource_id={r["resource_id"]}', cls="btn btn-ghost")
    else:
        book = A("Request this room" if needs_ok else "Book this room",
                 href=f'/bookings/new?resource_id={r["resource_id"]}', cls="btn btn-primary")
    where = " · ".join(x for x in (r["building"], r.get("floor"), r["room_code"]) if x)
    if admin or not r.get("department"):
        dept = (r.get("department") or "—") + ("" if not r.get("department") else
                (" · open to everyone" if not outside_department(None, r.get("department"))
                 else " · others need approval"))
    else:
        dept = f'{r["department"]} · ' + ("you would need an admin's approval" if needs_ok else "open to you")
    facts = [
        ("Type", r["resource_type"]),
        ("Capacity", f'{r["capacity"]} {"person" if r["capacity"] == 1 else "people"}'),
        ("Where", where or "—"),
        ("Department", dept),
        ("Booking rules", rule.summary),
        ("Access", "Step-free access" if step_free else
         "No step-free access listed: ask the Library help desk before you go"),
    ]
    today_rows = [Li(Span(f'{s["start_time"]}–{s["end_time"]}', cls="ri-time"),
                     f'Out of use: {s["purpose"]}' if s.get("blocked") else (s["user_name"] if staff else "Booked"))
                  for s in slots]
    return Div(
        Div(Span(r["icon"], cls="ri-icon"),
            Div(H2(r["resource_name"]), Div(where, cls="ri-where")),
            Button("×", type="button", cls="ri-close", aria_label="Close room information"),
            cls="ri-head"),
        Div(Span("Inactive", cls="badge inactive") if not r["is_active"] else
            Span(_next_free(slots, rule), cls="badge confirmed") if not busy_now else
            Span("In use now", cls="badge cancelled"),
            Span(_next_free(slots, rule), cls="ri-next") if r["is_active"] and busy_now else None, cls="ri-status"),
        P(r.get("notes") or "", cls="ri-notes") if r.get("notes") else None,
        Dl(*[x for k, v in facts for x in (Dt(k), Dd(v))], cls="ri-facts"),
        Div(H3("Equipment and features"),
            Div(*[Span(f, cls="ri-chip") for f in features], cls="ri-chips") if features
            else P("No equipment listed.", cls="muted"), cls="ri-section"),
        Div(H3(f"Today, {_pretty_date(today, '%a %d %b')}"),
            Ul(*today_rows, cls="ri-today") if today_rows else P("Nothing booked today.", cls="muted"),
            cls="ri-section"),
        Div(book,
            A("Week view", href=f'/book?view=week&rid={r["resource_id"]}', cls="btn btn-ghost"),
            cls="ri-actions"),
        _map_section(r, r.get("floor") or ""),
        cls="ri", data_title=r["resource_name"],
    )


def _map_section(r_or_b, floor="", show_place=True):
    """Where it is: the building and floor, the campus map (loaded lazily, so
    it only downloads when the panel is scrolled to it), and a link to open
    the full map in a new tab."""
    building = r_or_b.get("building") or ""
    return Div(H3("Where it is"),
               P(" · ".join(x for x in (building, floor, r_or_b.get("room_code")) if x), cls="ri-where")
               if show_place else None,
               Div(Iframe(src=MAZEMAP_URL, title=f"Campus map around {building}", loading="lazy",
                          referrerpolicy="no-referrer", allow="fullscreen"), cls="ri-mapframe"),
               A(_icon_map(), "Open campus map", href=MAZEMAP_URL, target="_blank", rel="noopener noreferrer",
                 cls="btn btn-ghost ri-map"),
               P(f"Look for {building} on the map. The full map opens in a new tab.", cls="ri-foot"),
               cls="ri-section")


def _next_free(slots, rule, now=None):
    """'Free now until 14:00', 'In use until 15:30, then free until 18:00', or None."""
    now = now or datetime.now()
    clock = now.strftime("%H:%M")
    close = "24:00" if rule.close_hour >= 24 else f"{rule.close_hour:02d}:00"
    opens = f"{rule.open_hour:02d}:00"
    if clock >= close:
        return "Closed for the rest of today"
    end = lambda s: "24:00" if s["end_time"] == "00:00" else s["end_time"]
    busy = sorted(slots, key=lambda s: s["start_time"])
    t = max(clock, opens)
    for s in busy:                      # walk forward through anything running at t
        if s["start_time"] <= t < end(s):
            t = end(s)
    nxt = next((s["start_time"] for s in busy if s["start_time"] > t), close)
    if t >= close:
        return "Booked for the rest of today"
    if t == max(clock, opens) and clock >= opens:
        return f"Free now until {nxt}" if nxt != "24:00" else "Free for the rest of the day"
    return f"Next free: {t}–{nxt}"


def _icon_map():
    return NotStr('<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
                  'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2z"/>'
                  '<path d="M9 4v14M15 6v14"/></svg>')


@rt("/resources/{rid}/info")
def get(rid: int, session):
    """The room information panel's contents (loaded into the side panel)."""
    r = get_resource(rid)
    if not r:
        return HTMLResponse('<div class="ri"><p class="muted">That room could not be found.</p></div>', status_code=404)
    return HTMLResponse(to_xml(_room_info(r, session)))


def _info_button(r, label="More info", cls="btn btn-ghost btn-sm"):
    return Button(label, type="button", cls=cls, data_info=str(r["resource_id"]),
                  aria_label=f'More information about {r["resource_name"]}')


CLOSED_NOTE = "Room closed by an admin"


NEW_BUILDING = "__new"
ADD_ROOM_SUB = "Students and staff can book it as soon as you add it."
EDIT_ROOM_SUB = "Changes show straight away in Find a room and Room info."


def _resource_form(r=None, action="/resources/new", v=None):
    """Add or edit a room, in the sections the room list uses: what it is, where
    it is, its features and a description. v: values typed in, kept when the form
    comes back with a message."""
    v = v or {}
    g = lambda k, d="": v.get(k, r[k] if r and r.get(k) is not None else d)
    feats = [f.strip() for f in (g("features") or "").split(",") if f.strip()]
    others = ", ".join(f for f in feats if f not in FEATURE_CHOICES)
    depts = list_departments()
    types = type_names()
    rules = {t: f"{t} booking rules: {rule_for(t).summary}" for t in types}
    rtype = g("resource_type")
    buildings = sorted({x["building"] for x in list_resources() if x["building"]})
    building = g("building")
    if building and building not in buildings:
        buildings = sorted(buildings + [building])
    active = str(g("is_active", True)) in ("True", "1")

    def section(title, *body, note=None):
        return Div(Div(H4(title), Span(note, cls="muted") if note else None, cls="rf-head"), *body, cls="rf-section")

    return Form(
        section("What it is", Div(
            Field("resource_name", value=g("resource_name"), label="Name", required=True, maxlength=str(MAX_NAME),
                  placeholder="Study Room 3.05"),
            SelectField("resource_type", types, value=rtype, blank="" if rtype else "Choose a type", label="Type"),
            Field("capacity", value=g("capacity", 1), type="number", min=1, max=MAX_CAPACITY, label="Seats"),
            SelectField("department_id", [(str(d["department_id"]), d["name"]) for d in depts],
                        value=str(g("department_id") or ""), blank="Open to everyone", label="Department"),
            cls="rf-grid what"),
            Div(rules.get(rtype, "Choose a type to see its booking rules."), cls="rf-rules", id="rf-rules",
                data_rules=json.dumps(rules))),
        section("Where it is", Div(
            SelectField("building_pick", buildings + [(NEW_BUILDING, "A new building…")], value=building,
                        blank="Choose a building", label="Building"),
            Field("floor", value=g("floor"), label="Floor", placeholder="Third floor"),
            Field("room_code", value=g("room_code"), label="Room code", placeholder="LIB3.05"),
            cls="rf-grid where"),
            Div(Field("building_new", label="New building's name", placeholder="Science Concourse"),
                cls="rf-newb", id="rf-newb", hidden=True)),
        section("Features",
                Div(*[Label(Input(type="checkbox", name="feature", value=f, checked=f in feats), f, cls="feat-chip")
                      for f in FEATURE_CHOICES], cls="feat-chips", role="group", aria_label="Features"),
                Input(name="features_other", id="features-other", value=others, cls="rf-other",
                      placeholder="Anything else", aria_label="Other features"),
                note="Step-free access shows in the Book a room filter"),
        section("Description",
                Textarea(g("notes"), name="notes", id="notes", rows=3, cls="rf-notes",
                         placeholder="Quiet room with a large table, near the lifts", aria_label="Description"),
                note="Everyone sees this in Room info"),
        Div(Button("Save changes" if r else "Add room", cls="btn btn-primary"),
            A("Cancel", href="/resources", cls="btn btn-ghost"),
            Span(cls="spacer"),
            Label(Span("Can be booked"), Hidden(name="is_active", value="0"),
                  Input(type="checkbox", name="is_active", value="1", checked=active, role="switch", cls="sw"),
                  cls="rf-active"),
            cls="rf-actions"),
        method="post", action=action, cls="room-form",
    )


def _read_room_form(f):
    """The room form's fields, tidied, plus any error."""
    v = {k: (f.get(k) or "").strip() for k in ("resource_name", "resource_type", "capacity", "building", "floor",
                                               "room_code", "notes", "is_active", "department_id")}
    if not v["building"]:            # the form picks a building, or names a new one
        pick = (f.get("building_pick") or "").strip()
        v["building"] = (f.get("building_new") or "").strip()[:80] if pick == NEW_BUILDING else pick
    feats = [x for x in f.getlist("feature") if x in FEATURE_CHOICES]
    feats += [x.strip() for x in (f.get("features_other") or "").split(",") if x.strip()]
    v["features"] = ", ".join(dict.fromkeys(feats))[:400]
    dept = parse_int(v["department_id"])
    v["department_id"] = dept if dept and any(d["department_id"] == dept for d in list_departments()) else None
    err = resource_error(v["resource_name"], v["resource_type"], v["capacity"], v["is_active"] or "1", type_names())
    return v, err


def _close_review(session, r, stranded, confirm_action, extra_hidden=()):
    """Closing a room with bookings still to come: show who, then confirm."""
    rows = [Tr(Td(_pretty_date(b["booking_date"], "%a %d %b")), Td(f'{b["start_time"]}–{b["end_time"]}'),
               Cell(b["user_name"], b["university_id"]), Td(StatusBadge(b["status"]))) for b in stranded]
    return Page(
        f'Close {r["resource_name"]}',
        Card(f"This cancels {len(stranded)} booking{'s' if len(stranded) != 1 else ''}",
             P(f'Nobody can book {r["resource_name"]} while it is inactive. These bookings and requests are still to '
               f"come: they will be cancelled, and each person sees why: “{CLOSED_NOTE}”.", cls="muted"),
             DataTable(["Date", "Time", "Booked by", "Status"], rows),
             Form(*extra_hidden, Hidden(name="confirm", value="1"),
                  Button(f"Close the room and cancel {len(stranded)}", cls="btn btn-danger"),
                  A("Keep it open", href=f'/resources/{r["resource_id"]}/edit', cls="btn btn-ghost",
                    style="margin-left:8px"),
                  method="post", action=confirm_action, style="margin-top:16px"),
             hint="Nothing has changed yet"),
        subtitle="Check who is affected before you confirm.", active="/resources", user=current_user(session))


def _cancel_stranded(session, stranded):
    me = current_user(session)["user_id"]
    for b in stranded:
        confirmed = b["status"] == "confirmed"
        set_booking_status(b["booking_id"], "cancelled" if confirmed else "declined", note=CLOSED_NOTE)
        log_activity(me, "booking.cancelled" if confirmed else "request.declined",
                     _what(b) + " · room closed", booking_id=b["booking_id"])


@rt("/resources/new")
def get(session):
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    return Page("Add a room", Div(_resource_form(), cls="card room-card"), subtitle=ADD_ROOM_SUB,
                active="/resources", user=current_user(session))


@rt("/resources/new")
async def post(req, session):
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    v, err = _read_room_form(await req.form())
    if err:
        return Page("Add a room", Alert(err, "error"), Div(_resource_form(v=v), cls="card room-card"),
                    subtitle=ADD_ROOM_SUB, active="/resources", user=current_user(session))
    create_resource(v["resource_name"], v["resource_type"], v["building"], v["room_code"], int(v["capacity"]),
                    v["notes"], v["is_active"] != "0", department_id=v["department_id"], floor=v["floor"],
                    features=v["features"])
    log_activity(current_user(session)["user_id"], "resource.created", f'{v["resource_name"]} ({v["resource_type"]})')
    return go("/resources", f'{v["resource_name"]} added.', "ok")


@rt("/resources/{rid}/edit")
def get(rid: int, session, msg: str = "", kind: str = "error"):
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    r = get_resource(rid)
    if not r:
        return go("/resources", "Room not found.", "error")
    danger = Card("Delete this room",
                  P("Deleting removes it for good, and only works for a room that has never been booked. "
                    "To stop bookings but keep its history, switch off Can be booked instead.", cls="muted"),
                  Form(Button("Delete room", cls="btn btn-danger btn-sm"), method="post",
                       action=f"/resources/{rid}/delete", style="margin-top:12px",
                       **_ask(f'Delete {r["resource_name"]} for good?', "This cannot be undone.", "Delete room")))
    return Page(f'Edit {r["resource_name"]}', *([Alert(msg, kind)] if msg else []),
                Div(_resource_form(r, f"/resources/{rid}/edit"), cls="card room-card"), danger,
                subtitle=EDIT_ROOM_SUB, active="/resources", user=current_user(session),
                actions=[A("Open check-in display", href=f"/resources/{rid}/display", target="_blank",
                           cls="btn btn-ghost")])


@rt("/resources/{rid}/edit")
async def post(rid: int, req, session):
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    r = get_resource(rid)
    if not r:
        return go("/resources", "Room not found.", "error")
    f = await req.form()
    v, err = _read_room_form(f)
    if err:
        return Page(f'Edit {r["resource_name"]}', Alert(err, "error"),
                    Div(_resource_form(r, f"/resources/{rid}/edit", v=v), cls="card room-card"),
                    subtitle=EDIT_ROOM_SUB, active="/resources", user=current_user(session))
    closing = r["is_active"] and v["is_active"] == "0"
    stranded = future_bookings_for(rid) if closing else []
    if stranded and f.get("confirm") != "1":
        keep = [Hidden(name=k, value=str(v[k] if v[k] is not None else "")) for k in
                ("resource_name", "resource_type", "capacity", "building", "floor", "room_code", "notes",
                 "is_active", "department_id")]
        keep += [Hidden(name="features_other", value=v["features"])]
        return _close_review(session, r, stranded, f"/resources/{rid}/edit", keep)
    _cancel_stranded(session, stranded)
    update_resource(rid, v["resource_name"], v["resource_type"], v["building"], v["room_code"], int(v["capacity"]),
                    v["notes"], v["is_active"] != "0", department_id=v["department_id"], floor=v["floor"],
                    features=v["features"])
    log_activity(current_user(session)["user_id"], "resource.updated",
                 f'{v["resource_name"]} ({v["resource_type"]}, {"active" if v["is_active"] != "0" else "inactive"})'
                 + (f" · {len(stranded)} bookings cancelled" if stranded else ""), resource_id=rid)
    return go("/resources", f'{v["resource_name"]} saved.'
              + (f" {len(stranded)} booking{'s' if len(stranded) != 1 else ''} cancelled; the people affected can see why."
                 if stranded else ""), "ok")


@rt("/resources/{rid}/active")
def post(rid: int, session, on: str = "1", back: str = "/resources", confirm: str = ""):
    """The on/off switch on the room list."""
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    back = _back(back) if back.startswith("/resources") else "/resources"
    r = get_resource(rid)
    if not r:
        return go(back, "Room not found.", "error")
    turning_on = on == "1"
    stranded = [] if turning_on else future_bookings_for(rid)
    if stranded and confirm != "1":
        return _close_review(session, r, stranded, f"/resources/{rid}/active?on=0",
                             [Hidden(name="back", value=back)])
    _cancel_stranded(session, stranded)
    set_resource_active(rid, turning_on)
    log_activity(current_user(session)["user_id"], "resource.updated",
                 f'{r["resource_name"]} ({"active" if turning_on else "inactive"})'
                 + (f" · {len(stranded)} bookings cancelled" if stranded else ""), resource_id=rid)
    return go(back, f'{r["resource_name"]} is {"active and can be booked" if turning_on else "inactive"}.'
              + (f" {len(stranded)} booking{'s' if len(stranded) != 1 else ''} cancelled." if stranded else ""), "ok")


@rt("/resources/{rid}/delete")
def post(rid: int, session):
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    r = get_resource(rid)
    if not r:
        return go("/resources", "Room not found.", "error")
    if not delete_resource(rid):
        # It has bookings: offer the safe alternative in the same place.
        return Page(f'Delete {r["resource_name"]}',
                    Card("This room cannot be deleted",
                         P(f'{r["resource_name"]} has bookings in its history, which reports and the activity log rely '
                           "on. Make it inactive instead: nobody can book it, and its history stays.", cls="muted"),
                         Form(Hidden(name="back", value="/resources"),
                              Button("Make it inactive instead", cls="btn btn-primary"),
                              A("Back to the room", href=f"/resources/{rid}/edit", cls="btn btn-ghost",
                                style="margin-left:8px"),
                              method="post", action=f"/resources/{rid}/active?on=0")),
                    active="/resources", user=current_user(session))
    log_activity(current_user(session)["user_id"], "resource.deleted", f'{r["resource_name"]}', resource_id=rid)
    return go("/resources", f'{r["resource_name"]} deleted.', "ok")


# ---------------- Bookings ----------------
HISTORY_PAGE = 15
BOOKING_STATUSES = [("confirmed", "Confirmed"), ("pending", "Requests"), ("completed", "Completed"),
                    ("no_show", "No-show"), ("cancelled", "Cancelled"), ("declined", "Declined")]
UPCOMING_PAGE = 25


def _has_ended(b, now=None):
    now = now or datetime.now()
    today = now.date().isoformat()
    end = "24:00" if b["end_time"] == "00:00" else b["end_time"]
    return b["booking_date"] < today or (b["booking_date"] == today and end <= now.strftime("%H:%M"))


def _is_now(b, now=None):
    now = now or datetime.now()
    clock = now.strftime("%H:%M")
    end = "24:00" if b["end_time"] == "00:00" else b["end_time"]
    return b["booking_date"] == now.date().isoformat() and b["start_time"] <= clock < end


def _status_badge(b):
    """The status as people should read it: a confirmed booking whose time
    has passed without a check-out is over, not still 'Confirmed'."""
    if b["status"] == "confirmed" and _has_ended(b):
        return Span("Ended" if b.get("checked_in") else "Ended · no check-in", cls="badge completed")
    return StatusBadge(b["status"])


def _day_label(d):
    """'Today', 'Tomorrow', 'Yesterday', or the date."""
    day = parse_date(d)
    gap = (day - date.today()).days if day else None
    return {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get(gap) or _pretty_date(d, "%a %d %b")


def _booking_cell(b, now_badge=False):
    """The room, where it is, and the purpose underneath (when there is one)."""
    return Td(Div(b["resource_name"], Span("Now", cls="badge now") if now_badge else None, cls="cell-main"),
              Div(f'{b["building"]} {b["room_code"]}'.strip(), cls="cell-sub")
              if f'{b["building"]} {b["room_code"]}'.strip() != b["resource_name"] else None,
              Div(b["purpose"], cls="cell-sub cell-purpose") if b.get("purpose") else None)


def _main_action(b, user, admin):
    """The one action worth a button on the row; the side panel has the rest."""
    mine = b["user_id"] == user["user_id"]
    when = f'{b["resource_name"]}, {_day_label(b["booking_date"]).lower() if _day_label(b["booking_date"]) in ("Today", "Tomorrow") else _day_label(b["booking_date"])} {b["start_time"]}–{b["end_time"]}.'
    if b["status"] == "pending":
        return _post_button(b, "cancelled", "Withdraw", "btn-ghost",
                            _ask("Withdraw your request?", when, "Withdraw request", no="Keep request")) if mine else None
    if b["status"] != "confirmed":
        return None
    if mine:
        attend = _attendance_buttons(b)
        if attend:
            return attend[0]
    if (mine or admin) and not b.get("checked_in"):
        who = "your" if mine else f'{b["user_name"]}\'s'
        return _post_button(b, "cancelled", "Cancel", "btn-ghost",
                            _ask(f"Cancel {who} booking?", when + ("" if mine else " They'll see it was cancelled."),
                                 "Cancel booking", no="Keep booking"))
    return None


def _post_button(b, to, label, style, ask=None):
    return Form(Button(label, cls=f"btn {style} btn-sm"), method="post",
                action=f'/bookings/{b["booking_id"]}/status?to={to}', style="display:inline", **(ask or {}))


def _book_again_link(b):
    return A("Book again", href=f'/bookings/new?resource_id={b["resource_id"]}', cls="btn btn-ghost btn-sm")


@rt("/bookings")
def get(session, msg: str = "", kind: str = "info", who: str = "", q: str = "", status: str = "",
        d: str = "", limit: str = "", soon: str = ""):
    _sweep_no_shows()
    user = current_user(session)
    staff, admin = is_staff(session), is_admin(session)
    # Students see their own bookings. Staff choose: their own (the default)
    # or everyone's, read only. Admins see everyone's, and can act on them.
    everyone = admin or (staff and who == "everyone")
    only_user = None if everyone else user["user_id"]
    status = status if status in dict(BOOKING_STATUSES) else ""
    q, day = q.strip()[:60], (d if parse_date(d) else "")
    limit = parse_int(limit, default=HISTORY_PAGE, max_val=300)
    soon = parse_int(soon, default=UPCOMING_PAGE, max_val=2000)
    filters = dict(search=q if everyone else "", status=status, on_date=day if everyone else None,
                   skip_blocked=True)
    got = _together(upcoming=lambda: list_bookings(upcoming=True, user_id=only_user, **filters),
                    history=lambda: list_bookings(upcoming=False, user_id=only_user, limit=limit + 1, **filters))
    # Finished earlier today but never checked out: that is history now.
    upcoming = [b for b in got["upcoming"] if not _has_ended(b)]
    ended = [b for b in got["upcoming"] if _has_ended(b)][::-1]
    history = ended + got["history"]
    more = len(history) > limit
    history = history[:limit]
    here = "/bookings" + (f"?who=everyone" if everyone and not admin else "")

    def row(b, upcoming_row):
        mine = b["user_id"] == user["user_id"]
        now = upcoming_row and _is_now(b)
        cells = [_booking_cell(b, now_badge=now),
                 None if upcoming_row else Td(_pretty_date(b["booking_date"], "%a %d %b")),
                 Td(f'{b["start_time"]}–{b["end_time"]}')]
        if everyone:
            cells.append(Cell(b["user_name"], b["university_id"]))
        attended = _attendance(b) or (f'Reason: {b["decision_note"]}' if b.get("decision_note")
                                      and b["status"] in ("declined", "cancelled") else None)
        cells = [c for c in cells if c is not None]
        cells.append(Td(_status_badge(b), Div(attended, cls="cell-sub", style="margin-top:4px") if attended else None))
        if upcoming_row:
            action = _main_action(b, user, admin)
        else:
            action = (_book_again_link(b) if mine and not admin and b["status"] in ("completed", "confirmed", "no_show")
                      else None)
        cells.append(Td(Div(action, cls="row-actions", style="justify-content:flex-end") if action else None))
        return Tr(*cells, cls="row-link" + (" now-row" if now else ""), tabindex="0",
                  data_panel=f'/bookings/{b["booking_id"]}/panel?back={quote_plus(here)}',
                  title="Open the details")

    def with_months(bookings):
        """History rows, with a heading row whenever the month changes."""
        out, last = [], None
        width = 5 + (1 if everyone else 0)
        for b in bookings:
            month = b["booking_date"][:7]
            if month != last:
                out.append(Tr(Td(_pretty_date(b["booking_date"], "%B %Y"), colspan=str(width)), cls="month-row"))
                last = month
            out.append(row(b, False))
        return out

    def with_days(bookings):
        """Upcoming rows under a heading for each day, saying how many that day has."""
        per_day = {}
        for b in bookings:
            per_day[b["booking_date"]] = per_day.get(b["booking_date"], 0) + 1
        out, last = [], None
        width = 4 + (1 if everyone else 0)
        for b in bookings[:soon]:
            if b["booking_date"] != last:
                n = per_day[b["booking_date"]]
                label = _day_label(b["booking_date"]) if _day_label(b["booking_date"]) in ("Today", "Tomorrow") \
                    else _pretty_date(b["booking_date"], "%A %d %B")
                out.append(Tr(Td(f'{label} · {n} booking{"s" if n != 1 else ""}', colspan=str(width)),
                              cls="month-row"))
                last = b["booking_date"]
            out.append(row(b, True))
        return out

    def page_url(**more):
        v = {"q": q, "d": day, "status": status, "soon": soon if soon != UPCOMING_PAGE else "",
             "limit": limit if limit != HISTORY_PAGE else "", **more}
        parts = [f"{k}={quote_plus(str(x))}" for k, x in v.items() if x not in ("", None)]
        return here + ("&" if "?" in here else "?") + "&".join(parts) if parts else here

    base = ["Booking", "Date", "Time"] + (["Booked by"] if everyone else []) + ["Status", ""]
    base_up = ["Booking", "Time"] + (["Booked by"] if everyone else []) + ["Status", ""]
    blocks = [Alert(msg, kind)] if msg else []
    if staff and not admin:
        blocks.append(Div(A("Mine", href="/bookings", aria_current="true" if not everyone else None),
                          A("Everyone", href="/bookings?who=everyone", aria_current="true" if everyone else None),
                          cls="cal-toggle", role="group", aria_label="Whose bookings"))
    if everyone:
        blocks.append(Div(Form(
            Hidden(name="who", value="everyone") if not admin else None,
            Div(Field("q", value=q, type="search", label="Search", placeholder="Person, ID, room or code"),
                Field("d", value=day, type="date", label="Date"),
                Hidden(name="status", value=status) if status else None,
                Div(Button("Filter", cls="btn btn-primary"),
                    A("Clear", href=here, cls="btn btn-ghost") if (q or day or status) else None,
                    cls="book-actions", style="margin:0"),
                cls="bk-filters"),
            Div(A("All", href=page_url(status="", soon="", limit=""), cls="chip",
                  aria_current="true" if not status else None),
                *[A(label, href=page_url(status=k, soon="", limit=""), cls="chip",
                    aria_current="true" if status == k else None) for k, label in BOOKING_STATUSES],
                cls="log-views", role="group", aria_label="Status"),
            method="get", action="/bookings"), cls="card book-card"))
    if status and not everyone:
        # From an Account tile: say what is shown, and how to see everything again.
        only = {"no_show": "your no-shows", "pending": "your requests"}.get(
            status, f"{dict(BOOKING_STATUSES)[status].lower()} bookings")
        blocks.append(Div(Span(f"Showing only {only}. "),
                          A("Show all my bookings", href=here), cls="alert info"))
    waiting = [b for b in upcoming if b["status"] == "pending"]
    upcoming = [b for b in upcoming if b["status"] != "pending"]
    if admin and waiting:
        blocks.append(Div(Span(f"{len(waiting)} request{'s' if len(waiting) != 1 else ''} waiting for a decision."),
                          A("Review requests →", href="/requests", cls="btn btn-primary btn-sm"),
                          cls="alert warn", style="display:flex;justify-content:space-between;align-items:center;gap:12px"))
    elif waiting:
        blocks.append(Card("Waiting for approval",
                           DataTable(base_up, with_days(waiting)),
                           hint="Requests do not hold the room until an admin approves them", flush=True))
    past_only = status in ("no_show", "completed")          # these are always in the past
    blocks.append(None if past_only else Card("Upcoming", DataTable(base_up, with_days(upcoming),
                                             empty_msg="Nothing coming up." if everyone else
                                             "Nothing coming up. Book a room to get started."),
                       A(f"Show {min(UPCOMING_PAGE, len(upcoming) - soon)} more", cls="rp-more",
                         style="display:block;width:auto;text-align:center;text-decoration:none;margin:12px 16px",
                         href=page_url(soon=soon + UPCOMING_PAGE)) if len(upcoming) > soon else None,
                       hint="Click a booking for details and every action", flush=True))
    blocks.append(Card("History",
                       DataTable(base, with_months(history), empty_msg="None of your bookings match." if status
                                 else "No past bookings yet."),
                       A(f"Show {HISTORY_PAGE} more", cls="rp-more",
                         style="display:block;width:auto;text-align:center;text-decoration:none;margin:12px 16px",
                         href=here + ("&" if "?" in here else "?") + "&".join(
                             x for x in (f"q={quote_plus(q)}" if q else "", f"d={day}" if day else "",
                                         f"status={status}" if status else "", f"limit={limit + HISTORY_PAGE}") if x))
                       if more else None,
                       hint="Newest first", flush=True))
    if admin:
        blocks.append(P("Blocked times are not listed here. ", A("See Blocked times", href="/blocks"), cls="cal-more"))
    title, sub = (("All bookings", "Every booking across campus. Click one to act on it.") if admin else
                  ("Everyone's bookings", "Every booking across campus, to see who has a room. You can only change your own.")
                  if everyone else ("My bookings", "What you have coming up, and what you have booked before."))
    return Page(title, *blocks, subtitle=sub, active="/bookings", user=user, actions=[_new_action(session)])


def _bookable(resources, role):
    """The resources this person may book: students do not see the staff-only
    teaching spaces (lecture halls and classrooms)."""
    if role == "student":
        return [r for r in resources if not rule_for(r["resource_type"]).staff_only]
    return resources


def _class_size_field(value="", required_hint=True):
    return Field("attendees", value=value, type="number", min=1, max=MAX_CAPACITY, label="Class size",
                 help_text="Needed for lecture halls and classrooms; checked against the room's capacity"
                 if required_hint else "")


def _booked_for(booking_date, start_time, end_time, exclude_id=None):
    """Resource IDs already taken for a slot. An incomplete or invalid
    slot simply means nothing can be marked as taken yet. exclude_id
    ignores the booking being edited."""
    day, start, end = parse_date(booking_date), parse_time(start_time), parse_time(end_time, end_of_day=True)
    if not (day and start and end) or end <= start:
        return set()
    return booked_resource_ids(day.isoformat(), start, end, exclude_id=exclude_id)


def _blocked_for(booking_date, start_time, end_time):
    """Resources blocked by an admin during a slot, with the reason."""
    day, start, end = parse_date(booking_date), parse_time(start_time), parse_time(end_time, end_of_day=True)
    if not (day and start and end) or end <= start:
        return {}
    return blocked_resources(day.isoformat(), start, end)


def _slot_from(d, at, now=None, hours=1, until=""):
    """The slot a click on the calendar (or a Find a space result) asked
    for: date `d`, start `at` and, optionally, end `until`. None unless it
    is a real slot still in the future."""
    now = now or datetime.now()
    day, start = parse_date(d), parse_time(at)
    if not (day and start) or start[3:] not in ("00", "30"):
        return None
    if day < now.date() or (day == now.date() and start <= now.strftime("%H:%M")):
        return None
    finish = parse_time(until, end_of_day=True)
    if finish and finish > start and finish[3:] in ("00", "30"):
        return day.isoformat(), start, finish
    end = min(minutes_between("00:00", start) + hours * 60, 24 * 60)
    return day.isoformat(), start, f"{end // 60:02d}:{end % 60:02d}"


def _default_slot(now=None):
    """The slot the booking form opens on: the next half hour from now,
    for two hours. If today has no bookable start left, tomorrow morning."""
    now = now or datetime.now()
    first, last = OPEN_HOUR * 60, (CLOSE_HOUR - 1) * 60 + 30      # earliest and latest start
    start = max(-(-(now.hour * 60 + now.minute) // 30) * 30, first)   # round up to :00 or :30
    day = now.date()
    if start > last:
        day, start = day + timedelta(days=1), max(9 * 60, first)
    end = min(start + 120, CLOSE_HOUR * 60)
    as_text = lambda m: f"{m // 60:02d}:{m % 60:02d}"
    return day.isoformat(), as_text(start), as_text(end)


def _my_overlaps(session, booking_date, start_time, end_time):
    """What the signed-in person already holds during a slot. Only admins
    are exempt from the one-at-a-time rule; staff follow it like everyone
    else, so no one person can hold several resources unchecked."""
    if is_admin(session):
        return []
    day, start, end = parse_date(booking_date), parse_time(start_time), parse_time(end_time, end_of_day=True)
    if not (day and start and end) or end <= start:
        return []
    return my_overlaps(current_user(session)["user_id"], day.isoformat(), start, end)


def _describe(b):
    waiting = " (awaiting approval)" if b["status"] == "pending" else ""
    return f'{b["resource_name"]} {b["start_time"]}–{b["end_time"]}{waiting}'


def _my_overlaps_text(session, booking_date, start_time, end_time):
    return [_describe(b) for b in _my_overlaps(session, booking_date, start_time, end_time)]


def _nav_badges(user):
    """Numbers shown next to menu items: requests waiting for admins,
    and live waitlist offers for everyone else."""
    if not user:
        return {}
    if user.get("role") != "admin":
        n = len(_live_offers(user))
        out = {"/waitlist": n} if n else {}
        if user.get("role") == "staff" and user.get("senior"):
            try:
                mine = _my_requests_to_decide({"user": user}, list_pending())
            except Exception:
                mine = []
            if mine:
                out["/requests"] = len(mine)
        return out
    try:
        n = count_all_pending()
    except Exception:
        return {}
    return {"/requests": n} if n else {}


ui.NAV_BADGES = _nav_badges


def _nav_info(user):
    """Grey counts for admins: blocks on now or still to come (information, not a job)."""
    if not user or user.get("role") != "admin":
        return {}
    try:
        now = datetime.now()
        n = sum(1 for b in list_blocks() if not _has_ended(b, now))
    except Exception:
        return {}
    return {"/blocks": n} if n else {}


ui.NAV_INFO = _nav_info


ADMINS_DO_NOT_BOOK = "Admins do not make bookings. Block the resource instead if it needs to be kept free."


def _length_text(minutes):
    h, m = divmod(minutes, 60)
    if not h:
        return f"{m} minutes"
    return f"{h} hour{'s' if h != 1 else ''}" + (f" {m} min" if m else "")


def _slot_is_clear(session, r, rule, day, start, end, exclude_id=None):
    """True if this person could book room r from start to end on day with no
    clash, no block, no booking of their own at the same time, inside opening hours."""
    return (not booking_error(day, start, end, open_hour=rule.open_hour, close_hour=rule.close_hour)
            and _mins_of(end, end=True) - _mins_of(start) <= rule.max_hours * 60
            and not has_clash(r["resource_id"], day, start, end, exclude_id=exclude_id)
            and r["resource_id"] not in blocked_resources(day, start, end)
            and not [b for b in _my_overlaps(session, day, start, end) if b["booking_id"] != exclude_id])


def _clear_slot(session, r, rule, day, start, end, held, exclude_id=None):
    """A same-length slot next to what this person already holds, so the
    booking needs no approval for the clash: straight after, or just before."""
    length = _mins_of(end, end=True) - _mins_of(start)
    after = -(-max(_mins_of(b["end_time"], end=True) for b in held) // 30) * 30
    before = min(_mins_of(b["start_time"]) for b in held) // 30 * 30
    for a, b in ((after, after + length), (before - length, before)):
        if 0 <= a and b <= 1440 and _slot_is_clear(session, r, rule, day, _hm(a), "24:00" if b == 1440 else _hm(b),
                                                   exclude_id):
            return _hm(a), "24:00" if b == 1440 else _hm(b)
    return None


def _slot_check(session, r, d, start, end, exclude_id=None, before=None, owner_rules=True):
    """The live summary under the times on the confirm step: how long, whether
    that is allowed, whether the room is still free, and anything that turns
    the booking into a request. The page asks /bookings/check again whenever
    the date or times change, and swaps this block in place."""
    rule = rule_for(r["resource_type"])
    # owner_rules is off when an admin edits someone else's booking: the
    # approval rules are the owner's, and are checked again when it is saved.
    needs = owner_rules and outside_department(_department(session), r["department"])
    day, s, e = parse_date(d), parse_time(start), parse_time(end, end_of_day=True)
    err = booking_error(d, start, end, open_hour=rule.open_hour, close_hour=rule.close_hour)
    held, suggest, parts, good = [], None, [], not err
    if err:
        parts.append(err)
    else:
        day = day.isoformat()
        length = _mins_of(e, end=True) - _mins_of(s)
        over = length > rule.max_hours * 60
        good = not over
        parts.append(f"{_length_text(length)} · " + (f"over the {rule.max_hours:g}-hour limit" if over
                                                       else f"within the {rule.max_hours:g}-hour limit"))
        why = blocked_resources(day, s, e).get(r["resource_id"])
        if why:
            good = False
            parts.append(f"out of use then: {why}")
        elif has_clash(r["resource_id"], day, s, e, exclude_id=exclude_id):
            good = False
            clash = [f'{x["start_time"]}–{x["end_time"]}' for x in slots_for(r["resource_id"], day)
                     if x["start_time"] < e and x["end_time"] > s]
            parts.append("taken " + ", ".join(clash) if clash else "already booked then")
        else:
            parts.append("still free")
        held = [b for b in _my_overlaps(session, day, s, e) if b["booking_id"] != exclude_id] if owner_rules else []
        if held and good:
            suggest = _clear_slot(session, r, rule, day, s, e, held, exclude_id)
    move = (A(f"Book {suggest[0]}–{suggest[1]} instead" + ("" if needs else ", no approval needed"),
              href=f'/bookings/new?resource_id={r["resource_id"]}&d={day}&at={suggest[0]}&until={suggest[1]}',
              cls="btn btn-primary btn-sm", data_start=suggest[0], data_end=suggest[1], style="margin-top:8px")
            if suggest else None)
    notice = OverlapNotice([_describe(b) for b in held])
    if move:
        notice.children = (*notice.children, Div(move))
    after = (f'{r["resource_name"]}, {_pretty_date(day, "%a %d %b")} {start}–{end}'
             if before and not err else None)
    return Div(
        Div(Span(cls="dot"), " · ".join(parts), cls="slot-status " + ("ok" if good else "bad"), role="status"),
        Div(Span(before, cls="was"), " → ", Strong(after), cls="before-after") if after and after != before else None,
        notice,
        Div(Strong("This will need admin approval"),
            Span(f' {r["resource_name"]} belongs to {r["department"]}. Say in Purpose why you need it; '
                 "an admin or senior staff from that department will approve or decline the request."),
            cls="alert warn overlap") if needs and not held else None,
        id="slot-check", data_request="1" if (held or needs) else "", cls="slot-check")


@rt("/bookings/check")
def get(session, resource_id: str = "", booking_date: str = "", start_time: str = "", end_time: str = "",
        exclude: str = ""):
    rid, skip = parse_int(resource_id), parse_int(exclude)
    if skip:
        # Editing: the check ignores the booking being moved, and describes the change.
        b, err = _editable(session, skip)
        r = get_resource(rid) if rid and not err else None
        if not r:
            return HTMLResponse("", status_code=404)
        return HTMLResponse(to_xml(_slot_check(session, r, booking_date, start_time, end_time, exclude_id=skip,
                                               before=_booking_line(b),
                                               owner_rules=b["user_id"] == current_user(session)["user_id"])))
    r = get_resource(rid) if rid and not is_admin(session) else None
    if not r:
        return HTMLResponse("", status_code=404)
    return HTMLResponse(to_xml(_slot_check(session, r, booking_date, start_time, end_time)))


def _purpose_field(value="", required=False):
    """What the booking is for. A request needs one, so an admin can decide it."""
    return Div(Label("Purpose", _for="purpose"),
               Textarea(value, name="purpose", id="purpose", rows=3, required=required,
                        placeholder="Group revision for the stats exam"),
               Div("Needed for a request, so an admin can approve it.", cls="help"),
               cls="field full")


def _booking_line(b):
    return f'{b["resource_name"]}, {_pretty_date(b["booking_date"], "%a %d %b")} {b["start_time"]}–{b["end_time"]}'


@rt("/bookings/new")
def get(session, msg: str = "", kind: str = "error", resource_id: str = "", d: str = "", at: str = "",
        until: str = "", taken: str = "", people: str = ""):
    """The short confirm step: the room is already chosen (from Book a room,
    a room's info panel or the week calendar). Without a room, go and pick one."""
    if is_admin(session):
        return go("/blocks/new" + (f"?resource_id={resource_id}" if parse_int(resource_id) else ""),
                  ADMINS_DO_NOT_BOOK, "info")
    user = current_user(session)
    rid = parse_int(resource_id)
    r = get_resource(rid) if rid else None
    today, start, end = _slot_from(d, at, until=until) or _default_slot()
    search = f"/book?view=list&d={today}&start={start}&end={end}" + (f"&people={parse_int(people)}"
                                                                      if parse_int(people) else "")
    if not r:
        if rid:
            return go(search, "That room could not be found. Choose another.", "error")
        return RedirectResponse(search, status_code=303)
    rule = rule_for(r["resource_type"])
    if not r["is_active"] or (rule.staff_only and user["role"] == "student"):
        why = "is out of use" if not r["is_active"] else "can only be booked by staff"
        return go(search, f'{r["resource_name"]} {why}. Choose another room.', "error")
    needs = outside_department(_department(session), r["department"])
    staff = is_staff(session)
    code = r["room_code"] if r["room_code"] and r["room_code"] not in r["resource_name"] else ""
    where = " · ".join(x for x in (r["building"], r.get("floor"), code) if x)
    room = Div(
        Span(r["icon"], cls="ri-icon", aria_hidden="true"),
        Div(Div(r["resource_name"], cls="bc-name"), Div(where, cls="bl-meta"),
            Div(f'{r["resource_type"]} · {r["capacity"]} {"person" if r["capacity"] == 1 else "people"} · {rule.summary}',
                cls="bl-meta"),
),
        Div(_info_button(r, label="Info"), A("Change room", href=search, cls="btn btn-ghost btn-sm"),
            cls="row-actions", style="margin-left:auto"),
        cls="book-room")
    check = _slot_check(session, r, today, start, end)
    request = bool(check.attrs.get("data-request"))
    form = Form(
        Hidden(name="resource_id", value=str(r["resource_id"])),
        Div(
            Field("booking_date", value=today, type="date", min=date.today().isoformat(), label="Date"),
            Field("start_time", value=start, type="time", step=1800, data_future_on="booking_date", label="From"),
            Field("end_time", value=end, type="time", step=1800, data_after="start_time", label="Until"),
            _class_size_field(str(parse_int(people, default=""))) if staff else None,
            check,
            _purpose_field(required=request),
            cls="form-grid",
        ),
        Button("Request booking" if request else "Confirm booking", cls="btn btn-primary",
               id="submit-booking", style="margin-top:18px"),
        A("Cancel", href="/", cls="btn btn-ghost", style="margin-top:18px;margin-left:8px"),
        method="post", action="/bookings/new",
    )
    blocks = [Alert(msg, kind)] if msg else []
    if taken and d and at and until:
        blocks.append(Div(Span("That slot is taken. Want it if it frees up?"),
                          A("Join the waitlist", cls="btn btn-primary btn-sm",
                            href=f"/waitlist/join?rid={rid}&d={d}&start={at}&end={until}&back=/waitlist"),
                          cls="alert info", style="display:flex;justify-content:space-between;align-items:center;gap:12px"))
    name = f'{user["first_name"]} {user["last_name"]}'.strip()
    blocks.append(Card("Room and time", room, form, hint=f"Booking as {name}"))
    return Page("Request this room" if request else "Confirm your booking", *blocks, active="/book", user=user,
                subtitle=("An admin approves or declines it; you will see the answer in My bookings." if request
                          else "Check the time, then confirm. You can change or cancel it later."))


@rt("/bookings/taken")
def get(session, booking_date: str = "", start_time: str = "", end_time: str = "", exclude: str = ""):
    """What the booking form needs to know about a slot: which resources
    are already booked, and what the person asking already holds then.
    The form asks this whenever the date or times change. exclude is the
    booking being edited, which must not count against itself."""
    skip = parse_int(exclude)
    mine = [_describe(b) for b in _my_overlaps(session, booking_date, start_time, end_time)
            if b["booking_id"] != skip]
    return JSONResponse({
        "booked": sorted(_booked_for(booking_date, start_time, end_time, exclude_id=skip)),
        # Blocked by an admin (maintenance, an exam...): shown as "Unavailable", with the reason.
        "blocked": {str(rid): why for rid, why in _blocked_for(booking_date, start_time, end_time).items()},
        "mine": mine,
    })


@rt("/bookings/new")
def post(session, resource_id: str = "", booking_date: str = "", start_time: str = "",
         end_time: str = "", purpose: str = "", attendees: str = ""):
    if is_admin(session):
        return go("/blocks/new", ADMINS_DO_NOT_BOOK, "info")
    user = current_user(session)
    start_time, end_time = start_time.strip(), end_time.strip()
    rid = parse_int(resource_id)
    resource = get_resource(rid) if rid else None

    if not resource or not resource["is_active"]:
        err = "That resource is not available to book."
    else:
        # Each kind of resource has its own opening hours, longest booking
        # and bookings-per-day limit (validation.TYPE_RULES).
        rule = rule_for(resource["resource_type"])
        err = booking_error(booking_date, start_time, end_time, purpose,
                            open_hour=rule.open_hour, close_hour=rule.close_hour)
        if not err:
            err = limit_error(resource["resource_type"], start_time, end_time,
                              count_mine_on(user["user_id"], rid, booking_date.strip()))
        if not err:
            # Lecture halls and classrooms: staff only, weeks ahead, and the class must fit.
            err = teaching_error(resource["resource_type"], user["role"], booking_date, attendees,
                                 resource.get("capacity"))
    taken = False
    if not err and has_clash(rid, booking_date, start_time, end_time):
        err = "That resource is already booked for this time slot."
        taken = True

    # Two things turn a booking into a request that an admin must approve:
    # already holding another resource at that time (one at a time), or
    # booking a resource that belongs to another department.
    held = [] if err else _my_overlaps(session, booking_date, start_time, end_time)
    other_dept = not err and outside_department(_department(session), resource["department"])
    if held and any(b["resource_id"] == rid for b in held):
        err = "You have already booked or requested this resource for that time."
    elif (held or other_dept) and not purpose.strip():
        err = (("You already have " + _describe(held[0]) + " at that time. To request a second "
                "resource, say in Purpose why you need both.") if held else
               (f'{resource["resource_name"]} belongs to {resource["department"]}. To book outside your own '
                "department, say in Purpose why you need it, and an admin will review the request."))
    elif (held or other_dept) and count_pending(user["user_id"]) >= MAX_PENDING_REQUESTS:
        err = (f"You already have {MAX_PENDING_REQUESTS} requests awaiting approval. "
               "Wait for a decision, or withdraw one, before asking for more.")

    request = bool(held or other_dept)
    size = parse_int(attendees)
    if not err and not create_booking(rid, user["user_id"], booking_date.strip(), start_time, end_time,
                                      purpose.strip(), status="pending" if request else "confirmed",
                                      **({"attendees": size} if size else {})):
        # The database's own no-overlap rule caught a booking made a moment earlier.
        err = "That resource has just been booked for this time slot."

    if err:
        if taken:   # offer the waitlist instead of a dead end
            return go(f"/bookings/new?resource_id={rid}&d={booking_date.strip()}&at={start_time}&until={end_time}"
                      f"&taken=1&people={attendees}", err + " You can join the waitlist and be offered it if it frees up.",
                      "error")
        keep = f"&d={booking_date.strip()}&at={start_time}&until={end_time}"
        return go(f"/bookings/new?resource_id={rid}{keep}&people={attendees}" if rid else "/book", err, "error")
    made = {"resource_name": resource["resource_name"], "booking_date": booking_date.strip(),
            "start_time": start_time, "end_time": end_time}
    log_activity(user["user_id"], "request.created" if request else "booking.created",
                 _what(made) + (" · second resource at the same time" if held else
                                f' · room belongs to another department ({resource["department"]})' if other_dept else ""),
                 resource_id=rid)
    if held:
        return go("/bookings", "Request sent. Because you already have " + _describe(held[0]) +
                  ", an admin needs to approve this one. It is not reserved until they do.", "info")
    if other_dept:
        return go("/bookings", f'Request sent. {resource["resource_name"]} belongs to {resource["department"]}, '
                  "so an admin or a member of its staff needs to approve it. It is not reserved until they do.", "info")
    return go("/bookings", "Booking confirmed.")


# ---------------- Changing a booking ----------------
# The owner (or an admin) can move a booking to another time or resource
# instead of cancelling and booking again. The same rules apply as for a
# new booking, checked for the person the booking belongs to; the booking
# being changed never counts against itself. If the change now needs an
# admin's approval (another department, or a second resource at the same
# time), it becomes a request again.
def _edit_problem(b, resource, booking_date, start_time, end_time, purpose, attendees=""):
    """(error message or None, status the booking should have afterwards)."""
    bid, owner = b["booking_id"], b["user_id"]
    if not resource or not resource["is_active"]:
        return "That resource is not available to book.", None
    rule = rule_for(resource["resource_type"])
    err = booking_error(booking_date, start_time, end_time, purpose,
                        open_hour=rule.open_hour, close_hour=rule.close_hour)
    if not err:
        err = limit_error(resource["resource_type"], start_time, end_time,
                          count_mine_on(owner, resource["resource_id"], booking_date, exclude_id=bid))
    if not err:
        err = teaching_error(resource["resource_type"], b.get("user_role") or "student", booking_date, attendees,
                             resource.get("capacity"))
    if not err and has_clash(resource["resource_id"], booking_date, start_time, end_time, exclude_id=bid):
        err = "That resource is already booked for this time slot."
    if err:
        return err, None
    held = [o for o in my_overlaps(owner, booking_date, start_time, end_time) if o["booking_id"] != bid]
    other_dept = outside_department(b.get("user_department"), resource["department"])
    if any(o["resource_id"] == resource["resource_id"] for o in held):
        return "That person already has this resource booked or requested for that time.", None
    if (held or other_dept) and not purpose.strip():
        why = "a second resource at the same time" if held else f'{resource["department"]} owns it'
        return f"This change needs an admin's approval ({why}). Say why in Purpose.", None
    if (held or other_dept) and b["status"] != "pending" and count_pending(owner) >= MAX_PENDING_REQUESTS:
        return f"There are already {MAX_PENDING_REQUESTS} requests awaiting approval for this person.", None
    return None, "pending" if (held or other_dept) else "confirmed"


def _editable(session, bid):
    """The booking someone wants to change, if they may change it."""
    b = get_booking(bid)
    if not b:
        return None, "Booking not found."
    if not _can_edit(b, current_user(session), is_admin(session)):
        return None, "This booking cannot be changed: it is not yours, has started, or is no longer active."
    return b, None


@rt("/bookings/{bid}/edit")
def get(bid: int, session, msg: str = "", kind: str = "error", back: str = "/bookings"):
    back = _back(back)
    b, err = _editable(session, bid)
    if err:
        return go(back, err, "error")
    user = current_user(session)
    mine = b["user_id"] == user["user_id"]
    resources = _bookable(list_resources(active_only=True), b.get("user_role") or "student")
    current = next((r for r in resources if r["resource_id"] == b["resource_id"]), None) or get_resource(b["resource_id"])
    if current and current not in resources:
        resources.append(current)
    by_building = {}
    for r in sorted(resources, key=lambda r: r["resource_name"]):
        by_building.setdefault(r["building"] or "Other", []).append(r)
    room = Div(Label("Room", _for="resource_id"),
               Select(*[Optgroup(*[Option(f'{r["resource_name"]} · {r["capacity"]} '
                                          f'{"person" if r["capacity"] == 1 else "people"}',
                                          value=str(r["resource_id"]), selected=r["resource_id"] == b["resource_id"])
                                   for r in rs], label=bld) for bld, rs in sorted(by_building.items())],
                      name="resource_id", id="resource_id"),
               Div("Pick another room to move the booking; the check below updates.", cls="help"),
               cls="field", style="grid-column:1/-1")
    check = _slot_check(session, current, b["booking_date"], b["start_time"], b["end_time"], exclude_id=bid,
                        before=_booking_line(b), owner_rules=mine)
    form = Form(
        Div(
            room,
            Field("booking_date", value=b["booking_date"], type="date", min=date.today().isoformat(), label="Date"),
            Field("start_time", value=b["start_time"], type="time", step=1800, data_future_on="booking_date",
                  label="From"),
            Field("end_time", value=b["end_time"], type="time", step=1800, data_after="start_time", label="Until"),
            check,
            _class_size_field(str(b.get("attendees") or "")) if b.get("user_role") in ("staff", "admin") else None,
            _purpose_field(b["purpose"] or ""),
            cls="form-grid",
        ),
        Hidden(name="back", value=back),
        Button("Save changes", cls="btn btn-primary", id="submit-booking", style="margin-top:18px"),
        A("Back", href=back, cls="btn btn-ghost", style="margin-top:18px;margin-left:8px"),
        method="post", action=f"/bookings/{bid}/edit", data_exclude=str(bid),
    )
    pending = b["status"] == "pending"
    cancel = Card("Cancel this booking" if not pending else "Withdraw this request",
                  P("It is removed straight away and the room is offered to anyone waiting." if not pending else
                    "The request is withdrawn and no admin will need to decide it.", cls="muted"),
                  Form(Button("Cancel booking" if not pending else "Withdraw request", cls="btn btn-danger btn-sm"),
                       method="post", action=f'/bookings/{bid}/status?to=cancelled&back={quote_plus(back)}',
                       style="margin-top:12px",
                       **(_ask("Cancel this booking?", f"{_booking_line(b)}. This cannot be undone.", "Cancel booking",
                               no="Keep booking")
                          if not pending else _ask("Withdraw this request?", f"{_booking_line(b)}. No admin will "
                                                   "need to decide it.", "Withdraw request", no="Keep request"))))
    who = "your booking" if mine else f"{b['user_name']}'s booking"
    return Page(f'Change {b["resource_name"]}', *([Alert(msg, kind)] if msg else []),
                Card(f'Now: {_booking_line(b)}', form, hint=f"Changing {who}"),
                cancel if not b.get("checked_in") else None,
                subtitle="Move it to another time or room. The same rules apply as for a new booking.",
                active="/bookings", user=user)


@rt("/bookings/{bid}/edit")
def post(bid: int, session, resource_id: str = "", booking_date: str = "", start_time: str = "",
         end_time: str = "", purpose: str = "", back: str = "/bookings", attendees: str = ""):
    back = _back(back)
    b, err = _editable(session, bid)
    if err:
        return go(back, err, "error")
    start_time, end_time, booking_date = start_time.strip(), end_time.strip(), booking_date.strip()
    rid = parse_int(resource_id)
    resource = get_resource(rid) if rid else None
    err, status = _edit_problem(b, resource, booking_date, start_time, end_time, purpose, attendees)
    size = parse_int(attendees)
    if not err and not update_booking(bid, rid, booking_date, start_time, end_time, purpose.strip(), status,
                                      **({"attendees": size} if size else {})):
        err = "That slot has just been taken by someone else."
    if err:
        return go(f"/bookings/{bid}/edit?back={quote_plus(back)}", err, "error")
    me = current_user(session)["user_id"]
    before = f'{b["resource_name"]} {_pretty_date(b["booking_date"], "%a %d %b")} {b["start_time"]}–{b["end_time"]}'
    after = f'{resource["resource_name"]} {_pretty_date(booking_date, "%a %d %b")} {start_time}–{end_time}'
    if b["status"] == "confirmed":
        _freed(b["resource_id"], b["booking_date"])      # the old slot may be wanted by someone waiting
    log_activity(me, "booking.changed",
                 f"{before} → {after}" + ("" if b["user_id"] == me else f' (for {b["user_name"]})'),
                 booking_id=bid, resource_id=rid)
    if status == "pending":
        return go(back, f"Changed to {after}. This now needs an admin's approval, so it is a request "
                        "until they decide.", "info")
    return go(back, f"Booking changed: {after}.")


def _attendance_target(session, bid):
    """The booking someone is trying to check in or out of, if they may: it
    must be their own, unless they are an admin (who can do it at a front desk)."""
    booking = get_booking(bid)
    if not booking:
        return None, "Booking not found."
    if booking["user_id"] != current_user(session)["user_id"] and not is_admin(session):
        return None, "You can only check in and out of your own bookings."
    return booking, None


_checkin_failures = {}     # booking id -> times of recent wrong codes (on the server, not in a cookie)


def _tries(session, bid, now=None):
    """Wrong check-in codes entered for this booking recently. Kept on the
    server per booking, so clearing cookies cannot reset the count."""
    now = now or time.time()
    with _signin_lock:
        recent = [t for t in _checkin_failures.get(int(bid), []) if now - t < CHECKIN_LOCKOUT]
        _checkin_failures[int(bid)] = recent
        return recent


def _note_wrong_try(session, bid, now=None):
    with _signin_lock:
        _checkin_failures.setdefault(int(bid), []).append(now or time.time())


@rt("/bookings/{bid}/checkin")
def get(bid: int, session, back: str = "/bookings", msg: str = "", kind: str = "error"):
    """Ask for the 4-digit code shown on the screen by the resource."""
    back = _back(back)
    booking, err = _attendance_target(session, bid)
    err = err or _check_in_problem(booking)
    if err:
        # Too early is a note, not a mistake: say it in blue, not red.
        return go(back, err, "info" if err.startswith("Check-in opens") else "error")
    if is_admin(session):
        msg = msg or "As an admin at the desk you can check someone in without the room code."
        kind = "info"
    form = Form(
        Label("Room code", _for="code", cls="code-label"),
        Div(Input(name="code", id="code", inputmode="numeric", pattern="[0-9]{4}", maxlength="4",
                  autocomplete="one-time-code", autofocus=True, required=not is_admin(session),
                  cls="code-input", aria_describedby="code-help", data_autosubmit="1"),
            I(), I(), I(), I(), cls="code-wrap"),
        Div("Type the 4 digits: it checks you in as soon as the last one is in.", id="code-help", cls="help"),
        Hidden(name="back", value=back),
        Div(Button("Check in", cls="btn btn-primary"),
            A("Back", href=back, cls="btn btn-ghost"), cls="row-actions", style="margin-top:16px;gap:8px"),
        method="post", action=f"/bookings/{bid}/checkin", id="checkin-form",
    )
    late = minutes_between("00:00", booking["start_time"]) + NO_SHOW_AFTER
    deadline = f"{min(late, 1439) // 60:02d}:{min(late, 1439) % 60:02d}"
    enter = Card(f'{booking["resource_name"]} · {booking["start_time"]}–{booking["end_time"]}',
                 P("Enter the 4-digit code on the screen by ",
                   Strong(booking["resource_name"] if f'{booking["building"]} {booking["room_code"]}'.strip()
                          == booking["resource_name"]
                          else f'{booking["resource_name"]} ({booking["building"]} {booking["room_code"]})'),
                   ". It changes every 20 seconds, so it shows you are really there.", cls="muted",
                   style="margin-bottom:8px"),
                 P(Strong(f"Check in by {deadline}"), f", or the room is released as a no-show.",
                   cls="checkin-deadline") if not booking.get("checked_in") else None,
                 form)
    if DEMO_ROOM_SCREEN and not is_admin(session):
        code = checkin_codes.room_code(CHECKIN_SECRET, booking["resource_id"])
        left = checkin_codes.seconds_left()
        screen = Div(
            Div("Demo · the screen by the room", cls="ds-tag"),
            Div(booking["resource_name"], cls="ds-room"),
            Div(f'{booking["building"]} {booking["room_code"]}', cls="ds-where"),
            Div(*[Span(ch) for ch in code], cls="ds-code", id="demo-code"),
            Div(Div(cls="ds-bar", id="demo-bar", style=f"width:{left / checkin_codes.PERIOD * 100:.0f}%"), cls="ds-track"),
            Div(f"New code in {left}s", cls="ds-left", id="demo-left"),
            P("In real use this code is only shown on the screen next to the room.", cls="ds-note"),
            Script(ROOM_DISPLAY_JS.replace("'/resources/' + rid + '/code'", f"'/bookings/{bid}/screen'")
                   .replace("__RID__", str(booking["resource_id"]))
                   .replace("__PERIOD__", str(checkin_codes.PERIOD))
                   .replace("setInterval(function () { location.reload(); }, 10 * 60 * 1000);", "")
                   .replace("getElementById('code')", "getElementById('demo-code')")
                   .replace("getElementById('bar')", "getElementById('demo-bar')")
                   .replace("getElementById('left')", "getElementById('demo-left')")),
            cls="demo-screen")
        enter = Div(enter, screen, cls="checkin-split")
    return Page(
        "Check in", *([Alert(msg, kind)] if msg else []),
        enter,
        subtitle="Prove you have arrived, so the space is not released or counted as a no-show.",
        active="/bookings", user=current_user(session),
    )


@rt("/bookings/{bid}/screen")
def get(bid: int, session):
    """Demo mode only: the code on this booking's room screen, for the copy
    shown beside the check-in box. Only for the booking's owner, and only
    while check-in is open."""
    booking, err = _attendance_target(session, bid)
    if not DEMO_ROOM_SCREEN or err or _check_in_problem(booking):
        return JSONResponse({"error": "Not available"}, status_code=404)
    return JSONResponse({"code": checkin_codes.room_code(CHECKIN_SECRET, booking["resource_id"]),
                         "left": checkin_codes.seconds_left(), "period": checkin_codes.PERIOD})


@rt("/bookings/{bid}/checkin")
def post(bid: int, session, back: str = "/bookings", code: str = ""):
    back = _back(back)
    booking, err = _attendance_target(session, bid)
    err = err or _check_in_problem(booking)
    if err:
        return go(back, err, "error")
    me = current_user(session)["user_id"]
    if not is_admin(session):
        # The person must type the code showing on the screen in the room.
        retry = f"/bookings/{bid}/checkin?back={quote_plus(back)}"
        if len(_tries(session, bid)) >= CHECKIN_TRIES:
            log_activity(me, "booking.checkin_paused", f"{_what(booking, me)} · too many wrong codes", booking_id=bid)
            return go(retry, "Too many wrong codes. Wait five minutes, or ask a member of staff to check you in.",
                      "error")
        if not checkin_codes.code_ok(CHECKIN_SECRET, booking["resource_id"], code):
            _note_wrong_try(session, bid)
            log_activity(me, "booking.checkin_failed", f"{_what(booking, me)} · wrong room code", booking_id=bid)
            left = CHECKIN_TRIES - len(_tries(session, bid))
            return go(retry, "That code is not right. Check the screen by the room and try again"
                      + (f" ({left} tries left)." if left else "."), "error")
    now = datetime.now().strftime("%H:%M")
    # Early to a free room: the booking now starts from their arrival, so
    # the room shows as in use and nobody else can book those minutes.
    new_start = early_start(booking)
    if not check_in(bid, now, new_start):
        return go(back, "This booking could not be checked into: the room may have just been booked. "
                        "Refresh and try again.", "error")
    log_activity(me, "booking.checked_in", f"{_what(booking, me)} · at {now}" +
                 (f' · early, booking now starts {new_start}' if new_start else "") +
                 (" · by an admin at the desk" if is_admin(session) else " · room code confirmed"), booking_id=bid)
    if new_start:
        return go(back, f'Checked in early to {booking["resource_name"]} at {now}. The room was free, so your '
                        f'booking now starts at {new_start} instead of {booking["start_time"]}.')
    return go(back, f'Checked in to {booking["resource_name"]} at {now}. '
                    "Remember to check out when you leave, so it can be used by someone else.")


@rt("/bookings/{bid}/checkout")
def post(bid: int, session, back: str = "/bookings"):
    back = _back(back)
    booking, err = _attendance_target(session, bid)
    err = err or check_out_error(booking)
    if err:
        return go(back, err, "error")
    now = datetime.now().strftime("%H:%M")
    new_end = early_finish(booking)
    if not check_out(bid, now, new_end):
        return go(back, "This booking could not be checked out of. Refresh and try again.", "error")
    me = current_user(session)["user_id"]
    log_activity(me, "booking.checked_out", f"{_what(booking, me)} · at {now}" +
                 (" · left early" if new_end else ""), booking_id=bid)
    if new_end:
        _freed(booking["resource_id"], booking["booking_date"])
    if new_end:
        freed = _length(minutes_between(new_end, booking["end_time"]))
        return go(back, f'Checked out of {booking["resource_name"]} at {now}. Thank you: the remaining '
                        f"{freed} is now free for someone else to book.")
    return go(back, f'Checked out of {booking["resource_name"]} at {now}.')


def _what(b, me=None):
    """'Study Room A · Thu 03 Dec 09:00–11:00 (for Alex Chen)' for the activity log."""
    who = "" if me and b.get("user_id") == me else f' (for {b["user_name"]})' if b.get("user_name") else ""
    return (f'{b["resource_name"]} · {_pretty_date(b["booking_date"], "%a %d %b")} '
            f'{b["start_time"]}–{b["end_time"]}{who}')


def _back(path):
    """Where to return after an action: Availability (any day, week or
    filter), the dashboard, Requests or the bookings list. Anything else
    goes to bookings, so a link can never send someone off the site."""
    if isinstance(path, str) and (path in ("/", "/bookings", "/requests", "/blocks", "/waitlist", "/resources",
                                           "/reports", "/activity")
                                  or path.startswith(("/book?", "/availability", "/calendar", "/requests?",
                                                      "/resources?", "/reports/", "/reports?", "/bookings?"))) \
            and not path.startswith("//"):
        return path
    return "/bookings"


@rt("/bookings/{bid}/status")
def post(bid: int, session, to: str = "cancelled", back: str = "/bookings", note: str = "", pick: str = ""):
    user = current_user(session)
    back = _back(back)
    booking = get_booking(bid)
    if not booking:
        return go(back, "Booking not found.", "error")
    if to not in STATUSES or to in ("pending", "blocked"):
        return go(back, "That is not a valid booking status.", "error")
    was_request = booking["status"] == "pending"
    if booking["status"] == "blocked":
        # A block is an admin's, and the only thing to do with one is remove it.
        if not is_admin(session) or to != "cancelled":
            return go(back, "Only an admin can remove a block.", "error")
        set_booking_status(bid, "cancelled")
        _freed(booking["resource_id"], booking["booking_date"])
        log_activity(user["user_id"], "block.removed", f'{_what({**booking, "user_name": ""})} · {booking.get("purpose") or "out of use"}',
                     booking_id=bid)
        return go(back, f'Block removed. {booking["resource_name"]} can be booked again '
                  f'{booking["start_time"]}–{booking["end_time"]} on {_pretty_date(booking["booking_date"])}.')
    deciding = was_request and to in ("confirmed", "declined") and can_decide(session, booking)
    if not is_admin(session) and not deciding:
        # Students and staff may only cancel their own upcoming bookings, or withdraw their own requests.
        # (Staff may also approve or decline requests for their own department's rooms, below.)
        if (booking["user_id"] != user["user_id"] or to != "cancelled"
                or booking["status"] not in ("confirmed", "pending")):
            return go(back, "You can only cancel your own upcoming bookings.", "error")
        set_booking_status(bid, to)
        log_activity(user["user_id"], "request.withdrawn" if was_request else "booking.cancelled",
                     _what(booking, user["user_id"]), booking_id=bid)
        if not was_request:
            _freed(booking["resource_id"], booking["booking_date"])
        return go(back, "Request withdrawn." if was_request else "Booking cancelled.")

    # Admins, and staff deciding a request for their department's room.
    # Approving and declining only make sense for a request.
    if to in ("confirmed", "declined") and not was_request:
        return go(back, "Only a request awaiting approval can be approved or declined.", "error")
    if was_request and to not in ("confirmed", "declined", "cancelled"):
        return go(back, "Approve or decline this request first.", "error")
    if to == "confirmed":
        if not approve_booking(bid):
            return go(back, f'{booking["resource_name"]} has since been booked by someone else '
                      "for that time, so this request cannot be approved. Decline it instead.", "error")
        log_activity(user["user_id"], "request.approved", _what(booking), booking_id=bid)
        return go(back, f'Request approved. {booking["user_name"].strip()} now has '
                  f'{booking["resource_name"]} {booking["start_time"]}–{booking["end_time"]}.')
    reason = (note.strip() or pick.strip())[:200] if to == "declined" else ""
    set_booking_status(bid, to, note=reason if to == "declined" else None)
    log_activity(user["user_id"], {"declined": "request.declined", "cancelled": "booking.cancelled",
                                   "completed": "booking.completed", "no_show": "booking.no_show"}.get(to, "booking." + to),
                 _what(booking, user["user_id"]) + ((" · by an admin" if is_admin(session) else " · by senior staff")
                    if booking["user_id"] != user["user_id"] else "")
                 + (f" · {reason}" if reason else ""), booking_id=bid)
    if to in ("cancelled", "completed", "no_show") and not was_request:
        _freed(booking["resource_id"], booking["booking_date"])
    if to == "declined":
        return go(back, "Request declined.")
    return go(back, f"Booking marked {STATUS_LABELS[to].lower()}.")


# ---------------- Room display (the screen by each resource) ----------------
# Open this on a tablet or screen next to the room. It shows the room's
# current check-in code, which changes every 20 seconds. Only staff and
# admins can open it, so nobody can read a room's code from elsewhere.
def _display_guard(session):
    if not is_staff(session):
        return go("/", "Only staff and admins can open a room display.", "error")
    return None


@rt("/resources/{rid}/code")
def get(rid: int, session):
    """The current code and seconds left, for the display to refresh itself."""
    guard = _display_guard(session)
    if guard:
        return guard
    now_text, next_text = _display_status(rid)
    return JSONResponse({"code": checkin_codes.room_code(CHECKIN_SECRET, rid),
                         "left": checkin_codes.seconds_left(), "period": checkin_codes.PERIOD,
                         "now": now_text, "next": next_text})


def _display_status(rid, now=None):
    """What the screen by the room says about now and later today.
    Privacy: it is in a corridor, so it never shows who booked the room."""
    now = now or datetime.now()
    clock = now.strftime("%H:%M")
    slots = slots_for(rid, now.date().isoformat())
    end = lambda s: "24:00" if s["end_time"] == "00:00" else s["end_time"]
    current = next((s for s in slots if s["start_time"] <= clock < end(s)), None)
    later = [s for s in slots if s["start_time"] > clock]
    if current and current.get("blocked"):
        now_text = f'Out of use until {end(current)}: {current.get("purpose") or "unavailable"}'
    elif current:
        now_text = f"In use until {end(current)}"
    elif later:
        now_text = f'Free until {later[0]["start_time"]}. Book it in Campus Booking.'
    else:
        now_text = "Free for the rest of the day. Book it in Campus Booking."
    next_text = ", ".join(f'{s["start_time"]}–{end(s)}' for s in later[:3]) or "Nothing else today"
    return now_text, next_text


@rt("/resources/{rid}/display")
def get(rid: int, session):
    guard = _display_guard(session)
    if guard:
        return guard
    r = get_resource(rid)
    if not r:
        return go("/resources", "Resource not found.", "error")
    now_text, next_text = _display_status(rid)
    code = checkin_codes.room_code(CHECKIN_SECRET, rid)
    left = checkin_codes.seconds_left()
    return Html(
        Head(Meta(charset="utf-8"), Meta(name="viewport", content="width=device-width, initial-scale=1"),
             Title(f'{r["resource_name"]} · check-in code'),
             Link(rel="stylesheet", href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@500;700;800&display=swap"),
             Style(ROOM_DISPLAY_CSS)),
        Body(
            Div(Span(I(), I(), I(), cls="shapes"), Span("Campus Booking"), cls="top"),
            Div(Div(datetime.now().strftime("%H:%M"), id="clock", cls="clock-time"),
                Div(datetime.now().strftime("%A %d %B"), id="clock-date", cls="clock-date"), cls="clock"),
            Div(
                Div(r["resource_name"], cls="room"),
                Div(f'{r["building"]} {r["room_code"]}', cls="where")
                if f'{r["building"]} {r["room_code"]}'.strip() != r["resource_name"] else None,
                Div("Check-in code", cls="label"),
                Div(*[Span(ch) for ch in code], cls="code", id="code", aria_live="polite"),
                Div(Div(cls="bar", id="bar", style=f"width:{left / checkin_codes.PERIOD * 100:.0f}%"), cls="track"),
                Div(Span(f"New code in {left}s", id="left"), cls="left"),
                Div("Open your booking in Campus Booking, press Check in and type this code.", cls="how"),
                cls="panel"),
            Div(Div(Strong("Now: "), Span(now_text, id="now-text")),
                Div(Strong("Later today: "), Span(next_text, id="next-text")),
                cls="today", aria_live="polite"),
            Script(ROOM_DISPLAY_JS.replace("__RID__", str(rid)).replace("__PERIOD__", str(checkin_codes.PERIOD))),
        ),
        lang="en",
    )


ROOM_DISPLAY_CSS = """
*{box-sizing:border-box}body{margin:0;min-height:100vh;background:#161616;color:#f2ede3;
font-family:'Plus Jakarta Sans',system-ui,sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:28px;padding:24px}
.top{position:fixed;top:20px;left:24px;display:flex;align-items:center;gap:10px;font-weight:700;opacity:.8}
.shapes{display:inline-flex;gap:5px}.shapes i{display:block;width:14px;height:14px}
.shapes i:nth-child(1){border-radius:50%;background:#e63027}.shapes i:nth-child(2){border-radius:3px;background:#1f4bb8}
.shapes i:nth-child(3){background:#f6b800;clip-path:polygon(50% 0,100% 100%,0 100%)}
.panel{background:#f2ede3;color:#161616;border-radius:36px;padding:44px 56px;text-align:center;width:min(max(640px,60vw),100%)}
.room{font-size:40px;font-weight:800;letter-spacing:-1px}.where{color:#6b665c;font-size:18px;margin-top:2px}
.label{margin-top:28px;font-size:14px;font-weight:700;text-transform:uppercase;letter-spacing:3px;color:#6b665c}
.code{display:flex;justify-content:center;gap:14px;margin-top:12px}
.code span{width:clamp(110px,11vw,190px);height:clamp(140px,14vw,240px);display:grid;place-items:center;
font-size:clamp(96px,10vw,170px);font-weight:800;border-radius:22px;
background:#fbf8f2;box-shadow:inset 0 0 0 3px #161616;font-variant-numeric:tabular-nums}
.code span:nth-child(1){background:#fbd9d4}.code span:nth-child(2){background:#d6def3}
.code span:nth-child(3){background:#fdedb8}.code span:nth-child(4){background:#e4ded2}
.track{height:10px;background:#e4ded2;border-radius:99px;margin-top:26px;overflow:hidden}
.bar{height:100%;background:#e63027;border-radius:99px;transition:width 1s linear}
.left{margin-top:10px;font-weight:700;color:#6b665c}
.how{margin-top:18px;font-size:16px;color:#4c4840}
.clock{position:fixed;top:16px;right:24px;text-align:right}.clock-time{font-size:34px;font-weight:800;letter-spacing:-1px}
.clock-date{font-size:14px;opacity:.75}
.today{display:flex;gap:28px;flex-wrap:wrap;justify-content:center;font-size:16px;color:#c9c2b6}
.today strong{color:#f2ede3}
@media(max-width:560px){.code span{width:64px;height:88px;font-size:56px}.panel{padding:30px 20px}}
"""

ROOM_DISPLAY_JS = r"""
(function () {
  var rid = __RID__, period = __PERIOD__, left = null;
  var codeEl = document.getElementById('code'), bar = document.getElementById('bar'), leftEl = document.getElementById('left');
  function show(data) {
    codeEl.innerHTML = data.code.split('').map(function (c) { return '<span>' + c + '</span>'; }).join('');
    left = data.left;
    // Now / later today come with every new code, so the screen is never more than one code out of date.
    var n = document.getElementById('now-text'), x = document.getElementById('next-text');
    if (n && data.now) n.textContent = data.now;
    if (x && data.next) x.textContent = data.next;
    paint();
  }
  function tick() {
    var d = new Date(), c = document.getElementById('clock');
    if (c) c.textContent = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
    var cd = document.getElementById('clock-date');
    if (cd) cd.textContent = d.toLocaleDateString('en-GB', { weekday: 'long', day: '2-digit', month: 'long' });
  }
  tick(); setInterval(tick, 1000);
  function paint() {
    bar.style.width = (left / period * 100) + '%';
    leftEl.textContent = 'New code in ' + left + 's';
  }
  function load() {
    fetch('/resources/' + rid + '/code', { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (d) show(d); })
      .catch(function () {});
  }
  load();
  setInterval(function () {
    if (left === null) return;
    left -= 1;
    if (left <= 0) { load(); return; }
    paint();
  }, 1000);
  setInterval(function () { location.reload(); }, 60 * 60 * 1000);   // a fresh page every hour, just in case
})();
"""


# ---------------- Waitlist ----------------
# A queue for a slot that is already taken. When the slot frees up (someone
# cancels, checks out early, a block is removed or a booking is moved), the
# first person waiting is offered it for OFFER_MINUTES. If they do not
# claim it in time, the next person in the queue is offered it.
OFFER_MINUTES = 15


def _next_half_hour(now=None):
    now = now or datetime.now()
    m = -(-(now.hour * 60 + now.minute) // 30) * 30
    return f"{m // 60:02d}:{m % 60:02d}" if m < 24 * 60 else None


def _offer_freed(resource_id, booking_date):
    """Offer a freed slot to whoever is first in the queue for it."""
    for w in waiting_for(resource_id, booking_date):
        if has_clash(resource_id, booking_date, w["start_time"], w["end_time"]):
            continue                                   # still taken
        if offer_overlaps(resource_id, booking_date, w["start_time"], w["end_time"]):
            continue                                   # already offered to someone ahead of them
        if make_offer(w["wait_id"], OFFER_MINUTES):
            log_activity(w["user_id"], "waitlist.offered",
                         f'{_what({**w, "user_name": ""})} · {OFFER_MINUTES} minutes to claim')


def _refresh_waitlist():
    """Close offers nobody claimed in time, and pass those slots on."""
    for resource_id, day in expire_offers():
        _offer_freed(resource_id, day)


def _freed(resource_id, booking_date):
    """Call after anything that may free a slot."""
    try:
        _refresh_waitlist()
        _offer_freed(resource_id, booking_date)
    except Exception:                                  # the action itself has already happened
        logger.exception("Could not update the waitlist")


def _wait_problem(session, resource, booking_date, start_time, end_time):
    """Why this person cannot join the queue for this slot, or None."""
    user = current_user(session)
    if is_admin(session):
        return "Admins do not book, so they do not join waitlists."
    if not resource or not resource["is_active"]:
        return "That resource is not available to book."
    rule = rule_for(resource["resource_type"])
    err = booking_error(booking_date, start_time, end_time, "",
                        open_hour=rule.open_hour, close_hour=rule.close_hour)
    if err:
        return err
    err = limit_error(resource["resource_type"], start_time, end_time,
                      count_mine_on(user["user_id"], resource["resource_id"], booking_date))
    if err:
        return err
    if rule.staff_only and user["role"] == "student":
        return f'{resource["resource_type"]}s are for teaching and can only be booked by staff.'
    if not has_clash(resource["resource_id"], booking_date, start_time, end_time):
        return "That slot is free, so you can book it straight away."
    if outside_department(_department(session), resource["department"]):
        return (f'{resource["resource_name"]} belongs to {resource["department"]}, so it needs an admin\'s '
                "approval. Send a booking request for another time instead.")
    if my_overlaps(user["user_id"], booking_date, start_time, end_time):
        return "You already hold another booking at that time."
    if count_waits(user["user_id"]) >= MAX_WAITS:
        return f"You are already waiting for {MAX_WAITS} slots. Leave one before joining another."
    return None


@rt("/waitlist/join")
def get(session, rid: str = "", d: str = "", start: str = "", end: str = "", back: str = "/waitlist",
        msg: str = "", kind: str = "error"):
    back = _back(back)
    r = get_resource(parse_int(rid)) if parse_int(rid) else None
    err = _wait_problem(session, r, d, start, end)
    if err:
        if err.startswith("That slot is free") and r:
            return go(f'/bookings/new?resource_id={r["resource_id"]}&d={d}&at={start}&until={end}', err, "info")
        return go(back, err, "error")
    form = Form(
        Hidden(name="rid", value=str(r["resource_id"])), Hidden(name="d", value=d),
        Hidden(name="start", value=start), Hidden(name="end", value=end), Hidden(name="back", value=back),
        TextArea_("purpose"),
        Div(Button("Join the waitlist", cls="btn btn-primary"), A("Back", href=back, cls="btn btn-ghost"),
            A("Find a free room instead", href=f"/book?view=list&d={d}&start={start}&end={end}",
              cls="btn btn-ghost"),
            cls="row-actions", style="margin-top:16px;gap:8px"),
        method="post", action="/waitlist/join",
    )
    return Page("Join the waitlist", *([Alert(msg, kind)] if msg else []),
                Card(f'{r["resource_name"]} · {_pretty_date(d, "%A %d %B")}, {start}–{end}',
                     P("This slot is booked. If it frees up (a cancellation, an early check-out or a no-show), "
                       f"the first person waiting is offered it and has {OFFER_MINUTES} minutes to claim it.",
                       cls="muted", style="margin-bottom:12px"), form),
                subtitle="Queue for a slot that is taken. First come, first served.",
                active="/waitlist", user=current_user(session))


@rt("/waitlist/join")
def post(session, rid: str = "", d: str = "", start: str = "", end: str = "", purpose: str = "",
         back: str = "/waitlist"):
    back = _back(back)
    r = get_resource(parse_int(rid)) if parse_int(rid) else None
    start, end, d = start.strip(), end.strip(), d.strip()
    err = _wait_problem(session, r, d, start, end)
    if err:
        return go(back, err, "error")
    user = current_user(session)
    wid = join_waitlist(r["resource_id"], user["user_id"], d, start, end, purpose.strip()[:300])
    if not wid:
        return go("/waitlist", "You are already waiting for that slot.", "info")
    place = get_wait(wid)
    log_activity(user["user_id"], "waitlist.joined", f'{_what({**place, "user_name": ""})} · position {place["position"]}')
    ahead = max(place["position"] - 1, 0)
    return go("/waitlist", f'You are number {place["position"]} in the queue for {r["resource_name"]}, '
                           f'{_pretty_date(d, "%a %d %b")} {start}–{end}'
                           + (f" ({ahead} ahead of you)" if ahead else "") + ". If it frees up, the offer appears "
                           f"at the top of every page and you have {OFFER_MINUTES} minutes to claim it.")


@rt("/waitlist/{wid}/claim")
def post(wid: int, session, as_request: str = ""):
    _refresh_waitlist()
    user = current_user(session)
    w = get_wait(wid)
    if not w or w["user_id"] != user["user_id"]:
        return go("/waitlist", "That waitlist place was not found.", "error")
    if w["status"] != "offered":
        return go("/waitlist", "This offer has expired or was already used.", "error")
    start = w["start_time"]
    if w["booking_date"] == date.today().isoformat() and start <= datetime.now().strftime("%H:%M"):
        start = _next_half_hour()                     # the slot has begun: book what is left of it
        if not start or start >= w["end_time"]:
            set_wait_status(wid, "expired")
            return go("/waitlist", "That slot has now finished, so it cannot be claimed.", "error")
    # The same rules as a new booking: holding something else at that time
    # makes it a request; the daily limit for this kind of room still applies.
    held = my_overlaps(user["user_id"], w["booking_date"], start, w["end_time"])
    r = get_resource(w["resource_id"])
    err = limit_error(r["resource_type"], start, w["end_time"],
                      count_mine_on(user["user_id"], w["resource_id"], w["booking_date"])) if r else None
    if err:
        return go("/waitlist", err, "error")
    if held and as_request != "1":
        return go("/waitlist", f"You already have {_describe(held[0])} at that time. Choose Claim as a request, "
                               "or No thanks to pass it on.", "error")
    if held and count_pending(user["user_id"]) >= MAX_PENDING_REQUESTS:
        return go("/waitlist", f"You already have {MAX_PENDING_REQUESTS} requests waiting, so this cannot be a "
                               "request too. Pass it on with No thanks.", "error")
    purpose = w["purpose"] or "From the waitlist"
    if not create_booking(w["resource_id"], user["user_id"], w["booking_date"], start, w["end_time"],
                          purpose, status="pending" if held else "confirmed"):
        return go("/waitlist", "Someone else has just taken that slot.", "error")
    set_wait_status(wid, "claimed", only_if=("offered",))
    _offers_cache.pop(user["user_id"], None)
    log_activity(user["user_id"], "request.created" if held else "waitlist.claimed",
                 _what({**w, "start_time": start, "user_name": ""}) + (" · from the waitlist" if held else ""))
    if held:
        return go("/bookings", f'Request sent from the waitlist: {w["resource_name"]}, '
                               f'{_pretty_date(w["booking_date"], "%a %d %b")} {start}–{w["end_time"]}. '
                               "It holds the room only once an admin approves it.", "info")
    return go("/bookings", f'Booked from the waitlist: {w["resource_name"]}, '
                           f'{_pretty_date(w["booking_date"], "%a %d %b")} {start}–{w["end_time"]}.')


@rt("/waitlist/{wid}/leave")
def post(wid: int, session):
    user = current_user(session)
    w = get_wait(wid)
    if not w or w["user_id"] != user["user_id"]:
        return go("/waitlist", "That waitlist place was not found.", "error")
    was_offered = w["status"] == "offered"
    if not set_wait_status(wid, "left"):
        return go("/waitlist", "You are no longer in that queue.", "info")
    log_activity(user["user_id"], "waitlist.left", _what({**w, "user_name": ""}))
    if was_offered:
        _freed(w["resource_id"], w["booking_date"])  # pass it to the next person
    return go("/waitlist", "You have left the queue." + (" The slot has been offered to the next person."
                                                         if was_offered else ""))


# ---------------- No-shows ----------------
# A booking nobody checks into within NO_SHOW_AFTER minutes of its start is
# released automatically: it becomes a no-show and the rest of the slot is
# offered to the waitlist. This runs every minute in the background and,
# at most every 30 seconds, when someone opens a page.
_last_sweep = [0.0]


def _note_released(row, actor_id=None, by_admin=False):
    """Log a released booking and offer what is left of its slot."""
    freed = row["end_time"] != row["booked_until"]
    log_activity(actor_id, "booking.no_show",
                 f'{row["resource_name"]} · {_pretty_date(row["booking_date"], "%a %d %b")} '
                 f'{row["start_time"]}–{row["booked_until"]} · '
                 + ("marked by an admin" if by_admin else f"nobody checked in within {NO_SHOW_AFTER} minutes")
                 + (f' · freed from {row["end_time"]}' if freed else ""),
                 booking_id=row["booking_id"], resource_id=row["resource_id"])
    if freed:
        _freed(row["resource_id"], row["booking_date"])


_last_purge = [0.0]


def _sweep_no_shows(force=False):
    if not force and time.time() - _last_sweep[0] < 30:
        return
    _last_sweep[0] = time.time()
    try:
        for row in release_no_shows():
            _note_released(row)
    except Exception:
        logger.exception("Could not release no-shows")
    try:
        # Offers nobody claimed in time go to the next person, even if nobody opens the Waitlist page.
        _refresh_waitlist()
    except Exception:
        logger.exception("Could not move the waitlist on")
    try:
        # Keep the activity log only as long as it is needed (privacy): checked once an hour.
        if time.time() - _last_purge[0] > 3600:
            _last_purge[0] = time.time()
            purge_old_activity()
    except Exception:
        logger.exception("Could not tidy the activity log")
    try:
        # A request nobody decided before its slot began is closed, not left waiting forever.
        for row in expire_requests():
            log_activity(None, "request.expired", f'{_what(row)} · {EXPIRED_NOTE}', booking_id=row["booking_id"])
    except Exception:
        logger.exception("Could not expire requests")


@rt("/bookings/{bid}/noshow")
def post(bid: int, session, back: str = "/bookings"):
    """An admin marks a booking as a no-show by hand."""
    back = _back(back)
    guard = admin_only(session, back)
    if guard:
        return guard
    row = mark_no_show(bid)
    if not row:
        return go(back, "Only a booking that has started and has not been checked into can be marked a no-show.",
                  "error")
    _note_released(row, current_user(session)["user_id"], by_admin=True)
    freed = row["end_time"] != row["booked_until"]
    return go(back, f'{row["resource_name"]} marked as a no-show.' +
              (f' The rest of the slot, from {row["end_time"]}, is free again.' if freed else ""))


def _offer_banner(offers, user_id=None):
    """A banner for each live offer: claim it or pass, with a live countdown.
    If the person already holds something then, claiming makes a request."""
    out = []
    for w in offers:
        held = [b for b in my_overlaps(w["user_id"], w["booking_date"], w["start_time"], w["end_time"])] \
            if w.get("user_id") else []
        secs = int(w.get("seconds_left") or (w.get("minutes_left") or 0) * 60)
        out.append(Div(
            Div(Strong(f'{w["resource_name"]} is free: {_day_label(w["booking_date"])}, '
                       f'{w["start_time"]}–{w["end_time"]}'),
                Div(f'You were first on the waitlist. Claim it by {w["offer_until"]} (',
                    Span(f"{secs // 60}:{secs % 60:02d}", cls="offer-left", data_countdown=str(secs)),
                    " left) or it goes to the next person.", style="margin-top:2px"),
                Div(f"You already have {_describe(held[0])} then, so claiming sends a request for an admin to "
                    "approve.", style="margin-top:4px;font-size:13px") if held else None),
            Div(Form(Hidden(name="as_request", value="1") if held else None,
                     Button("Claim as a request" if held else "Claim it", cls="btn btn-primary btn-sm"),
                     method="post", action=f'/waitlist/{w["wait_id"]}/claim', style="display:inline"),
                Form(Button("No thanks", cls="btn btn-ghost btn-sm"), method="post",
                     action=f'/waitlist/{w["wait_id"]}/leave', style="display:inline"),
                cls="row-actions offer-actions"),
            Div("This offer has passed to the next person.", cls="offer-gone", hidden=True),
            cls="alert warn offer",
            style="display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap"))
    return out


_offers_cache = {}             # user id -> (time, offers): one query per person every few seconds


def _live_offers(user):
    if not user or user.get("role") == "admin":
        return []
    hit = _offers_cache.get(user["user_id"])
    if hit and time.time() - hit[0] < 5:
        return hit[1]
    try:
        offers = [w for w in offers_for(user["user_id"]) if (w.get("seconds_left") or w.get("minutes_left"))]
    except Exception:
        offers = []
    _offers_cache[user["user_id"]] = (time.time(), offers)
    return offers


def _page_top(user, active):
    """Shown above every page: live waitlist offers, which only last 15 minutes.
    The dashboard and the Waitlist page show them in their own place."""
    if active in ("/", "/waitlist"):
        return []
    return _offer_banner(_live_offers(user))


ui.PAGE_TOP = _page_top


def _hours(x):
    """3.5 -> '3.5 hours', 1 -> '1 hour'."""
    return f"{x:g} hour" + ("" if x == 1 else "s")


def _got_slot(n):
    """The small line under a waitlist bar: how many of those queuing got the slot."""
    return "No one got a slot" if not n else f'{n} got a slot'


def _capped_bars(rows, show=8):
    """A bar chart that shows the top few, with a button for the rest, so a
    long list does not leave its neighbour card half empty."""
    if len(rows) <= show + 1:
        return [HBarChart(rows)]
    return [Div(HBarChart(rows), cls="bars-capped"),
            Button(f"Show all {len(rows)}", type="button", cls="rp-more bars-more",
                   onclick="this.previousElementSibling.classList.remove('bars-capped');this.remove()")]


WAIT_OUTCOMES = {"claimed": ("You got the slot", "confirmed"), "expired": ("Expired: it never freed up", "completed"),
                 "left": ("You left the queue", "completed")}


def _waitlist_overview(department=None):
    """The admin's view of every queue: four figures, each slot with its
    people in order, and the rooms most queued for. With a department, the
    same view of that department's rooms only, for its senior staff, who
    can look but not remove anyone (that stays with admins)."""
    def remove(w):
        return Details(Summary("Remove…", cls="btn btn-ghost btn-sm decline-open"),
                       Form(Input(name="note", placeholder="Why (they will see it)", maxlength="160",
                                  cls="rq-note", required=True),
                            Button("Remove from the queue", cls="btn btn-danger btn-sm"),
                            method="post", action=f'/waitlist/{w["wait_id"]}/remove', cls="rq-decline"),
                       cls="rq-decline-wrap")
    waits = all_waiting(department) if department else all_waiting()
    slots = {}      # one block per slot, its people in queue order
    for w in waits:
        slots.setdefault((w["resource_id"], str(w["booking_date"]), w["start_time"], w["end_time"]), []).append(w)

    def person(w):
        offered = w["status"] == "offered"
        return Div(Span(str(w["position"]), cls="wl-pos"),
                   Div(Div(w["user_name"],
                           Span(f'Offered until {w["offer_until"]}', cls="badge pending") if offered else None,
                           cls="wl-name"),
                       Div(w["purpose"], cls="cell-sub") if w["purpose"] else None),
                   None if department else remove(w), cls="wl-person")

    def slot(people):
        people = sorted(people, key=lambda w: w["position"])
        w = people[0]
        n = len(people)
        return Div(Div(Div(Span(w["resource_name"], cls="wl-room"),
                           Span(f' · {w["building"]} {w["room_code"]} · {_day_label(w["booking_date"])} '
                                f'{w["start_time"]}–{w["end_time"]}', cls="wl-when")),
                       Span(f'{n} in queue', cls="wl-count"), cls="wl-slot-head"),
                   *[person(x) for x in people], cls="wl-slot")
    demand = waitlist_demand(limit=1000, department=department)
    offered = sum(1 for w in waits if w["status"] == "offered")
    return [
        StatsRow(Stat("People waiting", len(waits), note=f"for {department} rooms" if department else "across every queue"),
                 Stat("Slots", len(slots), note="with someone queuing"),
                 Stat("Offered now", offered, note=f"{OFFER_MINUTES} minutes to claim"),
                 Stat("Got a slot", sum(d["claimed"] for d in demand), note="from the queue, last 30 days")),
        Card(f"Waiting for {department} rooms" if department else "Everyone waiting",
             Div(*[slot(v) for v in slots.values()], cls="wl-slots") if slots
             else P(f"Nobody is waiting for a {department} room right now." if department
                    else "Nobody is waiting for anything right now.", cls="muted")),
        Card("Most wanted, last 30 days",
             HBarChart([(d["label"], d["value"], _got_slot(d["claimed"])) for d in demand[:10]])
             if demand else P("No waitlist activity yet.", cls="muted"),
             None if department else A("See unmet demand in Reports →", href="/reports#turned-away", cls="back-link"),
             hint="How many people queued for each room, and how many got a slot"),
    ]
@rt("/waitlist")
def get(session, msg: str = "", kind: str = "ok"):
    _refresh_waitlist()
    user = current_user(session)
    admin = is_admin(session)
    blocks = [Alert(msg, kind)] if msg else []
    if admin:
        blocks += _waitlist_overview()
        return Page("Waitlist", *blocks, subtitle="People waiting for rooms that are already booked, and the rooms most in demand.",
                    active="/waitlist", user=user)
    senior = is_senior(session)
    if senior:
        # Senior staff see who is queuing for their department's rooms, laid
        # out like the admin's page (to look at only), then their own places.
        blocks += _waitlist_overview(_department(session))
    mine = my_waitlist(user["user_id"])
    offers = [w for w in mine if w["status"] == "offered" and (w.get("seconds_left") or w["minutes_left"]) > 0]
    blocks += _offer_banner(offers)
    odds = waitlist_odds({w["resource_id"] for w in mine})

    def leave(w):
        return Form(Button("Leave queue", cls="btn btn-ghost btn-sm"), method="post",
                    action=f'/waitlist/{w["wait_id"]}/leave', style="display:inline",
                    **_ask("Leave this queue?", "You lose your place.", "Leave queue", no="Stay in the queue"))

    def chances(w):
        places, got = odds.get(w["resource_id"], (0, 0))
        ahead = max(w["position"] - 1, 0)
        line = "First in the queue" if not ahead else f'{ahead} {"person" if ahead == 1 else "people"} ahead of you'
        if places:
            line += (f" · freed for {got} of {places} "
                     f'{"person" if places == 1 else "people"} who waited this month')
        return line

    rows = []
    for w in mine:
        offered = w["status"] == "offered"
        rows.append(Tr(
            Cell(w["resource_name"], f'{w["building"]} {w["room_code"]}'),
            Cell(_day_label(w["booking_date"]), f'{w["start_time"]}–{w["end_time"]}'),
            Td(Span(f'Offered to you, until {w["offer_until"]}', cls="badge pending") if offered
               else Span(f'Number {w["position"]} in the queue', cls="badge completed"),
               Div(chances(w), cls="wl-odds") if not offered else None),
            Td(Div(Form(Button("Claim it", cls="btn btn-primary btn-sm"), method="post",
                        action=f'/waitlist/{w["wait_id"]}/claim', style="display:inline") if offered else None,
                   leave(w), cls="row-actions", style="justify-content:flex-end"))))
    past = my_waitlist(user["user_id"], active=False, limit=10)

    def outcome(w):
        if w["status"] == "left" and w.get("note"):
            return Span(f'Removed by an admin: {w["note"]}', cls="badge cancelled")
        text, tone = WAIT_OUTCOMES.get(w["status"], (w["status"].title(), "completed"))
        badge = Span(text, cls=f"badge {tone}")
        return A(badge, href="/bookings", title="See it in My bookings") if w["status"] == "claimed" else badge
    history = [Tr(Cell(w["resource_name"], f'{w["building"]} {w["room_code"]}'),
                  Cell(_day_label(w["booking_date"]), f'{w["start_time"]}–{w["end_time"]}'),
                  Td(outcome(w)))
               for w in past]
    blocks.append(Card("Your own places" if senior else "Waiting for", DataTable(["Room", "Slot", "Where you are", ""], rows,
                                                empty_msg=Span("You are not waiting for anything. When a room "
                                                               "you want is taken, choose Join waitlist on ",
                                                               A("Book a room", href="/book?taken=1"),
                                                               " (turn on Show booked too).")),
                       hint=f"Up to {MAX_WAITS} at once · offers show at the top of every page", flush=True))
    if history:
        blocks.append(Card("Earlier", DataTable(["Room", "Slot", "Outcome"], history), flush=True))
    return Page("Waitlist", *blocks,
                subtitle=(f"Who is queuing for {_department(session)} rooms, and your own places in any queue."
                          if senior else
                          f"Queue for slots that are taken. If one frees up you get {OFFER_MINUTES} minutes to claim it."),
                active="/waitlist", user=user,
                actions=[A("Find a free room instead", href="/book", cls="btn btn-ghost")])


@rt("/waitlist/{wid}/remove")
def post(wid: int, session, note: str = ""):
    """An admin takes someone out of a queue (a duplicate, say), saying why."""
    guard = admin_only(session, "/waitlist")
    if guard:
        return guard
    w = get_wait(wid)
    note = note.strip()[:160]
    if not w or not note:
        return go("/waitlist", "Say why the place is being removed.", "error")
    was_offered = w["status"] == "offered"
    if not set_wait_status(wid, "left", note=note):
        return go("/waitlist", "That place is no longer in a queue.", "info")
    log_activity(current_user(session)["user_id"], "waitlist.removed",
                 f'{_what(w)} · {note}')
    if was_offered:
        _freed(w["resource_id"], w["booking_date"])
    return go("/waitlist", f'{w["user_name"]} removed from the queue for {w["resource_name"]}. They can see why.')


# ---------------- Requests (admins) ----------------
# Every booking that needs an admin's decision, with why: a second
# resource at the same time, or a resource owned by another department.
REQUEST_REASONS = {"": "All", "clash": "Clashing", "old": "Waiting 2+ days", "second": "Already has a room",
                   "department": "Another department's room"}


def _request_reasons(b):
    """What makes this a request: what the person already holds then, and/or the department."""
    others = [o for o in my_overlaps(b["user_id"], b["booking_date"], b["start_time"], b["end_time"])
              if o["booking_id"] != b["booking_id"]]
    return others, outside_department(b["user_department"], b["resource_department"])


DECLINE_REASONS = ["Room needed for teaching", "Room now taken", "Not enough reason given",
                   "Please book a room in your own department", "One room at a time, please"]


def _ago(ts, now=None):
    """'3 hours ago' for a timestamp (aware or not)."""
    if not ts:
        return ""
    now = now or (datetime.now(ts.tzinfo) if getattr(ts, "tzinfo", None) else datetime.now())
    mins = max(int((now - ts).total_seconds() // 60), 0)
    if mins < 1:
        return "just now"
    if mins < 60:
        return f"{mins} min ago"
    if mins < 48 * 60:
        h = mins // 60
        return f"{h} hour{'s' if h != 1 else ''} ago"
    return f"{mins // 1440} days ago"


def _starts_in(b, now=None):
    """'starts in 3 hours' today, otherwise 'Tomorrow 10:00' / 'Thu 03 Dec 10:00'."""
    now = now or datetime.now()
    if b["booking_date"] == now.date().isoformat():
        mins = minutes_between(now.strftime("%H:%M"), b["start_time"])
        return f'starts in {_length_text(mins)}' if mins else "starting now"
    return f'{_day_label(b["booking_date"])} {b["start_time"]}'


def _request_clashes(pending):
    """For each request, the other requests for the same room at an overlapping time."""
    out = {}
    for a in pending:
        out[a["booking_id"]] = [b for b in pending if b is not a and b["resource_id"] == a["resource_id"]
                                and b["booking_date"] == a["booking_date"]
                                and b["start_time"] < a["end_time"] and a["start_time"] < b["end_time"]]
    return out


def _request_review(pending):
    """Everything the Requests page needs to know about each request:
    why it needs approval, clashes with other requests, whether the room
    has been taken since, and how reliable the person has been."""
    clashes = _request_clashes(pending)
    records = booking_records({b["user_id"] for b in pending})
    out = []
    for b in pending:
        others, other_dept = _request_reasons(b)
        taken = has_clash(b["resource_id"], b["booking_date"], b["start_time"], b["end_time"])
        out.append({"b": b, "others": others, "dept": other_dept, "taken": taken,
                    "clashes": clashes[b["booking_id"]], "record": records.get(b["user_id"])})
    return out


def _decision_form(b, back, to, label, style, note=None):
    return Form(Hidden(name="note", value=note) if note else None,
                Button(label, cls=f"btn {style} btn-sm"), method="post", style="display:inline",
                action=f'/bookings/{b["booking_id"]}/status?to={to}&back={quote_plus(back)}')


def _decline_box(b, back):
    """Decline, with a reason the person will see: a quick pick or their own words."""
    return Details(
        Summary("Decline…", cls="btn btn-ghost btn-sm decline-open"),
        Form(Div(*[Label(Input(type="radio", name="pick", value=r), " " + r, cls="rq-pick")
                   for r in DECLINE_REASONS], cls="rq-picks"),
             Input(name="note", placeholder="Or write your own reason (they will see it)", maxlength="200",
                   cls="rq-note"),
             Button("Decline request", cls="btn btn-danger btn-sm"),
             method="post", action=f'/bookings/{b["booking_id"]}/status?to=declined&back={quote_plus(back)}',
             cls="rq-decline"),
        cls="rq-decline-wrap")


@rt("/requests")
def get(session, reason: str = "", msg: str = "", kind: str = "info"):
    if not (is_admin(session) or is_senior(session)):
        return go("/", "Only an admin or senior staff can do that.", "error")
    _sweep_no_shows()
    reason = reason if reason in REQUEST_REASONS else ""
    back = "/requests" + (f"?reason={reason}" if reason else "")
    got = _together(pending=list_pending, decided=lambda: list_activity(kind="request", limit=30))
    got["pending"] = _my_requests_to_decide(session, got["pending"])
    review = _request_review(got["pending"])
    old = {b["booking_id"] for b in _old_requests(got["pending"])}
    counts = {"": len(review), "second": sum(bool(r["others"]) for r in review),
              "department": sum(r["dept"] for r in review),
              "clash": sum(bool(r["clashes"]) for r in review),
              "old": sum(r["b"]["booking_id"] in old for r in review)}
    shown = [r for r in review if not ((reason == "second" and not r["others"]) or
                                       (reason == "department" and not r["dept"]) or
                                       (reason == "clash" and not r["clashes"]) or
                                       (reason == "old" and r["b"]["booking_id"] not in old))]

    def card(r):
        """One request as a compact row: a date tile, what and who, why it needs
        approval (as small tags), and the decision buttons on the right."""
        b = r["b"]
        rec = r["record"]
        record = (f'{rec["bookings"]} booking{"s" if rec["bookings"] != 1 else ""} · '
                  f'{rec["no_shows"]} no-show{"s" if rec["no_shows"] != 1 else ""} · {rec["cancelled"]} cancelled'
                  if rec else "First booking")
        day = date.fromisoformat(b["booking_date"])
        tags = []
        if r["taken"]:
            tags.append(Span("Room now taken", cls="rq-tag risk", title="Someone else has booked it since this was asked"))
        for o in r["others"]:
            tags.append(Span(f'Already has a room {o["start_time"]}–{o["end_time"]}', cls="rq-tag warn",
                             title=f'{o["resource_name"]}' + (" (awaiting approval)" if o["status"] == "pending" else "")))
        if r["dept"]:
            tags.append(Span("Another department's room", cls="rq-tag",
                             title=f'{b["user_department"] or "No department"} → {b["resource_department"]}'))
        tags.append(Span(f'Asked {_ago(b.get("created_at"))}', cls="rq-tag quiet"))
        if b["booking_date"] == date.today().isoformat():
            tags.append(Span(_starts_in(b), cls="rq-tag warn"))
        if r["taken"]:
            actions = [_decision_form(b, back, "declined", "Decline: room taken", "btn-danger", note="Room now taken")]
        else:
            actions = [_decision_form(b, back, "confirmed", "Approve", "btn-primary"), _decline_box(b, back)]
        # Room info sits with the other actions, as a small link under them.
        actions.append(_info_button({"resource_id": b["resource_id"], "resource_name": b["resource_name"]},
                                    label="Room info", cls="rq-info"))
        where = " ".join(x for x in (b.get("building"), b.get("room_code")) if x)
        return Div(
            Div(Div(day.strftime("%a").upper(), cls="rq-dow"), Div(str(day.day), cls="rq-num"),
                Div(f'{b["start_time"]}–{b["end_time"]}', cls="rq-hours"), cls="rq-date",
                title=_day_label(b["booking_date"])),
            Div(Div(Span(b["resource_name"], cls="rq-room-name"), Span(f" · {where}", cls="muted") if where else None,
                    cls="rq-line1"),
                Div(Strong(b["user_name"]), f' · {b["university_id"]} · '
                    + " · ".join(x for x in ((b.get("user_role") or "").title(), b.get("user_department") or "No department") if x),
                    cls="rq-who"),
                Div(record, cls="rq-record"),
                Div(f'“{b["purpose"]}”' if b["purpose"] else "No reason given.",
                    cls="rq-purpose" + ("" if b["purpose"] else " muted")),
                Div(*tags, cls="rq-tags"), cls="rq-main"),
            Div(*actions, cls="rq-act"),
            cls="rq-row" + (" taken" if r["taken"] else ""), id=f'rq-{b["booking_id"]}')

    def groups(rows):
        """Keep the order (soonest first), but put requests that overlap each
        other together in one box."""
        ids = {r["b"]["booking_id"]: r for r in rows}
        seen, out = set(), []
        for r in rows:
            bid = r["b"]["booking_id"]
            if bid in seen:
                continue
            group, todo = [], [r]
            while todo:
                x = todo.pop(0)
                if x["b"]["booking_id"] in seen:
                    continue
                seen.add(x["b"]["booking_id"])
                group.append(x)
                todo += [ids[c["booking_id"]] for c in x["clashes"] if c["booking_id"] in ids]
            group.sort(key=lambda x: (x["b"]["booking_date"], x["b"]["start_time"]))
            if len(group) > 1:
                out.append(Div(Div(f'{len(group)} overlapping requests for {group[0]["b"]["resource_name"]}',
                                   cls="rq-group-head"), *[card(x) for x in group], cls="rq-group"))
            else:
                out.append(card(group[0]))
        return out

    clean = [r for r in review if not r["taken"] and not r["clashes"]]
    chips = Div(*[A(f'{label} ({counts[key]})', href="/requests" + (f"?reason={key}" if key else ""),
                    cls="chip", aria_current="true" if key == reason else None)
                  for key, label in REQUEST_REASONS.items()
                  # Clashing and Waiting 2+ days only appear when they apply.
                  if key not in ("clash", "old") or counts[key] or key == reason],
                Span(cls="spacer"),
                Form(Button(f"Approve all with no clash ({len(clean)})", cls="btn btn-primary btn-sm"),
                     method="post", action="/requests/approve-all",
                     **_ask(f"Approve {len(clean)} request{'s' if len(clean) != 1 else ''}?",
                            "Requests that clash, or whose room is taken, are skipped.", f"Approve {len(clean)}",
                            danger=False))
                if len(clean) > 1 else None,
                cls="chip-group rq-chips")

    decided = [a for a in got["decided"]
               if a["action"] in ("request.approved", "request.declined", "request.expired")][:10]
    booked = {x["booking_id"]: x for x in bookings_by_ids([a["booking_id"] for a in decided if a.get("booking_id")])}
    if not is_admin(session):   # staff see decisions about their own department's rooms only
        decided = [a for a in decided if a.get("booking_id") in booked
                   and booked[a["booking_id"]].get("resource_department") == _department(session)]

    def decided_row(a):
        """Every row in one format, built from the booking itself: 'Room · Day date time–time (for Name)',
        then the reason given for a decline or an expiry."""
        when = datetime.fromisoformat(a["at"][:19]) if a.get("at") else None
        verb = a["action"].split(".")[1]
        bk = booked.get(a.get("booking_id"))
        what = a["details"]
        if bk:
            what = _what(bk) + (f' · {bk["decision_note"]}' if verb != "approved" and bk.get("decision_note") else "")
        return Tr(Td(when.strftime("%a %d %b, %H:%M") if when else "—", style="white-space:nowrap"),
                  Td(Span(verb.title(), cls="badge " + ("confirmed" if verb == "approved" else "cancelled"))),
                  Td(what), Td("Automatic" if a["actor"] == "System" else a["actor"]))
    recent = [decided_row(a) for a in decided]
    return Page(
        "Requests", *([Alert(msg, kind)] if msg else []), chips,
        Card(f"Waiting for a decision ({len(shown)})",
             Div(*groups(shown), cls="rq-list") if shown else
             ui.Empty("Nothing is waiting", "New requests appear here. Undecided requests close when their slot starts."),
             hint="Soonest first"),
        Card("Recently decided", DataTable(["When", "Decision", "Booking", "By"], recent,
                                           empty_msg="No decisions recorded yet."), flush=True),
        subtitle="Bookings that need an admin's OK: a second room at the same time, or a room that belongs to "
                 "another department.",
        active="/requests", user=current_user(session),
    )


@rt("/requests/approve-all")
def post(session):
    if not (is_admin(session) or is_senior(session)):
        return go("/", "Only an admin or senior staff can do that.", "error")
    user = current_user(session)
    review = _request_review(_my_requests_to_decide(session, list_pending()))
    done = skipped = 0
    for r in review:
        if r["taken"] or r["clashes"]:
            skipped += 1
            continue
        if approve_booking(r["b"]["booking_id"]):
            log_activity(user["user_id"], "request.approved", _what(r["b"]) + " · approved with others",
                         booking_id=r["b"]["booking_id"])
            done += 1
        else:
            skipped += 1
    return go("/requests", f"Approved {done} request{'s' if done != 1 else ''}."
              + (f" {skipped} skipped: a clash or a taken room needs your decision." if skipped else ""))


# ---------------- Activity log (admins) ----------------
ACTIVITY_PAGE = 50
# What each view shows. Opens on "Important": everything except routine sign-ins.
ACTIVITY_VIEWS = {
    "important": ("Important", {"exclude_actions": ["signin.ok"]}),
    "booking": ("Bookings", {"kind": "booking"}),
    "request": ("Requests", {"kind": "request"}),
    "block": ("Blocks", {"kind": "block"}),
    "resource": ("Rooms", {"kind": "resource"}),
    "security": ("Security", {"actions": list(SECURITY_ACTIONS)}),
    "exports": ("Downloads", {"actions": list(EXPORT_ACTIONS)}),
    "signin": ("Sign-ins", {"kind": "signin"}),
    "all": ("Everything", {}),
}
ACTION_NAMES = {
    "signin.ok": "Signed in", "signin.failed": "Sign-in failed", "signin.paused": "Sign-in paused",
    "booking.created": "Booked", "booking.changed": "Changed", "booking.cancelled": "Cancelled",
    "booking.completed": "Completed", "booking.no_show": "No-show", "booking.released": "Released (no-show)",
    "booking.checked_in": "Checked in", "booking.checked_out": "Checked out",
    "booking.checkin_failed": "Wrong room code", "booking.checkin_paused": "Check-in paused",
    "request.created": "Requested", "request.approved": "Approved", "request.declined": "Declined",
    "request.withdrawn": "Withdrawn", "request.expired": "Expired",
    "block.created": "Blocked", "block.changed": "Block changed", "block.removed": "Block removed",
    "resource.created": "Room added", "resource.updated": "Room changed", "resource.deleted": "Room deleted",
    "report.exported": "Report downloaded", "account.exported": "Data downloaded",
}


def _action_name(action):
    if action in ACTION_NAMES:
        return ACTION_NAMES[action]
    area, verb = (action.split(".", 1) + [""])[:2]
    return f'{area.title()} {verb.replace("_", " ")}'.strip()


def _action_tone(action):
    if action in SECURITY_ACTIONS:
        return "security"
    if action.endswith(("cancelled", "declined", "removed", "deleted", "no_show", "expired", "released")):
        return "cancelled"
    if action.endswith(("created", "approved", "checked_in")):
        return "confirmed"
    return "completed"


def _actor_words(a):
    """Who did it, for entries nobody signed in did: failed sign-ins come from
    an unknown person; everything else (no-shows, expiries) from the system."""
    if a.get("actor_id"):
        return a["actor"], (a.get("actor_role") or "").title()
    if a["action"].startswith("signin."):
        return "Unknown person", "Not signed in"
    return "System", "Automatic"


_SWITCHED = re.compile(r"^(?P<name>.*) \((?:(?P<type>[^,()]+), )?(?P<state>active|inactive)\)(?P<rest>.*)$")


def _activity_words(a):
    """(what, tone, details) as the log shows them. A room switched on or off says so plainly."""
    what, tone, details = _action_name(a["action"]), _action_tone(a["action"]), a["details"] or "—"
    m = _SWITCHED.match(a["details"] or "") if a["action"] == "resource.updated" else None
    if m and not m.group("type"):
        on = m.group("state") == "active"
        what, tone = ("Room switched on", "confirmed") if on else ("Room switched off", "cancelled")
        details = f'{m.group("name")}: ' + ("can be booked again" if on else "can't be booked") + m.group("rest")
    return what, tone, details


def _block_day(text, logged):
    """'Mon 08 Feb' in a block entry, as a date near the day it was logged."""
    try:
        d = datetime.strptime(f"{text} {logged.year}", "%a %d %b %Y").date()
    except ValueError:
        return None
    return d.replace(year=d.year + 1) if d < logged - timedelta(days=1) else d


def _group_blocks(entries):
    """One block over many days is logged once per day. Show it as one entry
    with its days, the way Blocked times shows a series."""
    out, i = [], 0
    while i < len(entries):
        a = entries[i]
        parts = (a["details"] or "").split(" · ")
        if a["action"] != "block.created" or len(parts) < 3 or len(parts[1]) < 11:
            out.append(a); i += 1
            continue
        key = (a["actor_id"], a["at"][:16], parts[0], parts[1][11:], " · ".join(parts[2:]))
        same = [a]
        while i + len(same) < len(entries):
            b = entries[i + len(same)]
            p = (b["details"] or "").split(" · ")
            if b["action"] != "block.created" or len(p) < 3 or \
                    (b["actor_id"], b["at"][:16], p[0], p[1][11:], " · ".join(p[2:])) != key:
                break
            same.append(b)
        i += len(same)
        if len(same) == 1:
            out.append(a)
            continue
        logged = datetime.strptime(a["at"][:10], "%Y-%m-%d").date()
        days = sorted(((_block_day(x["details"].split(" · ")[1][:10], logged), x["details"].split(" · ")[1][:10])
                       for x in same), key=lambda d: (d[0] is None, d[0]))
        out.append({**a, "days": [t for _, t in days],
                    "details": f'{key[2]} · {len(same)} days, {days[0][1]} to {days[-1][1]}, {key[3]} · {key[4]}'})
    return out


def _activity_query(view, q, person, frm, to):
    view = view if view in ACTIVITY_VIEWS else "important"
    return view, {**ACTIVITY_VIEWS[view][1], "search": q, "actor_id": person or None,
                  "frm": parse_date(frm), "to": parse_date(to)}


def _activity_url(**v):
    keep = {k: x for k, x in v.items() if x not in ("", None) and not (k == "view" and x == "important")
            and not (k == "limit" and x == ACTIVITY_PAGE)}
    return "/activity" + ("?" + "&".join(f"{k}={quote_plus(str(x))}" for k, x in keep.items()) if keep else "")


@rt("/activity")
def get(session, view: str = "important", q: str = "", person: str = "", frm: str = "", to: str = "",
        limit: str = "", kind: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    if kind and kind in ACTIVITY_VIEWS and view == "important":
        view = kind                                     # old links: ?kind=booking
    q = q.strip()[:80]
    size = parse_int(limit, default=ACTIVITY_PAGE, min_val=1, max_val=2000)
    view, filters = _activity_query(view, q, person, frm, to)
    frm, to = (filters["frm"].isoformat() if filters["frm"] else ""), (filters["to"].isoformat() if filters["to"] else "")
    got = _together(entries=lambda: list_activity(limit=size + 1, **filters), today=activity_today)
    entries, more = got["entries"][:size], len(got["entries"]) > size
    t = got["today"]
    here = dict(view=view, q=q, person=person, frm=frm, to=to)
    who_name = next((a["actor"] for a in entries if a["actor_id"] == person), "this person") if person else ""

    def row(a):
        what, tone, details = _activity_words(a)
        name, role = _actor_words(a)
        who = (Td(Div(name, cls="cell-main muted"), Div(role, cls="cell-sub"), cls="auto-actor")
               if not a["actor_id"] else
               Td(A(a["actor"], href=_activity_url(**{**here, "person": a["actor_id"]}), cls="cell-main person-link",
                    title=f'Only {a["actor"]}'),
                  Div(role, cls="cell-sub")))
        if a.get("days"):
            details = Div(details, Details(Summary("show days", cls="log-days-open"),
                                           Div(", ".join(a["days"]), cls="cell-sub"), cls="log-days"))
        extra = (dict(cls="row-link" + (" security-row" if tone == "security" else ""), tabindex="0",
                      data_panel=f'/bookings/{a["booking_id"]}/panel?back=/activity', title="Open the booking")
                 if a.get("booking_id") else dict(cls="security-row" if tone == "security" else None))
        return Tr(Td(a["at"][11:], style="white-space:nowrap;font-variant-numeric:tabular-nums"), who,
                  Td(Span(what, cls=f"badge {tone}")), Td(details), **extra)

    rows, last = [], None
    for a in _group_blocks(entries):
        day = a["at"][:10]
        if day != last:
            rows.append(Tr(Td(_day_label(day) if _day_label(day) in ("Today", "Yesterday")
                              else _pretty_date(day, "%a %d %b %Y"), colspan="4"), cls="month-row"))
            last = day
        rows.append(row(a))

    today = date.today()
    quick = [("Today", today, today), ("Last 7 days", today - timedelta(days=6), today),
             ("Last 30 days", today - timedelta(days=29), today)]
    bar = Form(
        Div(Field("q", value=q, type="search", label="Search", placeholder="A name, room or detail"),
            Field("frm", value=frm, type="date", label="From"),
            Field("to", value=to, type="date", label="To"),
            Hidden(name="view", value=view),
            Hidden(name="person", value=person) if person else None,
            Div(Button("Filter", cls="btn btn-primary"),
                A("Clear", href="/activity", cls="btn btn-ghost") if (q or person or frm or to or view != "important")
                else None, cls="book-actions", style="margin:0"),
            cls="book-bar activity"),
        Div(*[A(label, href=_activity_url(**{**here, "view": k}), cls="chip",
                aria_current="true" if k == view else None) for k, (label, _) in ACTIVITY_VIEWS.items()],
            cls="log-views", role="group", aria_label="Show"),
        Div(Span("Quick:", cls="bq-label"),
            *[A(label, href=_activity_url(**{**here, "frm": a.isoformat(), "to": b.isoformat()}), cls="chip",
                aria_current="true" if (frm, to) == (a.isoformat(), b.isoformat()) else None) for label, a, b in quick],
            Span(cls="spacer"),
            A("Download CSV", href="/activity/export?" + _activity_url(**here).partition("?")[2],
              cls="btn btn-ghost btn-sm"),
            cls="book-quick"),
        method="get", action="/activity", cls="card book-card")
    tiles = StatsRow(
        Stat("Booked today", t["made"], note="new bookings", href=_activity_url(view="booking", frm=today.isoformat(),
                                                                                 to=today.isoformat())),
        Stat("Cancelled today", t["cancelled"], note="by people or admins",
             href=_activity_url(view="booking", frm=today.isoformat(), to=today.isoformat(), q="")),
        Stat("Decisions today", t["decisions"], note="requests approved or declined",
             href=_activity_url(view="request", frm=today.isoformat(), to=today.isoformat())),
        Stat("Security alerts today", t["security"], note="wrong passwords or room codes",
             tone="risk" if t["security"] else "", href=_activity_url(view="security", frm=today.isoformat(),
                                                                       to=today.isoformat())))
    return Page(
        "Activity log",
        Div(tiles, style="margin-bottom:18px"), bar,
        Div(Span(f"Only {who_name}. "), A("Show everyone", href=_activity_url(**{**here, "person": ""})),
            cls="alert info") if person else None,
        Card(ACTIVITY_VIEWS[view][0] + (" · most recent first" if entries else ""),
             DataTable(["Time", "Who", "What", "Details"], rows,
                       empty_msg="Nothing matches. Try another view or dates."),
             A(f"Show {ACTIVITY_PAGE} more", href=_activity_url(**here, limit=size + ACTIVITY_PAGE), cls="rp-more",
               style="display:block;width:auto;text-align:center;text-decoration:none;margin:12px 16px") if more else None,
             hint=f"Showing {len(entries)} · click a booking to open it",
             flush=True),
        P(f"Kept for {KEEP_ACTIVITY_DAYS // 365} year; sign-ins for {KEEP_SIGNINS_DAYS} days. Older entries are "
          "deleted automatically.", cls="cal-more"),
        subtitle="Who did what and when: bookings, decisions, blocks, rooms, downloads and security.",
        active="/activity", user=current_user(session),
    )


@rt("/activity/export")
def get(session, view: str = "important", q: str = "", person: str = "", frm: str = "", to: str = ""):
    """The filtered log as a CSV file, for an audit. The download is itself logged."""
    guard = admin_only(session, "/")
    if guard:
        return guard
    import csv, io
    view, filters = _activity_query(view, q.strip()[:80], person, frm, to)
    entries = list_activity(limit=5000, **filters)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["When (UK time)", "Who", "Role", "What", "Details", "Booking"])
    for a in entries:
        what, _, details = _activity_words(a)
        name, role = _actor_words(a)
        w.writerow([a["at"], name, role, what, details if details != "—" else "", a.get("booking_id") or ""])
    log_activity(current_user(session)["user_id"], "report.exported",
                 f'Activity log ({ACTIVITY_VIEWS[view][0]}): {len(entries)} entries')
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="activity-{view}.csv"'})


# ---------------- Blocking a resource (admins) ----------------
# Admins do not book. When a resource must be kept free (maintenance, an
# exam, timetabled teaching, a university event) they block it: the slot
# is reserved like a booking, shows as "Unavailable" with its reason, and
# is left out of the analytics because it is not demand. A block can cover
# several rooms and repeat daily or weekly. If people have already booked
# those times, the admin sees who first, and confirming cancels their
# bookings with the reason, which they see on My bookings.
MAX_BLOCK_DAYS = 366     # a repeating block covers at most a year of days (long projects)
MAX_BLOCK_ROOMS = 40


def _block_label(reason, details):
    return reason if not details.strip() else f"{reason}: {details.strip()}"


def _split_label(label):
    """'Maintenance: projector repair' -> ('Maintenance', 'projector repair')."""
    head, _, rest = (label or "").partition(": ")
    return (head, rest) if head in BLOCK_REASONS else ("Other", label or "")


BLOCK_REPEATS = [("", "Just this day"), ("daily", "Every day"), ("weekdays", "Every weekday (Mon–Fri)"),
                 ("weekly", "Every week"), ("fortnightly", "Every 2 weeks")]


def _block_dates(first, repeat, until):
    """The days a block covers: one day, or repeating (every day, every
    weekday, every week or every 2 weeks) up to `until`."""
    day = parse_date(first)
    if not day:
        return []
    if repeat not in dict(BLOCK_REPEATS) or not repeat:
        return [day.isoformat()]
    last = parse_date(until)
    if not last or last < day:
        return [day.isoformat()]
    step = {"daily": 1, "weekdays": 1, "weekly": 7, "fortnightly": 14}[repeat]
    out = []
    while day <= last and len(out) < MAX_BLOCK_DAYS:
        if repeat != "weekdays" or day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=step)
    return out


def _end_of(b):
    return "24:00" if b["end_time"] == "00:00" else b["end_time"]


def _block_series(blocks):
    """Group the days of one repeating block (same room, times, reason and
    who made it, made in the same minute) so they show as one row."""
    groups = {}
    for b in blocks:
        made = b.get("created_at")
        key = (b["resource_id"], b["purpose"], b["start_time"], b["end_time"], b["user_id"],
               made.strftime("%Y-%m-%d %H:%M") if made else b["booking_id"])
        groups.setdefault(key, []).append(b)
    out = [sorted(g, key=lambda x: x["booking_date"]) for g in groups.values()]
    return sorted(out, key=lambda g: (g[0]["booking_date"], g[0]["start_time"]))


def _repeat_words(days):
    """'Every week · Tue', 'Every day', 'Every weekday', 'Every 2 weeks · Tue' or '5 dates'."""
    ds = [date.fromisoformat(d) for d in days]
    gaps = {(b - a).days for a, b in zip(ds, ds[1:])}
    dow = ds[0].strftime("%a")
    if gaps == {1}:
        return "Every day"
    if gaps == {7}:
        return f"Every week · {dow}"
    if gaps == {14}:
        return f"Every 2 weeks · {dow}"
    if gaps <= {1, 3} and all(d.weekday() < 5 for d in ds):
        return "Every weekday"
    return f"{len(ds)} dates"


def _block_card_rows(blocks, back, earlier=False):
    now = datetime.now()

    def times(b):
        return "All day" if b["start_time"] == "00:00" and _end_of(b) == "24:00" else f'{b["start_time"]}–{_end_of(b)}'

    def where(b):
        """The room's building and code, unless its name already says them; else its type."""
        bits = [x for x in (b.get("building"), b.get("room_code")) if x and x not in b["resource_name"]]
        return " ".join(bits) or (b.get("resource_type") or "")

    def row(series):
        b, n = series[0], len(series)
        reason, details = _split_label(b["purpose"])
        live = any(_is_now(x, now) for x in series)
        who = b["user_name"] + (f', {_pretty_date(b["created_at"].date().isoformat(), "%d %b")}'
                                if b.get("created_at") else "")
        if n == 1:
            when = Cell(_day_label(b["booking_date"]), times(b))
        else:
            first, last = series[0]["booking_date"], series[-1]["booking_date"]
            span = f'{_pretty_date(first, "%d %b")} – {_pretty_date(last, "%d %b")}'
            when = Cell(f'{_repeat_words([x["booking_date"] for x in series])} · {times(b)}',
                        f"{span} · {n} days" + (" left" if not earlier else ""))
        actions = []
        if not earlier:
            actions.append(A("Edit", href=f'/blocks/{b["booking_id"]}/edit', cls="btn btn-ghost btn-sm",
                             title="Edit the next date" if n > 1 else None))
            next_day = _pretty_date(b["booking_date"], "%a %d %b")
            if n == 1:
                actions.append(Form(Button("Remove", cls="btn btn-ghost btn-sm"), method="post",
                                    action=f'/bookings/{b["booking_id"]}/status?to=cancelled&back={back}',
                                    style="display:inline",
                                    **_ask("Remove this block?",
                                           f'{b["resource_name"]} · {next_day} · {times(b)}. People can book this '
                                           "time again straight away.", "Remove block", no="Keep it")))
            else:
                one = f'rm-one-{b["booking_id"]}'
                actions.append(Form(method="post", action=f'/bookings/{b["booking_id"]}/status?to=cancelled&back={back}',
                                    id=one, hidden=True))
                actions.append(Form(Hidden(name="ids", value=",".join(str(x["booking_id"]) for x in series)),
                                    Hidden(name="back", value=back),
                                    Button("Remove…", cls="btn btn-ghost btn-sm"), method="post",
                                    action="/blocks/series/remove", style="display:inline",
                                    **_ask("Remove this block?",
                                           f'{b["resource_name"]} · {_repeat_words([x["booking_date"] for x in series])}'
                                           f' · {times(b)} · {n} days left. People can book these times again.',
                                           f"Remove all {n}", no="Keep it", alt=(f"Just {next_day}", one))))
        return Tr(Td(Div(b["resource_name"], Span("Now", cls="badge now") if live else None, cls="cell-main"),
                     Div(where(b), cls="cell-sub")),
                  when,
                  Cell(reason, details),
                  Td(who, cls="cell-sub"),
                  Td(Div(*actions, cls="row-actions", style="justify-content:flex-end") if actions else None),
                  cls="now-row" if live else None)
    return [row(g) for g in _block_series(blocks)]


def _blocks_card(blocked, hint=None, back="/blocks"):
    """Blocks that are on now or still to come, with Edit and Remove."""
    return Card("Coming up and current",
                DataTable(["Resource", "When", "Reason", "Blocked by", ""], _block_card_rows(blocked, back),
                          empty_msg="Nothing is blocked. Use Block a resource for maintenance, "
                                    "exams or university events."),
                hint=hint or "Out of use: nobody can book these times", flush=True)


@rt("/blocks/series/remove")
def post(session, ids: str = "", back: str = "/blocks"):
    """Remove every day of a repeating block at once."""
    guard = admin_only(session, "/")
    if guard:
        return guard
    back = _back(back)
    me = current_user(session)["user_id"]
    gone = []
    for bid in [parse_int(x) for x in ids.split(",")][:MAX_BLOCK_DAYS]:
        b = get_booking(bid) if bid else None
        if not b or b["status"] != "blocked" or _has_ended(b):
            continue
        set_booking_status(bid, "cancelled")
        _freed(b["resource_id"], b["booking_date"])
        gone.append(b)
    if not gone:
        return go(back, "Nothing to remove: those dates have already gone.", "warn")
    first, last = gone[0], gone[-1]
    log_activity(me, "block.removed", f'{first["resource_name"]} · {len(gone)} days, {_pretty_date(first["booking_date"], "%a %d %b")} '
                 f'to {_pretty_date(last["booking_date"], "%a %d %b")} · {first.get("purpose") or "out of use"}',
                 resource_id=first["resource_id"])
    return go(back, f'Block removed from {len(gone)} day{"s" if len(gone) != 1 else ""}. {first["resource_name"]} '
              "can be booked again at those times.")


@rt("/blocks")
def get(session, msg: str = "", kind: str = "info"):
    guard = admin_only(session, "/")
    if guard:
        return guard
    now = datetime.now()
    every = list_blocks(since=date.today() - timedelta(days=30))
    current = [b for b in every if not _has_ended(b, now)]
    earlier = [b for b in every if _has_ended(b, now)][::-1]
    week_end = (date.today() + timedelta(days=6 - date.today().weekday())).isoformat()
    this_week = sum(1 for b in current if b["booking_date"] <= week_end)
    out_now = len({b["resource_id"] for b in current if _is_now(b, now)})
    summary = StatsRow(
        Stat("This week", this_week, note="Blocked days from today to Sunday"),
        Stat("Out of use now", out_now, note=("Room" if out_now == 1 else "Rooms") + " blocked right now",
             tone="risk" if out_now else ""),
        Stat("Coming up", len(current), note="Blocked days still to come"))
    return Page("Blocked times", *([Alert(msg, kind)] if msg else []), Div(summary, style="margin-bottom:18px"),
                _blocks_card(current),
                Card("Earlier", DataTable(["Resource", "When", "Reason", "Blocked by", ""],
                                          _block_card_rows(earlier, "/blocks", earlier=True)),
                     hint="The last 30 days", flush=True) if earlier else None,
                subtitle="Resources taken out of use for maintenance, exams, teaching or events.",
                active="/blocks", user=current_user(session),
                actions=[A(*_plus("Block a resource"), href="/blocks/new", cls="btn btn-primary")])


ROOM_TYPE_CHIPS = [("Study Room", "Study rooms"), ("Group-Work Space", "Group spaces"),
                   ("Computer Lab", "Computer labs"), ("Classroom", "Classrooms"), ("Lecture Hall", "Lecture halls"),
                   ("Specialist Equipment", "Equipment"), ("Academic Support Session", "Support sessions")]


def _room_checklist(resources, chosen, taken, blocked):
    """Tick one room or several. Rooms are grouped by building in folding
    sections (with Select all), type chips and a search narrow the list,
    and the rooms chosen so far show as chips at the top. Each room shows
    whether it is free at the chosen time; booked rooms can still be
    blocked (their bookings are cancelled)."""
    def state(rid):
        if rid in blocked:
            return Span("Already blocked", cls="badge completed", title=blocked[rid])
        if rid in taken:
            return Span("Booked: blocking cancels it", cls="badge pending")
        return Span("Free", cls="badge confirmed")

    def row(r):
        rid, name = str(r["resource_id"]), r["resource_name"]
        code = r["room_code"] if r["room_code"] and r["room_code"] not in name else ""
        return Label(Input(type="checkbox", name="rid", value=rid, checked=rid in chosen, data_name=name),
                     Span(Span(name, cls="rc-name"),
                          Span(" · ".join(x for x in (code, r["resource_type"]) if x), cls="rc-meta"), cls="rc-text"),
                     Span(state(r["resource_id"]), cls="rc-state", data_rid=rid),
                     _info_button(r, label="Room info", cls="rc-info"),
                     cls="rc-row", data_type=r["resource_type"],
                     data_search=f'{name} {r["building"]} {r["room_code"]} {r["resource_type"]}'.lower())

    by_building = {}
    for r in sorted(resources, key=lambda r: (r["building"] or "Other", r["resource_name"])):
        by_building.setdefault(r["building"] or "Other", []).append(r)
    groups = []
    for building, rooms in by_building.items():
        picked = sum(1 for r in rooms if str(r["resource_id"]) in chosen)
        groups.append(Details(
            Summary(Span(building, cls="rc-bname"),
                    Span(f'{len(rooms)} room{"s" if len(rooms) != 1 else ""}', cls="rc-bcount"),
                    Span(f"{picked} chosen" if picked else "", cls="rc-bpicked"),
                    Span(cls="spacer"),
                    Button("Select all", type="button", cls="rc-all"), cls="rc-bhead"),
            Div(*[row(r) for r in rooms], cls="rc-rows"),
            cls="rc-building", open=bool(picked)))
    types_here = {r["resource_type"] for r in resources}
    chips = [Button("All types", type="button", cls="chip rc-type", data_type="", aria_pressed="true")]
    chips += [Button(label, type="button", cls="chip rc-type", data_type=t, aria_pressed="false")
              for t, label in ROOM_TYPE_CHIPS if t in types_here]
    return Div(
        Div(Label("Rooms", _for="rc-search"), Span(f"{len(chosen)} chosen", cls="rc-count muted"), cls="rc-head"),
        Input(type="search", id="rc-search", cls="rp-input", placeholder="Search rooms, buildings or types…",
              aria_label="Search rooms"),
        Div(*chips, cls="rc-types", role="group", aria_label="Room type"),
        Div(Span("Chosen:", cls="muted"), Span(cls="rc-picks"),
            Button("Clear", type="button", cls="rc-clear"), cls="rc-chosen", hidden=not chosen),
        Div(*groups, cls="rc-list"),
        P("No rooms match. Try another type or search.", cls="muted rc-none", hidden=True),
        cls="rc field", style="grid-column:1/-1")


def _block_form(session, v, msg="", kind="error", review=None):
    """The Block a resource page. v: the values so far. review: what the block
    would cancel, shown for the admin to confirm."""
    resources = list_resources(active_only=True)
    first = (_block_dates(v["d"], v["repeat"], v["until"]) or [v["d"]])[0]
    taken = _booked_for(first, v["start"], v["end"])
    blocked = _blocked_for(first, v["start"], v["end"])
    hidden_again = [Hidden(name=k, value=v[k]) for k in ("d", "start", "end", "reason", "details", "repeat", "until")]
    if review:
        rows = [Tr(Td(b["resource_name"]), Td(_pretty_date(b["booking_date"], "%a %d %b")),
                   Td(f'{b["start_time"]}–{b["end_time"]}'), Cell(b["user_name"], b["university_id"]),
                   Td(StatusBadge(b["status"])))
                for b in review]
        people = len({b["user_id"] for b in review})
        card = Card(
            f"This cancels {len(review)} booking{'s' if len(review) != 1 else ''}",
            P(f"{people} {'person has' if people == 1 else 'people have'} booked these times. Blocking cancels "
              f"their bookings and requests; each of them sees why: “Cancelled by an admin: "
              f"{_block_label(v['reason'], v['details'])}”.", cls="muted"),
            DataTable(["Room", "Date", "Time", "Booked by", "Status"], rows),
            Form(*hidden_again, *[Hidden(name="rid", value=r) for r in v["rids"]], Hidden(name="confirm", value="1"),
                 Button(f"Block and cancel {len(review)} booking{'s' if len(review) != 1 else ''}",
                        cls="btn btn-danger"),
                 A("Go back and change it", href=_block_new_url(v), cls="btn btn-ghost", style="margin-left:8px"),
                 method="post", action="/blocks/new", style="margin-top:16px"),
            hint="Nothing has changed yet")
        return Page("Block a resource", *([Alert(msg, kind)] if msg else []), card,
                    subtitle="Check who is affected before you confirm.", active="/blocks", user=current_user(session))
    form = Form(
        Div(
            Field("booking_date", value=v["d"], type="date", min=date.today().isoformat(), label="Date"),
            Field("start_time", value=v["start"], type="time", step=1800, min="00:00", max="23:30",
                  data_future_on="booking_date", label="From"),
            Field("end_time", value=v["end"], type="time", step=1800, min="00:30", max="24:00",
                  data_after="start_time", label="Until"),
            # (no label of its own: it lines up with the time boxes beside it)
            Div(Label("\u00a0", cls="rc-spacer", aria_hidden="true"),
                Button("All day", type="button", id="all-day", cls="btn btn-ghost", data_allday="1"), cls="field"),
            SelectField("reason", list(BLOCK_REASONS), value=v["reason"], label="Reason"),
            Field("details", value=v["details"], label="Details", placeholder="Projector repair, MSc exam",
                  help_text="Needed when the reason is Other. Everyone sees it."),
            SelectField("repeat", BLOCK_REPEATS,
                        value=v["repeat"], label="Repeat"),
            Field("until", value=v["until"], type="date", min=date.today().isoformat(), label="Repeat until"),
            _room_checklist(resources, set(v["rids"]), taken, blocked),
            cls="form-grid block-grid",
        ),
        Button("Continue", cls="btn btn-primary", style="margin-top:18px"),
        A("Cancel", href="/blocks", cls="btn btn-ghost", style="margin-top:18px;margin-left:8px"),
        method="post", action="/blocks/new", id="block-form",
    )
    return Page("Block a resource", *([Alert(msg, kind)] if msg else []),
                Card("Take rooms out of use", form,
                     hint="Nobody can book them during the block. Blocks are not counted as bookings in the reports."),
                subtitle="For maintenance, exams, timetabled teaching or university events.",
                active="/blocks", user=current_user(session))


def _block_new_url(v):
    q = [f"rid={r}" for r in v["rids"]] + [f"{k}={quote_plus(v[k])}" for k in
                                             ("d", "start", "end", "reason", "details", "repeat", "until") if v[k]]
    return "/blocks/new?" + "&".join(q)


@rt("/blocks/new")
def get(req, session, msg: str = "", kind: str = "error"):
    guard = admin_only(session, "/bookings")
    if guard:
        return guard
    qp = req.query_params
    d, at = qp.get("d", ""), qp.get("at", "")
    day = parse_date(d)
    today, start, end = _slot_from(d, at, hours=2) or _default_slot()
    if day and day >= date.today() and not at:
        today = day.isoformat()
    rids = [str(parse_int(x)) for x in qp.getlist("rid") + qp.getlist("resource_id") if parse_int(x)]
    v = {"d": today, "start": qp.get("start") or start, "end": qp.get("end") or end,
         "reason": qp.get("reason") if qp.get("reason") in BLOCK_REASONS else "Maintenance",
         "details": qp.get("details", ""), "repeat": qp.get("repeat", ""), "until": qp.get("until", ""),
         "rids": rids}
    return _block_form(session, v, msg, kind)


@rt("/blocks/new")
async def post(req, session):
    guard = admin_only(session, "/bookings")
    if guard:
        return guard
    f = await req.form()
    v = {"d": (f.get("booking_date") or f.get("d") or "").strip(),
         "start": (f.get("start_time") or f.get("start") or "").strip(),
         "end": (f.get("end_time") or f.get("end") or "").strip(),
         "reason": f.get("reason", ""), "details": (f.get("details") or "").strip()[:120],
         "repeat": f.get("repeat", "") if f.get("repeat") in dict(BLOCK_REPEATS) else "",
         "until": f.get("until", ""),
         "rids": list(dict.fromkeys(str(parse_int(x)) for x in f.getlist("rid") if parse_int(x)))}
    label = _block_label(v["reason"], v["details"])
    by_id = {str(r["resource_id"]): r for r in list_resources(active_only=True)}
    rooms = [by_id[r] for r in v["rids"] if r in by_id]
    days = _block_dates(v["d"], v["repeat"], v["until"])
    err = None
    if not rooms:
        err = "Choose at least one room to block."
    elif len(rooms) > MAX_BLOCK_ROOMS:
        err = f"Block up to {MAX_BLOCK_ROOMS} rooms at once."
    elif v["reason"] not in BLOCK_REASONS:
        err = "Choose a reason for the block."
    elif v["reason"] == "Other" and not v["details"]:
        err = "Say what the block is for: with Other, the details are what everyone sees."
    elif v["repeat"] and not parse_date(v["until"]):
        err = "Choose the date the block repeats until."
    else:
        err = booking_error(v["d"], v["start"], v["end"], label, open_hour=OPEN_HOUR, close_hour=CLOSE_HOUR)
    if err:
        return _block_form(session, v, err)

    end = parse_time(v["end"], end_of_day=True)
    in_way = [b for b in bookings_in_the_way_many([r["resource_id"] for r in rooms], days[0], days[-1],
                                                  v["start"], end) if b["booking_date"] in days]
    already = [b for b in in_way if b["status"] == "blocked"]
    if already:
        listed = "; ".join(f'{b["resource_name"]} {_pretty_date(b["booking_date"], "%a %d %b")} '
                           f'{b["start_time"]}–{b["end_time"]}' for b in already[:4])
        return _block_form(session, v, f"Some of those times are already blocked ({listed}"
                           + (" and more" if len(already) > 4 else "") + "). Edit that block, or choose other times.")
    affected = [b for b in in_way if b["status"] in ("confirmed", "pending")]
    if affected and f.get("confirm") != "1":
        return _block_form(session, v, review=affected)

    me = current_user(session)["user_id"]
    for b in affected:                      # make room: cancel what is booked, with the reason
        confirmed = b["status"] == "confirmed"
        set_booking_status(b["booking_id"], "cancelled" if confirmed else "declined",
                           note=f"Cancelled by an admin: {label}" if confirmed
                           else f"Room taken out of use: {label}")
        log_activity(me, "booking.cancelled" if confirmed else "request.declined",
                     _what(b) + f" · to block it: {label}", booking_id=b["booking_id"])
    made, failed = 0, []
    for r in rooms:
        for day in days:
            if create_booking(r["resource_id"], me, day, v["start"], end, label, status="blocked"):
                made += 1
                log_activity(me, "block.created", f'{r["resource_name"]} · {_pretty_date(day, "%a %d %b")} '
                             f'{v["start"]}–{end} · {label}', resource_id=r["resource_id"])
            else:
                failed.append(f'{r["resource_name"]} {_pretty_date(day, "%a %d %b")}')
    what = (f'{rooms[0]["resource_name"]}' if len(rooms) == 1 else f"{len(rooms)} rooms")
    when = (_pretty_date(days[0]) if len(days) == 1 else
            f'{len(days)} days, {_pretty_date(days[0], "%d %b")} to {_pretty_date(days[-1], "%d %b")}')
    text = (f"{what} blocked {v['start']}–{end}, {when} ({label}). Nobody can book it at that time."
            + (f" {len(affected)} booking{'s' if len(affected) != 1 else ''} cancelled; "
               "the people affected can see why." if affected else "")
            + (f" Couldn't block these (booked a moment ago): {', '.join(failed[:4])}." if failed else ""))
    return go("/blocks", text, "warn" if failed else "ok")


@rt("/blocks/{bid}/edit")
def get(bid: int, session, msg: str = "", kind: str = "error"):
    guard = admin_only(session, "/blocks")
    if guard:
        return guard
    b = get_booking(bid)
    if not b or b["status"] != "blocked":
        return go("/blocks", "That block could not be found.", "error")
    if _has_ended(b):
        return go("/blocks", "That block is over, so it cannot be changed.", "error")
    reason, details = _split_label(b["purpose"])
    form = Form(
        Div(Field("booking_date", value=b["booking_date"], type="date", min=date.today().isoformat(), label="Date"),
            Field("start_time", value=b["start_time"], type="time", step=1800, label="From"),
            Field("end_time", value=_end_of(b), type="time", step=1800, label="Until"),
            SelectField("reason", list(BLOCK_REASONS), value=reason, label="Reason"),
            Field("details", value=details, label="Details", placeholder="Projector repair, MSc exam"),
            cls="form-grid"),
        Button("Save changes", cls="btn btn-primary", style="margin-top:18px"),
        A("Cancel", href="/blocks", cls="btn btn-ghost", style="margin-top:18px;margin-left:8px"),
        method="post", action=f"/blocks/{bid}/edit")
    return Page(f'Edit block: {b["resource_name"]}', *([Alert(msg, kind)] if msg else []),
                Card("Change the time or the reason", form,
                     hint=f'Blocked by {b["user_name"]}'),
                active="/blocks", user=current_user(session))


@rt("/blocks/{bid}/edit")
def post(bid: int, session, booking_date: str = "", start_time: str = "", end_time: str = "",
         reason: str = "", details: str = ""):
    guard = admin_only(session, "/blocks")
    if guard:
        return guard
    b = get_booking(bid)
    if not b or b["status"] != "blocked" or _has_ended(b):
        return go("/blocks", "That block could not be changed.", "error")
    start_time, end_time, details = start_time.strip(), end_time.strip(), details.strip()[:120]
    label = _block_label(reason, details)
    err = ("Choose a reason for the block." if reason not in BLOCK_REASONS else
           "Say what the block is for: with Other, the details are what everyone sees."
           if reason == "Other" and not details else
           booking_error(booking_date, start_time, end_time, label, open_hour=OPEN_HOUR, close_hour=CLOSE_HOUR))
    end = parse_time(end_time, end_of_day=True)
    if not err:
        hit = bookings_in_the_way(b["resource_id"], booking_date.strip(), start_time, end, exclude_id=bid)
        if hit:
            err = (f"The new time overlaps {len(hit)} booking{'s' if len(hit) != 1 else ''} or block"
                   f"{'s' if len(hit) != 1 else ''}. To cancel bookings, make a new block for that time instead.")
    if not err and not update_block(bid, booking_date.strip(), start_time, end, label):
        err = "That time has just been booked by someone else."
    if err:
        return go(f"/blocks/{bid}/edit", err, "error")
    log_activity(current_user(session)["user_id"], "block.changed",
                 f'{b["resource_name"]} · {_pretty_date(booking_date.strip(), "%a %d %b")} {start_time}–{end} · {label}',
                 resource_id=b["resource_id"], booking_id=bid)
    return go("/blocks", f'Block updated: {b["resource_name"]}, {_pretty_date(booking_date.strip())} '
              f"{start_time}–{end} ({label}).")


# ---------------- Availability: a day's list, or the week as a calendar ----------------
# Day: every resource for one date, with its booked slots and free hours.
# Week: a calendar of every booking and block. Everyone sees every
# confirmed booking and block, but only staff and admins see who made a
# booking; students see other people's bookings as "Booked". Requests
# awaiting approval are shown only to the person who made them and to
# admins. Clicking a booking opens its details; clicking an empty slot
# starts a booking (or, for an admin, a block) at that time.
BUILDING_COLOURS = {          # (background, text): one Bauhaus colour per building
    "Library": ("#d6def3", "#14317a"),
    "Engineering": ("#fbd9d4", "#97180f"),
    "Business School": ("#fdedb8", "#6b4f00"),
    "Media Centre": ("#e2dcf5", "#3f2f86"),
}
OTHER_COLOUR = ("#e8e3d9", "#5d584f")       # someone else's booking, seen by a student



def _started_unchecked(b):
    """A confirmed booking that has started but nobody has checked into."""
    if b["status"] != "confirmed" or b.get("checked_in"):
        return False
    now = datetime.now()
    today = now.date().isoformat()
    return b["booking_date"] < today or (b["booking_date"] == today and b["start_time"] < now.strftime("%H:%M"))


def _can_edit(b, user, admin):
    """Whether this person may change this booking: their own (or, for an
    admin, anyone's) confirmed booking or open request that has not started."""
    if b["status"] not in ("confirmed", "pending") or b.get("checked_in"):
        return False
    if not (admin or b["user_id"] == user["user_id"]):
        return False
    now = datetime.now()
    today = now.date().isoformat()
    return b["booking_date"] > today or (b["booking_date"] == today and b["start_time"] > now.strftime("%H:%M"))


def _booking_parts(b, user, staff, admin, back):
    """What this person may see about one booking, and the buttons they may
    use: shared by the week calendar's details and the side panel."""
    mine = b["user_id"] == user["user_id"]
    blocked, pending = b["status"] == "blocked", b["status"] == "pending"
    private = not (mine or staff or blocked)
    rows = [("Where", f'{b["building"]} {b["room_code"]}'.strip() or "—"),
            ("Type", b["resource_type"])]
    if blocked:
        rows.append(("Reason", b["purpose"] or "Out of use"))
    elif private:
        rows.append(("Status", "Booked"))
    else:
        rows += [("Requested by" if pending else "Booked by",
                  "You" if mine else f'{b["user_name"]} ({b["university_id"]})'),
                 ("Purpose", b["purpose"] or "—")] + ([("Class size", f'{b["attendees"]} people')]
                                                      if b.get("attendees") else [])
        if b.get("resource_department") and (admin or mine) and pending:
            rows.append(("Room's department", b["resource_department"]))
        if b["status"] in ("declined", "cancelled") and b.get("decision_note"):
            rows.append(("Why " + b["status"], b["decision_note"]))
        attended = _attendance(b)
        if attended:
            rows.append(("Attendance", attended))

    def act(to, label, style):
        return Form(Button(label, cls=f"btn {style} btn-sm"), method="post",
                    action=f'/bookings/{b["booking_id"]}/status?to={to}&back={quote_plus(back)}')

    buttons = [A("Edit", href=f'/bookings/{b["booking_id"]}/edit?back={quote_plus(back)}', cls="btn btn-ghost btn-sm")
               ] if _can_edit(b, user, admin) else []
    if blocked:
        if admin:
            buttons.append(act("cancelled", "Remove block", "btn-ghost"))
    elif pending:
        if admin:
            buttons += [act("confirmed", "Approve", "btn-primary"), act("declined", "Decline", "btn-danger")]
        elif mine:
            buttons.append(act("cancelled", "Withdraw request", "btn-danger"))
    elif b["status"] == "confirmed" and (mine or admin) and (admin or not _has_ended(b)):
        ended = _has_ended(b)
        if mine and not ended:
            buttons += _attendance_buttons(b, back=back)      # check in / check out, while it is on
        if not b.get("checked_in") and not ended:
            buttons.append(act("cancelled", "Cancel booking", "btn-danger"))
        started = b["booking_date"] < date.today().isoformat() or (
            b["booking_date"] == date.today().isoformat() and b["start_time"] <= datetime.now().strftime("%H:%M"))
        if admin and started:                                # (nothing to complete before it starts)
            buttons.append(act("completed", "Mark completed", "btn-ghost"))
        if admin and _started_unchecked(b):
            buttons.append(Form(Button("Mark no-show", cls="btn btn-danger btn-sm"), method="post",
                                action=f'/bookings/{b["booking_id"]}/noshow?back={quote_plus(back)}'))
    future = (b["booking_date"] > date.today().isoformat() or
              (b["booking_date"] == date.today().isoformat() and b["end_time"] > datetime.now().strftime("%H:%M")))
    if mine and not admin and not future and b["status"] in ("completed", "confirmed", "no_show"):
        buttons.append(_book_again_link(b))
    if b["status"] == "confirmed" and not mine and not admin and future:
        buttons.append(A("Join waitlist", cls="btn btn-primary btn-sm",
                         href=f'/waitlist/join?rid={b["resource_id"]}&d={b["booking_date"]}'
                              f'&start={b["start_time"]}&end={b["end_time"]}&back={quote_plus(back)}'))
    if private:
        note = ("Booked by someone else. Details are private. Join the waitlist to be offered it if it frees up."
                if future else "Booked by someone else. Details are private.")
    elif blocked:
        note = "An admin has taken this resource out of use, so nobody can book it at this time."
    elif pending:
        note = "This is a request. The room isn't held until an admin approves it."
    else:
        note = None
    swatch = BUILDING_COLOURS.get(b["building"], OTHER_COLOUR)[1] if not private else OTHER_COLOUR[1]
    return {"rows": rows, "buttons": buttons, "note": note, "private": private, "blocked": blocked,
            "swatch": "#3a372f" if blocked else swatch}


def _panel_clash(b):
    """For an admin looking at a request: other requests for the same room at
    an overlapping time (approving one rules out the other)."""
    others = [x for x in list_pending() if x["booking_id"] != b["booking_id"]]
    rivals = _request_clashes(others + [b]).get(b["booking_id"])
    if not rivals:
        return None
    return Div(Strong("Clashes with " + " and ".join(r["user_name"] for r in rivals[:2])
                      + (f" and {len(rivals) - 2} more" if len(rivals) > 2 else "")),
               Span(". Approving one rules out the other."), cls="rq-clash ri-clash")


def _calendar_detail(b, user, staff, admin, back):
    """The details for one booking, as a <template> (the page's fallback when
    the side panel cannot load)."""
    parts = _booking_parts(b, user, staff, admin, back)
    rows, buttons, note = parts["rows"], parts["buttons"], parts["note"]
    if not (parts["private"] or parts["blocked"]):
        rows = rows + [("Status", _status_badge(b))]      # (the side panel shows it as a badge instead)
    return Template(
        Div(
            Div(H3(b["resource_name"]),
                Div(f'{_pretty_date(b["booking_date"], "%A %d %B")} · {b["start_time"]}–{b["end_time"]}',
                    cls="cd-when")),
            Button("×", type="button", cls="cd-close", aria_label="Close"),
            cls="cd-head"),
        Dl(*[x for k, v in rows for x in (Dt(k), Dd(v))]),
        P(note, cls="cd-note") if note else None,
        Div(*buttons, cls="cd-actions") if buttons else Div(style="height:14px"),
        id=f'd-{b["booking_id"]}',
    )



# ---------------- The booking side panel ----------------
# Clicking any booked time (dashboard calendar, Book a room's week) opens the
# same slide-in panel as "More info": the booking first (only what this person
# may see, with the actions they may take), then the room and where it is.
def _booking_panel(b, session, back):
    user = current_user(session)
    staff, admin = is_staff(session), is_admin(session)
    parts = _booking_parts(b, user, staff, admin, back)
    r = get_resource(b["resource_id"]) or {}
    features = [f.strip() for f in (r.get("features") or "").split(",") if f.strip()]
    top = (Span("Out of use", cls="badge completed") if parts["blocked"] else
           Span("Booked", cls="badge completed") if parts["private"] else _status_badge(b))
    where = " · ".join(x for x in (b["building"], r.get("floor"), b["room_code"]) if x)
    return Div(
        Div(
            Div(H2(b["resource_name"]),
                Div(f'{_pretty_date(b["booking_date"], "%A %d %B")} · {b["start_time"]}–{b["end_time"]}',
                    cls="ri-where")),
            Button("×", type="button", cls="ri-close", aria_label="Close"),
            cls="ri-head"),
        Div(top, cls="ri-status"),
        P(parts["note"], cls="ri-notes") if parts["note"] else None,
        _panel_clash(b) if admin and b["status"] == "pending" else None,
        # The Where row carries the full place (with the floor), once.
        Dl(*[x for k, v in parts["rows"] for x in (Dt(k), Dd(where or v if k == "Where" else v))], cls="ri-facts"),
        Div(*parts["buttons"], cls="ri-actions") if parts["buttons"] else None,
        Div(H3("The room"),
            P(f'{r.get("capacity", "?")} {"person" if r.get("capacity") == 1 else "people"} · '
              f'{rule_for(b["resource_type"]).summary}', cls="ri-where"),
            Div(*[Span(f, cls="ri-chip") for f in features], cls="ri-chips") if features else None,
            Div(_info_button({"resource_id": b["resource_id"], "resource_name": b["resource_name"]},
                             label="More about this room"), cls="ri-actions", style="margin-top:10px"),
            cls="ri-section"),
        _map_section(b, r.get("floor") or "", show_place=False),
        cls="ri", data_title=b["resource_name"],
    )


@rt("/bookings/{bid}/panel")
def get(bid: int, session, back: str = "/"):
    b = get_booking(bid)
    user = current_user(session)
    # Someone else's request is not public; everything else follows the privacy rules above.
    if not b or (b["status"] == "pending" and b["user_id"] != user["user_id"] and not is_admin(session)):
        return HTMLResponse('<div class="ri"><p class="muted">That booking could not be found.</p></div>',
                            status_code=404)
    return HTMLResponse(to_xml(_booking_panel(b, session, _back(back))))


# ---------------- Book a room: one search, three views ----------------
# Finding and booking used to be spread over four pages (Find a space,
# Availability, Resources, New booking). They are now one page: a single
# search bar (date, time, people, type, building, text) drives three views
# of the same rooms:
#   List  - every matching room, free or booked for your time, best first
#   Day   - each room's booked slots for the chosen date
#   Week  - the calendar: click a booking for details, an empty slot to book
# "Book" then opens a short confirm step with the room and time filled in.
BOOK_VIEWS = {"list": "List", "day": "Day", "week": "Week"}
BOOK_PAGE_SIZE = 25
BOOK_TYPE_ORDER = {"Study Room": 0, "Group-Work Space": 1, "Computer Lab": 2, "Academic Support Session": 3,
                   "Classroom": 4, "Lecture Hall": 5, "Specialist Equipment": 6}


def _book_params(view="list", d="", start="", end="", at="", people="", rtype="", building="", q="",
                 access="", taken="", rid="", week="", hours="", limit=""):
    """Tidy the search from the address bar into one dictionary every view reads."""
    day0, start0, end0 = _default_slot()
    if at and not start:                               # a click on the week calendar
        slot = _slot_from(d, at)
        if slot:
            d, start, end = slot
    d = d if parse_date(d) else (week if parse_date(week) else day0)
    start, end = (start or start0).strip(), (end or end0).strip()
    return {
        "view": view if view in BOOK_VIEWS else "list", "d": d, "start": start, "end": end,
        "people": parse_int(people, default=None, max_val=999), "rtype": rtype.strip(), "building": building.strip(),
        "q": q.strip()[:80], "access": "1" if access else "", "taken": "1" if taken else "",
        "rid": str(parse_int(rid, default="")), "week": week if parse_date(week) else d,
        "hours": "all" if hours == "all" else "", "limit": parse_int(limit, default=BOOK_PAGE_SIZE, max_val=500),
    }


def _book_url(p, **changes):
    """The address of the Book a room page for this search, with some values changed."""
    v = {**p, **changes}
    keys = ("view", "d", "start", "end", "people", "rtype", "building", "q", "access", "taken", "rid", "week",
            "hours")
    parts = [f"{k}={quote_plus(str(v[k]))}" for k in keys if v.get(k) not in (None, "", "None")]
    if v.get("limit") and v["limit"] != BOOK_PAGE_SIZE:
        parts.append(f'limit={v["limit"]}')
    return "/book?" + "&".join(parts)


def _filter_rooms(resources, p):
    """The rooms that match the search's type, building, text, size and access."""
    q = p["q"].lower()
    out = []
    for r in resources:
        if p["rtype"] and r["resource_type"] != p["rtype"]:
            continue
        if p["building"] and r["building"] != p["building"]:
            continue
        if p["access"] and "step-free" not in f'{r.get("features") or ""} {r.get("notes") or ""}'.lower():
            continue
        if q and q not in " ".join(str(x) for x in (r["resource_name"], r["building"], r["room_code"],
                                                     r["resource_type"], r.get("features") or "",
                                                     r.get("notes") or "", r.get("department") or "")).lower():
            continue
        out.append(r)
    return out


def _confirm_url(r, p):
    """The short confirm step for this room and the search's time."""
    url = f'/bookings/new?resource_id={r["resource_id"]}&d={p["d"]}&at={p["start"]}&until={p["end"]}'
    return url + (f'&people={p["people"]}' if p.get("people") else "")


def _book_page(session, user, *blocks):
    """The page frame for all three views. Admins search rooms to block
    them, not to book them, so their page is called Find a room."""
    if is_admin(session):
        return Page("Find a room", *blocks, active="/book", user=user,
                    subtitle="Search rooms and times, then block one that needs to be kept free.")
    return Page("Book a room", *blocks, active="/book", user=user,
                subtitle="Search once, then see the list, the day or the week.")


def _room_icon(r):
    return Span(r["icon"], cls="rp-icon", aria_hidden="true")


def _room_order(r):
    """Rooms people book most first, equipment last, then by name."""
    return BOOK_TYPE_ORDER.get(r["resource_type"], 9), r["resource_name"]


def _room_select(rooms, rid):
    """Week view: the one room to show, grouped by building."""
    by_building = {}
    for r in sorted(rooms, key=lambda r: r["resource_name"]):
        by_building.setdefault(r["building"] or "Other", []).append(r)
    opts = [Option("Choose a room…", value="", selected=not rid)]
    for building, rs in sorted(by_building.items()):
        opts.append(Optgroup(*[Option(r["resource_name"], value=str(r["resource_id"]),
                                      selected=str(r["resource_id"]) == rid) for r in rs], label=building))
    return Div(Label("Room", _for="rid"), Select(*opts, name="rid", id="rid"), cls="field room")


def _book_header(session, p, resources, week_rooms=()):
    """Tabs for the three views and the search card they share, laid out like
    Rooms and Block a resource: When at the top, then one search box with
    toggle chips beside it and the room-type chips under it."""
    view = p["view"]
    week = view == "week"
    timed = view == "list"
    tabs = Div(*[A(label, href=_book_url(p, view=v, limit=BOOK_PAGE_SIZE),
                   aria_current="true" if v == view else None) for v, label in BOOK_VIEWS.items()],
               cls="cal-toggle", role="group", aria_label="View")
    when = [
        Field("d", value=p["d"], type="date", label="Week of" if week else "Date",
              min=date.today().isoformat() if timed else None),
        Field("start", value=p["start"], type="time", step=1800, label="From", data_future_on="d") if timed else None,
        Field("end", value=p["end"], type="time", step=1800, label="Until", data_after="start") if timed else None,
        _room_select(week_rooms, p["rid"]) if week else None,
        None if week else Field("people", value=str(p["people"] or ""), type="number", min=1, max=999,
                                label="People", placeholder="Any"),
        Div(Button("Search", cls="btn btn-primary"), A("Clear", href=f"/book?view={view}", cls="btn btn-ghost"),
            cls="book-actions"),
    ]
    quick = Div(
        Span("Quick:", cls="bq-label"),
        *[Button(label, type="button", cls="chip", data_preset=key) for key, label in
          (("now", "Now"), ("hour", "In 1 hour"), ("afternoon", "This afternoon"), ("tomorrow", "Tomorrow 10:00"))],
        Span("For:", cls="bq-label"),
        *[Button(label, type="button", cls="chip", data_duration=str(mins),
                 aria_current="true" if minutes_between(p["start"], p["end"]) == mins else None)
          for mins, label in ((30, "30 min"), (60, "1 hour"), (120, "2 hours"), (180, "3 hours"))],
        cls="book-quick") if timed else None

    def toggle(name, label, on):
        return Label(Input(type="checkbox", name=name, value="1", checked=bool(on), cls="bk-auto"), label,
                     cls="feat-chip bk-toggle")
    types_here = {r["resource_type"] for r in resources}
    chips = [Label(Input(type="radio", name="rtype", value="", checked=not p["rtype"], cls="bk-auto"), "All types",
                   cls="feat-chip")]
    chips += [Label(Input(type="radio", name="rtype", value=t, checked=p["rtype"] == t, cls="bk-auto"), label,
                    cls="feat-chip") for t, label in ROOM_TYPE_CHIPS if t in types_here]
    form = Form(
        Hidden(name="view", value=view),
        Hidden(name="building", value=p["building"]) if p["building"] else None,
        Div(Div(H4("When" if not week else "Which week"),
                Span("Add how many people to see the best fit first", cls="muted") if timed else None,
                cls="rf-head"),
            Div(*[f for f in when if f is not None], cls=f"book-when {view}"),
            quick, cls="rf-section"),
        Div(Div(H4("Rooms"), Span(cls="bk-count muted"), cls="rf-head"),
            Div(Input(type="search", name="q", id="q", value=p["q"], cls="rp-input",
                      placeholder="Search rooms, buildings, codes or equipment…", aria_label="Search rooms"),
                toggle("access", "Step-free only", p["access"]),
                toggle("taken", "Show booked too", p["taken"]) if timed else None,
                cls="rm-searchrow"),
            Div(*chips, cls="feat-chips", role="radiogroup", aria_label="Room type"),
            cls="rf-section"),
        method="get", action="/book", cls="book-form room-search", id="book-form",
    )
    return [tabs, Div(form, cls="card book-card")]


def _by_building(items, key=lambda x: x):
    """[(building, [items])] keeping the order the items came in, so the
    building with the best match comes first."""
    groups = {}
    for it in items:
        groups.setdefault(key(it)["building"] or "Other", []).append(it)
    return list(groups.items())


def _book_again(user, resources):
    """The rooms this person books most, as one-tap shortcuts."""
    from collections import Counter
    history = list_bookings(upcoming=None, user_id=user["user_id"], limit=60)
    counts = Counter(b["resource_id"] for b in history if b["status"] in ("confirmed", "completed"))
    by_id = {r["resource_id"]: r for r in resources}
    return [by_id[rid] for rid, _ in counts.most_common(4) if rid in by_id][:3]


def _room_chip(r, href):
    return A(Span(r["icon"], cls="chip-icon", aria_hidden="true"), r["resource_name"], href=href, cls="chip")


def _show_more(p, total, shown):
    if total <= shown:
        return None
    return A(f"Show {min(BOOK_PAGE_SIZE, total - shown)} more", href=_book_url(p, limit=p["limit"] + BOOK_PAGE_SIZE),
             cls="rp-more", style="display:block;text-align:center;text-decoration:none")


def _book_list(session, p, msg="", kind="info"):
    user = current_user(session)
    staff, admin = is_staff(session), is_admin(session)
    everything = _bookable(list_resources(active_only=True), user["role"])
    rooms = _filter_rooms(everything, p)
    blocks = [Alert(msg, kind)] if msg else []
    blocks += _book_header(session, p, everything)
    n = p["people"] or 1
    err = booking_error(p["d"], p["start"], p["end"], open_hour=OPEN_HOUR, close_hour=CLOSE_HOUR)
    if not admin:
        again = _book_again(user, everything)
        if again:
            blocks.append(Div(Span("Book again:", cls="bq-label"),
                              *[_room_chip(r, _confirm_url(r, p)) for r in again], cls="book-again"))
    if err:
        blocks.append(Alert(err, "error"))
        return _book_page(session, user, *blocks)

    got = _together(taken=lambda: booked_resource_ids(p["d"], p["start"], p["end"]),
                    blocked=lambda: blocked_resources(p["d"], p["start"], p["end"]))
    slots = slots_on(p["d"])
    dept = _department(session)
    free, busy = [], []
    left_out = {"too small": 0, "closed or too long then": 0, "already booked": 0}
    for r in rooms:
        rid, rule = r["resource_id"], rule_for(r["resource_type"])
        if r["capacity"] < n:
            left_out["too small"] += 1
            continue
        problem = None if admin else slot_problem(rule, p["start"], p["end"])
        if rid in got["blocked"]:
            busy.append((r, "Out of use", got["blocked"][rid]))
        elif rid in got["taken"]:
            until = max((s["end_time"] for s in slots.get(rid, [])
                         if s["start_time"] < p["end"] and s["end_time"] > p["start"]), default="")
            busy.append((r, "Booked", f"until {until}" if until else ""))
            left_out["already booked"] += 1
        elif problem:
            left_out["closed or too long then"] += 1
            busy.append((r, problem, ""))
        else:
            nxt = min((s["start_time"] for s in slots.get(rid, []) if s["start_time"] >= p["end"]), default=None)
            closes = None if rule.always_open else f"{rule.close_hour:02d}:00"
            free.append((r, f"Free until {nxt}" if nxt else (f"Free until {closes}" if closes
                                                             else "Free for the rest of the day")))
    if p["people"]:
        # A group size was given: the smallest room that fits comes first.
        order = {r["resource_id"]: i for i, r in
                 enumerate(rank_spaces([r for r, _ in free], n, p["building"], None if admin else dept))}
        free.sort(key=lambda x: order.get(x[0]["resource_id"], 0))
    else:
        # No size given: rooms people book most first, equipment last, then your
        # own department, the preferred building and the name.
        free.sort(key=lambda x: (BOOK_TYPE_ORDER.get(x[0]["resource_type"], 9),
                                 not admin and outside_department(dept, x[0]["department"]),
                                 bool(p["building"]) and x[0]["building"] != p["building"],
                                 x[0]["resource_name"]))
    need_ok = sum(1 for r, _ in free if not admin and outside_department(dept, r["department"]))

    def row(r, state, note, is_free, best=False):
        rule = rule_for(r["resource_type"])
        needs = not admin and outside_department(dept, r["department"])
        if admin:
            act = A("Block", href=f'/blocks/new?resource_id={r["resource_id"]}&d={p["d"]}&at={p["start"]}',
                    cls="btn btn-ghost btn-sm")
        elif is_free:
            act = A("Request" if needs else "Book", href=_confirm_url(r, p),
                    cls="btn btn-primary btn-sm" if best or not needs else "btn btn-ghost btn-sm")
        elif state == "Booked":
            act = A("Join waitlist", cls="btn btn-ghost btn-sm",
                    href=f'/waitlist/join?rid={r["resource_id"]}&d={p["d"]}&start={p["start"]}&end={p["end"]}'
                         f'&back=/waitlist')
        else:
            act = None
        name = r["resource_name"]
        code = r["room_code"] if r["room_code"] and r["room_code"] not in name else ""
        meta = " · ".join(x for x in (code, r.get("floor"), r["resource_type"], rule.hours_text) if x) \
            + (" · staff only" if rule.staff_only else "")
        if is_free:
            status = Div(note, cls="bk-note")
        else:
            status = Span(f"{state} {note}".strip(), cls="badge " + ("cancelled" if state == "Booked" else "completed"))
        return Div(
            _room_icon(r),
            Div(Div(name, Span("Best match", cls="badge confirmed bm") if best else None, cls="rc-name"),
                Div(meta, cls="rc-meta"),
                Div(f'Needs approval · {r["department"]}', cls="rc-meta bk-approval") if needs else None),
            Span(f'{r["capacity"]} seat{"s" if r["capacity"] != 1 else ""}', cls="rm-seats"),
            status,
            Div(_info_button(r, label="Info"), act, cls="rm-acts"),
            cls="bk-row" + (" best" if best else "") + ("" if is_free else " busy"))

    ordered = [(r, "Free", note, True, i == 0 and bool(p["people"])) for i, (r, note) in enumerate(free)]
    if p["taken"]:
        ordered += [(r, state, note, False, False) for r, state, note in busy]
    in_building = {}
    for r in rooms:
        in_building[r["building"] or "Other"] = in_building.get(r["building"] or "Other", 0) + 1
    groups = []
    for i, (building, items) in enumerate(_by_building(ordered, key=lambda x: x[0])):
        n_free = sum(1 for x in items if x[3])
        groups.append(Details(
            Summary(Span(building, cls="rc-bname"),
                    Span(f"{n_free} free of {in_building.get(building, n_free)}", cls="rc-bcount"), cls="rc-bhead"),
            Div(*[row(*x) for x in items], cls="rc-rows"),
            cls="rc-building", open=i < 2 or len(ordered) <= 12))
    when = f'{_pretty_date(p["d"], "%A %d %B")}, {p["start"]}–{p["end"]}'
    summary = (f"{len(free)} free" + (f" · {need_ok} need approval" if need_ok else "")
               + (f" · for {n} {'person' if n == 1 else 'people'}" if p["people"] else ""))
    why = ", ".join(f"{v} {k}" for k, v in left_out.items() if v)
    suggestions = None
    if not free:
        def later(h):
            s, e = minutes_between("00:00", p["start"]) + h * 60, minutes_between("00:00", p["end"]) + h * 60
            if e > 24 * 60:
                return None
            return A(f'{h} hour{"s" if h != 1 else ""} later', cls="chip",
                     href=_book_url(p, start=f"{s // 60:02d}:{s % 60:02d}", end=f"{e // 60:02d}:{e % 60:02d}"))
        tomorrow = (parse_date(p["d"]) + timedelta(days=1)).isoformat()
        suggestions = Div(Span("Nothing free then. Try:", cls="bq-label"), later(1), later(2),
                          A("Same time tomorrow", href=_book_url(p, d=tomorrow), cls="chip"), cls="book-again")
    blocks.append(Card(
        f"{summary} · {when}",
        suggestions,
        Div(*groups, cls="rc-list bl-list rc") if groups else P("No rooms match. Try fewer filters.", cls="muted"),
        P(f"Left out: {why}." + ("" if p["taken"] else " "),
          A("Show booked too", href=_book_url(p, taken="1")) if not p["taken"] and left_out["already booked"]
          else None, cls="cal-more") if why else None,
        hint=("Smallest room that fits first; your own department's before others" if p["people"]
              else "Grouped by building")))
    return _book_page(session, user, *blocks)


def _mins_of(t, end=False):
    """'09:30' -> 570. An end time of 00:00 or 24:00 is midnight at the end of the day."""
    m = minutes_between("00:00", t)
    return 1440 if end and m == 0 else m


def _hm(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def _first_free(slots, rule, d, length=60, now=None):
    """The first half-hour start on day d when the room is free for `length`
    minutes, within its opening hours and not already past. None if full."""
    now = now or datetime.now()
    lo, hi = rule.open_hour * 60, rule.close_hour * 60
    if d == now.date().isoformat():
        lo = max(lo, -(-(now.hour * 60 + now.minute) // 30) * 30)
    taken = [(_mins_of(s["start_time"]), _mins_of(s["end_time"], end=True)) for s in slots]
    for start in range(lo, hi - min(length, hi - lo) + 1, 30):
        end = min(start + length, hi)
        if end > start and all(end <= a or start >= b for a, b in taken):
            return _hm(start), _hm(end)
    return None


def _day_bar(slots, rule, staff, uid, d):
    """One room's day as a bar across its opening hours: free in blue,
    booked in grey, yours in black, out of use striped, and a line at now."""
    lo, hi = rule.open_hour * 60, rule.close_hour * 60
    span = max(hi - lo, 1)
    pct = lambda m: max(0.0, min(100.0, (m - lo) / span * 100))
    segs, words = [], []
    for s in slots:
        a, b = _mins_of(s["start_time"]), _mins_of(s["end_time"], end=True)
        mine = str(s.get("user_id")) == str(uid)
        who = ("Out of use" + (f': {s["purpose"]}' if s.get("purpose") else "") if s.get("blocked")
               else "You" if mine else s["user_name"] if staff else "Booked")
        label = f'{s["start_time"]}–{s["end_time"]} {who}'
        words.append(label)
        segs.append(Span(cls="dseg" + (" blocked" if s.get("blocked") else " mine" if mine else ""),
                         style=f"left:{pct(a):.2f}%;width:{pct(b) - pct(a):.2f}%", title=label))
    now = datetime.now()
    if d == now.date().isoformat() and lo <= now.hour * 60 + now.minute < hi:
        segs.append(I(cls="dnow", style=f"left:{pct(now.hour * 60 + now.minute):.2f}%"))
    used = sum(min(_mins_of(s["end_time"], end=True), hi) - max(_mins_of(s["start_time"]), lo) for s in slots)
    left = round(max(span - used, 0) / 30) / 2          # to the half hour
    text = (" · ".join(words) + f' · {left:g} hour{"s" if left != 1 else ""} free') if slots else (
        "Free all day" if rule.always_open else f"Free {rule.hours_text}")
    return Div(Div(Span(_hm(lo)), Div(*segs, cls="dbar", role="img", aria_label=text),
                   Span("24:00" if hi >= 1440 else _hm(hi)), cls="dbar-wrap"),
               Div(text, cls="dbar-text"))


def _book_day(session, p):
    user = current_user(session)
    staff, admin = is_staff(session), is_admin(session)
    everything = list_resources(active_only=True)
    # Students cannot book the staff-only teaching spaces, so they are left out.
    bookable = everything if admin else _bookable(everything, user["role"])
    hidden = len(everything) - len(bookable)
    rooms = sorted((r for r in _filter_rooms(bookable, p) if r["capacity"] >= (p["people"] or 1)), key=_room_order)
    d = p["d"]
    booked = slots_on(d)                        # one query for every resource's slots
    rows = []
    for r in rooms[:p["limit"]]:
        slots = booked.get(r["resource_id"], [])
        rule = rule_for(r["resource_type"])
        where = " · ".join(x for x in (r["building"], r["room_code"]) if x)
        if admin:
            act = A("Block", href=f'/blocks/new?resource_id={r["resource_id"]}&d={d}', cls="btn btn-ghost btn-sm")
        elif rule.staff_only and not staff:
            act = Span("Staff only", cls="badge completed")
        else:
            first = _first_free(slots, rule, d)
            act = (A("Book", href=_confirm_url(r, {**p, "start": first[0], "end": first[1]}),
                     cls="btn btn-primary btn-sm", title=f"Starts at the first free hour, {first[0]}")
                   if first else Span("Full", cls="badge cancelled"))
        rows.append(Tr(
            Td(Div(_room_icon(r), Div(Div(r["resource_name"], cls="cell-main"), Div(where, cls="cell-sub")),
                   cls="day-room")),
            Td(_day_bar(slots, rule, staff, user["user_id"], d)),
            # The buttons sit in a flex row INSIDE the cell: making the cell itself
            # a flex box takes it out of the table layout and breaks the row lines.
            Td(Div(_info_button(r, label="Info"),
                   A("Week", href=_book_url(p, view="week", rid=str(r["resource_id"]), week=d),
                     cls="btn btn-ghost btn-sm"),
                   act, cls="row-actions", style="flex-wrap:nowrap;justify-content:flex-end")),
        ))
    legend = Div(Span(I(cls="lg-free"), "Free"), Span(I(cls="lg-booked"), "Booked"),
                 Span(I(cls="lg-mine"), "Yours"), Span(I(cls="lg-blocked"), "Out of use"),
                 Span(I(cls="lg-now"), "Now") if d == date.today().isoformat() else None,
                 cls="wcal-legend")
    pretty = _pretty_date(d, "%A %d %B %Y")
    return _book_page(
        session, user, *_book_header(session, p, bookable),
        Card(f"{len(rooms)} room{'s' if len(rooms) != 1 else ''} on {pretty}",
             DataTable(["Room", "Opening hours today" if d == date.today().isoformat() else "Opening hours", ""],
                       rows, empty_msg="No rooms match. Try fewer filters."),
             _show_more(p, len(rooms), len(rows)),
             legend,
             P(f"{hidden} lecture halls and classrooms are for staff only, so they are not shown.", cls="cal-more")
             if hidden and not admin else None,
             hint="Book starts at the room's first free hour; you can change it on the next step"
             if not admin else None),
    )


def _book_week(session, p, msg="", kind="info"):
    user = current_user(session)
    staff, admin = is_staff(session), is_admin(session)
    today = date.today()
    monday = parse_date(p["week"]) or parse_date(p["d"]) or today
    monday -= timedelta(days=monday.weekday())
    days = [monday + timedelta(days=i) for i in range(7)]

    got = _together(resources=lambda: list_resources(active_only=True),
                    rows=lambda: bookings_between(days[0].isoformat(), days[-1].isoformat()))
    resources = got["resources"]
    bookable = resources if admin else _bookable(resources, user["role"])
    pickable = sorted(_filter_rooms(bookable, p), key=_room_order)
    # One room at a time: every room at once is too crowded to read.
    chosen = next((r for r in resources if str(r["resource_id"]) == p["rid"]), None)
    if chosen and chosen not in pickable and (p["rtype"] or p["building"] or p["q"] or p["access"]):
        chosen = pickable[0] if pickable else None          # the search changed: follow it
    if not chosen and not p["rid"] and not admin:
        again = _book_again(user, pickable)                 # start on the room you book most
        chosen = again[0] if again else None
    options = pickable + ([chosen] if chosen and chosen not in pickable else [])
    p = {**p, "rid": str(chosen["resource_id"]) if chosen else ""}
    blocks = ([Alert(msg, kind)] if msg else []) + _book_header(session, p, bookable, week_rooms=options)

    if not chosen:
        start = (_book_again(user, pickable) if not admin else []) or pickable[:6]
        blocks.append(Card(
            "Choose a room to see its week",
            P("Pick one in Room above, or start with one of these:", cls="muted") if start else
            P("No rooms match. Try fewer filters.", cls="muted"),
            Div(*[_room_chip(r, _book_url(p, view="week", rid=str(r["resource_id"]), week=monday.isoformat()))
                  for r in start[:6]], cls="book-again", style="margin:0")))
        return _book_page(session, user, *blocks)

    full = p["hours"] == "all"
    here = _book_url(p, view="week", week=monday.isoformat())
    events, details = [], []
    for b in got["rows"]:
        if b["resource_id"] != chosen["resource_id"]:
            continue
        mine = b["user_id"] == user["user_id"]
        if b["status"] == "pending" and not (mine or admin):
            continue                                    # someone else's request is not public
        day = (date.fromisoformat(b["booking_date"]) - monday).days
        blocked = b["status"] == "blocked"
        private = not (mine or staff or blocked)
        colours = OTHER_COLOUR if private else BUILDING_COLOURS.get(b["building"], OTHER_COLOUR)
        who = ("Out of use" if blocked else "Booked" if private else "You" if mine else b["user_name"])
        cls = " ".join(x for x in ("mine" if mine and not blocked else "",
                                   "pending" if b["status"] == "pending" else "",
                                   "blocked" if blocked else "",
                                   "over" if b["status"] in ("completed", "no_show") else "") if x)
        events.append({
            "day": day, "start": minutes_between("00:00", b["start_time"]),
            "end": minutes_between("00:00", b["end_time"]) or 1440,
            # One room, so each entry says who has it (or why it is out of use).
            "title": who + (" (request)" if b["status"] == "pending" else ""),
            "sub": f'{b["start_time"]}–{b["end_time"]}',
            "colours": colours, "cls": cls, "detail": f'd-{b["booking_id"]}',
            "tip": f'{b["resource_name"]}, {b["start_time"]}–{b["end_time"]}: {who}',
            # Clicking it opens the side panel (the <template> is the fallback).
            "panel": f'/bookings/{b["booking_id"]}/panel?back={quote_plus(here)}',
        })
        details.append(_calendar_detail(b, user, staff, admin, here))

    # Compact by default: the room's opening hours, or 08:00-20:00 if always open.
    rule = rule_for(chosen["resource_type"])
    closed = (rule.open_hour, rule.close_hour)
    first, last = (8, 20) if rule.always_open else (rule.open_hour, rule.close_hour)
    if full:
        first, last = 0, 24
    timed = [e for e in events if e["end"] - e["start"] < 12 * 60]
    outside = sum(1 for e in timed if e["start"] < first * 60 or e["end"] > last * 60)

    # An empty slot: admins block it; everyone else books it.
    new_url = (f'/blocks/new?resource_id={chosen["resource_id"]}' if admin
               else f'/bookings/new?resource_id={chosen["resource_id"]}')
    now = datetime.now()

    def week_link(label, d):
        return A(label, href=_book_url(p, view="week", week=d.isoformat(), d=d.isoformat()),
                 cls="btn btn-ghost btn-sm")

    title = f'{days[0].strftime("%d %b")} – {days[-1].strftime("%d %b %Y")}'
    hours_link = _book_url(p, view="week", week=monday.isoformat(), hours="" if full else "all")
    bar = Div(H2(title), Span(cls="spacer"),
              week_link("← Previous", monday - timedelta(days=7)), week_link("This week", today),
              week_link("Next →", monday + timedelta(days=7)),
              A("Opening hours" if full else "All 24 hours", href=hours_link, cls="btn btn-ghost btn-sm"),
              cls="cal-bar")
    more = (P(f"{outside} booking{'s' if outside != 1 else ''} this week fall outside "
              f"{first:02d}:00–{last:02d}:00. ", A("Show all 24 hours", href=hours_link), cls="cal-more")
            if outside and not full else None)
    swatch = BUILDING_COLOURS.get(chosen["building"], OTHER_COLOUR)
    legend = Div(Span(I(style=f"background:{OTHER_COLOUR[0]}"), "Booked"),
                 Span(I(style="background:repeating-linear-gradient(135deg,#e4ded2 0 3px,#f3efe7 3px 6px)"),
                      "Out of use"),
                 Span("Click a booking for details · click an empty slot to " + ("block it" if admin else "book it"),
                      cls="lg-tip"),
                 cls="wcal-legend")
    where = " · ".join(x for x in (chosen["building"], chosen.get("floor"), chosen["room_code"]) if x)
    room = Div(_room_icon(chosen),
               Div(f'{where} · {chosen["capacity"]} {"person" if chosen["capacity"] == 1 else "people"} · '
                   f'{rule.summary}', cls="bl-meta"),
               Div(_info_button(chosen, label="Info"), cls="row-actions", style="margin-left:auto"),
               cls="book-room wk-room")
    blocks.append(Card(
        chosen["resource_name"], room, bar,
        WeekCalendar(days, first, last, events, today=today,
                     now_minutes=now.hour * 60 + now.minute, closed=closed, new_url=new_url),
        more, legend))
    return _book_page(session, user, *blocks, *details, CalendarDialog())


@rt("/book")
def get(session, view: str = "list", d: str = "", start: str = "", end: str = "", at: str = "", people: str = "",
        rtype: str = "", building: str = "", q: str = "", access: str = "", taken: str = "", rid: str = "",
        week: str = "", hours: str = "", limit: str = "", msg: str = "", kind: str = "info"):
    _sweep_no_shows()
    p = _book_params(view, d, start, end, at, people, rtype, building, q, access, taken, rid, week, hours, limit)
    if p["view"] == "week":
        return _book_week(session, p, msg, kind)
    if p["view"] == "day":
        return _book_day(session, p)
    return _book_list(session, p, msg, kind)


# The pages this replaced: old links and bookmarks still work.
@rt("/find")
def get(req):
    q = req.url.query
    return RedirectResponse("/book?view=list" + (f"&{q}" if q else ""), status_code=303)


@rt("/availability")
def get(req):
    q = req.url.query
    return RedirectResponse("/book?" + (q if "view=" in q else "view=day" + (f"&{q}" if q else "")), status_code=303)


@rt("/calendar")
def get(req):
    q = req.url.query
    return RedirectResponse("/book?view=week" + (f"&{q}" if q else ""), status_code=303)


# ---------------- Help and privacy ----------------
# How booking works, and what happens to people's data: the stakeholder's
# "privacy preservation" criterion, in plain words. Readable before signing in.
# Every number on it comes from the settings the app itself uses, so it
# cannot drift out of step with the rules.
HELP_UPDATED = "3 December 2026"


@rt("/help")
def get(session):
    user = current_user(session)
    role = user["role"] if user else None

    def hours(n):
        return f"{n:g} hour{'' if n == 1 else 's'}"
    rules = [Tr(Td(name), Td(r.hours_text), Td(hours(r.max_hours)),
                Td("Once" if r.per_day == 1 else f"{r.per_day} times"),
                Td(f"Up to {r.max_days_ahead // 7} weeks ahead" if r.max_days_ahead else "Any time"),
                Td("Staff only, with the class size" if r.staff_only else "Everyone"))
             for name, r in TYPE_RULES.items()]
    who = [
        ("That a room is booked at a time", "Everyone's", "Everyone's", "Everyone's"),
        ("Who booked it, and why", "Their own only", "Everyone's", "Everyone's"),
        ("Requests waiting for approval", "Their own only", "Their own; senior staff also see their department's rooms", "Everyone's"),
        ("Who is waiting for a room", "Their own places only", "Their own; senior staff also see their department's rooms", "Everyone's"),
        ("Why a room is out of use", "Everyone's", "Everyone's", "Everyone's"),
        ("The screen by the room", "Free or in use, never who booked it", "The same", "The same"),
        ("Reports and the activity log", "No", "No", "Yes"),
    ]
    stored = [
        ("Your name, university ID, department and course", "To show who a booking belongs to and apply "
         "department rules", "While you have an account"),
        ("Your bookings and requests: room, time, purpose, check-in and check-out times, class size",
         "To run the booking and stop double-booking", "While you have an account"),
        ("Why a request was declined or a booking cancelled by an admin", "So you know why", "With the booking"),
        ("Your waitlist places", "To offer you a room that frees up", "With your account"),
        ("Activity log entries (bookings, decisions, blocks, downloads)", "So decisions can be checked, admins' "
         f"included", f"{KEEP_ACTIVITY_DAYS // 365} year"),
        ("Sign-ins, including failed ones (email partly hidden, never the password)",
         "To spot password guessing", f"{KEEP_SIGNINS_DAYS} days"),
    ]
    # One short name per section, used both for the jump links and as the section's title.
    sections = [
        ("booking", "Booking a room"), ("approval", "Approval"), ("checking-in", "Checking in"),
        ("changes", "Changes"), ("waitlist", "Waitlist"), ("signing-in", "Signing in"), ("privacy", "Privacy"),
    ]
    title = dict(sections)
    if role in ("staff", "admin"):
        sections.insert(0, ("your-role", "For staff" if role == "staff" else "For admins"))

    def section(anchor, title, *body):
        return Div(Card(title, *body), id=anchor, cls="help-section")

    role_card = None
    if role == "staff":
        role_card = section("your-role", "For staff",
            Ul(Li("Lecture halls and classrooms are for teaching: only staff can book them, up to 12 weeks ahead, "
                  "and you give the class size, which must fit the room."),
               Li("My bookings has a Mine / Everyone switch: Everyone shows who has a room, read only."),
               Li("Your calendar's Filters can show your department's rooms or all of campus, to look at only."),
               Li("Senior staff look after their department's rooms and equipment: requests for them appear on "
                  "the dashboard and on Requests, to approve or decline with a reason the person sees, and "
                  "Waitlist shows who is queuing for them.") if is_senior(session) else None,
               cls="help-list"))
    elif role == "admin":
        role_card = section("your-role", "For admins",
            Ul(Li("Admins do not book rooms. To keep a room free, use Block a resource: one room or several, once "
                  "or repeating. If people have booked those times you see who first, and they are told why."),
               Li("Requests: approve or decline with a reason the person sees. Undecided requests close when "
                  "their slot starts."),
               Li("Rooms: add, edit or close a room. Closing a room with bookings asks first, then cancels them "
                  "with the reason."),
               Li("Each room's door screen (the changing check-in code) opens from Display on the Rooms page; "
                  "open it once on the screen by the room."),
               Li("The activity log records everyone's actions, yours included; Security shows failed sign-ins "
                  "and wrong room codes."), cls="help-list"))

    return Page(
        "Help and privacy",
        Nav(*[A(t, href=f"#{a}", cls="chip") for a, t in sections], cls="help-toc", aria_label="On this page"),
        role_card,
        section("booking", title["booking"],
                Ul(Li("Use ", A("Book a room", href="/book"), ": search by time and group size, pick a room type, "
                      "then choose Book. Rooms are grouped by building, and the smallest room that fits comes first."),
                   Li("Need step-free access? Choose Step-free only on Book a room. Each room's Info panel says "
                      "how to get there and what it has, such as a hearing loop."),
                   Li("You can change or cancel your own booking until it starts: open it in My bookings."),
                   Li("Each kind of room has its own rules, shown on every room:"), cls="help-list"),
                Div(DataTable(["Type", "Open", "Longest booking", "Times a day", "How far ahead", "Who can book"],
                              rules), cls="help-rules")),
        section("approval", title["approval"],
                Ul(Li("Holding two rooms at the same time, or booking a room that belongs to another department, "
                      "sends a request instead of booking straight away."),
                   Li("An admin decides requests. For a room or equipment that belongs to a department, "
                      "senior staff in that department can approve or decline the request too."),
                   Li("Open to everyone: rooms owned by " + " and ".join(SHARED_DEPARTMENTS) + ". Other "
                      "departments' rooms need approval unless they are yours."),
                   Li("Say why in Purpose. A request does not hold the room until it is approved."),
                   Li(f"You can have up to {MAX_PENDING_REQUESTS} requests waiting at once."), cls="help-list")),
        section("checking-in", title["checking-in"],
                Ul(Li("Check in with the 4-digit code on the screen by the room. It changes every 20 seconds, "
                      "so it shows you are really there. It checks you in as soon as you type the 4th digit."),
                   Li(f"You can check in up to {CHECK_IN_EARLY} minutes early if the room is free."),
                   Li(f"Check in within {NO_SHOW_AFTER} minutes of the start (the check-in page shows the time), or "
                      "the booking is released as a no-show so someone else can use the room."),
                   Li(f"After {CHECKIN_TRIES} wrong codes, check-in pauses for {CHECKIN_LOCKOUT // 60} minutes; "
                      "staff at the desk can check you in."),
                   Li("Leaving early? Check out, and the rest of your time is freed for others."), cls="help-list")),
        section("changes", title["changes"],
                Ul(Li("An admin may need a room for maintenance, an exam or an event, or may close a room. If that "
                      "affects your booking it is cancelled, and My bookings shows why (for example "
                      "“Cancelled by an admin: Maintenance”)."),
                   Li("A declined request shows the reason the admin gave."),
                   Li("A request nobody decides before its slot starts closes as “Not decided in time”."),
                   cls="help-list")),
        section("waitlist", title["waitlist"],
                Ul(Li("If a room is taken, join its waitlist. If it frees up, the first person waiting is offered "
                      f"it and has {OFFER_MINUTES} minutes to claim it. The offer appears at the top of every page, "
                      "with a countdown."),
                   Li("If you already have something at that time, you can claim it as a request instead."),
                   Li(f"You can wait for up to {MAX_WAITS} slots at once."), cls="help-list")),
        section("signing-in", title["signing-in"],
                Ul(Li(f"You are signed out after {IDLE_MINUTES} minutes of inactivity, so a shared computer is not "
                      "left signed in."),
                   Li(f"After {SIGNIN_TRIES} wrong passwords for an email, sign-in pauses for "
                      f"{SIGNIN_WINDOW // 60} minutes."),
                   Li("Forgot your password? Accounts are issued by the university, so Learning Resources resets "
                      "it: ask at the Library help desk with your university ID. Nobody will ever email you a link "
                      "asking for your password."), cls="help-list")),
        section("privacy", title["privacy"],
                P("Who can see what:", cls="muted", style="margin-bottom:8px"),
                DataTable(["Information", "Students", "Staff", "Admins"], [Tr(*[Td(x) for x in r]) for r in who]),
                P("What we store, why, and for how long:", cls="muted", style="margin:18px 0 8px"),
                DataTable(["What", "Why", "How long"], [Tr(*[Td(x) for x in r]) for r in stored]),
                Ul(Li("Nothing else is stored. Passwords are handled by the sign-in service (Supabase Auth) and are "
                      "never stored in our tables or seen by staff."),
                   Li("You can download everything stored about you at any time: Account, then Download my data."),
                   Li("The database can only be reached through this app: its tables are locked to the public."),
                   cls="help-list", style="margin-top:14px")),
        P("Questions, access needs or a problem with a booking? Ask at the Library help desk (Learning Resources). "
          f"Last updated {HELP_UPDATED}.", cls="cal-more"),
        subtitle="How booking works, and what happens to your information.",
        active="", user=user,
    )


# ---------------- Reports (staff only) ----------------
@rt("/reports/busiest")
def get(session, days: str = "", which: str = "", page: str = "/reports"):
    """Just the 'Busiest times of day' card, for the period buttons to swap in."""
    guard = admin_only(session, "/")
    if guard:
        return guard
    return HTMLResponse(to_xml(_busiest_card(days, which, page="/" if page == "/" else "/reports")))


REPORT_PERIODS = {7: "7 days", 30: "30 days", 90: "90 days", 0: "All time"}


def _report_days(days):
    d = parse_int(days, default=30, min_val=0)
    return d if d in REPORT_PERIODS else 30


def _vs(now, before, days, unit="", less_is_better=False):
    """'▲ 12% on the previous 30 days' (or None), coloured good or bad."""
    if not days:
        return None, ""
    pct = change(now, before)
    if pct is None:
        return f"nothing in the previous {days} days to compare", ""
    if pct == 0:
        return f"same as the previous {days} days", ""
    good = (pct < 0) if less_is_better else (pct > 0)
    return f'{"▲" if pct > 0 else "▼"} {abs(pct)}% on the previous {days} days', "up" if good else "down"


def _period_picker(days, path="/reports"):
    return Div(Span("Period:", cls="bq-label"),
               *[A(label, href=f"{path}?days={d}", cls="chip", aria_current="true" if d == days else None)
                 for d, label in REPORT_PERIODS.items()],
               Span(cls="spacer"),
               A("Download CSV", href=f"/reports/export?kind=period&value={days}", cls="btn btn-ghost btn-sm no-print"),
               Button("Print", type="button", cls="btn btn-ghost btn-sm no-print", onclick="window.print()"),
               cls="report-bar")


@rt("/reports")
def get(session, days: str = "", which: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    days = _report_days(days)
    which = which if which in DAY_FILTERS else "all"
    prev_end = date.today() - timedelta(days=days) if days else None
    got = _together(
        kpis=lambda: kpis(days), before=lambda: kpis(days, end=prev_end) if days else None,
        buildings=lambda: by_building(days), types=lambda: bookings_by_type(days),
        usage=lambda: resource_usage(days), util=lambda: utilisation(days),
        weeks=lambda: weekly_trend(8, 4), hours=lambda: hourly_demand(days, which),
        away=lambda: turned_away(days), requests=lambda: request_stats(days),
        blocks=lambda: blocked_hours(days), depts=lambda: by_department(days),
    )
    k, before, util = got["kpis"], got["before"] or {}, got["util"]
    period = "All time" if not days else f"Last {days} days"
    span = f'{_pretty_date(k["period_from"], "%d %b")} – {_pretty_date(k["period_to"], "%d %b %Y")}'
    today = date.today()

    def vs(key, **kw):
        return _vs(k[key], before.get(key, 0), days, **kw) if days else (None, "")
    n_note, n_tone = vs("total_bookings")
    h_note, h_tone = vs("booked_hours")
    c_note, c_tone = vs("cancellation_rate", less_is_better=True)
    s_note, s_tone = vs("no_show_rate", less_is_better=True)
    buildings = [(b["label"] or "Other", b["value"],
                  f'{b["cancelled"]} cancelled ({round((b["cancelled"] / b["value"]) * 100) if b["value"] else 0}%)',
                  f'/reports/building?name={quote_plus(b["label"])}' if b["label"] else None)
                 for b in got["buildings"]]
    away, req = got["away"], got["requests"]
    return Page(
        "Reports",
        _period_picker(days),
        Card("Browse by week or month",
             Div(_jump_form(today, "week"),
                 Div(*[A(label, href=href, cls="chip") for label, href in (
                     ("Last week", f"/reports/week/{(today - timedelta(days=7)).isoformat()}"),
                     ("This week", f"/reports/week/{today.isoformat()}"),
                     ("Next week", f"/reports/week/{(today + timedelta(days=7)).isoformat()}"),
                     ("Last month", f"/reports/month/{(today.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')}"),
                     ("This month", f"/reports/month/{today.strftime('%Y-%m')}"),
                     ("Next month", f"/reports/month/{(today.replace(day=1) + timedelta(days=32)).strftime('%Y-%m')}"))],
                     cls="browse-quick"),
                 cls="browse-row"),
             hint="Open any week or month, past or future"),
        Card("What the data says", Insights(insights(got["types"], got["usage"], got["hours"], k, util, days)),
             hint="Most important first"),
        Card("Service-level KPIs",
             StatsRow(
                 Stat("Total bookings", k["total_bookings"], note=n_note or span, note_tone=n_tone),
                 Stat("Hours booked", f'{k["booked_hours"]:,g}',
                      note=h_note or f'{_hours(k["average_hours"])} per booking on average', note_tone=h_tone),
                 Stat("Cancellation rate", k["cancellation_rate"], unit="%",
                      note=c_note or f'{k["cancelled_bookings"]} cancelled', note_tone=c_tone,
                      tone="warn" if k["cancellation_rate"] > 12 else ""),
                 Stat("No-show rate", k["no_show_rate"], unit="%",
                      note=s_note or f'{k["no_show_bookings"]} not attended', note_tone=s_tone,
                      tone="warn" if k["no_show_rate"] > 8 else ""),
             ),
             StatsRow(
                 Stat("Utilisation", util["rate"], unit="%",
                      note=f'{util["hours"]:g} of {util["open_hours"]:,} open hours booked'),
                 Stat("Check-in rate", k["check_in_rate"], unit="%",
                      note=f'{k["checked_in"]} of {k["started"]} bookings that have started',
                      tone="warn" if k["started"] and k["check_in_rate"] < 50 else ""),
                 Stat("Time handed back", f'{k["hours_handed_back"]:,g}', unit="hours",
                      note=f'{k["left_early"]} early check-out{"s" if k["left_early"] != 1 else ""}'),
                 Stat("Typical early finish", _length(round(k["hours_handed_back"] * 60 / k["left_early"]))
                      if k["left_early"] else "—", note="handed back per early check-out"),
             ), hint=f"{period} · {span}"),
        Card("Utilisation", Div(
            Div(H4("By type", cls="mini-h"),
                HBarChart([(u["label"], u["rate"], f'{u["hours"]:g} of {u["open_hours"]:,} h',
                            f'/reports/type?name={quote_plus(u["label"])}') for u in util["by_type"]], unit="%")),
            Div(H4("By building", cls="mini-h"),
                HBarChart([(u["label"], u["rate"], f'{u["hours"]:g} of {u["open_hours"]:,} h',
                            f'/reports/building?name={quote_plus(u["label"])}') for u in util["by_building"][:10]],
                          unit="%")),
            cls="two-col flat"), hint=f"{period}: booked hours as a share of opening hours", id="utilisation"),
        Div(Card("Bookings per week", _week_chart(8, 4, got["weeks"]), hint="Last 8 weeks and next 4"),
            _busiest_card(days, which, page="/reports", data=got["hours"]),
            cls="two-col"),
        Div(Card("Bookings by resource type",
                 HBarChart([(r["label"], r["value"], "", f'/reports/type?name={quote_plus(r["label"])}')
                            for r in got["types"]]), hint=period),
            Card("Bookings by building", *_capped_bars(buildings), hint=period),
            cls="two-col"),
        Div(Card("Turned away",
                 StatsRow(Stat("Joined a waitlist", away["joined"], note=f'{away["people"]} people'),
                          Stat("Got a slot", away["claimed"], note=f'{away["claim_rate"]:g}% of them')),
                 HBarChart([(w["label"], w["value"], _got_slot(w["claimed"])) for w in away["top"]]) if away["top"]
                 else P("Nobody was turned away in this period.", cls="muted"),
                 hint=f"{period}: unmet demand", id="turned-away"),
            Card("Bookings by department",
                 HBarChart([(d["label"], d["value"], f'{d["outside"]} outside their department')
                            for d in got["depts"]]) if got["depts"] else P("No bookings in this period.", cls="muted"),
                 hint=period),
            cls="two-col"),
        Div(Card("Requests",
                 StatsRow(Stat("Asked", req["asked"], note="needed approval"),
                          Stat("Approved", f'{req["approval_rate"]:g}', unit="%",
                               note=f'{req["approved"]} approved, {req["declined"]} declined'),
                          Stat("Decided in", f'{req["hours_to_decide"]:g}' if req["hours_to_decide"] is not None
                               else "—", unit="hours" if req["hours_to_decide"] is not None else "",
                               note=f'{req["expired"]} expired undecided',
                               tone="warn" if req["expired"] else "")),
                 hint=period),
            Card("Rooms out of use",
                 HBarChart([(b["label"], b["hours"], f'{b["blocks"]} block{"s" if b["blocks"] != 1 else ""}')
                            for b in got["blocks"]], unit=" hours") if got["blocks"]
                 else P("No rooms were blocked in this period.", cls="muted"),
                 hint=f"{period}: hours blocked, by reason"),
            cls="two-col"),
        subtitle=f"How the campus's rooms are used: {period.lower()}, {span}.",
        active="/reports", user=current_user(session),
    )


@rt("/reports/period")
def get(session, days: str = "", limit: str = ""):
    """Every booking in the chosen period, with the same breakdown as a week."""
    guard = admin_only(session, "/")
    if guard:
        return guard
    days = _report_days(days)
    return _breakdown_page(session, deep_dive("period", days), limit=limit,
                           export=f"/reports/export?kind=period&value={days}",
                           more=f"/reports/period?days={days}")


@rt("/reports/export")
def get(session, kind: str = "period", value: str = "30"):
    """The bookings behind a report as a CSV file, to open in Excel."""
    guard = admin_only(session, "/")
    if guard:
        return guard
    import csv, io
    if kind == "period":
        d, v = deep_dive("period", _report_days(value)), f"last-{_report_days(value)}-days"
    elif kind in ("week", "month") and parse_date(value if kind == "week" else f"{value}-01"):
        d = deep_dive(kind, parse_date(value if kind == "week" else f"{value}-01"))
        v = value
    elif kind == "type" and value in type_names():
        d, v = deep_dive("type", value), value
    elif kind == "building" and value.strip():
        d, v = deep_dive("building", value.strip()[:MAX_NAME]), value
    elif kind == "hour" and parse_int(value, min_val=0, max_val=23) is not None:
        d, v = deep_dive("hour", parse_int(value)), f"{parse_int(value):02d}00"
    else:
        return go("/reports", "That report could not be downloaded.", "error")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Date", "Start", "End", "Resource", "Building", "Room", "Type", "Booked by", "University ID",
                "Role", "Purpose", "Outcome", "Hours"])
    for b in d["rows"]:
        w.writerow([b["booking_date"], b["start_time"], b["end_time"], b["resource_name"], b["building"],
                    b["room_code"], b["resource_type"], b["user_name"], b["university_id"], b["role"],
                    b["purpose"] or "", OUTCOMES.get(b["outcome"], b["outcome"]), f'{b["hours"]:g}'])
    name = "".join(c if c.isalnum() or c in "-_" else "-" for c in f"bookings-{kind}-{v}").lower()
    log_activity(current_user(session)["user_id"], "report.exported", f"{d['title']}: {len(d['rows'])} bookings")
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


# ---------------- Reports: the full breakdown behind one bar ----------------
OUTCOME_BADGE = {"checked_in": "confirmed", "not_checked_in": "pending", "completed": "completed",
                 "upcoming": "confirmed", "cancelled": "cancelled", "no_show": "no_show"}
BREAKDOWN_PAGE = 25


def _breakdown_page(session, d, limit="", export=None, more=None):
    """Everything about one week, hour, resource type or building."""
    kind, plural = d["kind"], lambda n, word: f'{n} {word}{"" if n == 1 else "s"}'
    back = Div(A("← Back to reports", href="/reports", cls="back-link"), Span(cls="spacer"),
               A("Download CSV", href=export, cls="btn btn-ghost btn-sm no-print") if export else None,
               Button("Print", type="button", cls="btn btn-ghost btn-sm no-print", onclick="window.print()"),
               cls="report-bar")
    nav = _period_nav(kind, d["first"]) if kind in ("week", "month") else None
    if not d["rows"]:
        return Page(d["title"], back, nav,
                    Card("Nothing booked", P(f"There are no bookings for this {kind}." if nav
                                             else "No bookings match this yet.", cls="muted")),
                    subtitle=d["period"], active="/reports", user=current_user(session))

    top = d["top_resources"][0]
    tiles = [
        StatsRow(
            Stat("Bookings", d["kept"], note=f'that went ahead, plus {d["cancelled"]} cancelled' if d["cancelled"]
                 else "none cancelled"),
            Stat("Hours booked", f'{d["hours"]:,g}', note=f'{_hours(d["average_hours"])} per booking on average'),
            Stat("People", d["people"], note="different people made these bookings"),
            Stat("Most booked", top[1], unit="bookings" if top[1] != 1 else "booking", note=f'{top[0]} · {_hours(top[2])}'),
        ),
        StatsRow(
            Stat("Cancellation rate", d["cancellation_rate"], unit="%", note=f'{d["cancelled"]} cancelled',
                 tone="warn" if d["cancellation_rate"] > 12 else ""),
            Stat("No-show rate", d["no_show_rate"], unit="%", note=f'{d["no_show"]} not attended',
                 tone="warn" if d["no_show_rate"] > 8 else ""),
            Stat("Busiest day", d["busiest_day"], note="most bookings fall on this day"),
            Stat("Peak hour", d["peak_hour"], note="most bookings running at once"),
        ),
    ]

    over_time = (Card("Bookings each day", ColumnChart(d["by_date"]), hint="Mon to Sun")
                 if kind == "week" else
                 Card("Bookings each day",
                      ColumnChart(d["by_date"], show_values=False, label_every=2,
                                  links=[f'/reports/week/{x["date"]}' for x in d["by_date"]],
                                  tip=lambda lbl, v: f"{lbl} {d['title']}<br><b>{v:g}</b> booking{'s' if v != 1 else ''}",
                                  note="Click a day to open the week it falls in."),
                      hint=d["title"])
                 if kind == "month" else
                 Card("Bookings per week", ColumnChart(d["by_week"], soft_last=True,
                                                       note=Span(Span(cls="key"), "This week so far")),
                      hint="Last 8 weeks"))
    weekdays = Card("By day of the week", ColumnChart(d["by_weekday"]), hint="Mon to Sun")
    hours = Card("Times of day", ColumnChart(d["by_hour"], show_values=False, label_every=3,
                                             note="Number of these bookings running during each hour."),
                 hint="00:00 to 24:00")
    types = Card("By resource type", HBarChart([(n, c, _hours(h)) for n, c, h in d["by_type"]]))
    buildings = Card("By building", HBarChart([(n or "Other", c, _hours(h))
                                               for n, c, h in d["by_building"]]))
    resources = Card("Most booked resources", HBarChart([(n, c, _hours(h)) for n, c, h in d["top_resources"]]),
                     hint="Top 8")
    people = Card("Who booked the most", HBarChart(d["top_people"]), hint="Top 6")
    outcome = Card("How the bookings ended",
                   HBarChart([(OUTCOMES[code], n, f'{round(n / d["total"] * 100)}%') for code, n in d["by_status"]]),
                   hint="Past bookings split by whether anyone checked in")

    # Leave out the chart that would only repeat the thing being looked at.
    first = [over_time, hours] if kind in ("week", "month", "type", "building", "period") else [weekdays, over_time]
    second = {"week": [types, buildings], "month": [types, buildings], "hour": [types, buildings],
              "period": [types, buildings],
              "type": [resources, buildings], "building": [resources, types]}[kind]
    third = [weekdays, outcome] if kind in ("type", "building") else [resources, outcome]
    if kind == "month":
        third = [resources, weekdays]

    size = parse_int(limit, default=BREAKDOWN_PAGE, min_val=1, max_val=1000)
    shown = d["rows"][:size]
    table_rows = [
        Tr(Td(Span(_pretty_date(b["booking_date"], "%a %d %b"), cls="cell-main"),
              Span(f' {b["start_time"]}–{b["end_time"]}', cls="cell-sub"), style="white-space:nowrap"),
           Td(Div(b["resource_name"], cls="cell-main"),
              Div(f'{b["building"]} {b["room_code"]} · {b["resource_type"]}', cls="cell-sub")),
           Td(Div(b["user_name"], cls="cell-main"), Div(b["university_id"], cls="cell-sub")),
           Td(b["purpose"] or "—", cls="cell-sub"),
           Td(Span(OUTCOMES.get(b["outcome"], b["outcome"]), cls=f'badge {OUTCOME_BADGE.get(b["outcome"], "")}')),
           cls="row-link", tabindex="0", title="Open the details",
           data_panel=f'/bookings/{b["booking_id"]}/panel?back=/reports')
        for b in shown
    ]
    more_link = (A(f"Show {min(BREAKDOWN_PAGE, d['total'] - len(shown))} more", cls="rp-more no-print",
                   href=f"{more}{'&' if '?' in more else '?'}limit={size + BREAKDOWN_PAGE}",
                   style="display:block;width:auto;text-align:center;text-decoration:none;margin:12px 16px")
                 if more and d["total"] > len(shown) else None)
    return Page(
        d["title"], back, nav,
        Card("At a glance", *tiles),
        Div(*first, cls="two-col"), Div(*second, cls="two-col"), Div(*third, cls="two-col"),
        Div(people, outcome, cls="two-col") if kind == "month" else people,
        Card("Every booking", DataTable(["When", "Booking", "Booked by", "Purpose", "Outcome"], table_rows),
             more_link,
             hint=(f'Showing {len(shown)} of {d["total"]}' if d["total"] > len(shown) else plural(d["total"], "booking"))
             + " · click one for details", flush=True),
        subtitle=d["period"], active="/reports", user=current_user(session),
    )


@rt("/reports/week/{start}")
def get(session, start: str, limit: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    day = parse_date(start)
    if not day:
        return go("/reports", "That week could not be found.", "error")
    return _breakdown_page(session, deep_dive("week", day), limit, export=f"/reports/export?kind=week&value={day}",
                           more=f"/reports/week/{day}")


@rt("/reports/month/{ym}")
def get(session, ym: str, limit: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    first = parse_date(f"{ym}-01")
    if not first:
        return go("/reports", "That month could not be found.", "error")
    return _breakdown_page(session, deep_dive("month", first), limit, export=f"/reports/export?kind=month&value={ym}",
                           more=f"/reports/month/{ym}")


@rt("/reports/jump")
def get(session, d: str = "", view: str = "week"):
    """The 'Jump to a date' box: open the week or month that date is in."""
    guard = admin_only(session, "/")
    if guard:
        return guard
    day = parse_date(d)
    if not day:
        return go("/reports", "Choose a valid date to jump to.", "error")
    if view == "month":
        return RedirectResponse(f"/reports/month/{day.strftime('%Y-%m')}", status_code=303)
    return RedirectResponse(f"/reports/week/{day.isoformat()}", status_code=303)


@rt("/reports/hour/{hour}")
def get(session, hour: str, days: str = "", which: str = "", limit: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    h = parse_int(hour, min_val=0, max_val=23)
    if h is None:
        return go("/reports", "That hour could not be found.", "error")
    days, which = clean_period(days, which)
    return _breakdown_page(session, deep_dive("hour", h, days=days, which=which), limit,
                           export=f"/reports/export?kind=hour&value={h}",
                           more=f"/reports/hour/{h}?days={days}&which={which}")


@rt("/reports/type")
def get(session, name: str = "", limit: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    if name not in type_names():
        return go("/reports", "That resource type could not be found.", "error")
    return _breakdown_page(session, deep_dive("type", name), limit,
                           export=f"/reports/export?kind=type&value={quote_plus(name)}",
                           more=f"/reports/type?name={quote_plus(name)}")


@rt("/reports/building")
def get(session, name: str = "", limit: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    name = name.strip()[:MAX_NAME]
    if not name:
        return go("/reports", "That building could not be found.", "error")
    return _breakdown_page(session, deep_dive("building", name), limit,
                           export=f"/reports/export?kind=building&value={quote_plus(name)}",
                           more=f"/reports/building?name={quote_plus(name)}")


# ---------------- Entry point ----------------
if __name__ == "__main__":
    port = parse_int(os.environ.get("PORT") or os.environ.get("APP_PORT"), default=8080, max_val=65535)
    is_cloud = "PORT" in os.environ
    serve(host="0.0.0.0", port=port, reload=not is_cloud)
