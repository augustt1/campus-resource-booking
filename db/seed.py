# db/seed.py
# ------------------------------------------------------------
# Fills an empty database with demo data so the app has something
# to show: three sign-in accounts (student, staff, admin), a campus worth of resources and sample bookings.
#
#   python db/seed.py
#
# Safe to run more than once: anything that already exists is left
# alone. Run db/schema.sql first.
#
# The demo accounts' password is read from DEMO_PASSWORD in .env,
# so it is never written in the code or committed to git.
# ------------------------------------------------------------
import os
import sys
from datetime import date, timedelta

import psycopg2
from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rooms import CAMPUS_ROOMS, EXISTING_DETAILS, floor_of  # noqa: E402  (the campus room list)

load_dotenv()

# (email, first name, last name, role, university ID, department, course)
DEMO_USERS = [
    ("student@example.com", "Alex", "Chen", "student", "U2100001",
     "Computer Science", "MSc Applied Artificial Intelligence"),
    ("staff@example.com", "Sam", "Okafor", "staff", "S1000001",
     "Library and Learning Resources", None),
    ("admin@example.com", "Jordan", "Patel", "admin", "A1000001",
     "Library and Learning Resources", None),
]

# (name, type, owning department, building, room code, capacity, notes)
# Several of each kind, so two people who want the same sort of room at
# the same time can both be accommodated.
_LIB = "Library and Learning Resources"
RESOURCES = [
    ("Study Room A", "Study Room", _LIB, "Library", "LIB-101", 8, "Quiet study room"),
    ("Study Room B", "Study Room", _LIB, "Library", "LIB-103", 8, "Quiet study room"),
    ("Study Room C", "Study Room", _LIB, "Library", "LIB-104", 6, "Quiet study room with whiteboard"),
    ("Study Room D", "Study Room", _LIB, "Library", "LIB-105", 4, "Small quiet study room"),
    ("Study Room E", "Study Room", "Business School", "Business School", "BUS-110", 10, "Bookable seminar-style room"),
    ("Silent Pod 1", "Study Room", _LIB, "Library", "LIB-G04", 1, "Single-occupant pod"),
    ("Silent Pod 2", "Study Room", _LIB, "Library", "LIB-G05", 1, "Single-occupant pod"),
    ("Silent Pod 3", "Study Room", _LIB, "Library", "LIB-G06", 1, "Single-occupant pod"),
    ("Silent Pod 4", "Study Room", _LIB, "Library", "LIB-G07", 1, "Single-occupant pod, step-free access"),

    ("Group Room 1", "Group-Work Space", _LIB, "Library", "LIB-102", 6, "Whiteboard and screen"),
    ("Group Room 2", "Group-Work Space", _LIB, "Library", "LIB-106", 6, "Whiteboard and screen"),
    ("Group Room 3", "Group-Work Space", _LIB, "Library", "LIB-107", 8, "Whiteboard and video-call screen"),
    ("Group Room 4", "Group-Work Space", "Engineering", "Engineering", "ENG-110", 8, "Whiteboard walls"),
    ("Collaboration Hub 1", "Group-Work Space", "Business School", "Business School", "BUS-015", 12, "Movable tables"),
    ("Collaboration Hub 2", "Group-Work Space", "Business School", "Business School", "BUS-016", 12, "Movable tables"),

    ("AI Lab 1", "Computer Lab", "Computer Science", "Engineering", "ENG-204", 30, "GPU workstations"),
    ("AI Lab 2", "Computer Lab", "Computer Science", "Engineering", "ENG-205", 30, "GPU workstations"),
    ("AI Lab 3", "Computer Lab", "Computer Science", "Engineering", "ENG-206", 20, "GPU workstations"),
    ("Robotics Lab 1", "Computer Lab", "Engineering", "Engineering", "ENG-118", 24, "Project workbenches"),
    ("Robotics Lab 2", "Computer Lab", "Engineering", "Engineering", "ENG-119", 16, "Project workbenches"),
    ("Computer Lab 1", "Computer Lab", _LIB, "Library", "LIB-301", 40, "General-purpose PCs"),
    ("Computer Lab 2", "Computer Lab", _LIB, "Library", "LIB-302", 40, "General-purpose PCs"),

    ("Camera Kit 1", "Specialist Equipment", "Media and Communication", "Media Centre", "MC-KIT1", 1, "DSLR and tripod"),
    ("Camera Kit 2", "Specialist Equipment", "Media and Communication", "Media Centre", "MC-KIT2", 1, "DSLR and tripod"),
    ("Camera Kit 3", "Specialist Equipment", "Media and Communication", "Media Centre", "MC-KIT3", 1, "Mirrorless camera and gimbal"),
    ("Projector Set 1", "Specialist Equipment", "Media and Communication", "Media Centre", "MC-PRJ2", 1, "Portable, HDMI and USB-C"),
    ("Projector Set 2", "Specialist Equipment", "Media and Communication", "Media Centre", "MC-PRJ3", 1, "Portable, HDMI and USB-C"),
    ("Podcast Kit 1", "Specialist Equipment", "Media and Communication", "Media Centre", "MC-POD1", 1, "Two microphones and recorder"),
    ("VR Headset 1", "Specialist Equipment", "Computer Science", "Engineering", "ENG-VR1", 1, "Standalone headset and controllers"),
    ("VR Headset 2", "Specialist Equipment", "Computer Science", "Engineering", "ENG-VR2", 1, "Standalone headset and controllers"),

    ("Academic Writing Clinic", "Academic Support Session", _LIB, "Library", "LIB-210", 1, "One-to-one writing support"),
    ("Academic Writing Clinic 2", "Academic Support Session", _LIB, "Library", "LIB-211", 1, "One-to-one writing support"),
    ("Maths and Stats Drop-in", "Academic Support Session", _LIB, "Library", "LIB-212", 4, "Small-group support"),
    ("Programming Help Desk", "Academic Support Session", "Computer Science", "Engineering", "ENG-012", 2, "Help with Python and coursework code"),
    # Teaching spaces: staff only, for lectures and classes.
    ("Lecture Theatre 1", "Lecture Hall", "Engineering", "Engineering", "ENG-LT1", 250, "Tiered seating, lecture capture"),
    ("Lecture Theatre 2", "Lecture Hall", "Business School", "Business School", "BUS-LT2", 180, "Tiered seating, two projectors"),
    ("Lecture Theatre 3", "Lecture Hall", _LIB, "Library", "LIB-LT3", 120, "Flat floor, step-free access"),
    ("Classroom C1", "Classroom", "Computer Science", "Engineering", "ENG-C101", 40, "Movable desks, screen"),
    ("Classroom C2", "Classroom", "Engineering", "Engineering", "ENG-C102", 35, "Whiteboards on three walls"),
    ("Classroom B1", "Classroom", "Business School", "Business School", "BUS-B201", 45, "Boardroom layout"),
    ("Classroom M1", "Classroom", "Media and Communication", "Media Centre", "MC-C1", 30, "Editing suite displays"),
    ("Seminar Room L1", "Classroom", _LIB, "Library", "LIB-220", 25, "Seminar table, step-free access"),
    ("Research Skills Consultation", "Academic Support Session", _LIB, "Library", "LIB-214", 1, "One-to-one with a librarian"),
]

