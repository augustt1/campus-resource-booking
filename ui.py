# ui.py
# ------------------------------------------------------------
# Presentation layer: CSS and reusable FastHTML UI components.
# No database access, no routing logic.
# ------------------------------------------------------------
from fasthtml.common import *

# Admins search rooms to block them, not to book them: their menu says so.
ADMIN_LABELS = {"/book": "Find a room", "/bookings": "All bookings"}
IDLE_SECONDS = 300   # how long a page waits without use before going back to sign-in (main sets it)

# The menu bar. A tuple (path, label, who) is a link; (label, who, [links])
# is a drop-down. who: "all", "admin", "member" (everyone except admins,
# who block resources rather than book them) or "senior" (senior staff, who
# decide requests for their department's rooms).
NAV = [
    ("/", "Dashboard", "all"),
    ("/book", "Book a room", "all"),
    ("Bookings", "all", [
        ("/bookings", "My bookings", "all"),
        ("/waitlist", "Waitlist", "member"),
        ("/requests", "Requests", "senior"),
    ]),
    ("Manage", "admin", [
        ("/requests", "Requests", "admin"),
        ("/blocks/new", "Block a resource", "admin"),
        ("/blocks", "Blocked times", "admin"),
        ("/waitlist", "Waitlist", "admin"),
        ("/resources", "Rooms", "admin"),
        ("/activity", "Activity log", "admin"),
    ]),
    ("/reports", "Reports", "admin"),
]


# One outline icon per menu entry (24x24 strokes, drawn by _icon).
NAV_ICONS = {
    "/": '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/>'
         '<rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
    "Book": '<path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>',
    "Bookings": '<rect x="3" y="4" width="18" height="17" rx="3"/><path d="M16 2v4M8 2v4M3 10h18M8 15l2.5 2.5L16 13"/>',
    "Manage": '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    "/reports": '<path d="M3 21h18"/><rect x="5" y="12" width="3" height="6" rx="1"/><rect x="10.5" y="7" width="3" height="11" rx="1"/>'
                '<rect x="16" y="3" width="3" height="15" rx="1"/>',
    "/find": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "/book": '<path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>',
    "/availability": '<rect x="3" y="4" width="18" height="17" rx="3"/><path d="M16 2v4M8 2v4M3 10h18"/>'
                     '<path d="M8 14h.01M12 14h.01M16 14h.01M8 17.5h.01M12 17.5h.01"/>',
    "/resources": '<path d="M3 21V8l9-5 9 5v13"/><path d="M9 21v-6h6v6"/><path d="M3 21h18"/>',
    "/bookings": '<path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
    "/bookings/new": '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
    "/blocks/new": '<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>',
    "/requests": '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5h13l3.5 7v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-6z"/>',
    "/blocks": '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    "/activity": '<path d="M22 12h-4l-3 8L9 4l-3 8H2"/>',
    "/waitlist": '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2.5M9 2h6"/>',
}


# main.py sets this: user -> {path: number} for little counts on menu items.
NAV_BADGES = lambda user: {}
# Counts that are information rather than a job (shown grey, not added to the menu's red total).
NAV_INFO = lambda user: {}
# main.py sets this too: (user, active page) -> things to show above every page (live waitlist offers).
PAGE_TOP = lambda user, active: []


def _may_see(who, user):
    role = user["role"]
    return (who == "all" or (who == "admin" and role == "admin") or (who == "member" and role != "admin")
            or (who == "senior" and role == "staff" and bool(user.get("senior"))))


def NavBar(user, active):
    """The menu: plain links, and drop-downs that open on click (and on
    hover with a mouse). The drop-down holding the current page is marked."""
    role = user["role"] if user else None
    if not user:
        return Nav()
    items = []
    badges = NAV_BADGES(user)
    info = NAV_INFO(user)

    def count(path):
        if badges.get(path):
            return Span(str(badges[path]), cls="nav-count", aria_label=f"{badges[path]} waiting")
        if info.get(path):
            return Span(str(info[path]), cls="nav-count info", aria_label=f"{info[path]} coming up")
        return None
    for entry in NAV:
        if isinstance(entry[2], list):
            label, who, links = entry
            links = [l for l in links if _may_see(l[2], user)]
            if not _may_see(who, user) or not links:
                continue
            if len(links) == 1:
                # A drop-down with one item is just a link (admins: Bookings -> All bookings).
                path = links[0][0]
                items.append(A(_icon(NAV_ICONS[label], 17), label, count(path), href=path,
                               cls="nav-link active" if active == path else "nav-link"))
                continue
            here = any(active == path for path, _, _ in links)
            total = sum(badges.get(path, 0) for path, _, _ in links)
            items.append(Details(
                Summary(_icon(NAV_ICONS[label], 17), label,
                        Span(str(total), cls="nav-count") if total else None, _icon(ICON_CHEVRON, 14),
                        cls="nav-link active" if here else "nav-link"),
                Div(*[A(_icon(NAV_ICONS[path], 17), ADMIN_LABELS.get(path, text) if role == "admin" else text,
                        count(path), href=path, cls="nav-item", aria_current="page" if active == path else None)
                      for path, text, _ in links], cls="nav-menu"),
                cls="nav-group"))
        else:
            path, label, who = entry
            if _may_see(who, user):
                label = ADMIN_LABELS.get(path, label) if role == "admin" else label
                items.append(A(_icon(NAV_ICONS[path], 17), label, href=path,
                               cls="nav-link active" if active == path else "nav-link"))
    return Nav(*items, id="main-nav")

