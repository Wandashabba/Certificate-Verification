"""Command-line entry point: `certver`."""

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

import typer
from rich.console import Console
from rich.table import Table

from certver import cohorts
from certver import doctor as doctor_checks
from certver.cache import ExtractionCache
from certver.evaluate import load_cases, local_fetch, run_eval
from certver.models import Outcome
from certver.mywork import GIG_COLUMNS, gig_row
from certver.pipeline import ConfigError, RunReport, course_wanted, scan
from certver.rules import Rules, load_rules
from certver.settings import Settings, set_env_value
from certver.sheet import cohort_sheet
from certver.sheet.runs import RUN_HEADERS, append_run, run_row
from certver.sheet.schema import a1
from certver.verify.credly import CredlyReader
from certver.verify.submission import Verifier
from certver.verify.vision import Extractor, FatalExtractionError, make_client
from certver.workspace import auth, classroom, drive, sheets

app = typer.Typer(
    no_args_is_help=True,
    help="Cert Ver: verify SAP course-completion submissions (read-only on Classroom).",
)
auth_app = typer.Typer(no_args_is_help=True, help="Google sign-in for the coordinator account.")
app.add_typer(auth_app, name="auth")
tracker_app = typer.Typer(no_args_is_help=True, help="Tracker spreadsheet utilities.")
app.add_typer(tracker_app, name="tracker")
assignment_app = typer.Typer(
    no_args_is_help=True,
    help="SAP assignments Cert Ver creates, so it can grade and return them in Classroom.",
)
app.add_typer(assignment_app, name="assignment")

console = Console()

STATUS_STYLE = {"ok": "[green]OK[/]", "warn": "[yellow]WARN[/]", "fail": "[red]FAIL[/]"}
OUTCOME_STYLE = {
    Outcome.PASS: "[green]Pass[/]",
    Outcome.FAIL: "[red]Fail[/]",
    Outcome.NEEDS_REVIEW: "[yellow]Needs review[/]",
    Outcome.NOT_GRADED: "[dim]Not graded[/]",
}


@auth_app.command("login")
def auth_login() -> None:
    """Open the browser to sign in and store a refresh token."""
    settings = Settings()
    try:
        auth.login(settings)
    except auth.AuthError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1) from exc
    console.print(f"[green]Signed in.[/] Token saved to {settings.google_token_file}")
    console.print("Next: run [bold]certver doctor[/].")


@tracker_app.command("create-sandbox")
def tracker_create_sandbox(
    marker: Annotated[
        list[str], typer.Option("--marker", "-m", help="Marker name (one Marking log tab each).")
    ],
    title: Annotated[str, typer.Option(help="Spreadsheet title.")] = "Cert Ver sandbox tracker",
    save: Annotated[
        bool, typer.Option(help="Save the new ID as TRACKER_SPREADSHEET_ID in .env.")
    ] = True,
) -> None:
    """Create a test tracker with the layout Cert Ver expects (owned by the signed-in account)."""
    settings = Settings()
    rules = _load_rules(settings)
    try:
        creds = auth.load_credentials(settings)
    except auth.AuthError as exc:
        _fail(str(exc))
    sid, url = sheets.create_sandbox(sheets.service(creds), title, marker, rules)
    console.print(f"[green]Created[/] {title}: {url}")
    if save:
        set_env_value(Path(".env"), "TRACKER_SPREADSHEET_ID", sid)
        console.print("Saved as TRACKER_SPREADSHEET_ID in .env.")
    console.print("Next: fill in [bold]My Classrooms[/], then run [bold]certver doctor[/].")