# Earlier versions of the demo data had a single lab, hub and projector.
# These are renamed so the numbering is consistent with the ones added later.
RENAMED = {
    "AI Lab": "AI Lab 1",
    "Robotics Lab": "Robotics Lab 1",
    "Collaboration Hub": "Collaboration Hub 1",
    "Projector Set": "Projector Set 1",
}

# (resource, who, days from today, start, end, purpose, status)
# Negative days are in the past. Upcoming bookings are all "confirmed"
# and do not overlap each other.
BOOKINGS = [
    ("Study Room A", "student", 1, "09:00", "11:00", "Group study", "confirmed"),
    ("AI Lab 1", "student", 2, "13:00", "16:00", "Model training", "confirmed"),
    ("Academic Writing Clinic", "student", 5, "10:00", "11:00", "Dissertation draft review", "confirmed"),
    ("Group Room 1", "staff", 3, "14:00", "15:30", "Induction planning", "confirmed"),
    ("Projector Set 1", "staff", 6, "09:30", "12:00", "Open day set-up", "confirmed"),
    ("Group Room 1", "student", -2, "09:00", "10:00", "Revision", "completed"),
    ("AI Lab 1", "student", -3, "11:00", "13:00", "Coursework", "completed"),
    ("Robotics Lab 1", "student", -5, "11:00", "13:00", "Project demo", "completed"),
    ("Study Room A", "student", -7, "15:00", "16:00", "Quiet study", "completed"),
    ("Maths and Stats Drop-in", "student", -8, "14:00", "15:00", "Statistics help", "completed"),
    ("Collaboration Hub 1", "staff", -9, "18:00", "20:00", "Team workshop", "no_show"),
    ("AI Lab 1", "student", -12, "09:00", "12:00", "Workshop", "completed"),
    ("Camera Kit 1", "student", -14, "14:00", "17:00", "Filming", "completed"),
    ("Study Room A", "staff", -15, "13:00", "15:00", "Seminar prep", "cancelled"),
    ("Group Room 1", "student", -17, "10:00", "12:00", "Group project", "completed"),
    ("Robotics Lab 1", "staff", -20, "09:00", "11:00", "Lab session", "completed"),
    ("Silent Pod 1", "student", -24, "10:00", "11:00", "Focus work", "completed"),
    ("AI Lab 1", "staff", -27, "13:00", "17:00", "Staff training", "completed"),
    ("Academic Writing Clinic", "student", -30, "11:00", "12:00", "Essay feedback", "completed"),
    ("Study Room A", "student", -33, "09:00", "11:00", "Exam revision", "completed"),
    ("Group Room 1", "student", -36, "15:00", "17:00", "Presentation practice", "cancelled"),
    ("AI Lab 1", "student", -41, "10:00", "12:00", "Coursework", "completed"),
    ("Collaboration Hub 1", "student", -44, "13:00", "15:00", "Society meeting", "completed"),
    ("Study Room A", "staff", -48, "09:00", "10:00", "Planning", "completed"),
]


