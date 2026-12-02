# db/rooms.py
# ------------------------------------------------------------
# The campus room list used by db/seed.py.
#
# Building names and room-code style follow the University of Warwick's
# main campus (Oculus OC, Ramphal R, Faculty of Arts FAB, Science
# Concourse L and MS, Social Sciences S, Humanities H, WBS, IMC...).
# Capacities and equipment are realistic but ILLUSTRATIVE: this is a
# prototype, not the university's official room database.
#
# Each room: (name, type, owning department, building, room code,
# capacity, short description, features (comma-separated)).
# The floor is worked out from the room code (OC1.05 -> First floor).
# ------------------------------------------------------------
import re

LIB = "Library and Learning Resources"
CENTRAL = "Central Teaching Spaces"

LECTURE = "Projector, Lecture capture, Microphone, Hearing loop, Step-free access"
SEMINAR = "Projector, Whiteboard, Movable furniture"
SEMINAR_ACCESS = SEMINAR + ", Step-free access"
STUDY = "Whiteboard, Power sockets, Wi-Fi"
GROUP = "Large screen, Whiteboard, Power sockets, Wi-Fi"


def _lecture(name, building, code, cap, dept=CENTRAL, notes="Tiered lecture theatre"):
    return (name, "Lecture Hall", dept, building, code, cap, notes, LECTURE)


def _seminar(building, code, cap, dept=CENTRAL, access=True, extra=""):
    feats = SEMINAR_ACCESS if access else SEMINAR
    return (f"{building} {code}", "Classroom", dept, building, code, cap,
            "Seminar room" + (f", {extra}" if extra else ""), feats)


CAMPUS_ROOMS = [
    # ---- Oculus: the central teaching hub ----
    _lecture("Oculus OC0.03", "Oculus", "OC0.03", 250),
    _lecture("Oculus OC0.05", "Oculus", "OC0.05", 160),
    _lecture("Oculus OC1.05", "Oculus", "OC1.05", 120, notes="Flat-floor lecture room"),
    *[_seminar("Oculus", c, cap) for c, cap in
      [("OC0.01", 40), ("OC0.02", 40), ("OC0.04", 60), ("OC1.01", 30), ("OC1.02", 30), ("OC1.03", 45),
       ("OC1.04", 45), ("OC1.06", 25), ("OC1.07", 25), ("OC1.08", 35), ("OC1.09", 35)]],

    # ---- Ramphal building ----
    _lecture("Ramphal R0.21", "Ramphal", "R0.21", 200),
    _lecture("Ramphal R0.03", "Ramphal", "R0.03", 130),
    *[_seminar("Ramphal", c, cap) for c, cap in
      [("R0.12", 40), ("R0.14", 40), ("R1.03", 30), ("R1.04", 30), ("R1.13", 25), ("R1.15", 25)]],

    # ---- Faculty of Arts ----
    _lecture("Faculty of Arts FAB0.08", "Faculty of Arts", "FAB0.08", 350),
    _lecture("Faculty of Arts FAB0.07", "Faculty of Arts", "FAB0.07", 150),
    *[_seminar("Faculty of Arts", c, cap) for c, cap in
      [("FAB2.03", 30), ("FAB2.04", 30), ("FAB3.25", 40), ("FAB4.02", 20), ("FAB5.03", 20)]],

    # ---- Science Concourse and Mathematical Sciences ----
    _lecture("Science Concourse L3", "Science Concourse", "L3", 250),
    _lecture("Science Concourse L4", "Science Concourse", "L4", 400),
    _lecture("Science Concourse L5", "Science Concourse", "L5", 150),
    _lecture("Mathematical Sciences MS.01", "Mathematical Sciences", "MS.01", 300),
    *[_seminar("Mathematical Sciences", c, cap) for c, cap in
      [("MS.02", 120), ("MS.03", 60), ("MS.04", 60), ("MS.05", 50)]],

    # ---- Social Sciences ----
    _lecture("Social Sciences S0.21", "Social Sciences", "S0.21", 180),
    *[_seminar("Social Sciences", c, cap, access=c.startswith("S0")) for c, cap in
      [("S0.11", 35), ("S0.13", 35), ("S0.17", 30), ("S0.18", 30), ("S0.20", 40), ("S1.66", 20), ("S2.79", 20)]],

    # ---- Humanities ----
    _lecture("Humanities H0.51", "Humanities", "H0.51", 140),
    *[_seminar("Humanities", c, cap, access=c.startswith("H0")) for c, cap in
      [("H0.52", 30), ("H0.56", 25), ("H0.58", 25), ("H0.60", 40), ("H1.48", 20)]],

    # ---- Warwick Business School ----
    _lecture("WBS 0.002", "Business School", "WBS0.002", 220, dept="Business School"),
    _lecture("WBS 0.010", "Business School", "WBS0.010", 140, dept="Business School"),
    *[_seminar("Business School", c, cap, dept="Business School", extra="boardroom layout" if cap <= 20 else "")
      for c, cap in [("WBS0.004", 60), ("WBS0.005", 60), ("WBS0.006", 45), ("WBS0.007", 45),
                     ("WBS1.005", 20), ("WBS1.006", 20), ("WBS2.002", 35)]],
    ("WBS Behavioural Lab", "Computer Lab", "Business School", "Business School", "WBS2.010", 24,
     "Experiment lab with booths", "PCs x24, Privacy booths, Projector"),

    # ---- WMG: International Manufacturing Centre and IDL ----
    ("IMC 105", "Computer Lab", "WMG", "International Manufacturing Centre", "IMC1.05", 40,
     "Applied AI teaching lab", "PCs x40, GPU workstations, Projector"),   # the stakeholder's 40-seat example
    ("IMC 106", "Computer Lab", "WMG", "International Manufacturing Centre", "IMC1.06", 30,
     "Data science lab", "PCs x30, Projector, Whiteboard"),
    _lecture("IMC Lecture Theatre", "International Manufacturing Centre", "IMC0.01", 120, dept="WMG"),
    *[_seminar("International Manufacturing Centre", c, cap, dept="WMG") for c, cap in
      [("IMC0.02", 40), ("IMC1.01", 30), ("IMC1.02", 30), ("IMC2.01", 20)]],
    ("IDL Digital Lab", "Computer Lab", "WMG", "International Digital Laboratory", "IDL0.05", 32,
     "Digital and cyber security lab", "PCs x32, Projector, Hearing loop, Step-free access"),

    # ---- Engineering and Computer Science ----
    _lecture("Engineering F1.07", "Engineering", "F1.07", 160, dept="Engineering"),
    *[_seminar("Engineering", c, cap, dept="Engineering") for c, cap in
      [("F1.10", 40), ("F2.11", 30), ("A0.05", 50), ("D2.02", 25)]],
    _lecture("Computer Science CS1.04", "Computer Science", "CS1.04", 100, dept="Computer Science"),
    ("Computer Science Lab CS0.06", "Computer Lab", "Computer Science", "Computer Science", "CS0.06", 60,
     "Linux and Windows lab", "PCs x60, Dual screens, Projector"),
    ("Computer Science Lab CS0.07", "Computer Lab", "Computer Science", "Computer Science", "CS0.07", 45,
     "Linux lab", "PCs x45, Dual screens"),

    # ---- Library: study, group and teaching spaces ----
    *[(f"Library Group Room 2.{n:02d}", "Group-Work Space", LIB, "Library", f"LIB2.{n:02d}", cap,
       "Bookable group study room", GROUP) for n, cap in [(1, 6), (2, 6), (3, 8), (4, 8), (5, 10), (6, 4)]],
    *[(f"Library Study Room 3.{n:02d}", "Study Room", LIB, "Library", f"LIB3.{n:02d}", cap,
       "Quiet study room", STUDY) for n, cap in [(1, 4), (2, 4), (3, 6), (4, 2), (5, 2)]],
    ("Teaching Grid", "Classroom", LIB, "Library", "LIB1.10", 40,
     "Flexible experimental teaching space", "Movable furniture, Large screens, Writable walls, Step-free access"),
    ("Research Exchange Room", "Group-Work Space", LIB, "Library", "LIB4.01", 12,
     "For postgraduate research groups", "Large screen, Video-call kit, Whiteboard"),

    # ---- Learning Grids (24-hour group study, open to all) ----
    *[(f"Learning Grid Pod {n}", "Group-Work Space", LIB, "University House", f"UH-LG{n}", 6,
       "24-hour group study pod", GROUP + ", Step-free access") for n in range(1, 7)],
    *[(f"Oculus Study Pod {n}", "Study Room", CENTRAL, "Oculus", f"OC-P{n}", 4,
       "Small study pod", STUDY) for n in range(1, 5)],

    # ---- Equipment to borrow (the stakeholder listed laptops) ----
    *[(f"Laptop {n}", "Specialist Equipment", LIB, "Library", f"LIB-LAP{n:02d}", 1,
       "Windows laptop with charger, borrowed from the Library help desk", "Windows 11, Office, Charger")
      for n in range(1, 9)],
    *[(f"Microphone Kit {n}", "Specialist Equipment", "Media and Communication", "Media Centre", f"MC-MIC{n}", 1,
       "Wireless microphone kit", "Two lapel mics, Receiver, Batteries") for n in range(1, 3)],
]

