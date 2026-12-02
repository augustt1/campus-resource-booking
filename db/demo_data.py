# db/demo_data.py
# ------------------------------------------------------------
# Fills the database with realistic, made-up activity for a live demo:
# about 40 students and a few staff (data only: they have no password and
# cannot sign in), six weeks of history and two weeks ahead, and every
# kind of outcome the app handles: completed bookings (some checked out
# early), no-shows, cancellations, requests approved / declined / expired /
# still waiting (two of them clashing), admin blocks, waitlist places, and
# the activity log entries that go with all of it.
#
# It only ADDS rows. Run it on an empty bookings table:
#     python db/demo_data.py
# The same seed gives the same data every time.
# ------------------------------------------------------------
import os
import random
import secrets
import sys
from datetime import date, datetime, time, timedelta

import psycopg2
from dotenv import load_dotenv

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from validation import rule_for, outside_department  # noqa: E402

random.seed(2026)
NOW = datetime.now().replace(second=0, microsecond=0)
TODAY = NOW.date()
DAYS_BACK, DAYS_AHEAD = 42, 14
DEMO_DOMAIN = "demo.campus-booking.test"        # ".test" can never be a real address

FIRST = ["Aisha", "Ben", "Chloe", "Daniel", "Ella", "Farhan", "Grace", "Harry", "Isla", "Jack", "Kiran", "Lucy",
         "Mohammed", "Niamh", "Oliver", "Priya", "Qasim", "Rosie", "Samuel", "Tara", "Usman", "Valentina", "Will",
         "Xin", "Yasmin", "Zain", "Amara", "Callum", "Deepa", "Ethan", "Freya", "Gabriel", "Hannah", "Ibrahim",
         "Jasmine", "Kofi", "Leah", "Mateo", "Nadia", "Owen", "Sofia", "Tomasz", "Wen", "Zara"]
LAST = ["Ahmed", "Baker", "Chen", "Davies", "Evans", "Fernandes", "Green", "Hughes", "Iqbal", "Jones", "Khan",
        "Li", "Murphy", "Nowak", "Okafor", "Patel", "Quinn", "Rahman", "Singh", "Taylor", "Usman", "Vasquez",
        "Wilson", "Xu", "Young", "Zhang", "Adeyemi", "Brennan", "Costa", "Dimitrov"]
COURSES = {
    "Computer Science": ["BSc Computer Science", "MSc Data Analytics", "MEng Computer Systems Engineering"],
    "WMG": ["MSc Applied Artificial Intelligence", "MSc Cyber Security Management", "BEng Applied Engineering"],
    "Business School": ["BSc Management", "MSc Business Analytics", "BSc Accounting and Finance"],
    "Engineering": ["MEng Mechanical Engineering", "BEng Civil Engineering", "MSc Robotics"],
    "Media and Communication": ["BA Media and Creative Industries", "MA Digital Media"],
}
PURPOSES = {
    "Study Room": ["Exam revision", "Dissertation writing", "Quiet study", "Coursework", "Reading week prep",
                   "Revision for Thursday's test", ""],
    "Group-Work Space": ["Group project meeting", "Presentation practice", "Society committee meeting",
                         "Hackathon planning", "Lab report write-up", "Case study prep"],
    "Computer Lab": ["Model training", "Coursework on lab PCs", "MATLAB assignment", "Data analysis",
                     "GPU experiments for dissertation", "Programming practice"],
    "Specialist Equipment": ["Filming a group presentation", "Recording a podcast episode", "Open day set-up",
                             "Interview recordings"],
    "Academic Support Session": ["Dissertation draft review", "Essay feedback", "Statistics help",
                                 "Referencing help", "CV check"],
    "Lecture Hall": ["Lecture", "Guest lecture", "Revision lecture"],
    "Classroom": ["Seminar", "Tutorial", "Workshop", "Lab briefing"],
}
DECLINE_REASONS = ["Room needed for teaching", "Not enough reason given",
                   "Please book a room in your own department", "One room at a time, please"]
