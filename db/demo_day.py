# db/demo_day.py
# ------------------------------------------------------------
# Tops up the demo database so every feature can be shown on the day:
#
#  * senior staff: two sign-in accounts that look after a department's
#    rooms (Computer Science, and Media and Communication's equipment),
#    and a senior member of staff in every other department too;
#  * the last few days filled in, and the next two weeks booked;
#  * bookings for every sign-in account tomorrow, spread over the day, so
#    check-in and check-out can be shown whatever time the demo starts;
#  * requests waiting for each department's senior staff and for admins
#    (soon, clashing, old, and "already has a room at that time" ones);
#  * requests senior staff decided in the past two weeks;
#  * people queuing on the waitlist, several for each department's rooms;
#  * the activity log entries that go with all of it.
#
# It only ADDS rows (and switches on the senior flag for the senior staff).
# Run it once, after db/demo_data.py (add --dry-run to try it without saving):
#     python db/demo_day.py
# The sign-in accounts use DEMO_PASSWORD from .env, like db/seed.py.
# ------------------------------------------------------------
import os
import random
import sys
from datetime import datetime, time, timedelta

import psycopg2
from dotenv import load_dotenv

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
from demo_data import Demo, NOW, TODAY, PURPOSES, hm, when_text  # noqa: E402
from seed import ensure_user  # noqa: E402

random.seed(1207)
SHARED = ("Library and Learning Resources", "Central Teaching Spaces")

# Sign-in accounts for senior staff (made-up people). (email, first, last, staff number, department)
SENIOR_LOGINS = [
    ("senior@warwick.ac.uk", "Priya", "Raman", "S1000102", "Computer Science"),
    ("senior.media@example.com", "Marcus", "Hale", "S1000103", "Media and Communication"),
]
# Data-only staff from db/demo_data.py who are their department's senior staff.
SENIOR_DATA_STAFF = [("Helen", "Marsh"), ("Claire", "Dubois"), ("Tom", "Ashworth")]

REQUEST_REASONS = {
    "Computer Lab": ["Need the GPU machines for our group project", "Training a model for my dissertation",
                     "Our department's labs are fully booked this week", "Running a coding workshop for my society"],
    "Specialist Equipment": ["Filming our group presentation", "Recording a podcast for a module assignment",
                             "Open day stand", "Interview recordings for my research project"],
    "Academic Support Session": ["Help with Python for my coursework", "Stuck on a data structures assignment"],
    "Group-Work Space": ["Group project meeting", "Case study prep with my team", "Society committee meeting"],
    "Study Room": ["Quiet place to revise before my exam", "Dissertation writing"],
}
DECLINES = ["Room needed for teaching", "Please give a reason for using another department's equipment",
            "Already booked for a department event", "Please book a room in your own department"]
WAIT_REASONS = ["Group project meeting", "Revision before an exam", "Need the GPU workstations",
                "Filming for a module assignment", "Practising a presentation", "Study group for the coursework"]


def at(d, minutes):
    return datetime.combine(d, time()) + timedelta(minutes=minutes)


