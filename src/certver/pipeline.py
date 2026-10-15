"""`certver scan`: read Classroom, verify submissions, log results in the tracker.

The tracker is written once per run, in one batch, never in dry-run mode. Only after
that write succeeds does Cert Ver grade and return Pass/Fail submissions in Classroom,
and only on assignments it created (Google allows nothing else). Logging first means
every grade has a row; a grade that fails to apply is retried on the next run.
"""

import os
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

from googleapiclient.errors import HttpError
from pydantic import BaseModel, ConfigDict, Field

from certver.models import Course, CourseWork, Decision, Learner, Outcome, Submission
from certver.rules import Rules
from certver.selection.rules import (
    Action,
    CheckKind,
    course_action,
    course_work_action,
    submission_action,
)
from certver.sheet.schema import a1, check_mapping
from certver.sheet.tracker import (
    ClassroomTarget,
    RowSeen,
    TabLayout,
    TabState,
    course_matches,
    hyperlink,
    map_courses,
    parse_my_classrooms,
    read_tab_state,
    sanitize,
    turned_in_note,
)
from certver.verify.matching import normalize
from certver.verify.submission import BudgetExhausted
from certver.verify.vision import TransientExtractionError

# How rows are recognised without a key column of our own: Cert Ver's rows by the
# submission link on the learner's name; other rows by these fields.
LOG_IDENTITY = ("classroom", "course", "learner")
ISSUE_IDENTITY = ("classroom", "issue")


class ClassroomSource(Protocol):
    def courses(self) -> list[Course]: ...
    def course_work(self, course_id: str) -> list[CourseWork]: ...
    def students(self, course_id: str) -> dict[str, Learner]: ...
    def turned_in(self, course_id: str, course_work_id: str) -> list[Submission]: ...
    def grade_and_return(
        self, course_id: str, course_work_id: str, submission_id: str, grade: int
    ) -> None: ...


class Tracker(Protocol):
    def tabs(self) -> list[str]: ...
    def read(self, range_a1: str) -> list[list[str]]: ...
    def batch_read(self, ranges: list[str], formulas: bool = False) -> list[list[list[str]]]: ...
    def write(self, data: list[tuple[str, list[list[str]]]]) -> int: ...
    def dropdowns(self, tab: str, row: int, columns: list[str]) -> dict: ...


class Verifier(Protocol):
    calls: int

    def verify(
        self, attachments, learner: Learner, assignment_title: str, other_titles: tuple[str, ...]
    ) -> Decision: ...


class ConfigError(Exception):
    """The tracker or rules.yaml doesn't match; nothing was written."""


class LogRow(BaseModel):
    tab: str
    identity: tuple[str, ...]  # normalised LOG_IDENTITY values
    turned_in: str | None = None  # the turn-in this row covers, "YYYY-MM-DD HH:MM" local
    turned_in_date: date | None = None
    date: str
    classroom: str
    course: str
    learner: str
    outcome: Outcome
    outcome_value: str
    reason_code: str | None = None
    reason_value: str | None = None
    notes: str = ""
    link: str | None = None  # the learner's submission in Classroom

    def cells(self) -> dict[str, str]:
        return {
            "date": self.date,
            "classroom": sanitize(self.classroom),
            "course": sanitize(self.course),
            "learner": hyperlink(self.link, self.learner),
            "outcome": self.outcome_value,
            "reason": self.reason_value or "",
            "notes": sanitize(self.notes),
        }


class IssueRow(BaseModel):
    identity: tuple[str, ...]  # normalised ISSUE_IDENTITY values
    date: str
    marker: str = ""
    classroom: str
    course: str = ""
    issue: str

    def cells(self) -> dict[str, str]:
        return {
            "date": self.date,
            "marker": sanitize(self.marker),
            "classroom": sanitize(self.classroom),
            "course": sanitize(self.course),
            "issue": sanitize(self.issue),
        }