# How popular each kind of room is (most bookings are study and group rooms).
TYPE_WEIGHT = {"Study Room": 30, "Group-Work Space": 24, "Computer Lab": 16, "Specialist Equipment": 6,
               "Academic Support Session": 8, "Classroom": 0, "Lecture Hall": 0}


def hm(m):
    return f"{m // 60:02d}:{m % 60:02d}"


def mins(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def when_text(name, d, s, e, who=None):
    return f"{name} · {d.strftime('%a %d %b')} {s}–{e}" + (f" (for {who})" if who else "")


class Demo:
    def __init__(self, cur):
        self.cur = cur
        self.busy = {}             # (resource_id, date) -> [(start, end)] for kept bookings and blocks
        self.held = {}             # (user_id, date) -> [(start, end)] so nobody holds two rooms at once
        self.counts = {}
        self.log = []              # activity rows, inserted at the end

    # ---------- people ----------
    def department_ids(self):
        self.cur.execute("SELECT department_id, name FROM departments")
        return {name: did for did, name in self.cur.fetchall()}

    def make_person(self, first, last, role, uni_id, dept, course):
        email = f"{first}.{last}.{uni_id[-3:]}@{DEMO_DOMAIN}".lower()
        # A random password nobody knows, stored as a hash: these people are data, not logins.
        self.cur.execute(
            """INSERT INTO auth.users (instance_id, id, aud, role, email, encrypted_password, email_confirmed_at,
                   raw_app_meta_data, raw_user_meta_data, created_at, updated_at,
                   confirmation_token, recovery_token, email_change, email_change_token_new)
               VALUES ('00000000-0000-0000-0000-000000000000', gen_random_uuid(), 'authenticated', 'authenticated',
                   %s, extensions.crypt(%s, extensions.gen_salt('bf')), now(),
                   '{"provider":"email","providers":["email"]}', '{"demo": true}', now(), now(), '', '', '', '')
               ON CONFLICT DO NOTHING RETURNING id""",
            (email, secrets.token_urlsafe(32)))
        row = self.cur.fetchone()
        if not row:
            self.cur.execute("SELECT id FROM auth.users WHERE email = %s", (email,))
            row = self.cur.fetchone()
        uid = row[0]
        self.cur.execute(
            """INSERT INTO profiles (user_id, university_id, first_name, last_name, role, department_id, course)
               VALUES (%s, %s, %s, %s, %s, (SELECT department_id FROM departments WHERE name = %s), %s)
               ON CONFLICT (user_id) DO NOTHING""",
            (uid, uni_id, first, last, role, dept, course))
        return {"id": str(uid), "name": f"{first} {last}", "role": role, "dept": dept}

    def people(self):
        names = set()
        students, staff = [], []
        depts = list(COURSES)
        for i in range(42):
            while True:
                first, last = random.choice(FIRST), random.choice(LAST)
                if (first, last) not in names:
                    names.add((first, last))
                    break
            dept = random.choices(depts, weights=[30, 30, 18, 14, 8])[0]
            students.append(self.make_person(first, last, "student", f"U22{10100 + i * 7:05d}", dept,
                                             random.choice(COURSES[dept])))
        for i, (first, last, dept) in enumerate([("Helen", "Marsh", "WMG"), ("Rajesh", "Kumar", "Computer Science"),
                                                 ("Claire", "Dubois", "Business School"),
                                                 ("Tom", "Ashworth", "Engineering")]):
            staff.append(self.make_person(first, last, "staff", f"S20{3010 + i:05d}", dept, None))
        # The real demo accounts take part too, so signing in shows a full calendar.
        self.cur.execute("""SELECT p.user_id::text, p.first_name || ' ' || p.last_name, p.role, d.name, u.email
                            FROM profiles p JOIN auth.users u ON u.id = p.user_id
                            LEFT JOIN departments d ON d.department_id = p.department_id
                            WHERE u.email IN ('student@example.com', 'edwardbclorincz@gmail.com',
                                              'staff@example.com', 'staff@warwick.ac.uk')""")
        demo = {email: {"id": uid, "name": name.strip(), "role": role, "dept": dept}
                for uid, name, role, dept, email in self.cur.fetchall()}
        self.admins = self.ids_of("admin")
        return students, staff, demo

    def ids_of(self, role):
        self.cur.execute("SELECT user_id::text, first_name || ' ' || last_name FROM profiles WHERE role = %s", (role,))
        return self.cur.fetchall()

    # ---------- rooms ----------
    def rooms(self):
        self.cur.execute("""SELECT r.resource_id, r.resource_name, t.name, d.name
                            FROM resources r JOIN resource_types t ON t.type_id = r.type_id
                            LEFT JOIN departments d ON d.department_id = r.department_id
                            WHERE r.is_active""")
        by_type = {}
        for rid, name, rtype, dept in self.cur.fetchall():
            by_type.setdefault(rtype, []).append({"id": rid, "name": name, "type": rtype, "dept": dept})
        return by_type

    # ---------- the slot bookkeeping ----------
    def free(self, rid, d, s, e):
        return all(e <= a or s >= b for a, b in self.busy.get((rid, d), []))

    def person_free(self, uid, d, s, e):
        return all(e <= a or s >= b for a, b in self.held.get((uid, d), []))

    def take(self, rid, uid, d, s, e):
        self.busy.setdefault((rid, d), []).append((s, e))
        if uid:
            self.held.setdefault((uid, d), []).append((s, e))

    def pick_slot(self, room, d, length=None):
        rule = rule_for(room["type"])
        lo, hi = max(rule.open_hour, 8), min(rule.close_hour, 22)
        length = length or random.choice([60, 60, 90, 120, 120, 180])
        length = min(length, int(rule.max_hours * 60), (hi - lo) * 60)
        # Busiest late morning and afternoon, like a real campus.
        starts = list(range(lo * 60, hi * 60 - length + 1, 30))
        if not starts:
            return None
        weights = [3 if 600 <= s <= 960 else 2 if 540 <= s <= 1080 else 1 for s in starts]
        for _ in range(12):
            s = random.choices(starts, weights=weights)[0]
            if self.free(room["id"], d, s, s + length):
                return s, s + length
        return None

    # ---------- writing ----------
    def add(self, room, person, d, s, e, status, purpose="", created=None, checked_in=None, checked_out=None,
            booked_end=None, booked_start=None, attendees=None, note=None):
        created = created or datetime.combine(d, time(9)) - timedelta(days=random.randint(1, 10),
                                                                     minutes=random.randint(0, 600))
        created = min(created, NOW - timedelta(minutes=5))
        self.cur.execute(
            """INSERT INTO bookings (resource_id, user_id, booking_date, start_time, end_time, purpose, status_id,
                   created_at, checked_in, checked_out, booked_end, booked_start, attendees, decision_note)
               VALUES (%s, %s, %s, %s, %s, %s, (SELECT status_id FROM booking_statuses WHERE code = %s),
                       %s, %s, %s, %s, %s, %s, %s) RETURNING booking_id""",
            (room["id"], person["id"], d, hm(s), "24:00" if e >= 1440 else hm(e), purpose, status, created,
             checked_in, checked_out, booked_end, booked_start, attendees, note))
        bid = self.cur.fetchone()[0]
        self.counts[status] = self.counts.get(status, 0) + 1
        return bid, created

    def note(self, at, actor, action, details, bid=None, rid=None):
        self.log.append((min(at, NOW), actor, action, details, bid, rid))

    # ---------- one ordinary booking, with its whole story ----------
    def booking(self, room, person, d):
        slot = self.pick_slot(room, d)
        if not slot:
            return
        s, e = slot
        if not self.person_free(person["id"], d, s, e):
            return
        start_dt = datetime.combine(d, time()) + timedelta(minutes=s)
        end_dt = datetime.combine(d, time()) + timedelta(minutes=e)
        purpose = random.choice(PURPOSES.get(room["type"], [""]))
        attendees = random.choice([18, 24, 30, 35]) if room["type"] in ("Lecture Hall", "Classroom") else None
        what = when_text(room["name"], d, hm(s), hm(e))
        roll = random.random()

        if end_dt <= NOW:                                         # in the past
            if roll < 0.10:
                bid, c = self.add(room, person, d, s, e, "cancelled", purpose)
                self.note(c, person["id"], "booking.created", what, bid, room["id"])
                self.note(c + (start_dt - c) * random.uniform(.3, .95), person["id"], "booking.cancelled", what, bid)
                return
            if roll < 0.20:                                       # nobody came: released after 15 minutes
                released = s + 15
                bid, c = self.add(room, person, d, s, released, "no_show", purpose, booked_end=hm(e),
                                  attendees=attendees)
                self.take(room["id"], person["id"], d, s, released)
                self.note(c, person["id"], "booking.created", what, bid, room["id"])
                self.note(start_dt + timedelta(minutes=15), None, "booking.no_show",
                          f"{what} · nobody checked in within 15 minutes · freed from {hm(released)}", bid, room["id"])
                return
            if roll < 0.27:                                       # ended without anyone checking in
                bid, c = self.add(room, person, d, s, e, "confirmed", purpose, attendees=attendees)
                self.take(room["id"], person["id"], d, s, e)
                self.note(c, person["id"], "booking.created", what, bid, room["id"])
                return
            arrive = s + random.choice([-10, -5, 0, 2, 4, 7, 12])
            arrive = max(arrive, s - 15)
            if arrive < s and not self.free(room["id"], d, arrive, s):
                arrive = s                                        # the room was still in use: no early start
            early_start = hm(arrive) if arrive < s else None
            start = arrive if arrive < s else s
            if random.random() < 0.3 and e - start > 60:           # left early: the rest goes back
                leave = random.randrange(start + 30, e - 15, 5)
                bid, c = self.add(room, person, d, start, leave, "completed", purpose, checked_in=hm(arrive),
                                  checked_out=hm(leave), booked_end=hm(e),
                                  booked_start=hm(s) if early_start else None, attendees=attendees)
                self.take(room["id"], person["id"], d, start, leave)
                self.note(c, person["id"], "booking.created", what, bid, room["id"])
                self.note(datetime.combine(d, time()) + timedelta(minutes=arrive), person["id"],
                          "booking.checked_in", f"{what} · at {hm(arrive)} · room code confirmed", bid)
                self.note(datetime.combine(d, time()) + timedelta(minutes=leave), person["id"],
                          "booking.checked_out", f"{what} · at {hm(leave)} · left early", bid)
            else:
                bid, c = self.add(room, person, d, start, e, "completed", purpose, checked_in=hm(arrive),
                                  checked_out=hm(e), booked_start=hm(s) if early_start else None,
                                  attendees=attendees)
                self.take(room["id"], person["id"], d, start, e)
                self.note(c, person["id"], "booking.created", what, bid, room["id"])
                self.note(datetime.combine(d, time()) + timedelta(minutes=arrive), person["id"],
                          "booking.checked_in", f"{what} · at {hm(arrive)} · room code confirmed", bid)
            if random.random() < 0.04:                            # the odd mistyped room code first
                self.note(datetime.combine(d, time()) + timedelta(minutes=arrive - 1), person["id"],
                          "booking.checkin_failed", f"{what} · wrong room code", bid)
            return

        if start_dt <= NOW < end_dt:                              # happening right now
            checked = random.random() < 0.8
            arrive = s + random.choice([0, 2, 5]) if checked else None
            bid, c = self.add(room, person, d, s, e, "confirmed", purpose, checked_in=hm(arrive) if checked else None,
                              attendees=attendees)
            self.take(room["id"], person["id"], d, s, e)
            self.note(c, person["id"], "booking.created", what, bid, room["id"])
            if checked:
                self.note(datetime.combine(d, time()) + timedelta(minutes=arrive), person["id"],
                          "booking.checked_in", f"{what} · at {hm(arrive)} · room code confirmed", bid)
            return

        # in the future
        if roll < 0.08:
            bid, c = self.add(room, person, d, s, e, "cancelled", purpose)
            self.note(c, person["id"], "booking.created", what, bid, room["id"])
            self.note(min(NOW, c + timedelta(hours=random.randint(2, 48))), person["id"], "booking.cancelled", what, bid)
            return
        bid, c = self.add(room, person, d, s, e, "confirmed", purpose, attendees=attendees)
        self.take(room["id"], person["id"], d, s, e)
        self.note(c, person["id"], "booking.created", what, bid, room["id"])

    # ---------- requests ----------
    def request(self, room, person, d, outcome, s=None, e=None, purpose=None):
        if s is None:
            slot = self.pick_slot(room, d)
            if not slot:
                return
            s, e = slot
        purpose = purpose or random.choice(["Need the GPU machines for our group project",
                                            "Our department's labs are fully booked this week",
                                            "Society event, approved by the union",
                                            "Need both rooms for a split workshop",
                                            "Recording equipment is only here"])
        what = when_text(room["name"], d, hm(s), hm(e))
        created = min(NOW - timedelta(hours=random.randint(1, 30)),
                      datetime.combine(d, time()) + timedelta(minutes=s) - timedelta(hours=random.randint(6, 72)))
        admin_id, admin_name = random.choice(self.admins)
        if outcome == "approved" and self.free(room["id"], d, s, e):
            done = datetime.combine(d, time()) + timedelta(minutes=e) <= NOW
            bid, _ = self.add(room, person, d, s, e, "completed" if done else "confirmed", purpose, created=created,
                              checked_in=hm(s + 3) if done else None, checked_out=hm(e) if done else None)
            self.take(room["id"], person["id"], d, s, e)
            self.note(created, person["id"], "request.created", what, bid, room["id"])
            self.note(created + timedelta(hours=random.uniform(.5, 20)), admin_id, "request.approved",
                      f"{what} (for {person['name']})", bid)
        elif outcome == "declined":
            reason = random.choice(DECLINE_REASONS)
            bid, _ = self.add(room, person, d, s, e, "declined", purpose, created=created, note=reason)
            self.note(created, person["id"], "request.created", what, bid, room["id"])
            self.note(created + timedelta(hours=random.uniform(.5, 20)), admin_id, "request.declined",
                      f"{what} (for {person['name']}) · {reason}", bid)
        elif outcome == "expired":
            bid, _ = self.add(room, person, d, s, e, "declined", purpose, created=created, note="Not decided in time")
            self.note(created, person["id"], "request.created", what, bid, room["id"])
            self.note(datetime.combine(d, time()) + timedelta(minutes=s), None, "request.expired",
                      f"{what} (for {person['name']}) · Not decided in time", bid)
        elif outcome == "waiting":
            bid, _ = self.add(room, person, d, s, e, "pending", purpose, created=created)
            self.note(created, person["id"], "request.created", what, bid, room["id"])

    # ---------- blocks ----------
    def block(self, room, d, s, e, label):
        admin_id, _ = random.choice(self.admins)
        for a, b in list(self.busy.get((room["id"], d), [])):
            if not (e <= a or s >= b):
                return False
        bid, c = self.add(room, {"id": admin_id}, d, s, e, "blocked", label,
                          created=min(NOW, datetime.combine(d, time(8)) - timedelta(days=random.randint(1, 6))))
        self.take(room["id"], None, d, s, e)
        self.note(c, admin_id, "block.created", f"{when_text(room['name'], d, hm(s), hm(e))} · {label}",
                  None, room["id"])
        return True


def main():
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    con = psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=15)
    with con, con.cursor() as cur:
        cur.execute("SELECT count(*) FROM bookings")
        if cur.fetchone()[0]:
            sys.exit("bookings is not empty: this script only fills an empty one.")
        demo = Demo(cur)
        students, staff, real = demo.people()
        rooms = demo.rooms()
        bookable = [r for t, rs in rooms.items() for r in rs if TYPE_WEIGHT.get(t)]
        weights = [TYPE_WEIGHT[r["type"]] / len(rooms[r["type"]]) for r in bookable]
        teaching = rooms.get("Lecture Hall", []) + rooms.get("Classroom", [])
        alex = real.get("student@example.com")
        edward = real.get("edwardbclorincz@gmail.com")
        sam = real.get("staff@example.com")
        wstaff = real.get("staff@warwick.ac.uk")
        everyone = students + [p for p in (alex, edward) if p]
        all_staff = staff + [p for p in (sam, wstaff) if p]

        # Blocks first, so bookings fit around them.
        lab = next((r for r in rooms.get("Computer Lab", []) if r["name"] == "AI Lab 2"), rooms["Computer Lab"][0])
        demo.block(lab, TODAY - timedelta(days=12), 0, 1440, "Maintenance: PC replacement")
        pod = next((r for r in rooms.get("Study Room", []) if "Silent Pod 3" in r["name"]), rooms["Study Room"][0])
        demo.block(pod, TODAY, 0, 1440, "Maintenance: broken heater")                  # out of use right now
        hall = sorted(rooms.get("Lecture Hall", []), key=lambda r: r["name"])
        exam_day = TODAY + timedelta(days=(7 - TODAY.weekday()) % 7 + 1)                # next week's Tuesday
        for r in hall[:3]:
            demo.block(r, exam_day, 9 * 60, 13 * 60, "Exam: January assessments")
        group = rooms.get("Group-Work Space", [])
        if group:
            demo.block(group[0], TODAY + timedelta(days=4), 17 * 60, 21 * 60, "University event: open evening")

        # Ordinary bookings: busy weekdays, quieter weekends, busier nearer exams.
        for offset in range(-DAYS_BACK, DAYS_AHEAD + 1):
            d = TODAY + timedelta(days=offset)
            weekday = d.weekday() < 5
            busy = (26 if weekday else 9) + (offset + DAYS_BACK) // 6
            if offset > 0:
                busy = int(busy * max(.25, 1 - offset / 16))           # fewer booked the further ahead
            for _ in range(busy):
                demo.booking(random.choices(bookable, weights=weights)[0], random.choice(everyone), d)
            if weekday and teaching:                                   # staff teaching
                for _ in range(4 if offset <= 0 else 3):
                    demo.booking(random.choice(teaching), random.choice(all_staff), d)

        # The demo accounts get a believable week of their own.
        for person, picks in ((alex, ["Study Room", "Group-Work Space", "Computer Lab"]),
                              (edward, ["Computer Lab", "Study Room"])):
            if not person:
                continue
            for offset in (-9, -6, -3, -1, 0, 1, 2, 4, 6):
                rtype = random.choice(picks)
                demo.booking(random.choice(rooms[rtype]), person, TODAY + timedelta(days=offset))

        # Requests: decided in the past, and some still waiting now (two clash).
        outside = [r for r in bookable if r["dept"] not in (None, "Library and Learning Resources",
                                                            "Central Teaching Spaces")]
        for _ in range(14):
            p = random.choice(students)
            r = random.choice([x for x in outside if outside_department(p["dept"], x["dept"])] or outside)
            demo.request(r, p, TODAY - timedelta(days=random.randint(1, 35)),
                         random.choices(["approved", "declined", "expired"], weights=[6, 4, 2])[0])
        tomorrow = TODAY + timedelta(days=1)
        imc = next((r for r in outside if r["name"] == "IMC 105"), outside[0])
        a, b = random.sample([p for p in students if p["dept"] != "WMG"], 2)
        demo.request(imc, a, tomorrow, "waiting", 10 * 60, 12 * 60, "Group project needs the GPU machines")
        demo.request(imc, b, tomorrow, "waiting", 11 * 60, 13 * 60, "Final-year project demo")
        for _ in range(3):
            p = random.choice(students)
            r = random.choice([x for x in outside if outside_department(p["dept"], x["dept"])] or outside)
            demo.request(r, p, TODAY + timedelta(days=random.randint(1, 6)), "waiting")
        if alex:
            demo.request(imc, alex, TODAY + timedelta(days=3), "waiting", 14 * 60, 16 * 60,
                         "Need the GPU workstations for my dissertation model")

        # Waitlist: people queuing for popular rooms that are already booked.
        WAIT_REASONS = ("Group project meeting", "Revision before an exam", "Quiet place to write my dissertation",
                        "Practising a presentation", "Interview practice", "Study group for the coursework",
                        "Recording for a module assignment", "Need a room with a big screen")
        cur.execute("""SELECT b.resource_id, b.booking_date, to_char(b.start_time,'HH24:MI'), to_char(b.end_time,'HH24:MI'),
                              b.user_id::text
                       FROM bookings b JOIN resources r ON r.resource_id = b.resource_id
                       WHERE b.status_id = 1 AND b.booking_date > %s ORDER BY random() LIMIT 6""", (TODAY,))
        for i, (rid, d, s, e, owner) in enumerate(cur.fetchall()):
            for p in random.sample([x for x in everyone if x["id"] != owner], 2 if i < 3 else 1):
                cur.execute("""INSERT INTO waitlist (resource_id, user_id, booking_date, start_time, end_time, purpose,
                                   status, created_at) VALUES (%s, %s, %s, %s, %s, %s, 'waiting', %s)""",
                            (rid, p["id"], d, s, e, random.choice(WAIT_REASONS), NOW - timedelta(hours=random.randint(1, 40))))
                demo.note(NOW - timedelta(hours=random.randint(1, 40)), p["id"], "waitlist.joined",
                          f"Booking slot {d} {s}–{e}")
        cur.execute("""SELECT resource_id, booking_date, to_char(start_time,'HH24:MI'), to_char(end_time,'HH24:MI')
                       FROM bookings WHERE status_id = 2 ORDER BY random() LIMIT 5""")
        for rid, d, s, e in cur.fetchall():
            p = random.choice(everyone)
            status = random.choice(["claimed", "expired", "expired"])
            cur.execute("""INSERT INTO waitlist (resource_id, user_id, booking_date, start_time, end_time, purpose,
                               status, created_at) VALUES (%s, %s, %s, %s, %s, '', %s, %s)""",
                        (rid, p["id"], d, s, e, status, datetime.combine(d, time(8))))

        # A few sign-ins, two failed passwords and a report download, so the Activity log looks lived in.
        for days_ago in range(0, 7):
            for p in random.sample(everyone + all_staff, 6):
                demo.note(NOW - timedelta(days=days_ago, minutes=random.randint(5, 600)), p["id"], "signin.ok",
                          f"Signed in as {p['role']}")
        demo.note(NOW - timedelta(hours=3), None, "signin.failed", "Wrong email or password for ben…@demo.campus-booking.test")
        demo.note(NOW - timedelta(hours=3, minutes=-1), None, "signin.failed",
                  "Wrong email or password for ben…@demo.campus-booking.test")
        demo.note(NOW - timedelta(days=2), demo.admins[0][0], "report.exported", "Last 30 days: bookings CSV")

        cur.executemany("""INSERT INTO activity_log (at, actor_id, action, details, booking_id, resource_id)
                           VALUES (%s, %s, %s, %s, %s, %s)""", sorted(demo.log, key=lambda r: r[0]))
        print(f"people: {len(students)} students and {len(staff)} staff added")
        print("bookings:", dict(sorted(demo.counts.items())), "| activity entries:", len(demo.log))
    con.close()


if __name__ == "__main__":
    main()