CSS = """
:root{--primary:#c41e2e;--dark:#1b1b1f;--muted:#6b6b76;--border:#e4e4ea;
--bg:#f7f7f9;--ok:#1f9d55;--warn:#d98500;--risk:#c41e2e;}
*{box-sizing:border-box;}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
color:var(--dark);background:var(--bg);line-height:1.55;}
a{color:inherit;text-decoration:none;}
.section-wrap{max-width:1140px;margin:0 auto;padding:0 20px;}
.section-padding{padding:32px 0 56px;}
.site-header{background:#fff;border-bottom:1px solid var(--border);position:sticky;top:0;z-index:20;}
.header-inner{max-width:1140px;margin:0 auto;padding:12px 20px;display:flex;
align-items:center;gap:24px;flex-wrap:wrap;}
.brand{font-weight:800;font-size:18px;letter-spacing:-.3px;}
nav{display:flex;gap:6px;flex-wrap:wrap;}
.nav-link{padding:7px 13px;border-radius:999px;font-size:14px;color:var(--muted);}
.nav-link:hover{background:var(--bg);color:var(--dark);}
.nav-link.active{background:var(--primary);color:#fff;font-weight:600;}
.nav-link{display:inline-flex;align-items:center;gap:7px;}
.nav-link svg{flex:none;opacity:.85;}
.nav-link.active svg{opacity:1;}
.nav-item{display:flex!important;align-items:center;gap:10px;}
.nav-item svg{flex:none;color:var(--muted);}
.nav-item[aria-current=page] svg{color:currentColor;}
.nav-group{position:relative;}
.nav-group>summary{list-style:none;display:flex;align-items:center;gap:4px;cursor:pointer;user-select:none;}
.nav-group>summary::-webkit-details-marker{display:none;}
.nav-group>summary svg:last-child{transition:transform .15s ease;}
.nav-group[open]>summary svg:last-child{transform:rotate(180deg);}
.nav-menu{position:absolute;left:0;top:calc(100% + 8px);z-index:45;min-width:210px;padding:6px;background:#fff;
border:1px solid var(--border);border-radius:14px;box-shadow:0 18px 44px rgba(27,27,31,.16),0 2px 6px rgba(27,27,31,.06);
animation:dp-in .14s cubic-bezier(.2,.8,.2,1);}
.nav-item{display:block;padding:9px 12px;border-radius:9px;font-size:14px;color:var(--dark);}
.nav-item:hover,.nav-item:focus-visible{background:var(--bg);outline:none;}
.nav-item[aria-current=page]{font-weight:700;color:var(--primary);}
.page-header{background:#fff;border-bottom:1px solid var(--border);padding:28px 0;}
.page-header h1{margin:0 0 4px;font-size:30px;letter-spacing:-.6px;}
.muted{color:var(--muted);margin:0;}
.site-footer{border-top:1px solid var(--border);background:#fff;padding:20px 0;
color:var(--muted);font-size:13px;}
.card{background:#fff;border:1px solid var(--border);border-radius:12px;margin-bottom:22px;overflow:hidden;}
.card-head{padding:16px 20px;border-bottom:1px solid var(--border);display:flex;
justify-content:space-between;align-items:baseline;gap:12px;flex-wrap:wrap;}
.card-head h3{margin:0;font-size:17px;}
.card-hint{color:var(--muted);font-size:13px;}
.card-body{padding:20px;}
.card-body.flush{padding:0;}
.stats-row{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;}
.stat{display:block;background:#fff;border:1px solid var(--border);border-radius:12px;padding:16px 18px;
transition:border-color .15s ease,box-shadow .15s ease;}
a.stat:hover{border-color:#c9c9d3;box-shadow:0 2px 10px rgba(27,27,31,.06);}
a.stat:focus-visible{outline:none;border-color:var(--primary);box-shadow:0 0 0 4px rgba(196,30,46,.14);}
.stat .label{margin:0;font-size:13px;font-weight:600;color:var(--muted);}
.stat .number{margin:6px 0 2px;font-size:30px;font-weight:800;letter-spacing:-1px;line-height:1.1;
font-variant-numeric:tabular-nums;}
.stat .number.words{font-size:18px;letter-spacing:-.2px;line-height:1.25;min-height:33px;
display:flex;align-items:center;}
.stat .number small{white-space:nowrap;font-size:15px;font-weight:600;letter-spacing:0;color:var(--muted);margin-left:4px;}
.stat .note{margin:0;font-size:12px;color:var(--muted);}
.stat .note.up{color:var(--ok);font-weight:600;} .stat .note.down{color:var(--risk);font-weight:600;}
.stat.warn{border-color:#f1dca3;background:#fffcf3;}
.stat.warn .number{color:#8a5a00;}
.two-col{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:22px;}
.two-col>.card{margin-bottom:22px;}
@media(max-width:900px){.stats-row{grid-template-columns:repeat(2,minmax(0,1fr));}.two-col{grid-template-columns:1fr;gap:0;}}
@media(max-width:480px){.stats-row{grid-template-columns:1fr;}}
table{width:100%;border-collapse:collapse;font-size:14px;}
th,td{padding:11px 16px;text-align:left;border-bottom:1px solid var(--border);vertical-align:middle;}
th{background:#fafafc;font-size:12px;text-transform:uppercase;letter-spacing:.5px;color:var(--muted);}
tr:last-child td{border-bottom:none;}
tr:hover{background:#fcfcfd;}
.table-wrap{overflow-x:auto;}
.cell-main{font-weight:600;} .cell-sub{color:var(--muted);font-size:12px;}
.badge{display:inline-block;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap;}
.badge.confirmed{background:#e7f5ec;color:var(--ok);}
.badge.completed{background:#eceef5;color:#4a4a5a;}
.badge.cancelled{background:#fdecee;color:var(--risk);}
.badge.no_show{background:#fff4e0;color:var(--warn);}
.badge.pending{background:#fff4e0;color:#8a5a00;}
.badge.declined{background:#fdecee;color:var(--risk);}
.badge.inactive{background:#eceef5;color:var(--muted);}.badge.blocked{background:#eceef5;color:#4a4a5a;}
.btn{display:inline-block;padding:9px 16px;border-radius:8px;border:1px solid transparent;
font-size:14px;font-weight:600;cursor:pointer;font-family:inherit;white-space:nowrap;}
.btn-primary{background:var(--primary);color:#fff;}
.btn-ghost{background:#fff;border-color:var(--border);color:var(--dark);}
.btn-danger{background:#fff;border-color:#f3c2c7;color:var(--risk);}
.btn-sm{padding:5px 11px;font-size:13px;}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:20px;}
.alert{padding:12px 16px;border-radius:10px;margin-bottom:18px;font-size:14px;border:1px solid transparent;}
.alert.info{background:#eef4ff;border-color:#cddcff;color:#23417d;}
.alert.ok{background:#e7f5ec;border-color:#bfe4cd;color:#15663a;}
.alert.error{background:#fdecee;border-color:#f3c2c7;color:#8e1522;}
.alert.warn{background:#fff6e0;border-color:#f1dca3;color:#7a5200;}
.empty{text-align:center;padding:42px 20px;color:var(--muted);}
.empty .icon{font-size:34px;display:block;margin-bottom:8px;}
.empty h4{margin:0 0 4px;color:var(--dark);}
.form-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px;}
.field{display:flex;flex-direction:column;gap:5px;}
.field.full{grid-column:1/-1;}
.field label{font-size:13px;font-weight:600;}
.field input,.field select,.field textarea{padding:11px 13px;border:1px solid var(--border);
border-radius:10px;font-size:15px;font-family:inherit;background:#fff;color:var(--dark);
height:46px;accent-color:var(--primary);
transition:border-color .15s ease,box-shadow .15s ease,background-color .15s ease;}
.field input:hover,.field select:hover,.field textarea:hover{border-color:#c9c9d3;}
.field input:focus,.field select:focus,.field textarea:focus{outline:none;border-color:var(--primary);
box-shadow:0 0 0 4px rgba(196,30,46,.14);}
.field textarea{height:auto;min-height:96px;}
.field select{appearance:none;-webkit-appearance:none;padding-right:38px;cursor:pointer;
background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%236b6b76' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
background-repeat:no-repeat;background-position:right 12px center;}
.field input[type=date],.field input[type=time]{font-variant-numeric:tabular-nums;font-weight:600;
letter-spacing:.2px;cursor:pointer;}
.field input[type=date]::-webkit-calendar-picker-indicator,
.field input[type=time]::-webkit-calendar-picker-indicator{cursor:pointer;padding:4px;
border-radius:6px;opacity:.6;transition:opacity .15s ease,background-color .15s ease;}
.field input[type=date]::-webkit-calendar-picker-indicator:hover,
.field input[type=time]::-webkit-calendar-picker-indicator:hover{opacity:1;background-color:rgba(196,30,46,.10);}
.field input[type=date]::-webkit-datetime-edit-fields-wrapper,
.field input[type=time]::-webkit-datetime-edit-fields-wrapper{padding:0;}
.field input::-webkit-datetime-edit-day-field:focus,.field input::-webkit-datetime-edit-month-field:focus,
.field input::-webkit-datetime-edit-year-field:focus,.field input::-webkit-datetime-edit-hour-field:focus,
.field input::-webkit-datetime-edit-minute-field:focus{background:var(--primary);color:#fff;border-radius:4px;}
.field .help{font-size:12px;color:var(--muted);}
.dp{position:relative;}
.dp-trigger{width:100%;height:46px;font-variant-numeric:tabular-nums;display:flex;align-items:center;justify-content:space-between;gap:10px;
padding:0 13px;border:1px solid var(--border);border-radius:10px;background:#fff;color:var(--dark);
font:600 15px/1 inherit;font-family:inherit;cursor:pointer;text-align:left;
transition:border-color .15s ease,box-shadow .15s ease;}
.dp-trigger:hover{border-color:#c9c9d3;}
.dp-trigger:focus-visible,.dp-trigger[aria-expanded=true]{outline:none;border-color:var(--primary);
box-shadow:0 0 0 4px rgba(196,30,46,.14);}
.dp-trigger svg{flex:none;color:var(--muted);}
.dp-pop{position:fixed;z-index:50;width:300px;padding:14px;background:#fff;border:1px solid var(--border);
border-radius:16px;box-shadow:0 18px 44px rgba(27,27,31,.16),0 2px 6px rgba(27,27,31,.06);
transform-origin:top left;animation:dp-in .14s cubic-bezier(.2,.8,.2,1);}
@keyframes dp-in{from{opacity:0;transform:translateY(-4px) scale(.98);}to{opacity:1;transform:none;}}
@media(prefers-reduced-motion:reduce){.dp-pop{animation:none;}}
.dp-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;}
.dp-pop-list{padding:6px;}
.dp-options{display:flex;flex-direction:column;gap:2px;max-height:460px;overflow-y:auto;}
.dp-option{display:block;width:100%;text-align:left;border:0;background:transparent;border-radius:10px;
padding:10px 12px;font:500 14px/1.2 inherit;font-family:inherit;color:var(--dark);cursor:pointer;}
.dp-option:hover,.dp-option:focus-visible{background:var(--bg);outline:none;}
.dp-option.sel{background:var(--dark);color:#fff;font-weight:700;}
.dp-option[hidden],.dp-group[hidden]{display:none;}
.dp-group+.dp-group,.dp-option+.dp-group{margin-top:6px;}
.dp-group-head{padding:8px 12px 4px;font-size:11px;font-weight:800;letter-spacing:.5px;text-transform:uppercase;color:var(--muted);}
.dp-find{width:100%;height:38px;margin:0 0 6px;padding:0 12px;border:1px solid var(--border);border-radius:10px;
font:inherit;font-size:14px;background:#fff;}
.dp-compact .dp-trigger{height:38px;font-weight:500;font-size:14px;}
[data-theme=bauhaus] .dp-compact .dp-trigger{border-radius:999px;}
.dp-title{font-weight:700;font-size:15px;letter-spacing:-.2px;padding-left:6px;}
.dp-nav{display:flex;gap:4px;}
.dp-nav button{width:32px;height:32px;display:grid;place-items:center;border:none;border-radius:8px;
background:transparent;color:var(--dark);cursor:pointer;transition:background-color .12s ease;}
.dp-nav button:hover{background:var(--bg);}
.dp-grid{display:grid;grid-template-columns:repeat(7,38px);justify-content:space-between;}
.dp-dow{height:28px;display:grid;place-items:center;font-size:11px;font-weight:600;
text-transform:uppercase;letter-spacing:.5px;color:var(--muted);}
.dp-day{width:38px;height:38px;display:grid;place-items:center;border:none;border-radius:999px;
background:transparent;color:var(--dark);font:500 14px/1 inherit;font-family:inherit;
font-variant-numeric:tabular-nums;cursor:pointer;transition:background-color .12s ease,color .12s ease;}
.dp-day:hover{background:var(--bg);}
.dp-day:focus-visible{outline:2px solid var(--primary);outline-offset:1px;}
.dp-day.out{color:#b9b9c4;}
.dp-day.today{box-shadow:inset 0 0 0 1.5px var(--primary);color:var(--primary);font-weight:700;}
.dp-day.sel,.dp-day.sel:hover{background:var(--primary);color:#fff;font-weight:700;box-shadow:none;}
.dp-day:disabled{color:#d3d3db;cursor:not-allowed;background:transparent;}
.dp-hint{font-size:12px;color:var(--muted);padding-right:6px;font-variant-numeric:tabular-nums;}
.dp-times{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;max-height:268px;overflow-y:auto;
padding:2px;margin:-2px;}
.dp-time{height:38px;border:1px solid var(--border);border-radius:10px;background:#fff;color:var(--dark);
font:600 13px/1 inherit;font-family:inherit;font-variant-numeric:tabular-nums;cursor:pointer;
transition:background-color .12s ease,border-color .12s ease,color .12s ease;}
.dp-time:hover{background:var(--bg);border-color:#c9c9d3;}
.dp-time:focus-visible{outline:2px solid var(--primary);outline-offset:1px;}
.dp-time.sel,.dp-time.sel:hover{background:var(--primary);border-color:var(--primary);color:#fff;}
.dp-time:disabled{color:#d3d3db;background:#fafafc;border-color:#efeff3;cursor:not-allowed;}
.dp-foot{display:flex;justify-content:flex-end;margin-top:10px;padding-top:10px;border-top:1px solid var(--border);}
.dp-foot button{border:none;background:transparent;color:var(--primary);font:600 13px/1 inherit;
font-family:inherit;padding:8px 10px;border-radius:8px;cursor:pointer;}
.dp-foot button:hover{background:rgba(196,30,46,.08);}
.rp{grid-column:1/-1;border:none;margin:0;padding:0;min-width:0;}
.rp-top{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:10px;}
.rp-title{font-size:13px;font-weight:600;}
.rp-summary{font-size:13px;color:var(--muted);font-variant-numeric:tabular-nums;}
.rp-chips{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:16px;}
.chip{padding:7px 13px;border:1px solid var(--border);border-radius:999px;background:#fff;color:var(--muted);
font:600 13px/1.2 inherit;font-family:inherit;cursor:pointer;
transition:background-color .12s ease,border-color .12s ease,color .12s ease;}
.chip:hover{border-color:#c9c9d3;color:var(--dark);}
.chip:focus-visible{outline:2px solid var(--primary);outline-offset:2px;}
.chip[aria-pressed=true],.chip[aria-current=true]{background:var(--primary);border-color:var(--primary);color:#fff;}
a.chip{display:inline-block;}
.chip-row{display:flex;flex-wrap:wrap;gap:6px 18px;align-items:center;margin-bottom:18px;}
.chip-group{display:flex;flex-wrap:wrap;gap:6px;}
.chip-group+.chip-group{padding-left:18px;border-left:1px solid var(--border);}
@media(max-width:600px){.chip-group+.chip-group{padding-left:0;border-left:none;}}
.chip-row .chip{padding:6px 12px;}
#busiest{transition:opacity .15s ease;} #busiest.loading{opacity:.55;}
.rp-group{margin-bottom:18px;} .rp-group:last-child{margin-bottom:0;}
.rp-group-head{display:flex;align-items:baseline;gap:8px;margin:0 0 8px;font-size:12px;font-weight:600;
text-transform:uppercase;letter-spacing:.5px;color:var(--muted);}
.rp-group-head .count{font-weight:500;text-transform:none;letter-spacing:0;font-variant-numeric:tabular-nums;}
.rp-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px;}
.rp-card{position:relative;display:flex;align-items:flex-start;gap:12px;padding:12px 14px;min-width:0;
border:1px solid var(--border);border-radius:12px;background:#fff;cursor:pointer;
transition:border-color .15s ease,box-shadow .15s ease,background-color .15s ease;}
.rp-card:hover{border-color:#c9c9d3;}
.rp-card input{position:absolute;width:1px;height:1px;margin:0;opacity:0;pointer-events:none;}
.rp-card:has(input:focus-visible){border-color:var(--primary);box-shadow:0 0 0 4px rgba(196,30,46,.14);}
.rp-card:has(input:checked){border-color:var(--primary);background:#fff8f8;box-shadow:inset 0 0 0 1px var(--primary);}
.rp-card:has(input:checked):has(input:focus-visible){box-shadow:inset 0 0 0 1px var(--primary),0 0 0 4px rgba(196,30,46,.14);}
.rp-icon{flex:none;width:36px;height:36px;display:grid;place-items:center;border-radius:10px;
background:var(--bg);font-size:18px;}
.rp-card:has(input:checked) .rp-icon{background:#fdecee;}
.rp-text{min-width:0;flex:1;}
.rp-name{font-weight:600;font-size:14px;line-height:1.3;}
.rp-meta{font-size:12px;color:var(--muted);line-height:1.45;}
.nowrap{white-space:nowrap;}
.rp-state{flex:none;font-size:11px;font-weight:600;padding:2px 8px;border-radius:999px;
background:#e7f5ec;color:var(--ok);white-space:nowrap;}
.rp-card.taken{background:#fafafc;cursor:not-allowed;}
.rp-card.taken:hover{border-color:var(--border);}
.rp-card.taken .rp-name,.rp-card.taken .rp-meta{color:#a2a2ad;}
.rp-card.taken .rp-icon{opacity:.5;}
.rp-card.taken .rp-state{background:#eceef5;color:var(--muted);}
.held{white-space:nowrap;}
.row-actions{display:flex;flex-wrap:wrap;align-items:center;gap:4px;}
.row-actions form{margin:0;}
.held+.held{margin-top:8px;}
.cell-sub{font-variant-numeric:tabular-nums;}
.overlap{grid-column:1/-1;margin:0;}
.overlap strong{display:block;margin-bottom:2px;}
.rp-none{padding:18px;border:1px dashed var(--border);border-radius:12px;color:var(--muted);font-size:14px;text-align:center;}
@media(prefers-reduced-motion:reduce){.rp-card,.chip{transition:none;}}
.listing-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px;}
.listing{background:#fff;border:1px solid var(--border);border-radius:12px;padding:18px;}
.listing .icon{font-size:24px;} .listing h4{margin:8px 0 2px;font-size:16px;}
.listing .meta{color:var(--muted);font-size:13px;}
.listing .body{font-size:14px;margin:10px 0;}
.listing .price{font-weight:800;color:var(--primary);}
.chart-empty{padding:40px 20px;text-align:center;color:var(--muted);font-size:14px;}
.cols{position:relative;display:flex;align-items:stretch;gap:var(--gap,10px);padding-left:30px;}
.cols-grid{position:absolute;left:30px;right:0;top:20px;height:170px;pointer-events:none;}
.cols-grid i{position:absolute;left:0;right:0;border-top:1px solid #efeff3;}
.cols-grid i span{position:absolute;right:calc(100% + 8px);top:-8px;font-size:11px;line-height:16px;
font-style:normal;color:var(--muted);font-variant-numeric:tabular-nums;}
.cols-grid i.base{border-top-color:var(--border);}
.col{position:relative;flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;}
.col-plot{position:relative;width:100%;height:190px;display:flex;align-items:flex-end;justify-content:center;}
.col-bar{position:relative;width:100%;max-width:38px;min-height:2px;border-radius:4px 4px 0 0;
background:var(--primary);transition:opacity .12s ease;}
.col.soft .col-bar{background:#e9a3aa;}
.col.zero .col-bar{background:var(--border);}
.cols:hover .col-bar{opacity:.45;} .cols .col:hover .col-bar{opacity:1;}
.col-value{position:absolute;left:50%;bottom:calc(100% + 4px);transform:translateX(-50%);
font-size:12px;font-weight:700;color:var(--dark);font-variant-numeric:tabular-nums;white-space:nowrap;}
.col-label{height:18px;margin-top:8px;font-size:11px;line-height:18px;color:var(--muted);white-space:nowrap;
font-variant-numeric:tabular-nums;}
.col-tip{position:absolute;left:50%;bottom:calc(100% + 8px);transform:translateX(-50%);z-index:5;
padding:6px 9px;border-radius:8px;background:var(--dark);color:#fff;font-size:12px;line-height:1.35;
white-space:nowrap;pointer-events:none;opacity:0;transition:opacity .12s ease;}
.col-tip b{font-variant-numeric:tabular-nums;}
.col:hover .col-tip{opacity:1;}
.col:first-child .col-tip{left:0;transform:none;} .col:last-child .col-tip{left:auto;right:0;transform:none;}
.chart-note{margin-top:10px;font-size:12px;color:var(--muted);}
.chart-note .key{display:inline-block;width:10px;height:10px;border-radius:3px;background:#e9a3aa;
margin-right:6px;vertical-align:-1px;}
.hbars{display:grid;grid-template-columns:minmax(110px,max-content) minmax(0,1fr) max-content;
align-items:center;column-gap:14px;row-gap:12px;}
.hbar-label{font-size:14px;font-weight:600;}
.hbar-row{display:contents;}
a.hbar-row:hover .hbar-label{color:var(--primary);text-decoration:underline;}
a.hbar-row:hover .hbar-track{background:#ececf1;}
a.hbar-row:focus-visible .hbar-label{outline:2px solid var(--primary);outline-offset:3px;border-radius:4px;}
a.col.link{cursor:pointer;}
a.col.link:focus-visible{outline:2px solid var(--primary);outline-offset:2px;border-radius:6px;}
a.col.link:hover .col-label{color:var(--dark);font-weight:600;}
.col-more{opacity:.7;font-size:11px;}
.period-nav{display:flex;flex-wrap:wrap;align-items:flex-end;gap:10px;margin-bottom:22px;}
.period-nav .btn{height:46px;display:inline-flex;align-items:center;}
.period-nav .field{min-width:210px;}
.period-nav .spacer{flex:1;}
.back-link{display:inline-flex;align-items:center;gap:6px;margin-bottom:14px;font-size:14px;font-weight:600;color:var(--muted);}
.back-link:hover{color:var(--primary);}
.stats-row+.stats-row{margin-top:14px;}
.stats-row+.card{margin-top:22px;}
.bars-capped .hbars>.hbar-row:nth-child(n+9){display:none;}
.bars-more{display:block;width:100%;margin-top:14px;text-align:center;cursor:pointer;font:inherit;}   /* stats above a card: same gap as between cards */
.hbar-track{height:14px;border-radius:0 4px 4px 0;background:#f3f3f6;}
.hbar-fill{height:100%;min-width:2px;border-radius:0 4px 4px 0;background:var(--primary);}
.hbar-value{font-size:14px;font-weight:700;font-variant-numeric:tabular-nums;text-align:right;}
.hbar-value small{display:block;font-size:12px;font-weight:400;color:var(--muted);}
@media(max-width:600px){.cols{--gap:4px;}.col-value{font-size:11px;}}
@media(prefers-reduced-motion:reduce){.col-bar,.col-tip,.stat{transition:none;}}
.slot{display:inline-block;background:#fdecee;color:var(--risk);border-radius:6px;
padding:3px 9px;font-size:12px;margin:2px 4px 2px 0;font-weight:600;}
.slot.free{background:#e7f5ec;color:var(--ok);}
.slot.blocked{background:#eceef5;color:#4a4a5a;}
.filters{display:flex;gap:12px;align-items:flex-end;flex-wrap:wrap;}
.filters+.card{margin-top:22px;}
.filters .btn{height:46px;}
.profile-slot{margin-left:auto;position:relative;}
.profile{position:relative;}
.profile>summary{list-style:none;display:flex;align-items:center;gap:9px;padding:4px 10px 4px 4px;
border:1px solid var(--border);border-radius:999px;background:#fff;cursor:pointer;user-select:none;
transition:border-color .15s ease,box-shadow .15s ease;}
.profile>summary::-webkit-details-marker{display:none;}
.profile>summary:hover{border-color:#c9c9d3;}
.profile>summary:focus-visible,.profile[open]>summary{outline:none;border-color:var(--primary);
box-shadow:0 0 0 4px rgba(196,30,46,.14);}
.avatar{width:32px;height:32px;flex:none;display:grid;place-items:center;border-radius:999px;
background:var(--primary);color:#fff;font-size:13px;font-weight:700;letter-spacing:.3px;}
.avatar.lg{width:44px;height:44px;font-size:16px;}
.profile-name{font-size:14px;font-weight:600;}
.profile>summary svg{color:var(--muted);transition:transform .15s ease;}
.profile[open]>summary svg{transform:rotate(180deg);}
.profile-menu{position:absolute;right:0;top:calc(100% + 8px);z-index:40;width:272px;padding:8px;background:#fff;
border:1px solid var(--border);border-radius:16px;
box-shadow:0 18px 44px rgba(27,27,31,.16),0 2px 6px rgba(27,27,31,.06);
animation:dp-in .14s cubic-bezier(.2,.8,.2,1);}
.profile-head{display:flex;align-items:center;gap:12px;padding:10px 10px 12px;margin-bottom:6px;
border-bottom:1px solid var(--border);}
.profile-head .who{min-width:0;}
.profile-head .who-name{font-weight:700;font-size:15px;line-height:1.3;}
.profile-head .who-sub{font-size:12px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
.role-tag{display:inline-block;margin-top:4px;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;
text-transform:uppercase;letter-spacing:.5px;background:var(--bg);color:var(--muted);}
.role-tag.staff{background:#fdecee;color:var(--primary);}
.role-tag.admin{background:var(--dark);color:#fff;}
.rp-rule{font-size:12px;color:var(--muted);margin-top:3px;}
.rp-rule.approval{color:var(--warn);font-weight:600;}
.rp-why{font-size:12px;color:#4a4a5a;font-weight:600;margin-top:3px;}
.rp-why:empty{display:none;}
.insights{display:grid;gap:10px;}
.insight{display:flex;gap:12px;align-items:flex-start;padding:12px 14px;border:1px solid var(--border);border-radius:12px;}
.insight .mark{flex:none;width:26px;height:26px;border-radius:50%;display:grid;place-items:center;font-weight:800;
font-size:13px;background:var(--bg);color:var(--muted);}
.insight.up .mark{background:#e7f6ee;color:var(--ok);}
.insight.down .mark{background:#fff4e0;color:var(--warn);}
.insight b{display:block;margin-bottom:2px;}
.insight p{margin:0;color:var(--muted);font-size:14px;}
.menu-item{display:flex;align-items:center;gap:10px;width:100%;padding:9px 10px;border:none;border-radius:10px;
background:transparent;color:var(--dark);font:500 14px/1.3 inherit;font-family:inherit;text-align:left;cursor:pointer;}
.menu-item:hover,.menu-item:focus-visible{background:var(--bg);outline:none;}
.menu-item svg{flex:none;color:var(--muted);}
.menu-item.danger{color:var(--risk);} .menu-item.danger svg{color:var(--risk);}
.menu-sep{height:1px;background:var(--border);margin:6px 0;}
.auth-wrap{max-width:420px;margin:24px auto 0;}
.auth-wrap .btn-primary{width:100%;height:46px;margin-top:18px;font-size:15px;}
.auth-wrap .form-grid{grid-template-columns:1fr;}
.auth-note{margin-top:14px;font-size:13px;color:var(--muted);text-align:center;line-height:1.9;}
.auth-note a,.auth-forgot summary{text-decoration:none;font-weight:600;color:var(--dark);cursor:pointer;}
.auth-note a:hover,.auth-forgot summary:hover,.auth-forgot p a:hover{text-decoration:underline;text-underline-offset:3px;}
.auth-forgot .af-box{margin-top:10px;padding:14px 16px;border-radius:14px;background:rgba(255,255,255,.55);
text-align:left;}
.auth-forgot .af-box p{margin:0;}
.auth-forgot .af-more{display:inline-block;margin-top:8px;font-weight:600;color:var(--dark);text-decoration:none;}
.auth-forgot .af-more:hover{text-decoration:underline;text-underline-offset:3px;}
.auth-hero{text-align:center;margin:8px 0 22px;}
.auth-hero h1{margin:12px 0 4px;font-size:40px;letter-spacing:-1.5px;}
.brand-shapes.big i{width:22px!important;height:22px!important;}
.auth-forgot{margin-top:14px;text-align:center;font-size:13px;}
.auth-forgot p{text-align:left;margin-top:8px;}
.pw-wrap{position:relative;width:100%;}
.pw-wrap input{width:100%;box-sizing:border-box;padding-right:72px;}
.pw-show{position:absolute;right:8px;top:50%;transform:translateY(-50%);height:30px;padding:0 12px;border-radius:999px;
border:1px solid var(--border);background:#fff;font:inherit;font-size:12px;font-weight:700;cursor:pointer;}
/* Change password: fields on the left, the rules ticking off on the right. */
.pw-grid{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:28px;align-items:start;}
.pw-fields{display:grid;gap:14px;}
.pw-fields .field{margin:0;}
.pw-actions{display:flex;gap:10px;margin-top:4px;}
.pw-rules-box{background:#efeae0;border-radius:16px;padding:14px 16px;}
.pw-rules-head{margin:0 0 8px;font-weight:700;font-size:14px;}
.pw-rules-box .rules{columns:1;padding-left:0;margin:0;display:grid;gap:6px;font-size:13px;}
.rules li{list-style:none;position:relative;padding-left:20px;}
.rules li::before{content:"○";position:absolute;left:0;color:var(--muted);}
.rules li.ok{color:#1f7a45;}.rules li.ok::before{content:"✓";color:#1f7a45;font-weight:800;}
.pw-match{font-size:12px;margin-top:4px;min-height:16px;}
.pw-match.ok{color:#1f7a45;}.pw-match.bad{color:#b3261e;}
.rules{margin:6px 0 0;padding-left:18px;font-size:13px;color:var(--muted);columns:2;}
.detail-list{display:grid;grid-template-columns:180px 1fr;gap:0;margin:0;}
.detail-list dt{padding:12px 0;border-bottom:1px solid var(--border);color:var(--muted);font-size:13px;font-weight:600;}
.detail-list dd{padding:12px 0;margin:0;border-bottom:1px solid var(--border);font-size:15px;}
.detail-list dt:last-of-type,.detail-list dd:last-of-type{border-bottom:none;}
@media(max-width:600px){.profile-name{display:none}.detail-list{grid-template-columns:1fr}
.detail-list dt{border-bottom:none;padding-bottom:0}.rules{columns:1}}
@media(max-width:768px){.page-header h1{font-size:24px}}
.brand-shapes,.hero-art{display:none;}

.wcal-wrap{overflow-x:auto;}
.wcal{display:grid;grid-template-columns:56px repeat(7,minmax(110px,1fr));min-width:820px;}
.wcal-dh{text-align:center;padding:4px 0 10px;font-size:12px;font-weight:600;color:var(--muted);
text-transform:uppercase;letter-spacing:.5px;border-bottom:1px solid var(--border);}
.wcal-dh b{display:block;margin:2px auto 0;font-size:20px;color:var(--dark);text-transform:none;letter-spacing:-.3px;
width:36px;height:36px;line-height:36px;border-radius:50%;}
.wcal-dh.today b{background:var(--primary);color:#fff;}
.wcal-times{position:relative;}
.wcal-times span{position:absolute;right:8px;transform:translateY(-7px);font-size:11px;color:var(--muted);
font-variant-numeric:tabular-nums;}
.wcal-day{position:relative;border-left:1px solid var(--border);cursor:copy;
background-image:linear-gradient(to bottom,var(--border) 1px,transparent 1px);background-size:100% var(--row);}
.wcal-day.past{background-color:rgba(0,0,0,.025);cursor:default;}
.wcal-closed{position:absolute;left:0;right:0;pointer-events:none;
background:repeating-linear-gradient(135deg,rgba(0,0,0,.05) 0 6px,transparent 6px 12px);}
.wcal-ev{position:absolute;display:flex;flex-direction:column;justify-content:flex-start;align-items:stretch;padding:3px 6px;border:0;border-radius:7px;text-align:left;
font:600 11px/1.25 inherit;font-family:inherit;overflow:hidden;cursor:pointer;
box-shadow:inset 0 0 0 1px rgba(0,0,0,.06);transition:transform .1s ease,box-shadow .1s ease;}
.wcal-ev:hover{transform:translateY(-1px);box-shadow:inset 0 0 0 1px rgba(0,0,0,.12),0 4px 12px rgba(0,0,0,.12);z-index:3;}
.wcal-ev:focus-visible{outline:2px solid var(--dark);outline-offset:1px;z-index:3;}
.wcal-ev small{display:block;font-weight:500;opacity:.85;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.wcal-ev.mine{box-shadow:none;}
.wcal-ev.short small{display:none;}
.wcal-ev{white-space:nowrap;text-overflow:ellipsis;}
.wcal-adl{font-size:11px;color:var(--muted);text-align:right;padding:6px 8px 6px 0;border-bottom:1px solid var(--border);}
.wcal-ad{display:flex;flex-direction:column;gap:3px;padding:4px 2px;border-left:1px solid var(--border);border-bottom:1px solid var(--border);min-width:0;}
.wcal-ad .wcal-ev small{display:block;}
.cal-toggle{display:inline-flex;background:var(--bg);border:1px solid var(--border);border-radius:999px;padding:3px;margin-bottom:18px;}
.cal-toggle a{padding:7px 16px;border-radius:999px;font-size:14px;font-weight:600;color:var(--muted);}
.cal-toggle a[aria-current=true]{background:var(--primary);color:#fff;}
.cal-more{font-size:13px;color:var(--muted);margin-top:10px;}
.help-list{margin:0 0 14px;padding-left:20px;line-height:1.7;}
.help-list li+li{margin-top:4px;}
#room-info{position:fixed;inset:0;z-index:60;}
.ri-backdrop{position:absolute;inset:0;background:rgba(20,20,20,.35);opacity:0;transition:opacity .18s ease;}
.ri-panel{position:absolute;top:0;right:0;bottom:0;width:min(440px,100vw);background:#fff;overflow-y:auto;
box-shadow:-18px 0 44px rgba(0,0,0,.18);transform:translateX(100%);transition:transform .18s cubic-bezier(.2,.8,.2,1);}
#room-info.open .ri-backdrop{opacity:1;} #room-info.open .ri-panel{transform:none;}
@media(prefers-reduced-motion:reduce){.ri-panel,.ri-backdrop{transition:none;}}
.ri{padding:22px 24px 28px;}
.ri-head{display:flex;gap:12px;align-items:flex-start;}
.ri-swatch{flex:none;width:12px;height:44px;border-radius:5px;}
.ri-icon{flex:none;width:44px;height:44px;border-radius:12px;display:grid;place-items:center;font-size:22px;background:var(--bg);}
.ri-head h2{margin:0;font-size:22px;letter-spacing:-.4px;line-height:1.2;}
.ri-where{font-size:13px;color:var(--muted);margin-top:2px;}
.ri-close{margin-left:auto;border:0;background:transparent;font-size:24px;line-height:1;cursor:pointer;color:var(--muted);
padding:2px 8px;border-radius:8px;}
.ri-close:hover{background:var(--bg);color:var(--dark);}
.ri-status{display:flex;gap:6px;margin:14px 0 4px;}
.ri-notes{margin:10px 0 0;font-size:15px;}
.ri-facts{display:grid;grid-template-columns:120px 1fr;margin:16px 0 0;}
.ri-facts dt,.ri-facts dd{margin:0;padding:9px 0;border-top:1px solid var(--border);font-size:14px;}
.ri-facts dt{color:var(--muted);font-weight:600;font-size:13px;}
.ri-section{margin-top:20px;}
.ri-section h3{font-size:14px;margin:0 0 8px;text-transform:uppercase;letter-spacing:.6px;color:var(--muted);}
.ri-chips{display:flex;flex-wrap:wrap;gap:6px;}
.ri-chip{font-size:12px;font-weight:600;padding:5px 10px;border-radius:999px;background:var(--bg);border:1px solid var(--border);}
.ri-today{list-style:none;margin:0;padding:0;font-size:14px;}
.ri-today li{padding:7px 0;border-top:1px solid var(--border);}
.ri-time{display:inline-block;width:104px;font-weight:700;font-variant-numeric:tabular-nums;}
.ri-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:22px;}
.ri-map{display:flex;align-items:center;justify-content:center;gap:7px;width:100%;margin-top:10px;}
.ri-mapframe{position:relative;height:220px;border-radius:14px;overflow:hidden;border:1px solid var(--border);background:var(--bg);}
.ri-mapframe iframe{position:absolute;inset:0;width:100%;height:100%;border:0;}
.ri-foot{font-size:12px;color:var(--muted);margin:10px 0 0;}
.rp-card{padding-bottom:28px;}
.rp [hidden]{display:none!important;}
.mycal{transition:opacity .15s ease;} .mycal.loading{opacity:.55;}
.mc-next{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:10px 14px;border-radius:12px;background:var(--bg);
font-size:14px;margin-bottom:14px;}
.mc-next .spacer{flex:1;}
.mc-next.ready{background:#d6def3;}
.mc-next form{margin:0;}
.mc-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:12px;}
.mc-bar .spacer{flex:1;}
.mc-title{margin:0 0 0 6px;font-size:18px;letter-spacing:-.3px;}
.mc-views{margin:0;}
.mc-extras{margin-bottom:12px;}
.mc-building{height:34px;}
.mc-shape{display:inline-block;flex:none;width:10px;height:10px;background:var(--dark);}
.mc-shape.sq{border-radius:2px;background:#1f4bb8;}
.mc-shape.tri{width:11px;background:#f6b800;clip-path:polygon(50% 0,100% 100%,0 100%);}
.mc-shape.ci{border-radius:50%;background:#e63027;}
.mc-shape.blk{background:repeating-linear-gradient(135deg,#6b665c 0 2px,transparent 2px 4px);outline:1px solid #6b665c;}
.mc-shape.ring{border-radius:50%;background:transparent;box-shadow:inset 0 0 0 2px #1f4bb8;}
.mc-week{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:8px;}
@media(max-width:860px){.mc-week{grid-template-columns:repeat(2,minmax(0,1fr));}}
.mc-col{position:relative;border:1px solid var(--border);border-radius:12px;padding:8px;min-height:120px;
display:flex;flex-direction:column;gap:6px;}
.mc-col.weekend{background:rgba(0,0,0,.025);}
.mc-col.today{box-shadow:inset 0 0 0 2px #e63027;}
.mc-col.past{opacity:.7;}
.mc-head{display:flex;align-items:baseline;gap:6px;}
.mc-dow{font-size:12px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:.5px;}
.mc-num{font-size:16px;font-weight:800;}
.mc-count{margin-left:auto;font-size:11px;font-weight:700;background:var(--bg);border-radius:999px;padding:1px 7px;}
.mc-items,.mc-daylist{display:flex;flex-direction:column;gap:4px;}
.mc-item{display:flex;align-items:center;gap:6px;width:100%;min-width:0;padding:5px 7px;border:1px solid var(--border);
border-radius:8px;background:#fff;color:var(--dark);font:500 12px/1.2 inherit;font-family:inherit;text-align:left;
cursor:pointer;text-decoration:none;}
.mc-item:hover{border-color:var(--dark);}
.mc-time{font-weight:700;font-variant-numeric:tabular-nums;flex:none;}
.mc-what{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;}
.mc-who{margin-left:auto;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:45%;}
.mc-item.s-pending{border-style:dashed;}
.mc-item.s-no_show,.mc-item.s-completed{opacity:.65;}
.mc-item.s-blocked{background:repeating-linear-gradient(135deg,#efe9de 0 6px,#f8f5ef 6px 12px);}
.mc-free{font-size:12px;color:var(--muted);}
.mc-add{margin-top:auto;align-self:flex-start;width:26px;height:26px;display:grid;place-items:center;border-radius:8px;
border:1px dashed var(--border);color:var(--muted);font-weight:700;text-decoration:none;}
.mc-add:hover{border-color:var(--dark);color:var(--dark);}
.mc-month{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px;}
.mc-dowh{font-size:11px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:.5px;padding:0 4px;}
.mc-cell{border:1px solid var(--border);border-radius:10px;padding:6px;min-height:84px;display:flex;flex-direction:column;
gap:3px;min-width:0;}
.mc-cell.out{opacity:.4;}
.mc-cell.weekend{background:rgba(0,0,0,.025);}
.mc-cell.today{box-shadow:inset 0 0 0 2px #e63027;}
.mc-cell.chosen{box-shadow:inset 0 0 0 2px var(--dark);}
.mc-cell .mc-item{padding:3px 5px;font-size:11px;}
.mc-daylink{font-weight:800;font-size:13px;text-decoration:none;color:var(--dark);align-self:flex-start;
padding:1px 6px;border-radius:6px;}
.mc-daylink:hover{background:var(--bg);}
.mc-more{font-size:11px;color:var(--muted);font-weight:600;}
.mc-cell.heat1{background:#e8eefb;} .mc-cell.heat2{background:#c9d6f4;} .mc-cell.heat3{background:#a3b8eb;}
.mc-cell.heat4{background:#7d98e0;}
.mc-heatnum{font-size:12px;font-weight:700;}
.mc-pills{display:flex;flex-wrap:wrap;gap:4px;margin-top:4px;}
.mc-pill{display:inline-block;border-radius:999px;padding:2px 8px;font-size:11px;font-weight:700;line-height:1.4;
text-decoration:none;white-space:nowrap;}
.mc-pill.req{background:#f6b800;color:#3d2c00;}
.mc-pill.closed{background:#efeae0;color:#3a372f;box-shadow:inset 0 0 0 1px #8a8478;}
.mc-pill:hover{filter:brightness(.95);text-decoration:underline;}
.mc-dayview{margin-top:14px;padding-top:12px;border-top:1px solid var(--border);}
@media(max-width:700px){.mc-cell{min-height:56px;}.mc-cell .mc-item,.mc-more{display:none;}}
/* Month view: the whole day is clickable (the day number's link covers the
   cell); bookings and pills inside it stay clickable on top. */
.mc-cell{position:relative;cursor:pointer;transition:box-shadow .15s;}
.mc-cell .mc-daylink::after{content:"";position:absolute;inset:0;border-radius:inherit;}
.mc-cell .mc-item,.mc-cell .mc-pill,.mc-cell .mc-more{position:relative;z-index:1;}
.mc-cell:hover{box-shadow:inset 0 0 0 2px var(--dark);}
.mc-cell.today:hover{box-shadow:inset 0 0 0 2px #e63027;}
.book-card{padding:18px 20px;margin-bottom:18px;}
.book-bar{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:12px;align-items:end;}
.book-bar .field{margin:0;}
.book-bar .field:has(input[type=search]),.book-bar .field.room{grid-column:span 2;}
.book-bar.week .field:has(input[type=search]){grid-column:auto;}
.book-bar .book-actions{grid-column:span 4;margin:0;min-height:44px;}
.book-bar.day .book-actions,.book-bar.week .book-actions{grid-column:1/-1;}
.book-actions .spacer{flex:1;}
@media(max-width:900px){.book-bar{grid-template-columns:repeat(2,minmax(0,1fr));}
.book-bar .book-actions,.book-bar .field:has(input[type=search]),.book-bar .field.room{grid-column:1/-1;}}
.book-actions{display:flex;flex-wrap:wrap;align-items:center;gap:10px 16px;margin-top:14px;}
.chip-icon{margin-right:6px;}
.wcal-legend .mc-shape{margin-right:7px;vertical-align:-1px;}
.wcal-legend>span{display:inline-flex;align-items:center;}
/* Calendar items are coloured by status (blue booked, yellow awaiting approval, red no-show,
   hatched out of use, blue outline waitlist) instead of carrying a small shape. The legend
   and the month counts show the same colours as small squares. */
.mc-shape,.mc-shape.sq,.mc-shape.tri,.mc-shape.ci,.mc-shape.ring{width:12px;height:12px;border-radius:3px;clip-path:none;}
.mc-item .mc-shape{display:none;}
.mc-item.s-confirmed,.mc-item.s-completed,[data-theme=bauhaus] .mc-item.s-confirmed,
[data-theme=bauhaus] .mc-item.s-completed{background:#1f4bb8;border-color:#1f4bb8;color:#fff;}
.mc-item.s-pending,[data-theme=bauhaus] .mc-item.s-pending{background:#f6b800;border-color:#f6b800;border-style:solid;color:#161616;}
.mc-item.s-no_show,[data-theme=bauhaus] .mc-item.s-no_show{background:#e63027;border-color:#e63027;color:#fff;}
.mc-item.s-wait,[data-theme=bauhaus] .mc-item.s-wait{background:#fff;border:2px solid #1f4bb8;color:#1f4bb8;}
.mc-item.s-blocked,[data-theme=bauhaus] .mc-item.s-blocked{color:#3a372f;border-color:#8a8478;
background:repeating-linear-gradient(135deg,#d6cfc2 0 5px,#f3efe7 5px 10px);}
.mc-shape.blk{background:repeating-linear-gradient(135deg,#8a8478 0 2px,#f3efe7 2px 4px);outline:0;
box-shadow:inset 0 0 0 1px #8a8478;}
.mc-item.s-confirmed .mc-who,.mc-item.s-completed .mc-who,.mc-item.s-no_show .mc-who{color:rgba(255,255,255,.8);}
.mc-item.s-pending .mc-who{color:rgba(22,22,22,.7);}
.mc-item.s-no_show,.mc-item.s-completed{opacity:1;}
.mc-item:hover{border-color:var(--dark);box-shadow:0 2px 8px rgba(0,0,0,.15);}
/* Your own bookings look like everyone else's: the colour is the status, as on the admin calendar. */
/* The menu bar: room for the admin's longer menu (with its count badge) on one line,
   and a tighter fit on narrower windows before the phone Menu button takes over. */
@media(min-width:761px){
  [data-theme=bauhaus] .header-inner{max-width:1180px;gap:14px;flex-wrap:nowrap;}
  .header-inner nav{flex-wrap:nowrap;min-width:0;}
  .nav-link,.brand{white-space:nowrap;}
}
@media(max-width:1240px) and (min-width:761px){
  [data-theme=bauhaus] .nav-link{padding:8px 11px;}
  .profile-name{display:none;}
}
@media(max-width:1000px) and (min-width:761px){
  .nav-link svg{display:none;}
  [data-theme=bauhaus] .nav-link{padding:8px 9px;font-size:13px;}
}
.hero-status{width:100%;margin-bottom:14px;}
.hero-next{font-size:16px;}
.hero-next.ready{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px;}
.hero-next a{color:inherit;text-decoration:underline;font-weight:700;}
.hero-chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px;}
.hero-chip{padding:5px 12px;border-radius:999px;background:rgba(255,255,255,.14);color:#fff;font-size:13px;font-weight:700;}
.hero-chip.hot{background:#f6b800;color:#161616;}
.mc-item.over{opacity:.5;}
.mc-col.past{opacity:.55;}
.mc-week .mc-item{flex-wrap:wrap;row-gap:0;}
/* Week view: who it is (or your place in a queue) on its own line, never cut short. */
.mc-week .mc-who{flex-basis:100%;max-width:none;margin-left:0;font-size:11px;white-space:normal;}
.mc-week .mc-what{white-space:normal;overflow:visible;flex-basis:100%;line-height:1.25;font-size:12px;
overflow-wrap:break-word;hyphens:auto;-webkit-hyphens:auto;}
/* A narrower laptop window (seven columns of ~100px): a little more room per name so
   whole words fit ("Collaboration", "Consultation") instead of splitting. */
@media(max-width:1100px) and (min-width:861px){
  .mc-week{gap:5px;}
  .mc-week .mc-col{padding:6px 5px;}
  .mc-week.campus .mc-item{padding:4px 5px;}
  .mc-week.campus .mc-what{font-size:11px;}
}
.btn-plus{display:inline-block;vertical-align:middle;margin:0 7px 0 0;position:relative;top:-2px;}
/* Calendar Filters button and its panel (staff and admins). */
.cal-filters{position:relative;}
.cal-filters>summary{list-style:none;}
.cal-filters>summary::-webkit-details-marker{display:none;}
.cf-button{display:inline-flex;align-items:center;gap:7px;padding:8px 14px;border-radius:999px;cursor:pointer;
background:var(--card,#fff);box-shadow:inset 0 0 0 1px var(--line,var(--border));font-weight:700;font-size:14px;
color:var(--dark);user-select:none;}
.cf-button:hover,.cal-filters[open]>.cf-button{background:var(--dark);color:#fff;box-shadow:none;}
.cf-count{background:var(--dark);color:#fff;border-radius:999px;padding:0 7px;font-size:12px;line-height:18px;}
.cal-filters[open] .cf-count,.cf-button:hover .cf-count{background:#fff;color:var(--dark);}
.cf-panel{position:absolute;right:0;top:calc(100% + 8px);z-index:30;width:270px;background:#fff;border-radius:16px;
padding:14px 16px;box-shadow:0 12px 32px rgba(0,0,0,.14),0 0 0 1px rgba(0,0,0,.05);}
.cf-sec{font-size:12px;font-weight:700;color:var(--muted);margin:0 0 6px;}
.cf-rows{display:flex;flex-direction:column;gap:2px;margin-bottom:12px;}
.cf-row{display:block;padding:6px 6px;margin:0 -6px;border-radius:8px;color:var(--dark);text-decoration:none;font-size:14px;}
.cf-row:hover{background:#f3efe7;}
.cf-label{display:flex;align-items:center;gap:9px;}
.cf-box{width:17px;height:17px;flex:none;border-radius:5px;box-shadow:inset 0 0 0 1.6px var(--dark);
display:inline-flex;align-items:center;justify-content:center;}
.cf-box.on{background:var(--dark);color:#fff;box-shadow:none;}
.cf-sw{width:11px;height:11px;flex:none;border-radius:3px;}
.cf-sw.bookings{background:#1f4bb8;} .cf-sw.requests{background:#f6b800;}
.cf-sw.blocks{background:repeating-linear-gradient(135deg,#8a8478 0 2px,#f3efe7 2px 4px);box-shadow:inset 0 0 0 1px #8a8478;}
.cf-building{width:100%;height:36px;}
.cf-foot{display:flex;align-items:center;justify-content:space-between;margin-top:14px;}
.cf-reset{font-size:13px;color:var(--muted);text-decoration:none;text-underline-offset:3px;}
.cf-reset:hover{color:var(--dark);text-decoration:underline;}
.cf-done{border:0;background:var(--dark);color:#fff;border-radius:999px;padding:7px 16px;font:700 13px/1 inherit;
font-family:inherit;cursor:pointer;}
.cf-summary{font-size:13px;color:var(--muted);margin:-4px 0 12px;}
@media(max-width:760px){.cf-panel{right:auto;left:0;}}
/* Week view cap: hidden entries, the per-day "+N more" and the Expand switch. */
html:not(.cal-expanded) .mc-more-item{display:none;}
.mc-day-more{align-self:stretch;border:1px dashed var(--border);background:transparent;border-radius:8px;padding:5px 7px;
font:700 12px/1.2 inherit;font-family:inherit;color:var(--muted);cursor:pointer;text-align:left;}
.mc-day-more:hover{border-color:var(--dark);color:var(--dark);}
html.cal-expanded .mc-day-more{display:none;}
.rq-clash{color:#97180f;margin-bottom:3px;}
.ri-clash{margin:10px 0 0;font-size:14px;}
/* Month view: a clicked day's bookings, grouped by hour, two to a row. */
.dl-sum{font-weight:600;color:var(--muted);margin-left:4px;}
.dl-list{display:flex;flex-direction:column;gap:10px;}
.dl-group{display:grid;grid-template-columns:56px minmax(0,1fr);gap:10px;align-items:start;}
.dl-hour{font-weight:800;font-size:14px;padding-top:9px;font-variant-numeric:tabular-nums;}
.dl-rows{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;}
.dl-row{display:flex;align-items:center;gap:10px;min-width:0;padding:8px 12px;border:0;border-left:4px solid #1f4bb8;
border-radius:0 10px 10px 0;background:#fff;color:var(--dark);font:inherit;text-align:left;cursor:pointer;
text-decoration:none;box-shadow:0 0 0 1px rgba(0,0,0,.05);transition:box-shadow .15s,transform .15s;}
.dl-row:hover{box-shadow:0 4px 12px rgba(0,0,0,.1);transform:translateY(-1px);}
.dl-row.s-pending{border-left-color:#f6b800;} .dl-row.s-no_show{border-left-color:#e63027;}
.dl-row.s-blocked{border-left-color:#8a8478;background:repeating-linear-gradient(135deg,#f6f3ec 0 6px,#fff 6px 12px);}
.dl-row.s-wait{border-left-color:#1f4bb8;border-left-style:dashed;}
.dl-row.over{opacity:.6;}
.dl-text{display:flex;flex-direction:column;min-width:0;}
.dl-name{font-size:14px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.dl-meta{font-size:12px;color:var(--muted);}
.dl-who{margin-left:auto;font-size:13px;color:var(--muted);white-space:nowrap;padding-left:8px;}
.dl-tag{display:inline-block;margin-left:7px;padding:1px 7px;border-radius:999px;font-size:11px;font-weight:700;
vertical-align:1px;background:#e4ded2;color:#3a372f;}
.dl-tag.s-pending{background:#f6b800;color:#3d2c00;} .dl-tag.s-no_show{background:#fbd9d4;color:#97180f;}
.dl-tag.s-wait{background:#dfe6f7;color:#14317a;}
.mc-dayview:not(.open) .dl-group.dl-more{display:none;}
html.cal-expanded .mc-dayview .dl-group.dl-more{display:grid;}
@media(max-width:760px){.dl-rows{grid-template-columns:1fr;}}
/* Month view: a clicked day lists 8, then "Show all". */
.mc-dayview.open .mc-more-item{display:flex;}
.mc-day-all .when-open,.mc-dayview.open .mc-day-all .when-closed{display:none;}
.mc-dayview.open .mc-day-all .when-open{display:inline;}
html.cal-expanded .mc-day-all{display:none;}
.mc-shape.heat{width:30px;border-radius:3px;background:linear-gradient(90deg,#e8eefb,#a3b8eb,#7d98e0);}
.mc-expand-row{display:flex;justify-content:center;margin-top:12px;}
.mc-expand .when-open,html.cal-expanded .mc-expand .when-closed{display:none;}
html.cal-expanded .mc-expand .when-open{display:inline;}
/* Campus at a glance (admin dashboard): the four figures, then "Needs you",
   the jobs to sort out. Words only break between words, never at a hyphen. */
.glance-dot{display:inline-block;flex:none;width:9px;height:9px;border-radius:50%;background:#8a8478;}
.glance-dot.ok{background:#1d9e75;} .glance-dot.warn{background:#e3a008;} .glance-dot.risk{background:#e63027;}
.needs-you{margin-top:14px;background:#efeae0;border-radius:16px;padding:12px;}
.needs-you.clear{display:flex;align-items:center;gap:8px;padding:12px 16px;font-size:14px;}
.needs-you.clear .muted{font-weight:500;}
.nu-head{display:flex;align-items:center;gap:8px;margin:0 2px 10px;font-size:14px;}
.nu-count{background:var(--dark);color:#fff;border-radius:999px;padding:1px 8px;font-size:12px;font-weight:700;}
.nu-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;align-items:stretch;}
.nu-chip{position:relative;display:flex;background:#fff;border-radius:12px;min-width:0;transition:box-shadow .15s,transform .15s;}
.nu-chip:hover{box-shadow:0 4px 14px rgba(0,0,0,.08);transform:translateY(-1px);}
.nu-link{display:flex;align-items:flex-start;gap:10px;flex:1;min-width:0;padding:12px 30px 12px 14px;
color:var(--dark);text-decoration:none;}
.nu-link .glance-dot{margin-top:5px;}
.nu-text{display:flex;flex-direction:column;gap:2px;min-width:0;hyphens:none;overflow-wrap:normal;word-break:normal;}
.nu-title{font-size:14px;font-weight:700;line-height:1.35;}
.nu-detail{font-size:13px;color:var(--muted);line-height:1.35;}
.nu-seen{position:absolute;top:6px;right:6px;width:24px;height:24px;border:0;border-radius:8px;background:transparent;
color:var(--muted);font-size:16px;line-height:1;cursor:pointer;}
.nu-seen:hover{background:#efeae0;color:var(--dark);}
.nu-form{display:inline;margin:0;}
@media(max-width:1000px){.nu-grid{grid-template-columns:repeat(2,minmax(0,1fr));}}
@media(max-width:520px){.nu-grid{grid-template-columns:1fr;}}
@media(max-width:640px){
  .mc-week{grid-template-columns:1fr!important;}
  .mc-week .mc-col.past{display:none;}
  .mc-week .mc-col{display:grid;grid-template-columns:64px minmax(0,1fr) auto;align-items:start;gap:8px;min-height:0;}
  /* Day name on the left, "+" on the right, and everything else (the
     "+N earlier" / "+N more" buttons and the bookings) in the middle. */
  .mc-week .mc-col>.mc-head{grid-column:1;grid-row:1 / span 3;}
  .mc-week .mc-col>.mc-day-more,.mc-week .mc-col>.mc-items,.mc-week .mc-col>.mc-free{grid-column:2;}
  .mc-week .mc-col>.mc-add{grid-column:3;grid-row:1;}
  .mc-week .mc-free{padding-top:2px;}
}
.ri-head{position:sticky;top:0;z-index:2;background:#fff;margin:-22px -24px 0;padding:22px 24px 10px;}
[data-theme=bauhaus] .ri-head{background:var(--card);}
.ri-back{border:0;background:none;padding:0 0 10px;font:inherit;font-size:13px;font-weight:700;cursor:pointer;
color:var(--muted);text-decoration:none;}
.ri-back:hover{text-decoration:underline;text-underline-offset:3px;}
.ri-next{font-size:13px;font-weight:600;margin-left:8px;}
.ri-status{display:flex;align-items:center;flex-wrap:wrap;gap:4px;}
.help-toc{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:18px;}
.help-section{scroll-margin-top:90px;}
.help-section+.help-section,.help-section{margin-bottom:18px;}
.offer-left{font-variant-numeric:tabular-nums;font-weight:800;}
.offer-gone{font-weight:700;}
.wl-odds{font-size:12px;color:var(--muted);margin-top:3px;}
.book-bar.activity{grid-template-columns:minmax(0,2fr) minmax(0,1fr) minmax(0,1fr) auto;}
.log-views{display:flex;flex-wrap:wrap;gap:6px;margin-top:14px;}
.book-quick .spacer{flex:1;}
.log-days{display:inline;margin-left:6px;}
.log-days>summary{display:inline;cursor:pointer;list-style:none;font-size:12px;font-weight:600;color:var(--muted);}
.log-days>summary::-webkit-details-marker{display:none;}
.log-days>summary::before{content:"▸ ";}
.log-days[open]>summary::before{content:"▾ ";}
.log-days>summary:hover{color:var(--dark);text-decoration:underline;text-underline-offset:3px;}
.log-days[open]>div{margin-top:4px;}
.book-bar.activity .field:has(input[type=search]){grid-column:auto;}
.book-bar.activity .book-actions{grid-column:auto;}
@media(max-width:900px){.book-bar.activity{grid-template-columns:1fr 1fr;}}
.badge.security{background:#fbd9d4;color:#97180f;}
.person-link{text-decoration:none;}.person-link:hover{text-decoration:underline;}
.auto-actor{white-space:nowrap;}
.before-after{font-size:14px;padding:8px 12px;border-radius:12px;background:rgba(255,255,255,.6);}
.before-after .was{text-decoration:line-through;color:var(--muted);}
.menu-toggle{display:none;align-items:center;gap:6px;height:36px;padding:0 14px;border-radius:999px;border:1px solid var(--border);
background:#fff;font:inherit;font-size:14px;font-weight:700;cursor:pointer;}
@media(max-width:760px){
  [data-theme=bauhaus] .header-inner,.header-inner{border-radius:24px!important;padding:8px 10px 8px 16px!important;
    gap:8px;flex-wrap:wrap;}
  .menu-toggle{display:inline-flex;order:3;}
  .profile-slot{order:2;margin-left:auto;}
  .header-inner nav{order:5;width:100%;display:none;flex-direction:column;align-items:stretch;gap:2px;padding:4px 0 6px;}
  .site-header.nav-open .header-inner nav{display:flex;}
  .header-inner nav .nav-link{justify-content:flex-start;}
  .nav-group>summary{width:100%;}
  .nav-menu{position:static!important;box-shadow:none!important;border:0!important;margin:2px 0 4px 18px;min-width:0;}
  .profile-name{display:none;}
}
.book-bar.rooms{grid-template-columns:minmax(0,2fr) repeat(4,minmax(0,1fr));}
.book-bar.rooms .field:has(input[type=search]){grid-column:auto;}
.book-bar.rooms .book-actions{grid-column:1/-1;}
@media(max-width:900px){.book-bar.rooms{grid-template-columns:1fr 1fr;}}
.switch{position:relative;width:44px;height:24px;border-radius:999px;border:0;background:#d8d2c5;cursor:pointer;padding:0;}
.switch .knob{position:absolute;top:3px;left:3px;width:18px;height:18px;border-radius:50%;background:#fff;
transition:left .15s;box-shadow:0 1px 2px rgba(0,0,0,.25);}
.switch.on{background:#1f9d55;}.switch.on .knob{left:23px;}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);}
.badge.tag{font-size:10px;padding:2px 8px;margin-top:3px;}
.warn-text{color:#b3261e;}
/* Add / edit a room: sections like the room list, feature chips, a Can be booked switch. */
.room-card{padding:20px 22px;}
.room-form{display:grid;gap:22px;}
.rf-section{display:grid;gap:10px;}
.rf-head{display:flex;justify-content:space-between;align-items:baseline;gap:12px;}
.rf-head h4{margin:0;font-size:16px;font-weight:800;}
.rf-head .muted{font-size:12px;}
.rf-grid{display:grid;gap:14px;}
.rf-grid.what{grid-template-columns:1.5fr 1.2fr .6fr 1.4fr;}
.rf-grid.where{grid-template-columns:1.5fr 1fr 1fr;}
.rf-grid .field{margin:0;}
.rf-rules{font-size:13px;color:var(--muted);background:#efeae0;border-radius:12px;padding:8px 12px;}
.rf-newb[hidden]{display:none;}
.rf-newb{max-width:420px;}
.feat-chips{display:flex;flex-wrap:wrap;gap:6px;}
.feat-chip{position:relative;display:inline-flex;align-items:center;padding:6px 13px;border-radius:999px;cursor:pointer;
font-size:13px;font-weight:600;background:var(--card,#fff);box-shadow:inset 0 0 0 1px var(--line,var(--border));user-select:none;}
.feat-chip input{position:absolute;opacity:0;width:1px;height:1px;margin:0;pointer-events:none;}
.feat-chip:has(input:checked){background:#161616;color:#fff;box-shadow:none;}
.feat-chip:has(input:focus-visible){outline:2px solid #161616;outline-offset:2px;}
.rf-other,.rf-notes{width:100%;box-sizing:border-box;border:1px solid var(--line,var(--border));border-radius:14px;
background:var(--card,#fff);padding:10px 12px;font:inherit;font-size:14px;}
.rf-other{height:42px;}
.rf-notes{resize:vertical;min-height:72px;}
.rf-other:focus,.rf-notes:focus{outline:none;border-color:#161616;box-shadow:0 0 0 4px rgba(22,22,22,.1);}
.rf-actions{display:flex;align-items:center;gap:10px;}
.rf-actions .spacer{flex:1;}
.rf-active{display:inline-flex;align-items:center;gap:10px;font-size:14px;font-weight:600;cursor:pointer;}
input.sw{appearance:none;-webkit-appearance:none;position:relative;width:44px;height:24px;border-radius:999px;margin:0;
background:#d8d2c5;cursor:pointer;transition:background .15s;}
input.sw::before{content:"";position:absolute;top:3px;left:3px;width:18px;height:18px;border-radius:50%;background:#fff;
transition:left .15s;}
input.sw:checked{background:#1f9d55;}
input.sw:checked::before{left:23px;}
.feature-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:6px 12px;margin:6px 0 10px;}
.disp-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px;}
.disp-card{display:flex;align-items:center;gap:12px;padding:12px 14px;border-radius:16px;background:var(--paper,#f3efe7);}
.report-bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:18px;}
.two-col .stats-row{grid-template-columns:repeat(auto-fit,minmax(140px,1fr));margin-bottom:14px;}
.report-bar .spacer{flex:1;}
.mini-h{margin:0 0 10px;font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);}
.two-col.flat{gap:28px;}
.insight-link{display:inline-block;margin-top:4px;font-size:13px;font-weight:700;text-decoration:none;}
.insight-link:hover{text-decoration:underline;text-underline-offset:3px;}
.browse-row{display:flex;flex-wrap:wrap;align-items:flex-end;gap:14px;}
.browse-quick{display:flex;flex-wrap:wrap;gap:6px;padding-bottom:4px;}
@media print{
  .site-header,header,nav,footer,.no-print,.chip-row,.back-link,.rp-more,#room-info{display:none!important;}
  .report-bar .chip:not([aria-current]){display:none!important;}
  .report-bar .chip[aria-current]{background:none!important;color:inherit!important;border:0!important;padding:0!important;}
  body{background:#fff!important;}
  .card{break-inside:avoid;box-shadow:none!important;border:1px solid #ddd!important;}
  .two-col{grid-template-columns:1fr 1fr!important;}
  a{text-decoration:none!important;color:inherit!important;}
}
.block-grid{grid-template-columns:repeat(4,minmax(0,1fr));}
@media(max-width:900px){.block-grid{grid-template-columns:repeat(2,minmax(0,1fr));}}
.block-grid #all-day{height:44px;width:100%;}
.rc-head{display:flex;justify-content:space-between;align-items:baseline;}
.rc-list{border:1px solid var(--border);border-radius:16px;margin-top:10px;overflow:hidden;}
.rc-row{display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;gap:12px;align-items:center;
padding:9px 14px;border-top:1px solid var(--border);cursor:pointer;}
.rc-text{min-width:0;}
.rc-info{border:0;background:none;padding:0;font:600 12px/1.2 inherit;font-family:inherit;color:var(--muted);cursor:pointer;}
.rc-info:hover{color:var(--dark);text-decoration:underline;text-underline-offset:3px;}
.rc-types{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px;}
.rc-type{cursor:pointer;font:inherit;}
.rc-type[aria-pressed=true]{background:var(--dark);color:#fff;border-color:var(--dark);}
.rc-chosen{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:10px;padding:8px 10px;border-radius:12px;
background:#fff;}
.rc-chosen[hidden]{display:none;}
.rc-picks{display:contents;}
.rc-pick{border:0;border-radius:999px;padding:3px 10px;background:#1f4bb8;color:#fff;font:600 12px/1.4 inherit;
font-family:inherit;cursor:pointer;}
.rc-pick:hover{background:#163a91;}
.rc-pick{display:inline-flex;align-items:center;gap:6px;}
/* The tick box: no outline after a mouse click (keyboard focus still shows one). */
.rc .rc-row input[type=checkbox]:focus:not(:focus-visible){outline:none;box-shadow:none;}
.rc .rc-row input[type=checkbox]:focus-visible{outline:2px solid var(--dark);outline-offset:2px;box-shadow:none;}
.rc-clear{margin-left:auto;border:0;background:none;font:600 12px/1 inherit;font-family:inherit;color:var(--muted);
text-decoration:none;cursor:pointer;}
.rc-clear:hover{color:var(--dark);text-decoration:underline;text-underline-offset:3px;}
.rc-building{border-top:1px solid var(--border);}
.rc-building:first-child{border-top:0;}
.rc-building[hidden],.rc-list[hidden]{display:none;}
.rc-bhead{display:flex;align-items:center;gap:10px;padding:11px 14px;cursor:pointer;list-style:none;}
.rc-bhead::-webkit-details-marker{display:none;}
.rc-bhead::before{content:"▸";font-size:12px;color:var(--muted);transition:transform .15s;}
.rc-building[open]>.rc-bhead::before{transform:rotate(90deg);}
.rc-bname{font-weight:800;font-size:14px;}
.rc-bcount{font-size:12px;color:var(--muted);}
.rc-bpicked{font-size:12px;font-weight:700;color:#1f4bb8;}
.rc-bhead .spacer{flex:1;}
.rc-all{border:0;background:none;font:600 12px/1 inherit;font-family:inherit;color:var(--muted);text-decoration:none;
cursor:pointer;}
.rc-all:hover{color:var(--dark);text-decoration:underline;text-underline-offset:3px;}
.rc-rows{background:#fff;}
.rc-row:last-child{border-bottom:0;}
.rc-row:has(input:checked){background:#fff6d6;}
.rc-row .rp-icon{width:30px;height:30px;font-size:14px;}
.rc-name{display:block;font-weight:700;font-size:14px;}
.rc-meta{display:block;font-size:12px;color:var(--muted);}
.rc-row[hidden]{display:none;}
/* Rooms (admin): the Block a resource list, with a full row per room. */
.rm .rc-bhead{cursor:pointer;}
.rm-row{display:grid;grid-template-columns:30px minmax(0,2.2fr) 70px minmax(0,1.5fr) 110px 48px auto;gap:12px;
align-items:center;padding:9px 14px;border-top:1px solid var(--border);}
.rm-row[hidden]{display:none;}
.rm-row.off{background:#f6f3ec;}
.rm-row.off .rc-name{color:var(--muted);}
.rm-row .rp-icon{width:30px;height:30px;font-size:14px;}
.rm-seats{font-size:13px;}
.rm-dept{font-size:13px;font-weight:600;}
.rm-dept+.badge{margin-top:3px;}
.rm-n{font-size:13px;font-weight:700;}
.rm .rc-meta.rm-unused{color:#c8251d;font-weight:600;}
.rm-acts{display:flex;gap:6px;justify-content:flex-end;}
.rm-searchrow{display:flex;gap:8px;align-items:center;}
/* Find a room: the same search card as Rooms, and rows like the Rooms list. */
.room-search{display:grid;gap:20px;}
.room-search .rf-section{gap:12px;}
.book-when{display:grid;gap:12px;align-items:end;}
.book-when.list{grid-template-columns:1.3fr 1fr 1fr .8fr auto;}
.book-when.day{grid-template-columns:1.3fr .8fr auto;max-width:640px;}
.book-when.week{grid-template-columns:1fr 2fr auto;max-width:820px;}
.book-when .field{margin:0;}
.book-when .book-actions{display:flex;gap:8px;margin:0;}
.room-search .book-quick{margin-top:0;}
.feat-chip input[type=radio]{position:absolute;opacity:0;width:1px;height:1px;margin:0;pointer-events:none;}
.bk-toggle{white-space:nowrap;}
.bk-row{display:grid;grid-template-columns:30px minmax(0,2.4fr) 70px minmax(0,1.3fr) auto;gap:12px;align-items:center;
padding:9px 14px;border-top:1px solid var(--border);}
.bk-row .rp-icon{width:30px;height:30px;font-size:14px;}
.bk-row.busy{background:#f6f3ec;}
.bk-row.busy .rc-name{color:var(--muted);}
.bk-row.best{background:#fff6d6;}
.bk-row .bm{margin-left:8px;}
.bk-note{font-size:13px;color:var(--muted);}
.bk-row>.badge{justify-self:start;white-space:nowrap;}
.bk-approval{color:#8a5a00;font-weight:600;}
.bl-list.rc{margin-top:0;}
.rm-searchrow .rp-input{flex:1;min-width:0;}
.rm-searchrow .chip{white-space:nowrap;}
.rm-show{cursor:pointer;font:inherit;}
.rm-show[aria-pressed=true]{background:var(--dark);color:#fff;border-color:var(--dark);}
/* The app's own "Are you sure?" pop-up. */
dialog.ask{border:0;border-radius:20px;padding:22px 24px 18px;width:min(440px,calc(100vw - 32px));
box-shadow:0 24px 60px rgba(0,0,0,.25);background:var(--card,#fff);color:var(--dark);}
dialog.ask::backdrop{background:rgba(22,22,22,.45);}
.ask-title{margin:0 0 6px;font-size:18px;font-weight:800;letter-spacing:-.2px;}
.ask-text{margin:0;color:var(--muted);font-size:14px;line-height:1.5;}
.ask-actions{display:flex;justify-content:flex-end;flex-wrap:wrap;gap:8px;margin-top:18px;}
.ask-alt[hidden]{display:none;}
/* A count that is information, not a job (e.g. blocks coming up): grey, not red. */
.nav-count.info{background:#e4ded2;color:#3a372f;}
.nav-count{display:inline-grid;place-items:center;min-width:18px;height:18px;padding:0 5px;border-radius:999px;
background:#e2342b;color:#fff;font-size:11px;font-weight:800;margin-left:6px;line-height:1;}
.rq-chips{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:22px;}
.rq-chips .spacer{flex:1;}
.rq-list{display:grid;gap:10px;}
/* Requests: one compact row per request (date tile | what and who | decision). */
.rq-row{display:grid;grid-template-columns:72px minmax(0,1fr) 132px;gap:16px;align-items:center;padding:12px 14px;
border-radius:16px;background:#fff;box-shadow:0 0 0 1px rgba(0,0,0,.05);}
.rq-row:has(.rq-decline-wrap[open]){grid-template-columns:72px minmax(0,1fr) 330px;align-items:start;}
.rq-row.taken{background:#fdf1ef;}
.rq-date{text-align:center;border-radius:12px;background:#f3efe7;padding:8px 4px;}
.rq-dow{font-size:11px;font-weight:700;color:var(--muted);letter-spacing:.5px;}
.rq-num{font-size:22px;font-weight:800;line-height:1.1;}
.rq-hours{font-size:11px;font-weight:600;margin-top:2px;white-space:nowrap;}
.rq-main{min-width:0;display:flex;flex-direction:column;gap:3px;}
.rq-line1{display:flex;align-items:center;gap:6px;flex-wrap:wrap;}
.rq-room-name{font-size:16px;font-weight:800;}
.rq-info{border:0;background:none;padding:2px 0 0;font:600 12px/1.2 inherit;font-family:inherit;color:var(--muted);
cursor:pointer;text-align:center;}
.rq-info:hover{color:var(--dark);text-decoration:underline;text-underline-offset:3px;}
.rq-who{font-size:13px;}
.rq-record{font-size:12px;color:var(--muted);}
.rq-purpose{font-size:14px;margin-top:2px;}
.rq-tags{display:flex;flex-wrap:wrap;gap:5px;margin-top:5px;}
.rq-tag{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600;background:#efeae0;
color:#3a372f;}
.rq-tag.warn{background:#fdedb8;color:#5c4300;} .rq-tag.risk{background:#fbd9d4;color:#97180f;}
.rq-tag.quiet{background:transparent;box-shadow:inset 0 0 0 1px #e4ded2;color:var(--muted);font-weight:500;}
.rq-act{display:flex;flex-direction:column;gap:6px;align-items:stretch;}
.rq-act form,.rq-act .btn,.rq-act .rq-decline-wrap>summary{width:100%;text-align:center;}
.rq-act .rq-decline-wrap{display:block;}
.rq-act .rq-decline-wrap>summary{display:block;box-sizing:border-box;color:#a3241b;box-shadow:inset 0 0 0 1px #f0a29a;}
.rq-act .rq-decline{min-width:0;}
.rq-group{border:2px solid #e63027;border-radius:20px;padding:10px;display:grid;gap:10px;}
.rq-group-head{font-size:14px;font-weight:800;color:#97180f;padding:2px 6px;}
.rq-card{border-radius:18px;background:var(--paper,#f3efe7);padding:16px 18px;display:grid;gap:12px;}
.rq-card.taken{opacity:.85;}
.rq-head{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;}
.rq-room{display:flex;align-items:center;gap:12px;}
.rq-when{font-weight:800;font-size:15px;}
.rq-time{text-align:right;}
.rq-body{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr) minmax(0,1.2fr);gap:16px;align-items:start;}
@media(max-width:900px){.rq-body{grid-template-columns:1fr;}.rq-time{text-align:left;}}
.rq-purpose{margin:0;padding:8px 12px;border-left:3px solid #161616;background:rgba(255,255,255,.55);
border-radius:0 10px 10px 0;font-size:14px;}
.rq-why{display:grid;gap:6px;}
.rq-flag{margin:0;}
.rq-actions{align-items:flex-start;}
.rq-decline-wrap{display:inline-block;}
.rq-decline-wrap>summary{list-style:none;cursor:pointer;}
.rq-decline-wrap>summary::-webkit-details-marker{display:none;}
.rq-decline-wrap[open]>summary{background:#161616;color:#fff;}
.rq-decline{display:grid;gap:8px;margin-top:10px;padding:12px;border-radius:14px;background:#fff;min-width:320px;}
.rq-picks{display:grid;gap:4px;font-size:13px;}
/* Waitlist (admin): one block per slot, its queue in order underneath. */
.wl-slots{display:grid;gap:10px;}
.wl-slot{border-radius:16px;background:#fff;box-shadow:0 0 0 1px rgba(0,0,0,.05);padding:12px 14px;display:grid;gap:2px;}
.wl-slot-head{display:flex;justify-content:space-between;align-items:baseline;gap:16px;padding-bottom:8px;
border-bottom:1px solid var(--line,var(--border));}
.wl-room{font-size:15px;font-weight:800;}
.wl-when{font-size:13px;color:var(--muted);}
.wl-count{font-size:13px;font-weight:600;color:var(--muted);white-space:nowrap;}
.wl-person{display:grid;grid-template-columns:28px minmax(0,1fr) auto;gap:12px;align-items:center;padding:8px 0 0 6px;}
.wl-person:has(.rq-decline-wrap[open]){grid-template-columns:28px minmax(0,1fr) 330px;align-items:start;}
.wl-person .rq-decline-wrap{justify-self:end;text-align:right;}
.wl-person .rq-decline{text-align:left;box-shadow:0 0 0 1px var(--line,var(--border));}
.wl-pos{font-size:14px;font-weight:800;color:var(--muted);text-align:center;}
.wl-name{font-size:14px;font-weight:700;display:flex;align-items:center;gap:8px;flex-wrap:wrap;}
.rq-pick{display:flex;gap:6px;align-items:center;cursor:pointer;}
.rq-note{height:38px;border-radius:10px;border:1px solid var(--border);padding:0 10px;font:inherit;font-size:13px;}
tr.row-link{cursor:pointer;}
tr.row-link:hover td{background:rgba(0,0,0,.025);}
tr.row-link:focus-visible{outline:2px solid #161616;outline-offset:-2px;}
tr.now-row td{background:#fff6d6;}
.badge.now{background:#e2342b;color:#fff;margin-left:8px;vertical-align:2px;font-size:11px;}
.cell-purpose{font-style:italic;}
tr.month-row td{background:transparent!important;font-size:12px;font-weight:800;text-transform:uppercase;
letter-spacing:.06em;color:var(--muted);padding-top:18px;padding-bottom:6px;}
.help-rules td:nth-child(2),.help-rules td:nth-child(5){white-space:nowrap;}
.empty a{font-weight:700;color:var(--dark);}
.empty a:hover{text-decoration:underline;text-underline-offset:3px;}
.bk-filters{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr) auto;gap:12px;align-items:end;}
.bk-filters .field{margin:0;}
@media(max-width:800px){.bk-filters{grid-template-columns:1fr;}}
.day-room{display:flex;align-items:center;gap:12px;}
.day-room .rp-icon{width:32px;height:32px;font-size:15px;}
.dbar-wrap{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:8px;align-items:center;
font-size:11px;color:var(--muted);min-width:240px;}
.dbar{position:relative;height:14px;border-radius:999px;background:#dfe6f7;overflow:hidden;}
.dseg{position:absolute;top:0;bottom:0;background:#cfc8ba;}
.dseg.mine{background:#161616;}
.dseg.blocked{background:repeating-linear-gradient(135deg,#bdb6a8 0 3px,#e4ded2 3px 6px);}
.dnow{position:absolute;top:0;bottom:0;width:2px;background:#e2342b;}
.dbar-text{font-size:12px;color:var(--muted);margin-top:4px;}
.wcal-legend i.lg-free{background:#dfe6f7;}.wcal-legend i.lg-booked{background:#cfc8ba;}
.wcal-legend i.lg-mine{background:#161616;}.wcal-legend i.lg-now{background:#e2342b;width:3px;}
.wcal-legend i.lg-blocked{background:repeating-linear-gradient(135deg,#bdb6a8 0 3px,#e4ded2 3px 6px);}
.wcal-legend .lg-tip{margin-left:auto;}
.wk-room{margin-bottom:14px;}
.slot-check{grid-column:1/-1;display:grid;gap:10px;}
.slot-status{display:flex;align-items:center;gap:8px;font-size:14px;font-weight:600;}
.slot-status .dot{width:10px;height:10px;border-radius:50%;background:#1f9d55;flex:none;}
.slot-status.bad{color:#97180f;}.slot-status.bad .dot{background:#e2342b;}
.book-actions .btn{height:40px;display:inline-flex;align-items:center;}
.book-quick,.book-again{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:14px;}
.book-again{margin:0 0 16px;}
.bq-label{font-size:13px;font-weight:700;color:var(--muted);margin-right:2px;}
.bq-label:not(:first-child){margin-left:10px;}
.bl-list{display:grid;gap:8px;}
.bl-row{display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;gap:12px;align-items:center;
padding:10px 12px;border:1px solid var(--border);border-radius:12px;}
.bl-row.best{border-color:var(--primary);box-shadow:inset 0 0 0 1px var(--primary);}
.bl-row.busy{opacity:.7;}
.bl-name{font-weight:700;font-size:15px;display:flex;align-items:center;gap:8px;flex-wrap:wrap;}
.bl-meta{font-size:12px;color:var(--muted);}
.bl-state{text-align:right;}
.bl-note{font-size:12px;color:var(--muted);margin-top:3px;white-space:nowrap;}
.bl-act{justify-content:flex-end;flex-wrap:nowrap;}
@media(max-width:700px){.bl-row{grid-template-columns:auto minmax(0,1fr);}.bl-state{text-align:left;}
.bl-act{grid-column:1/-1;justify-content:flex-start;}}
.book-room{display:flex;align-items:center;gap:14px;flex-wrap:wrap;padding:14px;border:1px solid var(--border);
border-radius:14px;margin-bottom:18px;}
.bc-name{font-weight:800;font-size:18px;letter-spacing:-.3px;}
.rp-tools{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:12px;}
.rp-input{height:38px;padding:0 12px;border:1px solid var(--border);border-radius:10px;background:#fff;color:var(--dark);
font:500 14px/1 inherit;font-family:inherit;}
.rp-search{flex:1 1 240px;min-width:0;}
.rp-building{flex:0 1 200px;}
.rp-fits{display:inline-flex;align-items:center;gap:6px;font-size:13px;color:var(--muted);font-weight:600;}
.rp-people{width:72px;}
.rp-toggle{display:inline-flex;align-items:center;gap:6px;font-size:13px;font-weight:600;cursor:pointer;}
.rp-views{display:inline-flex;margin-left:auto;background:var(--bg);border:1px solid var(--border);border-radius:999px;padding:3px;}
.rp-view{border:0;background:transparent;padding:6px 12px;border-radius:999px;font:600 13px/1 inherit;font-family:inherit;
color:var(--muted);cursor:pointer;}
.rp-view[aria-pressed=true]{background:var(--primary);color:#fff;}
.rp-more{margin-top:8px;border:1px dashed var(--border);background:transparent;border-radius:10px;width:100%;padding:8px;
font:600 13px/1 inherit;font-family:inherit;color:var(--dark);cursor:pointer;}
.rp-more:hover{background:var(--bg);}
.rp-hidden{font-size:13px;color:var(--muted);margin-top:4px;}
.rp-showtaken{border:0;background:transparent;color:var(--dark);font:600 13px/1 inherit;font-family:inherit;
text-decoration:underline;cursor:pointer;padding:0;}
.rp-cap{display:none;}
.rp.list .rp-grid{grid-template-columns:1fr;gap:6px;}
.rp.list .rp-card{align-items:center;gap:10px;padding:8px 12px;}
.rp.list .rp-icon{width:30px;height:30px;font-size:15px;border-radius:8px;}
.rp.list .rp-text{display:flex;flex-wrap:wrap;align-items:baseline;column-gap:12px;row-gap:2px;}
.rp.list .rp-name{font-size:14px;}
.rp.list .rp-detail,.rp.list .rp-rule:not(.approval){display:none;}
.rp.list .rp-cap{display:inline;font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums;}
.rp.list .rp-rule.approval,.rp.list .rp-why{margin-top:0;}
.rp.list .rp-info{position:static;order:5;}
@media(max-width:600px){.rp-views{margin-left:0;}}
.info-btn{margin-top:6px;}
.rp-info{position:absolute;right:10px;bottom:8px;border:0;background:transparent;color:var(--muted);font:600 12px/1 inherit;
font-family:inherit;cursor:pointer;padding:4px 6px;border-radius:6px;text-decoration:none;}
.rp-info:hover{color:var(--dark);background:var(--bg);}
.code-label{display:block;font-size:13px;font-weight:600;margin-bottom:6px;}
/* Four large digit boxes: one input, with the digits spaced over four drawn boxes. */
.code-wrap .code-input{width:290px!important;height:84px!important;padding:0 0 0 18px!important;border:0!important;
border-radius:0!important;background:transparent!important;box-shadow:none!important;outline:none;
font-family:inherit;font-size:44px!important;font-weight:800;line-height:84px;letter-spacing:45px;
text-align:left;font-variant-numeric:tabular-nums;caret-color:#161616;position:relative;z-index:1;}
.code-wrap{position:relative;width:280px;}
.code-wrap i{position:absolute;top:0;width:62px;height:84px;border:2px solid #161616;border-radius:14px;
pointer-events:none;background:#fff;z-index:0;}
.code-wrap i:nth-of-type(1){left:0}.code-wrap i:nth-of-type(2){left:72px}.code-wrap i:nth-of-type(3){left:144px}
.code-wrap i:nth-of-type(4){left:216px}
.checkin-deadline{font-size:14px;margin:0 0 14px;padding:8px 12px;border-radius:12px;background:#fdedb8;}
.code-input:focus{outline:none;box-shadow:0 0 0 5px rgba(0,0,0,.08);}
.checkin-split{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:22px;align-items:start;}
@media(max-width:860px){.checkin-split{grid-template-columns:1fr;}}
.demo-screen{background:#161616;color:#f2ede3;border-radius:24px;padding:22px 24px 20px;text-align:center;}
.ds-tag{display:inline-block;font-size:11px;font-weight:700;letter-spacing:1.5px;text-transform:uppercase;
background:#f6b800;color:#161616;border-radius:999px;padding:4px 10px;margin-bottom:12px;}
.ds-room{font-size:22px;font-weight:800;letter-spacing:-.4px;}
.ds-where{font-size:13px;color:#c9c2b6;margin-bottom:14px;}
.ds-code{display:flex;justify-content:center;gap:8px;}
.ds-code span{width:58px;height:74px;display:grid;place-items:center;font-size:46px;font-weight:800;color:#161616;
border-radius:14px;font-variant-numeric:tabular-nums;background:#f2ede3;}
.ds-code span:nth-child(1){background:#fbd9d4}.ds-code span:nth-child(2){background:#d6def3}
.ds-code span:nth-child(3){background:#fdedb8}.ds-code span:nth-child(4){background:#e4ded2}
.ds-track{height:8px;background:#3a372f;border-radius:99px;margin-top:16px;overflow:hidden;}
.ds-bar{height:100%;background:#e63027;border-radius:99px;transition:width 1s linear;}
.ds-left{margin-top:8px;font-size:13px;font-weight:700;color:#c9c2b6;}
.ds-note{margin:10px 0 0;font-size:12px;color:#9a9285;}
.find-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;}
.find-card{border:1px solid var(--border);border-radius:14px;padding:14px;display:flex;flex-direction:column;justify-content:space-between;}
.find-card.best{border-color:var(--primary);box-shadow:inset 0 0 0 1px var(--primary);}
.cal-more a{font-weight:600;color:var(--dark);text-decoration:none;}
.cal-more a:hover{text-decoration:underline;text-underline-offset:3px;}
/* A "Go to ... →" link: the arrow already says it is a link, like Back links. */
.cal-more a.arrow-link{text-decoration:none;}
.cal-more a.arrow-link:hover{text-decoration:underline;text-underline-offset:3px;}
.myweek{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:8px;}
.myweek .mw-day{border:1px solid var(--border);border-radius:12px;padding:8px;min-height:92px;font-size:12px;}
.myweek .mw-day.today{border-color:var(--primary);box-shadow:inset 0 0 0 1px var(--primary);}
.myweek .mw-day b{display:block;font-size:12px;color:var(--muted);margin-bottom:6px;}
.myweek .mw-item{display:block;border-radius:7px;padding:4px 6px;margin-bottom:4px;font-weight:600;line-height:1.25;}
.myweek .mw-item small{display:block;font-weight:500;opacity:.85;}
.myweek .mw-none{color:var(--muted);}
@media(max-width:760px){.myweek{grid-template-columns:repeat(2,minmax(0,1fr));}}
.wcal-ev.pending{background-image:repeating-linear-gradient(135deg,rgba(255,255,255,.55) 0 5px,transparent 5px 10px);
box-shadow:inset 0 0 0 1.5px currentColor;}
.wcal-ev.blocked{background:repeating-linear-gradient(135deg,#e4ded2 0 6px,#f3efe7 6px 12px)!important;color:#3a372f!important;}
.wcal-ev.over{opacity:.6;}
.wcal-now{position:absolute;left:0;right:0;height:2px;background:#e63027;pointer-events:none;z-index:4;}
.wcal-now::before{content:"";position:absolute;left:-5px;top:-4px;width:10px;height:10px;border-radius:50%;background:#e63027;}
.wcal-legend{display:flex;flex-wrap:wrap;gap:8px 18px;margin-top:14px;font-size:12px;color:var(--muted);}
.wcal-legend i{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-2px;margin-right:6px;}
.cal-bar{display:flex;flex-wrap:wrap;align-items:flex-end;gap:10px;margin-bottom:18px;}
.cal-bar .spacer{flex:1;}
.cal-bar h2{margin:0;font-size:22px;letter-spacing:-.4px;align-self:center;}
.cal-dialog{border:0;border-radius:20px;padding:0;width:min(440px,calc(100vw - 32px));
box-shadow:0 24px 60px rgba(0,0,0,.25);color:var(--dark);}
.cal-dialog::backdrop{background:rgba(20,20,20,.35);}
.cal-dialog .cd-head{padding:20px 22px 12px;display:flex;gap:12px;align-items:flex-start;}
.cal-dialog .cd-swatch{flex:none;width:14px;height:44px;border-radius:5px;}
.cal-dialog h3{margin:0;font-size:19px;letter-spacing:-.3px;}
.cal-dialog .cd-when{color:var(--muted);font-size:14px;margin-top:2px;}
.cal-dialog .cd-close{margin-left:auto;border:0;background:transparent;font-size:22px;line-height:1;cursor:pointer;color:var(--muted);padding:2px 6px;border-radius:8px;}
.cal-dialog .cd-close:hover{background:var(--bg);color:var(--dark);}
.cal-dialog dl{margin:0;padding:4px 22px 6px;display:grid;grid-template-columns:120px 1fr;}
.cal-dialog dt,.cal-dialog dd{margin:0;padding:8px 0;border-top:1px solid var(--border);font-size:14px;}
.cal-dialog dt{color:var(--muted);font-weight:600;font-size:13px;}
.cal-dialog .cd-note{margin:6px 22px 0;font-size:13px;color:var(--muted);}
.cal-dialog .cd-actions{display:flex;flex-wrap:wrap;gap:8px;padding:14px 22px 20px;}
.cal-dialog .cd-actions form{margin:0;}
"""