class GradeJob(BaseModel):
    """A Pass/Fail to apply in Classroom: grade, then return to the learner."""

    course_id: str
    course_work_id: str
    submission_id: str
    grade: int
    label: str  # "<learner>: <assignment>" for messages
    from_sheet: bool = False  # applied from the sheet's Outcome (e.g. a resolved Needs review)


class RunReport(BaseModel):
    dry_run: bool
    rows: list[LogRow] = Field(default_factory=list)
    issues: list[IssueRow] = Field(default_factory=list)
    skipped: Counter[str] = Field(default_factory=Counter)
    already_logged: int = 0
    hand_logged: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    stopped_early: str | None = None
    model_calls: int = 0
    rows_written: int = 0
    to_grade: list[GradeJob] = Field(default_factory=list)
    graded: int = 0


def scan(
    classroom: ClassroomSource,
    tracker: Tracker,
    verifier: Verifier,
    rules: Rules,
    *,
    today: date,
    dry_run: bool,
    classroom_filter: list[str] | None = None,
    lock_file: Path | None = None,
    timezone: str = "Africa/Johannesburg",
) -> RunReport:
    report = RunReport(dry_run=dry_run)
    clock = RunClock(today=today, tz=timezone)
    cfg = rules.tracker

    # 1. Tracker structure and the classroom → marker mapping.
    tabs = tracker.tabs()
    for required in (cfg.my_classrooms_tab, cfg.issues_tab):
        if required not in tabs:
            raise ConfigError(f"Tracker has no {required!r} tab (see rules.yaml)")
    mc = cfg.my_classrooms
    entries, errors = parse_my_classrooms(
        tracker.read(a1(cfg.my_classrooms_tab, f"A{mc.header_row}:Z")), mc
    )
    if errors:
        raise ConfigError("; ".join(errors))

    courses = [c for c in classroom.courses() if course_wanted(c, classroom_filter)]
    targets, mapping_errors = map_courses(courses, entries, tabs, cfg.marking_log_tab_match)
    report.errors.extend(mapping_errors)
    unlisted = sum(not any(course_matches(c, e.classroom) for e in entries) for c in courses)
    if unlisted:
        report.skipped["classroom not in My Classrooms"] += unlisted

    # 2. Dropdown contract: check before spending anything on verification.
    log_tabs = sorted({t.tab for t in targets.values()})
    _check_dropdowns(tracker, rules, log_tabs, report, strict=not dry_run)

    # 3. What's already logged.
    layouts = {tab: _log_layout(tab, rules) for tab in log_tabs}
    issues_layout = _issues_layout(rules)
    states = _read_states(tracker, layouts, issues_layout)

    # 4. Walk Classroom and verify.
    try:
        for course in courses:
            if course.id in targets:
                _scan_course(
                    course, targets[course.id], classroom, verifier, rules, states, clock, report
                )
    except BudgetExhausted as exc:
        report.stopped_early = str(exc)
    report.model_calls = verifier.calls

    # 5. Write, then grade: every grade gets its sheet row first.
    if not dry_run and (report.rows or report.issues or report.to_grade):
        with _run_lock(lock_file):
            if report.rows or report.issues:
                report.rows_written = _write(tracker, report, layouts, issues_layout)
            _grade(classroom, report)
    return report


def _grade(classroom: ClassroomSource, report: RunReport) -> None:
    for job in report.to_grade:
        try:
            classroom.grade_and_return(
                job.course_id, job.course_work_id, job.submission_id, job.grade
            )
            report.graded += 1
        except HttpError as exc:
            # The row is logged; next run the submission is still turned in, so it's retried.
            report.errors.append(
                f"Could not grade {job.label} in Classroom (HTTP {exc.resp.status}); "
                "will retry next run"
            )


def course_wanted(course: Course, filters: list[str] | None) -> bool:
    if not filters:
        return True
    return any(f == course.id or normalize(f) in normalize(course.name) for f in filters)


