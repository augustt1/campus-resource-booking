# main.py
# ------------------------------------------------------------
# Application entry point and route handlers.
#
# Access control: everyone must sign in (Supabase Auth, see auth.py).
# Each account is a "student" or "staff" (stored in the `profiles`
# table). Students manage their own bookings; staff can also manage
# every booking, manage resources and see reports.
# ------------------------------------------------------------
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import quote_plus

from dotenv import load_dotenv
from fasthtml.common import *

import auth
from validation import (check_in_error, check_out_error, early_finish, minutes_between,
                        CHECK_IN_OPENS)
from validation import parse_date, parse_time, parse_int, safe_kind, booking_error, resource_error, MAX_CAPACITY, MAX_NAME
from db import (
    OPEN_HOUR, CLOSE_HOUR, PARALLEL_READS, STATUSES, STATUS_LABELS, MAX_PENDING_REQUESTS, type_names, get_profile,
    list_resources, get_resource, create_resource, update_resource, delete_resource,
    list_bookings, get_booking, has_clash, booked_resource_ids, create_booking,
    set_booking_status, slots_for, slots_on, bookings_on, check_in, check_out, my_overlaps, count_pending, list_pending, approve_booking,
)
from analytics import (kpis, bookings_by_type, weekly_trend, most_booked, by_building,
                       today_snapshot, hourly_demand, deep_dive, clean_period, PERIODS, DAY_FILTERS)
from ui import (
    Page, Alert, Card, Stat, StatsRow, StatusBadge, Cell, DataTable, DetailList,
    Field, SelectField, TextArea_, ResourcePicker, OverlapNotice, ListingCard, ColumnChart, HBarChart,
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


app, rt = fast_app(
    hdrs=(),
    before=Beforeware(require_sign_in, skip=PUBLIC_PATHS),
    secret_key=os.environ.get("SESSION_SECRET"),
    exception_handlers={Exception: error_page},
)


# ---------------- helpers ----------------
def current_user(session):
    return session.get("user")


def is_staff(session):
    user = session.get("user")
    return bool(user) and user["role"] == "staff"


def staff_only(session, redirect_to="/"):
    if not is_staff(session):
        return go(redirect_to, "Staff access only.", "error")
    return None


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


ALWAYS_OPEN = (OPEN_HOUR, CLOSE_HOUR) == (0, 24)
HOURS_TEXT = "Open 24 hours, every day" if ALWAYS_OPEN else f"Campus open {OPEN_HOUR:02d}:00–{CLOSE_HOUR:02d}:00"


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
    }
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
    if b.get("booked_end"):
        back = minutes_between(b["end_time"], b["booked_end"])
        return f'Left early at {b["checked_out"]}, {_length(back)} handed back'
    if b.get("checked_out"):
        return f'Checked in {b["checked_in"]}, out {b["checked_out"]}'
    if b.get("checked_in"):
        return f'Checked in at {b["checked_in"]}'
    return None


def _attendance_buttons(b, back="/bookings"):
    """Check in / Check out buttons for a booking, when either is allowed right now."""
    def button(action, label, style):
        return Form(Button(label, cls=f"btn {style} btn-sm"), Hidden(name="back", value=back), method="post",
                    action=f'/bookings/{b["booking_id"]}/{action}', style="display:inline")
    if not check_in_error(b):
        return [button("checkin", "Check in", "btn-primary")]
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


def _busiest_card(days=30, which="all", page="/reports", data=None):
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


def _staff_overview(days=30, which="all"):
    """What a member of staff needs first: today, then the trend."""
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
                   if t["in_use_now"] else "resources with a booking running"), href="/availability"),
        Stat("Bookings today", t["bookings_today"],
             note=f'{t["still_to_come"]} still to come' if t["still_to_come"] else "none still to come"),
        Stat("Awaiting your approval", waiting,
             note="Review requests" if waiting else "nothing waiting",
             tone="warn" if waiting else "", href="/bookings"),
        Stat("Last 7 days", t["last_7_days"], unit="bookings", note=trend,
             note_tone="up" if change > 0 else "down" if change < 0 else ""),
    )

    now = datetime.now().strftime("%H:%M")
    rows = []
    for b in got["schedule"]:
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
    return [
        Card("Today on campus", tiles, hint=_pretty_date(date.today().isoformat(), "%A %d %B")),
        Div(Card("Bookings per week", _week_chart(8, 4, got["weeks"]), hint="Last 8 weeks and next 4"),
            _busiest_card(days, which, page="/", data=got["hours"]),
            cls="two-col"),
        Card("Today's schedule",
             DataTable(["Time", "Resource", "Booked by", "Purpose", ""], rows,
                       empty_msg="Nothing is booked for today."),
             hint="Every booking across campus", flush=True),
    ]