# ---------------- "Soft Bauhaus" look (the default) ----------------
# Laid over CSS above, so switching back to the classic look (profile
# menu -> "Classic look") just removes this layer. Bauhaus primaries on
# cream paper, rounded soft cards, and a shape for every status (square,
# circle, triangle) so statuses never rely on colour alone.
_T = "[data-theme=bauhaus]"
THEME_CSS = """
T{--paper:#f2ede3;--ink:#161616;--red:#e63027;--blue:#1f4bb8;--yel:#f6b800;
--red-t:#fbd9d4;--blue-t:#d6def3;--yel-t:#fdedb8;--card:#fbf8f2;--line:#e4ded2;
--primary:#161616;--dark:#161616;--muted:#6b665c;--border:#e4ded2;--bg:#f2ede3;--risk:#c8251d;--ok:#1f4bb8;--warn:#a87a00;}
T body{font-family:'Plus Jakarta Sans',-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:var(--paper);}
T .site-header{background:var(--paper);border:0;padding:14px 0 0;}
T .header-inner{background:var(--card);border-radius:999px;padding:8px 8px 8px 22px;max-width:1100px;}
T .brand{display:flex;align-items:center;gap:6px;font-size:17px;}
T .brand-shapes{display:inline-flex;align-items:center;gap:5px;margin-right:6px;}
T .brand-shapes i{display:block;width:15px;height:15px;}
T .brand-shapes i:nth-child(1){border-radius:50%;background:var(--red);}
T .brand-shapes i:nth-child(2){border-radius:3px;background:var(--blue);}
T .brand-shapes i:nth-child(3){width:17px;background:var(--yel);clip-path:polygon(50% 0,100% 100%,0 100%);}
T .nav-link{padding:9px 16px;font-weight:500;}
T .nav-link:hover{background:var(--paper);}
T .nav-link.active{background:var(--ink);color:#fff;}
T .nav-menu{background:var(--card);border-color:var(--line);border-radius:18px;}
T .nav-item:hover,T .nav-item:focus-visible{background:var(--paper);}
T .nav-item[aria-current=page]{color:var(--red);}
T .page-header{background:transparent;border:0;padding:30px 0 6px;}
T .page-header h1{font-size:40px;font-weight:800;letter-spacing:-1.5px;line-height:1.05;}
T .page-header .muted{font-size:16px;}
T .page-header .actions{margin:18px 0 0;}
T .page-header.hero{padding-top:22px;}
T .page-header.hero .section-wrap{position:relative;overflow:hidden;background:var(--ink);color:#fff;border-radius:28px;
padding:34px 36px 32px;max-width:1100px;}
T .page-header.hero h1{font-size:50px;max-width:620px;position:relative;}
T .page-header.hero .muted{color:#c9c2b6;position:relative;max-width:520px;}
T .page-header.hero .actions{position:relative;}
T .page-header.hero .btn-ghost{background:rgba(255,255,255,.12);border-color:transparent;color:#fff;}
T .hero-art{display:block;}
T .hero-art i{position:absolute;display:block;}
T .hero-art i:nth-child(1){right:-70px;bottom:-110px;width:300px;height:300px;border-radius:50%;background:var(--red);}
T .hero-art i:nth-child(2){right:170px;top:-56px;width:120px;height:120px;border-radius:50%;background:var(--blue);}
T .hero-art i:nth-child(3){right:70px;top:46px;width:70px;height:60px;background:var(--yel);clip-path:polygon(50% 0,100% 100%,0 100%);}
@media(max-width:760px){T .hero-art{display:none;} T .page-header.hero h1{font-size:36px;}}
T .section-padding{padding:22px 0 56px;}
T .site-footer{background:transparent;border:0;}
T .card{background:var(--card);border:0;border-radius:28px;}
T .card-head{border:0;padding:22px 24px 6px;}
T .card-head h3{font-size:19px;font-weight:800;letter-spacing:-.3px;}
T .card-body{padding:16px 24px 24px;}
T .card-body.flush{padding:6px 10px 12px;}
T .stat{position:relative;border:0;border-radius:24px;padding:18px 20px;background:var(--card);min-height:118px;}
T .stats-row>.stat:nth-child(4n+1){background:var(--red-t);}
T .stats-row>.stat:nth-child(4n+2){background:var(--blue-t);}
T .stats-row>.stat:nth-child(4n+3){background:var(--yel-t);}
T .stats-row>.stat:nth-child(4n+4){background:var(--card);box-shadow:inset 0 0 0 1px var(--line);}
T .stat .number{font-size:40px;letter-spacing:-1.5px;margin-top:14px;}
T .stat .label{color:#4c4840;padding-right:24px;}
T .stat .note{color:#4c4840;}
T .stat .note.up{color:var(--blue);} T .stat .note.down{color:var(--risk);}
T .stat.warn .number{color:var(--ink);}
T a.stat:hover{box-shadow:0 0 0 2px var(--ink);}
T .card .stats-row .stat{min-height:108px;}
T th{background:transparent;color:#8a8377;border-bottom:1px solid var(--line);}
T td{border-bottom:1px solid var(--line);}
T tr:hover{background:transparent;}
T tbody tr:nth-child(even) td{background:rgba(242,237,227,.55);}
T .badge{display:inline-flex;align-items:center;gap:6px;padding:4px 11px;font-weight:700;}
T .badge.confirmed{background:var(--blue-t);color:#14317a;}
T .badge.cancelled,T .badge.declined,T .badge.no_show{background:var(--red-t);color:#97180f;}
T .badge.pending{background:var(--yel-t);color:#6b4f00;}
T .badge.completed,T .badge.inactive,T .badge.blocked{background:#e4ded2;color:#3a372f;}
/* Status tags are just the word on its colour, with no shape in front (everywhere). */
T .btn{border-radius:999px;padding:10px 18px;font-weight:700;}
T .btn-sm{padding:6px 13px;}
T .btn-primary{background:var(--yel);color:var(--ink);}
T .btn-primary:hover{background:#ffc61a;}
T .btn-ghost{background:var(--card);border-color:var(--line);}
T .btn-ghost:hover{border-color:#c9c0ae;}
T .btn-danger{background:var(--card);border-color:#f2b9b2;color:var(--risk);}
T .alert{border-radius:18px;padding:14px 18px;}
T .alert.info{background:var(--blue-t);border-color:transparent;color:#14317a;}
T .alert.ok{background:#e4ded2;border-color:transparent;color:var(--ink);}
T .alert.error{background:var(--red-t);border-color:transparent;color:#8a160f;}
T .alert.warn{background:var(--yel-t);border-color:transparent;color:#5c4400;}
T .field input,T .field select,T .field textarea,T .dp-trigger{background:var(--card);border-color:var(--line);border-radius:14px;}
T .field input:focus,T .field select:focus,T .field textarea:focus,T .dp-trigger:focus-visible,T .dp-trigger[aria-expanded=true]{border-color:var(--ink);box-shadow:0 0 0 4px rgba(22,22,22,.1);}
/* Tick boxes and radio buttons, everywhere: no grey box when clicked; a clear ring only for keyboard users. */
input[type=checkbox]:focus,input[type=radio]:focus,T .field input[type=checkbox]:focus,T .field input[type=radio]:focus{box-shadow:none;outline:none;}
input[type=checkbox]:focus-visible,input[type=radio]:focus-visible,T .field input[type=checkbox]:focus-visible,T .field input[type=radio]:focus-visible{outline:2px solid #161616;outline-offset:2px;box-shadow:none;}
T .dp-pop{background:var(--card);border-color:var(--line);border-radius:22px;}
T .dp-day.today{box-shadow:inset 0 0 0 1.5px var(--red);color:var(--red);}
T .dp-day.sel,T .dp-day.sel:hover{background:var(--primary);color:#fff;font-weight:700;box-shadow:none;}
T .dp-time{background:var(--card);border-color:var(--line);}
T .dp-time.sel,T .dp-time.sel:hover,T .dp-time.sel:disabled{background:var(--primary);border-color:var(--primary);color:#fff;}
T .dp-foot button{color:var(--ink);}
T .chip{background:var(--card);border-color:var(--line);}
T .chip[aria-pressed=true],T .chip[aria-current=true]{background:var(--ink);border-color:var(--ink);color:#fff;}
T .rp-card{background:var(--card);border-color:var(--line);border-radius:18px;}
T .rp-card:has(input:checked){border-color:var(--ink);background:var(--yel-t);box-shadow:inset 0 0 0 1px var(--ink);}
T .rp-card:has(input:checked) .rp-icon{background:var(--card);}
T .rp-icon{background:var(--paper);border-radius:12px;}
T .rp-state{background:var(--blue-t);color:#14317a;}
T .rp-card.taken{background:#efe9de;}
T .rp-card.taken .rp-state{background:#e4ded2;color:var(--muted);}
T .rp-rule.approval{color:#97180f;}
T .col-bar{background:var(--blue);border-radius:10px 10px 0 0;max-width:42px;}
T .col.soft .col-bar{background:#a9b8e3;}
T .col.zero .col-bar{background:var(--line);}
T .cols-grid i{border-top-color:#ebe5d9;}
T .chart-note .key{background:#a9b8e3;}
T .col-tip{background:var(--ink);}
T .hbar-track{background:#ece6da;border-radius:0 8px 8px 0;height:16px;}
T .hbar-fill{background:var(--blue);border-radius:0 8px 8px 0;}
T .hbars>.hbar-row.top .hbar-fill{background:var(--red);}
T a.hbar-row:hover .hbar-label{color:var(--blue);}
T .slot{background:var(--red-t);color:#97180f;border-radius:999px;padding:4px 10px;}
T .slot.free{background:var(--blue-t);color:#14317a;}
T .slot.blocked{background:#e4ded2;color:#3a372f;}
T .profile>summary{background:var(--paper);border-color:transparent;}
T .profile>summary:focus-visible,T .profile[open]>summary{border-color:var(--ink);box-shadow:none;}
T .avatar{background:var(--red);}

T .profile-menu{background:var(--card);border-color:var(--line);border-radius:22px;}
T .role-tag.staff{background:var(--blue-t);color:#14317a;}
T .role-tag.admin{background:var(--ink);}
T .insight{background:var(--paper);border:0;border-radius:18px;}
T .insight.up .mark{background:var(--blue-t);color:var(--blue);}
T .insight.down .mark{background:var(--red-t);color:var(--red);}
T .listing{background:var(--paper);border:0;border-radius:22px;}
T .listing .price{color:var(--red);}
T .empty .icon{filter:grayscale(1);opacity:.5;}
T .back-link:hover{color:var(--red);}
T .held{background:var(--paper);border-radius:12px;padding:6px 10px;}
T .wcal-day{border-left-color:var(--line);background-image:linear-gradient(to bottom,var(--line) 1px,transparent 1px);}
T .wcal-dh{border-bottom-color:var(--line);}
T .wcal-dh.today b{background:var(--red);}
T .wcal-ev{border-radius:8px;}
T .mc-next{background:var(--paper);border-radius:16px;}
T .mc-col,T .mc-cell{border-color:transparent;background:var(--paper);border-radius:16px;}
T .mc-col.weekend,T .mc-cell.weekend{background:#ebe5d9;}
T .mc-item{background:var(--card);border-color:var(--line);}
T .mc-cell.heat1{background:#e0e6f4;} T .mc-cell.heat2{background:var(--blue-t);} T .mc-cell.heat3{background:#a9b8e3;}
T .mc-cell.heat4{background:#7f96d4;}
T .book-card{border-radius:28px;}
T .bl-row,T .book-room{background:var(--paper);border-color:transparent;border-radius:18px;}
T .bl-row.best{background:var(--yel-t);box-shadow:inset 0 0 0 2px var(--ink);}
T .rp-input{background:var(--card);border-color:var(--line);border-radius:999px;}
T .rp-views{background:var(--card);border-color:var(--line);}
T .rp-view[aria-pressed=true]{background:var(--ink);}
T .rp-more{border-color:var(--line);border-radius:14px;}
T .ri-panel{background:var(--card);border-radius:28px 0 0 28px;}
T .ri-icon,T .ri-chip{background:var(--paper);border-color:var(--line);}
T .ri-facts dt,T .ri-facts dd,T .ri-today li{border-top-color:var(--line);}
T .wcal-adl,T .wcal-ad{border-color:var(--line);}
T .cal-toggle{background:var(--card);border-color:var(--line);}
T .cal-toggle a[aria-current=true]{background:var(--ink);}
T .myweek .mw-day{background:var(--paper);border:0;border-radius:16px;}
T .find-card{background:var(--paper);border:0;border-radius:20px;}
T .find-card.best{background:var(--yel-t);box-shadow:inset 0 0 0 2px var(--ink);}
T .myweek .mw-day.today{box-shadow:inset 0 0 0 2px var(--red);}
T .cal-dialog{background:var(--card);border-radius:26px;}
T .cal-dialog dt,T .cal-dialog dd{border-top-color:var(--line);}
""".replace("T ", _T + " ").replace("T{", _T + "{")

