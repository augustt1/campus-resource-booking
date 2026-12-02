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
import checkin_codes
from validation import (check_in_error, check_out_error, early_finish, early_start, minutes_between,
                        CHECK_IN_EARLY, rule_for, slot_problem, limit_error, outside_department, rank_spaces,
                        teaching_error)
from validation import parse_date, parse_time, parse_int, safe_kind, booking_error, resource_error, MAX_CAPACITY, MAX_NAME
from db import (
    OPEN_HOUR, CLOSE_HOUR, PARALLEL_READS, STATUSES, STATUS_LABELS, MAX_PENDING_REQUESTS, type_names, get_profile,
    list_resources, get_resource, create_resource, update_resource, delete_resource,
    BLOCK_REASONS, list_blocks,
    bookings_between, list_bookings, get_booking, has_clash, booked_resource_ids, blocked_resources, create_booking, count_mine_on, warm_up,
    update_booking, log_activity, list_activity, ACTIVITY_KINDS,
    NO_SHOW_AFTER, release_no_shows, mark_no_show,
    MAX_WAITS, join_waitlist, get_wait, my_waitlist, count_waits, waiting_for, offer_overlaps, make_offer,
    set_wait_status, expire_offers, offers_for, waitlist_demand, all_waiting,
    set_booking_status, slots_for, slots_on, bookings_on, check_in, check_out, my_overlaps, count_pending, list_pending, approve_booking,
)
from analytics import (kpis, bookings_by_type, weekly_trend, most_booked, by_building,
                       today_snapshot, hourly_demand, deep_dive, clean_period, PERIODS, DAY_FILTERS,
                       resource_usage, insights)
from ui import (
    Page, Alert, Card, Stat, StatsRow, StatusBadge, Cell, DataTable, DetailList,
    WeekCalendar, CalendarDialog,
    Field, SelectField, TextArea_, ResourcePicker, OverlapNotice, DepartmentNotice, ListingCard, ColumnChart, HBarChart, Insights,
)

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Pages that can be opened without signing in.
PUBLIC_PATHS = [r"/signin", r"/favicon\.ico"]


def require_sign_in(req, sess):
    """Runs before every page: visitors who are not signed in are sent
    to the sign-in page, and brought back afterwards."""
    if not sess.get("user"):
        nxt = quote_plus(req.url.path)
        return RedirectResponse(f"/signin?next={nxt}", status_code=303)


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


app, rt = fast_app(
    hdrs=(),
    on_startup=[keep_connections_warm],
    before=Beforeware(require_sign_in, skip=PUBLIC_PATHS),
    secret_key=os.environ.get("SESSION_SECRET"),
    exception_handlers={Exception: error_page},
)


# ---------------- helpers ----------------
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
    form = Form(
        Div(
            Field("email", type="email", autocomplete="username", required=True, autofocus=True),
            Field("password", type="password", autocomplete="current-password", required=True),
            cls="form-grid",
        ),
        Hidden(name="next", value=next),
        Button("Sign in", cls="btn btn-primary"),
        method="post", action="/signin",
    )
    return Page(
        "Sign in",
        Div(
            Alert(msg, kind) if msg else None,
            Card("Welcome back", form),
            P("Accounts are issued by the university. Contact Learning Resources if you cannot sign in.",
              cls="auth-note"),
            cls="auth-wrap",
        ),
        subtitle="Use your university email and password.",
        active="",
    )


@rt("/signin")
def post(session, email: str = "", password: str = "", next: str = "/"):
    email = email.strip().lower()
    back = f"/signin?next={quote_plus(next)}"
    if not email or not password:
        return go(back, "Enter your email and password.", "error")
    try:
        result = auth.sign_in(email, password)
    except auth.AuthUnavailable:
        return go(back, "Sign-in is unavailable right now. Please try again shortly.", "error")

    profile = get_profile(result["user_id"]) if result else None
    if not profile:
        # One message for every failure, so nobody can discover which emails have accounts.
        return go(back, "Email or password is incorrect.", "error")

    session["user"] = {
        "user_id": profile["user_id"],
        "first_name": profile["first_name"],
        "last_name": profile["last_name"],
        "email": email,
        "role": profile["role"],
        "department": profile["department"],
    }
    log_activity(profile["user_id"], "signin.ok", f'Signed in as {profile["role"]}')
    return go(_safe_next(next))


@rt("/signout")
def post(session):
    session.clear()
    return go("/signin", "You have signed out.", "info")


# ---------------- Account ----------------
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
        ("Course", profile["course"] if profile["role"] == "student" else "Not applicable"),
    ])
    return Page(
        "Account",
        Alert(msg, kind) if msg else None,
        Card("Your details", details, hint="Managed by the university"),
        Card("Security",
             P("Change the password you use to sign in.", cls="muted", style="margin-bottom:14px"),
             A("Change password", href="/account/password", cls="btn btn-ghost")),
        subtitle="Your profile and sign-in settings.",
        active="", user=user,
    )