# Floors and features for the rooms seed.py created first, by name.
EXISTING_DETAILS = {
    "Study Room A": STUDY, "Study Room B": STUDY, "Study Room C": STUDY + ", Whiteboard wall",
    "Study Room D": STUDY, "Study Room E": STUDY, "Silent Pod 1": "Desk, Power sockets",
    "Silent Pod 2": "Desk, Power sockets", "Silent Pod 3": "Desk, Power sockets",
    "Silent Pod 4": "Desk, Power sockets, Step-free access",
    "Group Room 1": GROUP, "Group Room 2": GROUP, "Group Room 3": GROUP + ", Video-call kit",
    "Group Room 4": GROUP, "Collaboration Hub 1": GROUP + ", Movable furniture",
    "Collaboration Hub 2": GROUP + ", Movable furniture",
    "AI Lab 1": "PCs x30, GPU workstations, Projector", "AI Lab 2": "PCs x30, GPU workstations, Projector",
    "AI Lab 3": "PCs x20, GPU workstations", "Robotics Lab 1": "Project workbenches, Soldering stations, 3D printer",
    "Robotics Lab 2": "Project workbenches, Oscilloscopes", "Computer Lab 1": "PCs x40, Printer, Step-free access",
    "Computer Lab 2": "PCs x40, Printer",
    "Lecture Theatre 1": LECTURE, "Lecture Theatre 2": LECTURE, "Lecture Theatre 3": LECTURE,
    "Classroom C1": SEMINAR_ACCESS, "Classroom C2": SEMINAR, "Classroom B1": SEMINAR_ACCESS,
    "Classroom M1": SEMINAR + ", Editing displays", "Seminar Room L1": SEMINAR_ACCESS,
}

_FLOORS = {"0": "Ground floor", "1": "First floor", "2": "Second floor", "3": "Third floor",
           "4": "Fourth floor", "5": "Fifth floor"}


def floor_of(room_code):
    """'OC1.05' -> 'First floor', 'LIB3.02' -> 'Third floor', 'L3' -> ''."""
    m = re.search(r"[A-Z](\d)\.", room_code or "")
    return _FLOORS.get(m.group(1), "") if m else ""