def _check_dropdowns(
    tracker: Tracker, rules: Rules, tabs: list[str], report: RunReport, *, strict: bool
) -> None:
    cols = rules.tracker.columns
    problems: list[str] = []
    for tab in tabs:
        dropdowns = tracker.dropdowns(
            tab, rules.tracker.first_data_row, [cols.outcome, cols.reason]
        )
        errors, warnings = check_mapping(
            rules.sheet_values, dropdowns[cols.outcome], dropdowns[cols.reason]
        )
        problems.extend(f"{tab}: {e}" for e in errors)
        # A live run must be able to write every possible reason, so gaps are errors there.
        (problems if strict else report.warnings).extend(f"{tab}: {w}" for w in warnings)
    if not problems:
        return
    if strict:
        raise ConfigError("Dropdown values don't match rules.yaml:\n" + "\n".join(problems))
    report.warnings.extend(problems)


def _log_layout(tab: str, rules: Rules) -> TabLayout:
    return TabLayout(
        tab=tab,
        first_row=rules.tracker.first_data_row,
        columns=rules.tracker.columns.model_dump(),
    )


def _issues_layout(rules: Rules) -> TabLayout:
    cfg = rules.tracker
    return TabLayout(
        tab=cfg.issues_tab,
        first_row=cfg.issues_first_data_row,
        columns=cfg.issues_columns.model_dump(exclude_none=True),
    )


def _read_states(
    tracker: Tracker, layouts: dict[str, TabLayout], issues_layout: TabLayout
) -> dict[str, TabState]:
    ordered = [*layouts.values(), issues_layout]
    ranges = [layout.data_range() for layout in ordered]
    shown = tracker.batch_read(ranges)
    formulas = tracker.batch_read(ranges, formulas=True)  # to read the submission links
    states = {
        layout.tab: read_tab_state(layout, s, f, LOG_IDENTITY, link_field="learner")
        for layout, s, f in zip(layouts.values(), shown, formulas, strict=False)
    }
    states[issues_layout.tab] = read_tab_state(
        issues_layout, shown[-1], formulas[-1], ISSUE_IDENTITY
    )
    return states


class RunClock(BaseModel):
    """Today's date and the time zone turn-in times are shown in."""

    model_config = ConfigDict(frozen=True)

    today: date
    tz: str

    def stamp(self, when: datetime | None) -> str | None:
        return when.astimezone(ZoneInfo(self.tz)).strftime("%Y-%m-%d %H:%M") if when else None

    def local_date(self, when: datetime | None) -> date | None:
        return when.astimezone(ZoneInfo(self.tz)).date() if when else None


def _covering(
    state: TabState,
    link: str | None,
    identity: tuple[str, ...],
    turned_in: str | None,
    turned_in_date: date | None,
) -> RowSeen | None:
    """The latest row that already covers this turn-in, if any.

    Rows Cert Ver writes record their turn-in time in Notes and must match it exactly,
    so a resubmission gets a new row. Rows without that note (typed by hand, or written
    before notes carried it) cover every turn-in up to their Date.
    """
    rows = [*state.by_identity.get(identity, []), *(state.by_link.get(link, []) if link else [])]
    for row in reversed(rows):
        if row.turned_in is not None:
            if row.turned_in == turned_in:
                return row
        elif row.logged_on is None or turned_in_date is None or turned_in_date <= row.logged_on:
            return row
    return None


def _scan_course(
    course: Course,
    target: ClassroomTarget,
    classroom: ClassroomSource,
    verifier: Verifier,
    rules: Rules,
    states: dict[str, TabState],
    clock: RunClock,
    report: RunReport,
) -> None:
    course_work = classroom.course_work(course.id)
    selection = course_action(course, course_work, rules.selection)
    if selection.action is Action.SKIP:
        report.skipped[selection.reason] += 1
        return
    if selection.action is Action.ISSUE:
        identity = (normalize(target.label), normalize(selection.reason))
        if identity not in states[rules.tracker.issues_tab].by_identity:
            report.issues.append(
                IssueRow(
                    identity=identity,
                    date=clock.today.isoformat(),
                    marker=target.marker,
                    classroom=target.label,
                    course=selection.detail,
                    issue=selection.reason,
                )
            )
        report.skipped["course has an ungraded assignment"] += 1
        return

    students = classroom.students(course.id)
    state = states[target.tab]
    titles = tuple(cw.title for cw in course_work if cw.work_type == "ASSIGNMENT")
    for cw in course_work:
        cw_selection = course_work_action(cw, rules.selection)
        if cw_selection.action is not Action.CHECK:
            report.skipped[cw_selection.reason] += 1
            continue
        for sub in classroom.turned_in(course.id, cw.id):
            _scan_submission(
                cw, sub, students, state, target, titles, verifier, rules, clock, report
            )


