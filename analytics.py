# analytics.py
# ------------------------------------------------------------
# Aggregation / reporting logic. Runs SQL through db.py and
# returns plain Python values ready for the UI layer to render.
# ------------------------------------------------------------
from collections import Counter
from datetime import date, datetime, timedelta

import db
from db import OPEN_HOUR, CLOSE_HOUR


def _run(*args, **kwargs):
    return db._run(*args, **kwargs)


def _pct(part, whole):
    try:
        if not whole or whole <= 0:
            return 0.0
        return round((part / whole) * 100, 1)
    except (TypeError, ZeroDivisionError):
        return 0.0


def _clamp(value, default, low, high):
    """Keep a caller-supplied number inside a sensible range."""
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = default
    return max(low, min(value, high))


def kpis(days=30):
    """Headline figures for the last `days` days."""
    days = _clamp(days, 30, 1, 3650)
    frm = date.today() - timedelta(days=days)
    to = date.today()
    row = _run(
        """SELECT COUNT(*) AS total,
                  COUNT(*) FILTER (WHERE s.code = 'cancelled') AS cancelled,
                  COUNT(*) FILTER (WHERE s.code = 'no_show')   AS no_show,
                  COUNT(*) FILTER (WHERE s.code <> 'cancelled') AS kept,
                  COUNT(*) FILTER (WHERE b.checked_in IS NOT NULL) AS checked_in,
                  COUNT(*) FILTER (WHERE b.booked_end IS NOT NULL) AS left_early,
                  COALESCE(SUM(EXTRACT(EPOCH FROM (b.booked_end - b.end_time)) / 3600)
                           FILTER (WHERE b.booked_end IS NOT NULL), 0) AS handed_back,

                  COALESCE(SUM(EXTRACT(EPOCH FROM (b.end_time - b.start_time)) / 3600)
                           FILTER (WHERE s.code NOT IN ('cancelled', 'pending', 'declined', 'blocked')), 0) AS hours
           FROM bookings b JOIN booking_statuses s ON s.status_id = b.status_id
           WHERE b.booking_date BETWEEN %s AND %s
             AND s.code NOT IN ('pending', 'declined', 'blocked')    -- requests are not bookings
        """,
        (frm, to), fetch="one",
    )
    n_res = _run("SELECT COUNT(*) AS n FROM resources WHERE is_active", fetch="one")["n"] or 1

    total = row["total"]
    kept = row["kept"]
    booked_hours = float(row["hours"])
    capacity_hours = n_res * max(CLOSE_HOUR - OPEN_HOUR, 1) * days

    return {
        "total_bookings": total,
        "booked_hours": round(booked_hours, 1),
        "utilisation_rate": _pct(booked_hours, capacity_hours),
        "average_hours": round(booked_hours / kept, 1) if kept else 0.0,
        "checked_in": row["checked_in"], "left_early": row["left_early"],
        "hours_handed_back": round(float(row["handed_back"]), 1),
        "cancelled_bookings": row["cancelled"],
        "cancellation_rate": _pct(row["cancelled"], total),
        "no_show_bookings": row["no_show"],
        "no_show_rate": _pct(row["no_show"], total),
        "period_from": frm.isoformat(),
        "period_to": to.isoformat(),
    }


def bookings_by_type():
    return _run(
        """SELECT t.name AS label, COUNT(*) AS value
           FROM bookings b
           JOIN resources r        ON r.resource_id = b.resource_id
           JOIN resource_types t   ON t.type_id = r.type_id
           JOIN booking_statuses s ON s.status_id = b.status_id
           WHERE s.code NOT IN ('cancelled', 'pending', 'declined', 'blocked')
           GROUP BY t.name ORDER BY value DESC""",
        fetch="all",
    )


def weekly_trend(weeks=8, ahead=0):
    """Bookings per week (Monday to Sunday) for the last `weeks` weeks,
    including weeks with none. `ahead` adds that many coming weeks on the
    end, so bookings already made for the future can be seen too."""
    weeks = _clamp(weeks, 8, 1, 104)
    ahead = _clamp(ahead, 0, 0, 52)
    this_monday = date.today() - timedelta(days=date.today().weekday())
    first_monday = this_monday - timedelta(weeks=weeks - 1)
    rows = _run(
        """SELECT date_trunc('week', b.booking_date)::date AS week_start, COUNT(*) AS n
           FROM bookings b JOIN booking_statuses s ON s.status_id = b.status_id
           WHERE s.code NOT IN ('cancelled', 'pending', 'declined', 'blocked') AND b.booking_date BETWEEN %s AND %s
           GROUP BY 1""",
        (first_monday, this_monday + timedelta(weeks=ahead, days=6)), fetch="all",
    )
    counts = {r["week_start"]: r["n"] for r in rows}
    out = []
    for i in range(weeks + ahead):
        start = first_monday + timedelta(weeks=i)
        out.append({"label": start.strftime("%d %b"), "value": counts.get(start, 0),
                    "start": start.isoformat()})
    return out