@rt("/")
def get(session, msg: str = "", kind: str = "info", days: str = "", which: str = ""):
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
            body=f'{r["hours"]:g} hours booked recently',
            action=A("Check availability", href=f'/availability?rtype={quote_plus(r["resource_type"])}',
                     cls="btn btn-ghost btn-sm"),
        )
        for r in most_booked(3)
    ]

    blocks = [Alert(msg, kind)] if msg else []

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

    if is_staff(session):
        blocks += _staff_overview(days, which)

    blocks.append(Card("My upcoming bookings",
                        DataTable(["Resource", "Date", "Time", "Purpose", "Status"], rows,
                                   empty_msg="You have no upcoming bookings."), flush=True))
    blocks.append(Card("Most in-demand resources",
                        Div(*popular_cards, cls="listing-grid") if popular_cards
                        else P("No bookings have been made yet.", cls="muted")))

    return Page(
        f'Welcome, {user["first_name"]}', *blocks,
        subtitle="Your bookings and what is in demand across campus.",
        active="/", user=user,
        actions=[A("+ New booking", href="/bookings/new", cls="btn btn-primary"),
                 A("Check availability", href="/availability", cls="btn btn-ghost")],
    )


# ---------------- Resources ----------------
@rt("/resources")
def get(session, msg: str = "", kind: str = "info", rtype: str = ""):
    user = current_user(session)
    staff = is_staff(session)
    types = type_names()
    unknown_type = bool(rtype) and rtype not in types
    if unknown_type:
        rtype = ""
    resources = list_resources(rtype=rtype)

    def row(r):
        cells = [
            Cell(f'{r["icon"]} {r["resource_name"]}', r["notes"] or ""),
            Td(r["resource_type"]), Td(r["room_code"]), Td(r["capacity"]),
            Td(Span("Active", cls="badge confirmed") if r["is_active"] else Span("Inactive", cls="badge inactive")),
        ]
        if staff:
            cells.append(Td(Div(
                A("Edit", href=f'/resources/{r["resource_id"]}/edit', cls="btn btn-ghost btn-sm"),
                Form(Button("Delete", cls="btn btn-danger btn-sm"),
                     method="post", action=f'/resources/{r["resource_id"]}/delete', style="display:inline"),
                cls="row-actions")))
        return Tr(*cells)

    headers = ["Resource", "Type", "Room", "Capacity", "Status"] + (["Actions"] if staff else [])
    rows = [row(r) for r in resources]

    blocks = [Alert(msg, kind)] if msg else []
    if unknown_type:
        blocks.append(Alert("Unknown resource type ignored; showing all types.", "warn"))
    blocks.append(Form(SelectField("rtype", types, value=rtype, blank="All types", label="Resource type"),
                        Button("Filter", cls="btn btn-ghost"),
                        cls="filters", method="get", action="/resources"))
    blocks.append(Card("All resources", DataTable(headers, rows, empty_msg="No resources match that filter."), flush=True))

    return Page(
        "Resources", *blocks,
        subtitle="Browse all bookable resources on campus.",
        active="/resources", user=user,
        actions=[A("+ Add resource", href="/resources/new", cls="btn btn-primary")] if staff else None,
    )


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
    guard = staff_only(session, "/resources")
    if guard:
        return guard
    return Page("New resource", Card("Add a new bookable item", _resource_form()),
                active="/resources", user=current_user(session))