def _scan_submission(
    cw: CourseWork,
    sub: Submission,
    students: dict[str, Learner],
    state: TabState,
    target: ClassroomTarget,
    titles: tuple[str, ...],
    verifier: Verifier,
    rules: Rules,
    clock: RunClock,
    report: RunReport,
) -> None:
    selection = submission_action(sub)
    if selection.action is not Action.CHECK:
        report.skipped[selection.reason] += 1
        return
    auto = rules.grades.auto_grade_and_return and cw.created_by_certver
    learner = students.get(sub.user_id)
    if learner is None:
        report.errors.append(f"{target.label} / {cw.title}: learner {sub.user_id} not on roster")
        return
    identity = (normalize(target.label), normalize(cw.title), normalize(learner.full_name))
    turned_in = clock.stamp(sub.turned_in_at)
    turned_in_date = clock.local_date(sub.turned_in_at)
    row = _covering(state, sub.link, identity, turned_in, turned_in_date)
    if row is not None:
        if sub.link and sub.link in state.by_link:
            report.already_logged += 1
        else:
            report.hand_logged.append(f"{learner.full_name}: {target.label} / {cw.title}")
        if auto:
            _grade_from_sheet(cw, sub, learner, row.outcome, rules, report)
        return

    try:
        decision = verifier.verify(sub.attachments, learner, cw.title, titles)
    except (HttpError, TransientExtractionError) as exc:
        # Temporary failure: no row, so the next run retries this submission.
        report.errors.append(f"{learner.full_name} ({cw.title}): {type(exc).__name__}: {exc}")
        return

    values = rules.sheet_values
    if auto and decision.outcome is not Outcome.NEEDS_REVIEW:
        report.to_grade.append(_grade_job(sub, cw, learner.full_name, decision.outcome, rules))
    report.rows.append(
        LogRow(
            tab=target.tab,
            identity=identity,
            turned_in=turned_in,
            turned_in_date=turned_in_date,
            date=clock.today.isoformat(),
            classroom=target.label,
            course=cw.title,
            learner=learner.full_name,
            link=sub.link,
            outcome=decision.outcome,
            outcome_value=values.outcomes[decision.outcome.value],
            reason_code=decision.reason_code,
            reason_value=values.reasons.get(decision.reason_code) if decision.reason_code else None,
            notes=build_notes(
                decision, selection.kind, sub.draft_grade, rules, auto=auto, turned_in=turned_in
            ),
        )
    )


def _grade_job(
    sub: Submission,
    cw: CourseWork,
    learner: str,
    outcome: Outcome,
    rules: Rules,
    from_sheet: bool = False,
) -> GradeJob:
    return GradeJob(
        course_id=sub.course_id,
        course_work_id=sub.course_work_id,
        submission_id=sub.id,
        grade=rules.grades.pass_ if outcome is Outcome.PASS else rules.grades.fail,
        label=f"{learner}: {cw.title}",
        from_sheet=from_sheet,
    )