def most_booked(n=3):
    n = _clamp(n, 3, 1, 100)
    rows = _run(
        """SELECT r.resource_name, r.building, r.room_code, t.name AS resource_type, t.icon,
                  COUNT(*) AS bookings,
                  COALESCE(SUM(EXTRACT(EPOCH FROM (b.end_time - b.start_time)) / 3600), 0) AS hours
           FROM bookings b
           JOIN resources r        ON r.resource_id = b.resource_id
           JOIN resource_types t   ON t.type_id = r.type_id
           JOIN booking_statuses s ON s.status_id = b.status_id
           WHERE s.code NOT IN ('cancelled', 'pending', 'declined', 'blocked')
           GROUP BY r.resource_id, t.name, t.icon
           ORDER BY bookings DESC, r.resource_name LIMIT %s""",
        (n,), fetch="all",
    )
    for r in rows:
        r["hours"] = float(r["hours"])
    return rows


def by_building():
    return _run(
        """SELECT r.building AS label, COUNT(*) AS value,
                  COUNT(*) FILTER (WHERE s.code = 'cancelled') AS cancelled
           FROM bookings b
           JOIN resources r        ON r.resource_id = b.resource_id
           JOIN booking_statuses s ON s.status_id = b.status_id
           WHERE s.code NOT IN ('pending', 'declined', 'blocked')
           GROUP BY r.building ORDER BY value DESC""",
        fetch="all",
    )


def resource_usage(days=30):
    """Every active resource with how much it was booked in the last
    `days` days, busiest first. Includes resources nobody booked."""
    days = _clamp(days, 30, 1, 3650)
    rows = _run(
        f"""SELECT r.resource_name, t.name AS resource_type,
                   COUNT(b.booking_id) AS bookings,
                   COALESCE(SUM(EXTRACT(EPOCH FROM (b.end_time - b.start_time)) / 3600), 0) AS hours
            FROM resources r
            JOIN resource_types t ON t.type_id = r.type_id
            LEFT JOIN (
                SELECT b.* FROM bookings b JOIN booking_statuses s ON s.status_id = b.status_id
                WHERE {_REAL} AND b.booking_date BETWEEN %s AND %s
            ) b ON b.resource_id = r.resource_id
            WHERE r.is_active
            GROUP BY r.resource_id, t.name
            ORDER BY bookings DESC, hours DESC, r.resource_name""",
        (date.today() - timedelta(days=days), date.today()), fetch="all",
    )
    for r in rows:
        r["hours"] = float(r["hours"])
    return rows