class DemoDay(Demo):
    def load_busy(self, first, last):
        """What is already booked, so nothing new clashes with it."""
        self.cur.execute("""SELECT b.resource_id, b.user_id::text, b.booking_date,
                                   EXTRACT(HOUR FROM b.start_time) * 60 + EXTRACT(MINUTE FROM b.start_time),
                                   EXTRACT(HOUR FROM b.end_time) * 60 + EXTRACT(MINUTE FROM b.end_time), s.code
                            FROM bookings b JOIN booking_statuses s USING (status_id)
                            WHERE b.booking_date BETWEEN %s AND %s
                              AND s.code IN ('confirmed', 'completed', 'blocked', 'no_show')""", (first, last))
        for rid, uid, d, s, e, code in self.cur.fetchall():
            e = 1440 if e == 0 else e
            self.take(rid, None if code == "blocked" else uid, d, int(s), int(e))

    def people_by_role(self):
        """The made-up people already in the database (no sign-in)."""
        self.cur.execute("""SELECT p.user_id::text, p.first_name || ' ' || p.last_name, p.role, d.name,
                                   p.first_name, p.last_name
                            FROM profiles p JOIN auth.users u ON u.id = p.user_id
                            LEFT JOIN departments d ON d.department_id = p.department_id
                            WHERE u.email LIKE %s""", ("%@demo.campus-booking.test",))
        out = {"student": [], "staff": []}
        for uid, name, role, dept, first, last in self.cur.fetchall():
            out.setdefault(role, []).append({"id": uid, "name": name, "role": role, "dept": dept,
                                             "first": first, "last": last})
        return out["student"], out["staff"]

    def logins(self):
        """Every account someone can sign in with (anything not made up)."""
        self.cur.execute("""SELECT p.user_id::text, p.first_name || ' ' || p.last_name, p.role, d.name, u.email,
                                   p.is_senior
                            FROM profiles p JOIN auth.users u ON u.id = p.user_id
                            LEFT JOIN departments d ON d.department_id = p.department_id
                            WHERE u.email NOT LIKE %s""", ("%@demo.campus-booking.test",))
        return [{"id": uid, "name": name, "role": role, "dept": dept, "email": email, "senior": senior}
                for uid, name, role, dept, email, senior in self.cur.fetchall()]

    def fixed(self, rooms, person, d, s, e, purpose, attendees=None):
        """A confirmed booking at a set time, in the first of `rooms` that is free."""
        if not self.person_free(person["id"], d, s, e):
            return None
        for room in rooms:
            if self.free(room["id"], d, s, e):
                bid, c = self.add(room, person, d, s, e, "confirmed", purpose, attendees=attendees,
                                  created=NOW - timedelta(days=random.randint(1, 6), minutes=random.randint(0, 500)))
                self.take(room["id"], person["id"], d, s, e)
                self.note(c, person["id"], "booking.created", when_text(room["name"], d, hm(s), hm(e)), bid, room["id"])
                return room
        return None

    def ask(self, room, person, d, s, e, purpose, asked_ago, outcome="waiting", decider=None, reason=None):
        """A request (pending, or decided by `decider`). Only free slots are asked for."""
        what = when_text(room["name"], d, hm(s), hm(e))
        created = min(NOW - timedelta(minutes=20), at(d, s) - timedelta(hours=3)) - asked_ago
        if outcome == "waiting":
            bid, _ = self.add(room, person, d, s, e, "pending", purpose, created=created)
            self.note(created, person["id"], "request.created", what, bid, room["id"])
            return bid
        done = at(d, e) <= NOW
        decided = min(NOW - timedelta(minutes=5), created + timedelta(hours=random.uniform(.5, 18)))
        by = " · by senior staff" if decider["role"] == "staff" else " · by an admin"
        if outcome == "approved":
            if not self.free(room["id"], d, s, e):
                return None
            bid, _ = self.add(room, person, d, s, e, "completed" if done else "confirmed", purpose, created=created,
                              checked_in=hm(s + random.choice([0, 3, 6])) if done else None,
                              checked_out=hm(e) if done else None)
            self.take(room["id"], person["id"], d, s, e)
            self.note(created, person["id"], "request.created", what, bid, room["id"])
            self.note(decided, decider["id"], "request.approved", f"{what} (for {person['name']}){by}", bid)
        else:
            bid, _ = self.add(room, person, d, s, e, "declined", purpose, created=created, note=reason)
            self.note(created, person["id"], "request.created", what, bid, room["id"])
            self.note(decided, decider["id"], "request.declined", f"{what} (for {person['name']}) · {reason}{by}", bid)
        return bid

    def free_slot(self, room, d, length, earliest=9 * 60, latest=18 * 60):
        starts = list(range(earliest, latest - length + 1, 30))
        random.shuffle(starts)
        return next((s for s in starts if self.free(room["id"], d, s, s + length)), None)

    def wait(self, room, d, s, e, person, purpose, ago):
        self.cur.execute("""INSERT INTO waitlist (resource_id, user_id, booking_date, start_time, end_time, purpose,
                                status, created_at) VALUES (%s, %s, %s, %s, %s, %s, 'waiting', %s)""",
                         (room["id"], person["id"], d, hm(s), hm(e), purpose, NOW - ago))
        self.note(NOW - ago, person["id"], "waitlist.joined", f"{when_text(room['name'], d, hm(s), hm(e))}")