@tracker_app.command("add-runs-tab")
def tracker_add_runs_tab() -> None:
    """Add the Runs tab (one summary row per live run) to the configured tracker."""
    settings = Settings()
    rules = _load_rules(settings)
    if not settings.tracker_spreadsheet_id:
        _fail("TRACKER_SPREADSHEET_ID is not set in .env")
    try:
        creds = auth.load_credentials(settings)
    except auth.AuthError as exc:
        _fail(str(exc))
    svc = sheets.service(creds)
    tab = rules.tracker.runs_tab
    if tab in sheets.list_tabs(svc, settings.tracker_spreadsheet_id)[1]:
        console.print(f"The tracker already has a {tab!r} tab.")
        return
    sheets.add_tab(svc, settings.tracker_spreadsheet_id, tab, RUN_HEADERS)
    console.print(f"[green]Added[/] the {tab!r} tab.")


@assignment_app.command("create")
def assignment_create(
    classroom_name: Annotated[
        str, typer.Option("--classroom", "-c", help="Classroom ID or part of its name.")
    ],
    title: Annotated[str, typer.Option(help="Assignment title, e.g. the SAP course name.")],
    description: Annotated[str, typer.Option(help="Instructions for learners.")] = "",
    due: Annotated[
        str | None, typer.Option(help="Due date, YYYY-MM-DD (23:59 South African time).")
    ] = None,
    draft: Annotated[
        bool, typer.Option("--draft", help="Create it as a draft instead of publishing.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Don't ask for confirmation.")] = False,
) -> None:
    """Create a 100-point assignment that Cert Ver is allowed to grade and return."""
    settings = Settings()
    svc = classroom.service(_credentials(settings))
    course = _one_course(svc, classroom_name)
    due_date = None
    if due:
        try:
            due_date = datetime.strptime(due, "%Y-%m-%d").date()
        except ValueError:
            _fail(f"--due must look like 2026-11-30, not {due!r}")

    state = "a draft" if draft else "published (learners see it straight away)"
    console.print(f"Classroom: [bold]{course.name}[/]\nTitle: [bold]{title}[/]\nState: {state}")
    if not yes and not typer.confirm("Create this assignment?"):
        raise typer.Exit(1)
    created = classroom.create_assignment(
        svc, course.id, title, description, due_date, publish=not draft
    )
    console.print(f"[green]Created[/] {created.title} (100 points). Cert Ver will grade it.")
    if created.alternate_link:
        console.print(created.alternate_link)


@assignment_app.command("list")
def assignment_list(
    classroom_name: Annotated[
        str | None, typer.Option("--classroom", "-c", help="Classroom ID or part of its name.")
    ] = None,
) -> None:
    """Show each assignment and whether Cert Ver can grade it."""
    settings = Settings()
    svc = classroom.service(_credentials(settings))
    filters = [classroom_name] if classroom_name else None
    table = Table()
    for col in ("Classroom", "Assignment", "Points", "Graded by"):
        table.add_column(col, overflow="fold")
    for course in classroom.list_teaching_courses(svc):
        if not course_wanted(course, filters):
            continue
        for cw in classroom.list_course_work(svc, course.id):
            if cw.work_type != "ASSIGNMENT":
                continue
            points = f"{cw.max_points:g}" if cw.max_points else "Ungraded"
            who = "[green]Cert Ver[/]" if cw.created_by_certver else "Marker (made in Classroom)"
            table.add_row(course.name, cw.title, points, who)
    console.print(table)


@app.command("mywork")
def mywork_cmd(
    csv_path: Annotated[Path, typer.Option("--csv", help="Where to save the rows.")],
) -> None:
    """Save the account's own learner work (classes it is enrolled in) as gig-tracker rows."""
    settings = Settings()
    svc = classroom.service(_credentials(settings))
    today = datetime.now(ZoneInfo(settings.timezone)).date()
    rows = []
    with console.status("Reading your classes…"):
        for course in classroom.list_enrolled_courses(svc):
            topics = classroom.list_topics(svc, course.id)
            teachers = classroom.list_teachers(svc, course.id)
            for work, submission in classroom.list_my_work(svc, course.id):
                rows.append(gig_row(course, work, submission, topics, teachers, today))
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=GIG_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    console.print(f"Saved {len(rows)} rows to {csv_path}")