def insights(types, usage, hours, k):
    """Turn the charts into plain statements a resource manager can act on.

    types: bookings_by_type(); usage: resource_usage(); hours:
    hourly_demand(); k: kpis(). Returns a list of
    {"title", "detail", "tone"}, where tone is "up" (demand to meet),
    "down" (spare capacity) or "" (for information). Pure: no database."""
    out = []
    total = sum(t["value"] for t in types)
    if total:
        top, low = types[0], types[-1]
        out.append({
            "title": f'{top["label"]} is the most booked type ({_pct(top["value"], total):g}% of bookings)',
            "detail": f'Demand is highest here, so this is where extra {top["label"].lower()} capacity would '
                      "help most, for example by converting a little-used room.",
            "tone": "up"})
        if low is not top:
            out.append({
                "title": f'{low["label"]} is the least booked type ({_pct(low["value"], total):g}%)',
                "detail": "Before buying more of these, check whether people know they exist and can find "
                          "them; if demand stays low, the budget may be better spent elsewhere.",
                "tone": "down"})
    unused = [u for u in usage if u["bookings"] == 0]
    if usage and unused:
        names = ", ".join(u["resource_name"] for u in unused[:3]) + (" and others" if len(unused) > 3 else "")
        out.append({
            "title": f"{len(unused)} of {len(usage)} resources were not booked at all in the last 30 days",
            "detail": f"For example {names}. These are candidates to move, merge or repurpose.",
            "tone": "down"})
    busiest = max(hours, key=lambda h: h["value"], default=None)
    if busiest and busiest["value"]:
        h = int(busiest["label"][:2])
        out.append({
            "title": f'The busiest hour is {h:02d}:00–{(h + 1) % 24:02d}:00',
            "detail": "Plan staff cover, cleaning and maintenance around this peak, and keep the quietest "
                      "hours for work that takes resources out of use.",
            "tone": ""})
    if k.get("total_bookings"):
        if k["no_show_rate"] > 8:
            out.append({
                "title": f'{k["no_show_rate"]:g}% of bookings were not attended',
                "detail": "Resources were held but left empty. Check-in makes these visible; a reminder or a "
                          "release after 15 minutes without check-in would free them for others.",
                "tone": "down"})
        elif k["left_early"]:
            out.append({
                "title": f'Early check-outs handed back {k["hours_handed_back"]:g} hours',
                "detail": "Time people booked but did not need went back to others because they checked out "
                          "early: evidence that check-in and check-out are freeing up resources.",
                "tone": ""})
    return out


# ---------------- the staff dashboard: what is happening today ----------------
# Bookings that actually count. A block (an admin taking a resource out of
# use for maintenance or an exam) is not demand, so it is left out too.
_REAL = "s.code NOT IN ('cancelled', 'pending', 'declined', 'blocked')"


def today_snapshot(now=None):
    """The figures a member of staff wants first thing: what is in use
    right now, what is still to come today, and whether demand is
    rising (the last 7 days against the 7 before)."""
    now = now or datetime.now()
    today, clock = now.date(), now.strftime("%H:%M")
    row = _run(
        f"""SELECT
              COUNT(*) FILTER (WHERE b.booking_date = %(today)s AND s.code = 'confirmed'
                               AND b.start_time <= %(clock)s AND b.end_time > %(clock)s) AS in_use,
              COUNT(*) FILTER (WHERE b.booking_date = %(today)s AND s.code = 'confirmed'
                               AND b.start_time <= %(clock)s AND b.end_time > %(clock)s
                               AND b.checked_in IS NOT NULL) AS checked_in_now,
              COUNT(*) FILTER (WHERE b.booking_date = %(today)s AND s.code IN ('confirmed', 'completed')) AS today,
              COUNT(*) FILTER (WHERE b.booking_date = %(today)s AND s.code = 'confirmed'
                               AND b.start_time > %(clock)s) AS to_come,
              COUNT(*) FILTER (WHERE b.booking_date BETWEEN %(w1)s AND %(today)s AND {_REAL}) AS last_7,
              COUNT(*) FILTER (WHERE b.booking_date BETWEEN %(w2)s AND %(w2_end)s AND {_REAL}) AS prev_7
            FROM bookings b JOIN booking_statuses s ON s.status_id = b.status_id
            WHERE b.booking_date BETWEEN %(w2)s AND %(today)s""",
        {"today": today, "clock": clock, "w1": today - timedelta(days=6),
         "w2": today - timedelta(days=13), "w2_end": today - timedelta(days=7)},
        fetch="one",
    )
    resources = _run("SELECT COUNT(*) AS n FROM resources WHERE is_active", fetch="one")["n"]
    return {
        "in_use_now": row["in_use"], "checked_in_now": row["checked_in_now"], "resources": resources,
        "bookings_today": row["today"], "still_to_come": row["to_come"],
        "last_7_days": row["last_7"], "previous_7_days": row["prev_7"],
        "change": row["last_7"] - row["prev_7"],
    }


# Which days of the week to count. ISO weekday: Monday is 1, Sunday is 7.
DAY_FILTERS = {
    "all": ("All days", ""),
    "weekdays": ("Weekdays", " AND EXTRACT(ISODOW FROM b.booking_date) <= 5"),
    "weekends": ("Weekends", " AND EXTRACT(ISODOW FROM b.booking_date) >= 6"),
}
PERIODS = {7: "Last 7 days", 30: "Last 30 days", 90: "Last 90 days", 0: "All time"}
# The busiest-times chart opens on the last week: recent enough to act on
# (the stakeholder found 30 days too blurred to plan staffing from).
DEFAULT_PERIOD = 7


