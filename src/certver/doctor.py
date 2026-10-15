"""`certver doctor`: read-only checks that the environment is ready for a run.

Never writes to Classroom, Drive or the tracker.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from google.genai import errors as genai_errors
from googleapiclient.errors import HttpError

from certver.models import Course
from certver.rules import Rules, load_rules
from certver.settings import Settings
from certver.sheet.schema import a1, check_mapping
from certver.sheet.tracker import course_matches, map_courses, parse_my_classrooms
from certver.verify.vision import make_client
from certver.workspace import classroom, drive, sheets
from certver.workspace.auth import AuthError, load_credentials

Status = Literal["ok", "warn", "fail"]
MAX_LISTED = 30


@dataclass(frozen=True)
class Check:
    name: str
    status: Status
    detail: str = ""


def run(settings: Settings) -> Iterator[Check]:
    try:
        rules = load_rules(settings.rules_file)
    except Exception as exc:  # noqa: BLE001 - any parse/validation error is reported as-is
        yield Check("Rules file", "fail", f"{settings.rules_file}: {exc}")
        return
    yield Check("Rules file", "ok", str(settings.rules_file))

    if settings.gemini_api_key:
        yield from _check_gemini(settings)
    else:
        yield Check("Gemini API key", "fail", "GEMINI_API_KEY is not set in .env")

    try:
        creds = load_credentials(settings)
    except AuthError as exc:
        yield Check("Google sign-in", "fail", str(exc))
        return
    yield Check("Google sign-in", "ok", "token valid; all required scopes granted")

    courses: list[Course] = []
    yield from _check_account(settings, creds)
    yield from _check_classroom(creds, courses)
    yield from _check_tracker(settings, rules, creds, courses)


def _check_gemini(settings: Settings) -> Iterator[Check]:
    """Looks up the configured model: proves the key works without sending any content."""
    client = make_client(settings.gemini_api_key.get_secret_value())
    try:
        model = client.models.get(model=settings.gemini_model)
    except genai_errors.APIError as exc:
        yield Check("Gemini API", "fail", f"{settings.gemini_model}: {exc.code} {exc.message}")
        return
    yield Check("Gemini API", "ok", f"key valid; model {settings.gemini_model} ({model.version})")


def _check_account(settings: Settings, creds) -> Iterator[Check]:
    try:
        email = drive.signed_in_email(drive.service(creds))
    except HttpError as exc:
        yield Check("Signed-in account", "fail", _http_detail(exc))
        return
    domain = settings.google_workspace_domain.lower()
    if not email.lower().endswith("@" + domain):
        yield Check("Signed-in account", "fail", f"{email} is not a {domain} account")
    elif settings.google_account and email.lower() != settings.google_account.lower():
        yield Check("Signed-in account", "warn", f"{email} (expected {settings.google_account})")
    else:
        yield Check("Signed-in account", "ok", email)


def _check_classroom(creds, courses: list[Course]) -> Iterator[Check]:
    """Appends the courses it finds to `courses` for the tracker checks."""
    try:
        courses.extend(classroom.list_teaching_courses(classroom.service(creds)))
    except HttpError as exc:
        yield Check("Classroom access", "fail", _http_detail(exc))
        return
    if not courses:
        yield Check(
            "Classroom access",
            "warn",
            "Account is not a teacher on any active course. Add it as co-teacher.",
        )
        return
    names = sorted(c.name for c in courses)
    yield Check(
        "Classroom access",
        "ok",
        f"teacher on {len(courses)} active course(s):\n" + _list(names),
    )


def _check_tracker(
    settings: Settings, rules: Rules, creds, courses: list[Course]
) -> Iterator[Check]:
    sid = settings.tracker_spreadsheet_id
    if not sid:
        yield Check("Tracker sheet", "fail", "TRACKER_SPREADSHEET_ID is not set in .env")
        return
    svc = sheets.service(creds)
    cfg = rules.tracker
    try:
        title, tabs = sheets.list_tabs(svc, sid)
    except HttpError as exc:
        yield Check("Tracker sheet", "fail", _http_detail(exc))
        return
    yield Check("Tracker sheet", "ok", f"{title!r}: {len(tabs)} tab(s)\n" + _list(tabs))

    for tab in (cfg.my_classrooms_tab, cfg.issues_tab):
        if tab in tabs:
            preview = sheets.read_values(svc, sid, a1(tab, "A1:H3"))
            rows = [" | ".join(r) for r in preview] or ["(empty)"]
            yield Check(f"Tab '{tab}'", "ok", "first rows:\n" + _list(rows))
        else:
            yield Check(f"Tab '{tab}'", "fail", "not found; update tracker tab names in rules.yaml")

    match = cfg.marking_log_tab_match.lower()
    log_tabs = [t for t in tabs if match in t.lower()]
    if not log_tabs:
        yield Check(
            "Marking log tabs",
            "fail",
            f"no tab name contains {cfg.marking_log_tab_match!r}; update rules.yaml",
        )
        return
    yield Check("Marking log tabs", "ok", _list(log_tabs))

    if cfg.my_classrooms_tab in tabs:
        yield _check_mapping(svc, sid, rules, tabs, courses)
    if cfg.runs_tab in tabs:
        yield Check(f"Tab '{cfg.runs_tab}'", "ok", "live runs are recorded here")
    else:
        yield Check(
            f"Tab '{cfg.runs_tab}'", "ok", "not in this sheet (optional; run summaries skipped)"
        )

    cols = cfg.columns
    for tab in log_tabs:
        try:
            dropdowns = sheets.read_dropdowns(
                svc, sid, tab, cfg.first_data_row, [cols.outcome, cols.reason]
            )
        except HttpError as exc:
            yield Check(f"Dropdowns '{tab}'", "fail", _http_detail(exc))
            continue
        outcome, reason = dropdowns[cols.outcome], dropdowns[cols.reason]
        errors, warnings = check_mapping(rules.sheet_values, outcome, reason)
        lines = [
            f"Outcome ({cols.outcome}{cfg.first_data_row}): "
            + (", ".join(outcome.values) if outcome else "no dropdown"),
            f"Reason ({cols.reason}{cfg.first_data_row}): "
            + (", ".join(reason.values) if reason else "no dropdown"),
            *errors,
            *warnings,
        ]
        status: Status = "fail" if errors else "warn" if warnings else "ok"
        yield Check(f"Dropdowns '{tab}'", status, "\n".join(lines))


def _check_mapping(svc, sid: str, rules: Rules, tabs: list[str], courses: list[Course]) -> Check:
    cfg = rules.tracker
    mc = cfg.my_classrooms
    rows = sheets.read_values(svc, sid, a1(cfg.my_classrooms_tab, f"A{mc.header_row}:Z"))
    entries, errors = parse_my_classrooms(rows, mc)
    if errors:
        return Check("Classroom → marker", "fail", "\n".join(errors) + "\nUpdate rules.yaml.")
    mapping, map_errors = map_courses(courses, entries, tabs, cfg.marking_log_tab_match)
    lines = [
        f"{t.label} → {t.tab}" for t in sorted(mapping.values(), key=lambda t: (t.tab, t.label))
    ]
    unseen = [
        e.classroom for e in entries if not any(course_matches(c, e.classroom) for c in courses)
    ]
    detail = [f"{len(entries)} listed, {len(mapping)} mapped:", _list(lines)]
    detail += map_errors
    if unseen:
        detail += ["Listed but not visible to this account (add it as co-teacher):", _list(unseen)]
    status: Status = "fail" if map_errors else "warn" if unseen or not mapping else "ok"
    return Check("Classroom → marker", status, "\n".join(detail))


def _list(items: list[str]) -> str:
    shown = [f"  • {i}" for i in items[:MAX_LISTED]]
    if len(items) > MAX_LISTED:
        shown.append(f"  … and {len(items) - MAX_LISTED} more")
    return "\n".join(shown)


def _http_detail(exc: HttpError) -> str:
    return f"HTTP {exc.resp.status}: {exc.reason}"