# One look only (dark mode and the classic look were removed to keep a
# single design to perfect and check).



# ---------------- Date and time pickers (small progressive enhancement) ----------------
# Any <input type="date"> or <input type="time"> inside a .field is upgraded to
# a styled pop-up. Without JavaScript the browser's native inputs still work.
PICKER_JS = r"""
(function () {
  var MONTHS = ['January','February','March','April','May','June','July',
                'August','September','October','November','December'];
  var DOW = ['Mo','Tu','We','Th','Fr','Sa','Su'];
  var SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">';
  var CAL = SVG + '<rect x="3" y="4" width="18" height="18" rx="3"/><path d="M16 2v4M8 2v4M3 10h18"/></svg>';
  var CLOCK = SVG + '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>';
  var PREV = SVG.replace('"18" height="18"', '"16" height="16"') + '<path d="m15 18-6-6 6-6"/></svg>';
  var NEXT = SVG.replace('"18" height="18"', '"16" height="16"') + '<path d="m9 18 6-6-6-6"/></svg>';

  function iso(d) {
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function parse(s) {
    var p = s.split('-').map(Number);
    return new Date(p[0], p[1] - 1, p[2]);
  }
  function pretty(d) {
    return d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
  }
  function mins(t) { var p = t.split(':').map(Number); return p[0] * 60 + p[1]; }
  function hhmm(m) { return String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0'); }
  function shown(t) { return t; }
  function el(tag, cls, html) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html !== undefined) e.innerHTML = html;
    if (tag === 'button') e.type = 'button';
    return e;
  }

  // Shared shell: swaps the input for a trigger button plus a floating pop-up.
  // describe() -> text shown on the trigger; paint(api) fills the pop-up.
  function attach(input, icon, describe, paint, beforeOpen) {
    var labelText = (input.labels && input.labels[0]) ? input.labels[0].textContent
                    : (input.getAttribute('aria-label') || 'Value');
    if (input.tagName === 'SELECT') input.hidden = true; else input.type = 'hidden';
    var wrap = el('div', 'dp');
    var btn = el('button', 'dp-trigger');
    btn.setAttribute('aria-haspopup', 'dialog');
    btn.setAttribute('aria-expanded', 'false');
    var pop = el('div', 'dp-pop');
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-label', 'Choose ' + labelText.toLowerCase());
    pop.hidden = true;
    input.after(wrap);
    wrap.append(btn, pop);
    input.dataset.enhanced = '1';
    // Filter boxes (outside forms) keep their smaller, rounder look.
    if (input.classList.contains('rp-input')) wrap.classList.add('dp-compact');

    function paintTrigger() {
      btn.innerHTML = '<span>' + describe() + '</span>' + icon;
      btn.setAttribute('aria-label', labelText + ': ' + describe());
    }
    function place() {
      var r = btn.getBoundingClientRect();
      var w = pop.offsetWidth, h = pop.offsetHeight;
      var left = Math.min(r.left, window.innerWidth - w - 12);
      var top = r.bottom + 8;
      if (top + h > window.innerHeight - 12) {
        top = (r.top - h - 8 > 12) ? r.top - h - 8 : Math.max(12, window.innerHeight - h - 12);
      }
      pop.style.left = Math.max(12, left) + 'px';
      pop.style.top = top + 'px';
    }
    function close() {
      pop.hidden = true;
      btn.setAttribute('aria-expanded', 'false');
    }
    function open() {
      if (beforeOpen) beforeOpen();
      paint(api);
      pop.hidden = false;
      btn.setAttribute('aria-expanded', 'true');
      place();
      var s = pop.querySelector('.sel') || pop.querySelector('.today') || pop.querySelector('button:not(:disabled)');
      if (s) { s.focus({ preventScroll: true }); s.scrollIntoView({ block: 'nearest' }); }
    }
    var api = {
      pop: pop, label: labelText, place: place,
      commit: function (value) {
        input.value = value;
        input.dispatchEvent(new Event('change', { bubbles: true }));
        paintTrigger();
        close();
        btn.focus();
      }
    };

    btn.onclick = function () { pop.hidden ? open() : close(); };
    document.addEventListener('mousedown', function (e) {
      if (!pop.hidden && !wrap.contains(e.target)) close();
    });
    wrap.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !pop.hidden) { close(); btn.focus(); }
    });
    window.addEventListener('scroll', function (e) {
      if (!pop.hidden && !pop.contains(e.target)) place();
    }, true);
    window.addEventListener('resize', function () { if (!pop.hidden) place(); });
    input.addEventListener('change', paintTrigger);
    paintTrigger();
  }

  // Drop-down lists: the same pop-up as the date and time pickers instead of the
  // browser's grey menu. The real <select> stays (hidden), so forms work as before.
  var CHEVRON = SVG.replace('"18" height="18"', '"16" height="16"') + '<path d="m6 9 6 6 6-6"/></svg>';
  function enhanceSelect(select) {
    function current() { var o = select.options[select.selectedIndex]; return o ? o.textContent : 'Choose'; }
    function paint(api) {
      var pop = api.pop;
      pop.innerHTML = '';
      pop.classList.add('dp-pop-list');
      pop.style.width = Math.max(240, select.nextElementSibling.offsetWidth) + 'px';
      var list = el('div', 'dp-options');
      function option(o) {
        var b = el('button', 'dp-option' + (o.selected ? ' sel' : ''));
        b.textContent = o.textContent;
        b.dataset.value = o.value;
        b.dataset.search = o.textContent.toLowerCase() + ' ' + ((o.parentNode.label || '') + '').toLowerCase();
        b.setAttribute('role', 'option');
        b.setAttribute('aria-selected', o.selected ? 'true' : 'false');
        return b;
      }
      // Options grouped under a heading (e.g. rooms by building) keep their headings.
      Array.prototype.forEach.call(select.children, function (c) {
        if (c.tagName === 'OPTGROUP') {
          var g = el('div', 'dp-group');
          g.append(el('div', 'dp-group-head', c.label));
          Array.prototype.forEach.call(c.children, function (o) { g.append(option(o)); });
          list.append(g);
        } else if (c.tagName === 'OPTION') {
          list.append(option(c));
        }
      });
      // A long list gets a search box at the top.
      if (select.options.length > 12) {
        var find = el('input', 'dp-find');
        find.type = 'search'; find.placeholder = 'Search…';
        find.setAttribute('aria-label', 'Search ' + api.label.toLowerCase());
        find.oninput = function () {
          var q = find.value.trim().toLowerCase();
          list.querySelectorAll('.dp-option').forEach(function (b) { b.hidden = q && b.dataset.search.indexOf(q) === -1; });
          list.querySelectorAll('.dp-group').forEach(function (g) { g.hidden = !g.querySelector('.dp-option:not([hidden])'); });
        };
        find.onkeydown = function (e) {
          if (e.key === 'ArrowDown') { e.preventDefault(); var f = list.querySelector('.dp-option:not([hidden])'); if (f) f.focus(); }
          if (e.key === 'Enter') e.preventDefault();
        };
        pop.append(find);
        setTimeout(function () { find.focus(); }, 0);
      }
      list.onclick = function (e) {
        var b = e.target.closest('.dp-option');
        if (b) api.commit(b.dataset.value);
      };
      list.onkeydown = function (e) {
        if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
        e.preventDefault();
        var all = Array.prototype.slice.call(list.querySelectorAll('.dp-option:not([hidden])'));
        var i = all.indexOf(document.activeElement) + (e.key === 'ArrowDown' ? 1 : -1);
        if (all[i]) all[i].focus();
      };
      pop.append(list);
    }
    attach(select, CHEVRON, current, paint);
  }

  function enhanceDate(input) {
    var min = input.min ? parse(input.min) : null;
    var today = new Date(); today.setHours(0, 0, 0, 0);
    var view;
    function sel() { return input.value ? parse(input.value) : today; }

    function paint(api) {
      var pop = api.pop, chosen = sel();
      pop.innerHTML = '';
      var head = el('div', 'dp-head');
      head.append(el('div', 'dp-title', MONTHS[view.getMonth()] + ' ' + view.getFullYear()));
      var nav = el('div', 'dp-nav');
      var prev = el('button', '', PREV); prev.setAttribute('aria-label', 'Previous month');
      var next = el('button', '', NEXT); next.setAttribute('aria-label', 'Next month');
      prev.onclick = function () { view = new Date(view.getFullYear(), view.getMonth() - 1, 1); paint(api); api.place(); };
      next.onclick = function () { view = new Date(view.getFullYear(), view.getMonth() + 1, 1); paint(api); api.place(); };
      nav.append(prev, next); head.append(nav); pop.append(head);

      var grid = el('div', 'dp-grid');
      DOW.forEach(function (d) { grid.append(el('div', 'dp-dow', d)); });
      var offset = (view.getDay() + 6) % 7;                 // Monday first
      var start = new Date(view.getFullYear(), view.getMonth(), 1 - offset);
      var daysInMonth = new Date(view.getFullYear(), view.getMonth() + 1, 0).getDate();
      var cells = Math.ceil((offset + daysInMonth) / 7) * 7;   // only the weeks this month needs
      for (var i = 0; i < cells; i++) {
        var d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
        var cls = 'dp-day';
        if (d.getMonth() !== view.getMonth()) cls += ' out';
        if (iso(d) === iso(today)) cls += ' today';
        if (iso(d) === iso(chosen)) cls += ' sel';
        var b = el('button', cls, String(d.getDate()));
        b.dataset.date = iso(d);
        b.setAttribute('aria-label', pretty(d));
        if (min && d < min) b.disabled = true;
        grid.append(b);
      }
      grid.onclick = function (e) {
        var t = e.target.closest('.dp-day');
        if (t && !t.disabled) api.commit(t.dataset.date);
      };
      pop.append(grid);

      var foot = el('div', 'dp-foot');
      var tb = el('button', '', 'Today');
      tb.onclick = function () { api.commit(iso(today)); };
      foot.append(tb); pop.append(foot);
    }

    attach(input, CAL, function () { return input.value ? pretty(sel()) : 'Any date'; }, paint, function () {
      var c = sel();
      view = new Date(c.getFullYear(), c.getMonth(), 1);
    });
  }

  function enhanceTime(input) {
    var lo = input.min ? mins(input.min) : 0;
    var hi = input.max ? mins(input.max) : 23 * 60 + 30;
    var step = input.step ? Math.max(5, Math.round(Number(input.step) / 60)) : 30;
    // data-after="other_field_id": times at or before that field's value are unavailable
    var after = input.dataset.after ? document.getElementById(input.dataset.after) : null;
    // data-future-on="date_field_id": when that date is today, times already gone are unavailable
    var dateField = input.dataset.futureOn ? document.getElementById(input.dataset.futureOn) : null;
    function nowFloor() {
      if (!dateField || dateField.value !== iso(new Date())) return -1;
      var n = new Date();
      return n.getHours() * 60 + n.getMinutes();
    }

    function paint(api) {
      var pop = api.pop;
      pop.innerHTML = '';
      var head = el('div', 'dp-head');
      head.append(el('div', 'dp-title', api.label));
      head.append(el('div', 'dp-hint', shown(hhmm(lo)) + ' to ' + shown(hhmm(hi))));
      pop.append(head);
      var grid = el('div', 'dp-times');
      var floor = (after && after.value) ? mins(after.value) : -1;
      var gone = nowFloor();
      for (var m = lo; m <= hi; m += step) {
        var t = hhmm(m);
        var b = el('button', 'dp-time' + (t === input.value ? ' sel' : ''), shown(t));
        b.dataset.time = t;
        if (m <= floor || m < gone) b.disabled = true;
        grid.append(b);
      }
      grid.onclick = function (e) {
        var t = e.target.closest('.dp-time');
        if (t && !t.disabled) api.commit(t.dataset.time);
      };
      pop.append(grid);
    }

    attach(input, CLOCK, function () { return input.value ? shown(input.value) : 'Select time'; }, paint);

    // Switching the date to today: move a start time that has already gone to the next free slot.
    if (dateField) {
      dateField.addEventListener('change', function () {
        var gone = nowFloor();
        if (gone < 0 || !input.value || mins(input.value) >= gone) return;
        var next = Math.ceil(gone / step) * step;
        if (next > hi) return;                 // nothing left today; the server explains on submit
        input.value = hhmm(next);
        input.dispatchEvent(new Event('change', { bubbles: true }));
      });
    }

    // Keep the pair valid: if the earlier field moves past this one, push this one on.
    if (after) {
      after.addEventListener('change', function () {
        if (input.value && after.value && mins(input.value) <= mins(after.value)) {
          var next = Math.min(mins(after.value) + 2 * step, hi);
          if (next <= mins(after.value)) next = hi;
          input.value = hhmm(next);
          input.dispatchEvent(new Event('change', { bubbles: true }));
        }
      });
    }
  }

  // Every date box, time box and drop-down in the app gets the matching pop-up.
  // Parts of a page redrawn later (the dashboard calendar) call this again.
  window.cbEnhance = function (root) {
    root = root || document;
    root.querySelectorAll('.field input[type=date]').forEach(function (x) { if (!x.dataset.enhanced) enhanceDate(x); });
    root.querySelectorAll('.field input[type=time]').forEach(function (x) { if (!x.dataset.enhanced) enhanceTime(x); });
    root.querySelectorAll('select:not([data-plain])').forEach(function (x) { if (!x.dataset.enhanced) enhanceSelect(x); });
  };
  document.addEventListener('DOMContentLoaded', function () { window.cbEnhance(document); });
})();
"""