@rt("/resources/new")
def post(session, resource_name: str = "", resource_type: str = "", capacity: str = "1",
         building: str = "", room_code: str = "", notes: str = "", is_active: str = "1"):
    guard = staff_only(session, "/resources")
    if guard:
        return guard
    err = resource_error(resource_name, resource_type, capacity, is_active, type_names())
    if err:
        return go("/resources", err, "error")
    create_resource(resource_name.strip(), resource_type, building.strip(), room_code.strip(),
                     int(capacity), notes.strip(), is_active == "1")
    return go("/resources", "Resource created.")


@rt("/resources/{rid}/edit")
def get(rid: int, session):
    guard = staff_only(session, "/resources")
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
    guard = staff_only(session, "/resources")
    if guard:
        return guard
    if not get_resource(rid):
        return go("/resources", "Resource not found.", "error")
    err = resource_error(resource_name, resource_type, capacity, is_active, type_names())
    if err:
        return go("/resources", err, "error")
    update_resource(rid, resource_name.strip(), resource_type, building.strip(), room_code.strip(),
                     int(capacity), notes.strip(), is_active == "1")
    return go("/resources", "Resource updated.")


@rt("/resources/{rid}/delete")
def post(rid: int, session):
    guard = staff_only(session, "/resources")
    if guard:
        return guard
    if not get_resource(rid):
        return go("/resources", "Resource not found.", "error")
    if not delete_resource(rid):
        return go("/resources",
                  "This resource has bookings, so it cannot be deleted. Edit it and set it to Inactive instead.",
                  "error")
    return go("/resources", "Resource deleted.")


# ---------------- Bookings ----------------
@rt("/bookings")
def get(session, msg: str = "", kind: str = "info"):
    user = current_user(session)
    staff = is_staff(session)
    # Staff see every booking; students see only their own.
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
            buttons = _attendance_buttons(b)
            # Once someone has checked in, they finish by checking out rather than cancelling.
            if not b.get("checked_in"):
                buttons.append(act(b, "cancelled", "Withdraw" if pending and not staff else "Cancel", "btn-danger"))
            if staff and not pending:
                buttons.append(act(b, "completed", "Complete", "btn-ghost"))
            cells.append(Td(Div(*buttons, cls="row-actions")))
        return Tr(*cells)

    def act(b, to, label, style):
        return Form(Button(label, cls=f"btn {style} btn-sm"), method="post",
                    action=f'/bookings/{b["booking_id"]}/status?to={to}', style="display:inline")

    def request_row(b):
        """A request for staff to decide, with what the person already holds at that time."""
        others = [o for o in my_overlaps(b["user_id"], b["booking_date"], b["start_time"], b["end_time"])
                  if o["booking_id"] != b["booking_id"]]
        taken = has_clash(b["resource_id"], b["booking_date"], b["start_time"], b["end_time"])
        return Tr(
            Cell(b["resource_name"], f'{b["building"]} {b["room_code"]}'),
            Cell(_pretty_date(b["booking_date"]), f'{b["start_time"]}–{b["end_time"]}'),
            Cell(b["user_name"], b["university_id"]),
            Td(b["purpose"] or "—"),
            Td(*[Div(Div(o["resource_name"], cls="cell-main"),
                     Div(f'{o["start_time"]}–{o["end_time"]}' +
                         (" · awaiting approval" if o["status"] == "pending" else ""), cls="cell-sub"),
                     cls="held") for o in others] or ["—"]),
            Td(Div(Span("Resource now taken", cls="badge cancelled") if taken
                   else act(b, "confirmed", "Approve", "btn-primary"),
                   act(b, "declined", "Decline", "btn-danger"), cls="row-actions")),
        )

    base = ["Resource", "Date", "Time"] + (["Booked by"] if staff else []) + ["Purpose", "Status"]

    blocks = [Alert(msg, kind)] if msg else []
    requests = list_pending() if staff else []
    if requests:
        blocks.append(Card(
            "Requests awaiting approval",
            DataTable(["Resource", "When", "Requested by", "Reason given", "Already holds then", "Decision"],
                      [request_row(b) for b in requests]),
            hint="These people asked for a second resource at a time they already have one", flush=True))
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
                actions=[A("+ New booking", href="/bookings/new", cls="btn btn-primary")])


