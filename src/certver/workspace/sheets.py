"""Sheets access for the tracker. Phase 1 scaffolding is read-only; writes come with the writer."""

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from certver.rules import Rules
from certver.sheet import sandbox
from certver.sheet.schema import Dropdown, a1, column_index, parse_validation
from certver.workspace.retry import execute


def service(creds: Credentials):
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def list_tabs(svc, spreadsheet_id: str) -> tuple[str, list[str]]:
    """Return (spreadsheet title, tab titles)."""
    resp = execute(
        svc.spreadsheets().get(
            spreadsheetId=spreadsheet_id, fields="properties(title),sheets(properties(title))"
        )
    )
    return resp["properties"]["title"], [s["properties"]["title"] for s in resp.get("sheets", [])]


def read_values(svc, spreadsheet_id: str, range_a1: str) -> list[list[str]]:
    resp = execute(svc.spreadsheets().values().get(spreadsheetId=spreadsheet_id, range=range_a1))
    return resp.get("values", [])


def batch_read_values(
    svc, spreadsheet_id: str, ranges: list[str], formulas: bool = False
) -> list[list[list[str]]]:
    """Values for each range, in order (one request). `formulas` returns formulas as written."""
    if not ranges:
        return []
    resp = execute(
        svc.spreadsheets()
        .values()
        .batchGet(
            spreadsheetId=spreadsheet_id,
            ranges=ranges,
            valueRenderOption="FORMULA" if formulas else "FORMATTED_VALUE",
        )
    )
    return [
        [[str(v) for v in row] for row in vr.get("values", [])]
        for vr in resp.get("valueRanges", [])
    ]


def batch_write_values(svc, spreadsheet_id: str, data: list[tuple[str, list[list[str]]]]) -> int:
    """Write several ranges in one request. Returns the number of updated rows."""
    if not data:
        return 0
    resp = execute(
        svc.spreadsheets()
        .values()
        .batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={
                "valueInputOption": "USER_ENTERED",
                "data": [{"range": rng, "values": rows} for rng, rows in data],
            },
        )
    )
    return resp.get("totalUpdatedRows", 0)


def read_dropdowns(
    svc, spreadsheet_id: str, tab: str, row: int, columns: list[str]
) -> dict[str, Dropdown | None]:
    """Data-validation dropdown for each column letter in `row`, with range lists resolved."""
    first, last = min(columns, key=column_index), max(columns, key=column_index)
    resp = execute(
        svc.spreadsheets().get(
            spreadsheetId=spreadsheet_id,
            ranges=[a1(tab, f"{first}{row}:{last}{row}")],
            includeGridData=True,
            fields="sheets(data(rowData(values(dataValidation))))",
        )
    )
    row_data = resp["sheets"][0]["data"][0].get("rowData", [])
    cells = row_data[0].get("values", []) if row_data else []
    offset = column_index(first)

    result: dict[str, Dropdown | None] = {}
    for col in columns:
        i = column_index(col) - offset
        rule = cells[i].get("dataValidation") if i < len(cells) else None
        dropdown = parse_validation(rule)
        if dropdown and dropdown.source_range:
            values = read_values(svc, spreadsheet_id, dropdown.source_range)
            dropdown = dropdown.with_values(v for r in values for v in r)
        result[col] = dropdown
    return result


class GoogleSheets:
    """The tracker operations the pipeline needs, bound to one spreadsheet."""

    def __init__(self, svc, spreadsheet_id: str) -> None:
        self._svc = svc
        self._id = spreadsheet_id

    def tabs(self) -> list[str]:
        return list_tabs(self._svc, self._id)[1]

    def read(self, range_a1: str) -> list[list[str]]:
        return read_values(self._svc, self._id, range_a1)

    def batch_read(self, ranges: list[str], formulas: bool = False) -> list[list[list[str]]]:
        return batch_read_values(self._svc, self._id, ranges, formulas)

    def write(self, data: list[tuple[str, list[list[str]]]]) -> int:
        return batch_write_values(self._svc, self._id, data)

    def dropdowns(self, tab: str, row: int, columns: list[str]) -> dict[str, Dropdown | None]:
        return read_dropdowns(self._svc, self._id, tab, row, columns)


def add_tab(svc, spreadsheet_id: str, title: str, headers: list[str]) -> None:
    """Add a tab with a frozen header row."""
    resp = execute(
        svc.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [{"addSheet": {"properties": {"title": title}}}]},
        )
    )
    sheet_id = resp["replies"][0]["addSheet"]["properties"]["sheetId"]
    batch_write_values(svc, spreadsheet_id, [(a1(title, "A1"), [headers])])
    execute(
        svc.spreadsheets().batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [sandbox.freeze_rows(sheet_id, 1)]},
        )
    )


def create_sandbox(svc, title: str, markers: list[str], rules: Rules) -> tuple[str, str]:
    """Create a sandbox tracker. Returns (spreadsheet ID, URL)."""
    created = execute(
        svc.spreadsheets().create(
            body=sandbox.spreadsheet_body(title, markers, rules),
            fields="spreadsheetId,spreadsheetUrl",
        )
    )
    sid = created["spreadsheetId"]
    batch_write_values(svc, sid, sandbox.header_values(markers, rules))
    execute(
        svc.spreadsheets().batchUpdate(
            spreadsheetId=sid, body={"requests": sandbox.format_requests(markers, rules)}
        )
    )
    return sid, created["spreadsheetUrl"]


def create_spreadsheet(svc, body: dict) -> tuple[str, str]:
    """Create a spreadsheet owned by the signed-in account. Returns (ID, URL)."""
    created = execute(svc.spreadsheets().create(body=body, fields="spreadsheetId,spreadsheetUrl"))
    return created["spreadsheetId"], created["spreadsheetUrl"]


def batch_update(svc, spreadsheet_id: str, requests: list[dict]) -> None:
    if requests:
        execute(
            svc.spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id, body={"requests": requests}
            )
        )


def clear_ranges(svc, spreadsheet_id: str, ranges: list[str]) -> None:
    if ranges:
        execute(
            svc.spreadsheets()
            .values()
            .batchClear(spreadsheetId=spreadsheet_id, body={"ranges": ranges})
        )


def set_row_count(svc, spreadsheet_id: str, sheet_id: int, rows: int) -> None:
    batch_update(
        svc,
        spreadsheet_id,
        [
            {
                "updateSheetProperties": {
                    "properties": {"sheetId": sheet_id, "gridProperties": {"rowCount": rows}},
                    "fields": "gridProperties.rowCount",
                }
            }
        ],
    )


def sheet_layout(svc, spreadsheet_id: str) -> list[dict]:
    """Each tab's ID, charts, conditional-format rules and filter."""
    resp = execute(
        svc.spreadsheets().get(
            spreadsheetId=spreadsheet_id,
            fields=(
                "sheets(properties(sheetId),charts(chartId),conditionalFormats,"
                "basicFilter(filterSpecs,sortSpecs))"
            ),
        )
    )
    return resp.get("sheets", [])