@rt("/account/password")
def get(session, msg: str = "", kind: str = "error"):
    user = current_user(session)
    form = Form(
        Div(
            Field("current_password", type="password", autocomplete="current-password", required=True),
            Field("new_password", type="password", autocomplete="new-password", required=True),
            Field("confirm_password", type="password", autocomplete="new-password", required=True,
                  label="Confirm new password"),
            cls="form-grid",
        ),
        P("Your new password needs:", cls="muted", style="margin:16px 0 0;font-size:13px"),
        Ul(*[Li(rule) for rule in auth.PASSWORD_RULES], cls="rules"),
        Button("Update password", cls="btn btn-primary"),
        method="post", action="/account/password",
    )
    return Page(
        "Change password",
        Div(Alert(msg, kind) if msg else None, Card("Choose a new password", form), cls="auth-wrap"),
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
            return f'Released at {b["end_time"]}: nobody checked in'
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
        return [button("checkout", "Check out", "btn-primary")]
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

    controls = Div(
        Div(*[chip(label.replace("Last ", ""), d, which) for d, label in PERIODS.items()],
            cls="chip-group", role="group", aria_label="Period"),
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


def _schedule_card(schedule):
    """Every booking on campus today, with whether each person has arrived."""
    now = datetime.now().strftime("%H:%M")
    rows = []
    for b in schedule:
        running = b["status"] == "confirmed" and b["start_time"] <= now < b["end_time"]
        over = b["end_time"] <= now
        if b["status"] == "no_show":
            state = Span("No show", cls="badge no_show")
        elif b.get("booked_end"):
            state = Span("Left early", cls="badge completed")
        elif b["status"] != "confirmed" or over:
            state = Span("Finished", cls="badge completed")
        elif running:
            state = (Span("Checked in", cls="badge confirmed") if b.get("checked_in")
                     else Span("Not checked in", cls="badge pending"))
        else:
            state = Span("Later today", cls="badge inactive")
        attended = _attendance(b)
        rows.append(Tr(Td(f'{b["start_time"]}–{b["end_time"]}', style="font-variant-numeric:tabular-nums;white-space:nowrap"),
                       Cell(b["resource_name"], f'{b["building"]} {b["room_code"]}'),
                       Cell(b["user_name"], b["university_id"]),
                       Td(b["purpose"] or "—"),
                       Td(state, Div(attended, cls="cell-sub", style="margin-top:4px") if attended else None)))
    return Card("Today's schedule",
                DataTable(["Time", "Resource", "Booked by", "Purpose", ""], rows,
                          empty_msg="Nothing is booked for today."),
                hint="Every booking across campus", flush=True)


def _admin_overview(days=7, which="all"):
    """What an admin needs first: today, requests to decide, then the trend."""
    days, which = clean_period(days, which)
    got = _together(
        today=today_snapshot, pending=list_pending,
        weeks=lambda: weekly_trend(8, 4), hours=lambda: hourly_demand(days, which),
        schedule=lambda: bookings_on(date.today()),
    )
    t = got["today"]
    waiting = len(got["pending"])
    change = t["change"]
    trend = ("Same as the week before" if change == 0 else
             f'{"▲" if change > 0 else "▼"} {abs(change)} {"more" if change > 0 else "fewer"} than the week before')
    tiles = StatsRow(
        Stat("In use right now", t["in_use_now"], unit=f'of {t["resources"]}',
             note=(f'{t["checked_in_now"]} checked in, {t["in_use_now"] - t["checked_in_now"]} not yet'
                   if t["in_use_now"] else "resources with a booking running"), href="/book?view=day"),
        Stat("Bookings today", t["bookings_today"],
             note=f'{t["still_to_come"]} still to come' if t["still_to_come"] else "none still to come"),
        Stat("Awaiting your approval", waiting,
             note="Review requests" if waiting else "nothing waiting",
             tone="warn" if waiting else "", href="/requests"),
        Stat("Last 7 days", t["last_7_days"], unit="bookings", note=trend,
             note_tone="up" if change > 0 else "down" if change < 0 else ""),
    )

    return [
        Card("Today on campus", tiles, hint=_pretty_date(date.today().isoformat(), "%A %d %B")),
        Div(Card("Bookings per week", _week_chart(8, 4, got["weeks"]), hint="Last 8 weeks and next 4"),
            _busiest_card(days, which, page="/", data=got["hours"]),
            cls="two-col"),
        _schedule_card(got["schedule"]),
    ]


@rt("/")
def get(req, session, msg: str = "", kind: str = "info", days: str = "", which: str = ""):
    _sweep_no_shows()
    cal = _cal_from_request(req)                 # the calendar's view and dates (when JavaScript is off)
    user = current_user(session)
    upcoming = list_bookings(upcoming=True, user_id=user["user_id"], limit=6)
    rows = [
        Tr(Cell(b["resource_name"], f'{b["building"]} {b["room_code"]}'),
           Td(_pretty_date(b["booking_date"])),
           Td(f'{b["start_time"]}–{b["end_time"]}'),
           Td(b["purpose"] or "—"),
           Td(StatusBadge(b["status"])))
        for b in upcoming
    ]
    popular_cards = [
        ListingCard(
            icon=r["icon"],
            title=r["resource_name"],
            meta=f'{r["building"]} {r["room_code"]}',
            body=f'{round(r["hours"], 1):g} hours booked recently',
            action=A("Find one free", href=f'/book?view=list&rtype={quote_plus(r["resource_type"])}',
                     cls="btn btn-ghost btn-sm"),
        )
        for r in most_booked(3)
    ]

    blocks = [Alert(msg, kind)] if msg else []
    if not is_admin(session):
        _refresh_waitlist()
        blocks += _offer_banner(offers_for(user["user_id"]))     # a slot you were waiting for is free

    # A booking that can be checked into or out of right now goes at the very top.
    for b in upcoming:
        buttons = _attendance_buttons(b, back="/")
        if buttons:
            arrived = b.get("checked_in")
            blocks.append(Div(
                Div(Strong(f'{b["resource_name"]}, {b["start_time"]}–{b["end_time"]}'),
                    Div(f'You checked in at {arrived}. Check out when you leave, so the time you do not use '
                        "is freed for someone else." if arrived else
                        f'Your booking in {b["building"]} {b["room_code"]} is ready. Check in when you arrive.',
                        style="margin-top:2px")),
                Div(*buttons),
                cls="alert ok" if arrived else "alert info", id="now-card",
                style="display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap"))

    admin = is_admin(session)
    if admin:
        blocks += _admin_overview(days, which)
        blocks.insert(len(blocks) - 2, _my_calendar(session, cal))   # before the charts and schedule
        blocks.append(_blocks_card(list_blocks()[:6], hint="The next six", back="/"))
    else:
        blocks.append(_my_calendar(session, cal))
        if is_staff(session):
            blocks.append(_schedule_card(bookings_on(date.today())))
        blocks.append(Card("My upcoming bookings",
                           DataTable(["Resource", "Date", "Time", "Purpose", "Status"], rows,
                                     empty_msg="You have no upcoming bookings."), flush=True))
    blocks.append(Card("Most in-demand resources",
                        Div(*popular_cards, cls="listing-grid") if popular_cards
                        else P("No bookings have been made yet.", cls="muted")))

    return Page(
        f'Welcome, {user["first_name"]}', *blocks,
        subtitle=("Today on campus, requests to decide and how resources are used." if admin
                  else "Your bookings and what is in demand across campus."),
        active="/", user=user, hero=True,
        actions=[_new_action(session),
                 A("Today's availability", href="/book?view=day", cls="btn btn-ghost")],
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
    return {"view": view, "from": first, "day": parse_date(day), "dept": dept == "1",
            "layers": chosen, "building": building.strip()[:60]}


def _cal_query(st, **changes):
    v = {**st, **changes}
    parts = [f'view={v["view"]}', f'from={v["from"].isoformat()}']
    if v.get("day"):
        parts.append(f'day={v["day"].isoformat()}')
    if v.get("dept"):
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
        elif staff and st["dept"] and b.get("resource_department") == mydept and b["status"] != "pending":
            pass                                  # staff: their department's rooms, if switched on
        else:
            continue
        out.append(b)
    waits = [] if admin else [w for w in my_waitlist(me) if days[0].isoformat() <= w["booking_date"]
                              <= days[-1].isoformat()]
    return out, waits


def _cal_entry(b, user, staff, admin, compact=False):
    """One booking on the calendar: a button that opens the side panel."""
    mine = b["user_id"] == user["user_id"]
    shape = CAL_SHAPES.get(b["status"], "sq")
    who = "" if mine or not (staff or admin) or b["status"] == "blocked" else b["user_name"]
    label = "Out of use" if b["status"] == "blocked" else b["resource_name"]
    return Button(Span(cls=f"mc-shape {shape}", aria_hidden="true"),
                  Span(b["start_time"], cls="mc-time"),
                  Span(label if not compact else b["resource_name"], cls="mc-what"),
                  Span(who, cls="mc-who") if who and not compact else None,
                  type="button", cls=f'mc-item s-{b["status"]}' + (" mine" if mine else ""),
                  data_panel=f'/bookings/{b["booking_id"]}/panel?back=/',
                  title=f'{b["resource_name"]}, {b["start_time"]}–{b["end_time"]}'
                        + (f" · {b['user_name']}" if who else "")
                        + f' · {STATUS_LABELS.get(b["status"], b["status"])}')


def _cal_wait(w):
    return A(Span(cls="mc-shape ring", aria_hidden="true"), Span(w["start_time"], cls="mc-time"),
             Span(w["resource_name"], cls="mc-what"),
             Span("offered" if w["status"] == "offered" else f'waiting #{w["position"]}', cls="mc-who"),
             href="/waitlist", cls="mc-item s-wait", title="Waitlist place")


def _next_line(session):
    """'Next: Study Room A in 2 h 15 min. Check-in opens 09:45' (or the admin's day)."""
    user = current_user(session)
    now = datetime.now()
    if is_admin(session):
        today = bookings_between(now.date().isoformat(), now.date().isoformat())
        live = sum(1 for b in today if b["status"] in ("confirmed", "completed", "no_show"))
        waiting = len(list_pending())
        blocks = sum(1 for b in today if b["status"] == "blocked")
        return Div(Strong("Today: "), f"{live} booking{'s' if live != 1 else ''} · "
                   f"{waiting} request{'s' if waiting != 1 else ''} waiting · {blocks} block{'s' if blocks != 1 else ''}",
                   cls="mc-next")
    clock = now.strftime("%H:%M")
    upcoming = [b for b in list_bookings(upcoming=True, user_id=user["user_id"], limit=10)
                if b["status"] == "confirmed" and (b["booking_date"] > now.date().isoformat()
                                                   or b["end_time"] > clock)]
    if not upcoming:
        return Div("Nothing booked yet. ", A("Book a room", href="/book"), cls="mc-next")
    b = upcoming[0]
    start = datetime.fromisoformat(f'{b["booking_date"]}T{b["start_time"]}')
    if start <= now:
        when = f'now, until {b["end_time"]}'
    else:
        mins = int((start - now).total_seconds() // 60)
        days, rem = divmod(mins, 24 * 60)
        when = (f"in {days} day{'s' if days != 1 else ''}" if days else
                f"in {rem // 60} h {rem % 60} min" if rem >= 60 else f"in {rem} min")
    opens = (start - timedelta(minutes=CHECK_IN_EARLY)).strftime("%H:%M")
    extra = ("" if b.get("checked_in") else
             f" Check-in opens {opens}." if start > now else " Check in now.")
    on = f' ({_pretty_date(b["booking_date"], "%a %d %b")} {b["start_time"]})' if start - now > timedelta(days=1) else ""
    return Div(Span(cls="mc-shape sq", aria_hidden="true"), Strong(f'Next: {b["resource_name"]} '),
               f"{when}{on}.{extra}", cls="mc-next")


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
            return A("+", href=f"/blocks/new?d={d.isoformat()}", cls="mc-add", title="Block a room on this day",
                     aria_label=f'Block a room on {d.strftime("%A %d %B")}')
        return A("+", href=f"/book?view=list&d={d.isoformat()}", cls="mc-add", title="Book a room on this day",
                 aria_label=f'Book a room on {d.strftime("%A %d %B")}')

    controls = Div(
        _cal_link("‹", st, nav="prev", **{"from": prev, "day": None}),
        _cal_link("Today", st, **{"from": today, "day": None}),
        _cal_link("›", st, nav="next", **{"from": nxt, "day": None}),
        H3(title, cls="mc-title"),
        Span(cls="spacer"),
        # Switching between week and month keeps today in view when it is showing
        # (a week starting Mon 30 Nov should open December, not November).
        Div(*[_cal_link(label, st, cls="", view=v, current=v == st["view"],
                        **{"day": None, "from": today if days[0] <= today <= days[-1] else
                           (st["from"] if st["view"] == "month" else st["from"] + timedelta(days=3))})
              for v, label in (("week", "Week"), ("month", "Month"))],
            cls="cal-toggle mc-views", role="group", aria_label="Week or month"),
        cls="mc-bar")
    extras = []
    if staff and not admin:
        extras.append(_cal_link("✓ My department's rooms" if st["dept"] else "My department's rooms", st,
                                cls="chip", dept=not st["dept"]))
    if admin:
        for key, label in CAL_LAYERS.items():
            on = key in st["layers"]
            rest = [x for x in st["layers"] if x != key] if on else st["layers"] + [key]
            extras.append(_cal_link(label, st, cls="chip", pressed=on, layers=rest or [key]))
        buildings = sorted({r["building"] for r in list_resources(active_only=True) if r["building"]})
        base = _cal_query({**st, "building": ""})
        extras.append(Select(Option("All buildings", value=""), *[Option(b, value=b, selected=b == st["building"])
                                                                   for b in buildings],
                             cls="rp-input mc-building", aria_label="Building",
                             data_fragment_base=f"/calendar/mine?{base}"))

    if st["view"] == "week":
        cols = []
        for d in days:
            iso = d.isoformat()
            # Admins see a whole campus a day, so entries stay short (who is on hover and in the panel).
            entries = [_cal_entry(b, user, staff, admin, compact=admin)
                       for b in sorted(by_day.get(iso, []), key=lambda x: x["start_time"])]
            entries += [_cal_wait(w) for w in waits_by_day.get(iso, [])]
            count = len(by_day.get(iso, []))
            cls = "mc-col" + (" today" if d == today else "") + (" weekend" if d.weekday() >= 5 else "") \
                + (" past" if d < today else "")
            cols.append(Div(
                Div(Span(d.strftime("%a"), cls="mc-dow"), Span(str(d.day), cls="mc-num"),
                    Span(f"{count}", cls="mc-count", title=f"{count} on this day") if admin and count else None,
                    cls="mc-head"),
                Div(*entries, cls="mc-items") if entries else Div("Free", cls="mc-free"),
                new_link(d) if d >= today else None,
                cls=cls))
        body = Div(*cols, cls="mc-week")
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
                         Span(Span(cls="mc-shape tri"), f"{reqs}", cls="mc-mark", title="Requests waiting") if reqs else None,
                         Span(Span(cls="mc-shape blk"), f"{blks}", cls="mc-mark", title="Blocks") if blks else None]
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
        entries = [_cal_entry(b, user, staff, admin) for b in sorted(by_day.get(iso, []), key=lambda x: x["start_time"])]
        entries += [_cal_wait(w) for w in waits_by_day.get(iso, [])]
        day_panel = Div(
            Div(Strong(st["day"].strftime("%A %d %B")), Span(cls="spacer"),
                A("Find a room for this day" if not admin else "Block a room on this day",
                  href=(f"/blocks/new?d={iso}" if admin else f"/book?view=list&d={iso}"), cls="btn btn-ghost btn-sm"),
                cls="mc-bar"),
            Div(*entries, cls="mc-daylist") if entries else P("Nothing on this day.", cls="muted"),
            cls="mc-dayview")

    legend = Div(Span(Span(cls="mc-shape sq"), "Booked"), Span(Span(cls="mc-shape tri"), "Awaiting approval"),
                 Span(Span(cls="mc-shape ci"), "No-show"), Span(Span(cls="mc-shape blk"), "Out of use"),
                 *([Span(Span(cls="mc-shape ring"), "Waitlist")] if not admin else []),
                 Span("Click anything for details · ← → to move"), cls="wcal-legend")
    heading = "Campus calendar" if admin else "My calendar"
    hint = ("Everything across campus" if admin else
            "Your bookings and your department's rooms" if st["dept"] else "Your bookings, requests and waitlist")
    return Div(
        Div(H3(heading), Span(hint, cls="card-hint"), cls="card-head"),
        Div(_next_line(session), controls,
            Div(*extras, cls="chip-row mc-extras") if extras else None,
            body, day_panel, legend, cls="card-body"),
        cls="card mycal", id="mycal", data_view=st["view"], data_dept="1" if st["dept"] else "",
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


def _my_week_card(user):
    """This week at a glance: one small column per day with your own bookings."""
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    days = [monday + timedelta(days=i) for i in range(7)]
    mine = [b for b in bookings_between(days[0].isoformat(), days[-1].isoformat())
            if b["user_id"] == user["user_id"] and b["status"] != "blocked"]
    cells = []
    for d in days:
        items = [b for b in mine if b["booking_date"] == d.isoformat()]
        bg, fg = (None, None)
        entries = []
        for b in items:
            bg, fg = BUILDING_COLOURS.get(b["building"], OTHER_COLOUR)
            waiting = " · awaiting approval" if b["status"] == "pending" else ""
            entries.append(A(b["resource_name"], Small(f'{b["start_time"]}–{b["end_time"]}{waiting}'),
                             href=f"/book?view=week&week={d.isoformat()}", cls="mw-item",
                             style=f"background:{bg};color:{fg}"))
        cells.append(Div(B(d.strftime("%a %d")), *(entries or [Span("Free", cls="mw-none")]),
                         cls="mw-day today" if d == today else "mw-day"))
    return Card("My week", Div(*cells, cls="myweek"),
                hint=A("Open the full week →", href="/book?view=week"))


def _new_action(session):
    """The main button: admins block a resource; everyone else books one."""
    if is_admin(session):
        return A("+ Block a resource", href="/blocks/new", cls="btn btn-primary")
    return A("+ Book a room", href="/book", cls="btn btn-primary")


def _blocks_card(blocked, hint=None, back="/blocks"):
    """Times an admin has taken resources out of use, each with a Remove button."""
    rows = [Tr(Cell(b["resource_name"], f'{b["building"]} {b["room_code"]}'),
               Cell(_pretty_date(b["booking_date"]), f'{b["start_time"]}–{b["end_time"]}'),
               Td(b["purpose"] or "—"),
               Td(Form(Button("Remove", cls="btn btn-ghost btn-sm"), method="post",
                       action=f'/bookings/{b["booking_id"]}/status?to=cancelled&back={back}', style="display:inline")))
            for b in blocked]
    return Card("Blocked times",
                DataTable(["Resource", "When", "Reason", ""], rows,
                          empty_msg="No resources are blocked. Use Block a resource for maintenance, "
                                    "exams or university events."),
                hint=hint or "Out of use: nobody can book these times", flush=True)


# ---------------- Resources ----------------
@rt("/resources")
def get(session, msg: str = "", kind: str = "info", rtype: str = ""):
    # Students find rooms on Book a room; this list is for staff (room
    # displays) and admins (adding, editing and removing rooms).
    if not is_staff(session):
        return RedirectResponse("/book?view=list" + (f"&rtype={quote_plus(rtype)}" if rtype else ""), status_code=303)
    user = current_user(session)
    admin = is_admin(session)
    staff = is_staff(session)
    types = type_names()
    unknown_type = bool(rtype) and rtype not in types
    if unknown_type:
        rtype = ""
    resources = list_resources(rtype=rtype)

    def row(r):
        cells = [
            Td(Div(f'{r["icon"]} {r["resource_name"]}', cls="cell-main"),
               Div(" · ".join(x for x in (r["building"], r.get("floor")) if x), cls="cell-sub"),
               _info_button(r, cls="btn btn-ghost btn-sm info-btn")),
            Td(r["resource_type"]), Td(r["room_code"]), Td(r["capacity"]),
            Cell(r["department"] or "—", "open to everyone" if not outside_department(None, r["department"])
                 else "others need admin approval"),
            Td(rule_for(r["resource_type"]).summary, cls="cell-sub", style="white-space:nowrap"),
            Td(Span("Active", cls="badge confirmed") if r["is_active"] else Span("Inactive", cls="badge inactive")),
        ]
        display = A("Display", href=f'/resources/{r["resource_id"]}/display', cls="btn btn-ghost btn-sm",
                    target="_blank", title="Open the check-in code screen for this room")
        if admin:
            cells.append(Td(Div(
                display,
                A("Edit", href=f'/resources/{r["resource_id"]}/edit', cls="btn btn-ghost btn-sm"),
                Form(Button("Delete", cls="btn btn-danger btn-sm"),
                     method="post", action=f'/resources/{r["resource_id"]}/delete', style="display:inline"),
                cls="row-actions")))
        elif staff:
            cells.append(Td(display))
        return Tr(*cells)

    headers = (["Resource", "Type", "Room", "Capacity", "Department", "Booking rules", "Status"]
               + (["Actions"] if staff else []))
    rows = [row(r) for r in resources]

    blocks = [Alert(msg, kind)] if msg else []
    if unknown_type:
        blocks.append(Alert("Unknown resource type ignored; showing all types.", "warn"))
    blocks.append(Form(SelectField("rtype", types, value=rtype, blank="All types", label="Resource type"),
                        Button("Filter", cls="btn btn-ghost"),
                        cls="filters", method="get", action="/resources"))
    blocks.append(Card("All resources", DataTable(headers, rows, empty_msg="No resources match that filter."), flush=True))

    return Page(
        "Rooms", *blocks,
        subtitle="Browse all bookable resources on campus.",
        active="/resources", user=user,
        actions=[A("+ Add resource", href="/resources/new", cls="btn btn-primary")] if admin else None,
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
    facts = [
        ("Type", f'{r["icon"]} {r["resource_type"]}'),
        ("Capacity", f'{r["capacity"]} {"person" if r["capacity"] == 1 else "people"}'),
        ("Where", where or "—"),
        ("Department", (r.get("department") or "—") + (" (open to everyone)" if not outside_department(None, r.get("department"))
                                                     else " (others need admin approval)")),
        ("Booking rules", rule.summary),
        ("Access", "Step-free access" if step_free else "Check access before you go"),
    ]
    today_rows = [Li(Span(f'{s["start_time"]}–{s["end_time"]}', cls="ri-time"),
                     f'Out of use: {s["purpose"]}' if s.get("blocked") else (s["user_name"] if staff else "Booked"))
                  for s in slots]
    return Div(
        Div(Span(r["icon"], cls="ri-icon"),
            Div(H2(r["resource_name"]), Div(where, cls="ri-where")),
            Button("×", type="button", cls="ri-close", aria_label="Close room information"),
            cls="ri-head"),
        Div(Span("In use now" if busy_now else "Free now", cls="badge " + ("cancelled" if busy_now else "confirmed")),
            Span("Inactive", cls="badge inactive") if not r["is_active"] else None, cls="ri-status"),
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
        Div(H3("Where it is"),
            Div(Iframe(src=MAZEMAP_URL, title=f'Campus map around {r["building"]}', loading="lazy",
                       referrerpolicy="no-referrer", allow="fullscreen"),
                cls="ri-mapframe"),
            A(_icon_map(), "View on campus map", href=MAZEMAP_URL, target="_blank", rel="noopener noreferrer",
              cls="btn btn-ghost ri-map"),
            P(f'Look for {r["building"]} on the map. The full map opens in a new tab.', cls="ri-foot"),
            cls="ri-section"),
        cls="ri",
    )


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


def _resource_form(r=None, action="/resources/new"):
    g = (lambda k, d="": r[k]) if r else (lambda k, d="": d)
    return Form(
        Div(
            Field("resource_name", value=g("resource_name")),
            SelectField("resource_type", type_names(), value=g("resource_type")),
            Field("building", value=g("building")),
            Field("room_code", value=g("room_code")),
            Field("capacity", value=g("capacity", 1), type="number", min=1, max=MAX_CAPACITY),
            SelectField("is_active", [("1", "Active"), ("0", "Inactive")],
                        value="1" if g("is_active", True) else "0", label="Status"),
            TextArea_("notes", value=g("notes")),
            cls="form-grid",
        ),
        Button("Save", cls="btn btn-primary", style="margin-top:18px"),
        A("Cancel", href="/resources", cls="btn btn-ghost", style="margin-top:18px;margin-left:8px"),
        method="post", action=action,
    )


@rt("/resources/new")
def get(session):
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    return Page("New resource", Card("Add a new bookable item", _resource_form()),
                active="/resources", user=current_user(session))


@rt("/resources/new")
def post(session, resource_name: str = "", resource_type: str = "", capacity: str = "1",
         building: str = "", room_code: str = "", notes: str = "", is_active: str = "1"):
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    err = resource_error(resource_name, resource_type, capacity, is_active, type_names())
    if err:
        return go("/resources", err, "error")
    create_resource(resource_name.strip(), resource_type, building.strip(), room_code.strip(),
                     int(capacity), notes.strip(), is_active == "1")
    log_activity(current_user(session)["user_id"], "resource.created", f"{resource_name.strip()} ({resource_type})")
    return go("/resources", "Resource created.")


@rt("/resources/{rid}/edit")
def get(rid: int, session):
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    r = get_resource(rid)
    if not r:
        return go("/resources", "Resource not found.", "error")
    return Page(f'Edit "{r["resource_name"]}"', Card("Update details", _resource_form(r, f"/resources/{rid}/edit")),
                active="/resources", user=current_user(session))


@rt("/resources/{rid}/edit")
def post(rid: int, session, resource_name: str = "", resource_type: str = "", capacity: str = "1",
         building: str = "", room_code: str = "", notes: str = "", is_active: str = "1"):
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    if not get_resource(rid):
        return go("/resources", "Resource not found.", "error")
    err = resource_error(resource_name, resource_type, capacity, is_active, type_names())
    if err:
        return go("/resources", err, "error")
    update_resource(rid, resource_name.strip(), resource_type, building.strip(), room_code.strip(),
                     int(capacity), notes.strip(), is_active == "1")
    log_activity(current_user(session)["user_id"], "resource.updated",
                 f"{resource_name.strip()} ({resource_type}, {'active' if is_active == '1' else 'inactive'})",
                 resource_id=rid)
    return go("/resources", "Resource updated.")


@rt("/resources/{rid}/delete")
def post(rid: int, session):
    guard = admin_only(session, "/resources")
    if guard:
        return guard
    if not get_resource(rid):
        return go("/resources", "Resource not found.", "error")
    if not delete_resource(rid):
        return go("/resources",
                  "This resource has bookings, so it cannot be deleted. Edit it and set it to Inactive instead.",
                  "error")
    log_activity(current_user(session)["user_id"], "resource.deleted", f"Resource #{rid}", resource_id=rid)
    return go("/resources", "Resource deleted.")


# ---------------- Bookings ----------------
@rt("/bookings")
def get(session, msg: str = "", kind: str = "info"):
    _sweep_no_shows()
    user = current_user(session)
    staff = is_staff(session)
    admin = is_admin(session)
    # Staff and admins see every booking; students see only their own.
    # Only an admin can act on someone else's booking.
    only_user = None if staff else user["user_id"]
    upcoming = list_bookings(upcoming=True, user_id=only_user)
    history = list_bookings(upcoming=False, user_id=only_user, limit=15)

    def row(b, show_actions):
        cells = [
            Cell(b["resource_name"], f'{b["building"]} {b["room_code"]}'),
            Td(_pretty_date(b["booking_date"])),
            Td(f'{b["start_time"]}–{b["end_time"]}'),
        ]
        if staff:
            cells.append(Cell(b["user_name"], b["university_id"]))
        attended = _attendance(b)
        cells += [Td(b["purpose"] or "—"),
                  Td(StatusBadge(b["status"]), Div(attended, cls="cell-sub", style="margin-top:4px") if attended else None)]
        if show_actions:
            pending = b["status"] == "pending"
            mine = b["user_id"] == user["user_id"]
            buttons = _attendance_buttons(b) if (mine or admin) else []
            if _can_edit(b, user, admin):
                buttons.insert(0, A("Edit", href=f'/bookings/{b["booking_id"]}/edit', cls="btn btn-ghost btn-sm"))
            # Once someone has checked in, they finish by checking out rather than cancelling.
            if (mine or admin) and not b.get("checked_in"):
                buttons.append(act(b, "cancelled", "Withdraw" if pending and mine else "Cancel", "btn-danger"))
            if admin and not pending:
                buttons.append(act(b, "completed", "Complete", "btn-ghost"))
            if admin and _started_unchecked(b):
                buttons.append(Form(Button("No-show", cls="btn btn-danger btn-sm"), method="post",
                                    action=f'/bookings/{b["booking_id"]}/noshow', style="display:inline"))
            cells.append(Td(Div(*buttons, cls="row-actions") if buttons else Span("—", cls="muted")))
        return Tr(*cells)

    def act(b, to, label, style):
        return Form(Button(label, cls=f"btn {style} btn-sm"), method="post",
                    action=f'/bookings/{b["booking_id"]}/status?to={to}', style="display:inline")

    base = ["Resource", "Date", "Time"] + (["Booked by"] if staff else []) + ["Purpose", "Status"]

    blocks = [Alert(msg, kind)] if msg else []
    if admin:
        waiting = [b for b in upcoming if b["status"] == "pending"]
        if waiting:
            blocks.append(Div(Span(f"{len(waiting)} request{'s' if len(waiting) != 1 else ''} waiting for a decision."),
                              A("Review requests →", href="/requests", cls="btn btn-primary btn-sm"),
                              cls="alert warn", style="display:flex;justify-content:space-between;align-items:center;gap:12px"))
        upcoming = [b for b in upcoming if b["status"] != "pending"]
    blocks.append(Card("Upcoming bookings",
                        DataTable(base + ["Actions"], [row(b, True) for b in upcoming],
                                   empty_msg="No upcoming bookings."),
                        flush=True))
    blocks.append(Card("Recent history",
                        DataTable(base, [row(b, False) for b in history], empty_msg="No past bookings yet."),
                        hint="Last 15", flush=True))

    return Page("Bookings" if staff else "My bookings", *blocks,
                subtitle="All reservations across the campus estate." if staff
                else "Your upcoming and past reservations.",
                active="/bookings", user=user,
                actions=[_new_action(session)])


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


ADMINS_DO_NOT_BOOK = "Admins do not make bookings. Block the resource instead if it needs to be kept free."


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
        return go(search, f'{r["resource_name"]} cannot be booked by you. Choose another room.', "error")
    mine = _my_overlaps_text(session, today, start, end)
    needs = outside_department(_department(session), r["department"])
    staff = is_staff(session)
    where = " · ".join(x for x in (r["building"], r.get("floor"), r["room_code"]) if x)
    room = Div(
        Span(r["icon"], cls="ri-icon", aria_hidden="true"),
        Div(Div(r["resource_name"], cls="bc-name"), Div(where, cls="bl-meta"),
            Div(f'{r["resource_type"]} · {r["capacity"]} {"person" if r["capacity"] == 1 else "people"} · {rule.summary}',
                cls="bl-meta"),
            Div(f'{r["department"]} · needs admin approval', cls="rp-rule approval") if needs else None),
        Div(_info_button(r, label="More info"), A("Change room", href=search, cls="btn btn-ghost btn-sm"),
            cls="row-actions", style="margin-left:auto"),
        cls="book-room")
    form = Form(
        Hidden(name="resource_id", value=str(r["resource_id"])),
        Div(
            Field("booking_date", value=today, type="date", min=date.today().isoformat(), label="Date"),
            Field("start_time", value=start, type="time", step=1800, data_future_on="booking_date", label="From",
                  help_text=f"{r['resource_name']}: {rule.hours_text}, up to {rule.max_hours:g} hours"),
            Field("end_time", value=end, type="time", step=1800, data_after="start_time", label="Until",
                  help_text="24:00 is midnight at the end of the day"),
            _class_size_field(str(parse_int(people, default=""))) if staff else None,
            OverlapNotice(mine),
            Div(Strong("This will need admin approval"),
                Span(f' {r["resource_name"]} belongs to {r["department"]}. Say in Purpose why you need it; '
                     "an admin will approve or decline the request."),
                cls="alert warn overlap") if needs else None,
            TextArea_("purpose"),
            cls="form-grid",
        ),
        Button("Request booking" if (mine or needs) else "Confirm booking", cls="btn btn-primary",
               id="submit-booking", style="margin-top:18px"),
        A("Back to rooms", href=search, cls="btn btn-ghost", style="margin-top:18px;margin-left:8px"),
        method="post", action="/bookings/new",
    )
    blocks = [Alert(msg, kind)] if msg else []
    if taken and d and at and until:
        blocks.append(Div(Span("That slot is taken. Want it if it frees up?"),
                          A("Join the waitlist", cls="btn btn-primary btn-sm",
                            href=f"/waitlist/join?rid={rid}&d={d}&start={at}&end={until}&back=/waitlist"),
                          cls="alert info", style="display:flex;justify-content:space-between;align-items:center;gap:12px"))
    name = f'{user["first_name"]} {user["last_name"]}'.strip()
    blocks.append(Card("Confirm your booking", room, form, hint=f"Booking as {name}"))
    return Page("Book " + r["resource_name"], *blocks, active="/book", user=user)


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
                                f' · outside own department ({resource["department"]})' if other_dept else ""),
                 resource_id=rid)
    if held:
        return go("/bookings", "Request sent. Because you already have " + _describe(held[0]) +
                  ", an admin needs to approve this one. It is not reserved until they do.", "info")
    if other_dept:
        return go("/bookings", f'Request sent. {resource["resource_name"]} belongs to {resource["department"]}, '
                  "so an admin needs to approve it. It is not reserved until they do.", "info")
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
    resources = _bookable(list_resources(active_only=True), b.get("user_role") or "student")
    form = Form(
        Div(
            Field("booking_date", value=b["booking_date"], type="date", min=date.today().isoformat()),
            Field("start_time", value=b["start_time"], type="time", step=1800, data_future_on="booking_date",
                  help_text="Opening hours and the longest booking depend on the resource (shown on each card)"),
            Field("end_time", value=b["end_time"], type="time", step=1800, data_after="start_time",
                  help_text="24:00 is midnight at the end of the day"),
            ResourcePicker(resources, selected=str(b["resource_id"]),
                           booked=_booked_for(b["booking_date"], b["start_time"], b["end_time"], exclude_id=bid),
                           unavailable=_blocked_for(b["booking_date"], b["start_time"], b["end_time"]),
                           rules={r["resource_id"]: rule_for(r["resource_type"]) for r in resources},
                           start=b["start_time"], end=b["end_time"],
                           approval={r["resource_id"] for r in resources
                                     if outside_department(b.get("user_department"), r["department"])}),
            OverlapNotice(()),
            DepartmentNotice(),
            _class_size_field(str(b.get("attendees") or "")) if b.get("user_role") in ("staff", "admin") else None,
            TextArea_("purpose", value=b["purpose"] or ""),
            cls="form-grid",
        ),
        Hidden(name="back", value=back),
        Button("Save changes", cls="btn btn-primary", id="submit-booking", style="margin-top:18px"),
        A("Keep it as it is", href=back, cls="btn btn-ghost", style="margin-top:18px;margin-left:8px"),
        method="post", action=f"/bookings/{bid}/edit", data_exclude=str(bid),
    )
    who = "your booking" if b["user_id"] == user["user_id"] else f"{b['user_name']}'s booking"
    return Page(f'Change {b["resource_name"]}', *([Alert(msg, kind)] if msg else []),
                Card(f'Now: {_pretty_date(b["booking_date"])}, {b["start_time"]}–{b["end_time"]}', form,
                     hint=f"Changing {who}"),
                subtitle="Move it to another time or resource. The same rules apply as for a new booking.",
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


def _tries(session, bid):
    """Wrong check-in codes this person entered for this booking recently."""
    recent = [t for t in session.get("checkin_tries", {}).get(str(bid), []) if time.time() - t < CHECKIN_LOCKOUT]
    return recent


def _note_wrong_try(session, bid):
    tries = dict(session.get("checkin_tries", {}))
    tries[str(bid)] = _tries(session, bid) + [time.time()]
    session["checkin_tries"] = tries


@rt("/bookings/{bid}/checkin")
def get(bid: int, session, back: str = "/bookings", msg: str = "", kind: str = "error"):
    """Ask for the 4-digit code shown on the screen by the resource."""
    back = _back(back)
    booking, err = _attendance_target(session, bid)
    err = err or _check_in_problem(booking)
    if err:
        return go(back, err, "error")
    if is_admin(session):
        msg = msg or "As an admin at the desk you can check someone in without the room code."
        kind = "info"
    form = Form(
        Label("Room code", _for="code", cls="code-label"),
        Input(name="code", id="code", inputmode="numeric", pattern="[0-9]{4}", maxlength="4",
              autocomplete="one-time-code", autofocus=True, required=not is_admin(session),
              placeholder="0000", cls="code-input"),
        Hidden(name="back", value=back),
        Div(Button("Check in", cls="btn btn-primary"),
            A("Not now", href=back, cls="btn btn-ghost"), cls="row-actions", style="margin-top:16px;gap:8px"),
        method="post", action=f"/bookings/{bid}/checkin",
    )
    enter = Card(f'{booking["resource_name"]} · {booking["start_time"]}–{booking["end_time"]}',
                 P("Enter the 4-digit code on the screen by ",
                   Strong(f'{booking["resource_name"]} ({booking["building"]} {booking["room_code"]})'),
                   ". It changes every 20 seconds, so it shows you are really there.", cls="muted",
                   style="margin-bottom:16px"),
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
            return go(retry, "Too many wrong codes. Wait five minutes, or ask a member of staff to check you in.")
        if not checkin_codes.code_ok(CHECKIN_SECRET, booking["resource_id"], code):
            _note_wrong_try(session, bid)
            log_activity(me, "booking.checkin_failed", f"{_what(booking, me)} · wrong room code", booking_id=bid)
            left = CHECKIN_TRIES - len(_tries(session, bid))
            return go(retry, "That code is not right. Check the screen by the room and try again"
                      + (f" ({left} tries left)." if left else "."))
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
    if isinstance(path, str) and (path in ("/", "/bookings", "/requests", "/blocks", "/waitlist")
                                  or path.startswith(("/book?", "/availability", "/calendar", "/requests?"))) \
            and not path.startswith("//"):
        return path
    return "/bookings"


@rt("/bookings/{bid}/status")
def post(bid: int, session, to: str = "cancelled", back: str = "/bookings"):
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
    if not is_admin(session):
        # Students and staff may only cancel their own upcoming bookings, or withdraw their own requests.
        if (booking["user_id"] != user["user_id"] or to != "cancelled"
                or booking["status"] not in ("confirmed", "pending")):
            return go(back, "You can only cancel your own upcoming bookings.", "error")
        set_booking_status(bid, to)
        log_activity(user["user_id"], "request.withdrawn" if was_request else "booking.cancelled",
                     _what(booking, user["user_id"]), booking_id=bid)
        if not was_request:
            _freed(booking["resource_id"], booking["booking_date"])
        return go(back, "Request withdrawn." if was_request else "Booking cancelled.")

    # Admins. Approving and declining only make sense for a request.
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
    set_booking_status(bid, to)
    log_activity(user["user_id"], {"declined": "request.declined", "cancelled": "booking.cancelled",
                                   "completed": "booking.completed", "no_show": "booking.no_show"}.get(to, "booking." + to),
                 _what(booking, user["user_id"]) + (" · by an admin" if booking["user_id"] != user["user_id"] else ""),
                 booking_id=bid)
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
    return JSONResponse({"code": checkin_codes.room_code(CHECKIN_SECRET, rid),
                         "left": checkin_codes.seconds_left(), "period": checkin_codes.PERIOD})


@rt("/resources/{rid}/display")
def get(rid: int, session):
    guard = _display_guard(session)
    if guard:
        return guard
    r = get_resource(rid)
    if not r:
        return go("/resources", "Resource not found.", "error")
    today = date.today().isoformat()
    now = datetime.now().strftime("%H:%M")
    slots = slots_for(rid, today)
    current = next((s for s in slots if s["start_time"] <= now < s["end_time"]), None)
    upcoming = [s for s in slots if s["start_time"] > now][:3]
    code = checkin_codes.room_code(CHECKIN_SECRET, rid)
    left = checkin_codes.seconds_left()
    return Html(
        Head(Meta(charset="utf-8"), Meta(name="viewport", content="width=device-width, initial-scale=1"),
             Title(f'{r["resource_name"]} · check-in code'),
             Link(rel="stylesheet", href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@500;700;800&display=swap"),
             Style(ROOM_DISPLAY_CSS)),
        Body(
            Div(Span(I(), I(), I(), cls="shapes"), Span("Campus Booking"), cls="top"),
            Div(
                Div(r["resource_name"], cls="room"),
                Div(f'{r["building"]} {r["room_code"]}', cls="where"),
                Div("Check-in code", cls="label"),
                Div(*[Span(ch) for ch in code], cls="code", id="code", aria_live="polite"),
                Div(Div(cls="bar", id="bar", style=f"width:{left / checkin_codes.PERIOD * 100:.0f}%"), cls="track"),
                Div(Span(f"New code in {left}s", id="left"), cls="left"),
                Div("Open your booking in Campus Booking, press Check in and type this code.", cls="how"),
                cls="panel"),
            Div(Div(Strong("Now: "), (f'{current["start_time"]}–{current["end_time"]} · {current["user_name"]}'
                                       if current and not current.get("blocked") else
                                       f'Out of use: {current["purpose"]}' if current else "Free")),
                Div(Strong("Next: "), ", ".join(f'{s["start_time"]}–{s["end_time"]}' for s in upcoming) or "Nothing else today"),
                cls="today"),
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
.panel{background:#f2ede3;color:#161616;border-radius:36px;padding:44px 56px;text-align:center;width:min(640px,100%)}
.room{font-size:40px;font-weight:800;letter-spacing:-1px}.where{color:#6b665c;font-size:18px;margin-top:2px}
.label{margin-top:28px;font-size:14px;font-weight:700;text-transform:uppercase;letter-spacing:3px;color:#6b665c}
.code{display:flex;justify-content:center;gap:14px;margin-top:12px}
.code span{width:110px;height:140px;display:grid;place-items:center;font-size:96px;font-weight:800;border-radius:22px;
background:#fbf8f2;box-shadow:inset 0 0 0 3px #161616;font-variant-numeric:tabular-nums}
.code span:nth-child(1){background:#fbd9d4}.code span:nth-child(2){background:#d6def3}
.code span:nth-child(3){background:#fdedb8}.code span:nth-child(4){background:#e4ded2}
.track{height:10px;background:#e4ded2;border-radius:99px;margin-top:26px;overflow:hidden}
.bar{height:100%;background:#e63027;border-radius:99px;transition:width 1s linear}
.left{margin-top:10px;font-weight:700;color:#6b665c}
.how{margin-top:18px;font-size:16px;color:#4c4840}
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
    paint();
  }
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
  setInterval(function () { location.reload(); }, 10 * 60 * 1000);   // refresh "now / next" every 10 minutes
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
        Div(Button("Join the waitlist", cls="btn btn-primary"), A("Not now", href=back, cls="btn btn-ghost"),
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
    return go("/waitlist", f'You are number {place["position"]} in the queue for {r["resource_name"]}, '
                           f'{_pretty_date(d, "%a %d %b")} {start}–{end}. You will be offered it here if it frees up.')


@rt("/waitlist/{wid}/claim")
def post(wid: int, session):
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
    if not create_booking(w["resource_id"], user["user_id"], w["booking_date"], start, w["end_time"],
                          w["purpose"] or "From the waitlist"):
        return go("/waitlist", "Someone else has just taken that slot.", "error")
    set_wait_status(wid, "claimed", only_if=("offered",))
    log_activity(user["user_id"], "waitlist.claimed", _what({**w, "start_time": start, "user_name": ""}))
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


def _sweep_no_shows(force=False):
    if not force and time.time() - _last_sweep[0] < 30:
        return
    _last_sweep[0] = time.time()
    try:
        for row in release_no_shows():
            _note_released(row)
    except Exception:
        logger.exception("Could not release no-shows")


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


def _offer_banner(offers):
    """A banner for each live offer: claim it or pass."""
    out = []
    for w in offers:
        out.append(Div(
            Div(Strong(f'{w["resource_name"]} is free: {_pretty_date(w["booking_date"], "%a %d %b")}, '
                       f'{w["start_time"]}–{w["end_time"]}'),
                Div(f'You were first on the waitlist. Claim it by {w["offer_until"]} '
                    f'({w["minutes_left"]} min left) or it goes to the next person.', style="margin-top:2px")),
            Div(Form(Button("Claim it", cls="btn btn-primary btn-sm"), method="post",
                     action=f'/waitlist/{w["wait_id"]}/claim', style="display:inline"),
                Form(Button("No thanks", cls="btn btn-ghost btn-sm"), method="post",
                     action=f'/waitlist/{w["wait_id"]}/leave', style="display:inline"),
                cls="row-actions"),
            cls="alert warn offer",
            style="display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap"))
    return out


@rt("/waitlist")
def get(session, msg: str = "", kind: str = "ok"):
    _refresh_waitlist()
    user = current_user(session)
    admin = is_admin(session)
    blocks = [Alert(msg, kind)] if msg else []
    if admin:
        rows = [Tr(Cell(w["resource_name"], f'{w["building"]} {w["room_code"]}'),
                   Cell(_pretty_date(w["booking_date"]), f'{w["start_time"]}–{w["end_time"]}'),
                   Td(f'#{w["position"]}'), Cell(w["user_name"], w["purpose"] or ""),
                   Td(Span("Offered" if w["status"] == "offered" else "Waiting",
                           cls="badge pending" if w["status"] == "offered" else "badge completed")))
                for w in all_waiting()]
        demand = waitlist_demand()
        blocks += [
            Card("Everyone waiting", DataTable(["Resource", "Slot", "Place", "Who", "Status"], rows,
                                               empty_msg="Nobody is waiting for anything right now."), flush=True),
            Card("Most wanted, last 30 days",
                 HBarChart([(d["label"], d["value"], f'{d["claimed"]} got it') for d in demand]) if demand
                 else P("No waitlist activity yet.", cls="muted"),
                 hint="People queued for these after they were already booked: unmet demand"),
        ]
        return Page("Waitlist", *blocks, subtitle="Who is queuing for taken slots, and which resources are in demand.",
                    active="/waitlist", user=user)
    mine = my_waitlist(user["user_id"])
    blocks += _offer_banner([w for w in mine if w["status"] == "offered" and w["minutes_left"] > 0])

    def leave(w):
        return Form(Button("Leave queue", cls="btn btn-danger btn-sm"), method="post",
                    action=f'/waitlist/{w["wait_id"]}/leave', style="display:inline")
    rows = [Tr(Cell(w["resource_name"], f'{w["building"]} {w["room_code"]}'),
               Cell(_pretty_date(w["booking_date"]), f'{w["start_time"]}–{w["end_time"]}'),
               Td(Span(f'Offered to you, until {w["offer_until"]}', cls="badge pending") if w["status"] == "offered"
                  else Span(f'Number {w["position"]} in the queue', cls="badge completed")),
               Td(leave(w)))
            for w in mine]
    past = my_waitlist(user["user_id"], active=False, limit=10)
    names = {"claimed": "You got it", "expired": "Expired", "left": "You left"}
    history = [Tr(Cell(w["resource_name"], f'{w["building"]} {w["room_code"]}'),
                  Cell(_pretty_date(w["booking_date"]), f'{w["start_time"]}–{w["end_time"]}'),
                  Td(Span(names[w["status"]], cls="badge confirmed" if w["status"] == "claimed" else "badge completed")))
             for w in past]
    blocks += [
        Card("Your places", DataTable(["Resource", "Slot", "Status", ""], rows,
                                      empty_msg="You are not waiting for anything. When a slot you want is booked, "
                                                "open it on the Availability week view and choose Join waitlist."),
             hint=f"Up to {MAX_WAITS} at once", flush=True),
        Card("Earlier", DataTable(["Resource", "Slot", "Outcome"], history, empty_msg="Nothing yet."), flush=True),
    ]
    return Page("Waitlist", *blocks,
                subtitle=f"Queue for slots that are taken. If one frees up you get {OFFER_MINUTES} minutes to claim it.",
                active="/waitlist", user=user,
                actions=[A("Find a free room instead", href="/book", cls="btn btn-ghost")])


# ---------------- Requests (admins) ----------------
# Every booking that needs an admin's decision, with why: a second
# resource at the same time, or a resource owned by another department.
REQUEST_REASONS = {"": "All", "second": "Second resource", "department": "Outside department"}


def _request_reasons(b):
    """What makes this a request: what the person already holds then, and/or the department."""
    others = [o for o in my_overlaps(b["user_id"], b["booking_date"], b["start_time"], b["end_time"])
              if o["booking_id"] != b["booking_id"]]
    return others, outside_department(b["user_department"], b["resource_department"])


@rt("/requests")
def get(session, reason: str = "", msg: str = "", kind: str = "info"):
    guard = admin_only(session, "/")
    if guard:
        return guard
    reason = reason if reason in REQUEST_REASONS else ""
    back = "/requests" + (f"?reason={reason}" if reason else "")

    def act(b, to, label, style):
        return Form(Button(label, cls=f"btn {style} btn-sm"), method="post", style="display:inline",
                    action=f'/bookings/{b["booking_id"]}/status?to={to}&back={quote_plus(back)}')

    rows, counts = [], {"second": 0, "department": 0}
    for b in list_pending():
        others, other_dept = _request_reasons(b)
        counts["second"] += bool(others)
        counts["department"] += other_dept
        if (reason == "second" and not others) or (reason == "department" and not other_dept):
            continue
        taken = has_clash(b["resource_id"], b["booking_date"], b["start_time"], b["end_time"])
        why = [Div(Div("Already holds then", cls="cell-sub"), Div(o["resource_name"], cls="cell-main"),
                   Div(f'{o["start_time"]}–{o["end_time"]}' +
                       (" · awaiting approval" if o["status"] == "pending" else ""), cls="cell-sub"),
                   cls="held") for o in others]
        if other_dept:
            why.append(Div(Div("Outside own department", cls="cell-main"),
                           Div(f'{b["user_department"] or "No department"} → {b["resource_department"]}',
                               cls="cell-sub"), cls="held"))
        rows.append(Tr(
            Cell(b["resource_name"], f'{b["building"]} {b["room_code"]}'),
            Cell(_pretty_date(b["booking_date"]), f'{b["start_time"]}–{b["end_time"]}'),
            Cell(b["user_name"], b["university_id"]),
            Td(b["purpose"] or "—"),
            Td(*why or ["—"]),
            Td(Div(Span("Resource now taken", cls="badge cancelled") if taken
                   else act(b, "confirmed", "Approve", "btn-primary"),
                   act(b, "declined", "Decline", "btn-danger"),
                   A("Week", href=f'/book?view=week&rid={b["resource_id"]}&week={b["booking_date"]}',
                     cls="btn btn-ghost btn-sm"),
                   cls="row-actions")),
        ))
    total = counts["second"] + counts["department"]
    chips = Div(*[A(f"{label}" + (f" ({counts[key]})" if key else ""), href="/requests" + (f"?reason={key}" if key else ""),
                    cls="chip", aria_current="true" if key == reason else None)
                  for key, label in REQUEST_REASONS.items()], cls="chip-group", style="margin-bottom:16px")
    decided = list_activity(kind="request", limit=8)
    recent = [Tr(Td(a["at"][5:].replace("-", "/", 1)), Td(a["action"].split(".")[1].title()), Td(a["details"]),
                 Td(a["actor"])) for a in decided if a["action"] in ("request.approved", "request.declined")]
    return Page(
        "Requests", *([Alert(msg, kind)] if msg else []), chips,
        Card("Waiting for a decision",
             DataTable(["Resource", "When", "Requested by", "Reason given", "Why it needs approval", "Decision"], rows,
                       empty_msg="Nothing is waiting. New requests appear here."),
             hint="Oldest first. A request does not reserve the slot until it is approved.", flush=True),
        Card("Recently decided", DataTable(["When", "Decision", "Booking", "By"], recent,
                                           empty_msg="No decisions recorded yet."), flush=True),
        subtitle="Approve or decline bookings that need an admin: a second resource at once, or another department's.",
        active="/requests", user=current_user(session),
    )


# ---------------- Activity log (admins) ----------------
@rt("/activity")
def get(session, kind: str = "", q: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    kind = kind if kind in ACTIVITY_KINDS else ""
    q = q.strip()[:80]
    entries = list_activity(kind=kind, search=q)
    nice = {"signin.ok": "Signed in"}

    def label(action):
        if action in nice:
            return nice[action]
        area, verb = (action.split(".", 1) + [""])[:2]
        return f'{area.title()} {verb.replace("_", " ")}'

    rows = [Tr(Td(a["at"], style="white-space:nowrap;font-variant-numeric:tabular-nums"),
               Cell(a["actor"], (a["actor_role"] or "").title()),
               Td(Span(label(a["action"]), cls=f'badge {"cancelled" if a["action"].endswith(("cancelled", "declined", "removed", "deleted")) else "confirmed" if a["action"].endswith(("created", "approved", "checked_in")) else "completed"}')),
               Td(a["details"] or "—"))
            for a in entries]
    form = Form(SelectField("kind", list(ACTIVITY_KINDS.items()), value=kind, blank="Everything", label="Show"),
                Field("q", value=q, label="Search names or details", placeholder="e.g. AI Lab or Alex"),
                Button("Filter", cls="btn btn-primary"), cls="filters", method="get", action="/activity")
    return Page(
        "Activity log", Card("Filters", form),
        Card("Most recent first", DataTable(["When", "Who", "What", "Details"], rows,
                                            empty_msg="Nothing has been recorded yet."),
             hint=f"Showing {len(rows)}" + (" (latest 200)" if len(rows) == 200 else ""), flush=True),
        subtitle="Who did what and when: bookings, changes, approvals, blocks, resources and sign-ins.",
        active="/activity", user=current_user(session),
    )


# ---------------- Blocking a resource (admins) ----------------
# Admins do not book. When a resource must be kept free (maintenance, an
# exam, timetabled teaching, a university event) they block it: the slot
# is reserved like a booking, shows as "Unavailable" with its reason, and
# is left out of the analytics because it is not demand.
@rt("/blocks")
def get(session, msg: str = "", kind: str = "info"):
    guard = admin_only(session, "/")
    if guard:
        return guard
    return Page("Blocked times", *([Alert(msg, kind)] if msg else []), _blocks_card(list_blocks()),
                subtitle="Resources taken out of use for maintenance, exams, teaching or events.",
                active="/blocks", user=current_user(session),
                actions=[A("+ Block a resource", href="/blocks/new", cls="btn btn-primary")])


@rt("/blocks/new")
def get(session, msg: str = "", kind: str = "error", resource_id: str = "", d: str = "", at: str = ""):
    guard = admin_only(session, "/bookings")
    if guard:
        return guard
    day = parse_date(d)
    today, start, end = _slot_from(d, at, hours=2) or _default_slot()
    if day and day >= date.today() and not at:
        today = day.isoformat()
    resources = list_resources(active_only=True)
    form = Form(
        Div(
            Field("booking_date", value=today, type="date", min=date.today().isoformat(), label="Date"),
            Field("start_time", value=start, type="time", step=1800, min="00:00", max="23:30",
                  data_future_on="booking_date", label="From"),
            Field("end_time", value=end, type="time", step=1800, min="00:30", max="24:00",
                  data_after="start_time", label="Until", help_text="24:00 is midnight at the end of the day"),
            ResourcePicker(resources, selected=str(parse_int(resource_id, default="")),
                           booked=_booked_for(today, start, end),
                           unavailable=_blocked_for(today, start, end)),
            SelectField("reason", list(BLOCK_REASONS), value="Maintenance", label="Reason"),
            Field("details", label="Details (optional)", placeholder="e.g. projector repair, MSc exam"),
            cls="form-grid",
        ),
        Button("Block this time", cls="btn btn-primary", style="margin-top:18px"),
        A("Cancel", href="/bookings", cls="btn btn-ghost", style="margin-top:18px;margin-left:8px"),
        method="post", action="/blocks/new",
    )
    return Page("Block a resource", *([Alert(msg, kind)] if msg else []),
                Card("Take a resource out of use", form,
                     hint="Nobody can book it then. It is not counted as a booking in the reports."),
                subtitle="For maintenance, exams, timetabled teaching or university events.",
                active="/bookings", user=current_user(session))


@rt("/blocks/new")
def post(session, resource_id: str = "", booking_date: str = "", start_time: str = "",
         end_time: str = "", reason: str = "", details: str = ""):
    guard = admin_only(session, "/bookings")
    if guard:
        return guard
    start_time, end_time = start_time.strip(), end_time.strip()
    rid = parse_int(resource_id)
    resource = get_resource(rid) if rid else None
    label = reason if not details.strip() else f"{reason}: {details.strip()}"
    if not resource:
        err = "Choose a resource to block."
    elif reason not in BLOCK_REASONS:
        err = "Choose a reason for the block."
    else:
        err = booking_error(booking_date, start_time, end_time, label, open_hour=OPEN_HOUR, close_hour=CLOSE_HOUR)
    if not err and has_clash(rid, booking_date, start_time, end_time):
        err = (f'{resource["resource_name"]} is already booked or blocked during that time. '
               "Cancel or move that booking first, then block it.")
    if not err and not create_booking(rid, current_user(session)["user_id"], booking_date.strip(),
                                      start_time, end_time, label, status="blocked"):
        err = "That time has just been booked by someone else."
    if err:
        return go(f"/blocks/new?resource_id={rid}" if rid else "/blocks/new", err, "error")
    log_activity(current_user(session)["user_id"], "block.created",
                 f'{resource["resource_name"]} · {_pretty_date(booking_date.strip(), "%a %d %b")} '
                 f"{start_time}–{end_time} · {label}", resource_id=rid)
    return go("/blocks", f'{resource["resource_name"]} is blocked {start_time}–{end_time} on '
              f"{_pretty_date(booking_date.strip())} ({label}). Nobody can book it then.")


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
        rows += [("Booked by", "You" if mine else f'{b["user_name"]} ({b["university_id"]})'),
                 ("Purpose", b["purpose"] or "—")] + ([("Class size", f'{b["attendees"]} people')]
                                                      if b.get("attendees") else []) + [
                 ("Status", StatusBadge(b["status"]))]
        if b.get("resource_department") and (admin or mine) and pending:
            rows.append(("Department", b["resource_department"]))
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
    elif b["status"] == "confirmed" and b["booking_date"] >= date.today().isoformat() and (mine or admin):
        if mine:
            buttons += _attendance_buttons(b, back=back)      # check in / check out, when open
        if not b.get("checked_in"):
            buttons.append(act("cancelled", "Cancel booking", "btn-danger"))
        if admin:
            buttons.append(act("completed", "Mark completed", "btn-ghost"))
        if admin and _started_unchecked(b):
            buttons.append(Form(Button("Mark no-show", cls="btn btn-danger btn-sm"), method="post",
                                action=f'/bookings/{b["booking_id"]}/noshow?back={quote_plus(back)}'))
    future = (b["booking_date"] > date.today().isoformat() or
              (b["booking_date"] == date.today().isoformat() and b["end_time"] > datetime.now().strftime("%H:%M")))
    if b["status"] == "confirmed" and not mine and not admin and future:
        buttons.append(A("Join waitlist", cls="btn btn-primary btn-sm",
                         href=f'/waitlist/join?rid={b["resource_id"]}&d={b["booking_date"]}'
                              f'&start={b["start_time"]}&end={b["end_time"]}&back={quote_plus(back)}'))
    if private:
        note = ("Booked by someone else. Details are private. Join the waitlist to be offered it if it frees up."
                if future else "Booked by someone else. Details are private.")
    elif blocked:
        note = "An admin has taken this resource out of use, so it cannot be booked then."
    elif pending:
        note = "A request: it does not reserve the slot until an admin approves it."
    else:
        note = None
    swatch = BUILDING_COLOURS.get(b["building"], OTHER_COLOUR)[1] if not private else OTHER_COLOUR[1]
    return {"rows": rows, "buttons": buttons, "note": note, "private": private, "blocked": blocked,
            "swatch": "#3a372f" if blocked else swatch}


def _calendar_detail(b, user, staff, admin, back):
    """The details for one booking, as a <template> (the page's fallback when
    the side panel cannot load)."""
    parts = _booking_parts(b, user, staff, admin, back)
    rows, buttons, note = parts["rows"], parts["buttons"], parts["note"]
    return Template(
        Div(Span(cls="cd-swatch", style=f'background:{parts["swatch"]}'),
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
    status = ("Out of use" if parts["blocked"] else "Booked" if parts["private"] else
              STATUS_LABELS.get(b["status"], b["status"]))
    where = " · ".join(x for x in (b["building"], r.get("floor"), b["room_code"]) if x)
    return Div(
        Div(Span(cls="ri-swatch", style=f'background:{parts["swatch"]}'),
            Div(H2(b["resource_name"]),
                Div(f'{_pretty_date(b["booking_date"], "%A %d %B")} · {b["start_time"]}–{b["end_time"]}',
                    cls="ri-where")),
            Button("×", type="button", cls="ri-close", aria_label="Close"),
            cls="ri-head"),
        Div(Span(status, cls="badge " + ("completed" if parts["blocked"] or parts["private"]
                                         else b["status"])), cls="ri-status"),
        P(parts["note"], cls="ri-notes") if parts["note"] else None,
        Dl(*[x for k, v in parts["rows"] for x in (Dt(k), Dd(v))], cls="ri-facts"),
        Div(*parts["buttons"], cls="ri-actions") if parts["buttons"] else None,
        Div(H3("The room"),
            Div(where, cls="ri-where"),
            P(f'{r.get("capacity", "?")} {"person" if r.get("capacity") == 1 else "people"} · '
              f'{rule_for(b["resource_type"]).summary}', cls="ri-where"),
            Div(*[Span(f, cls="ri-chip") for f in features], cls="ri-chips") if features else None,
            Div(_info_button({"resource_id": b["resource_id"], "resource_name": b["resource_name"]},
                             label="More about this room"), cls="ri-actions", style="margin-top:10px"),
            cls="ri-section"),
        Div(H3("Where it is"),
            Div(Iframe(src=MAZEMAP_URL, title=f'Campus map around {b["building"]}', loading="lazy",
                       referrerpolicy="no-referrer", allow="fullscreen"), cls="ri-mapframe"),
            A(_icon_map(), "View on campus map", href=MAZEMAP_URL, target="_blank", rel="noopener noreferrer",
              cls="btn btn-ghost ri-map"),
            cls="ri-section"),
        cls="ri",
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


def _book_header(session, p, resources):
    """Tabs for the three views and the search bar they share."""
    view = p["view"]
    types = sorted({r["resource_type"] for r in resources})
    buildings = sorted({r["building"] for r in resources if r["building"]})
    tabs = Div(*[A(label, href=_book_url(p, view=v, limit=BOOK_PAGE_SIZE),
                   aria_current="true" if v == view else None) for v, label in BOOK_VIEWS.items()],
               cls="cal-toggle", role="group", aria_label="View")
    timed = view == "list"
    fields = [
        Field("d", value=p["d"], type="date", label="Date" if view != "week" else "Week of",
              min=date.today().isoformat() if view == "list" else None),
        Field("start", value=p["start"], type="time", step=1800, label="From", data_future_on="d") if timed else None,
        Field("end", value=p["end"], type="time", step=1800, label="Until", data_after="start") if timed else None,
        Field("people", value=str(p["people"] or ""), type="number", min=1, max=999, label="People",
              placeholder="any"),
        SelectField("rtype", types, value=p["rtype"], blank="Any type", label="Type"),
        SelectField("building", buildings, value=p["building"], blank="Any building", label="Building"),
        Field("q", value=p["q"], type="search", label="Search", placeholder="Room, code or equipment"),
    ]
    quick = Div(
        Span("Quick:", cls="bq-label"),
        *[Button(label, type="button", cls="chip", data_preset=key) for key, label in
          (("now", "Now"), ("hour", "In 1 hour"), ("afternoon", "This afternoon"), ("tomorrow", "Tomorrow 10:00"))],
        Span("For:", cls="bq-label"),
        *[Button(label, type="button", cls="chip", data_duration=str(mins),
                 aria_current="true" if minutes_between(p["start"], p["end"]) == mins else None)
          for mins, label in ((30, "30 min"), (60, "1 hr"), (120, "2 hrs"), (180, "3 hrs"))],
        cls="book-quick") if timed else None
    form = Form(
        Hidden(name="view", value=view),
        Hidden(name="rid", value=p["rid"]) if p["rid"] and view == "week" else None,
        Div(*[f for f in fields if f is not None], cls="book-bar"),
        Div(Label(Input(type="checkbox", name="access", value="1", checked=bool(p["access"])), " Step-free access",
                  cls="rp-toggle"),
            Label(Input(type="checkbox", name="taken", value="1", checked=bool(p["taken"])), " Show booked rooms too",
                  cls="rp-toggle") if timed else None,
            Button("Search", cls="btn btn-primary"),
            A("Clear", href=f"/book?view={view}", cls="btn btn-ghost"),
            cls="book-actions"),
        quick,
        method="get", action="/book", cls="book-form", id="book-form",
    )
    return [tabs, Div(form, cls="card book-card")]


def _book_again(user, resources):
    """The rooms this person books most, as one-tap shortcuts."""
    from collections import Counter
    history = list_bookings(upcoming=None, user_id=user["user_id"], limit=60)
    counts = Counter(b["resource_id"] for b in history if b["status"] in ("confirmed", "completed"))
    by_id = {r["resource_id"]: r for r in resources}
    return [by_id[rid] for rid, _ in counts.most_common(4) if rid in by_id][:3]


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
                              *[A(f'{r["icon"]} {r["resource_name"]}', href=_confirm_url(r, p), cls="chip")
                                for r in again], cls="book-again"))
    if err:
        blocks.append(Alert(err, "error"))
        return Page("Book a room", *blocks, subtitle="Search once, then see the list, the day or the week.",
                    active="/book", user=user)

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
            free.append((r, f"Free until {nxt}" if nxt else (f"Free until {closes}" if closes else "Free all evening")))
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
        where = " · ".join(x for x in (r["building"], r.get("floor"), r["room_code"]) if x)
        return Div(
            Span(r["icon"], cls="rp-icon", aria_hidden="true"),
            Div(Div(r["resource_name"], Span("Best match", cls="badge confirmed bm") if best else None, cls="bl-name"),
                Div(where, cls="bl-meta"),
                Div(f'{r["resource_type"]} · {r["capacity"]} {"person" if r["capacity"] == 1 else "people"}'
                    f' · {rule.hours_text}' + (" · staff only" if rule.staff_only else ""), cls="bl-meta"),
                Div(f'{r["department"]} · needs admin approval', cls="rp-rule approval") if needs else None,
                cls="bl-text"),
            Div(Span(state if not is_free else "Free", cls="badge " + ("confirmed" if is_free else "cancelled"
                                                                       if state == "Booked" else "completed")),
                Div(note, cls="bl-note") if note else None, cls="bl-state"),
            Div(act, _info_button(r, label="Info"), cls="row-actions bl-act"),
            cls="bl-row" + (" best" if best else "") + ("" if is_free else " busy"))

    rows = [row(r, "Free", note, True, best=(i == 0 and bool(p["people"]))) for i, (r, note) in enumerate(free)]
    if p["taken"]:
        rows += [row(r, state, note, False) for r, state, note in busy]
    total = len(rows)
    shown = rows[:p["limit"]]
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
            return A(f"{h} hr later", cls="chip",
                     href=_book_url(p, start=f"{s // 60:02d}:{s % 60:02d}", end=f"{e // 60:02d}:{e % 60:02d}"))
        tomorrow = (parse_date(p["d"]) + timedelta(days=1)).isoformat()
        suggestions = Div(Span("Nothing free then. Try:", cls="bq-label"), later(1), later(2),
                          A("Same time tomorrow", href=_book_url(p, d=tomorrow), cls="chip"), cls="book-again")
    blocks.append(Card(
        f"{summary} · {when}",
        suggestions,
        Div(*shown, cls="bl-list") if shown else P("No rooms match. Try fewer filters.", cls="muted"),
        A(f"Show {min(BOOK_PAGE_SIZE, total - len(shown))} more", href=_book_url(p, limit=p["limit"] + BOOK_PAGE_SIZE),
          cls="rp-more", style="display:block;text-align:center;text-decoration:none") if total > len(shown) else None,
        P(f"Left out: {why}." + ("" if p["taken"] else " "),
          A("Show booked rooms too", href=_book_url(p, taken="1")) if not p["taken"] and left_out["already booked"]
          else None, cls="cal-more") if why else None,
        hint=("Smallest room that fits first; your own department's before others" if p["people"]
              else "Add how many people to see the best fit first")))
    return Page("Book a room", *blocks, subtitle="Search once, then see the list, the day or the week.",
                active="/book", user=user)


def _book_day(session, p):
    user = current_user(session)
    staff, admin = is_staff(session), is_admin(session)
    everything = list_resources(active_only=True)
    rooms = [r for r in _filter_rooms(everything, p) if r["capacity"] >= (p["people"] or 1)]
    d = p["d"]
    rows = []
    booked = slots_on(d)                        # one query for every resource's slots
    for r in rooms:
        slots = booked.get(r["resource_id"], [])
        used = sum(_hours(s["start_time"], s["end_time"]) for s in slots)
        rule = rule_for(r["resource_type"])
        # A block shows its reason to everyone, so people know why it cannot be booked.
        # Privacy: only staff see who made a booking. Students just see the slot is taken.
        slot_spans = [Span(f'{s["start_time"]}–{s["end_time"]} Unavailable: {s["purpose"]}', cls="slot blocked")
                      if s.get("blocked") else
                      Span(f'{s["start_time"]}–{s["end_time"]} ' + (s["user_name"] if staff else "Booked"),
                           cls="slot") for s in slots]
        if not slot_spans:
            slot_spans = [Span("Free all day" if rule.always_open else f"Free {rule.hours_text}", cls="slot free")]
        rows.append(Tr(
            Cell(f'{r["icon"]} {r["resource_name"]}', f'{r["building"]} {r["room_code"]} · {rule.hours_text}'),
            Td(*slot_spans),
            Td(f'{max((rule.close_hour - rule.open_hour) - used, 0):g} hrs free'),
            # The buttons sit in a flex row INSIDE the cell: making the cell itself
            # a flex box takes it out of the table layout and breaks the row lines.
            Td(Div(_info_button(r, label="Info"),
                   A("Week", href=_book_url(p, view="week", rid=str(r["resource_id"]), week=d),
                     cls="btn btn-ghost btn-sm"),
                   A("Block", href=f'/blocks/new?resource_id={r["resource_id"]}&d={d}', cls="btn btn-ghost btn-sm")
                   if admin else
                   Span("Staff only", cls="badge completed") if rule.staff_only and not staff else
                   A("Book", href=f'/bookings/new?resource_id={r["resource_id"]}&d={d}', cls="btn btn-primary btn-sm"),
                   cls="row-actions", style="flex-wrap:nowrap")),
        ))
    pretty = _pretty_date(d, "%A %d %B %Y")
    return Page(
        "Book a room", *_book_header(session, p, everything),
        Card(f"{len(rooms)} rooms on {pretty}", DataTable(["Resource", "Booked slots", "Free hours", ""], rows,
                                                           empty_msg="No rooms match. Try fewer filters.")),
        subtitle="Search once, then see the list, the day or the week.",
        active="/book", user=user,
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
    shown = [r for r in _filter_rooms(resources, p) if r["capacity"] >= (p["people"] or 1)]
    chosen = next((r for r in resources if str(r["resource_id"]) == p["rid"]), None)
    keep = {r["resource_id"] for r in ([chosen] if chosen else shown)}
    full = p["hours"] == "all"
    here = _book_url(p, view="week", week=monday.isoformat())

    events, details = [], []
    for b in got["rows"]:
        if b["resource_id"] not in keep:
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
            "title": b["resource_name"], "sub": f'{b["start_time"]}–{b["end_time"]} · {who}',
            "colours": colours, "cls": cls, "detail": f'd-{b["booking_id"]}',
            "tip": f'{b["resource_name"]}, {b["start_time"]}–{b["end_time"]}: {who}',
            # Clicking it opens the side panel (the <template> is the fallback).
            "panel": f'/bookings/{b["booking_id"]}/panel?back={quote_plus(here)}',
        })
        details.append(_calendar_detail(b, user, staff, admin, here))

    # Compact by default: 08:00-20:00, or the chosen resource's opening hours.
    closed = None
    first, last = 8, 20
    if chosen or p["rtype"]:
        rule = rule_for(chosen["resource_type"] if chosen else p["rtype"])
        closed = (rule.open_hour, rule.close_hour)
        if not rule.always_open:
            first, last = rule.open_hour, rule.close_hour
    if full:
        first, last = 0, 24
    timed = [e for e in events if e["end"] - e["start"] < 12 * 60]
    outside = sum(1 for e in timed if e["start"] < first * 60 or e["end"] > last * 60)

    # An empty slot: admins block it; everyone else books it (the chosen room,
    # or the list of rooms free at that time).
    if admin:
        new_url = "/blocks/new" + (f'?resource_id={chosen["resource_id"]}' if chosen else "")
    elif chosen:
        new_url = f'/bookings/new?resource_id={chosen["resource_id"]}'
    else:
        new_url = _book_url({**p, "d": "", "start": "", "end": "", "week": ""}, view="list")
    now = datetime.now()

    def week_link(label, d):
        return A(label, href=_book_url(p, view="week", week=d.isoformat(), d=d.isoformat()),
                 cls="btn btn-ghost btn-sm")

    title = f'{days[0].strftime("%d %b")} – {days[-1].strftime("%d %b %Y")}'
    hours_link = _book_url(p, view="week", week=monday.isoformat(), hours="" if full else "all")
    bar = Div(H2(title), Span(cls="spacer"),
              week_link("← Previous", monday - timedelta(days=7)), week_link("This week", today),
              week_link("Next →", monday + timedelta(days=7)),
              A("Working hours" if full else "All 24 hours", href=hours_link, cls="btn btn-ghost btn-sm"),
              cls="cal-bar")
    more = (P(f"{outside} booking{'s' if outside != 1 else ''} this week fall outside "
              f"{first:02d}:00–{last:02d}:00. ", A("Show all 24 hours", href=hours_link), cls="cal-more")
            if outside and not full else None)
    legend = Div(*[Span(I(style=f"background:{bg};box-shadow:inset 0 0 0 1px {fg}33"), name)
                   for name, (bg, fg) in BUILDING_COLOURS.items()],
                 *([Span(I(style=f"background:{OTHER_COLOUR[0]}"), "Booked by someone else")] if not staff else []),
                 Span(I(style="background:repeating-linear-gradient(135deg,#e4ded2 0 3px,#f3efe7 3px 6px)"), "Out of use"),
                 Span(I(style="box-shadow:inset 0 0 0 2px #161616"), "Yours"),
                 Span("Click a booking for details · click an empty slot to " + ("block it" if admin else "book it")),
                 cls="wcal-legend")
    focus = (Div(Span(f'Showing only {chosen["resource_name"]}: {rule_for(chosen["resource_type"]).summary}'),
                 _info_button(chosen, label="Info"),
                 A("Show all rooms", href=_book_url(p, view="week", rid=""), cls="btn btn-ghost btn-sm"),
                 cls="alert info", style="display:flex;gap:10px;align-items:center;flex-wrap:wrap")
             if chosen else None)
    return Page(
        "Book a room", *([Alert(msg, kind)] if msg else []), *_book_header(session, p, resources), focus,
        Card(f"Week · {len(keep)} room{'s' if len(keep) != 1 else ''}", bar,
             WeekCalendar(days, first, last, events, today=today,
                          now_minutes=now.hour * 60 + now.minute, closed=closed, new_url=new_url),
             more, legend, hint="Pick a room's Week button to see only that room"),
        *details, CalendarDialog(),
        subtitle="Search once, then see the list, the day or the week.",
        active="/book", user=user,
    )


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


# ---------------- Reports (staff only) ----------------
@rt("/reports/busiest")
def get(session, days: str = "", which: str = "", page: str = "/reports"):
    """Just the 'Busiest times of day' card, for the period buttons to swap in."""
    guard = admin_only(session, "/")
    if guard:
        return guard
    return HTMLResponse(to_xml(_busiest_card(days, which, page="/" if page == "/" else "/reports")))


@rt("/reports")
def get(session, days: str = "", which: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    days, which = clean_period(days, which)
    got = _together(
        kpis=kpis, buildings=by_building, types=bookings_by_type, usage=resource_usage,
        weeks=lambda: weekly_trend(8, 4), hours=lambda: hourly_demand(days, which),
    )
    k = got["kpis"]
    today = date.today()
    buildings = [(b["label"] or "Unspecified", b["value"],
                  f'{b["cancelled"]} cancelled ({round((b["cancelled"] / b["value"]) * 100) if b["value"] else 0}%)',
                  f'/reports/building?name={quote_plus(b["label"])}' if b["label"] else None)
                 for b in got["buildings"]]
    return Page(
        "Reports",
        Card("What the data says", Insights(insights(got["types"], got["usage"], got["hours"], k)),
             hint="Plain-language findings to guide where to invest"),
        Card("Service-level KPIs",
             StatsRow(
                 Stat("Total bookings", k["total_bookings"],
                      note=f'{_pretty_date(k["period_from"], "%d %b")} – {_pretty_date(k["period_to"], "%d %b %Y")}'),
                 Stat("Hours booked", f'{k["booked_hours"]:g}',
                      note=f'{k["average_hours"]:g} hours per booking on average'),
                 Stat("Cancellation rate", k["cancellation_rate"], unit="%",
                      note=f'{k["cancelled_bookings"]} cancelled',
                      tone="warn" if k["cancellation_rate"] > 12 else ""),
                 Stat("No-show rate", k["no_show_rate"], unit="%",
                      note=f'{k["no_show_bookings"]} not attended',
                      tone="warn" if k["no_show_rate"] > 8 else ""),
             ),
             StatsRow(
                 Stat("Checked in", k["checked_in"], unit="bookings", note="the person confirmed they arrived"),
                 Stat("Left early", k["left_early"], unit="bookings", note="checked out before the booked end"),
                 Stat("Time handed back", f'{k["hours_handed_back"]:g}', unit="hours",
                      note="freed for others by checking out early"),
                 Stat("Typical early finish", _length(round(k["hours_handed_back"] * 60 / k["left_early"]))
                      if k["left_early"] else "—", note="handed back per early check-out"),
             ), hint="Last 30 days"),
        Card("Browse by date",
             Div(Div(_jump_form(today, "week"),
                     style="display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end"),
                 Div(A("Last week", href=f"/reports/week/{(today - timedelta(days=7)).isoformat()}", cls="btn btn-ghost btn-sm"),
                     A("This week", href=f"/reports/week/{today.isoformat()}", cls="btn btn-ghost btn-sm"),
                     A("Next week", href=f"/reports/week/{(today + timedelta(days=7)).isoformat()}", cls="btn btn-ghost btn-sm"),
                     A("Last month", href=f"/reports/month/{(today.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')}", cls="btn btn-ghost btn-sm"),
                     A("This month", href=f"/reports/month/{today.strftime('%Y-%m')}", cls="btn btn-ghost btn-sm"),
                     A("Next month", href=f"/reports/month/{(today.replace(day=1) + timedelta(days=32)).strftime('%Y-%m')}", cls="btn btn-ghost btn-sm"),
                     cls="row-actions", style="margin-top:14px;gap:8px"),
                 ),
             hint="Open any week or month, past or future"),
        Div(Card("Bookings per week", _week_chart(8, 4, got["weeks"]), hint="Last 8 weeks and next 4"),
            _busiest_card(days, which, page="/reports", data=got["hours"]),
            cls="two-col"),
        Div(Card("Bookings by resource type",
                 HBarChart([(r["label"], r["value"], "", f'/reports/type?name={quote_plus(r["label"])}')
                            for r in got["types"]]), hint="All time"),
            Card("Bookings by building", HBarChart(buildings), hint="All time"),
            cls="two-col"),
        subtitle="Service-level analytics for the last 30 days.",
        active="/reports", user=current_user(session),
    )


# ---------------- Reports: the full breakdown behind one bar ----------------
def _breakdown_page(session, d):
    """Everything about one week, hour, resource type or building."""
    kind, plural = d["kind"], lambda n, word: f'{n} {word}{"" if n == 1 else "s"}'
    back = A("← Back to reports", href="/reports", cls="back-link")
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
            Stat("Hours booked", f'{d["hours"]:g}', note=f'{d["average_hours"]:g} hours per booking on average'),
            Stat("People", d["people"], note="different people made these bookings"),
            Stat("Most booked", top[0], note=f'{plural(top[1], "booking")}, {top[2]:g} hours'),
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
    types = Card("By resource type", HBarChart([(n, c, f"{h:g} hours") for n, c, h in d["by_type"]]))
    buildings = Card("By building", HBarChart([(n or "Unspecified", c, f"{h:g} hours")
                                               for n, c, h in d["by_building"]]))
    resources = Card("Most booked resources", HBarChart([(n, c, f"{h:g} hours") for n, c, h in d["top_resources"]]),
                     hint="Top 8")
    people = Card("Who booked the most", HBarChart(d["top_people"]), hint="Top 6")
    outcome = Card("How the bookings ended",
                   HBarChart([(STATUS_LABELS[code], n, f'{round(n / d["total"] * 100)}%') for code, n in d["by_status"]]))

    # Leave out the chart that would only repeat the thing being looked at.
    first = [over_time, hours] if kind in ("week", "month", "type", "building") else [weekdays, over_time]
    second = {"week": [types, buildings], "month": [types, buildings], "hour": [types, buildings],
              "type": [resources, buildings], "building": [resources, types]}[kind]
    third = [weekdays, outcome] if kind in ("type", "building") else [resources, outcome]
    if kind == "month":
        third = [resources, weekdays]

    shown = d["rows"][:50]
    table_rows = [
        Tr(Cell(_pretty_date(b["booking_date"]), f'{b["start_time"]}–{b["end_time"]}'),
           Cell(b["resource_name"], f'{b["building"]} {b["room_code"]}'),
           Td(b["resource_type"]),
           Cell(b["user_name"], b["university_id"]),
           Td(b["purpose"] or "—"), Td(StatusBadge(b["status"])))
        for b in shown
    ]
    return Page(
        d["title"], back, nav,
        Card("At a glance", *tiles),
        Div(*first, cls="two-col"), Div(*second, cls="two-col"), Div(*third, cls="two-col"),
        Div(people, outcome, cls="two-col") if kind == "month" else people,
        Card("Every booking", DataTable(["When", "Resource", "Type", "Booked by", "Purpose", "Status"], table_rows),
             hint=f'Showing {len(shown)} of {d["total"]}' if d["total"] > len(shown) else plural(d["total"], "booking"),
             flush=True),
        subtitle=d["period"], active="/reports", user=current_user(session),
    )


@rt("/reports/week/{start}")
def get(session, start: str):
    guard = admin_only(session, "/")
    if guard:
        return guard
    day = parse_date(start)
    if not day:
        return go("/reports", "That week could not be found.", "error")
    return _breakdown_page(session, deep_dive("week", day))


@rt("/reports/month/{ym}")
def get(session, ym: str):
    guard = admin_only(session, "/")
    if guard:
        return guard
    first = parse_date(f"{ym}-01")
    if not first:
        return go("/reports", "That month could not be found.", "error")
    return _breakdown_page(session, deep_dive("month", first))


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
def get(session, hour: str, days: str = "", which: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    h = parse_int(hour, min_val=0, max_val=23)
    if h is None:
        return go("/reports", "That hour could not be found.", "error")
    days, which = clean_period(days, which)
    return _breakdown_page(session, deep_dive("hour", h, days=days, which=which))


@rt("/reports/type")
def get(session, name: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    if name not in type_names():
        return go("/reports", "That resource type could not be found.", "error")
    return _breakdown_page(session, deep_dive("type", name))


@rt("/reports/building")
def get(session, name: str = ""):
    guard = admin_only(session, "/")
    if guard:
        return guard
    name = name.strip()[:MAX_NAME]
    if not name:
        return go("/reports", "That building could not be found.", "error")
    return _breakdown_page(session, deep_dive("building", name))


# ---------------- Entry point ----------------
if __name__ == "__main__":
    port = parse_int(os.environ.get("PORT") or os.environ.get("APP_PORT"), default=8080, max_val=65535)
    is_cloud = "PORT" in os.environ
    serve(host="0.0.0.0", port=port, reload=not is_cloud)
