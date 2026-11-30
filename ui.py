# ui.py
# ------------------------------------------------------------
# Presentation layer: CSS and reusable FastHTML UI components.
# No database access, no routing logic.
# ------------------------------------------------------------
from fasthtml.common import *

# third item = who can see the nav link: "all" or "staff"
NAV = [
    ("/", "Dashboard", "all"),
    ("/resources", "Resources", "all"),
    ("/bookings", "Bookings", "all"),
    ("/availability", "Availability", "all"),
    ("/reports", "Reports", "staff"),
]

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
.badge.inactive{background:#eceef5;color:var(--muted);}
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
  document.querySelectorAll('details.profile[open]').forEach(function (d) {
    if (!d.contains(e.target)) d.removeAttribute('open');
  });
});
document.addEventListener('keydown', function (e) {
  if (e.key !== 'Escape') return;
  document.querySelectorAll('details.profile[open]').forEach(function (d) {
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

  function mark(taken) {
    cards.forEach(function (c) {
      var input = c.querySelector('input');
      var isTaken = taken.indexOf(Number(input.value)) !== -1;
      c.classList.toggle('taken', isTaken);
      input.disabled = isTaken;
      if (isTaken) input.checked = false;
      c.querySelector('.rp-state').textContent = isTaken ? 'Booked' : 'Free';
    });
    count();
  }

  // Already holding something at this time? Then this is a request, not a booking.
  var notice = document.getElementById('overlap-notice');
  var submit = document.getElementById('submit-booking');
  var purpose = form.elements['purpose'];
  function needsApproval(mineNow) {
    var yes = mineNow.length > 0;
    if (notice) {
      notice.hidden = !yes;
      notice.querySelector('.overlap-list').textContent = mineNow.join(', ');
    }
    if (submit) submit.textContent = yes ? 'Request booking' : 'Confirm booking';
    if (purpose) purpose.required = yes;
  }
  if (notice && purpose) purpose.required = !notice.hidden;

  var latest = 0;
  function refresh() {
    var q = new URLSearchParams();
    fields.forEach(function (f) { q.set(f.name, f.value); });
    var mine = ++latest;
    fetch('/bookings/taken?' + q.toString(), { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data || mine === undefined || mine !== latest) return;
        mark(data.booked);
        needsApproval(data.mine || []);
      })
      .catch(function () {});   // offline: the server still checks on submit
  }
  fields.forEach(function (f) { if (f) f.addEventListener('change', refresh); });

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


def ResourcePicker(resources, selected="", booked=(), name="resource_id"):
    """Choose one resource from cards grouped by type.

    `booked` holds the IDs already taken for the slot shown when the page
    loads; RESOURCE_JS keeps that up to date as the date and times change.
    """
    if not resources:
        return Div(Div("Resource", cls="rp-title"),
                   Div("There are no resources available to book yet.", cls="rp-none"), cls="rp")
    groups = {}
    for r in resources:
        groups.setdefault(r["resource_type"], []).append(r)
    free_total = sum(1 for r in resources if r["resource_id"] not in booked)

    def card(r):
        taken = r["resource_id"] in booked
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
                 Div(detail, cls="rp-meta") if detail else None, cls="rp-text"),
            Span("Booked" if taken else "Free", cls="rp-state"),
            cls="rp-card taken" if taken else "rp-card",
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
        Strong("This will need staff approval"),
        Span("You already have "), Span(", ".join(mine), cls="overlap-list"),
        Span(" at this time. You can still ask for another resource, but it is only a request until a "
             "member of staff approves it. Say why you need both in Purpose."),
        cls="alert warn overlap", id="overlap-notice", role="status", hidden=not mine,
    )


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


# ---------------- Page shell ----------------
def Page(title, *content, subtitle=None, active="/", actions=None, user=None):
    """The page frame. `user` is the signed-in person (or None): it decides
    which navigation links show and what the top-right corner looks like."""
    role = user["role"] if user else None
    visible_nav = [n for n in NAV if user and (n[2] == "all" or role == "staff")]
    return Html(
        Head(
            Meta(charset="utf-8"),
            Meta(name="viewport", content="width=device-width, initial-scale=1"),
            Title(f"{title} | Campus Booking"),
            Style(CSS),
            Script(PICKER_JS),
            Script(MENU_JS),
            Script(RESOURCE_JS),
            Script(BUSIEST_JS),
        ),
        Body(
            Header(
                Div(
                    A("Campus Booking", href="/", cls="brand"),
                    Nav(*[A(label, href=path, cls="nav-link active" if active == path else "nav-link")
                          for path, label, _ in visible_nav]),
                    ProfileMenu(user),
                    cls="header-inner",
                ),
                cls="site-header",
            ),
            Section(
                Div(
                    H1(title),
                    P(subtitle, cls="muted") if subtitle else None,
                    Div(*actions, cls="actions") if actions else None,
                    cls="section-wrap",
                ),
                cls="page-header",
            ),
            Main(Div(*content, cls="section-wrap"), cls="section-padding"),
            Footer(Div(P("Campus Resource Booking — FastHTML + Supabase prototype"), cls="section-wrap"), cls="site-footer"),
        )
    )