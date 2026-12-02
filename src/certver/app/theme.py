"""Look: Umuzi's Poppins and logo with an editorial black-and-white feel: white page, black
ink, soft borders, a see-through header with underlined links, gentle easing,
reveal-on-scroll and smooth scrolling. Orange stays the one accent."""

from __future__ import annotations

import base64
from functools import cache
from html import escape
from pathlib import Path

ASSETS = Path(__file__).parent / "assets"
MARK_DARK = ASSETS / "umuzi_mark_dark.svg"  # for light backgrounds
MARK_LIGHT = ASSETS / "umuzi_mark_light.svg"  # for dark backgrounds

PAGE = "#FFFFFF"
SURFACE = "#F5F5F5"  # chips, stat boxes, tracks: one step off the white page
CARD = "#FFFFFF"
INK = "#000000"
SOFT_INK = "#333333"
MUTED = "#8A8A8A"
LINE = "#E6E6E6"
EASE = "cubic-bezier(.22, .8, .2, 1)"
ACCENT = "#FFA127"
AT_RISK = "#D94040"
WATCH = ACCENT
ON_TRACK = "#2E8B57"
RISK_COLOURS = {"At risk": AT_RISK, "Watch": WATCH, "On track": ON_TRACK}
MARK_DARK_URI = "data:image/svg+xml;base64," + base64.b64encode(MARK_DARK.read_bytes()).decode()
MARK_LIGHT_URI = "data:image/svg+xml;base64," + base64.b64encode(MARK_LIGHT.read_bytes()).decode()