# ---------------- Busiest times: change the period without reloading ----------------
# The period and day buttons are ordinary links, so they work without
# JavaScript (the page reloads). With it, only the chart card is swapped.
BUSIEST_JS = r"""
document.addEventListener('click', function (e) {
  var link = e.target.closest('#busiest a.chip');
  if (!link || !link.dataset.fragment) return;
  e.preventDefault();
  var card = document.getElementById('busiest');
  card.classList.add('loading');
  fetch(link.dataset.fragment, { headers: { Accept: 'text/html' } })
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
    .then(function (html) {
      card.outerHTML = html;
      history.replaceState(null, '', link.getAttribute('href'));
    })
    .catch(function () { window.location = link.href; });   // fall back to a normal page load
});
"""

# ---------------- Profile menu ----------------
# Closes the profile drop-down when you click elsewhere or press Escape.
MENU_JS = r"""
// Phones: the Menu button shows and hides the links.
document.addEventListener('click', function (e) {
  var t = e.target.closest('.menu-toggle');
  if (!t) return;
  var header = t.closest('.site-header'), open = !header.classList.contains('nav-open');
  header.classList.toggle('nav-open', open);
  t.setAttribute('aria-expanded', String(open));
  t.textContent = open ? '✕ Close' : '☰ Menu';
});
// Waitlist offers: count down to the second; at zero, say it has passed on.
setInterval(function () {
  document.querySelectorAll('[data-countdown]').forEach(function (el) {
    var s = Number(el.dataset.countdown) - 1;
    el.dataset.countdown = String(Math.max(s, 0));
    el.textContent = Math.floor(Math.max(s, 0) / 60) + ':' + String(Math.max(s, 0) % 60).padStart(2, '0');
    if (s <= 0) {
      var box = el.closest('.offer');
      if (box) {
        var a = box.querySelector('.offer-actions'), g = box.querySelector('.offer-gone');
        if (a) a.hidden = true;
        if (g) g.hidden = false;
      }
      el.removeAttribute('data-countdown');
    }
  });
}, 1000);
// Check in: send the code as soon as the 4th digit is typed.
document.addEventListener('input', function (e) {
  var box = e.target;
  if (!box.matches || !box.matches('[data-autosubmit]')) return;
  box.value = box.value.replace(/[^0-9]/g, '').slice(0, 4);
  if (box.value.length === 4 && !box.dataset.sent) { box.dataset.sent = '1'; box.form.submit(); }
});
document.addEventListener('click', function (e) {
  document.querySelectorAll('details.profile[open], details.nav-group[open]').forEach(function (d) {
    if (!d.contains(e.target)) d.removeAttribute('open');
  });
});
document.addEventListener('keydown', function (e) {
  if (e.key !== 'Escape') return;
  document.querySelectorAll('details.profile[open], details.nav-group[open]').forEach(function (d) {
    d.removeAttribute('open');
    d.querySelector('summary').focus();
  });
});
"""


