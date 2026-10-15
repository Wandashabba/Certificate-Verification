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
from datetime import date
from pathlib import Path
from typing import Protocol

from googleapiclient.errors import HttpError
from pydantic import BaseModel, Field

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
    TabLayout,
    TabState,
    course_matches,
    hyperlink,
    map_courses,
    parse_my_classrooms,
    read_tab_state,
    sanitize,
)
from certver.verify.matching import normalize
from certver.verify.submission import BudgetExhausted
from certver.verify.vision import TransientExtractionError

HAND_LOGGED_IDENTITY = ("classroom", "course", "learner")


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
    def batch_read(self, ranges: list[str]) -> list[list[list[str]]]: ...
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
    key: str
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
            "key": self.key,
        }


class IssueRow(BaseModel):
    key: str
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
            "key": self.key,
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
) -> RunReport:
    report = RunReport(dry_run=dry_run)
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
                    course, targets[course.id], classroom, verifier, rules, states, today, report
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
    values = tracker.batch_read([layout.data_range() for layout in ordered])
    states = {
        layout.tab: read_tab_state(layout, rows, HAND_LOGGED_IDENTITY)
        for layout, rows in zip(layouts.values(), values, strict=False)
    }
    states[issues_layout.tab] = read_tab_state(issues_layout, values[-1])
    return states


def _scan_course(
    course: Course,
    target: ClassroomTarget,
    classroom: ClassroomSource,
    verifier: Verifier,
    rules: Rules,
    states: dict[str, TabState],
    today: date,
    report: RunReport,
) -> None:
    course_work = classroom.course_work(course.id)
    selection = course_action(course, course_work, rules.selection)
    if selection.action is Action.SKIP:
        report.skipped[selection.reason] += 1
        return
    if selection.action is Action.ISSUE:
        key = f"ungraded:{course.id}"
        if key not in states[rules.tracker.issues_tab].keys:
            report.issues.append(
                IssueRow(
                    key=key,
                    date=today.isoformat(),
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
                cw, sub, students, state, target, titles, verifier, rules, today, report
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
    today: date,
    report: RunReport,
) -> None:
    selection = submission_action(sub)
    if selection.action is not Action.CHECK:
        report.skipped[selection.reason] += 1
        return
    auto = rules.grades.auto_grade_and_return and cw.created_by_certver
    if sub.key in state.keys:
        report.already_logged += 1
        if auto:
            _grade_from_sheet(cw, sub, students, state, rules, report)
        return
    learner = students.get(sub.user_id)
    if learner is None:
        report.errors.append(f"{target.label} / {cw.title}: learner {sub.user_id} not on roster")
        return
    identity = (normalize(target.label), normalize(cw.title), normalize(learner.full_name))
    if selection.kind is not CheckKind.RESUBMISSION and identity in state.hand_logged:
        report.hand_logged.append(f"{learner.full_name}: {target.label} / {cw.title}")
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
            key=sub.key,
            date=today.isoformat(),
            classroom=target.label,
            course=cw.title,
            learner=learner.full_name,
            link=sub.link,
            outcome=decision.outcome,
            outcome_value=values.outcomes[decision.outcome.value],
            reason_code=decision.reason_code,
            reason_value=values.reasons.get(decision.reason_code) if decision.reason_code else None,
            notes=build_notes(decision, selection.kind, sub.draft_grade, rules, auto=auto),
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
    students: dict[str, Learner],
    state: TabState,
    rules: Rules,
    report: RunReport,
) -> None:
    """A logged submission that's still turned in: apply the sheet's Outcome if Pass or Fail.

    This covers a grade that failed to apply on an earlier run, and a marker resolving a
    Needs review row by changing its Outcome to Pass or Fail.
    """
    by_value = {value: Outcome(code) for code, value in rules.sheet_values.outcomes.items()}
    outcome = by_value.get(state.outcomes.get(sub.key, ""))
    if outcome in (Outcome.PASS, Outcome.FAIL):
        learner = students.get(sub.user_id)
        name = learner.full_name if learner else sub.user_id
        report.to_grade.append(_grade_job(sub, cw, name, outcome, rules, from_sheet=True))


def build_notes(
    decision: Decision,
    kind: CheckKind | None,
    draft_grade: float | None,
    rules: Rules,
    auto: bool = False,
) -> str:
    """Notes cell: the grade, every check's result, then the learner comment."""
    if decision.outcome is Outcome.NEEDS_REVIEW:
        grade = "Grade: marker decides"
        if auto:
            grade += " (set Outcome to Pass or Fail; Cert Ver grades and returns it next run)"
    else:
        points = rules.grades.pass_ if decision.outcome is Outcome.PASS else rules.grades.fail
        grade = f"Grade {points}"
        if auto:
            grade += " (Cert Ver grades and returns it in Classroom)"
    parts = [grade]
    if decision.checks:
        parts.append(f"Checks: {decision.checks}")
    if decision.notes:
        parts.append("Needs review: " + "; ".join(decision.notes))
    if decision.comment:
        parts.append(f"Suggested comment: {decision.comment}")
    if draft := draft_note(kind, draft_grade, decision.outcome, rules):
        parts.append(draft)
    if kind is CheckKind.RESUBMISSION:
        parts.append("Resubmission")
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
        new = [r for r in report.rows if r.tab == tab and r.key not in states[tab].keys]
        if new:
            cells = [layout.to_cells(r.cells()) for r in new]
            data.append((layout.row_range(states[tab].next_row, len(cells)), cells))
    new_issues = [i for i in report.issues if i.key not in states[issues_layout.tab].keys]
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