@app.command("cohorts")
def cohorts_cmd(
    create: Annotated[
        str | None,
        typer.Option("--create", help="Create a new tracker with this title (saved in .env)."),
    ] = None,
    classroom_filter: Annotated[
        list[str] | None,
        typer.Option("--classroom", "-c", help="Classroom ID or part of its name. Repeatable."),
    ] = None,
) -> None:
    """Rebuild the gig & learner tracker from the classes this account teaches."""
    settings = Settings()
    creds = _credentials(settings)
    csvc, ssvc = classroom.service(creds), sheets.service(creds)
    tz = ZoneInfo(settings.timezone)
    now = datetime.now(tz)

    data = []
    with console.status("Reading Classroom…"):
        for course in classroom.list_teaching_courses(csvc):
            if not course_wanted(course, classroom_filter):
                continue
            data.append(
                cohorts.ClassData(
                    info=cohorts.parse_class(course.id, course.name, course.section),
                    work=classroom.list_all_work(csvc, course.id),
                    submissions=classroom.list_all_submissions(csvc, course.id),
                    students={
                        uid: s.full_name
                        for uid, s in classroom.list_students(csvc, course.id).items()
                    },
                    teachers=classroom.list_teachers(csvc, course.id),
                    topics=classroom.list_topics(csvc, course.id),
                )
            )
    if not data:
        _fail("This account teaches no matching classes.")

    if create:
        sid, url = sheets.create_spreadsheet(ssvc, cohort_sheet.spreadsheet_body(create))
        set_env_value(Path(".env"), "COHORT_SPREADSHEET_ID", sid)
        console.print(f"[green]Created[/] {create}: {url} (saved as COHORT_SPREADSHEET_ID)")
    elif settings.cohort_spreadsheet_id:
        sid = settings.cohort_spreadsheet_id
    else:
        _fail('No tracker yet. Run with --create "<title>" first.')

    # Settings people keep in the sheet: class overrides, work types, merges, milestones.
    layout_ids = {s["properties"]["sheetId"] for s in sheets.sheet_layout(ssvc, sid)}
    sheets.batch_update(
        ssvc,
        sid,
        cohort_sheet.missing_tab_requests(layout_ids) + cohort_sheet.tab_requests(),
    )
    tabs = list(cohort_sheet.DATA_TABS)
    existing = dict(
        zip(tabs, sheets.batch_read_values(ssvc, sid, [a1(t, "A1:AZ") for t in tabs]), strict=True)
    )
    read_as = [d.info for d in data]
    overrides = {
        r.get("Classroom ID", ""): r for r in cohort_sheet.records(existing[cohort_sheet.CLASSES])
    }
    for d in data:
        row = overrides.get(d.info.course_id)
        if row is None:  # new class: seed known aliases
            row = {"Cohort Override": cohorts.COHORT_ALIASES.get(d.info.cohort, "")}
        d.info = cohorts.with_override(
            d.info, row.get("Cohort Override", ""), row.get("Block Override", "")
        )
    learner_records = cohort_sheet.records(existing[cohort_sheet.LEARNERS])
    uid_by_key = {r.get("Learner Key", ""): r.get("Classroom User ID", "") for r in learner_records}
    report_settings = cohorts.Settings(
        work_types={
            r.get("Classroom ID", ""): r["Type"]
            for r in cohort_sheet.records(existing[cohort_sheet.GIGS])
            if r.get("Type") in cohorts.WORK_TYPES
        },
        same_as={
            (r["Cohort"], r["Classroom User ID"]): uid_by_key[r["Same As"]]
            for r in learner_records
            if uid_by_key.get(r.get("Same As", "")) and r.get("Classroom User ID")
        },
        milestones=cohorts.parse_milestones(existing[cohort_sheet.MILESTONES]),
    )
    tracking: list[list[str]] = []
    if settings.gig_management_spreadsheet_id:
        gm = settings.gig_management_spreadsheet_id
        try:
            repo, tracking = sheets.batch_read_values(
                ssvc, gm, [a1("Gig Repository", "A1:Z500"), a1("Gig Tracking", "A1:Z200")]
            )
            report_settings.repository = cohort_sheet.records(repo)
        except Exception as exc:  # the team's sheet is optional; carry on without it
            console.print(f"[yellow]Could not read the Gig Management sheet:[/] {exc}")

    report = cohorts.build(data, now, report_settings)
    cohort_sheet.merge_manual(
        report.gigs, existing[cohort_sheet.GIGS], "Classroom ID", cohorts.GIG_MANUAL
    )
    cohort_sheet.merge_manual(
        report.learners, existing[cohort_sheet.LEARNERS], "Learner Key", cohorts.LEARNER_MANUAL
    )
    rows = {
        cohort_sheet.GIGS: report.gigs,
        cohort_sheet.PARTICIPANTS: report.participants,
        cohort_sheet.LEARNERS: report.learners,
        cohort_sheet.CLASSES: cohorts.class_rows(read_as, data, report),
        cohort_sheet.MILESTONES: cohorts.milestone_rows(report_settings.milestones),
    }
    plan = cohorts.plan_rows(tracking, report)

    # Filters people set, and a learner picked below B2 (B2 is the only picker).
    filters = cohort_sheet.kept_filters(
        sheets.sheet_layout(ssvc, sid), {t: (existing[t] or [[]])[0] for t in tabs}
    )
    keys = {r["Learner Key"] for r in report.learners}
    picked = [
        v[0]
        for v in sheets.read_values(ssvc, sid, a1(cohort_sheet.VIEW, "B3:B3"))
        if v and v[0] in keys
    ]

    with console.status("Writing the tracker…"):
        for tab in tabs:
            sheets.set_row_count(
                ssvc, sid, cohort_sheet.SHEET_IDS[tab], max(len(rows[tab]) + 50, 200)
            )
        sheets.clear_ranges(
            ssvc,
            sid,
            [a1(t, "A1:AZ") for t in tabs] + cohort_sheet.dashboard_clear_ranges(),
        )
        data_values = [
            (a1(tab, "A1"), cohort_sheet.table(columns, rows[tab]))
            for tab, columns in cohort_sheet.DATA_TABS.items()
        ]
        refreshed = now.strftime("%d %b %Y %H:%M")
        first = report.learners[0]["Learner Key"] if create and report.learners else None
        first = picked[0] if picked else first
        sheets.batch_write_values(
            ssvc,
            sid,
            data_values
            + cohort_sheet.dashboard_values(report, refreshed, len(data), plan)
            + cohort_sheet.learner_view_values(first)
            + cohort_sheet.about_values(),
        )
        sheets.batch_update(
            ssvc,
            sid,
            cohort_sheet.reset_requests(sheets.sheet_layout(ssvc, sid))
            + cohort_sheet.format_requests(len(report.learners), filters),
        )

    # Keep today's numbers so the app can show trends (the sheet only holds the latest).
    from certver.store import open_store

    store = open_store(settings, ssvc)
    store.save_snapshot(now.date(), report.blocks, report.learners)
    store.log(settings.google_account or "certver", "refresh", f"{len(data)} classes")
    store.close()

    active = [r for r in report.learners if r.get("Status") == "Active"]
    at_risk = sum(r["At-Risk Status"] == "At risk" for r in active)
    console.print(
        f"{len(data)} classes: {len(report.gigs)} work items, {len(active)} active learners "
        f"({at_risk} at risk), {len(report.learners) - len(active)} left or merged. "
        f"Left out {report.skipped_submissions} submissions from removed accounts."
    )