# ---------------- Resource chooser on the booking form ----------------
# Filters the cards by type and, whenever the date or times change, asks
# the server which resources are taken and greys those out. Without
# JavaScript the cards are plain radio buttons and the server still
# refuses a double booking.
RESOURCE_JS = r"""
document.addEventListener('DOMContentLoaded', function () {
  var rp = document.querySelector('.rp');
  if (!rp) return;
  var cards = Array.prototype.slice.call(rp.querySelectorAll('.rp-card'));
  var groups = Array.prototype.slice.call(rp.querySelectorAll('.rp-group'));
  var chips = Array.prototype.slice.call(rp.querySelectorAll('.chip'));
  var summary = rp.querySelector('.rp-summary');
  var form = rp.closest('form');
  var fields = ['booking_date', 'start_time', 'end_time'].map(function (n) { return form.elements[n]; });

  function count() {
    var free = 0;
    groups.forEach(function (g) {
      var all = g.querySelectorAll('.rp-card').length;
      var open = g.querySelectorAll('.rp-card:not(.taken)').length;
      free += open;
      g.querySelector('.count').textContent = open + ' of ' + all + ' free';
    });
    summary.textContent = free + ' of ' + cards.length + ' free at this time';
    apply();
  }

  // ---- search, filters, layout and short groups ----
  var GROUP_LIMIT = 6;
  var tools = rp.querySelector('.rp-tools');
  var search = rp.querySelector('.rp-search'), building = rp.querySelector('.rp-building');
  var people = rp.querySelector('.rp-people'), freeOnly = rp.querySelector('.rp-freeonly');
  var hiddenBox = rp.querySelector('.rp-hidden'), noMatch = rp.querySelector('.rp-nomatch');
  var state = { type: '', expanded: {} };
  function apply() {
    var q = (search.value || '').trim().toLowerCase();
    var b = building.value, n = Number(people.value) || 0, onlyFree = freeOnly.checked;
    var hiddenTaken = 0, shown = 0;
    groups.forEach(function (g) {
      var visible = [];
      g.querySelectorAll('.rp-card').forEach(function (c) {
        var chosen = c.querySelector('input').checked;
        var ok = (!state.type || state.type === g.dataset.type) &&
                 (!q || c.dataset.search.indexOf(q) !== -1) &&
                 (!b || c.dataset.building === b) &&
                 (!n || Number(c.dataset.capacity) >= n);
        if (ok && onlyFree && c.classList.contains('taken')) { hiddenTaken++; ok = false; }
        if (chosen) ok = true;                          // never hide what you picked
        c.hidden = !ok;
        if (ok) visible.push(c);
      });
      var limit = (state.expanded[g.dataset.type] || q || state.type) ? Infinity : GROUP_LIMIT;
      visible.forEach(function (c, i) { if (i >= limit && !c.querySelector('input').checked) c.hidden = true; });
      var more = g.querySelector('.rp-more');
      more.hidden = visible.length <= limit;
      more.textContent = 'Show all ' + visible.length + ' ' + g.dataset.type.toLowerCase() + 's';
      g.hidden = visible.length === 0;
      shown += visible.length;
    });
    hiddenBox.hidden = !(onlyFree && hiddenTaken);
    hiddenBox.querySelector('.rp-hidden-text').textContent =
      hiddenTaken + (hiddenTaken === 1 ? ' resource is' : ' resources are') + ' booked or closed at this time and hidden. ';
    noMatch.hidden = shown > 0;
  }
  [search, building, people, freeOnly].forEach(function (el) {
    el.addEventListener('input', apply); el.addEventListener('change', apply);
  });
  rp.querySelectorAll('.rp-more').forEach(function (btn) {
    btn.addEventListener('click', function () {
      state.expanded[btn.closest('.rp-group').dataset.type] = true; apply();
    });
  });
  hiddenBox.querySelector('.rp-showtaken').addEventListener('click', function () { freeOnly.checked = false; apply(); });
  // Keep Enter in the search box from submitting the booking form.
  search.addEventListener('keydown', function (e) { if (e.key === 'Enter') e.preventDefault(); });

  // List (compact) or Cards (the earlier layout); remembered in this browser.
  var views = rp.querySelectorAll('.rp-view');
  function setView(v) {
    rp.classList.toggle('list', v === 'list');
    views.forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.view === v)); });
    try { localStorage.setItem('rpView', v); } catch (e) {}
  }
  views.forEach(function (b) { b.addEventListener('click', function () { setView(b.dataset.view); }); });
  try { setView(localStorage.getItem('rpView') || 'list'); } catch (e) { setView('list'); }
  tools.hidden = false;

  // Each card carries its resource's opening hours and longest booking
  // (data-open, data-close, data-max), so times that break them grey it out.
  function mins(t) { var p = (t || '').split(':'); return Number(p[0]) * 60 + Number(p[1]); }
  function problem(c) {
    if (!c.dataset.open) return '';
    var s = fields[1].value, e = fields[2].value;
    if (!s || !e) return '';
    var a = mins(s), b = e === '00:00' ? 1440 : mins(e);
    if (b <= a) return '';
    if (a < mins(c.dataset.open) || b > mins(c.dataset.close)) return 'Closed';
    if (b - a > Number(c.dataset.max) * 60) return 'Max ' + c.dataset.max + ' hr' + (c.dataset.max === '1' ? '' : 's');
    return '';
  }

  function mark(taken, blocked) {
    blocked = blocked || {};
    cards.forEach(function (c) {
      var input = c.querySelector('input');
      var isTaken = taken.indexOf(Number(input.value)) !== -1;
      var reason = blocked[input.value];
      var why = reason ? 'Unavailable' : isTaken ? 'Booked' : problem(c);
      c.querySelector('.rp-state').title = reason || '';
      c.querySelector('.rp-why').textContent = reason ? 'Out of use: ' + reason : '';
      c.classList.toggle('taken', !!why);
      input.disabled = !!why;
      if (why) input.checked = false;
      c.querySelector('.rp-state').textContent = why || 'Free';
    });
    count();
    needsApproval(lastMine);
  }

  // Already holding something at this time? Then this is a request, not a booking.
  // ...or chosen a resource that belongs to another department.
  var notice = document.getElementById('overlap-notice');
  var deptNotice = document.getElementById('dept-notice');
  var submit = document.getElementById('submit-booking');
  var purpose = form.elements['purpose'];
  var lastMine = notice && !notice.hidden ? [notice.querySelector('.overlap-list').textContent] : [];
  function needsApproval(mineNow) {
    lastMine = mineNow;
    var chosen = rp.querySelector('.rp-card input:checked');
    var otherDept = !!(chosen && chosen.closest('.rp-card').dataset.approval);
    var yes = mineNow.length > 0 || otherDept;
    if (notice) {
      notice.hidden = mineNow.length === 0;
      notice.querySelector('.overlap-list').textContent = mineNow.join(', ');
    }
    if (deptNotice) deptNotice.hidden = !otherDept || mineNow.length > 0;
    if (submit) submit.textContent = yes ? 'Request booking' : 'Confirm booking';
    if (purpose) purpose.required = yes;
  }
  cards.forEach(function (c) {
    c.querySelector('input').addEventListener('change', function () { needsApproval(lastMine); });
  });

  var latest = 0;
  function refresh() {
    var q = new URLSearchParams();
    fields.forEach(function (f) { q.set(f.name, f.value); });
    if (form.dataset.exclude) q.set('exclude', form.dataset.exclude);   // editing: ignore this booking
    var mine = ++latest;
    fetch('/bookings/taken?' + q.toString(), { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data || mine === undefined || mine !== latest) return;
        mark(data.booked, data.blocked);
        needsApproval(data.mine || []);
      })
      .catch(function () {});   // offline: the server still checks on submit
  }
  fields.forEach(function (f) { if (f) f.addEventListener('change', refresh); });
  needsApproval(lastMine);

  rp.querySelector('.rp-chips').hidden = false;
  chips.forEach(function (chip) {
    chip.addEventListener('click', function () {
      chips.forEach(function (c) { c.setAttribute('aria-pressed', String(c === chip)); });
      state.type = chip.dataset.type;
      apply();
    });
  });
  apply();
});
"""


def _icon(path, size=18):
    return NotStr(
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{path}</svg>'
    )


ICON_CHEVRON = '<path d="m6 9 6 6 6-6"/>'
ICON_HELP = '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.7M12 17h.01"/>'
ICON_MOON = '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>'
ICON_SUN = ('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4'
            'M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>')
ICON_PALETTE = ('<circle cx="13.5" cy="6.5" r="1.5"/><circle cx="17.5" cy="10.5" r="1.5"/><circle cx="8.5" cy="7.5" r="1.5"/>'
                '<circle cx="6.5" cy="12.5" r="1.5"/><path d="M12 2a10 10 0 0 0 0 20c1.1 0 2-.9 2-2 0-.5-.2-1-.5-1.3-.3-.4-.5-.8-.5-1.3 '
                '0-1.1.9-2 2-2h2.4A5.6 5.6 0 0 0 22 9.8C22 5.5 17.5 2 12 2z"/>')
ICON_CALENDAR = '<rect x="3" y="4" width="18" height="18" rx="3"/><path d="M16 2v4M8 2v4M3 10h18"/>'
ICON_USER = '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>'
ICON_KEY = '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M17 6l3 3M14 9l2 2"/>'
ICON_SIGN_OUT = '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>'


def initials(user):
    return ((user.get("first_name") or "?")[:1] + (user.get("last_name") or "")[:1]).upper()


def ProfileMenu(user):
    """Top-right corner: a 'Sign in' button for visitors, or the signed-in
    person's avatar and name with a drop-down menu."""
    if not user:
        return Div(A("Sign in", href="/signin", cls="btn btn-primary btn-sm"), cls="profile-slot")
    full_name = f'{user["first_name"]} {user["last_name"]}'
    return Div(
        Details(
            Summary(
                Span(initials(user), cls="avatar"),
                Span(user["first_name"], cls="profile-name"),
                _icon(ICON_CHEVRON, 16),
                aria_label=f"Account menu for {full_name}",
            ),
            Div(
                Div(
                    Span(initials(user), cls="avatar lg"),
                    Div(
                        Div(full_name, cls="who-name"),
                        Div(user["email"], cls="who-sub"),
                        Span(user["role"].title(), cls=f'role-tag {user["role"]}'),
                        cls="who",
                    ),
                    cls="profile-head",
                ),
                # My bookings is not repeated here: it is already in the Bookings menu in the top bar.
                A(_icon(ICON_USER), "Account", href="/account", cls="menu-item"),
                A(_icon(ICON_KEY), "Change password", href="/account/password", cls="menu-item"),
                A(_icon(ICON_HELP), "Help and privacy", href="/help", cls="menu-item"),
                Div(cls="menu-sep"),
                Form(Button(_icon(ICON_SIGN_OUT), "Sign out", cls="menu-item danger"),
                     method="post", action="/signout"),
                cls="profile-menu",
            ),
            cls="profile",
        ),
        cls="profile-slot",
    )


# ---------------- Basic components ----------------
def Alert(message, kind="info"):
    if not message:
        return None
    if kind not in ("info", "ok", "warn", "error"):
        kind = "info"      # never trust a style name taken from the address bar
    return Div(message, cls=f"alert {kind}")


def Empty(title, message="", icon="🗂️"):
    return Div(Span(icon, cls="icon"), H4(title) if title else None, P(message, cls="muted"), cls="empty")


def Card(title, *content, hint=None, flush=False, id=None):
    return Div(
        Div(H3(title), Span(hint, cls="card-hint") if hint else None, cls="card-head"),
        Div(*content, cls="card-body flush" if flush else "card-body"),
        cls="card", id=id,
    )


def Stat(label, value, unit="", note="", tone="", note_tone="", href=None):
    """One headline figure: what it is, the number, and a line of context.
    Pass href to make the whole tile a link."""
    body = [
        P(label, cls="label"),
        # A name rather than a figure is set smaller, so it fits the tile.
        P(str(value), "\u00a0" if unit and unit[0].isalpha() else None, Small(unit) if unit else None,
          cls="number words" if len(str(value)) > 7 else "number"),
        P(note, cls=f"note {note_tone}".strip()) if note else None,
    ]
    cls = f"stat {tone}".strip()
    return A(*body, href=href, cls=cls) if href else Div(*body, cls=cls)


def StatsRow(*items):
    return Div(*items, cls="stats-row")


STATUS_TEXT = {"pending": "Awaiting approval", "no_show": "No-show"}


def StatusBadge(status):
    return Span(STATUS_TEXT.get(status, status.replace("_", " ").title()), cls=f"badge {status}")


def Cell(main, sub=""):
    # A line that only repeats the name ("Humanities H0.52" under "Humanities H0.52") is left out.
    same = isinstance(main, str) and isinstance(sub, str) and sub.strip() == main.strip()
    return Td(Div(main, cls="cell-main"), Div(sub, cls="cell-sub") if sub and not same else None)


def DataTable(headers, rows, empty_msg="No data to show yet."):
    if not rows:
        return Empty(None, empty_msg)      # the message says it all: no placeholder heading
    return Div(Table(Thead(Tr(*[Th(h) for h in headers])), Tbody(*rows)), cls="table-wrap")


def Field(name, value="", help_text="", type="text", label=None, **attrs):
    return Div(
        Label(label or name.replace("_", " ").title(), _for=name),
        Input(name=name, id=name, value=str(value), type=type, **attrs),
        Div(help_text, cls="help") if help_text else None,
        cls="field",
    )


def SelectField(name, options, value="", blank="", label=None):
    opts = []
    if blank:
        opts.append(Option(blank, value="", selected=(value == "")))
    for o in options:
        val, txt = (o, o) if not isinstance(o, (list, tuple)) else (o[0], o[1])
        opts.append(Option(txt, value=str(val), selected=(str(value) == str(val))))
    return Div(
        Label(label or name.replace("_", " ").title(), _for=name),
        Select(*opts, name=name, id=name),
        cls="field",
    )