def _grade_from_sheet(
    cw: CourseWork,
    sub: Submission,
    learner: Learner,
    outcome_cell: str,
    rules: Rules,
    report: RunReport,
) -> None:
    """A logged submission that's still turned in: apply its latest row's Outcome if set.

    This covers a grade that failed to apply on an earlier run, and a marker resolving a
    "please review" row by setting its Outcome to Pass or Fail.
    """
    by_value = {
        value: Outcome(code) for code, value in rules.sheet_values.outcomes.items() if value
    }
    outcome = by_value.get(outcome_cell)
    if outcome in (Outcome.PASS, Outcome.FAIL):
        report.to_grade.append(
            _grade_job(sub, cw, learner.full_name, outcome, rules, from_sheet=True)
        )


def build_notes(
    decision: Decision,
    kind: CheckKind | None,
    draft_grade: float | None,
    rules: Rules,
    auto: bool = False,
    turned_in: str | None = None,
) -> str:
    """Notes cell: the grade (or "Please review"), every check's result, then the comment."""
    if decision.outcome is Outcome.NEEDS_REVIEW:
        why = "; ".join(decision.notes) or "see the checks"
        first = f"Please review: {why}"
        if auto:
            first += " (set Outcome; Cert Ver grades and returns it on the next run)"
    else:
        points = rules.grades.pass_ if decision.outcome is Outcome.PASS else rules.grades.fail
        first = f"Grade {points}"
        if auto:
            first += " (Cert Ver grades and returns it in Classroom)"
    parts = [first]
    if decision.checks:
        parts.append(f"Checks: {decision.checks}")
    if decision.comment:
        parts.append(f"Suggested comment: {decision.comment}")
    if draft := draft_note(kind, draft_grade, decision.outcome, rules):
        parts.append(draft)
    if kind is CheckKind.RESUBMISSION:
        parts.append("Resubmission")
    if turned_in:
        parts.append(turned_in_note(turned_in))  # how later runs know this turn-in is logged
    return " | ".join(parts)


def draft_note(
    kind: CheckKind | None, draft_grade: float | None, outcome: Outcome, rules: Rules
) -> str | None:
    if kind is CheckKind.INVALID_DRAFT:
        return f"Draft grade {draft_grade:g} is invalid (must be 0 or 100)"
    if kind not in (CheckKind.DRAFT_100, CheckKind.DRAFT_0) or draft_grade is None:
        return None
    draft = int(draft_grade)
    if outcome is Outcome.NEEDS_REVIEW:
        return f"Draft {draft}: unconfirmed"
    expected = rules.grades.pass_ if outcome is Outcome.PASS else rules.grades.fail
    if draft == expected:
        return f"Draft {draft}: correct"
    return f"Draft {draft}: INCORRECT, should be {expected}"


def _write(
    tracker: Tracker,
    report: RunReport,
    layouts: dict[str, TabLayout],
    issues_layout: TabLayout,
) -> int:
    for row in report.rows:
        if row.outcome is Outcome.FAIL and not row.reason_value:
            raise ConfigError(f"Reason {row.reason_code!r} has no dropdown value in rules.yaml")

    # Re-read just before writing so rows added since the start of the run aren't duplicated.
    states = _read_states(tracker, layouts, issues_layout)
    data: list[tuple[str, list[list[str]]]] = []
    for tab, layout in layouts.items():
        new = [
            r
            for r in report.rows
            if r.tab == tab
            and _covering(states[tab], r.link, r.identity, r.turned_in, r.turned_in_date) is None
        ]
        if new:
            cells = [layout.to_cells(r.cells()) for r in new]
            data.append((layout.row_range(states[tab].next_row, len(cells)), cells))
    issues_state = states[issues_layout.tab]
    new_issues = [i for i in report.issues if i.identity not in issues_state.by_identity]
    if new_issues:
        cells = [issues_layout.to_cells(i.cells()) for i in new_issues]
        data.append(
            (issues_layout.row_range(states[issues_layout.tab].next_row, len(cells)), cells)
        )
    return tracker.write(data) if data else 0


@contextmanager
def _run_lock(path: Path | None) -> Iterator[None]:
    if path is None:
        yield
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ConfigError(
            f"Another scan is writing ({path} exists). If no scan is running, delete it."
        ) from exc
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)
