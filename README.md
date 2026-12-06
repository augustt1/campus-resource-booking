# Campus Resource Booking System

A prototype web application for booking and managing shared campus learning
resources (study rooms, computer labs, specialist equipment, academic support
sessions and group-work spaces). Built with Python, FastHTML and a Supabase
(Postgres) database.

## Features

- **Sign in** with a university account (Supabase Auth). Each account is a
  student, a member of staff or an admin:

  | | Student | Staff | Admin |
  |---|---|---|---|
  | Book, change, cancel, check in/out of **own** bookings | ✓ | ✓ | |
  | See who booked a slot, today's schedule | | ✓ | ✓ |
  | Cancel or complete **anyone's** booking | | | ✓ |
  | Approve or decline requests | | senior staff: own department's rooms | ✓ |
  | Add, edit or delete resources | | | ✓ |
  | Reports and analytics | | | ✓ |
  | Block a resource (maintenance, exams, events) | | | ✓ |

  Staff used to have all of these rights; the stakeholder flagged that as a
  fairness risk, so they now sit with a separate admin role. Admins oversee
  bookings rather than make them, so they are never competing with students.
- **Block a resource** (admin) — take a resource out of use for maintenance,
  an exam, timetabled teaching or a university event. Nobody can book it then;
  everyone sees "Unavailable: Maintenance" (or the reason given), and blocks
  are left out of the analytics, because they are not demand.
- **Profile menu** — account details, change password, sign out.
- **Dashboard** — your upcoming bookings and the most in-demand resources.
  Staff also see today's schedule. Admins also see what is in use right now,
  requests awaiting approval, bookings per week and the busiest times of day.
- **Campus rooms** — over 150 resources across the main campus buildings
  (Oculus, Ramphal, Faculty of Arts, Science Concourse, Mathematical Sciences,
  Social Sciences, Humanities, WBS, IMC/IDL, Engineering, Computer Science,
  Library, Learning Grids), listed in `db/rooms.py`. Building names and room
  codes follow the campus; capacities and equipment are illustrative.
- **More info on any room** — a side panel with the description, capacity,
  floor, department, booking rules, equipment and access, what is booked today
  (names only for staff), buttons to book or see its week, and **View on
  campus map**, which opens the University's MazeMap campus map.
- **Resources** — browse and filter, with each resource's department and
  booking rules; admins can add, edit and delete.
- **Bookings** — pick a date and time, then choose from cards that show which
  resources are free for that slot. Clash detection, past-date and past-time
  prevention. Students see their own bookings; staff and admins see everyone's.
- **Rules for each kind of resource** (`TYPE_RULES` in `validation.py`):

  | Type | Open | Longest booking | Per person, per resource, per day |
  |---|---|---|---|
  | Study Room | 24 hours | 4 hours | 2 |
  | Group-Work Space | 24 hours | 3 hours | 2 |
  | Computer Lab | 08:00–22:00 | 2 hours | 1 |
  | Specialist Equipment | 09:00–21:00 | 2 hours | 1 |
  | Academic Support Session | 09:00–17:00 | 1 hour | 1 |

  | Lecture Hall (staff only) | 08:00–21:00 | 4 hours | 2 |
  | Classroom (staff only) | 08:00–21:00 | 4 hours | 3 |

- **Teaching spaces for staff** — lecture halls and classrooms are booked only
  by staff, for lectures and classes: up to 4 hours, up to 12 weeks ahead, with
  a **class size** checked against the room's capacity. Students do not see them
  on the booking form, so a lecturer never competes with a student for a lecture
  hall. A teaching space in the lecturer's own department is confirmed
  instantly; another department's becomes a request, as for everyone. Shared
  spaces (study rooms, labs, equipment) keep the same rules for everyone, and
  staff still cannot change anyone else's booking.

  The booking form greys out resources that are closed at the chosen time or
  whose limit the slot would break.
- **Requests that an admin (or the room's senior department staff) approves** — a booking becomes a request (it does
  not reserve the slot) when the person already holds another resource at that
  time, or when the resource belongs to another department (e.g. a Business
  School student asking for a Computer Science AI lab). Library resources are
  open to every department. A request must give a reason in Purpose.