def ResourcePicker(resources, selected="", booked=(), name="resource_id",
                   rules=None, start="", end="", limits=True, approval=(), unavailable=None):
    """Choose one resource from cards grouped by type.

    `booked` holds the IDs already taken for the slot shown when the page
    loads; RESOURCE_JS keeps that up to date as the date and times change.
    `rules` maps resource ID to its validation.Rule: each card shows its
    opening hours and longest booking, and is greyed out ("Closed",
    "Max 2 hrs") when the chosen times break them, unless `limits` is off
    (admins). `approval` holds the IDs that would need an admin's approval
    because they belong to another department. `unavailable` maps the IDs
    an admin has blocked to the reason, shown as "Unavailable" instead of
    "Booked".
    """
    unavailable = unavailable or {}
    from validation import slot_problem
    rules = rules or {}
    blocked = {rid: slot_problem(rule, start, end) for rid, rule in rules.items()} if limits else {}
    booked = set(booked) | {rid for rid, why in blocked.items() if why}
    if not resources:
        return Div(Div("Resource", cls="rp-title"),
                   Div("There are no resources available to book yet.", cls="rp-none"), cls="rp")
    groups = {}
    for r in resources:
        groups.setdefault(r["resource_type"], []).append(r)
    free_total = sum(1 for r in resources if r["resource_id"] not in booked)
    buildings = sorted({r["building"] for r in resources if r["building"]})

    def card(r):
        rid = r["resource_id"]
        taken = rid in booked
        rule = rules.get(rid)
        why = (blocked.get(rid) or ("Unavailable" if rid in unavailable else None)
               or ("Booked" if taken else "Free"))
        # The room code is kept on one line so "ENG-205" never splits at the hyphen.
        where = [x for x in (r["building"], Span(r["room_code"], cls="nowrap") if r["room_code"] else "") if x]
        where = [where[0], " ", where[1]] if len(where) == 2 else where
        seats = f'Up to {r["capacity"]} people' if r["capacity"] > 1 else ""
        detail = " · ".join(x for x in (seats, r["notes"]) if x)
        search = " ".join(str(x) for x in (r["resource_name"], r["building"], r["room_code"], r["resource_type"],
                                           r.get("features") or "", r.get("notes") or "", r.get("department") or "")).lower()
        return Label(
            Input(type="radio", name=name, value=str(r["resource_id"]), required=True,
                  checked=(str(r["resource_id"]) == str(selected) and not taken), disabled=taken),
            Span(r["icon"], cls="rp-icon", aria_hidden="true"),
            Span(Div(r["resource_name"], cls="rp-name"),
                 Div(*where, cls="rp-meta") if where else None,
                 Span(f'{r["capacity"]} seats', cls="rp-cap") if r["capacity"] > 1 else None,
                 Div(detail, cls="rp-meta rp-detail") if detail else None,
                 Div(rule.summary, cls="rp-rule") if rule and limits else None,
                 Div(f'{r.get("department")} · needs admin approval', cls="rp-rule approval")
                 if rid in approval else None,
                 Div(f"Out of use: {unavailable[rid]}" if rid in unavailable else "", cls="rp-why"),
                 cls="rp-text"),
            Span(why, cls="rp-state", title=unavailable.get(rid)),
            Button("More info", type="button", cls="rp-info", data_info=str(rid),
                   aria_label=f'More information about {r["resource_name"]}'),
            cls="rp-card taken" if taken else "rp-card",
            data_open=f"{rule.open_hour:02d}:00" if rule and limits else None,
            data_close=f"{rule.close_hour:02d}:00" if rule and limits else None,
            data_max=f"{rule.max_hours:g}" if rule and limits else None,
            data_approval="1" if rid in approval else None,
            data_search=search, data_building=r["building"] or "", data_capacity=str(r["capacity"]),
        )

    def best_first(r):
        """Within a type: your own department's first (no approval needed),
        then the smallest that holds a group, then by name."""
        return (r["resource_id"] in approval, r["capacity"], r["resource_name"])

    sections = []
    # Biggest groups first, so the most commonly needed kinds are at the top.
    ordered = sorted(groups.items(), key=lambda g: (-len(g[1]), g[0]))
    for rtype, items in ordered:
        free = sum(1 for r in items if r["resource_id"] not in booked)
        sections.append(Div(
            Div(Span(rtype),
                Span(f"{free} of {len(items)} free", cls="count"), cls="rp-group-head"),
            Div(*[card(r) for r in sorted(items, key=best_first)], cls="rp-grid"),
            Button("Show all", type="button", cls="rp-more", hidden=True),
            cls="rp-group", data_type=rtype,
        ))
    chips = [Button("All", type="button", cls="chip", data_type="", aria_pressed="true")] + [
        Button(rtype, type="button", cls="chip", data_type=rtype, aria_pressed="false") for rtype, _ in ordered]
    # Search and filters (shown once the page's JavaScript is running).
    tools = Div(
        Input(type="search", cls="rp-input rp-search", placeholder="Search rooms, buildings, equipment…",
              aria_label="Search resources"),
        Select(Option("All buildings", value=""), *[Option(b, value=b) for b in buildings],
               cls="rp-input rp-building", aria_label="Building"),
        Label("Fits", Input(type="number", min=1, max=999, cls="rp-input rp-people", placeholder="any",
                            aria_label="Number of people"), "people", cls="rp-fits"),
        Label(Input(type="checkbox", cls="rp-freeonly", checked=True), "Free only", cls="rp-toggle"),
        Div(Button("List", type="button", cls="rp-view", data_view="list", aria_pressed="true"),
            Button("Cards", type="button", cls="rp-view", data_view="cards", aria_pressed="false"),
            cls="rp-views", role="group", aria_label="Layout"),
        cls="rp-tools", hidden=True)
    return Fieldset(
        Div(Span("Resource", cls="rp-title", id="rp-label"),
            Span(f"{free_total} of {len(resources)} free at this time", cls="rp-summary", aria_live="polite"),
            cls="rp-top"),
        tools,
        Div(*chips, cls="rp-chips", hidden=True, role="group", aria_label="Filter by type"),
        *sections,
        Div(Span(cls="rp-hidden-text"), Button("Show them", type="button", cls="rp-showtaken"),
            cls="rp-hidden", hidden=True),
        Div("Nothing matches. Clear the search or filters, or try another time.", cls="rp-none rp-nomatch", hidden=True),
        cls="rp list", aria_labelledby="rp-label",
    )


def OverlapNotice(mine=()):
    """Tells the person their booking will need approval because they already
    hold something at that time. Hidden when they hold nothing; RESOURCE_JS
    keeps it up to date as the date and times change."""
    return Div(
        Strong("This will need admin approval"),
        Span("You already have "), Span(", ".join(mine), cls="overlap-list"),
        Span(" at this time. You can still ask for another resource, but it is only a request until an "
             "admin approves it. Say why you need both in Purpose."),
        cls="alert warn overlap", id="overlap-notice", role="status", hidden=not mine,
    )


def DepartmentNotice():
    """Shown when the chosen resource belongs to another department."""
    return Div(
        Strong("This will need admin approval"),
        Span("This resource belongs to another department. Say in Purpose why you need it; "
             "an admin or senior staff from that department will approve or decline the request."),
        cls="alert warn overlap", id="dept-notice", role="status", hidden=True,
    )


def Insights(items):
    """Findings from the analytics in plain words, each with what to do about it."""
    if not items:
        return P("There is not enough booking data yet to draw conclusions.", cls="muted")
    return Div(*[Div(Div(B(i["title"]), P(i["detail"]),
                         A(i["link_text"] + " →", href=i["link"], cls="insight-link") if i.get("link") else None),
                     cls=f'insight {i["tone"]}')
                 for i in items], cls="insights")


def TextArea_(name, value="", full=True):
    return Div(
        Label(name.replace("_", " ").title(), _for=name),
        Textarea(value, name=name, id=name, rows=3),
        cls="field full" if full else "field",
    )


def ListingCard(icon, title, meta, body, price="", action=None):
    return Div(
        Span(icon, cls="icon"), H4(title), Div(meta, cls="meta"),
        P(body, cls="body"),
        Div(price, cls="price") if price else None,
        action,
        cls="listing",
    )


def DetailList(pairs):
    """A two-column list of label / value pairs."""
    items = []
    for label, value in pairs:
        items += [Dt(label), Dd(value if value not in (None, "") else "Not set")]
    return Dl(*items, cls="detail-list")


# ---------------- Charts (dependency-free: CSS/SVG, no JS, no CDN) ----------------
def _pairs(data, label_key="label", value_key="value"):
    if not data:
        return []
    rows = []
    for row in data:
        if isinstance(row, dict):
            label, value = row.get(label_key, ""), row.get(value_key, 0)
        else:
            label, value = row[0], row[1]
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = 0.0
        rows.append((str(label), value))
    return rows