def _booked_for(booking_date, start_time, end_time):
    """Resource IDs already taken for a slot. An incomplete or invalid
    slot simply means nothing can be marked as taken yet."""
    day, start, end = parse_date(booking_date), parse_time(start_time), parse_time(end_time, end_of_day=True)
    if not (day and start and end) or end <= start:
        return set()
    return booked_resource_ids(day.isoformat(), start, end)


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
    """What the signed-in person already holds during a slot. Staff are
    exempt from the one-at-a-time rule: they book on behalf of teaching
    groups and events, so for them this is always empty."""
    if is_staff(session):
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


@rt("/bookings/new")
def get(session, msg: str = "", kind: str = "error", resource_id: str = ""):
    user = current_user(session)
    resource_id = str(parse_int(resource_id, default=""))
    today, start, end = _default_slot()
    mine = _my_overlaps_text(session, today, start, end)
    form = Form(
        Div(
            Field("booking_date", value=today, type="date", min=date.today().isoformat()),
            Field("start_time", value=start, type="time", step=1800,
                  min=f"{OPEN_HOUR:02d}:00", max=f"{CLOSE_HOUR - 1:02d}:30",
                  data_future_on="booking_date", help_text=HOURS_TEXT),
            Field("end_time", value=end, type="time", step=1800,
                  min=f"{OPEN_HOUR:02d}:30", max=f"{CLOSE_HOUR:02d}:00",
                  data_after="start_time",
                  help_text="24:00 is midnight at the end of the day" if CLOSE_HOUR == 24 else ""),
            ResourcePicker(list_resources(active_only=True), selected=resource_id,
                           booked=_booked_for(today, start, end)),
            OverlapNotice(mine),
            TextArea_("purpose"),
            cls="form-grid",
        ),
        Button("Request booking" if mine else "Confirm booking", cls="btn btn-primary",
               id="submit-booking", style="margin-top:18px"),
        A("Cancel", href="/bookings", cls="btn btn-ghost", style="margin-top:18px;margin-left:8px"),
        method="post", action="/bookings/new",
    )
    blocks = [Alert(msg, kind)] if msg else []
    name = f'{user["first_name"]} {user["last_name"]}'.strip()
    blocks.append(Card("Book an item", form, hint=f"Booking as {name}"))
    return Page("New booking", *blocks, active="/bookings", user=user)


@rt("/bookings/taken")
def get(session, booking_date: str = "", start_time: str = "", end_time: str = ""):
    """What the booking form needs to know about a slot: which resources
    are already booked, and what the person asking already holds then.
    The form asks this whenever the date or times change."""
    return JSONResponse({
        "booked": sorted(_booked_for(booking_date, start_time, end_time)),
        "mine": _my_overlaps_text(session, booking_date, start_time, end_time),
    })


@rt("/bookings/new")
def post(session, resource_id: str = "", booking_date: str = "", start_time: str = "",
         end_time: str = "", purpose: str = ""):
    user = current_user(session)
    start_time, end_time = start_time.strip(), end_time.strip()
    rid = parse_int(resource_id)
    resource = get_resource(rid) if rid else None

    if not resource or not resource["is_active"]:
        err = "That resource is not available to book."
    else:
        err = booking_error(booking_date, start_time, end_time, purpose,
                            open_hour=OPEN_HOUR, close_hour=CLOSE_HOUR)
    if not err and has_clash(rid, booking_date, start_time, end_time):
        err = "That resource is already booked for this time slot."

    # One person, one resource at a time: if they already hold something
    # then, this becomes a request that a member of staff must approve.
    held = [] if err else _my_overlaps(session, booking_date, start_time, end_time)
    if held:
        if any(b["resource_id"] == rid for b in held):
            err = "You have already booked or requested this resource for that time."
        elif not purpose.strip():
            err = ("You already have " + _describe(held[0]) + " at that time. To request a second "
                   "resource, say in Purpose why you need both.")
        elif count_pending(user["user_id"]) >= MAX_PENDING_REQUESTS:
            err = (f"You already have {MAX_PENDING_REQUESTS} requests awaiting approval. "
                   "Wait for a decision, or withdraw one, before asking for more.")

    if not err and not create_booking(rid, user["user_id"], booking_date.strip(), start_time, end_time,
                                      purpose.strip(), status="pending" if held else "confirmed"):
        # The database's own no-overlap rule caught a booking made a moment earlier.
        err = "That resource has just been booked for this time slot."

    if err:
        return go(f"/bookings/new?resource_id={rid}" if rid else "/bookings/new", err, "error")
    if held:
        return go("/bookings", "Request sent. Because you already have " + _describe(held[0]) +
                  ", a member of staff needs to approve this one. It is not reserved until they do.", "info")
    return go("/bookings", "Booking confirmed.")


