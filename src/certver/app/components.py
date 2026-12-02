"""HTML pieces for the app (layout C in the umuzi.org palette). Every value from the
tracker goes through `escape`, since names and notes are typed by people."""

from __future__ import annotations

import math
from html import escape
from urllib.parse import urlencode

import pandas as pd

from certver.app import theme

RISK_CLASS = {"At risk": "r", "Watch": "w", "On track": "g"}


def missing(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def link(page: str, **params: str) -> str:
    """A link to another page of the app, with its filters in the address (shareable)."""
    q = urlencode({k: v for k, v in params.items() if v})
    return escape(f"./{page}" + (f"?{q}" if q else ""), quote=True)


def text(v) -> str:
    return "" if missing(v) else escape(str(v))


def pct(v) -> str:
    return "–" if missing(v) else f"{v:.0%}"


def num(v) -> str:
    return "–" if missing(v) else f"{int(v):,}".replace(",", " ")


def initials(name: str) -> str:
    return escape("".join(w[0] for w in str(name).split()[:2]).upper())


def band(p) -> str:
    """Colour for a completion share: red below 60%, orange below 80%, else ink."""
    if missing(p):
        return theme.LINE
    return theme.AT_RISK if p < 0.6 else theme.WATCH if p < 0.8 else theme.INK


def ring(p, size: int = 96) -> str:
    r = 38
    c = 2 * math.pi * r
    v = 0 if missing(p) else max(0.0, min(1.0, p))
    return (
        f'<svg viewBox="0 0 92 92" width="{size}" height="{size}">'
        f'<circle cx="46" cy="46" r="{r}" fill="none" stroke="{theme.SURFACE}" stroke-width="10"/>'
        f'<circle cx="46" cy="46" r="{r}" fill="none" stroke="{band(p)}" stroke-width="10" '
        f'stroke-linecap="round" stroke-dasharray="{c * v:.1f} {c:.1f}" '
        f'transform="rotate(-90 46 46)"/>'
        f'<text x="46" y="52" text-anchor="middle" font-family="Poppins" font-weight="600" '
        f'font-size="17" fill="{theme.INK}">{pct(p)}</text></svg>'
    )


def tile(
    label: str, value: str, foot: str = "", kind: str = "", span: int = 1, href: str = ""
) -> str:
    """kind: '' white, 'dark' black with the Umuzi mark, 'accent' orange. `foot` is HTML
    built by the caller; `href` comes from `link`."""
    mark = (
        f'<img class="uz-mark" src="{theme.svg_data_uri(theme.MARK_LIGHT)}" alt=""/>'
        if kind == "dark"
        else ""
    )
    tag, attrs = ("a", f' href="{href}" target="_self"') if href else ("div", "")
    return (
        f'<{tag} class="uz-tile {kind} s{span}"{attrs}><div class="lab">{escape(label)}</div>'
        f'<div class="num">{escape(value)}</div>'
        f"{f'<div class=foot>{foot}</div>' if foot else ''}{mark}</{tag}>"
    )


def bento(*tiles: str) -> str:
    return f'<div class="uz-bento">{"".join(tiles)}</div>'


def status(risk: str) -> str:
    cls = RISK_CLASS.get(risk, "n")
    return f'<span class="uz-status {cls}"><i></i>{text(risk)}</span>'


def chip(value: str, strong: bool = False) -> str:
    """`value` must already be escaped."""
    return f'<span class="uz-chip{" bad" if strong else ""}">{value}</span>'


def outcome_line(outcome: dict | None) -> str:
    if not outcome:
        return '<div class="uz-done none">No follow-up logged</div>'
    note = f" · {text(outcome['note'])}" if outcome.get("note") else ""
    return (
        f'<div class="uz-done">{text(outcome["kind"])} · {text(str(outcome["at"])[:10])} · '
        f"{text(outcome['by'])}{note}</div>"
    )


def person_card(row: pd.Series, outcome: dict | None = None) -> str:
    risk = row.get("At-Risk Status", "")
    gone = row.get("Missing") or 0
    chips = [
        chip(f"{num(gone)} missing", strong=bool(gone)),
        chip(f"{pct(row.get('Completion %'))} turned in"),
    ]
    last = text(row.get("Last Turned In"))
    chips.append(chip(f"Last: {last}" if last else "Nothing turned in"))
    notes = text(row.get("Notes"))
    href = link("learners", key=str(row.get("Learner Key", "")))
    return (
        f'<div class="uz-person"><div class="top">'
        f'<div class="uz-av {RISK_CLASS.get(risk, "n")}">{initials(row.get("Learner", ""))}'
        f'</div><div><h4><a href="{href}" target="_self">{text(row.get("Learner"))}</a></h4>'
        f'<div class="m">{text(row.get("Cohort"))} · {text(row.get("Current Block"))}</div>'
        f"</div></div><div class=chips>{''.join(chips)}</div>"
        f"{f'<div class=m>{notes}</div>' if notes else ''}{outcome_line(outcome)}</div>"
    )


def people(rows: pd.DataFrame, outcomes: dict[str, dict] | None = None) -> str:
    outcomes = outcomes or {}
    cards = "".join(person_card(r, outcomes.get(r["Learner Key"])) for _, r in rows.iterrows())
    return f'<div class="uz-people">{cards}</div>'


def cohort_card(
    name: str, blocks: pd.DataFrame, retention: dict, risk: dict, change: float | None = None
) -> str:
    due = blocks["Due"].sum()
    done = blocks["Turned In"].sum()
    p = done / due if due else None
    cells = []
    for n in range(1, 5):
        b = blocks[blocks["Block"].str.startswith(f"Block {n}")]
        if b.empty:
            cells.append(f'<div class="empty">B{n}<br>–</div>')
        else:
            v = b.iloc[0]["Completion %"]
            cells.append(f'<div style="border-color:{band(v)}">B{n}<br>{pct(v)}</div>')
    trend = ""
    if change is not None and not missing(change):
        trend = f" · {change * 100:+.0f} pts this week"
    return (
        f'<a class="uz-cohort" href="{link("cohorts", cohort=name)}" target="_self">'
        f'<div><h4>{text(name)}</h4><div class="m">'
        f"{num(retention.get('Active'))} active · {num(risk.get('At risk', 0))} at risk · "
        f"{num(blocks['Missing'].sum())} missing{escape(trend)}</div></div>{ring(p, 84)}"
        f'<div class="blocks">{"".join(cells)}</div></a>'
    )


def rings(items: list[tuple[str, str, float | None]]) -> str:
    """(cohort, label, completion): each ring links to its cohort."""
    cells = "".join(
        f'<a class="uz-ring" href="{link("cohorts", cohort=c)}" target="_self">{ring(p)}'
        f"<b>{text(n)}</b></a>"
        for c, n, p in items
    )
    return f'<div class="uz-rings">{cells}</div>'


def legend() -> str:
    items = [
        (theme.INK, "80% or more of due work turned in"),
        (theme.ACCENT, "60–79%"),
        (theme.AT_RISK, "Below 60%"),
    ]
    dots = "".join(f'<span><i style="background:{c}"></i>{escape(t)}</span>' for c, t in items)
    return f'<div class="uz-legend">{dots}</div>'


def list_rows(rows: list[tuple[str, str]]) -> str:
    return "".join(
        f'<div class="uz-li"><span>{text(a)}</span><b>{text(b)}</b></div>' for a, b in rows
    )


def outcomes_list(rows: list[dict]) -> str:
    if not rows:
        return '<p class="m">No follow-ups logged yet.</p>'
    out = []
    for r in rows:
        note = f"<br><span class=m>{text(r['note'])}</span>" if r.get("note") else ""
        nxt = f"<br><span class=m>Next: {text(r['next_step'])}</span>" if r.get("next_step") else ""
        when = text(str(r["at"])[:16].replace("T", " "))
        out.append(
            f'<div class="uz-li"><span><b>{text(r["kind"])}</b> · {text(r["by"])}{note}{nxt}'
            f'</span><span class="m">{when}</span></div>'
        )
    return "".join(out)


def profile(row: pd.Series) -> str:
    risk = row.get("At-Risk Status", "")
    stats = [
        ("Completion", pct(row.get("Completion %"))),
        ("Turned in", f"{num(row.get('Turned In'))} of {num(row.get('Due'))}"),
        ("Missing", num(row.get("Missing"))),
        ("Late", num(row.get("Late"))),
        ("Average grade", pct(row.get("Avg Grade %"))),
        ("Milestones", f"R{num(row.get('Milestones Earned (R)'))}"),
    ]
    grid = "".join(f"<div><span>{a}</span><b>{escape(b)}</b></div>" for a, b in stats)
    check = text(row.get("Check"))
    return (
        f'<div class="uz-profile"><div class="uz-bigav {RISK_CLASS.get(risk, "n")}">'
        f"{initials(row.get('Learner', ''))}</div><h2>{text(row.get('Learner'))}</h2>"
        f'<div class="m">{text(row.get("Cohort"))} · {text(row.get("Current Block"))}</div>'
        f'<div class="chips">{status(risk) if risk in RISK_CLASS else ""}'
        f"{chip(text(row.get('Status')))}</div>"
        f'<div class="uz-stats">{grid}</div>'
        f"{f'<div class=uz-warn>{check}</div>' if check else ''}</div>"
    )


def short_block(block: str) -> str:
    return str(block).split(":")[0]


def timeline(work: pd.DataFrame) -> str:
    if work.empty:
        return '<div class="uz-timeline"><h3>Work</h3><p class="m">No work yet.</p></div>'
    steps = []
    for _, w in work.iterrows():
        s = str(w.get("Status", ""))
        cls = "bad" if s == "Missing" else "ok" if s in ("Turned in", "Returned") else ""
        late = " · late" if w.get("Late") == "Yes" else ""
        grade = f" · {pct(w.get('Grade %'))}" if not missing(w.get("Grade %")) else ""
        url = str(w.get("Submission Link") or "")
        open_ = (
            f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener">Open</a>'
            if url.startswith("https://classroom.google.com/")
            else ""
        )
        steps.append(
            f'<div class="uz-step"><i class="{cls}"></i><div>{text(w.get("Gig Name"))}<br>'
            f"<small>{text(w.get('Type'))} · {text(short_block(w.get('Block', '')))} · due "
            f"{text(w.get('End Date')) or '–'}{late}{grade}</small></div>"
            f'<div class="right">{chip(text(s), strong=s == "Missing")}{open_}</div></div>'
        )
    return f'<div class="uz-timeline"><h3>Work</h3>{"".join(steps)}</div>'


def check_card(row: pd.Series, decision: dict | None = None) -> str:
    done = (
        f'<div class="uz-done">{text(decision["decision"])} · {text(decision["by"])} · '
        f"{text(str(decision['at'])[:10])}</div>"
        if decision
        else ""
    )
    return (
        f'<div class="uz-check{" ok" if decision else ""}"><div class="ic">'
        f"{'✓' if decision else '!'}</div><div><b>{text(row['Learner Key'])}</b>"
        f'<div class="m">{text(row["Check"])}</div>{done}</div><div class="chips">'
        f"{chip(text(row['Status']))}{chip(pct(row.get('Completion %')))}</div></div>"
    )


def match_card(name: str, cohort: str, match: str, key: str) -> str:
    cls = {"Found": "g", "Possibly": "w"}.get(match, "r")
    label = {"Possibly": "Possible match"}.get(match, match)
    return (
        f'<div class="uz-match"><span class="uz-status {cls}"><i></i>{escape(label)}</span>'
        f"<b>{text(name)}</b><div class=m>{text(cohort)}</div>"
        f'<div class="m">{text(key) or "Not in Classroom"}</div></div>'
    )


def matches(rows: pd.DataFrame) -> str:
    cards = "".join(
        match_card(r["Learner"], r["Cohort"], r["Match"], r["Learner Key"])
        for _, r in rows.iterrows()
    )
    return f'<div class="uz-matches">{cards}</div>'


def note(body: str, title: str = "") -> str:
    head = f"<b>{escape(title)}</b>" if title else ""
    return f'<div class="uz-tip">{head}<span>{escape(body)}</span></div>'


def why(line: str) -> str:
    return f'<div class="uz-why">{escape(line)}</div>'


def wave(values: list[float], width: int = 900, height: int = 330) -> str:
    """A waveform with one peak per learner: taller means more due work turned in.
    Peaks alternate up and down around the middle, like a sound wave."""
    vals = [0.0 if missing(v) else max(0.0, min(1.0, float(v))) for v in values] or [0.0]
    mid = height / 2
    step = width / (len(vals) + 1)
    pts = [(0.0, mid)]
    for i, v in enumerate(vals, start=1):
        amp = (0.12 + 0.82 * v) * (height * 0.42)
        pts.append((i * step, mid - amp if i % 2 else mid + amp))
    pts.append((float(width), mid))
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    for (x0, y0), (x1, y1) in zip(pts, pts[1:], strict=False):
        cx = (x0 + x1) / 2
        d += f" C{cx:.1f},{y0:.1f} {cx:.1f},{y1:.1f} {x1:.1f},{y1:.1f}"
    return (
        f'<svg class="wave" viewBox="0 0 {width} {height}" preserveAspectRatio="none" '
        f'aria-hidden="true"><path d="{d}" fill="none" stroke="#fff" stroke-width="1.4" '
        'vector-effect="non-scaling-stroke"/>'
        f'<line x1="0" y1="{mid}" x2="{width}" y2="{mid}" stroke="#fff" stroke-opacity=".35" '
        'stroke-width="1" vector-effect="non-scaling-stroke"/></svg>'
    )


def tag(text_: str, kind: str = "") -> str:
    return f'<span class="uz-tag {kind}">{escape(text_)}</span>'


def feature_card(
    name: str,
    blocks: pd.DataFrame,
    learners: pd.DataFrame,
    retention: dict,
    risk: dict,
) -> str:
    """A cohort as a big black card: tags, name, completion in words, a View button, and a
    waveform of its active learners. The caption below names what the numbers are."""
    due = blocks["Due"].sum()
    p = blocks["Turned In"].sum() / due if due else None
    latest = blocks.sort_values("Block").iloc[-1]["Block"] if len(blocks) else ""
    tags = [tag(short_block(latest))]
    at_risk = int(risk.get("At risk", 0))
    if at_risk:
        tags.append(tag(f"{at_risk} at risk", "accent"))
    # One peak per learner with work due; learners with nothing due yet aren't drawn.
    values = learners.sort_values("Learner Key")["Completion %"].dropna().tolist()
    line = f"{pct(p)} of due work turned in" if p is not None else "Nothing due yet"
    href = link("cohorts", cohort=name)
    return (
        f'<div class="uz-reveal"><a class="uz-feature" href="{href}" target="_self">'
        f"{wave(values)}<div class=body>{''.join(tags)}<h2>{text(name)}</h2>"
        f'<div class="line">{escape(line)}</div><span class="uz-view">View</span></div></a>'
        f'<div class="uz-cap"><span>{num(retention.get("Active"))} active · '
        f"{num(blocks['Missing'].sum())} missing · each peak is a learner with work due"
        f"</span><span>{text(name)}</span></div></div>"
    )
