from datetime import date

import httplib2
import pytest
from googleapiclient.errors import HttpError

from certver.models import Outcome
from certver.pipeline import ConfigError, scan
from certver.selection.rules import CheckKind
from certver.verify.vision import FatalExtractionError, TransientExtractionError
from tests.factories import course, course_work, learner, rules, submission
from tests.integration.fakes import FakeClassroom, FakeSheet, FakeVerifier

TODAY = date(2026, 10, 14)
LOG = "Thandi - Marking log"
OUTCOMES = ["Pass", "Fail", "Needs review"]
REASONS = [
    "No attachment",
    "Name not visible",
    "Wrong name",
    "Wrong course",
    "Course not visible",
    "Not completed",
    "Cropped",
]


def _rules():
    r = rules()
    reasons = dict(
        zip(
            [
                "no_attachment",
                "name_not_visible",
                "name_mismatch",
                "course_mismatch",
                "course_not_visible",
                "not_completed",
                "image_quality",
            ],
            REASONS,
            strict=True,
        )
    )
    return r.model_copy(
        update={"sheet_values": r.sheet_values.model_copy(update={"reasons": reasons})}
    )


def _sheet(log_rows=None):
    return FakeSheet(
        {
            "My Classrooms": [["Classroom", "Marker"], ["SAP Cohort A", "Thandi"]],
            "Issues": [["Date", "Classroom", "Issue"]],
            LOG: [
                ["title"],
                [],
                ["Date", "Classroom", "Course", "Learner", "Outcome", "Reason", "Notes", "key"],
                *(log_rows or []),
            ],
        },
        OUTCOMES,
        REASONS,
    )


def _classroom(subs=None, work=None, courses=None):
    work = work or [course_work()]
    return FakeClassroom(
        courses=courses or [course(), course("c9", "Not my class")],
        course_work={"c1": work},
        students={"c1": {"u1": learner(), "u2": learner("Sipho", "Mokoena", "u2")}},
        submissions={("c1", "w1"): subs if subs is not None else [submission()]},
    )


def _scan(classroom, sheet, verifier=None, dry_run=False, **kw):
    return scan(
        classroom, sheet, verifier or FakeVerifier(), _rules(), today=TODAY, dry_run=dry_run, **kw
    )


def test_writes_row_at_row_4_and_is_idempotent():
    sheet = _sheet()
    report = _scan(_classroom(), sheet)
    assert report.rows_written == 1
    row = sheet.data[LOG][3]
    assert row[:6] == [
        "2026-10-14",
        "SAP Cohort A",
        "SAP Analytics Cloud Basics",
        "Thandi Nkosi",
        "Pass",
        "",
    ]
    assert row[7] == submission().key
    assert report.skipped["classroom not in My Classrooms"] == 1

    verifier = FakeVerifier()
    again = _scan(_classroom(), sheet, verifier)
    assert again.rows_written == 0 and again.already_logged == 1
    assert verifier.calls == 0  # already-logged turn-ins cost nothing


def test_appends_after_existing_rows():
    sheet = _sheet([["2026-10-01", "SAP Cohort A", "X", "Someone", "Pass", "", "", "old-key"]])
    _scan(_classroom(), sheet)
    assert sheet.data[LOG][4][7] == submission().key


def test_fail_row_has_reason_and_comment():
    sheet = _sheet()
    _scan(_classroom(), sheet, FakeVerifier(Outcome.FAIL, "name_not_visible"))
    row = sheet.data[LOG][3]
    assert row[4:6] == ["Fail", "Name not visible"]
    assert row[6].startswith("Grade 0 | ")
    assert "Suggested comment: Please resubmit." in row[6]


def test_dry_run_writes_nothing():
    sheet = _sheet()
    report = _scan(_classroom(), sheet, dry_run=True)
    assert len(report.rows) == 1 and sheet.writes == []


def test_resubmission_gets_its_own_row():
    sheet = _sheet()
    _scan(_classroom(), sheet)
    resub = submission(
        history=(
            ("TURNED_IN", "2026-10-02T09:00:00Z"),
            ("RETURNED", "2026-10-03T09:00:00Z"),
            ("TURNED_IN", "2026-10-05T10:00:00Z"),
        ),
        assignedGrade=0,
    )
    report = _scan(_classroom([resub]), sheet)
    assert report.rows_written == 1
    assert "Resubmission" in sheet.data[LOG][4][6]


def test_hand_logged_row_is_not_duplicated():
    sheet = _sheet(
        [["2026-10-01", "SAP Cohort A", "SAP Analytics Cloud Basics", "Thandi Nkosi", "Pass"]]
    )
    verifier = FakeVerifier()
    report = _scan(_classroom(), sheet, verifier)
    assert report.hand_logged and report.rows_written == 0 and verifier.calls == 0


def test_ungraded_course_logged_once_on_issues():
    work = [course_work(), course_work(id="w2", title="Week 2", max_points=None)]
    sheet = _sheet()
    verifier = FakeVerifier()
    report = _scan(_classroom(work=work), sheet, verifier)
    assert verifier.calls == 0
    assert report.rows_written == 1
    assert sheet.data["Issues"][1][2] == "Ungraded assignment: Week 2"
    assert _scan(_classroom(work=work), sheet).rows_written == 0


def test_skipped_states_are_not_checked():
    subs = [submission(state="RETURNED", assignedGrade=100), submission(id="s2", state="CREATED")]
    verifier = FakeVerifier()
    _scan(_classroom(subs), _sheet(), verifier)
    assert verifier.calls == 0


def test_draft_grade_flag():
    sheet = _sheet()
    _scan(
        _classroom([submission(draftGrade=100)]), sheet, FakeVerifier(Outcome.FAIL, "not_completed")
    )
    assert "Draft 100: INCORRECT, should be 0" in sheet.data[LOG][3][6]


@pytest.mark.parametrize(
    "error",
    [HttpError(httplib2.Response({"status": 503}), b"{}"), TransientExtractionError("503")],
)
def test_temporary_error_writes_no_row_so_next_run_retries(error):
    sheet = _sheet()
    report = _scan(_classroom(), sheet, FakeVerifier(error=error))
    assert report.errors and report.rows == [] and sheet.writes == []


def test_fatal_model_error_stops_the_run():
    sheet = _sheet()
    with pytest.raises(FatalExtractionError):
        _scan(_classroom(), sheet, FakeVerifier(error=FatalExtractionError("bad key")))
    assert sheet.writes == []


def test_live_run_refuses_unknown_dropdown_values():
    sheet = _sheet()
    sheet.dropdown_values = (["Pass", "Fail"], REASONS)  # no "Needs review"
    with pytest.raises(ConfigError):
        _scan(_classroom(), sheet)
    assert sheet.writes == []


def test_dry_run_reports_dropdown_problems_as_warnings():
    sheet = _sheet()
    sheet.dropdown_values = (["Pass", "Fail"], REASONS)
    report = _scan(_classroom(), sheet, dry_run=True)
    assert any("Needs review" in w for w in report.warnings)


def test_classroom_filter():
    verifier = FakeVerifier()
    _scan(_classroom(), _sheet(), verifier, dry_run=True, classroom_filter=["cohort b"])
    assert verifier.calls == 0


def test_lock_file_blocks_concurrent_writes(tmp_path):
    lock = tmp_path / "scan.lock"
    lock.write_text("123")
    with pytest.raises(ConfigError):
        _scan(_classroom(), _sheet(), lock_file=lock)


def test_check_kind_values_are_stable():
    assert CheckKind.DRAFT_100 == "draft_100"