def clean_period(days, which):
    """Turn what arrived in an address into a known period and day filter."""
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = DEFAULT_PERIOD
    return (days if days in PERIODS else DEFAULT_PERIOD), (which if which in DAY_FILTERS else "all")


def _period_start(days, today):
    """The first day of a period; None means no limit (all time)."""
    return None if not days else today - timedelta(days=days)


def hourly_demand(days=DEFAULT_PERIOD, which="all"):
    """How many bookings were running during each hour of the day.

    days:  how far back to look (0 means all time).
    which: "all", "weekdays" or "weekends".
    Shows when the campus is actually busy, which matters now that it
    is open around the clock."""
    days, which = clean_period(days, which)
    today = date.today()
    start = _period_start(days, today)
    rows = _run(
        f"""SELECT h AS hour, COUNT(b.booking_id) AS n
            FROM generate_series(0, 23) AS h
            LEFT JOIN (
                SELECT b.booking_id, b.start_time, b.end_time
                FROM bookings b JOIN booking_statuses s ON s.status_id = b.status_id
                WHERE {_REAL} AND b.booking_date <= %s
                  AND (%s::date IS NULL OR b.booking_date >= %s::date){DAY_FILTERS[which][1]}
            ) b ON EXTRACT(HOUR FROM b.start_time) <= h AND b.end_time > make_time(h, 0, 0)
            GROUP BY h ORDER BY h""",
        (today, start, start), fetch="all",
    )
    return [{"label": f'{r["hour"]:02d}:00', "value": r["n"]} for r in rows]


# ---------------- in-depth breakdown of one slice of the data ----------------
# Staff click a bar on a chart and get everything about that one thing:
# a week, an hour of the day, a resource type or a building.
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DEEP_DIVE_KINDS = ("week", "month", "hour", "type", "building")


def _minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _slice(kind, value, today, days=30, which="all"):
    """The WHERE clause, its values and a description for one slice."""
    if kind == "week":
        monday = value - timedelta(days=value.weekday())
        sunday = monday + timedelta(days=6)
        return ("b.booking_date BETWEEN %s AND %s", [monday, sunday],
                {"title": f"Week of {monday.strftime('%d %B %Y').lstrip('0')}",
                 "period": f"{monday.strftime('%a %d %b')} – {sunday.strftime('%a %d %b %Y')}",
                 "first": monday, "last": sunday})
    if kind == "month":
        first = value.replace(day=1)
        last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        return ("b.booking_date BETWEEN %s AND %s", [first, last],
                {"title": first.strftime("%B %Y"),
                 "period": f"{first.strftime('%a %d %b').replace(' 0', ' ')} – {last.strftime('%a %d %b %Y')}",
                 "first": first, "last": last})
    if kind == "hour":
        days, which = clean_period(days, which)
        frm = _period_start(days, today)
        end = "24:00" if value == 23 else f"{value + 1:02d}:00"
        span = (f"{frm.strftime('%d %b')} – {today.strftime('%d %b %Y')}" if frm
                else f"all time up to {today.strftime('%d %b %Y')}")
        days_text = "" if which == "all" else f", {DAY_FILTERS[which][0].lower()} only"
        return ("b.booking_date <= %s AND (%s::date IS NULL OR b.booking_date >= %s::date) "
                "AND EXTRACT(HOUR FROM b.start_time) <= %s AND b.end_time > make_time(%s, 0, 0)"
                + DAY_FILTERS[which][1], [today, frm, frm, value, value],
                {"title": f"{value:02d}:00 – {end}",
                 "period": f"Bookings running during this hour, {span}{days_text}"})
    if kind == "type":
        return ("t.name = %s", [value], {"title": value, "period": "Every booking of this type of resource"})
    if kind == "building":
        return ("r.building = %s", [value], {"title": value, "period": "Every booking in this building"})
    raise ValueError(f"Unknown breakdown: {kind!r}")