CSS = f"""
<style>
html, body, .stApp, .stMarkdown, p, h1, h2, h3, h4, label, button, input, textarea {{
  font-family: 'Poppins', Arial, sans-serif;
}}
[data-testid="stIconMaterial"] {{ font-family: 'Material Symbols Rounded' !important; }}
.stApp {{ background: {PAGE}; color: {INK}; }}
.block-container {{ padding-top: 8.5rem; padding-bottom: 5rem; max-width: 1280px; }}

/* Header: logo left, menu as a floating white pill in the middle */
[data-testid="stHeader"] {{ height: 104px; background: {PAGE}; }}
[data-testid="stToolbar"] {{ height: 104px; padding: 0 32px; align-items: center; }}
[data-testid="stHeaderLogoContainer"] {{ height: 104px; align-items: center; }}
[data-testid="stHeaderLogo"] {{ height: 44px !important; }}
[data-testid="stTopNav"] {{
  position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); height: auto;
  width: 780px !important; max-width: calc(100% - 200px); justify-content: center;
  background: {CARD}; border-radius: 999px; padding: 7px; gap: 2px;
  box-shadow: 0 8px 28px rgba(15, 15, 15, .08); border: 1px solid {LINE};
}}
[data-testid="stTopNavLinkContainer"] {{ height: auto; }}
[data-testid="stTopNavLink"] {{
  height: auto !important; padding: 13px 26px !important; border-radius: 999px;
}}
[data-testid="stTopNavLink"] span, [data-testid="stTopNavLink"] p {{
  font-size: 1.05rem !important; font-weight: 500 !important; color: {SOFT_INK} !important;
}}
[data-testid="stTopNavLink"]:hover {{ background: {SURFACE} !important; }}

/* Type */
h1.uz-title {{ font-size: 2.8rem !important; font-weight: 700 !important;
  letter-spacing: -0.03em; line-height: 1.1; margin: 0 !important; padding: 0 !important; }}
.uz-sub {{ color: {MUTED}; margin: 8px 0 28px; font-size: .95rem; }}
h3 {{ font-size: 1.3rem !important; font-weight: 700 !important; letter-spacing: -.01em;
  padding: 2rem 0 .8rem !important; }}
.m {{ color: {MUTED}; font-size: .85rem; }}

/* Controls */
.stButton button, .stDownloadButton button, .stFormSubmitButton button,
[data-testid="stFileUploaderDropzone"] button {{
  border-radius: 999px !important; border: 1px solid {INK} !important;
  background: {INK} !important; padding: .55rem 1.4rem; font-weight: 500;
}}
.stButton button p, .stDownloadButton button p, .stFormSubmitButton button p,
[data-testid="stFileUploaderDropzone"] button p {{
  color: {CARD} !important; }}
[data-testid="stButtonGroup"] button {{
  background: {CARD} !important; border: 0 !important; border-radius: 999px !important;
  padding: 10px 22px !important; margin-right: 4px; }}
[data-testid="stButtonGroup"] button p {{ color: {SOFT_INK} !important; font-weight: 500; }}
[data-testid="stButtonGroup"] button[aria-checked="true"] {{ background: {INK} !important; }}
[data-testid="stButtonGroup"] button[aria-checked="true"] p {{ color: {CARD} !important; }}
.stButton button:hover, .stDownloadButton button:hover {{ opacity: .85; }}
div[data-baseweb="select"] > div, div[data-baseweb="input"] > div {{
  border-radius: 999px !important; background: {CARD} !important; border: 0 !important;
  min-height: 48px; padding-left: 10px;
}}
[data-testid="stSegmentedControl"] button {{ border-radius: 999px !important; }}
/* Table tools (download, search, full screen): light, with a label on hover */
[data-testid="stElementToolbar"] {{ background: {CARD}; border-radius: 999px; padding: 2px;
  box-shadow: 0 4px 16px rgba(15, 15, 15, .12); }}
[data-testid="stElementToolbar"] button {{ background: transparent !important;
  border: 0 !important; border-radius: 999px !important; color: {INK} !important; }}
[data-testid="stElementToolbar"] button:hover {{ background: {SURFACE} !important; }}
[data-testid="stElementToolbar"] svg, [data-testid="stElementToolbar"] span {{
  color: {INK} !important; fill: currentColor; }}
[data-testid="stDataFrame"] {{ background: {CARD}; border-radius: 24px; padding: 8px; }}
[data-testid="stFileUploaderDropzone"] [data-testid="stIconMaterial"] {{
  color: {CARD} !important; }}
[data-testid="stFileUploaderDropzone"] {{
  background: {CARD}; border-radius: 28px; border: 3px dashed {LINE}; padding: 40px;
}}

/* Tiles */
.uz-bento {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }}
.uz-tile {{ background: {CARD}; border-radius: 22px; padding: 26px; position: relative;
  overflow: hidden; min-height: 150px; border: 1px solid {LINE};
  transition: transform .5s {EASE}, box-shadow .5s {EASE}, border-color .5s {EASE}; }}
a.uz-tile:hover {{ box-shadow: 0 18px 40px rgba(0, 0, 0, .08); border-color: {INK}; }}
.uz-tile.s2 {{ grid-column: span 2; }}
.uz-tile.dark {{ background: {INK}; color: #fff; border-color: {INK}; }}
.uz-tile.accent {{ background: {ACCENT}; border-color: {ACCENT}; }}
.uz-tile .lab {{ font-size: .9rem; font-weight: 500; opacity: .7; }}
.uz-tile .num {{ font-size: 3.2rem; font-weight: 700; letter-spacing: -.03em; line-height: 1;
  margin-top: 12px; }}
.uz-tile .foot {{ margin-top: 14px; font-size: .88rem; opacity: .75; }}
.uz-tile.dark .foot {{ color: #B6B7C3; opacity: 1; }}
/* The Umuzi symbol, very large and cut off by the card edges (design option C) */
.uz-mark {{ position: absolute; right: -150px; top: -120px; width: 420px; opacity: .18;
  pointer-events: none; transition: transform 1.2s {EASE}; }}
.uz-tile.accent .uz-mark {{ right: -140px; top: -80px; width: 300px; opacity: .16; }}
a.uz-tile:hover .uz-mark {{ transform: rotate(14deg) scale(1.04); }}
.uz-tile > :not(.uz-mark) {{ position: relative; z-index: 1; }}
.uz-card.marked, .uz-person, .uz-profile {{ position: relative; overflow: hidden; }}
.uz-card.marked::after, .uz-person::after, .uz-profile::after {{ content: ""; position: absolute;
  background: url("{MARK_DARK_URI}") center / contain no-repeat; pointer-events: none; }}
.uz-card.marked::after {{ right: -110px; bottom: -110px; width: 260px; height: 260px;
  opacity: .05; }}
.uz-person::after {{ right: -50px; top: -50px; width: 140px; height: 140px; opacity: .06; }}
.uz-profile::after {{ right: -80px; top: -80px; width: 220px; height: 220px; opacity: .06; }}
.uz-card.marked > *, .uz-person > *, .uz-profile > * {{ position: relative; z-index: 1; }}
.uz-band {{ position: relative; overflow: hidden; background: {INK}; color: #fff;
  border-radius: 28px; padding: 60px 52px; min-height: 220px; margin-top: 48px; }}
.uz-band::after {{ content: ""; position: absolute; right: -120px; top: -140px; width: 520px;
  height: 520px; background: url("{MARK_LIGHT_URI}") center / contain no-repeat;
  opacity: .22; pointer-events: none; }}
.uz-band b {{ position: relative; z-index: 1; display: block; font-size: 2.4rem;
  font-weight: 700; letter-spacing: -.02em; }}
.uz-band span {{ position: relative; z-index: 1; opacity: .7; }}
.uz-card {{ background: {CARD}; border-radius: 28px; padding: 26px; height: 100%; }}
.uz-card .lab {{ font-size: .9rem; font-weight: 500; color: {MUTED}; margin-bottom: 10px; }}
.uz-rings {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 22px 18px;
  margin-top: 6px; }}
/* Completion dials: the arc draws in and the number counts up, one dial after another */
@property --uzn {{ syntax: "\\3C integer\\3E"; inherits: false; initial-value: 0; }}
.uz-dial {{ position: relative; display: inline-block; transition: transform .6s {EASE}; }}
.uz-dial svg {{ width: 100%; height: 100%; display: block; overflow: visible; }}
.uz-dial .track {{ fill: none; stroke: {SURFACE}; stroke-width: 9; }}
.uz-dial .arc {{ fill: none; stroke: var(--col); stroke-width: 9; stroke-linecap: round;
  stroke-dasharray: var(--v) var(--c);
  animation: uz-draw 1.7s {EASE} both; animation-delay: calc(var(--i) * 130ms + 150ms);
  transition: stroke-width .5s {EASE}; }}
@keyframes uz-draw {{ from {{ stroke-dasharray: 0 var(--c); }} }}
.uz-dial .num {{ position: absolute; inset: 0; display: grid; place-items: center;
  font-weight: 600; font-size: 1.05rem; letter-spacing: -.02em;
  --uzn: var(--n); counter-reset: uzn var(--uzn);
  animation: uz-count 1.7s {EASE} both; animation-delay: calc(var(--i) * 130ms + 150ms); }}
.uz-dial .num::after {{ content: counter(uzn) "%"; }}
.uz-dial .num.none::after {{ content: none; }}
@keyframes uz-count {{ from {{ --uzn: 0; }} }}
a.uz-ring:hover .uz-dial {{ transform: translateY(-5px) scale(1.06); }}
a.uz-ring:hover .uz-dial .arc {{ stroke-width: 12; }}
.uz-ring small {{ display: block; color: {MUTED}; font-size: .74rem; margin-top: 2px; }}
@media (prefers-reduced-motion: reduce) {{
  .uz-dial .arc, .uz-dial .num {{ animation: none; }}
}}
.uz-ring {{ text-align: center; }} .uz-ring b {{ display: block; font-size: .85rem;
  font-weight: 600; margin-top: 6px; }}
.uz-li {{ display: flex; justify-content: space-between; padding: 9px 0;
  border-bottom: 1px dashed {LINE}; font-size: .92rem; }}
.uz-li:last-child {{ border: 0; }}

/* Status and chips */
.uz-status {{ display: inline-flex; align-items: center; gap: 7px; font-size: .82rem;
  font-weight: 600; padding: 5px 12px; border-radius: 99px; background: {SURFACE}; }}
.uz-status i {{ width: 8px; height: 8px; border-radius: 50%; background: {MUTED}; }}
.uz-status.r i {{ background: {AT_RISK}; }} .uz-status.r {{ color: {AT_RISK}; }}
.uz-status.w i {{ background: {ACCENT}; }} .uz-status.g i {{ background: {ON_TRACK}; }}
.uz-chip {{ display: inline-block; background: {SURFACE}; border-radius: 99px; padding: 6px 13px;
  font-size: .8rem; }}
.uz-chip.bad {{ background: {INK}; color: #fff; font-weight: 600; }}
.chips {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }}

/* People */
.uz-people {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; }}
.uz-person {{ background: {CARD}; border-radius: 24px; padding: 22px; display: flex;
  flex-direction: column; gap: 14px; }}
.uz-person .top {{ display: flex; gap: 14px; align-items: center; }}
.uz-person h4 {{ margin: 0; font-size: 1.02rem; font-weight: 600; padding: 0; }}
.uz-av, .uz-bigav {{ width: 52px; height: 52px; border-radius: 16px; display: grid;
  place-items: center; font-weight: 700; flex: none; background: {SURFACE}; color: {INK}; }}
.uz-av.r, .uz-bigav.r {{ background: {INK}; color: #fff; }}
.uz-av.w, .uz-bigav.w {{ background: {ACCENT}; color: {INK}; }}
.uz-bigav {{ width: 110px; height: 110px; border-radius: 32px; font-size: 2.4rem; }}

/* Profile and timeline */
.uz-profile {{ background: {CARD}; border-radius: 28px; padding: 28px; }}
.uz-profile h2 {{ margin: 18px 0 2px; font-size: 1.7rem; font-weight: 700; padding: 0; }}
.uz-profile .chips {{ margin-top: 14px; }}
.uz-stats {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 22px; }}
.uz-stats div {{ background: {SURFACE}; border-radius: 18px; padding: 14px 16px; }}
.uz-stats span {{ font-size: .78rem; color: {MUTED}; }}
.uz-stats b {{ display: block; font-size: 1.5rem; font-weight: 700; }}
.uz-warn {{ margin-top: 16px; border-left: 4px solid {ACCENT}; background: {SURFACE};
  border-radius: 12px; padding: 12px 14px; font-size: .85rem; color: {SOFT_INK}; }}
.uz-timeline {{ background: {CARD}; border-radius: 28px; padding: 6px 30px 18px; }}
.uz-timeline h3 {{ padding-top: 1.3rem !important; }}
.uz-step {{ display: grid; grid-template-columns: 22px 1fr auto; gap: 16px; align-items: center;
  padding: 14px 0; border-bottom: 1px dashed {LINE}; font-size: .92rem; }}
.uz-step:last-child {{ border: 0; }}
.uz-step i {{ width: 12px; height: 12px; border-radius: 50%; background: {LINE};
  box-shadow: 0 0 0 5px {SURFACE}; }}
.uz-step i.bad {{ background: {AT_RISK}; }} .uz-step i.ok {{ background: {ON_TRACK}; }}
.uz-step small {{ color: {MUTED}; }}
.uz-step .right {{ display: flex; gap: 12px; align-items: center; }}
.uz-step a {{ color: {INK}; font-weight: 500; font-size: .85rem; }}

/* Cohorts */
.uz-cohorts {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; }}
.uz-cohort {{ background: {CARD}; border-radius: 28px; padding: 24px; display: grid;
  grid-template-columns: 1fr auto; gap: 10px; align-items: center; }}
.uz-cohort h4 {{ margin: 0 0 4px; font-size: 1.1rem; font-weight: 600; padding: 0; }}
.uz-cohort .blocks {{ grid-column: span 2; display: flex; gap: 6px; margin-top: 8px; }}
.uz-cohort .blocks div {{ flex: 1; border-radius: 12px; padding: 8px 4px; font-size: .75rem;
  text-align: center; font-weight: 600; border: 2px solid {LINE}; }}
.uz-cohort .blocks .empty {{ color: {LINE}; }}

/* Checks, notes, upload */
.uz-check {{ background: {CARD}; border-radius: 24px; padding: 20px 24px; display: grid;
  grid-template-columns: auto 1fr auto; gap: 18px; align-items: center; margin-bottom: 12px; }}
.uz-check .ic {{ width: 44px; height: 44px; border-radius: 14px; background: {ACCENT};
  display: grid; place-items: center; font-weight: 700; }}
.uz-tip {{ background: {INK}; color: #fff; border-radius: 24px; padding: 20px 26px;
  margin-bottom: 18px; display: flex; gap: 16px; align-items: center; font-size: .92rem; }}
.uz-tip b {{ color: {ACCENT}; white-space: nowrap; }}
.uz-matches {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }}
.uz-match {{ background: {CARD}; border-radius: 20px; padding: 16px 18px; display: flex;
  flex-direction: column; gap: 4px; }}
.uz-match .uz-status {{ align-self: flex-start; margin-bottom: 6px; }}

/* Links that look like cards */
a.uz-tile, a.uz-cohort, a.uz-ring {{ color: {INK} !important;
  text-decoration: none !important; transition: transform .12s ease; }}
a.uz-tile, a.uz-ring {{ display: block; }}
a.uz-tile.dark {{ color: #fff !important; }}
.uz-person h4 a {{ color: {INK} !important; text-decoration: none; }}
.uz-person h4 a:hover {{ text-decoration: underline; }}
a.uz-tile:hover, a.uz-cohort:hover {{ transform: translateY(-2px); }}
.uz-done {{ font-size: .8rem; color: {ON_TRACK}; font-weight: 500; }}
.uz-done.none {{ color: {MUTED}; font-weight: 400; }}
.uz-check.ok .ic {{ background: {ON_TRACK}; color: #fff; }}
.uz-legend {{ display: flex; gap: 18px; flex-wrap: wrap; font-size: .8rem; color: {SOFT_INK};
  margin: 14px 0 0; }}
.uz-legend i {{ display: inline-block; width: 10px; height: 10px; border-radius: 50%;
  margin-right: 7px; }}
.uz-why {{ background: {CARD}; border-radius: 18px; padding: 14px 18px; margin: 0 0 16px;
  font-size: .92rem; color: {SOFT_INK}; }}
[data-testid="stExpander"] details {{ background: {CARD}; border-radius: 20px; border: 0; }}
[data-testid="stTabs"] button p {{ font-size: 1rem; font-weight: 500; }}
[data-testid="stForm"] {{ background: {CARD}; border-radius: 24px; border: 0; padding: 20px; }}

/* Bottom tab bar: phones only */
.uz-mnav {{ display: none; }}

@media (max-width: 900px) {{
  .uz-bento, .uz-matches {{ grid-template-columns: 1fr 1fr; }}
  .uz-people, .uz-cohorts {{ grid-template-columns: 1fr 1fr; }}
}}
@media (max-width: 640px) {{
  [data-testid="stHeader"], [data-testid="stToolbar"],
  [data-testid="stHeaderLogoContainer"] {{ height: 64px; }}
  [data-testid="stToolbar"] {{ padding: 0 16px; }}
  [data-testid="stHeaderLogo"] {{ height: 32px !important; }}
  [data-testid="stTopNav"], [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"],
  [data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapseButton"] {{
    display: none !important; }}
  .block-container {{ padding: 4.5rem 1rem 7rem !important; }}
  h1.uz-title {{ font-size: 2rem !important; }}
  .uz-sub {{ margin-bottom: 18px; font-size: .88rem; }}
  .uz-bento {{ gap: 10px; }}
  .uz-tile {{ padding: 18px; border-radius: 22px; min-height: 112px; }}
  .uz-tile .num {{ font-size: 2.3rem; margin-top: 8px; }}
  .uz-tile .foot {{ font-size: .8rem; margin-top: 8px; }}
  .uz-mark {{ width: 300px; right: -120px; top: -90px; }}
  .uz-tile.accent .uz-mark {{ width: 200px; right: -90px; top: -50px; }}
  .uz-band {{ padding: 40px 26px; min-height: 170px; border-radius: 22px; }}
  .uz-band b {{ font-size: 1.7rem; }}
  .uz-band::after {{ width: 340px; height: 340px; right: -110px; top: -90px; }}
  .uz-card, .uz-profile {{ padding: 20px; border-radius: 22px; }}
  .uz-rings {{ gap: 14px 10px; }}
  .uz-ring .uz-dial {{ width: 76px !important; height: 76px !important; }}
  .uz-dial .num {{ font-size: .9rem; }}
  .uz-ring b {{ font-size: .75rem; }}
  .uz-people, .uz-cohorts, .uz-matches {{ grid-template-columns: 1fr; gap: 10px; }}
  .uz-person, .uz-cohort {{ border-radius: 22px; padding: 18px; }}
  .uz-bigav {{ width: 76px; height: 76px; border-radius: 22px; font-size: 1.7rem; }}
  .uz-timeline {{ padding: 4px 18px 12px; border-radius: 22px; }}
  .uz-step {{ grid-template-columns: 14px 1fr; gap: 12px; }}
  .uz-step .right {{ grid-column: 2; }}
  .uz-check {{ grid-template-columns: auto 1fr; padding: 16px; gap: 12px; }}
  .uz-check .chips {{ grid-column: 2; }}
  .uz-tip {{ flex-direction: column; align-items: flex-start; gap: 6px; padding: 16px 18px; }}
  [data-testid="stFileUploaderDropzone"] {{ padding: 24px; }}
  .uz-mnav {{
    display: flex; position: fixed; left: 10px; right: 10px; bottom: 10px; z-index: 999990;
    background: {CARD}; border-radius: 24px; padding: 6px;
    box-shadow: 0 8px 30px rgba(15, 15, 15, .16); justify-content: space-between;
  }}
  .uz-mnav a {{ flex: 1; display: flex; flex-direction: column; align-items: center; gap: 3px;
    padding: 8px 2px; border-radius: 18px; color: {SOFT_INK} !important; font-size: .66rem;
    font-weight: 500; text-decoration: none !important; white-space: nowrap;
    letter-spacing: -.01em; }}
  .uz-mnav svg {{ width: 21px; height: 21px; stroke: currentColor; fill: none;
    stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }}
  .uz-mnav a.on {{ background: {INK}; color: {CARD} !important; }}
}}

/* Soft borders instead of grey fills on a white page */
.uz-card, .uz-person, .uz-profile, .uz-timeline, .uz-cohort, .uz-check, .uz-match,
[data-testid="stDataFrame"] {{ border: 1px solid {LINE}; }}
.uz-person, .uz-cohort, .uz-check, .uz-match {{ transition: transform .5s {EASE},
  box-shadow .5s {EASE}, border-color .5s {EASE}; }}
.uz-person:hover, .uz-check:hover {{ border-color: {INK};
  box-shadow: 0 14px 34px rgba(0, 0, 0, .07); }}

/* Reveal on scroll (browsers that support scroll-driven animation), gentle fade elsewhere */
@keyframes uz-up {{ from {{ opacity: 0; transform: translateY(42px); }}
  to {{ opacity: 1; transform: none; }} }}
.uz-reveal {{ animation: uz-up .9s {EASE} both; }}
@supports (animation-timeline: view()) {{
  .uz-reveal {{ animation: uz-up linear both; animation-timeline: view();
    animation-range: entry 0% cover 28%; }}
}}
@media (prefers-reduced-motion: reduce) {{
  .uz-reveal {{ animation: none !important; transition: none !important; }}
}}
</style>
"""