- **Check in and out** — check in when you arrive and out when you leave.
  You can check in **up to 15 minutes early, if the room is free** until your
  booking starts; your booking then starts from your arrival, so nobody else can
  book those minutes (the original start is kept for reporting). If someone is
  still using the room, check-in opens at your start time. Leaving early ends
  the booking there and frees the rest of the slot for someone else.
- **No-shows released automatically** — if nobody checks in within 15 minutes
  of a booking's start, it becomes a **no-show** and the rest of the slot is
  freed (and offered to the waitlist), so a booked-but-empty room is used by
  someone else. This runs every minute in the background (and when pages
  load), is recorded in the activity log as done by the system, and only
  affects today's bookings. Admins can also **Mark no-show** by hand once a
  booking has started.
- **Room check-in codes** — each resource has a **room display** page (Resources →
  Display, staff and admins only) for a tablet or screen by the door. It shows a
  4-digit code that changes every 20 seconds. To check in, a person types the
  code they can see in the room, which shows they are really there rather than
  checking in from home. Codes are worked out from a secret (`CHECKIN_SECRET` in
  `.env`, falling back to `SESSION_SECRET`) like an authenticator app, so none
  are stored; the previous code is also accepted while someone is typing. Five
  wrong codes lock check-in for that booking for five minutes, and wrong codes
  are recorded in the activity log. An admin at the desk can check someone in
  without a code.
  **Demo mode** (`DEMO_ROOM_SCREEN`, on unless set to `0` in `.env`): the
  check-in page also shows a live copy of the room's screen next to the code
  box, so a whole check-in can be shown in one window in a presentation. Turn
  it off for real use, where the code is only on the screen by the room. Leaving early ends the booking there and
  frees the rest of the slot for someone else.
- **Dashboard** — kept short, with no repeats: students and staff see their
  calendar (with "Next:" and Check in / Check out on one line) and "Popular
  right now" (the most-booked rooms with whether each is free now, and Book);
  admins see Today on campus, the campus calendar and any requests waiting
  (approve or decline right there). Charts live on Reports.
- **Help and privacy** — how booking, approvals, check-in, no-shows and the
  waitlist work, the rules per room type, and who can see what (readable
  before signing in, linked from the sign-in page and the profile menu).
- **Look** — one design ("Soft Bauhaus": cream, red, blue, yellow, and a shape
  for every status). Dark mode and the classic look were removed to keep a
  single design to perfect.
- **Dashboard calendar** — a week or month calendar on the home screen,
  different for each role: students see their own bookings, requests and
  waitlist places; staff can add everything in their department's rooms (with
  names); admins see the whole campus, with Bookings, Blocks and Requests as
  layers to show or hide, a building filter, and a month **heatmap** of how busy
  each day is. Arrows (or ← →), Today and Week/Month redraw only the card; the
  choice is remembered. "Next: Study Room A in 2 h 15 min. Check-in opens
  09:45" sits at the top, today is outlined, weekends shaded, "+" books (or
  blocks) a day, and statuses have shapes as well as colours.
- **Booking side panel** — clicking any booked time (dashboard calendar or
  Book a room's week) slides in the booking (only what you may see, with your
  actions) and the room underneath, with the campus map.
- **Book a room** — one page for finding and booking (it replaced Find a
  space, Availability and the old room picker). One search bar (date, from,
  until, people, type, building, step-free, and text such as "OC1" or "GPU")
  drives three views of the same rooms:
  - **List**: every matching room, free first, with "Free until 15:00"; the
    smallest room that fits first when you give a group size; booked rooms
    hidden unless you ask (then with **Join waitlist**).
  - **Day**: each room's booked slots on the chosen date.
  - **Week**: the calendar; click a booking for details, an empty slot to book.
  Small touches: quick times (Now, In 1 hour, This afternoon, Tomorrow), length
  buttons (30 min to 3 hrs), **Book again** shortcuts to your most-used rooms,
  other times suggested when nothing is free, and "/" to jump to the search.
  **Book** opens a short confirm step with the room and time filled in. Old
  links (/find, /availability, /calendar) redirect here.
