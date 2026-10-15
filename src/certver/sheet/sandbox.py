"""Create a sandbox tracker with the layout Cert Ver expects, for testing before the real one.

Layout comes from `rules.yaml`, so the sandbox and the code can't drift apart:
- My Classrooms: header row only (fill in classroom → marker yourself).
- Issues: header row; data from `issues_first_data_row`.
- "<Marker> - Marking log" per marker: title, blank row, headers in row 3, data from
  `first_data_row`, Outcome/Reason dropdowns, hidden key column.
"""

from certver.rules import Rules
from certver.sheet.runs import RUN_HEADERS
from certver.sheet.schema import a1, column_index

DROPDOWN_ROWS = 1000
LOG_HEADERS = {
    "date": "Date",
    "classroom": "Google Classroom",
    "course": "Course",
    "learner": "Learner name",
    "outcome": "Outcome",
    "reason": "Reason (if Fail)",
    "notes": "Notes",
    "key": "certver_key",
}
ISSUE_HEADERS = {
    "date": "Date",
    "marker": "Explorer",
    "classroom": "Google Classroom",
    "course": "Course",
    "issue": "Issue",
    "key": "certver_key",
}


def log_tab_name(marker: str, rules: Rules) -> str:
    return f"{marker} - {rules.tracker.marking_log_tab_match}"


def spreadsheet_body(title: str, markers: list[str], rules: Rules) -> dict:
    cfg = rules.tracker
    tabs = [
        cfg.my_classrooms_tab,
        cfg.issues_tab,
        *(log_tab_name(m, rules) for m in markers),
        cfg.runs_tab,
    ]
    return {
        "properties": {"title": title},
        "sheets": [{"properties": {"sheetId": i, "title": t}} for i, t in enumerate(tabs)],
    }


def header_values(markers: list[str], rules: Rules) -> list[tuple[str, list[list[str]]]]:
    """(A1 range, rows) pairs with each tab's header rows."""
    cfg = rules.tracker
    mc = cfg.my_classrooms
    data = [
        (a1(cfg.my_classrooms_tab, f"A{mc.header_row}"), [[mc.classroom_header, mc.marker_header]]),
        (
            a1(cfg.issues_tab, f"A{cfg.issues_first_data_row - 1}"),
            [_row(cfg.issues_columns.model_dump(exclude_none=True), ISSUE_HEADERS)],
        ),
    ]
    data.append((a1(cfg.runs_tab, "A1"), [RUN_HEADERS]))
    for marker in markers:
        tab = log_tab_name(marker, rules)
        data.append((a1(tab, "A1"), [[f"Marking log: {marker}"]]))
        data.append(
            (a1(tab, f"A{cfg.first_data_row - 1}"), [_row(cfg.columns.model_dump(), LOG_HEADERS)])
        )
    return data


def format_requests(markers: list[str], rules: Rules) -> list[dict]:
    """Dropdowns, hidden key columns and frozen header rows."""
    cfg = rules.tracker
    cols = cfg.columns
    first = cfg.first_data_row - 1  # 0-based
    outcome_values = [v for v in rules.sheet_values.outcomes.values() if v]
    reason_values = [v for v in rules.sheet_values.reasons.values() if v]

    requests = [
        _hide_column(1, column_index(cfg.issues_columns.key)),
        freeze_rows(1, cfg.issues_first_data_row - 1),
        freeze_rows(0, cfg.my_classrooms.header_row),
    ]
    requests.append(freeze_rows(2 + len(markers), 1))  # Runs tab
    for sheet_id in range(2, 2 + len(markers)):
        requests += [
            _dropdown(sheet_id, column_index(cols.outcome), first, outcome_values),
            _dropdown(sheet_id, column_index(cols.reason), first, reason_values),
            _hide_column(sheet_id, column_index(cols.key)),
            freeze_rows(sheet_id, first),
        ]
    return requests


def _row(columns: dict[str, str], headers: dict[str, str]) -> list[str]:
    width = max(column_index(c) for c in columns.values()) + 1
    row = [""] * width
    for field, letter in columns.items():
        row[column_index(letter)] = headers[field]
    return row


def _dropdown(sheet_id: int, col: int, first_row: int, values: list[str]) -> dict:
    return {
        "setDataValidation": {
            "range": {
                "sheetId": sheet_id,
                "startRowIndex": first_row,
                "endRowIndex": first_row + DROPDOWN_ROWS,
                "startColumnIndex": col,
                "endColumnIndex": col + 1,
            },
            "rule": {
                "condition": {
                    "type": "ONE_OF_LIST",
                    "values": [{"userEnteredValue": v} for v in values],
                },
                "strict": True,
                "showCustomUi": True,
            },
        }
    }


def _hide_column(sheet_id: int, col: int) -> dict:
    return {
        "updateDimensionProperties": {
            "range": {
                "sheetId": sheet_id,
                "dimension": "COLUMNS",
                "startIndex": col,
                "endIndex": col + 1,
            },
            "properties": {"hiddenByUser": True},
            "fields": "hiddenByUser",
        }
    }


def freeze_rows(sheet_id: int, rows: int) -> dict:
    return {
        "updateSheetProperties": {
            "properties": {"sheetId": sheet_id, "gridProperties": {"frozenRowCount": rows}},
            "fields": "gridProperties.frozenRowCount",
        }
    }