@cache
def svg_data_uri(path: Path) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(path.read_bytes()).decode()


def active_nav(url_path: str) -> str:
    """Streamlit marks the current page only with a generated class, so style it by link."""
    target = f'a[href$="/{url_path}"]' if url_path else 'a[href$="/"]'
    return (
        f"<style>[data-testid='stTopNavLink']:is({target}) {{ background: {INK} !important; }}"
        f"[data-testid='stTopNavLink']:is({target}) span,"
        f"[data-testid='stTopNavLink']:is({target}) p {{ color: #fff !important; }}</style>"
    )


def header(title: str, sub: str = "") -> str:
    line = f'<p class="uz-sub">{escape(sub)}</p>' if sub else '<div style="height:24px"></div>'
    return f'<h1 class="uz-title">{escape(title)}</h1>{line}'


# Bottom tab bar for phones: (url path, label, SVG path data).
MOBILE_NAV = (
    ("", "Overview", "M4 4h7v8H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 14h7v6H4z"),
    ("follow-ups", "Follow-ups", "M5 21V4h12l-2.5 4L17 12H5"),
    ("learners", "Learners", "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c1-4 4-6 8-6s7 2 8 6"),
    (
        "cohorts",
        "Cohorts",
        "M8 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM16 11a3 3 0 1 0 0-6 3 3 0 0 0 0 "
        "6zM2 20c1-3 3-5 6-5s5 2 6 5M13 16c1-1 2-1 3-1 3 0 5 2 6 5",
    ),
    ("payouts", "Payouts", "M3 7h18v10H3zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 7V5h12v2"),
    (
        "data",
        "Data",
        "M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 6v12c0 1.7 3.6 3 8 3"
        "s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
    ),
)


