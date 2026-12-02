"""Layout of the cohort tracker spreadsheet (`certver cohorts`).

Every update rewrites the values and re-applies formatting (after removing the old chart and
colour rules), so the layout can change without making a new spreadsheet. Cells people own
(override, type, Same As, notes, milestone rules, the learner picked in Learner View) are kept.
"""

from datetime import date, datetime

from certver.cohorts import (
    BLOCK_COLUMNS,
    CLASS_COLUMNS,
    GIG_COLUMNS,
    LEARNER_COLUMNS,
    MILESTONE_COLUMNS,
    PARTICIPANT_COLUMNS,
    PLAN_COLUMNS,
    RETENTION_COLUMNS,
    RISK_COMPLETION,
    RISK_MISSING,
    TYPE_COLUMNS,
    WATCH_COMPLETION,
    WORK_TYPES,
    Report,
)
from certver.sheet.schema import a1

DASHBOARD, GIGS, PARTICIPANTS, LEARNERS, VIEW, ABOUT, CLASSES, MILESTONES = (
    "Dashboard",
    "Gig Register",
    "Participants",
    "Learners",
    "Learner View",
    "How to read",
    "Classes",
    "Milestones",
)
# Tab IDs are fixed (an existing sheet keeps them); TABS is the order people see.
SHEET_IDS = {
    DASHBOARD: 0,
    GIGS: 1,
    PARTICIPANTS: 2,
    LEARNERS: 3,
    VIEW: 4,
    ABOUT: 5,
    CLASSES: 6,
    MILESTONES: 7,
}
TABS = (
    DASHBOARD,
    ABOUT,
    VIEW,
    LEARNERS,
    GIGS,
    PARTICIPANTS,
    CLASSES,
    MILESTONES,
)
DATA_TABS = {
    GIGS: GIG_COLUMNS,
    PARTICIPANTS: PARTICIPANT_COLUMNS,
    LEARNERS: LEARNER_COLUMNS,
    CLASSES: CLASS_COLUMNS,
    MILESTONES: MILESTONE_COLUMNS,
}
DATE_COLUMNS = {"Start Date", "End Date", "Turned In Date", "Last Turned In", "XPL End Date"}

RED, AMBER, GREEN = (
    {"red": 0.96, "green": 0.8, "blue": 0.8},
    {"red": 1.0, "green": 0.92, "blue": 0.7},
    {"red": 0.82, "green": 0.93, "blue": 0.83},
)
HEADER_BG = {"red": 0.16, "green": 0.25, "blue": 0.38}
WHITE = {"red": 1, "green": 1, "blue": 1}
RISK_COLOURS = (("At risk", RED), ("Watch", AMBER), ("On track", GREEN))
MILESTONE_COLOURS = (("Not yet", RED), ("In progress", AMBER), ("Eligible", GREEN))
COLOURED = {"At-Risk Status": RISK_COLOURS} | {
    f"Block {b} Milestone": MILESTONE_COLOURS for b in range(1, 5)
}

# Dashboard layout (fixed rows so the chart and formats stay put).
KPI_ROW = 4
BLOCK_HEADER_ROW, BLOCK_ROWS = 8, 16
CHART_ROW = 26  # chart sits under the block table
SECTIONS_START = 52
RISK_COLUMNS = (
    "Learner",
    "Cohort",
    "Current Block",
    "Missing",
    "Late",
    "Completion %",
    "Last Turned In",
)
ATTENTION_COLUMNS = (
    "Gig Name",
    "Cohort",
    "Block",
    "Type",
    "End Date",
    "Missing",
    "Completion %",
    "Gig Manager",
)
CHECK_COLUMNS = ("Learner Key", "Cohort", "Status", "Check")
# (key, title, columns, rows) in the order they appear under the chart.
SECTIONS = (
    ("retention", "Retention: learners still in their cohort's latest block", RETENTION_COLUMNS, 8),
    ("types", "By type of work: gigs compared with learning, admin and surveys", TYPE_COLUMNS, 4),
    ("plan", "Plan compared with Classroom (from the Gig Management sheet)", PLAN_COLUMNS, 10),
    (
        "risk",
        f"Learners at risk: {RISK_MISSING} or more missing, or under {RISK_COMPLETION:.0%} done",
        RISK_COLUMNS,
        30,
    ),
    ("attention", "Closed gigs with missing work: chase these first", ATTENTION_COLUMNS, 20),
    ("check", "Accounts to check: same name twice in one cohort", CHECK_COLUMNS, 10),
)