def deep_dive(kind, value, today=None, days=30, which="all"):
    """Everything about one slice of the bookings.

    One query fetches the matching bookings; the figures are then worked
    out in Python, so each of them can be read and tested on its own.
    Requests that were never approved are left out throughout.
    For an hour, `days` and `which` narrow it to a period and to
    weekdays or weekends, matching the chart that was clicked.
    """
    today = today or date.today()
    where, params, info = _slice(kind, value, today, days, which)
    rows = _run(
        f"""SELECT b.booking_id, b.booking_date::text AS booking_date,
                   to_char(b.start_time, 'HH24:MI') AS start_time,
                   to_char(b.end_time, 'HH24:MI') AS end_time,
                   b.purpose, s.code AS status, b.user_id::text AS user_id,
                   r.resource_name, r.building, r.room_code, t.name AS resource_type,
                   p.first_name || ' ' || p.last_name AS user_name, p.university_id, p.role
            FROM bookings b
            JOIN resources r        ON r.resource_id = b.resource_id
            JOIN resource_types t   ON t.type_id = r.type_id
            JOIN booking_statuses s ON s.status_id = b.status_id
            JOIN profiles p         ON p.user_id = b.user_id
            WHERE s.code NOT IN ('pending', 'declined', 'blocked') AND {where}
            ORDER BY b.booking_date DESC, b.start_time""",
        params, fetch="all",
    )
    for r in rows:
        r["hours"] = max(_minutes(r["end_time"]) - _minutes(r["start_time"]), 0) / 60
        r["user_name"] = r["user_name"].strip()
    kept = [r for r in rows if r["status"] != "cancelled"]         # bookings that went ahead
    hours = sum(r["hours"] for r in kept)

    def top(key, n=None):
        """[(name, bookings, hours)] for the kept bookings, most bookings first."""
        count, total = Counter(), Counter()
        for r in kept:
            count[r[key]] += 1
            total[r[key]] += r["hours"]
        ranked = sorted(count, key=lambda k: (-count[k], k))
        return [(k, count[k], round(total[k], 1)) for k in ranked[:n]]

    by_weekday = [0] * 7
    by_hour = [0] * 24
    for r in kept:
        by_weekday[date.fromisoformat(r["booking_date"]).weekday()] += 1
        start, end = _minutes(r["start_time"]), _minutes(r["end_time"])
        for h in range(24):
            if start < (h + 1) * 60 and end > h * 60:
                by_hour[h] += 1

    statuses = Counter(r["status"] for r in rows)
    people = Counter((r["user_name"], r["university_id"], r["role"]) for r in kept)
    out = {
        **info, "kind": kind, "rows": rows,
        "total": len(rows), "kept": len(kept),
        "hours": round(hours, 1),
        "average_hours": round(hours / len(kept), 1) if kept else 0.0,
        "people": len({r["user_id"] for r in kept}),
        "cancelled": statuses["cancelled"], "cancellation_rate": _pct(statuses["cancelled"], len(rows)),
        "no_show": statuses["no_show"], "no_show_rate": _pct(statuses["no_show"], len(rows)),
        "by_status": [(code, statuses[code]) for code in ("confirmed", "completed", "cancelled", "no_show")
                      if statuses[code]],
        "by_weekday": [{"label": WEEKDAYS[i], "value": n} for i, n in enumerate(by_weekday)],
        "by_hour": [{"label": f"{h:02d}:00", "value": n} for h, n in enumerate(by_hour)],
        "by_type": top("resource_type"), "by_building": top("building"),
        "top_resources": top("resource_name", 8),
        "top_people": [(name, n, f"{uid} · {role}") for (name, uid, role), n in people.most_common(6)],
        "busiest_day": WEEKDAYS[by_weekday.index(max(by_weekday))] if kept else "—",
        "peak_hour": f"{by_hour.index(max(by_hour)):02d}:00" if kept else "—",
    }
    if kind in ("week", "month"):
        # one bar per day of the period, including days with nothing booked
        per_day = Counter(r["booking_date"] for r in kept)
        days = [info["first"] + timedelta(days=i) for i in range((info["last"] - info["first"]).days + 1)]
        out["by_date"] = [{"label": d.strftime("%a %d") if kind == "week" else str(d.day),
                           "value": per_day[d.isoformat()], "date": d.isoformat()} for d in days]
    else:
        # the last 8 weeks, including empty ones, so a trend is visible
        this_monday = today - timedelta(days=today.weekday())
        per_week = Counter()
        for r in kept:
            d = date.fromisoformat(r["booking_date"])
            per_week[d - timedelta(days=d.weekday())] += 1
        out["by_week"] = [{"label": (this_monday - timedelta(weeks=7 - i)).strftime("%d %b"),
                           "value": per_week[this_monday - timedelta(weeks=7 - i)]} for i in range(8)]
    return out
