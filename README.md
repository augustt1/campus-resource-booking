# Campus Resource Booking System

A prototype web application for booking and managing shared campus learning
resources (study rooms, computer labs, specialist equipment, academic support
sessions and group-work spaces). Built with Python, FastHTML and a Supabase
(Postgres) database.

## Features

- **Sign in** with a university account (Supabase Auth). Each account is a
  student or a member of staff.
- **Profile menu** — account details, change password, sign out.
- **Dashboard** — your upcoming bookings and the most in-demand resources.
  Staff also see what is in use right now, today's schedule, requests
  awaiting approval, bookings per week and the busiest times of day.
- **Resources** — browse and filter; staff can add, edit and delete.
- **Bookings** — pick a date and time, then choose from cards that show which
  resources are free for that slot. Clash detection, past-date and past-time
  prevention. Students see and cancel their own bookings; staff see everyone's
  and can mark them completed or cancelled.
- **One resource at a time** — a student who already holds a resource can ask
  for a second one at the same time, but it is a request that staff approve or
  decline. A request does not reserve the slot.
- **Check in and out** — check in when you arrive (from 10 minutes before the
  start) and out when you leave. Leaving early ends the booking there and
  frees the rest of the slot for someone else. Staff see who has arrived.
- **Availability** — free and booked slots per resource for any date. Only
  staff see who made a booking.
- **Reports** (staff) — KPIs, bookings per week (past and upcoming), busiest
  times of day (by period, weekdays or weekends), bookings by resource type and
  by building. Click any bar for a full breakdown; browse any week or month.

## Project structure

```
campus-resource-booking/
├── main.py           # App entry point and all routes
├── auth.py           # Sign-in and password changes (Supabase Auth)
├── db.py             # Database connection and SQL queries
├── analytics.py      # KPI and reporting queries
├── validation.py     # Form input rules (pure functions, easy to test)
├── ui.py             # Shared CSS, pickers and reusable UI components
├── db/
│   ├── schema.sql    # Tables, constraints and reference data
│   └── seed.py       # Demo accounts, resources and bookings
├── tests/
│   ├── test_validation.py     # Input and password rules
│   ├── test_access.py         # Sign-in and student/staff permissions
│   └── test_booking_rules.py  # SQL rules: CRUD, clashes, analytics
├── .env.example      # Template for local settings
└── requirements.txt
```

## Setup

1. Create and activate a virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate   # macOS/Linux
   .venv\Scripts\activate      # Windows
   ```

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and fill in the Supabase values
   (dashboard → Connect, and Project Settings → API). `.env` holds
   passwords and must never be committed.

4. First time only, on a new Supabase project: run `db/schema.sql` in the
   Supabase SQL Editor, add a `DEMO_PASSWORD` line to `.env`, then load the
   demo data:
   ```bash
   python db/seed.py
   ```

5. Run the application and open http://localhost:8080
   ```bash
   python main.py
   ```

## Tests

```bash
pytest -v
```

- `test_validation.py` and `test_access.py` need no database or network.
- `test_booking_rules.py` runs the real SQL against the Supabase database in
  `.env`. Each test runs inside a transaction that is rolled back, so nothing
  it creates is saved. These tests are skipped if `DATABASE_URL` is not set.

## Error handling

- Form input is checked in `validation.py` before anything is saved, and the
  person is told what to fix.
- If a page fails (for example the database cannot be reached) a plain
  "Something went wrong" page is shown and the details go to the server log.

## Demo accounts

Created by `db/seed.py`. Both use the `DEMO_PASSWORD` set in `.env`.

| Email                 | Role    |
|-----------------------|---------|
| student@example.com   | Student |
| staff@example.com     | Staff   |

## Design notes

- Passwords are handled entirely by Supabase Auth. Our own tables hold no
  passwords, only each person's university details.
- Double-booking is prevented twice: the app checks before saving, and the
  database has its own rule that rejects overlapping confirmed bookings.
- A resource that has bookings cannot be deleted, so history is kept for
  reporting; it is set to Inactive instead.
- Every table has row-level security switched on with no public policies, so
  the data can only be reached through this application's server.
- The campus is open 24 hours a day, every day (`OPEN_HOUR` and `CLOSE_HOUR` in
  `db.py`). A booking sits within one day: it can end at 24:00 (midnight) but
  cannot run past it, so an overnight stay is two bookings.
- The date and time pickers and the profile menu use a small amount of
  JavaScript; without it the browser's built-in controls are used.

## Licence

This project is for educational purposes.
