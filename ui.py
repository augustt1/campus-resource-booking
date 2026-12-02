# ui.py
# ------------------------------------------------------------
# Presentation layer: CSS and reusable FastHTML UI components.
# No database access, no routing logic.
# ------------------------------------------------------------
from fasthtml.common import *

# The menu bar. A tuple (path, label, who) is a link; (label, who, [links])
# is a drop-down. who: "all", "admin" or "member" (everyone except admins,
# who block resources rather than book them).
NAV = [
    ("/", "Dashboard", "all"),
    ("Book", "all", [
        ("/find", "Find a space", "all"),
        ("/availability", "Availability", "all"),
        ("/resources", "Resources", "all"),
    ]),
    ("Bookings", "all", [
        ("/bookings", "Upcoming and history", "all"),
        ("/bookings/new", "New booking", "member"),
        ("/waitlist", "Waitlist", "all"),
        ("/blocks/new", "Block a resource", "admin"),
    ]),
    ("Manage", "admin", [
        ("/requests", "Requests", "admin"),
        ("/blocks", "Blocked times", "admin"),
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


def _may_see(who, role):
    return who == "all" or (who == "admin" and role == "admin") or (who == "member" and role != "admin")


def NavBar(user, active):
    """The menu: plain links, and drop-downs that open on click (and on
    hover with a mouse). The drop-down holding the current page is marked."""
    role = user["role"] if user else None
    if not user:
        return Nav()
    items = []
    for entry in NAV:
        if isinstance(entry[2], list):
            label, who, links = entry
            links = [l for l in links if _may_see(l[2], role)]
            if not _may_see(who, role) or not links:
                continue
            here = any(active == path for path, _, _ in links)
            items.append(Details(
                Summary(_icon(NAV_ICONS[label], 17), label, _icon(ICON_CHEVRON, 14),
                        cls="nav-link active" if here else "nav-link"),
                Div(*[A(_icon(NAV_ICONS[path], 17), text, href=path, cls="nav-item",
                        aria_current="page" if active == path else None)
                      for path, text, _ in links], cls="nav-menu"),
                cls="nav-group"))
        else:
            path, label, who = entry
            if _may_see(who, role):
                items.append(A(_icon(NAV_ICONS[path], 17), label, href=path,
                               cls="nav-link active" if active == path else "nav-link"))
    return Nav(*items)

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
.stat .number small{font-size:15px;font-weight:600;letter-spacing:0;color:var(--muted);margin-left:4px;}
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
.auth-note{margin-top:14px;font-size:13px;color:var(--muted);text-align:center;}
.rules{margin:6px 0 0;padding-left:18px;font-size:13px;color:var(--muted);columns:2;}
.detail-list{display:grid;grid-template-columns:180px 1fr;gap:0;margin:0;}
.detail-list dt{padding:12px 0;border-bottom:1px solid var(--border);color:var(--muted);font-size:13px;font-weight:600;}
.detail-list dd{padding:12px 0;margin:0;border-bottom:1px solid var(--border);font-size:15px;}
.detail-list dt:last-of-type,.detail-list dd:last-of-type{border-bottom:none;}
@media(max-width:600px){.profile-name{display:none}.detail-list{grid-template-columns:1fr}
.detail-list dt{border-bottom:none;padding-bottom:0}.rules{columns:1}}
@media(max-width:768px){.page-header h1{font-size:24px}}
.brand-shapes,.hero-art{display:none;}
.mode-item .moon,.mode-item .sun{display:inline-flex;color:var(--muted);}
.mode-item .sun{display:none;}
[data-mode=dark] .mode-item .moon{display:none;} [data-mode=dark] .mode-item .sun{display:inline-flex;}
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
.wcal-ev.mine{box-shadow:inset 0 0 0 2px currentColor;}
.wcal-ev.short small{display:none;}
.wcal-ev{white-space:nowrap;text-overflow:ellipsis;}
.wcal-adl{font-size:11px;color:var(--muted);text-align:right;padding:6px 8px 6px 0;border-bottom:1px solid var(--border);}
.wcal-ad{display:flex;flex-direction:column;gap:3px;padding:4px 2px;border-left:1px solid var(--border);border-bottom:1px solid var(--border);min-width:0;}
.wcal-ad .wcal-ev small{display:block;}
.cal-toggle{display:inline-flex;background:var(--bg);border:1px solid var(--border);border-radius:999px;padding:3px;margin-bottom:18px;}
.cal-toggle a{padding:7px 16px;border-radius:999px;font-size:14px;font-weight:600;color:var(--muted);}
.cal-toggle a[aria-current=true]{background:var(--primary);color:#fff;}
.cal-more{font-size:13px;color:var(--muted);margin-top:10px;}
.code-label{display:block;font-size:13px;font-weight:600;margin-bottom:6px;}
.code-input{width:220px;height:72px;padding:0 18px;border:2px solid var(--dark);border-radius:16px;background:#fff;
font:800 40px/1 inherit;font-family:inherit;letter-spacing:18px;text-align:center;font-variant-numeric:tabular-nums;}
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
.cal-more a{font-weight:600;color:var(--dark);text-decoration:underline;}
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
T .stat::after{content:"";position:absolute;right:18px;top:18px;width:16px;height:16px;}
T .stats-row>.stat:nth-child(4n+1)::after{border-radius:50%;background:var(--red);}
T .stats-row>.stat:nth-child(4n+2)::after{border-radius:3px;background:var(--blue);}
T .stats-row>.stat:nth-child(4n+3)::after{width:18px;background:var(--yel);clip-path:polygon(50% 0,100% 100%,0 100%);}
T .stats-row>.stat:nth-child(4n+4)::after{border-radius:3px;background:var(--ink);}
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
T .badge::before{content:"";flex:none;width:9px;height:9px;border-radius:2px;background:currentColor;}
T .badge.confirmed{background:var(--blue-t);color:#14317a;}
T .badge.cancelled,T .badge.declined,T .badge.no_show{background:var(--red-t);color:#97180f;}
T .badge.cancelled::before,T .badge.declined::before,T .badge.no_show::before{border-radius:50%;}
T .badge.pending{background:var(--yel-t);color:#6b4f00;}
T .badge.pending::before{width:10px;border-radius:0;clip-path:polygon(50% 0,100% 100%,0 100%);}
T .badge.completed,T .badge.inactive,T .badge.blocked{background:#e4ded2;color:#3a372f;}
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
T .dp-pop{background:var(--card);border-color:var(--line);border-radius:22px;}
T .dp-day.today{box-shadow:inset 0 0 0 1.5px var(--red);color:var(--red);}
T .dp-time{background:var(--card);border-color:var(--line);}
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
T .hbars>.hbar-row:first-child .hbar-fill,T .hbars>a:first-child .hbar-fill{background:var(--red);}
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

# ---------------- Dark mode ----------------
# Works with either look. The sun/moon button in the header switches it;
# until someone chooses, it follows the device's own light/dark setting.
# Every surface reads the --d-* colours, which each look sets for itself.
_D = "[data-mode=dark]"
DARK_CSS = """
D{--d-page:#121214;--d-card:#1c1c20;--d-raised:#26262b;--d-line:#33333a;--d-text:#ececef;--d-muted:#a3a3ad;
--dark:var(--d-text);--muted:var(--d-muted);--border:var(--d-line);--bg:var(--d-page);color-scheme:dark;}
[data-theme=bauhaus]D{--d-page:#141312;--d-card:#1e1c1a;--d-raised:#2a2724;--d-line:#3a3632;
--d-text:#f0ece4;--d-muted:#aaa397;--paper:var(--d-page);--card:var(--d-card);--line:var(--d-line);
--red-t:#40201c;--blue-t:#1d2744;--yel-t:#3b3011;--ink:#f0ece4;--primary:#f0ece4;--muted:var(--d-muted);}
D body{background:var(--d-page);color:var(--d-text);}
D .site-header,D .page-header,D .site-footer{background:var(--d-page);border-color:var(--d-line);}
D .header-inner{background:var(--d-card);}
D .card,D .stat,D .listing,D .rp-card,D .chip,D .dp-pop,D .dp-time,D .profile-menu,D .nav-menu,D .find-card,
D .btn-ghost,D .btn-danger,D .field input,D .field select,D .field textarea,D .dp-trigger,D .cal-dialog,
D .code-input,D .profile>summary,D .insight,D .cal-toggle{background:var(--d-card);color:var(--d-text);border-color:var(--d-line);}
D .field input,D .field select,D .field textarea,D .dp-trigger,D .code-input{background:var(--d-raised);}
D .field input::placeholder,D .field textarea::placeholder,D .code-input::placeholder{color:#77777f;}
D .code-input{border-color:var(--d-text);}
D th{background:transparent;color:var(--d-muted);}
D td,D th{border-color:var(--d-line);}
D tr:hover{background:rgba(255,255,255,.02);}
D tbody tr:nth-child(even) td{background:rgba(255,255,255,.025);}
D .nav-link:hover,D .nav-item:hover,D .menu-item:hover,D .dp-day:hover,D .dp-nav button:hover{background:var(--d-raised);}
D .nav-link.active{background:var(--d-text);color:var(--d-page);}
D .nav-link,D .nav-item,D .menu-item,D .dp-day,D .dp-nav button,D .dp-title{color:var(--d-text);}
D .nav-link{color:var(--d-muted);}
D .chip[aria-pressed=true],D .chip[aria-current=true],D .cal-toggle a[aria-current=true]{background:var(--d-text);color:var(--d-page);border-color:var(--d-text);}
D .badge.confirmed{background:#1d2744;color:#aebff2;}
D .badge.cancelled,D .badge.declined,D .badge.no_show{background:#40201c;color:#f3a69c;}
D .badge.pending{background:#3b3011;color:#f2d27c;}
D .badge.completed,D .badge.inactive,D .badge.blocked{background:var(--d-raised);color:#cfc8bb;}
D .alert.info{background:#1d2744;border-color:#2c3b66;color:#c5d2f7;}
D .alert.ok{background:#1b2e23;border-color:#28513a;color:#bfe3cc;}
D .alert.error{background:#40201c;border-color:#5e2a24;color:#f5beb6;}
D .alert.warn{background:#3b3011;border-color:#5a4818;color:#f2dc9c;}
D .rp-card.taken{background:var(--d-page);}
D .rp-card.taken .rp-name,D .rp-card.taken .rp-meta{color:#6f6f78;}
D .rp-card:has(input:checked){background:#2d2614;border-color:var(--d-text);box-shadow:inset 0 0 0 1px var(--d-text);}
D .rp-icon,D .rp-card:has(input:checked) .rp-icon{background:var(--d-raised);}
D .rp-state{background:#1d2744;color:#aebff2;}
D .rp-card.taken .rp-state{background:var(--d-raised);color:var(--d-muted);}
D .rp-rule.approval{color:#f3a69c;}
D .rp-why{color:#cfc8bb;}
D .slot{background:#40201c;color:#f3a69c;}
D .slot.free{background:#1d2744;color:#aebff2;}
D .slot.blocked{background:var(--d-raised);color:#cfc8bb;}
D .hbar-track{background:var(--d-raised);}
D .cols-grid i{border-top-color:var(--d-line);}
D .col-tip{background:var(--d-text);color:var(--d-page);}
D .col.zero .col-bar{background:var(--d-line);}
D .insight .mark{background:var(--d-raised);color:var(--d-muted);}
D .insight.up .mark{background:#1d2744;color:#aebff2;}
D .insight.down .mark{background:#40201c;color:#f3a69c;}
D .role-tag{background:var(--d-raised);color:var(--d-muted);}
D .role-tag.admin{background:var(--d-text);color:var(--d-page);}
D .avatar{color:#fff;}
D .held{background:var(--d-raised);}
D .myweek .mw-day{background:var(--d-raised);border-color:var(--d-line);}
D .wcal-day{border-left-color:var(--d-line);background-image:linear-gradient(to bottom,var(--d-line) 1px,transparent 1px);}
D .wcal-day.past{background-color:rgba(255,255,255,.025);}
D .wcal-dh,D .wcal-adl,D .wcal-ad{border-color:var(--d-line);}
D .wcal-closed{background:repeating-linear-gradient(135deg,rgba(255,255,255,.05) 0 6px,transparent 6px 12px);}
D .wcal-ev.blocked{background:repeating-linear-gradient(135deg,#3a3632 0 6px,#2a2724 6px 12px)!important;color:#d8d1c4!important;}
D .cal-dialog dt,D .cal-dialog dd{border-top-color:var(--d-line);}
D .cal-dialog::backdrop{background:rgba(0,0,0,.6);}
D .empty h4{color:var(--d-text);}
D .find-card.best{background:#2d2614;box-shadow:inset 0 0 0 2px var(--d-text);}
D .dp-day.out,D .dp-day:disabled{color:#55555d;}
D .dp-time:disabled{background:var(--d-page);border-color:var(--d-line);color:#55555d;}
D .stat.warn{background:#3b3011;border-color:#5a4818;}
D .page-header.hero .section-wrap{background:#000;}
D .btn-primary{color:#161616;}
D a.hbar-row:hover .hbar-track{background:var(--d-line);}

""".replace("D ", _D + " ").replace("D{", _D + "{").replace("]D{", "]" + _D + "{")

# Runs in <head> before the page draws, so there is no flash of the other look.
THEME_BOOT_JS = ("try{var d=document.documentElement;"
                 "if(localStorage.getItem('theme')==='classic')d.dataset.theme='classic';"
                 "var m=localStorage.getItem('mode');"
                 "d.dataset.mode=m||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light')}catch(e){}")
THEME_JS = r"""
function toggleMode() {
  var root = document.documentElement;
  var next = root.dataset.mode === 'dark' ? 'light' : 'dark';
  root.dataset.mode = next;
  try { localStorage.setItem('mode', next); } catch (e) {}
  document.querySelectorAll('.mode-label').forEach(function (el) {
    el.textContent = next === 'dark' ? 'Light mode' : 'Dark mode';
  });
}
function toggleTheme() {
  var root = document.documentElement;
  var next = root.dataset.theme === 'classic' ? 'bauhaus' : 'classic';
  root.dataset.theme = next;
  try { localStorage.setItem('theme', next); } catch (e) {}
  document.querySelectorAll('.theme-label').forEach(function (el) {
    el.textContent = next === 'classic' ? 'New look' : 'Classic look';
  });
}
document.addEventListener('DOMContentLoaded', function () {
  var dark = document.documentElement.dataset.mode === 'dark';
  document.querySelectorAll('.mode-label').forEach(function (el) {
    el.textContent = dark ? 'Light mode' : 'Dark mode';
  });
  var classic = document.documentElement.dataset.theme === 'classic';
  document.querySelectorAll('.theme-label').forEach(function (el) {
    el.textContent = classic ? 'New look' : 'Classic look';
  });
});
"""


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
    var labelText = (input.labels && input.labels[0]) ? input.labels[0].textContent : 'Value';
    input.type = 'hidden';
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

    attach(input, CAL, function () { return pretty(sel()); }, paint, function () {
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
      head.append(el('div', 'dp-hint', hhmm(lo) + ' to ' + hhmm(hi)));
      pop.append(head);
      var grid = el('div', 'dp-times');
      var floor = (after && after.value) ? mins(after.value) : -1;
      var gone = nowFloor();
      for (var m = lo; m <= hi; m += step) {
        var t = hhmm(m);
        var b = el('button', 'dp-time' + (t === input.value ? ' sel' : ''), t);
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

    attach(input, CLOCK, function () { return input.value || 'Select time'; }, paint);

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

  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('.field input[type=date]').forEach(enhanceDate);
    document.querySelectorAll('.field input[type=time]').forEach(enhanceTime);
  });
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
  }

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
      var type = chip.dataset.type;
      groups.forEach(function (g) { g.hidden = !!type && g.dataset.type !== type; });
    });
  });
});
"""


def _icon(path, size=18):
    return NotStr(
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{path}</svg>'
    )


ICON_CHEVRON = '<path d="m6 9 6 6 6-6"/>'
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
                A(_icon(ICON_CALENDAR), "My bookings", href="/bookings", cls="menu-item"),
                A(_icon(ICON_USER), "Account", href="/account", cls="menu-item"),
                A(_icon(ICON_KEY), "Change password", href="/account/password", cls="menu-item"),
                Button(_icon(ICON_PALETTE), Span("Classic look", cls="theme-label"), type="button",
                       onclick="toggleTheme()", cls="menu-item"),
                Button(Span(_icon(ICON_MOON), cls="moon"), Span(_icon(ICON_SUN), cls="sun"),
                       Span("Dark mode", cls="mode-label"), type="button",
                       onclick="toggleMode()", cls="menu-item mode-item"),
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
    return Div(Span(icon, cls="icon"), H4(title), P(message, cls="muted"), cls="empty")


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
        P(str(value), Small(unit) if unit else None, cls="number words" if len(str(value)) > 7 else "number"),
        P(note, cls=f"note {note_tone}".strip()) if note else None,
    ]
    cls = f"stat {tone}".strip()
    return A(*body, href=href, cls=cls) if href else Div(*body, cls=cls)


def StatsRow(*items):
    return Div(*items, cls="stats-row")


STATUS_TEXT = {"pending": "Awaiting approval", "no_show": "No show"}


def StatusBadge(status):
    return Span(STATUS_TEXT.get(status, status.replace("_", " ").title()), cls=f"badge {status}")


def Cell(main, sub=""):
    return Td(Div(main, cls="cell-main"), Div(sub, cls="cell-sub") if sub else None)


def DataTable(headers, rows, empty_msg="No data to show yet."):
    if not rows:
        return Empty("Nothing here yet", empty_msg)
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
        return Label(
            Input(type="radio", name=name, value=str(r["resource_id"]), required=True,
                  checked=(str(r["resource_id"]) == str(selected) and not taken), disabled=taken),
            Span(r["icon"], cls="rp-icon", aria_hidden="true"),
            Span(Div(r["resource_name"], cls="rp-name"),
                 Div(*where, cls="rp-meta") if where else None,
                 Div(detail, cls="rp-meta") if detail else None,
                 Div(rule.summary, cls="rp-rule") if rule and limits else None,
                 Div(f'{r.get("department")} · needs admin approval', cls="rp-rule approval")
                 if rid in approval else None,
                 Div(f"Out of use: {unavailable[rid]}" if rid in unavailable else "", cls="rp-why"),
                 cls="rp-text"),
            Span(why, cls="rp-state", title=unavailable.get(rid)),
            cls="rp-card taken" if taken else "rp-card",
            data_open=f"{rule.open_hour:02d}:00" if rule and limits else None,
            data_close=f"{rule.close_hour:02d}:00" if rule and limits else None,
            data_max=f"{rule.max_hours:g}" if rule and limits else None,
            data_approval="1" if rid in approval else None,
        )

    sections = []
    # Biggest groups first, so the most commonly needed kinds are at the top.
    ordered = sorted(groups.items(), key=lambda g: (-len(g[1]), g[0]))
    for rtype, items in ordered:
        free = sum(1 for r in items if r["resource_id"] not in booked)
        sections.append(Div(
            Div(Span(rtype),
                Span(f"{free} of {len(items)} free", cls="count"), cls="rp-group-head"),
            Div(*[card(r) for r in items], cls="rp-grid"),
            cls="rp-group", data_type=rtype,
        ))
    chips = [Button("All", type="button", cls="chip", data_type="", aria_pressed="true")] + [
        Button(rtype, type="button", cls="chip", data_type=rtype, aria_pressed="false") for rtype, _ in ordered]
    return Fieldset(
        Div(Span("Resource", cls="rp-title", id="rp-label"),
            Span(f"{free_total} of {len(resources)} free at this time", cls="rp-summary", aria_live="polite"),
            cls="rp-top"),
        Div(*chips, cls="rp-chips", hidden=True, role="group", aria_label="Filter by type"),
        *sections,
        cls="rp", aria_labelledby="rp-label",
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
             "an admin will approve or decline the request."),
        cls="alert warn overlap", id="dept-notice", role="status", hidden=True,
    )


def Insights(items):
    """Findings from the analytics in plain words, each with what to do about it."""
    if not items:
        return P("There is not enough booking data yet to draw conclusions.", cls="muted")
    marks = {"up": "▲", "down": "▼", "": "i"}
    return Div(*[Div(Span(marks.get(i["tone"], "i"), cls="mark", aria_hidden="true"),
                     Div(B(i["title"]), P(i["detail"])), cls=f'insight {i["tone"]}')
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
        out.append(A(*cells, cls="hbar-row", href=href, title=f"Open the full breakdown for {label}")
                   if href else Div(*cells, cls="hbar-row"))
    return Div(*out, cls="hbars")


# ---------------- Week calendar ----------------
# Days across the top, hours down the side. Each booking is a button:
# clicking it opens a panel with its details (the page decides what each
# person may see). Clicking an empty part of a day starts a new booking
# (or block) at that time.
CAL_ROW = 30          # pixels per hour: compact, so a working day fits on one screen
ALL_DAY_MINUTES = 12 * 60   # a booking or block this long goes in the all-day strip

CALENDAR_JS = r"""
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


def CalendarDialog():
    """The panel a clicked booking opens in (filled from its <template>)."""
    return Dialog(Div(cls="cd-body"), id="cal-dialog", cls="cal-dialog", aria_label="Booking details")


# ---------------- Page shell ----------------
def Page(title, *content, subtitle=None, active="/", actions=None, user=None, hero=False):
    """The page frame. `user` is the signed-in person (or None): it decides
    which navigation links show and what the top-right corner looks like."""
    return Html(
        Head(
            Meta(charset="utf-8"),
            Meta(name="viewport", content="width=device-width, initial-scale=1"),
            Title(f"{title} | Campus Booking"),
            Script(THEME_BOOT_JS),
            Link(rel="preconnect", href="https://fonts.googleapis.com"),
            Link(rel="stylesheet", href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap"),
            Style(CSS),
            Style(THEME_CSS),
            Style(DARK_CSS),
            Script(THEME_JS),
            Script(PICKER_JS),
            Script(MENU_JS),
            Script(RESOURCE_JS),
            Script(BUSIEST_JS),
            Script(CALENDAR_JS),
        ),
        Body(
            Header(
                Div(
                    A(Span(I(), I(), I(), cls="brand-shapes", aria_hidden="true"), "Campus Booking",
                      href="/", cls="brand"),
                    NavBar(user, active),
                    ProfileMenu(user),
                    cls="header-inner",
                ),
                cls="site-header",
            ),
            Section(
                Div(
                    Div(I(), I(), I(), cls="hero-art", aria_hidden="true") if hero else None,
                    H1(title),
                    P(subtitle, cls="muted") if subtitle else None,
                    Div(*actions, cls="actions") if actions else None,
                    cls="section-wrap",
                ),
                cls="page-header hero" if hero else "page-header",
            ),
            Main(Div(*content, cls="section-wrap"), cls="section-padding"),
            Footer(Div(P("Campus Resource Booking — FastHTML + Supabase prototype"), cls="section-wrap"), cls="site-footer"),
        ),
        lang="en", data_theme="bauhaus",
    )