def ensure_user(cur, password, email, first, last, role, university_id, department, course):
    """Create the Supabase Auth account and its profile if they are missing."""
    cur.execute("SELECT id FROM auth.users WHERE email = %s", (email,))
    row = cur.fetchone()
    if row:
        user_id = row[0]
    else:
        # The password is stored only as a bcrypt hash, made by the database itself.
        cur.execute(
            """INSERT INTO auth.users (
                   instance_id, id, aud, role, email, encrypted_password, email_confirmed_at,
                   raw_app_meta_data, raw_user_meta_data, created_at, updated_at,
                   confirmation_token, recovery_token, email_change, email_change_token_new)
               VALUES (
                   '00000000-0000-0000-0000-000000000000', gen_random_uuid(), 'authenticated',
                   'authenticated', %s, extensions.crypt(%s, extensions.gen_salt('bf')), now(),
                   '{"provider":"email","providers":["email"]}', '{}', now(), now(),
                   '', '', '', '')
               RETURNING id""",
            (email, password),
        )
        user_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO auth.identities (
                   user_id, provider_id, provider, identity_data, last_sign_in_at, created_at, updated_at)
               VALUES (%s, %s, 'email',
                       jsonb_build_object('sub', %s::text, 'email', %s::text,
                                          'email_verified', true, 'phone_verified', false),
                       now(), now(), now())""",
            (user_id, user_id, user_id, email),
        )
        print(f"  created account {email}")

    cur.execute(
        """INSERT INTO profiles (user_id, university_id, first_name, last_name, role, department_id, course)
           VALUES (%s, %s, %s, %s, %s, (SELECT department_id FROM departments WHERE name = %s), %s)
           ON CONFLICT (user_id) DO NOTHING""",
        (user_id, university_id, first, last, role, department, course),
    )
    return user_id


def main():
    url = os.environ.get("DATABASE_URL")
    password = os.environ.get("DEMO_PASSWORD")
    if not url or not password:
        sys.exit("Set DATABASE_URL and DEMO_PASSWORD in .env first.")

    con = psycopg2.connect(url, connect_timeout=15)
    try:
        with con, con.cursor() as cur:
            print("Accounts")
            ids = {}
            for email, first, last, role, uni_id, dept, course in DEMO_USERS:
                ids[role] = ensure_user(cur, password, email, first, last, role, uni_id, dept, course)

            for old, new in RENAMED.items():
                cur.execute(
                    """UPDATE resources SET resource_name = %s
                       WHERE resource_name = %s
                         AND NOT EXISTS (SELECT 1 FROM resources WHERE resource_name = %s)""",
                    (new, old, new),
                )
            added = 0
            rooms = [r + (EXISTING_DETAILS.get(r[0], ""),) for r in RESOURCES] + list(CAMPUS_ROOMS)
            for name, rtype, dept, building, room, capacity, notes, features in rooms:
                # Only add what is missing, so this is safe on a database that
                # already has resources (including ones staff have edited).
                cur.execute(
                    """INSERT INTO resources (resource_name, type_id, department_id, building,
                                              room_code, capacity, notes, floor, features)
                       SELECT %s, (SELECT type_id FROM resource_types WHERE name = %s),
                              (SELECT department_id FROM departments WHERE name = %s), %s, %s, %s, %s, %s, %s
                       WHERE NOT EXISTS (SELECT 1 FROM resources WHERE resource_name = %s)""",
                    (name, rtype, dept, building, room, capacity, notes, floor_of(room), features, name),
                )
                added += cur.rowcount
                # Fill in floor and features for rooms created before they existed.
                cur.execute(
                    """UPDATE resources SET floor = %s, features = %s
                       WHERE resource_name = %s AND floor = '' AND features = ''""",
                    (floor_of(room), features, name),
                )
            print(f"Resources: added {added}, {len(rooms) - added} already present")

            cur.execute("SELECT COUNT(*) FROM bookings")
            if cur.fetchone()[0] == 0:
                today = date.today()
                for resource, who, offset, start, end, purpose, status in BOOKINGS:
                    cur.execute(
                        """INSERT INTO bookings (resource_id, user_id, booking_date, start_time,
                                                 end_time, purpose, status_id)
                           VALUES ((SELECT resource_id FROM resources WHERE resource_name = %s), %s, %s, %s, %s, %s,
                                   (SELECT status_id FROM booking_statuses WHERE code = %s))""",
                        (resource, ids[who], today + timedelta(days=offset), start, end, purpose, status),
                    )
                print(f"Bookings: added {len(BOOKINGS)}")
            else:
                print("Bookings: already present, left alone")
    finally:
        con.close()
    print("Done.")


if __name__ == "__main__":
    main()