def _attendance_target(session, bid):
    """The booking someone is trying to check in or out of, if they may: it
    must be their own, unless they are staff (who can do it at a front desk)."""
    booking = get_booking(bid)
    if not booking:
        return None, "Booking not found."
    if booking["user_id"] != current_user(session)["user_id"] and not is_staff(session):
        return None, "You can only check in and out of your own bookings."
    return booking, None


@rt("/bookings/{bid}/checkin")
def post(bid: int, session, back: str = "/bookings"):
    back = back if back in ("/", "/bookings") else "/bookings"
    booking, err = _attendance_target(session, bid)
    err = err or check_in_error(booking)
    if err:
        return go(back, err, "error")
    now = datetime.now().strftime("%H:%M")
    if not check_in(bid, now):
        return go(back, "This booking could not be checked into. Refresh and try again.", "error")
    return go(back, f'Checked in to {booking["resource_name"]} at {now}. '
                    "Remember to check out when you leave, so it can be used by someone else.")


@rt("/bookings/{bid}/checkout")
def post(bid: int, session, back: str = "/bookings"):
    back = back if back in ("/", "/bookings") else "/bookings"
    booking, err = _attendance_target(session, bid)
    err = err or check_out_error(booking)
    if err:
        return go(back, err, "error")
    now = datetime.now().strftime("%H:%M")
    new_end = early_finish(booking)
    if not check_out(bid, now, new_end):
        return go(back, "This booking could not be checked out of. Refresh and try again.", "error")
    if new_end:
        freed = _length(minutes_between(new_end, booking["end_time"]))
        return go(back, f'Checked out of {booking["resource_name"]} at {now}. Thank you: the remaining '
                        f"{freed} is now free for someone else to book.")
    return go(back, f'Checked out of {booking["resource_name"]} at {now}.')


@rt("/bookings/{bid}/status")
def post(bid: int, session, to: str = "cancelled"):
    user = current_user(session)
    booking = get_booking(bid)
    if not booking:
        return go("/bookings", "Booking not found.", "error")
    if to not in STATUSES or to == "pending":
        return go("/bookings", "That is not a valid booking status.", "error")
    was_request = booking["status"] == "pending"
    if not is_staff(session):
        # Students may only cancel their own upcoming bookings, or withdraw their own requests.
        if (booking["user_id"] != user["user_id"] or to != "cancelled"
                or booking["status"] not in ("confirmed", "pending")):
            return go("/bookings", "You can only cancel your own upcoming bookings.", "error")
        set_booking_status(bid, to)
        return go("/bookings", "Request withdrawn." if was_request else "Booking cancelled.")

    # Staff. Approving and declining only make sense for a request.
    if to in ("confirmed", "declined") and not was_request:
        return go("/bookings", "Only a request awaiting approval can be approved or declined.", "error")
    if was_request and to not in ("confirmed", "declined", "cancelled"):
        return go("/bookings", "Approve or decline this request first.", "error")
    if to == "confirmed":
        if not approve_booking(bid):
            return go("/bookings", f'{booking["resource_name"]} has since been booked by someone else '
                      "for that time, so this request cannot be approved. Decline it instead.", "error")
        return go("/bookings", f'Request approved. {booking["user_name"].strip()} now has '
                  f'{booking["resource_name"]} {booking["start_time"]}–{booking["end_time"]}.')
    set_booking_status(bid, to)
    if to == "declined":
        return go("/bookings", "Request declined.")
    return go("/bookings", f"Booking marked {STATUS_LABELS[to].lower()}.")