- **Menu** — Dashboard · Book a room · Bookings (upcoming and history,
  waitlist, room displays for staff) · Manage (admin: requests, blocked times,
  rooms, activity log) · Reports (admin). Students no longer see a separate
  Resources page: rooms are listed on Book a room.
- **Change a booking** — move your booking to another time or resource
  instead of cancelling and rebooking. The same rules apply; if the change now
  needs approval (another department, or a second resource at once) it becomes
  a request again. Admins can change anyone's booking.
- **Waitlist** — when a slot you want is booked, join the queue for it (from
  the booking form, or a booking's panel on the week view). If it frees up (a
  cancellation, an early check-out, a removed block or a moved booking), the
  first person waiting is offered it on their dashboard and has 15 minutes to
  claim it; otherwise it passes to the next. Up to 3 places at once; the same
  rules apply as for booking. Admins see everyone waiting and the most-wanted
  resources (evidence of unmet demand).
- **Requests** (admin) — every booking waiting for a decision, why it needs
  one, filters by reason, and the most recent decisions.
- **Activity log** (admin) — who did what and when: bookings made, changed,
  cancelled, approved or declined, check-ins, blocks, resource changes and
  sign-ins, with filters and search.
- **Availability** — free and booked slots per resource for any date, within
  each resource's opening hours. Only staff and admins see who made a booking.
- **Reports** (admin) — "What the data says": plain-language findings on the
  most and least booked types, resources nobody booked, the busiest hour and
  no-shows, to guide where to invest. Then KPIs, bookings per week, busiest
  times of day (last 7 days by default), bookings by resource type and by
  building. Click any bar for a full breakdown; browse any week or month.
- **Fast sign-in** — the database and sign-in connections are kept open and
  checked every minute in the background, so signing in does not wait for
  Supabase to reconnect.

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
│   ├── seed.py       # Demo accounts, resources and bookings
│   ├── demo_data.py  # Realistic made-up activity for a live demo
│   └── demo_day.py   # Tops that up the day before a demo, with senior staff
├── tests/
│   ├── test_validation.py     # Input and password rules
│   ├── test_access.py         # Sign-in and student/staff/admin permissions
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
   For a live demo, fill an empty bookings table with realistic made-up
   activity (about 40 students who cannot sign in, six weeks of bookings,
   requests, blocks, waitlists and the activity log):
   ```bash
   python db/demo_data.py
   ```
   The day before a demo, top it up so every feature has something to show
   (senior staff accounts, the next two weeks booked, requests waiting for
   each department, waitlist queues). Add `--dry-run` to try it first:
   ```bash
   python db/demo_day.py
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

Created by `db/seed.py` (the senior staff by `db/demo_day.py`). All use the
`DEMO_PASSWORD` set in `.env`.

| Email                     | Role                                              |
|---------------------------|---------------------------------------------------|
| student@example.com       | Student                                           |
| staff@example.com         | Staff                                             |
| senior@warwick.ac.uk      | Senior staff, Computer Science (labs, VR headsets) |
| senior.media@example.com  | Senior staff, Media and Communication (camera, podcast and projector kits) |
| admin@example.com         | Admin                                             |

## Design notes

- Passwords are handled entirely by Supabase Auth. Our own tables hold no
  passwords, only each person's university details.
- Double-booking is prevented twice: the app checks before saving, and the
  database has its own rule that rejects overlapping confirmed bookings.
- A resource that has bookings cannot be deleted, so history is kept for
  reporting; it is set to Inactive instead.
- Every table has row-level security switched on with no public policies, so
  the data can only be reached through this application's server.
- Opening hours depend on the resource type (see above); `OPEN_HOUR` and
  `CLOSE_HOUR` in `db.py` are the outer limits (0–24). A booking sits within one day: it can end at 24:00 (midnight) but
  cannot run past it, so an overnight stay is two bookings.
- The date and time pickers and the profile menu use a small amount of
  JavaScript; without it the browser's built-in controls are used.

## Licence

This project is for educational purposes.