def mobile_nav(active: str) -> str:
    """Streamlit folds its menu into a hidden sidebar on phones; this bar replaces it."""
    links = "".join(
        f'<a href="./{path}" target="_self" class="{"on" if path == active else ""}">'
        f'<svg viewBox="0 0 24 24"><path d="{d}"/></svg>{label}</a>'
        for path, label, d in MOBILE_NAV
    )
    return f'<nav class="uz-mnav">{links}</nav>'


# Smooth scrolling (Lenis) on Streamlit's scroll container. Skipped for people who ask for
# less motion; touch devices keep their own scrolling.
SMOOTH_SCROLL = """
<script>
(function () {
  const w = window.parent && window.parent.document ? window.parent : window;
  if (w.__uzSmooth || w.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  w.__uzSmooth = true;
  const s = w.document.createElement("script");
  s.src = "https://cdn.jsdelivr.net/npm/lenis@1.1.13/dist/lenis.min.js";
  s.onload = function () {
    const start = function () {
      const main = w.document.querySelector('[data-testid="stMain"]');
      if (!main || !main.firstElementChild) return setTimeout(start, 300);
      const lenis = new w.Lenis({ wrapper: main, content: main.firstElementChild,
        lerp: 0.09, smoothWheel: true, wheelMultiplier: 0.9 });
      const raf = function (t) { lenis.raf(t); w.requestAnimationFrame(raf); };
      w.requestAnimationFrame(raf);
    };
    start();
  };
  w.document.head.appendChild(s);
})();
</script>
"""