def _credentials(settings: Settings):
    try:
        return auth.load_credentials(settings)
    except auth.AuthError as exc:
        _fail(str(exc))


def _one_course(svc, name: str):
    matches = [c for c in classroom.list_teaching_courses(svc) if course_wanted(c, [name])]
    if len(matches) != 1:
        found = ", ".join(c.name for c in matches) or "none"
        _fail(f"--classroom {name!r} must match exactly one classroom (matched: {found}).")
    return matches[0]


@app.command("digest")
def digest_cmd(
    days: Annotated[int, typer.Option(help="Compare with this many days ago.")] = 7,
) -> None:
    """Print the weekly summary: at risk per cohort, who is new, who recovered, who has no
    follow-up logged. Reads the tracker and the app's history; sends nothing."""
    from datetime import date, timedelta

    from certver.app import data
    from certver.store import open_store

    settings = Settings()
    if not settings.cohort_spreadsheet_id:
        _fail("No tracker yet. Run certver cohorts first.")
    ssvc = sheets.service(_credentials(settings))
    t = data.load(ssvc, settings.cohort_spreadsheet_id)
    store = open_store(settings, ssvc)
    target = (date.today() - timedelta(days=days)).isoformat()
    earlier = [d for d in store.days() if d <= target]
    before = store.learners_on(earlier[-1]) if earlier else {}
    console.print(
        data.digest_text(data.digest(t, before, store.latest_outcomes(), days), t.updated)
    )
    if not before:
        console.print(f"[yellow]No history from {days} days ago yet, so no comparison.[/]")


