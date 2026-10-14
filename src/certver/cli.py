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

from certver import doctor as doctor_checks
from certver.cache import ExtractionCache
from certver.evaluate import load_cases, local_fetch, run_eval
from certver.models import Outcome
from certver.pipeline import ConfigError, RunReport, scan
from certver.rules import Rules, load_rules
from certver.settings import Settings, set_env_value
from certver.sheet.runs import RUN_HEADERS, append_run, run_row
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

console = Console()

STATUS_STYLE = {"ok": "[green]OK[/]", "warn": "[yellow]WARN[/]", "fail": "[red]FAIL[/]"}
OUTCOME_STYLE = {
    Outcome.PASS: "[green]Pass[/]",
    Outcome.FAIL: "[red]Fail[/]",
    Outcome.NEEDS_REVIEW: "[yellow]Needs review[/]",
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
            console.print(f"[yellow]No {tab!r} tab; run `certver tracker add-runs-tab`.[/]")
            return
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
        "key",
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for r in report.rows:
            writer.writerow(r.model_dump())