def section_rows() -> dict[str, int]:
    """Header row (1-based) of each Dashboard section."""
    rows, row = {}, SECTIONS_START
    for key, _title, _columns, count in SECTIONS:
        rows[key] = row + 1
        row += count + 4
    return rows


def col(columns: tuple[str, ...], name: str) -> str:
    """Column letter of `name`."""
    i = columns.index(name)
    return (chr(ord("A") + i // 26 - 1) if i >= 26 else "") + chr(ord("A") + i % 26)


def cell(value) -> str | int | float:
    """A value for USER_ENTERED writes. Text that looks like a formula is kept as text."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def table(columns: tuple[str, ...], rows: list[dict]) -> list[list]:
    return [list(columns)] + [[cell(r.get(c)) for c in columns] for r in rows]


def records(existing: list[list[str]]) -> list[dict[str, str]]:
    """A tab's rows as dicts keyed by its header row."""
    if not existing:
        return []
    header = existing[0]
    return [
        dict(zip(header, r + [""] * (len(header) - len(r)), strict=False)) for r in existing[1:]
    ]


def merge_manual(rows: list[dict], existing: list[list[str]], key: str, manual: tuple[str, ...]):
    """Keep what people typed in `manual` columns, matched on `key`, across refreshes."""
    kept = {r.get(key, ""): r for r in records(existing)}
    for row in rows:
        old = kept.get(str(row.get(key)), {})
        for m in manual:
            if old.get(m):
                row[m] = old[m]


def spreadsheet_body(title: str) -> dict:
    return {
        "properties": {"title": title, "timeZone": "Africa/Johannesburg", "locale": "en_GB"},
        "sheets": [
            {
                "properties": {
                    "sheetId": SHEET_IDS[t],
                    "title": t,
                    "gridProperties": {"frozenRowCount": 1 if t in DATA_TABS else 0},
                }
            }
            for t in TABS
        ],
    }


def missing_tab_requests(existing_ids: set[int]) -> list[dict]:
    """Tabs added after the sheet was made (Classes, Milestones)."""
    return [
        {
            "addSheet": {
                "properties": {
                    "sheetId": SHEET_IDS[t],
                    "title": t,
                    "gridProperties": {"frozenRowCount": 1 if t in DATA_TABS else 0},
                }
            }
        }
        for t in TABS
        if SHEET_IDS[t] not in existing_ids
    ]


def dashboard_values(
    report: Report, refreshed: str, class_count: int, plan: list[dict]
) -> list[tuple[str, list]]:
    learners, gigs = report.learners, report.gigs
    active = [r for r in learners if r.get("Status") == "Active"]
    due = sum(b["Due"] for b in report.blocks)
    done = sum(b["Turned In"] for b in report.blocks)
    kpis = [
        ["Active learners", "Gigs", "Completion", "Late", "Missing", "At risk"],
        [
            len(active),
            len(gigs),
            done / due if due else "",
            sum(b["Late"] for b in report.blocks),
            sum(b["Missing"] for b in report.blocks),
            sum(r["At-Risk Status"] == "At risk" for r in active),
        ],
        [
            "In their cohort's latest block",
            "Work items posted",
            "Due work turned in",
            "Turned in after due date",
            "Past due, not turned in",
            "Learners to follow up",
        ],
    ]
    blocks = [
        [cell(b[c]) for c in BLOCK_COLUMNS] + [f"{b['Cohort']} · {b['Block'].split(':')[0]}"]
        for b in report.blocks
    ][:BLOCK_ROWS]
    tables = {
        "retention": report.retention,
        "types": report.types,
        "plan": plan,
        "risk": sorted(
            (r for r in active if r["At-Risk Status"] == "At risk"),
            key=lambda r: (-r["Missing"], r["Completion %"] or 0),
        ),
        "attention": sorted(
            (g for g in gigs if g["Status"] == "Closed" and g["Missing"]),
            key=lambda g: (-g["Missing"], g["Completion %"] or 0),
        ),
        "check": [r for r in learners if r.get("Check")],
    }
    rows = section_rows()
    values = [
        (a1(DASHBOARD, "A1"), [["XA Gig & Learner Tracker"]]),
        (a1(DASHBOARD, "A2"), [[f"Updated {refreshed}. {class_count} Google Classroom classes."]]),
        (a1(DASHBOARD, "A3"), [["Colour key", "On track", "Watch", "At risk"]]),
        (a1(DASHBOARD, f"A{KPI_ROW}"), kpis),
        (
            a1(DASHBOARD, f"A{BLOCK_HEADER_ROW - 1}"),
            [["By cohort and block: how much due work each group has turned in"]],
        ),
        (a1(DASHBOARD, f"A{BLOCK_HEADER_ROW}"), [list(BLOCK_COLUMNS) + ["Chart label"]] + blocks),
    ]
    for key, title, columns, count in SECTIONS:
        values.append((a1(DASHBOARD, f"A{rows[key] - 1}"), [[title]]))
        body = table(columns, tables[key][:count])
        if len(body) == 1:
            body.append(["None"])
        values.append((a1(DASHBOARD, f"A{rows[key]}"), body))
    return values


def tab_requests() -> list[dict]:
    """Tab names and order. Run before writing so renamed tabs exist."""
    return [
        {
            "updateSheetProperties": {
                "properties": {"sheetId": SHEET_IDS[t], "title": t, "index": i},
                "fields": "title,index",
            }
        }
        for i, t in enumerate(TABS)
    ]


def dashboard_clear_ranges() -> list[str]:
    return [a1(DASHBOARD, "A1:Z300"), a1(ABOUT, "A1:B80"), a1(VIEW, "A3:J400")]


def reset_requests(sheet_meta: list[dict]) -> list[dict]:
    """Remove charts and colour rules from a previous refresh, and Dashboard/View formats."""
    reqs: list[dict] = []
    for sheet in sheet_meta:
        sid = sheet["properties"]["sheetId"]
        reqs += [
            {"deleteEmbeddedObject": {"objectId": c["chartId"]}} for c in sheet.get("charts", [])
        ]
        rules = sheet.get("conditionalFormats", [])
        reqs += [
            {"deleteConditionalFormatRule": {"sheetId": sid, "index": i}}
            for i in reversed(range(len(rules)))
        ]
        if sid in (SHEET_IDS[DASHBOARD], SHEET_IDS[VIEW]):
            reqs.append(
                {
                    "repeatCell": {
                        "range": {"sheetId": sid},
                        "cell": {"userEnteredFormat": {}},
                        "fields": "userEnteredFormat",
                    }
                }
            )
    return reqs


VIEW_SUMMARY = (
    "Cohort",
    "Status",
    "Current Block",
    "Completion %",
    "Gig Completion %",
    "Turned In",
    "Due",
    "Missing",
    "Late",
    "Avg Grade %",
    "Last Turned In",
    "At-Risk Status",
    "Block 1 Milestone",
    "Block 2 Milestone",
    "Block 3 Milestone",
    "Block 4 Milestone",
    "Milestones Earned (R)",
    "Notes",
)
VIEW_GIGS = (
    "Block",
    "Type",
    "Gig Name",
    "Status",
    "Late",
    "Turned In Date",
    "Grade %",
    "End Date",
    "Submission Link",
)
VIEW_SUMMARY_ROW = 4
VIEW_GIGS_HEADER_ROW = VIEW_SUMMARY_ROW + len(VIEW_SUMMARY) + 2


def learner_view_values(first_key: str | None) -> list[tuple[str, list]]:
    """Pick a learner in B2; the summary and gig list below update by formula.

    `first_key` fills B2 on a new sheet; None leaves the learner someone picked.
    """
    L, P = LEARNER_COLUMNS, PARTICIPANT_COLUMNS

    def look(name: str) -> str:
        c = col(L, name)
        return f"=IFERROR(INDEX('{LEARNERS}'!{c}:{c}, MATCH($B$2, '{LEARNERS}'!A:A, 0)), \"\")"

    pick = ", ".join(f"'{PARTICIPANTS}'!{col(P, n)}2:{col(P, n)}" for n in VIEW_GIGS)
    key_p = f"'{PARTICIPANTS}'!{col(P, 'Learner Key')}2:{col(P, 'Learner Key')}"
    end_date = VIEW_GIGS.index("End Date") + 1
    gigs_formula = (
        '=IF($B$2="", "Pick a learner in B2", '
        f"IFERROR(SORT(FILTER({{{pick}}}, {key_p}=$B$2), 1, TRUE, {end_date}, TRUE), "
        '"No work found for this learner"))'
    )
    return [
        (a1(VIEW, "A1"), [["Learner View"]]),
        (a1(VIEW, "A2"), [["Learner"] + ([first_key] if first_key is not None else [])]),
        (a1(VIEW, "A3"), [["Pick a learner from the list in B2. Everything below updates."]]),
        (a1(VIEW, f"A{VIEW_SUMMARY_ROW}"), [[name, look(name)] for name in VIEW_SUMMARY]),
        (a1(VIEW, f"A{VIEW_GIGS_HEADER_ROW}"), [list(VIEW_GIGS)]),
        (a1(VIEW, f"A{VIEW_GIGS_HEADER_ROW + 1}"), [[gigs_formula]]),
    ]


def about_values() -> list[tuple[str, list]]:
    rows = [
        ["How to read this tracker"],
        [""],
        ["Source", "Google Classroom classes Wandile teaches. One class is one block of a cohort."],
        ["Update", "Run uv run certver cohorts in the Cert Ver project."],
        [
            "You can edit",
            "Gig Register: Type, Client, Access Contact, Notes. Learners: Same As, Notes. "
            "Classes: Cohort Override, Block Override. Milestones: Payment, Minimum Completion %. "
            "These are kept on update.",
        ],
        [""],
        ["Term", "Meaning"],
        ["Due", "Due date has passed, or no due date and posted 14 or more days ago."],
        ["Turned in", "Turned in or returned in Classroom."],
        ["Missing", "Not turned in and the due date has passed."],
        ["Late", "Turned in after the due date."],
        ["Completion %", "Turned in divided by due."],
        ["Gig Completion %", "Completion % for work of type Gig only."],
        ["Avg Grade %", "Grade divided by max points, averaged over graded work."],
        ["Type", f"{', '.join(WORK_TYPES)}. Guessed from the title and topic; edit if wrong."],
        ["Status", "Active: in the cohort's latest block class. Left after Block N: not moved on."],
        [
            "Learner at risk",
            f"{RISK_MISSING} or more missing, or completion under {RISK_COMPLETION:.0%}. "
            "Active learners only.",
        ],
        ["Learner watch", f"1 or 2 missing, or completion under {WATCH_COMPLETION:.0%}."],
        ["Learner on track", "Everything else."],
        [
            "Milestone",
            "Eligible: block's due work done to the Milestones tab's minimum. Not yet: below it. "
            "In progress: the block still has work not yet due.",
        ],
        ["Retention %", "Active learners divided by everyone who started the cohort."],
        ["Gig at risk", "Closed and under 50% completion."],
        ["Gig watch", "Closed and over 25% of learners missing."],
        ["Gig status", "Open, Closed or No due date."],
        ["Gig Manager", "Teacher who posted the gig. Experience Lab is a shared account."],
        ["Start Date", "Date the gig was posted."],
        ["Client", "Partner named in the gig title, otherwise Umuzi."],
        ["Repository Gig", "Matching gig on the Gig Management sheet's Gig Repository tab."],
        ["Unique Ref. No.", "Cohort, block and posting order, for example SEP2026TCX-B2-03."],
        ["Check", "Two accounts in one cohort with the same name. Probably one person."],
        [
            "Same As",
            "Type the other account's Learner Key to count both as one learner on the next update.",
        ],
        [
            "Classes",
            "How each class name was read. Fill the override cells to fix a cohort or block.",
        ],
        ["Removed learners", "Work from accounts no longer in a class is not counted."],
        [""],
        ["Privacy", "Contains learner names and results. Share with Umuzi staff only."],
    ]
    return [(a1(ABOUT, "A1"), rows)]


def kept_filters(sheet_meta: list[dict], headers: dict[str, list[str]]) -> dict[str, dict]:
    """The filter people set on each tab, by column name, so a refresh can put it back."""
    tab_by_id = {v: k for k, v in SHEET_IDS.items()}
    out: dict[str, dict] = {}
    for sheet in sheet_meta:
        tab = tab_by_id.get(sheet["properties"]["sheetId"])
        basic = sheet.get("basicFilter")
        if tab not in headers or not basic:
            continue
        names = headers[tab]

        def name(i, names=names):
            return names[i] if i is not None and i < len(names) else None

        out[tab] = {
            "filterSpecs": [
                (name(s.get("columnIndex")), s["filterCriteria"])
                for s in basic.get("filterSpecs", [])
                if s.get("filterCriteria")
            ],
            "sortSpecs": [
                (name(s.get("dimensionIndex")), s.get("sortOrder", "ASCENDING"))
                for s in basic.get("sortSpecs", [])
            ],
        }
    return out


def _basic_filter(sid: int, columns: tuple[str, ...], kept: dict | None) -> dict:
    """Filter buttons on the header row, with any filter or sort people had set."""
    filt: dict = {
        "range": {
            "sheetId": sid,
            "startRowIndex": 0,
            "startColumnIndex": 0,
            "endColumnIndex": len(columns),
        }
    }
    if kept:
        specs = [
            {"columnIndex": columns.index(n), "filterCriteria": c}
            for n, c in kept["filterSpecs"]
            if n in columns
        ]
        sorts = [
            {"dimensionIndex": columns.index(n), "sortOrder": o}
            for n, o in kept["sortSpecs"]
            if n in columns
        ]
        if specs:
            filt["filterSpecs"] = specs
        if sorts:
            filt["sortSpecs"] = sorts
    return {"setBasicFilter": {"filter": filt}}


def format_requests(learner_count: int, filters: dict[str, dict] | None = None) -> list[dict]:
    filters = filters or {}
    reqs: list[dict] = []
    for tab, columns in DATA_TABS.items():
        sid = SHEET_IDS[tab]
        reqs.append(_header_style(sid, 0, len(columns)))
        reqs.append(_basic_filter(sid, columns, filters.get(tab)))
        # Clear old number formats first: a format stays on its column position, so after a
        # column moves it would show the wrong column's numbers as % or dates.
        reqs.append(
            {
                "repeatCell": {
                    "range": {"sheetId": sid, "startRowIndex": 1},
                    "cell": {"userEnteredFormat": {}},
                    "fields": "userEnteredFormat.numberFormat",
                }
            }
        )
        for i, name in enumerate(columns):
            fmt = _number_format(name)
            if fmt:
                reqs.append(_column_format(sid, i, fmt, start_row=1))
            if name in COLOURED:
                reqs.extend(_status_colours(sid, i, start_row=1, labels=COLOURED[name]))
        reqs.append(
            {
                "autoResizeDimensions": {
                    "dimensions": {
                        "sheetId": sid,
                        "dimension": "COLUMNS",
                        "startIndex": 0,
                        "endIndex": len(columns),
                    }
                }
            }
        )
    # Long text columns: fixed width instead of auto.
    reqs.append(_width(SHEET_IDS[GIGS], GIG_COLUMNS.index("Description / Deliverables"), 320))
    reqs.append(_width(SHEET_IDS[GIGS], GIG_COLUMNS.index("Gig Name"), 260))
    reqs.append(_width(SHEET_IDS[PARTICIPANTS], PARTICIPANT_COLUMNS.index("Gig Name"), 260))
    reqs.append(_width(SHEET_IDS[LEARNERS], LEARNER_COLUMNS.index("Check"), 260))

    d = SHEET_IDS[DASHBOARD]
    reqs += [
        _text(d, 0, 0, size=18, bold=True),
        _text(d, KPI_ROW, 0, size=20, bold=True, end_col=6),
        _text(d, KPI_ROW + 1, 0, size=9, bold=False, end_col=6),
        {
            "repeatCell": {
                "range": {"sheetId": d, "startRowIndex": KPI_ROW + 1, "endRowIndex": KPI_ROW + 2},
                "cell": {"userEnteredFormat": {"wrapStrategy": "WRAP", "verticalAlignment": "TOP"}},
                "fields": "userEnteredFormat(wrapStrategy,verticalAlignment)",
            }
        },
        _text(d, 2, 0, size=10, bold=True),
        *[r for c in (1, 2, 3) for r in _status_colours(d, c, start_row=2, end_row=3)],
        _header_style(d, KPI_ROW - 1, 6, row_count=1),
        _cell_format(d, KPI_ROW, 2, {"type": "PERCENT", "pattern": "0%"}),
        _text(d, BLOCK_HEADER_ROW - 2, 0, size=12, bold=True),
        _header_style(d, BLOCK_HEADER_ROW - 1, len(BLOCK_COLUMNS) + 1),
        *_table_formats(d, BLOCK_HEADER_ROW, BLOCK_COLUMNS, BLOCK_ROWS),
        _gradient(
            d, BLOCK_HEADER_ROW, BLOCK_HEADER_ROW + BLOCK_ROWS, BLOCK_COLUMNS.index("Completion %")
        ),
        _width(d, 0, 230),
        _width(d, 1, 220),
        *(_width(d, i, 95) for i in range(2, len(BLOCK_COLUMNS))),
        _hide_column(d, len(BLOCK_COLUMNS)),  # chart labels
        _chart(d),
    ]
    rows = section_rows()
    for key, _title, columns, count in SECTIONS:
        header = rows[key]
        reqs.append(_text(d, header - 2, 0, size=12, bold=True))
        reqs.append(_header_style(d, header - 1, len(columns)))
        reqs.extend(_table_formats(d, header, columns, count))
        if "Retention %" in columns:
            reqs.append(_gradient(d, header, header + count, columns.index("Retention %")))

    v = SHEET_IDS[VIEW]
    first = VIEW_SUMMARY_ROW - 1  # 0-based row of the first summary line
    reqs += [
        _text(v, 0, 0, size=18, bold=True),
        _text(v, 1, 1, size=12, bold=True),
        # One picker only: B2. Remove dropdowns anywhere else on the tab.
        {"setDataValidation": {"range": {"sheetId": v, "startRowIndex": 2}}},
        {
            "setDataValidation": {
                "range": {
                    "sheetId": v,
                    "startRowIndex": 0,
                    "endRowIndex": 2,
                    "startColumnIndex": 2,
                }
            }
        },
        {
            "setDataValidation": {
                "range": {
                    "sheetId": v,
                    "startRowIndex": 1,
                    "endRowIndex": 2,
                    "startColumnIndex": 1,
                    "endColumnIndex": 2,
                },
                "rule": {
                    "condition": {
                        "type": "ONE_OF_RANGE",
                        "values": [
                            {"userEnteredValue": f"='{LEARNERS}'!$A$2:$A${learner_count + 1000}"}
                        ],
                    },
                    "showCustomUi": True,
                    "strict": True,
                },
            }
        },
        _header_style(v, VIEW_GIGS_HEADER_ROW - 1, len(VIEW_GIGS), row_count=1),
        _width(v, 0, 170),
        _width(v, 1, 280),
        _width(v, 2, 300),
    ]
    for i, name in enumerate(VIEW_SUMMARY):
        fmt = _number_format(name)
        if fmt:
            reqs.append(_cell_format(v, first + i, 1, fmt))
        if name in COLOURED:
            reqs.extend(
                _status_colours(
                    v, 1, start_row=first + i, end_row=first + i + 1, labels=COLOURED[name]
                )
            )
    for i, name in enumerate(VIEW_GIGS):
        fmt = _number_format(name)
        if fmt:
            reqs.append(_range_format(v, VIEW_GIGS_HEADER_ROW, 600, i, fmt))
    a = SHEET_IDS[ABOUT]
    reqs += [
        _text(a, 0, 0, size=16, bold=True),
        _header_style(a, 6, 2, row_count=1),
        _width(a, 0, 170),
        _width(a, 1, 640),
        {
            "repeatCell": {
                "range": {"sheetId": a, "startColumnIndex": 1, "endColumnIndex": 2},
                "cell": {"userEnteredFormat": {"wrapStrategy": "WRAP"}},
                "fields": "userEnteredFormat.wrapStrategy",
            }
        },
    ]
    return reqs


def _table_formats(sid: int, header_row: int, columns: tuple[str, ...], count: int) -> list[dict]:
    """Number formats for a Dashboard table whose header is on 1-based `header_row`."""
    out = []
    for i, name in enumerate(columns):
        fmt = _number_format(name)
        if fmt:
            out.append(_range_format(sid, header_row, header_row + count, i, fmt))
    return out


def _number_format(name: str) -> dict | None:
    if name.endswith("%"):
        return {"type": "PERCENT", "pattern": "0%"}
    if name in DATE_COLUMNS:
        return {"type": "DATE", "pattern": "d mmm yyyy"}
    return None


def _header_style(sid: int, row: int, cols: int, row_count: int = 1) -> dict:
    return {
        "repeatCell": {
            "range": {
                "sheetId": sid,
                "startRowIndex": row,
                "endRowIndex": row + row_count,
                "startColumnIndex": 0,
                "endColumnIndex": cols,
            },
            "cell": {
                "userEnteredFormat": {
                    "backgroundColor": HEADER_BG,
                    "textFormat": {"bold": True, "foregroundColor": WHITE},
                    "wrapStrategy": "WRAP",
                    "verticalAlignment": "MIDDLE",
                }
            },
            "fields": (
                "userEnteredFormat(backgroundColor,textFormat,wrapStrategy,verticalAlignment)"
            ),
        }
    }


def _column_format(sid: int, col_index: int, fmt: dict, start_row: int) -> dict:
    return {
        "repeatCell": {
            "range": {
                "sheetId": sid,
                "startRowIndex": start_row,
                "startColumnIndex": col_index,
                "endColumnIndex": col_index + 1,
            },
            "cell": {"userEnteredFormat": {"numberFormat": fmt}},
            "fields": "userEnteredFormat.numberFormat",
        }
    }


def _range_format(sid: int, start_row: int, end_row: int, col_index: int, fmt: dict) -> dict:
    return {
        "repeatCell": {
            "range": {
                "sheetId": sid,
                "startRowIndex": start_row,
                "endRowIndex": end_row,
                "startColumnIndex": col_index,
                "endColumnIndex": col_index + 1,
            },
            "cell": {"userEnteredFormat": {"numberFormat": fmt}},
            "fields": "userEnteredFormat.numberFormat",
        }
    }


def _cell_format(sid: int, row: int, col_index: int, fmt: dict) -> dict:
    return _range_format(sid, row, row + 1, col_index, fmt)


def _text(
    sid: int, row: int, col_index: int, size: int, bold: bool, end_col: int | None = None
) -> dict:
    return {
        "repeatCell": {
            "range": {
                "sheetId": sid,
                "startRowIndex": row,
                "endRowIndex": row + 1,
                "startColumnIndex": col_index,
                "endColumnIndex": end_col or col_index + 1,
            },
            "cell": {"userEnteredFormat": {"textFormat": {"fontSize": size, "bold": bold}}},
            "fields": "userEnteredFormat.textFormat",
        }
    }


def _width(sid: int, col_index: int, pixels: int) -> dict:
    return {
        "updateDimensionProperties": {
            "range": {
                "sheetId": sid,
                "dimension": "COLUMNS",
                "startIndex": col_index,
                "endIndex": col_index + 1,
            },
            "properties": {"pixelSize": pixels},
            "fields": "pixelSize",
        }
    }


def _hide_column(sid: int, col_index: int) -> dict:
    return {
        "updateDimensionProperties": {
            "range": {
                "sheetId": sid,
                "dimension": "COLUMNS",
                "startIndex": col_index,
                "endIndex": col_index + 1,
            },
            "properties": {"hiddenByUser": True},
            "fields": "hiddenByUser",
        }
    }


def _status_colours(
    sid: int,
    col_index: int,
    start_row: int,
    end_row: int | None = None,
    labels: tuple = RISK_COLOURS,
) -> list[dict]:
    rng = {
        "sheetId": sid,
        "startRowIndex": start_row,
        "startColumnIndex": col_index,
        "endColumnIndex": col_index + 1,
    }
    if end_row is not None:
        rng["endRowIndex"] = end_row
    return [
        {
            "addConditionalFormatRule": {
                "rule": {
                    "ranges": [rng],
                    "booleanRule": {
                        "condition": {"type": "TEXT_EQ", "values": [{"userEnteredValue": text}]},
                        "format": {"backgroundColor": colour},
                    },
                },
                "index": 0,
            }
        }
        for text, colour in labels
    ]


def _gradient(sid: int, start_row: int, end_row: int, col_index: int) -> dict:
    return {
        "addConditionalFormatRule": {
            "rule": {
                "ranges": [
                    {
                        "sheetId": sid,
                        "startRowIndex": start_row,
                        "endRowIndex": end_row,
                        "startColumnIndex": col_index,
                        "endColumnIndex": col_index + 1,
                    }
                ],
                "gradientRule": {
                    "minpoint": {"color": RED, "type": "NUMBER", "value": "0.5"},
                    "midpoint": {"color": AMBER, "type": "NUMBER", "value": "0.75"},
                    "maxpoint": {"color": GREEN, "type": "NUMBER", "value": "1"},
                },
            },
            "index": 0,
        }
    }


def _chart(sid: int) -> dict:
    label_col = len(BLOCK_COLUMNS)  # the "Chart label" column after the table
    value_col = BLOCK_COLUMNS.index("Completion %")
    rows = {"startRowIndex": BLOCK_HEADER_ROW - 1, "endRowIndex": BLOCK_HEADER_ROW + BLOCK_ROWS}

    def source(c: int) -> dict:
        return {
            "sourceRange": {
                "sources": [
                    {"sheetId": sid, **rows, "startColumnIndex": c, "endColumnIndex": c + 1}
                ]
            }
        }

    return {
        "addChart": {
            "chart": {
                "spec": {
                    "title": "Completion by cohort and block",
                    "basicChart": {
                        "chartType": "BAR",
                        "legendPosition": "NO_LEGEND",
                        "axis": [{"position": "BOTTOM_AXIS", "title": "Completion"}],
                        "domains": [{"domain": source(label_col)}],
                        "series": [{"series": source(value_col), "targetAxis": "BOTTOM_AXIS"}],
                        "headerCount": 1,
                    },
                    "hiddenDimensionStrategy": "SHOW_ALL",
                },
                "position": {
                    "overlayPosition": {
                        "anchorCell": {
                            "sheetId": sid,
                            "rowIndex": CHART_ROW - 1,
                            "columnIndex": 0,
                        },
                        "widthPixels": 900,
                        "heightPixels": 480,
                    }
                },
            }
        }
    }
