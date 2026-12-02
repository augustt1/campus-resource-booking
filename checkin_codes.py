# checkin_codes.py
# ------------------------------------------------------------
# Rotating 4-digit check-in codes, one per resource.
#
# A screen by each room (the "room display" page) shows that room's code,
# which changes every 20 seconds. To check in, a person types the code
# they can see. Because the code is only visible in the room, a correct
# code is evidence they are actually there, not checking in from home.
#
# How it works (the same idea as an authenticator app, TOTP):
#   code = HMAC-SHA256(secret, "<resource id>:<20-second window number>")
#          reduced to 4 digits.
# The server never stores codes: it can always work out the code for any
# room and moment from the secret. Without the secret, the next code
# cannot be predicted from the ones seen before.
#
# Pure functions: no database, no web framework, so they are unit tested
# directly (see tests/test_validation.py).
# ------------------------------------------------------------
import hashlib
import hmac
import time

PERIOD = 20     # seconds each code is shown for
DIGITS = 4
GRACE = 1       # also accept the code from the window just before, for slow typists


def _window(at=None):
    return int((time.time() if at is None else at) // PERIOD)


def _code(secret, resource_id, window):
    mac = hmac.new(secret.encode(), f"{resource_id}:{window}".encode(), hashlib.sha256).digest()
    return f"{int.from_bytes(mac[:4], 'big') % 10 ** DIGITS:0{DIGITS}d}"


def room_code(secret, resource_id, at=None):
    """The code showing on this resource's screen at time `at` (now by default)."""
    return _code(secret, resource_id, _window(at))


def seconds_left(at=None):
    """How many seconds until the current code changes."""
    now = time.time() if at is None else at
    return PERIOD - int(now % PERIOD)


def code_ok(secret, resource_id, entered, at=None):
    """True if `entered` is this resource's current code, or the one just
    before it (so a code that changes while someone is typing still works)."""
    entered = (entered or "").strip()
    if len(entered) != DIGITS or not entered.isdigit():
        return False
    now = _window(at)
    return any(hmac.compare_digest(entered, _code(secret, resource_id, w))
               for w in range(now - GRACE, now + 1))
