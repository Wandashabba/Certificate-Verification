from datetime import datetime

from certver.models import Outcome
from certver.pipeline import LogRow, RunReport
from certver.sheet.runs import RUN_HEADERS, append_run, run_row
from tests.integration.fakes import FakeSheet

STARTED = datetime(2026, 10, 15, 7, 0)
NOTES = RUN_HEADERS.index("Notes")
GRADED = RUN_HEADERS.index("Graded & returned")


def _row(outcome):
    return LogRow(
        tab="t",
        identity=("c", "x", "l"),
        date="d",
        classroom="c",
        course="x",
        learner="l",
        outcome=outcome,
        outcome_value=outcome.value,
    )


def test_ok_run():
    report = RunReport(
        dry_run=False,
        rows=[_row(Outcome.PASS), _row(Outcome.FAIL)],
        already_logged=3,
        model_calls=2,
        graded=2,
    )
    row = run_row(report, STARTED, 42.4)
    assert len(row) == len(RUN_HEADERS)
    assert row[:10] == ["2026-10-15 07:00", "42", "OK", "2", "1", "1", "0", "3", "0", "2"]
    assert row[GRADED] == "2"


def test_errors_and_stopped_early():
    report = RunReport(dry_run=False, errors=[f"e{i}" for i in range(7)], stopped_early="cap")
    row = run_row(report, STARTED, 1)
    assert row[2] == "Completed with errors"
    assert "Stopped early: cap" in row[NOTES] and "… and 2 more errors" in row[NOTES]


def test_failed_run_without_report():
    row = run_row(None, STARTED, 3, failure="=bad key")
    assert row[2] == "Failed"
    assert row[NOTES] == "'=bad key"  # formula-safe
    assert len(row) == len(RUN_HEADERS)


def test_new_column_is_last_so_older_runs_rows_still_line_up():
    assert RUN_HEADERS[-1] == "Graded & returned"
    assert RUN_HEADERS[NOTES] == "Notes" and NOTES == 10


def test_append_run_goes_below_existing_rows():
    sheet = FakeSheet({"Runs": [RUN_HEADERS, ["2026-10-14 07:00"]]}, [], [])
    append_run(sheet, "Runs", run_row(None, STARTED, 1, failure="x"))
    assert sheet.data["Runs"][2][0] == "2026-10-15 07:00"