@app.command("schedule")
def schedule_cmd(
    hour: Annotated[int, typer.Option(help="Hour of the day (24h, this computer's time).")] = 6,
    install: Annotated[
        bool, typer.Option(help="Install it (macOS). Without this, only show.")
    ] = False,
) -> None:
    """Refresh the tracker every morning on this Mac (launchd). Shows the job unless --install."""
    import shutil

    certver = shutil.which("certver") or "certver"
    root = Path.cwd()
    log = root / ".certver" / "schedule.log"
    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>org.umuzi.certver.cohorts</string>
  <key>ProgramArguments</key><array><string>{certver}</string><string>cohorts</string></array>
  <key>WorkingDirectory</key><string>{root}</string>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>{hour}</integer>
    <key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict></plist>
"""
    target = Path.home() / "Library" / "LaunchAgents" / "org.umuzi.certver.cohorts.plist"
    if not install:
        console.print(plist)
        console.print(f"Run with --install to save this to {target} and turn it on.")
        return
    import subprocess

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(plist, encoding="utf-8")
    subprocess.run(["launchctl", "unload", str(target)], check=False, capture_output=True)
    subprocess.run(["launchctl", "load", str(target)], check=True)
    console.print(
        f"[green]Installed.[/] The tracker refreshes every day at {hour:02d}:00. "
        f"Log: {log}. Remove with: launchctl unload {target} && rm {target}"
    )


@app.command("app")
def app_cmd(
    port: Annotated[int, typer.Option(help="Port on this computer.")] = 8501,
) -> None:
    """Open the tracker web app in your browser (needs: uv sync --extra app)."""
    import subprocess
    import sys

    try:
        import streamlit  # noqa: F401
    except ImportError:
        _fail("The app isn't installed. Run: uv sync --extra app")
    main = Path(__file__).parent / "app" / "main.py"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(main),
            "--server.port",
            str(port),
            "--server.headless",
            "false",
        ],
        check=False,
    )


@app.command()
def doctor() -> None:
    """Check config, sign-in, Classroom access and the tracker's tabs and dropdowns (read-only)."""
    table = Table(show_lines=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Check", no_wrap=True)
    table.add_column("Detail")

    failed = False
    with console.status("Running checks…"):
        for check in doctor_checks.run(Settings()):
            failed |= check.status == "fail"
            table.add_row(STATUS_STYLE[check.status], check.name, check.detail)
    console.print(table)
    if failed:
        raise typer.Exit(1)


@app.command("scan")
def scan_cmd(
    classroom_filter: Annotated[
        list[str] | None,
        typer.Option("--classroom", "-c", help="Classroom ID or part of its name. Repeatable."),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Verify and print rows, but write nothing.")
    ] = False,
    max_verifications: Annotated[
        int, typer.Option(help="Stop after this many Gemini calls (cached files are free).")
    ] = 200,
    csv_out: Annotated[
        Path | None, typer.Option("--csv", help="Also save the rows to this CSV file.")
    ] = None,
) -> None:
    """Check turned-in submissions and log the results in the tracker."""
    settings = Settings()
    rules = _load_rules(settings)
    if not settings.tracker_spreadsheet_id:
        _fail("TRACKER_SPREADSHEET_ID is not set in .env")
    if not settings.gemini_api_key:
        _fail("GEMINI_API_KEY is not set in .env")
    try:
        creds = auth.load_credentials(settings)
    except auth.AuthError as exc:
        _fail(str(exc))

    drive_svc = drive.service(creds)
    cache = ExtractionCache(settings.state_dir / "cache.db")
    verifier = Verifier(
        fetch=lambda file_id: drive.download(drive_svc, file_id),
        extractor=_extractor(settings),
        cache=cache,
        rules=rules,
        max_calls=max_verifications,
        credly=CredlyReader(),
    )
    tracker = sheets.GoogleSheets(sheets.service(creds), settings.tracker_spreadsheet_id)
    tz = ZoneInfo(settings.timezone)
    started = datetime.now(tz)
    report, failure = None, None
    try:
        with console.status("Scanning Classroom…"):
            report = scan(
                classroom.GoogleClassroom(classroom.service(creds)),
                tracker,
                verifier,
                rules,
                today=started.date(),
                dry_run=dry_run,
                classroom_filter=classroom_filter,
                lock_file=settings.state_dir / "scan.lock",
                timezone=settings.timezone,
            )
    except ConfigError as exc:
        failure = f"Nothing was written. {exc}"
    except FatalExtractionError as exc:
        failure = f"Stopped; nothing was written. {exc}"
    except Exception as exc:
        if not dry_run:
            _record_run(tracker, rules, None, started, f"Crashed: {type(exc).__name__}: {exc}")
        raise
    finally:
        cache.close()

    if not dry_run:
        _record_run(tracker, rules, report, started, failure)
    if failure:
        _fail(failure)

    _print_report(report)
    _save_run(report, settings.state_dir)
    if csv_out:
        _write_csv(report, csv_out)
        console.print(f"Rows saved to {csv_out}")
    if report.errors:
        raise typer.Exit(1)


@app.command("eval")
def eval_cmd(
    cases_file: Annotated[Path, typer.Argument(help="Golden-set CSV (see certver/evaluate.py).")],
) -> None:
    """Measure the verifier against human verdicts. Fails if there is any false Pass."""
    settings = Settings()
    rules = _load_rules(settings)
    if not settings.gemini_api_key:
        _fail("GEMINI_API_KEY is not set in .env")
    cases = load_cases(cases_file)
    cache = ExtractionCache(settings.state_dir / "cache.db")
    verifier = Verifier(
        fetch=local_fetch,
        extractor=_extractor(settings),
        cache=cache,
        rules=rules,
        max_calls=len(cases) * 5,
    )
    try:
        with console.status(f"Verifying {len(cases)} case(s)…"):
            result = run_eval(cases, verifier)
    finally:
        cache.close()

    table = Table(title="Expected (rows) vs got (columns)")
    table.add_column("")
    for got in Outcome:
        table.add_column(OUTCOME_STYLE[got], justify="right")
    for expected in Outcome:
        counts = [str(result.confusion[(expected, got)]) for got in Outcome]
        table.add_row(OUTCOME_STYLE[expected], *counts)
    console.print(table)
    console.print(f"{result.correct}/{result.total} correct; {verifier.calls} Gemini call(s).")
    for line in result.mismatches:
        console.print(f"  • {line}")
    if result.false_passes:
        console.print(f"[red bold]{len(result.false_passes)} false Pass(es): not ready.[/]")
        raise typer.Exit(1)


def _record_run(
    tracker: sheets.GoogleSheets,
    rules: Rules,
    report: RunReport | None,
    started: datetime,
    failure: str | None,
) -> None:
    """Best effort: a problem recording the run must not hide the run's own result."""
    tab = rules.tracker.runs_tab
    try:
        if tab not in tracker.tabs():
            return  # optional: Cert Ver never adds tabs to the team's sheet
        duration = (datetime.now(started.tzinfo) - started).total_seconds()
        append_run(tracker, tab, run_row(report, started, duration, failure))
    except Exception as exc:  # noqa: BLE001
        console.print(f"[yellow]Could not record the run in {tab!r}: {exc}[/]")


def _extractor(settings: Settings) -> Extractor:
    client = make_client(settings.gemini_api_key.get_secret_value())
    return Extractor(client, model=settings.gemini_model)


def _load_rules(settings: Settings) -> Rules:
    try:
        return load_rules(settings.rules_file)
    except Exception as exc:  # noqa: BLE001 - show any parse/validation error and stop
        _fail(f"{settings.rules_file}: {exc}")


def _fail(message: str) -> None:
    console.print(f"[red]{message}[/]")
    raise typer.Exit(1)


def _print_report(report: RunReport) -> None:
    if report.rows:
        table = Table(title="Rows (dry run: not written)" if report.dry_run else "Rows")
        for col in ("Tab", "Learner", "Course", "Outcome", "Reason", "Notes"):
            table.add_column(col, overflow="fold")
        for r in report.rows:
            reason = r.reason_value or (
                f"[dim]{r.reason_code} (unmapped)[/]" if r.reason_code else ""
            )
            table.add_row(r.tab, r.learner, r.course, OUTCOME_STYLE[r.outcome], reason, r.notes)
        console.print(table)
    for issue in report.issues:
        console.print(f"[yellow]Issue[/] {issue.classroom}: {issue.issue}")

    outcomes = {o: sum(r.outcome is o for r in report.rows) for o in Outcome}
    console.print(
        f"\nChecked {len(report.rows)}: "
        + ", ".join(f"{OUTCOME_STYLE[o]} {n}" for o, n in outcomes.items())
        + f". Already logged {report.already_logged}. Gemini calls {report.model_calls}."
    )
    if not report.dry_run:
        console.print(f"Rows written: {report.rows_written}")
    if report.to_grade:
        if report.dry_run:
            console.print(f"Would grade and return in Classroom: {len(report.to_grade)}")
        else:
            console.print(
                f"Graded and returned in Classroom: {report.graded} of {len(report.to_grade)}"
            )
    if report.skipped:
        console.print(
            "Skipped: " + ", ".join(f"{k} ({n})" for k, n in report.skipped.most_common())
        )
    for line in report.hand_logged:
        console.print(f"[yellow]Possibly logged by hand, not written:[/] {line}")
    if report.stopped_early:
        console.print(f"[yellow]Stopped early:[/] {report.stopped_early}. Run again to continue.")
    for w in report.warnings:
        console.print(f"[yellow]Warning:[/] {w}")
    for e in report.errors:
        console.print(f"[red]Error:[/] {e}")


def _save_run(report: RunReport, state_dir: Path) -> None:
    runs = state_dir / "runs"
    runs.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    payload = report.model_dump(mode="json")
    payload["skipped"] = dict(report.skipped)
    (runs / f"{stamp}.json").write_text(json.dumps(payload, indent=2))


def _write_csv(report: RunReport, path: Path) -> None:
    fields = [
        "tab",
        "date",
        "classroom",
        "course",
        "learner",
        "outcome_value",
        "reason_value",
        "notes",
        "link",
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for r in report.rows:
            writer.writerow(r.model_dump())