def main():
    load_dotenv(os.path.join(HERE, "..", ".env"))
    password = os.environ.get("DEMO_PASSWORD")
    if not os.environ.get("DATABASE_URL") or not password:
        sys.exit("Set DATABASE_URL and DEMO_PASSWORD in .env first.")
    con = psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=15)
    with con, con.cursor() as cur:
        cur.execute("ALTER TABLE profiles ADD COLUMN IF NOT EXISTS is_senior boolean NOT NULL DEFAULT false")
        cur.execute("SELECT count(*) FROM bookings WHERE status_id = 5 AND booking_date > %s", (TODAY,))
        if cur.fetchone()[0] >= 10:
            sys.exit("Requests are already waiting for the coming days: this script has already been run.")

        # ---------- senior staff ----------
        for email, first, last, number, dept in SENIOR_LOGINS:
            uid = ensure_user(cur, password, email, first, last, "staff", number, dept, None)
            cur.execute("UPDATE profiles SET is_senior = true WHERE user_id = %s", (uid,))
        for first, last in SENIOR_DATA_STAFF:
            cur.execute("""UPDATE profiles SET is_senior = true WHERE role = 'staff' AND first_name = %s
                           AND last_name = %s""", (first, last))

        demo = DemoDay(cur)
        first_day, last_day = TODAY - timedelta(days=4), TODAY + timedelta(days=14)
        demo.load_busy(first_day, last_day)
        demo.admins = demo.ids_of("admin")
        students, data_staff = demo.people_by_role()
        logins = demo.logins()
        login_students = [p for p in logins if p["role"] == "student"]
        login_staff = [p for p in logins if p["role"] == "staff"]
        admins = [p for p in logins if p["role"] == "admin"]
        seniors = {p["dept"]: p for p in login_staff if p["senior"]}
        cur.execute("""SELECT p.user_id::text, p.first_name || ' ' || p.last_name, d.name FROM profiles p
                       JOIN departments d USING (department_id) WHERE p.role = 'staff' AND p.is_senior""")
        for uid, name, dept in cur.fetchall():
            seniors.setdefault(dept, {"id": uid, "name": name, "role": "staff", "dept": dept})
        rooms = demo.rooms()
        by_name = {r["name"]: r for rs in rooms.values() for r in rs}
        everyone = students + login_students
        all_staff = data_staff + login_staff
        weights = {"Study Room": 30, "Group-Work Space": 24, "Computer Lab": 16, "Specialist Equipment": 6,
                   "Academic Support Session": 8}
        bookable = [r for t, rs in rooms.items() for r in rs if t in weights]
        w = [weights[r["type"]] / len(rooms[r["type"]]) for r in bookable]
        teaching = rooms.get("Lecture Hall", []) + rooms.get("Classroom", [])

        # ---------- the last few days, and the next two weeks ----------
        for offset in range(-3, 15):
            d = TODAY + timedelta(days=offset)
            weekday = d.weekday() < 5
            n = (30 if weekday else 12) if offset <= 0 else int((34 if weekday else 10) * max(.3, 1 - offset / 15))
            for _ in range(n):
                demo.booking(random.choices(bookable, weights=w)[0], random.choice(everyone), d)
            if weekday and teaching:
                for _ in range(5 if offset <= 1 else 3):
                    demo.booking(random.choice(teaching), random.choice(all_staff), d)

        # ---------- every sign-in account has something tomorrow ----------
        tomorrow = TODAY + timedelta(days=1)
        day_slots = [(9 * 60, 10 * 60 + 30), (11 * 60, 12 * 60 + 30), (13 * 60, 14 * 60 + 30),
                     (15 * 60, 16 * 60 + 30), (17 * 60, 18 * 60 + 30)]
        study = rooms["Study Room"] + rooms["Group-Work Space"]
        own_labs = {"Computer Science": [by_name[n] for n in ("AI Lab 1", "AI Lab 2", "AI Lab 3") if n in by_name]}
        for i, p in enumerate(login_students):
            # Three bookings tomorrow at different times of day, then a few more this week.
            for k in range(3):
                s, e = day_slots[(i + k * 2) % len(day_slots)]
                picks = own_labs.get(p["dept"], []) if k == 1 else []
                demo.fixed(picks + random.sample(study, len(study)), p, tomorrow, s, e,
                           random.choice(PURPOSES["Study Room"][:-1] + PURPOSES["Group-Work Space"]))
            for offset in (2, 3, 5):
                s = random.choice([9, 10, 11, 13, 14, 15]) * 60
                demo.fixed(random.sample(study, len(study)), p, TODAY + timedelta(days=offset), s, s + 120,
                           random.choice(PURPOSES["Group-Work Space"]))
        for i, p in enumerate(login_staff):
            s = (9 + 2 * (i % 4)) * 60
            demo.fixed(random.sample(teaching, len(teaching)), p, tomorrow, s, s + 120,
                       random.choice(PURPOSES["Lecture Hall"] + PURPOSES["Classroom"]), attendees=random.choice([20, 28, 35]))
            demo.fixed(random.sample(study, len(study)), p, tomorrow, s + 180, s + 240, "Meeting with students")

        # ---------- requests waiting for each department's senior staff ----------
        def outsiders(dept, pool=None):
            return [p for p in (pool or students) if p["dept"] and p["dept"] != dept]

        def room_list(*names):
            return [by_name[n] for n in names if n in by_name]

        plans = {
            "Computer Science": room_list("AI Lab 1", "AI Lab 2", "AI Lab 3", "VR Headset 1", "VR Headset 2",
                                          "Programming Help Desk"),
            "Media and Communication": room_list("Camera Kit 1", "Camera Kit 2", "Camera Kit 3", "Podcast Kit 1",
                                                 "Projector Set 1", "Projector Set 2"),
            "Engineering": room_list("Robotics Lab 1", "Robotics Lab 2", "Group Room 4"),
            "Business School": room_list("Collaboration Hub 1", "Collaboration Hub 2", "Study Room E"),
        }
        waiting = 0
        for dept, dept_rooms in plans.items():
            if not dept_rooms:
                continue
            many = 9 if dept in ("Computer Science", "Media and Communication") else 4
            for k in range(many):
                room = dept_rooms[k % len(dept_rooms)]
                d = TODAY + timedelta(days=1 + k % 6)
                length = 60 if room["type"] == "Academic Support Session" else random.choice([90, 120, 180])
                s = demo.free_slot(room, d, length)
                if s is None:
                    continue
                person = random.choice(outsiders(dept))
                reason = random.choice(REQUEST_REASONS.get(room["type"], ["Group project"]))
                asked = timedelta(days=3, hours=random.randint(1, 20)) if k in (2, 5) else \
                    timedelta(hours=random.randint(1, 30))
                demo.ask(room, person, d, s, s + length, reason, asked)
                waiting += 1
            # Two people asking for the same room at the same time tomorrow: approving one rules out the other.
            room = dept_rooms[0]
            s = demo.free_slot(room, tomorrow, 120, 10 * 60, 17 * 60)
            if s is not None:
                a, b = random.sample(outsiders(dept), 2)
                demo.ask(room, a, tomorrow, s, s + 120, random.choice(REQUEST_REASONS[room["type"]]),
                         timedelta(hours=20))
                demo.ask(room, b, tomorrow, s + 60, s + 180, random.choice(REQUEST_REASONS[room["type"]]),
                         timedelta(hours=9))
                waiting += 2

        # Requests from the sign-in students, so they can show their side too.
        cs_rooms, media_rooms = plans["Computer Science"], plans["Media and Communication"]
        for i, p in enumerate(login_students):
            target = media_rooms if p["dept"] == "Computer Science" else cs_rooms
            if not target:
                continue
            room = target[i % len(target)]
            d = TODAY + timedelta(days=2 + i % 4)
            s = demo.free_slot(room, d, 120)
            if s is not None:
                demo.ask(room, p, d, s, s + 120, random.choice(REQUEST_REASONS[room["type"]]),
                         timedelta(hours=random.randint(2, 30)))
                waiting += 1

        # One that starts soon after the demo begins, and one for someone who already holds a room then.
        for dept in ("Computer Science", "Media and Communication"):
            room = plans[dept][-1]
            s = demo.free_slot(room, tomorrow, 60, 9 * 60, 11 * 60)
            if s is not None:
                demo.ask(room, random.choice(outsiders(dept)), tomorrow, s, s + 60,
                         random.choice(REQUEST_REASONS[room["type"]]), timedelta(hours=14))
                waiting += 1
        holder = next((p for p in login_students if p["dept"] != "Computer Science"
                       and demo.held.get((p["id"], tomorrow))), None)
        if holder and cs_rooms:
            # A student who already has a room tomorrow asks for an AI lab at the same time.
            s, e = demo.held[(holder["id"], tomorrow)][-1]
            for room in cs_rooms:
                if demo.free(room["id"], tomorrow, s, e):
                    demo.ask(room, holder, tomorrow, s, e, "Need the GPU machines for the first hour as well",
                             timedelta(hours=16))
                    waiting += 1
                    break

        # ---------- requests senior staff decided in the past two weeks ----------
        decided = 0
        for dept, dept_rooms in plans.items():
            decider = seniors.get(dept)
            if not decider or not dept_rooms:
                continue
            for _ in range(6):
                room = random.choice(dept_rooms)
                d = TODAY - timedelta(days=random.randint(1, 13))
                length = 60 if room["type"] == "Academic Support Session" else 120
                s = demo.free_slot(room, d, length)
                if s is None:
                    continue
                outcome = random.choices(["approved", "declined"], weights=[7, 3])[0]
                if demo.ask(room, random.choice(outsiders(dept)), d, s, s + length,
                            random.choice(REQUEST_REASONS[room["type"]]), timedelta(hours=random.randint(2, 40)),
                            outcome=outcome, decider=decider, reason=random.choice(DECLINES)):
                    decided += 1

        # ---------- the waitlist ----------
        queued = 0
        cur.execute("""SELECT b.resource_id, b.booking_date,
                              EXTRACT(HOUR FROM b.start_time) * 60 + EXTRACT(MINUTE FROM b.start_time),
                              EXTRACT(HOUR FROM b.end_time) * 60 + EXTRACT(MINUTE FROM b.end_time),
                              b.user_id::text, d.name
                       FROM bookings b JOIN resources r USING (resource_id)
                       LEFT JOIN departments d ON d.department_id = r.department_id
                       WHERE b.status_id = 1 AND b.booking_date BETWEEN %s AND %s
                       ORDER BY random()""", (tomorrow, TODAY + timedelta(days=6)))
        want = {"Computer Science": 5, "Media and Communication": 4, "Engineering": 2, "Business School": 2,
                "Library and Learning Resources": 4}
        by_id = {r["id"]: r for r in by_name.values()}
        for rid, d, s, e, owner, dept in cur.fetchall():
            if want.get(dept, 0) <= 0 or rid not in by_id:
                continue
            want[dept] -= 1
            pool = [p for p in everyone if p["id"] != owner]
            for k, p in enumerate(random.sample(pool, random.choice([1, 2, 3]))):
                demo.wait(by_id[rid], d, int(s), int(e), p, random.choice(WAIT_REASONS),
                          timedelta(hours=30 - k * 6, minutes=random.randint(0, 50)))
                queued += 1
        # Two sign-in students queuing too, so their own Waitlist page has something on it.
        cur.execute("""SELECT b.resource_id, b.booking_date,
                              EXTRACT(HOUR FROM b.start_time) * 60 + EXTRACT(MINUTE FROM b.start_time),
                              EXTRACT(HOUR FROM b.end_time) * 60 + EXTRACT(MINUTE FROM b.end_time), b.user_id::text
                       FROM bookings b JOIN resources r USING (resource_id)
                       WHERE b.status_id = 1 AND b.booking_date BETWEEN %s AND %s
                         AND r.resource_name IN ('AI Lab 1', 'AI Lab 2', 'Camera Kit 1', 'Group Room 1')
                       ORDER BY random() LIMIT 4""", (tomorrow, TODAY + timedelta(days=4)))
        for (rid, d, s, e, owner), p in zip(cur.fetchall(), random.sample(login_students, min(4, len(login_students)))):
            if p["id"] != owner and rid in by_id:
                demo.wait(by_id[rid], d, int(s), int(e), p, random.choice(WAIT_REASONS), timedelta(hours=5))
                queued += 1

        # ---------- a few sign-ins, so today's activity log is not empty ----------
        for p in random.sample(everyone, 8) + login_staff + admins:
            demo.note(NOW - timedelta(minutes=random.randint(10, 600)), p["id"], "signin.ok", f"Signed in as {p['role']}")

        cur.executemany("""INSERT INTO activity_log (at, actor_id, action, details, booking_id, resource_id)
                           VALUES (%s, %s, %s, %s, %s, %s)""", sorted(demo.log, key=lambda r: r[0]))
        print("bookings added:", dict(sorted(demo.counts.items())))
        print(f"requests waiting: {waiting} · decided by senior staff: {decided} · waitlist places: {queued}")
        print("senior staff:", ", ".join(f"{p['name']} ({d})" for d, p in sorted(seniors.items())))
        if "--dry-run" in sys.argv:
            raise SystemExit("Dry run: nothing was saved.")      # leaving the block with an error rolls back
    con.close()


if __name__ == "__main__":
    main()
