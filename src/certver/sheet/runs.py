"""The "Runs" tab: one summary row per live run, so markers can see what happened."""

from datetime import datetime

from certver.models import Outcome
from certver.pipeline import RunReport, Tracker
from certver.sheet.schema import a1
from certver.sheet.tracker import sanitize

RUN_HEADERS = [
    "Started",
    "Duration (s)",
    "Status",
    "Checked",
    "Pass",
    "Fail",
    "Needs review",
    "Already logged",
    "Issues logged",
    "Gemini calls",
    "Notes",
    "Graded & returned",  # added after the first version; kept last so old rows still line up
]
MAX_NOTES = 5


def run_status(report: RunReport | None, failure: str | None) -> str:
    if failure or report is None:
        return "Failed"
    if report.errors:
        return "Completed with errors"
    if report.stopped_early:
        return "Stopped early"
    return "OK"


def run_row(
    report: RunReport | None, started: datetime, duration_s: float, failure: str | None = None
) -> list[str]:
    status = run_status(report, failure)
    when = started.strftime("%Y-%m-%d %H:%M")
    if report is None:
        return [when, f"{duration_s:.0f}", status, *[""] * 7, sanitize(failure or ""), ""]

    notes = [failure] if failure else []
    if report.stopped_early:
        notes.append(f"Stopped early: {report.stopped_early}")
    notes += report.errors[:MAX_NOTES]
    if len(report.errors) > MAX_NOTES:
        notes.append(f"… and {len(report.errors) - MAX_NOTES} more errors")
    if report.hand_logged:
        notes.append(f"{len(report.hand_logged)} possibly logged by hand (not written)")

    count = {o: sum(r.outcome is o for r in report.rows) for o in Outcome}
    return [
        when,
        f"{duration_s:.0f}",
        status,
        str(len(report.rows)),
        str(count[Outcome.PASS]),
        str(count[Outcome.FAIL]),
        str(count[Outcome.NEEDS_REVIEW]),
        str(report.already_logged),
        str(len(report.issues)),
        str(report.model_calls),
        sanitize(" | ".join(notes)),
        str(report.graded),
    ]


def append_run(tracker: Tracker, tab: str, row: list[str]) -> None:
    next_row = len(tracker.read(a1(tab, "A1:A"))) + 1
    last_col = chr(ord("A") + len(row) - 1)
    tracker.write([(a1(tab, f"A{next_row}:{last_col}{next_row}"), [row])])