def _nice_top(peak):
    """A round, even number at or above the peak, for the top gridline
    (even, so the halfway line is a whole number too)."""
    for top in (4, 6, 8, 10, 12, 16, 20, 30, 40, 50, 60, 80, 100, 150, 200, 300, 400, 500, 1000):
        if peak <= top:
            return top
    return int(-(-peak // 1000) * 1000)


def ColumnChart(data, unit="", label_key="label", value_key="value", show_values=True,
                label_every=1, soft_last=False, soft_from=None, note=None, tip=None, links=None):
    """Vertical bars on one shared baseline, with two light gridlines.

    show_values: print each value above its bar (turn off when there are many bars).
    label_every: print every nth label under the axis.
    soft_last:   draw the final bar paler, for a period that is not finished yet.
    soft_from:   draw every bar from this position on paler (this week and the weeks to come).
    tip:         function(label, value) -> text for the hover tooltip.
    links:       one address per bar; a bar with one becomes a link to it.
    """
    rows = _pairs(data, label_key, value_key)
    if not rows or not any(v for _, v in rows):
        return Div("Nothing to show for this period yet.", cls="chart-empty")
    top = _nice_top(max(v for _, v in rows))
    cols = []
    for i, (lbl, v) in enumerate(rows):
        soft = (soft_last and i == len(rows) - 1) or (soft_from is not None and i >= soft_from)
        text = tip(lbl, v) if tip else f"{lbl}: {v:g}{unit}"
        href = links[i] if links and i < len(links) else None
        if href:
            text += '<br><span class="col-more">Click for the full breakdown</span>'
        inner = [
            Div(Div(Span(f"{v:g}{unit}", cls="col-value") if show_values else None,
                    Span(NotStr(text), cls="col-tip", role="tooltip"),
                    cls="col-bar", style=f"height:{(v / top) * 170:.1f}px"),
                cls="col-plot"),
            Div(lbl if i % label_every == 0 else "", cls="col-label"),
        ]
        cls = "col" + (" soft" if soft else "") + (" zero" if not v else "")
        label = f"{lbl}: {v:g}{unit}"
        cols.append(A(*inner, cls=cls + " link", href=href, aria_label=label + ". Open the full breakdown.")
                    if href else Div(*inner, cls=cls, tabindex="0", aria_label=label))
    grid = Div(
        I(Span(f"{top:g}"), style="top:0"),
        I(Span(f"{top / 2:g}"), style="top:85px"),
        I(Span("0"), cls="base", style="top:170px"),
        cls="cols-grid", aria_hidden="true",
    )
    return Div(Div(grid, *cols, cls="cols", style="--gap:4px" if len(rows) > 12 else None),
               Div(note, cls="chart-note") if note else None, cls="chart")


def HBarChart(rows, unit=""):
    """Horizontal bars for named categories, longest first. Names sit on
    the left at full length, so long ones never wrap or push a bar out
    of line. rows: (label, value), (label, value, small note) or
    (label, value, small note, address to open when clicked)."""
    rows = [r for r in rows if r]
    if not rows:
        return Div("Nothing to show for this period yet.", cls="chart-empty")
    peak = max(float(r[1]) for r in rows) or 1.0
    # The biggest bar is picked out; ties share it, but if every bar ties none stand out.
    tops = sum(1 for r in rows if float(r[1]) == peak)
    mark = tops < len(rows) or len(rows) == 1
    out = []
    for r in rows:
        label, value, note = r[0], float(r[1]), (r[2] if len(r) > 2 else "")
        href = r[3] if len(r) > 3 else None
        cells = [
            Div(label, cls="hbar-label"),
            Div(Div(cls="hbar-fill", style=f"width:{(value / peak) * 100:.1f}%"), cls="hbar-track"),
            Div(f"{value:g}{unit}", Small(note) if note else None, cls="hbar-value"),
        ]
        # A linked row is one <a> whose three cells still sit in the shared grid.
        cls = "hbar-row top" if mark and value == peak else "hbar-row"
        out.append(A(*cells, cls=cls, href=href, title=f"Open the full breakdown for {label}")
                   if href else Div(*cells, cls=cls))
    return Div(*out, cls="hbars")


# ---------------- Week calendar ----------------
# Days across the top, hours down the side. Each booking is a button:
# clicking it opens a panel with its details (the page decides what each
# person may see). Clicking an empty part of a day starts a new booking
# (or block) at that time.
CAL_ROW = 30          # pixels per hour: compact, so a working day fits on one screen
ALL_DAY_MINUTES = 12 * 60   # a booking or block this long goes in the all-day strip

IDLE_JS = r"""
// Signed out after a few minutes of inactivity (see IDLE_MINUTES on the server).
// Using the page tells the server at most once a minute; when the time runs
// out, the page reloads and the server shows the sign-in page. Anything loaded
// in the background that lands on the sign-in page takes the whole page there.
(function () {
  var idle = (window.CB_IDLE || 300) * 1000, last = Date.now(), told = Date.now(), timer;
  function arm() { clearTimeout(timer); timer = setTimeout(function () { location.reload(); }, idle + 3000); }
  function used() {
    last = Date.now(); arm();
    if (last - told > 60000) { told = last; fetch('/alive', { method: 'POST' }); }
  }
  ['mousemove', 'keydown', 'click', 'scroll', 'touchstart'].forEach(function (e) {
    addEventListener(e, used, { passive: true });
  });
  arm();
  var real = window.fetch;
  window.fetch = function () {
    return real.apply(this, arguments).then(function (r) {
      if (r.redirected && new URL(r.url).pathname === '/signin') { location.href = r.url; }
      return r;
    });
  };
})();
"""


CALENDAR_JS = r"""
// Week view: busy days show their first few bookings. "+N more", "+N
// earlier" and "Expand calendar" all open the whole week (opening one day
// alone stretched the row and left gaps under the others); the choice is
// remembered on this computer. The class sits on <html>, so it survives the calendar being
// redrawn when you move between weeks.
(function () {
  var root = document.documentElement;
  try { if (localStorage.getItem('calExpanded') === '1') root.classList.add('cal-expanded'); } catch (e) {}
  function sync() {
    var on = root.classList.contains('cal-expanded');
    document.querySelectorAll('.mc-expand').forEach(function (b) { b.setAttribute('aria-expanded', on ? 'true' : 'false'); });
  }
  document.addEventListener('click', function (e) {
    var one = e.target.closest('.mc-day-all');
    if (one) { one.closest('.mc-dayview').classList.toggle('open'); return; }
    var all = e.target.closest('.mc-expand, .mc-day-more');
    if (all) {
      var on = root.classList.toggle('cal-expanded');
      try { localStorage.setItem('calExpanded', on ? '1' : '0'); } catch (err) {}
      sync();
      if (!on) { var cal = document.getElementById('mycal'); if (cal && cal.getBoundingClientRect().top < 0) cal.scrollIntoView(); }
    }
  });
  document.addEventListener('DOMContentLoaded', sync);
})();
document.addEventListener('DOMContentLoaded', function () {
  var cal = document.querySelector('.wcal');
  if (!cal) return;
  var dialog = document.getElementById('cal-dialog');
  var body = dialog.querySelector('.cd-body');
  cal.addEventListener('click', function (e) {
    var ev = e.target.closest('.wcal-ev');
    if (ev) {
      var tpl = document.getElementById(ev.dataset.detail);
      body.innerHTML = tpl ? tpl.innerHTML : '';
      dialog.showModal();
      return;
    }
    var day = e.target.closest('.wcal-day');
    if (!day || !cal.dataset.newUrl || day.classList.contains('past')) return;
    var rect = day.getBoundingClientRect();
    var mins = Number(cal.dataset.firstHour) * 60 + Math.floor((e.clientY - rect.top) / Number(cal.dataset.row) * 2) * 30;
    var at = String(Math.floor(mins / 60)).padStart(2, '0') + ':' + String(mins % 60).padStart(2, '0');
    var url = cal.dataset.newUrl + (cal.dataset.newUrl.indexOf('?') < 0 ? '?' : '&') + 'd=' + day.dataset.date + '&at=' + at;
    window.location.href = url;
  });
  dialog.addEventListener('click', function (e) {
    if (e.target === dialog || e.target.closest('.cd-close')) dialog.close();
  });
});
"""


def WeekCalendar(days, first_hour, last_hour, events, today=None, now_minutes=None,
                 closed=None, new_url=""):
    """days: the seven dates shown. events: dicts with day (0-6), start and
    end (minutes from midnight), title, sub, colours (background, text),
    cls (extra classes) and detail (id of a <template> holding the panel).
    Anything 12 hours or longer (an all-day block) sits in a strip above
    the grid instead of filling the whole column.
    closed: (open_hour, close_hour) to shade the hours outside, or None.
    new_url: where clicking an empty slot goes (?d=…&at=… is added)."""
    from validation import assign_lanes
    row, height = CAL_ROW, (last_hour - first_hour) * CAL_ROW
    top_of = lambda m: (m - first_hour * 60) / 60 * row
    long = [e for e in events if e["end"] - e["start"] >= ALL_DAY_MINUTES]
    timed = [e for e in events if e["end"] - e["start"] < ALL_DAY_MINUTES]

    def chip(e, style):
        bg, fg = e["colours"]
        return Button(e["title"], Small(e["sub"]) if e.get("sub") else None, type="button",
                      cls=f'wcal-ev {e.get("cls", "")}'.strip(), data_detail=e["detail"], title=e.get("tip"),
                      data_panel=e.get("panel"),
                      style=f"{style}background:{bg};color:{fg}")

    head = [Div()] + [
        Div(d.strftime("%a"), B(str(d.day)), cls="wcal-dh today" if d == today else "wcal-dh")
        for d in days]
    strip = []
    if long:
        strip = [Div("All day", cls="wcal-adl")] + [
            Div(*[chip(e, "position:static;width:100%;height:auto;") for e in long if e["day"] == i],
                cls="wcal-ad") for i in range(7)]
    times = Div(*[Span(f"{h:02d}:00", style=f"top:{(h - first_hour) * row}px")
                  for h in range(first_hour + 1, last_hour)],
                cls="wcal-times", style=f"height:{height}px")
    columns = []
    for i, d in enumerate(days):
        todays = [e for e in timed if e["day"] == i]
        lanes = assign_lanes([(e["start"], e["end"]) for e in todays])
        blocks = []
        if closed and closed != (0, 24):
            if closed[0] > first_hour:
                blocks.append(Div(cls="wcal-closed", style=f"top:0;height:{top_of(closed[0] * 60)}px"))
            if closed[1] < last_hour:
                blocks.append(Div(cls="wcal-closed", style=f"top:{top_of(closed[1] * 60)}px;bottom:0"))
        for e, (lane, n) in zip(todays, lanes):
            top = max(top_of(e["start"]), 0)
            h = min(top_of(e["end"]), height) - top - 2
            if h <= 0:
                continue                              # entirely outside the hours shown
            short = " short" if h < 40 else ""
            blocks.append(chip({**e, "cls": e.get("cls", "") + short},
                               f"top:{top + 1}px;height:{max(h, 14)}px;left:calc({lane}/{n}*100% + 2px);"
                               f"width:calc(100%/{n} - 4px);"))
        if d == today and now_minutes is not None and first_hour * 60 <= now_minutes <= last_hour * 60:
            blocks.append(Div(cls="wcal-now", style=f"top:{top_of(now_minutes)}px"))
        past = today is not None and d < today
        columns.append(Div(*blocks, cls="wcal-day past" if past else "wcal-day",
                           data_date=d.isoformat(), style=f"height:{height}px"))
    return Div(Div(*head, *strip, times, *columns, cls="wcal", data_first_hour=str(first_hour),
                   data_row=str(row), data_new_url=new_url, style=f"--row:{row}px"),
               cls="wcal-wrap")


INFO_JS = r"""
// The side panel: room "Info" and booking details load into it.
// It is a proper dialog: Tab stays inside, Escape or the browser's Back
// closes it, and focus returns to whatever opened it.
(function () {
  var opener = null, history_ = [], pushed = false;
  function panel() { return document.getElementById('room-info'); }
  function body() { return panel().querySelector('.ri-body'); }
  function focusables() {
    return Array.prototype.filter.call(panel().querySelectorAll(
      'a[href], button:not([disabled]), input, select, textarea, [tabindex]:not([tabindex="-1"])'),
      function (el) { return el.offsetParent !== null; });
  }
  function load(url, keepHistory) {
    var p = panel(), b = body();
    b.innerHTML = '<p class="muted" style="padding:24px">Loading…</p>';
    if (!keepHistory) history_ = [];
    p.hidden = false;
    requestAnimationFrame(function () { p.classList.add('open'); });
    if (!pushed) { try { window.history.pushState({panel: 1}, ''); pushed = true; } catch (e) {} }
    fetch(url)
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) {
        b.innerHTML = html;
        var ri = b.querySelector('.ri');
        if (ri && history_.length) {
          var prev = history_[history_.length - 1];
          var back = document.createElement('button');
          back.type = 'button'; back.className = 'ri-back'; back.textContent = '← Back to ' + prev.title;
          back.addEventListener('click', function () { history_.pop(); load(prev.url, true); });
          ri.insertBefore(back, ri.firstChild);
        }
        if (ri) p.querySelector('.ri-panel').setAttribute('aria-label', ri.dataset.title || 'Details');
        var c = b.querySelector('.ri-close'); if (c) c.focus();
        b.dataset.url = url; b.dataset.title = ri ? (ri.dataset.title || 'previous') : 'previous';
      })
      .catch(function () {
        b.innerHTML = '<div class="ri"><div class="ri-head"><div><h2>Could not load this</h2></div>' +
          '<button type="button" class="ri-close" aria-label="Close">×</button></div>' +
          '<p class="muted">Check your connection, then try again.</p>' +
          '<button type="button" class="btn btn-primary ri-retry">Try again</button></div>';
        b.querySelector('.ri-retry').addEventListener('click', function () { load(url, true); });
        b.querySelector('.ri-close').focus();
      });
  }
  function close(fromHistory) {
    var p = panel();
    if (!p || p.hidden) return;
    p.classList.remove('open');
    setTimeout(function () { p.hidden = true; }, 180);
    history_ = [];
    if (pushed && !fromHistory) { pushed = false; try { window.history.back(); } catch (e) {} }
    pushed = false;
    if (opener && document.contains(opener)) opener.focus();
  }
  document.addEventListener('click', function (e) {
    var p = panel();
    if (!p) return;
    var btn = e.target.closest('[data-info], [data-panel]');
    // A whole table row opens the panel, but its own buttons still work.
    if (btn && btn.tagName === 'TR' && e.target.closest('a, button, form, input, select')) btn = null;
    if (btn) {
      e.preventDefault(); e.stopPropagation();
      var inside = p.contains(btn);
      if (inside && body().dataset.url) history_.push({url: body().dataset.url, title: body().dataset.title});
      else opener = btn;
      load(btn.dataset.panel || ('/resources/' + btn.dataset.info + '/info'), inside);
      return;
    }
    var show = e.target.closest('[data-map]');
    if (show && p.contains(show)) {
      var frame = show.closest('.ri-section').querySelector('.ri-mapframe');
      frame.innerHTML = '<iframe src="' + show.dataset.map + '" title="' + show.dataset.mapTitle +
        '" loading="lazy" referrerpolicy="no-referrer" allow="fullscreen"></iframe>';
      frame.hidden = false; show.remove();
      return;
    }
    if (!p.hidden && (e.target.closest('.ri-close') || e.target === p.querySelector('.ri-backdrop'))) close();
  }, true);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && e.target.matches && e.target.matches('tr[data-panel]')) { e.target.click(); return; }
    var p = panel();
    if (!p || p.hidden) return;
    if (e.key === 'Escape') { close(); return; }
    if (e.key === 'Tab') {                         // keep Tab inside the open panel
      var f = focusables();
      if (!f.length) return;
      if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
    }
  });
  window.addEventListener('popstate', function () { if (pushed) { pushed = false; close(true); } });
})();
"""


ROOMS_JS = r"""
// Rooms (admin): the search, the type chips and the Unused / Out of use chips narrow
// the building groups, the way Block a resource does. Any filter opens the buildings it matches.
document.addEventListener('DOMContentLoaded', function () {
  var box = document.getElementById('rooms-list');
  if (!box) return;
  var search = document.getElementById('rm-search'), groups = box.querySelectorAll('.rc-building');
  var none = box.querySelector('.rc-none'), count = box.querySelector('.rm-count');
  function pressed(sel) { var b = box.querySelector(sel + '[aria-pressed=true]'); return b ? b.dataset : {}; }
  function narrow() {
    var q = search.value.trim().toLowerCase(), type = pressed('.rc-type').type || '',
        show = pressed('.rm-show').show || '', shown = 0, filtering = !!(q || type || show);
    groups.forEach(function (g) {
      var here = 0;
      g.querySelectorAll('.rm-row').forEach(function (r) {
        var ok = (!q || r.dataset.search.indexOf(q) !== -1) && (!type || r.dataset.type === type)
          && (show !== 'unused' || r.dataset.unused) && (show !== 'off' || r.dataset.off);
        r.hidden = !ok; if (ok) here++;
      });
      g.hidden = !here; shown += here;
      g.open = filtering && here > 0 ? true : (filtering ? false : g.open);
    });
    none.hidden = shown > 0;
    count.textContent = !shown ? 'No rooms match' : shown + (shown === 1 ? ' room' : ' rooms') + (filtering ? (shown === 1 ? ' matches' : ' match') : '');
    box.querySelector('.rc-list').hidden = !shown;
  }
  box.addEventListener('click', function (e) {
    var chip = e.target.closest('.rc-type, .rm-show');
    if (!chip) return;
    if (chip.classList.contains('rc-type')) {
      box.querySelectorAll('.rc-type').forEach(function (c) { c.setAttribute('aria-pressed', c === chip ? 'true' : 'false'); });
    } else {
      var on = chip.getAttribute('aria-pressed') !== 'true';
      box.querySelectorAll('.rm-show').forEach(function (c) { c.setAttribute('aria-pressed', 'false'); });
      chip.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    narrow();
  });
  search.addEventListener('input', narrow);
  search.addEventListener('keydown', function (e) { if (e.key === 'Enter') e.preventDefault(); });
  narrow();
});
"""


ROOM_FORM_JS = r"""
// Add / edit a room: show the chosen type's booking rules, and a name box for a new building.
document.addEventListener('DOMContentLoaded', function () {
  var form = document.querySelector('.room-form');
  if (!form) return;
  var type = form.elements['resource_type'], rules = document.getElementById('rf-rules');
  var map = JSON.parse(rules.dataset.rules || '{}');
  function showRules() { rules.textContent = map[type.value] || 'Choose a type to see its booking rules.'; }
  type.addEventListener('change', showRules);
  var pick = form.elements['building_pick'], box = document.getElementById('rf-newb');
  var name = form.elements['building_new'];
  function showNew() {
    var on = pick.value === '__new';
    box.hidden = !on; name.required = on;
    if (on) name.focus();
  }
  pick.addEventListener('change', showNew);
  box.hidden = pick.value !== '__new';
});
"""


BLOCK_JS = r"""
// Block a resource: search the room list, count what is ticked, fill in a
// whole day, and keep each room's state right as the date and times change.
document.addEventListener('DOMContentLoaded', function () {
  var form = document.getElementById('block-form');
  if (!form) return;
  var search = document.getElementById('rc-search'), rows = form.querySelectorAll('.rc-row');
  var count = form.querySelector('.rc-count'), chosenBox = form.querySelector('.rc-chosen');
  var picks = form.querySelector('.rc-picks'), none = form.querySelector('.rc-none');
  var groups = form.querySelectorAll('.rc-building'), type = '';
  // How many are ticked: in the heading, per building, and as chips at the top.
  function tally() {
    var ticked = form.querySelectorAll('.rc-row input:checked');
    count.textContent = ticked.length + ' chosen';
    groups.forEach(function (g) {
      var n = g.querySelectorAll('.rc-row input:checked').length;
      g.querySelector('.rc-bpicked').textContent = n ? n + ' chosen' : '';
    });
    if (picks) {
      picks.innerHTML = '';
      ticked.forEach(function (box) {
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'rc-pick'; b.textContent = box.dataset.name;
        b.title = 'Click to remove';
        b.setAttribute('aria-label', 'Remove ' + box.dataset.name);
        b.addEventListener('click', function () { box.checked = false; tally(); });
        picks.appendChild(b);
      });
      chosenBox.hidden = !ticked.length;
    }
  }
  // Search and the type chips narrow the list; a search opens every building it matches.
  function narrow() {
    var q = search ? search.value.trim().toLowerCase() : '', shown = 0;
    groups.forEach(function (g) {
      var here = 0;
      g.querySelectorAll('.rc-row').forEach(function (r) {
        var ok = (!q || r.dataset.search.indexOf(q) !== -1) && (!type || r.dataset.type === type);
        r.hidden = !ok; if (ok) here++;
      });
      g.hidden = !here; shown += here;
      if (q && here) g.open = true;
    });
    if (none) none.hidden = shown > 0;
  }
  form.addEventListener('change', function (e) { if (e.target.name === 'rid') tally(); });
  form.addEventListener('click', function (e) {
    var chip = e.target.closest('.rc-type');
    if (chip) {
      type = chip.dataset.type;
      form.querySelectorAll('.rc-type').forEach(function (c) { c.setAttribute('aria-pressed', c === chip ? 'true' : 'false'); });
      narrow(); return;
    }
    var all = e.target.closest('.rc-all');
    if (all) {
      e.preventDefault();                       // (it sits in the section heading: do not fold it)
      var g = all.closest('.rc-building'), boxes = g.querySelectorAll('.rc-row:not([hidden]) input');
      var every = Array.prototype.every.call(boxes, function (b) { return b.checked; });
      boxes.forEach(function (b) { b.checked = !every; });
      g.open = true; tally(); return;
    }
    if (e.target.closest('.rc-clear')) {
      form.querySelectorAll('.rc-row input:checked').forEach(function (b) { b.checked = false; }); tally();
    }
  });
  if (search) search.addEventListener('input', narrow);
  search && search.addEventListener('keydown', function (e) { if (e.key === 'Enter') e.preventDefault(); });
  tally();
  var s = form.elements['start_time'], e = form.elements['end_time'], d = form.elements['booking_date'];
  var allDay = document.getElementById('all-day');
  // All day: from 00:00 (or, for today, from the next half hour) until 24:00. The time boxes
  // are drawn by the pickers, so they are told about the change and redraw.
  if (allDay) allDay.addEventListener('click', function () {
    var now = new Date(), today = now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0') + '-'
      + String(now.getDate()).padStart(2, '0');
    var from = '00:00';
    if (d.value === today) {
      var m = Math.ceil((now.getHours() * 60 + now.getMinutes()) / 30) * 30;
      from = m >= 1440 ? '23:30' : String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0');
    }
    s.value = from; e.value = '24:00';
    s.dispatchEvent(new Event('change', { bubbles: true }));
    e.dispatchEvent(new Event('change', { bubbles: true }));
  });
  var rep = form.elements['repeat'], until = form.elements['until'];
  function showUntil() { until.closest('.field').style.visibility = rep.value ? 'visible' : 'hidden'; }
  rep.addEventListener('change', showUntil); showUntil();
  var latest = 0;
  function refresh() {
    var q = new URLSearchParams({ booking_date: d.value, start_time: s.value, end_time: e.value });
    var n = ++latest;
    fetch('/bookings/taken?' + q.toString()).then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data || n !== latest) return;
        form.querySelectorAll('.rc-state').forEach(function (cell) {
          var id = cell.dataset.rid, why = data.blocked[id];
          var booked = data.booked.indexOf(Number(id)) !== -1;
          cell.innerHTML = why ? '<span class="badge completed"></span>'
            : booked ? '<span class="badge pending">Booked: blocking cancels it</span>'
            : '<span class="badge confirmed">Free</span>';
          if (why) { cell.firstChild.textContent = 'Already blocked'; cell.firstChild.title = why; }
        });
      }).catch(function () {});
  }
  [d, s, e].forEach(function (x) { x.addEventListener('change', refresh); });
});
"""


PASSWORD_JS = r"""
// Password fields: a Show button on each, and on Change password the
// rules tick themselves off as you type, with a 'Passwords match' line.
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('input[type=password]').forEach(function (input) {
    var wrap = document.createElement('div'); wrap.className = 'pw-wrap';
    input.parentNode.insertBefore(wrap, input); wrap.appendChild(input);
    var b = document.createElement('button'); b.type = 'button'; b.className = 'pw-show'; b.textContent = 'Show';
    b.setAttribute('aria-label', 'Show password');
    b.addEventListener('click', function () {
      var hidden = input.type === 'password';
      input.type = hidden ? 'text' : 'password';
      b.textContent = hidden ? 'Hide' : 'Show';
      b.setAttribute('aria-label', hidden ? 'Hide password' : 'Show password');
      input.focus();
    });
    wrap.appendChild(b);
  });
  var rules = document.getElementById('pw-rules');
  var next = document.getElementById('new_password'), again = document.getElementById('confirm_password');
  var match = document.getElementById('pw-match');
  if (!rules || !next) return;
  var tests = {
    'match': function (p) { return p.length > 0 && again.value === p; },
    'len>=12': function (p) { return p.length >= 12; }, 'len<=128': function (p) { return p.length > 0 && p.length <= 128; },
    'upper': function (p) { return /[A-Z]/.test(p); }, 'lower': function (p) { return /[a-z]/.test(p); },
    'digit': function (p) { return /[0-9]/.test(p); }, 'special': function (p) { return /[^A-Za-z0-9]/.test(p); }
  };
  function check() {
    rules.querySelectorAll('li').forEach(function (li) {
      li.classList.toggle('ok', tests[li.dataset.check](next.value));
    });
    if (!match) return;
    if (!again.value) { match.textContent = ''; match.className = 'pw-match'; return; }
    var same = again.value === next.value;
    match.textContent = same ? 'Passwords match' : 'Passwords do not match yet';
    match.className = 'pw-match ' + (same ? 'ok' : 'bad');
  }
  next.addEventListener('input', check); again.addEventListener('input', check);
});
"""


ASK_JS = r"""
// "Are you sure?" in the app's own pop-up instead of the browser's.
// A form with data-confirm asks first; data-confirm-alt / -alt-form adds a
// second choice that sends another form (e.g. remove just one day).
(function () {
  var dlg;
  function build() {
    dlg = document.createElement('dialog');
    dlg.className = 'ask';
    dlg.innerHTML = '<h3 class="ask-title"></h3><p class="ask-text"></p><div class="ask-actions">'
      + '<button type="button" class="btn btn-ghost ask-no"></button>'
      + '<button type="button" class="btn btn-ghost ask-alt"></button>'
      + '<button type="button" class="btn ask-yes"></button></div>';
    document.body.appendChild(dlg);
    dlg.addEventListener('click', function (e) { if (e.target === dlg) dlg.close(); });   // click outside closes
  }
  document.addEventListener('submit', function (e) {
    var form = e.target;
    if (!form.dataset || !form.dataset.confirm || form.dataset.confirmed) return;
    e.preventDefault();
    if (!dlg) build();
    var d = form.dataset;
    dlg.querySelector('.ask-title').textContent = d.confirm;
    var text = dlg.querySelector('.ask-text');
    text.textContent = d.confirmText || ''; text.hidden = !d.confirmText;
    var no = dlg.querySelector('.ask-no'), yes = dlg.querySelector('.ask-yes'), alt = dlg.querySelector('.ask-alt');
    no.textContent = d.confirmNo || 'Cancel';
    yes.textContent = d.confirmYes || 'Confirm';
    yes.className = 'btn ask-yes ' + (d.confirmTone === 'primary' ? 'btn-primary' : 'btn-danger');
    alt.hidden = !d.confirmAlt; alt.textContent = d.confirmAlt || '';
    no.onclick = function () { dlg.close(); };
    yes.onclick = function () { dlg.close(); form.dataset.confirmed = '1'; form.requestSubmit ? form.requestSubmit() : form.submit(); };
    alt.onclick = function () {
      dlg.close();
      var other = document.getElementById(d.confirmAltForm);
      if (other) other.submit();
    };
    dlg.showModal();
    yes.focus();
  }, true);
})();
"""


CONFIRM_JS = r"""
// The confirm step: re-check the slot whenever the date or times change,
// and let "Book 17:30-19:30 instead" fill the times in place.
document.addEventListener('DOMContentLoaded', function () {
  var box = document.getElementById('slot-check');
  if (!box) return;
  var form = box.closest('form');
  var f = ['booking_date', 'start_time', 'end_time'].map(function (n) { return form.elements[n]; });
  var submit = document.getElementById('submit-booking'), purpose = form.elements['purpose'];
  var latest = 0;
  var editing = !!form.dataset.exclude;
  function sync() {
    var req = !!box.dataset.request;
    if (submit) submit.textContent = editing ? (req ? 'Save as a request' : 'Save changes')
                                             : (req ? 'Request booking' : 'Confirm booking');
    if (purpose) purpose.required = req;
  }
  function refresh() {
    var q = new URLSearchParams({ resource_id: form.elements['resource_id'].value,
      booking_date: f[0].value, start_time: f[1].value, end_time: f[2].value });
    if (form.dataset.exclude) q.set('exclude', form.dataset.exclude);   // editing: ignore the booking itself
    var n = ++latest;
    fetch('/bookings/check?' + q.toString())
      .then(function (r) { return r.ok ? r.text() : null; })
      .then(function (html) {
        if (!html || n !== latest) return;
        var t = document.createElement('div'); t.innerHTML = html.trim();
        var fresh = t.firstElementChild;
        if (!fresh) return;
        box.replaceWith(fresh); box = fresh; sync();
      })
      .catch(function () {});   // offline: the server still checks on submit
  }
  f.forEach(function (x) { if (x) x.addEventListener('change', refresh); });
  var room = form.elements['resource_id'];
  if (room && room.tagName === 'SELECT') room.addEventListener('change', refresh);
  form.addEventListener('click', function (ev) {
    var a = ev.target.closest('[data-start]');
    if (!a) return;
    ev.preventDefault();
    f[1].value = a.dataset.start; f[2].value = a.dataset.end;
    refresh();
  });
  sync();
});
"""


BOOK_JS = r"""
// Book a room: quick times, durations, and "/" to search.
document.addEventListener('DOMContentLoaded', function () {
  var form = document.getElementById('book-form');
  if (!form) return;
  var d = form.elements['d'], s = form.elements['start'], e = form.elements['end'];
  function pad(n) { return String(n).padStart(2, '0'); }
  function iso(dt) { return dt.getFullYear() + '-' + pad(dt.getMonth() + 1) + '-' + pad(dt.getDate()); }
  function hm(m) { return pad(Math.floor(m / 60)) + ':' + pad(m % 60); }
  function mins(t) { var p = (t || '00:00').split(':'); return Number(p[0]) * 60 + Number(p[1]); }
  function nextHalf(dt) { return Math.ceil((dt.getHours() * 60 + dt.getMinutes()) / 30) * 30; }
  function set(day, startM, lengthM) {
    if (startM >= 24 * 60) { day = new Date(day.getTime() + 864e5); startM = 9 * 60; }
    d.value = iso(day); s.value = hm(startM); e.value = hm(Math.min(startM + lengthM, 24 * 60));
    form.submit();
  }
  form.querySelectorAll('[data-preset]').forEach(function (b) {
    b.addEventListener('click', function () {
      var now = new Date(), len = Math.max(mins(e && e.value) - mins(s && s.value), 60);
      var p = b.dataset.preset;
      if (p === 'now') set(now, nextHalf(now), len);
      else if (p === 'hour') set(now, nextHalf(now) + 60, len);
      else if (p === 'afternoon') set(now, Math.max(14 * 60, nextHalf(now)), len);
      else set(new Date(now.getTime() + 864e5), 10 * 60, len);
    });
  });
  form.querySelectorAll('[data-duration]').forEach(function (b) {
    b.addEventListener('click', function () {
      if (!s || !s.value) return;
      e.value = hm(Math.min(mins(s.value) + Number(b.dataset.duration), 24 * 60));
      form.submit();
    });
  });
  // The type chips and the toggles search straight away, like the Rooms page.
  form.querySelectorAll('.bk-auto').forEach(function (i) {
    i.addEventListener('change', function () { form.submit(); });
  });
  // Week view: choosing a room shows its week straight away.
  var room = form.elements['rid'];
  if (room) room.addEventListener('change', function () { form.submit(); });
  // Press "/" anywhere (not while typing) to jump to the search box.
  document.addEventListener('keydown', function (ev) {
    var t = ev.target.tagName;
    if (ev.key === '/' && t !== 'INPUT' && t !== 'TEXTAREA' && t !== 'SELECT') {
      ev.preventDefault(); form.elements['q'].focus();
    }
  });
});
"""


MYCAL_JS = r"""
// The dashboard calendar: arrows, week/month and filters redraw only the card.
(function () {
  function remember() {
    var c = document.getElementById('mycal');
    if (!c) return;
    try {
      localStorage.setItem('calView', c.dataset.view);
      localStorage.setItem('calDept', c.dataset.dept || '');
      localStorage.setItem('calLayers', c.dataset.layers || '');
    } catch (e) {}
  }
  function swap(url, href) {
    var card = document.getElementById('mycal');
    if (!card) return;
    card.classList.add('loading');
    fetch(url, { headers: { Accept: 'text/html' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) {
        // Ticking a filter redraws the card: keep the Filters panel open.
        var open = !!card.querySelector('.cal-filters[open]');
        card.outerHTML = html;
        if (window.cbEnhance) window.cbEnhance(document.getElementById('mycal'));
        if (open) { var f = document.querySelector('#mycal .cal-filters'); if (f) f.open = true; }
        if (href) history.replaceState(null, '', href); remember();
      })
      .catch(function () { if (href) window.location = href; else card.classList.remove('loading'); });
  }
  // The Filters panel closes with Done, Escape, or a click outside it.
  document.addEventListener('click', function (e) {
    var done = e.target.closest('.cf-done');
    if (done) { done.closest('.cal-filters').open = false; return; }
    document.querySelectorAll('.cal-filters[open]').forEach(function (f) {
      if (!f.contains(e.target)) f.open = false;
    });
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    document.querySelectorAll('.cal-filters[open]').forEach(function (f) {
      f.open = false; var s = f.querySelector('summary'); if (s) s.focus();
    });
  });
  document.addEventListener('click', function (e) {
    var a = e.target.closest('#mycal a[data-fragment]');
    if (!a) return;
    e.preventDefault();
    swap(a.dataset.fragment, a.getAttribute('href'));
  });
  document.addEventListener('change', function (e) {
    var s = e.target.closest('#mycal select[data-fragment-base]');
    if (s) swap(s.dataset.fragmentBase + (s.value ? '&building=' + encodeURIComponent(s.value) : ''), null);
  });
  // Left and right arrow keys move a week (or month) back and forward.
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    var t = e.target.tagName;
    if (t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT') return;
    var panel = document.getElementById('room-info');
    if (panel && !panel.hidden) return;
    var a = document.querySelector('#mycal a[data-nav=' + (e.key === 'ArrowLeft' ? 'prev' : 'next') + ']');
    if (a) { e.preventDefault(); a.click(); }
  });
  // Open on the view this person used last.
  document.addEventListener('DOMContentLoaded', function () {
    var c = document.getElementById('mycal');
    if (!c) return;
    if (location.search.indexOf('cal=1') !== -1) { remember(); return; }
    try {
      var v = localStorage.getItem('calView'), d = localStorage.getItem('calDept'), l = localStorage.getItem('calLayers');
      if ((v && v !== c.dataset.view) || (d && d !== (c.dataset.dept || '')) || (l && l !== c.dataset.layers)) {
        var q = 'view=' + (v || 'week') + (d === '1' || d === 'all' ? '&dept=' + d : '') + (l && l.split(',').length < 3 ? '&layers=' + l : '');
        swap('/calendar/mine?' + q, null);
      }
    } catch (e) {}
  });
})();
"""


def RoomInfoPanel():
    """The side panel that "More info" opens (filled in by INFO_JS)."""
    return Div(Div(cls="ri-backdrop"), Aside(Div(cls="ri-body"), cls="ri-panel", role="dialog",
                                             aria_modal="true", aria_label="Details"),
               id="room-info", hidden=True)


def CalendarDialog():
    """The panel a clicked booking opens in (filled from its <template>)."""
    return Dialog(Div(cls="cd-body"), id="cal-dialog", cls="cal-dialog", aria_label="Booking details")


# ---------------- Page shell ----------------
def Page(title, *content, subtitle=None, active="/", actions=None, user=None, hero=False, bare=False):
    """The page frame. `user` is the signed-in person (or None): it decides
    which navigation links show and what the top-right corner looks like."""
    return Html(
        Head(
            Meta(charset="utf-8"),
            Meta(name="viewport", content="width=device-width, initial-scale=1"),
            Title(f"{title} | Campus Booking"),
            Link(rel="preconnect", href="https://fonts.googleapis.com"),
            Link(rel="stylesheet", href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap"),
            Style(CSS),
            Style(THEME_CSS),
            Script(PICKER_JS),
            Script(MENU_JS),
            Script(RESOURCE_JS),
            Script(BUSIEST_JS),
            Script(f"window.CB_IDLE={IDLE_SECONDS};" + IDLE_JS) if user else None,
            Script(CALENDAR_JS),
            Script(INFO_JS),
            Script(BOOK_JS),
            Script(CONFIRM_JS),
            Script(ASK_JS),
            Script(PASSWORD_JS),
            Script(BLOCK_JS),
            Script(ROOMS_JS),
            Script(ROOM_FORM_JS),
            Script(MYCAL_JS),
        ),
        Body(
            # The sign-in page has its own big logo and title, so no top bar there.
            None if active == "/signin" else Header(
                Div(
                    A(Span(I(), I(), I(), cls="brand-shapes", aria_hidden="true"), "Campus Booking",
                      href="/", cls="brand"),
                    NavBar(user, active),
                    None if active == "/signin" else ProfileMenu(user),
                    Button("☰ Menu", type="button", cls="menu-toggle", aria_expanded="false",
                           aria_controls="main-nav", aria_label="Open the menu") if user else None,
                    cls="header-inner",
                ),
                cls="site-header",
            ),
            None if bare else Section(
                Div(
                    Div(I(), I(), I(), cls="hero-art", aria_hidden="true") if hero else None,
                    H1(title),
                    P(subtitle, cls="muted") if subtitle else None,
                    Div(*actions, cls="actions") if actions else None,
                    cls="section-wrap",
                ),
                cls="page-header hero" if hero else "page-header",
            ),
            Main(Div(*(PAGE_TOP(user, active) if user else []), *content, cls="section-wrap"),
                 cls="section-padding"),
            RoomInfoPanel() if user else None,
        ),
        lang="en", data_theme="bauhaus",
    )