# ---------------- Availability ----------------
@rt("/availability")
def get(session, d: str = "", rtype: str = ""):
    user = current_user(session)
    staff = is_staff(session)
    notices = []
    day = parse_date(d)
    if d and day is None:
        notices.append(Alert("That date was not valid, so today is shown instead.", "warn"))
    d = (day or date.today()).isoformat()
    types = type_names()
    if rtype and rtype not in types:
        notices.append(Alert("Unknown resource type ignored; showing all types.", "warn"))
        rtype = ""
    rows = []
    booked = slots_on(d)                        # one query for every resource's slots
    for r in list_resources(active_only=True, rtype=rtype):
        slots = booked.get(r["resource_id"], [])
        used = sum(_hours(s["start_time"], s["end_time"]) for s in slots)
        # Privacy: only staff see who made a booking. Students just see the slot is taken.
        slot_spans = [Span(f'{s["start_time"]}–{s["end_time"]} ' + (s["user_name"] if staff else "Booked"),
                           cls="slot") for s in slots]
        if not slot_spans:
            slot_spans = [Span("Free all day" if ALWAYS_OPEN else f"Free all day ({OPEN_HOUR:02d}:00–{CLOSE_HOUR:02d}:00)", cls="slot free")]
        rows.append(Tr(
            Cell(f'{r["icon"]} {r["resource_name"]}', f'{r["building"]} {r["room_code"]}'),
            Td(*slot_spans),
            Td(f'{max((CLOSE_HOUR - OPEN_HOUR) - used, 0):g} hrs free'),
            Td(A("Book", href=f'/bookings/new?resource_id={r["resource_id"]}', cls="btn btn-primary btn-sm")),
        ))

    form = Form(
        Field("d", value=d, type="date", label="Date"),
        SelectField("rtype", types, value=rtype, blank="All types", label="Resource type"),
        Button("Search", cls="btn btn-primary", style="align-self:flex-end"),
        cls="filters", method="get", action="/availability",
    )
    pretty = _pretty_date(d, "%A %d %B %Y")
    return Page(
        "Availability", *notices, Card("Filters", form),
        Card(f"Resources on {pretty}", DataTable(["Resource", "Booked slots", "Free hours", ""], rows,
                                                    empty_msg="No active resources match that filter.")),
        subtitle="Check free and booked slots by date.",
        active="/availability", user=user,
    )


# ---------------- Reports (staff only) ----------------
@rt("/reports/busiest")
def get(session, days: str = "", which: str = "", page: str = "/reports"):
    """Just the 'Busiest times of day' card, for the period buttons to swap in."""
    guard = staff_only(session, "/")
    if guard:
        return guard
    return HTMLResponse(to_xml(_busiest_card(days, which, page="/" if page == "/" else "/reports")))


@rt("/reports")
def get(session, days: str = "", which: str = ""):
    guard = staff_only(session, "/")
    if guard:
        return guard
    days, which = clean_period(days, which)
    got = _together(
        kpis=kpis, buildings=by_building, types=bookings_by_type,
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
    guard = staff_only(session, "/")
    if guard:
        return guard
    day = parse_date(start)
    if not day:
        return go("/reports", "That week could not be found.", "error")
    return _breakdown_page(session, deep_dive("week", day))


@rt("/reports/month/{ym}")
def get(session, ym: str):
    guard = staff_only(session, "/")
    if guard:
        return guard
    first = parse_date(f"{ym}-01")
    if not first:
        return go("/reports", "That month could not be found.", "error")
    return _breakdown_page(session, deep_dive("month", first))


@rt("/reports/jump")
def get(session, d: str = "", view: str = "week"):
    """The 'Jump to a date' box: open the week or month that date is in."""
    guard = staff_only(session, "/")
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
    guard = staff_only(session, "/")
    if guard:
        return guard
    h = parse_int(hour, min_val=0, max_val=23)
    if h is None:
        return go("/reports", "That hour could not be found.", "error")
    days, which = clean_period(days, which)
    return _breakdown_page(session, deep_dive("hour", h, days=days, which=which))


@rt("/reports/type")
def get(session, name: str = ""):
    guard = staff_only(session, "/")
    if guard:
        return guard
    if name not in type_names():
        return go("/reports", "That resource type could not be found.", "error")
    return _breakdown_page(session, deep_dive("type", name))


@rt("/reports/building")
def get(session, name: str = ""):
    guard = staff_only(session, "/")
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
