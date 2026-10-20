"""The scan pipeline against an in-memory copy of the real gig sheet's layout."""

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
LOG = "Thandi – Marking log"
LABEL = "SAP Support Generalist (LB3-Supp-Gen)"  # how My Classrooms names the classroom
OUTCOMES = ["Pass (100)", "Fail (0)"]
REASONS = [
    "Name missing",
    "Course name missing",
    "Not shown as completed",
    "No attachment",
    "Wrong course",
    "Cropped / unclear",
    "Other",
]


def _rules():
    return rules()


def _sheet(log_rows=None):
    """Same rows and headers as "SAP Verification Tracker- Gig Sheet"."""
    return FakeSheet(
        {
            "My Classrooms": [
                ["Work split · fills in automatically from each explorer's marking log"],
                ["Explorer", "Track", "Google Classroom", "Waiting", "Marked", "Remaining"],
                ["Thandi", "Support Generalist", LABEL, "28", "0", "28"],
                ["", "", "TOTAL", "28", "0", "28"],
            ],
            "Issues": [
                ["Issues · 'Ungraded' courses (log once per course)"],
                ["Date", "Explorer", "Google Classroom", "Course", "Learner", "Issue", "Notes"],
            ],
            LOG: [
                ["Thandi's marking log · ONE row per learner you mark"],
                ["Tip: pick from the dropdowns where you can, so the totals work."],
                [
                    "Date",
                    "Google Classroom",
                    "Course",
                    "Learner name",
                    "Outcome",
                    "Reason",
                    "Notes",
                ],
                *(log_rows or []),
            ],
        },
        OUTCOMES,
        REASONS,
    )


def _classroom(subs=None, work=None, courses=None):
    work = work or [course_work()]
    return FakeClassroom(
        courses=courses
        or [
            course("c1", "SAP Support Generalist", section="LB3-Supp-Gen"),
            # Same name, different section, not listed in My Classrooms:
            course("c9", "SAP Support Generalist", section="Prep-central-LB3-Supp-Gen"),
        ],
        course_work={"c1": work},
        students={"c1": {"u1": learner(), "u2": learner("Sipho", "Mokoena", "u2")}},
        submissions={("c1", "w1"): subs if subs is not None else [submission()]},
    )


def _scan(classroom, sheet, verifier=None, dry_run=False, **kw):
    return scan(
        classroom, sheet, verifier or FakeVerifier(), _rules(), today=TODAY, dry_run=dry_run, **kw
    )


def test_writes_row_at_row_4_with_the_trackers_labels_and_is_idempotent():
    sheet = _sheet()
    report = _scan(_classroom(), sheet)
    assert report.rows_written == 1
    row = sheet.data[LOG][3]
    # Column B is the My Classrooms label, so the tracker's COUNTIFS pick the row up.
    assert [row[0], row[1], row[2], row[4], row[5]] == [
        "2026-10-14",
        LABEL,
        "SAP Analytics Cloud Basics",
        "Pass (100)",
        "",
    ]
    # The learner's name links to the submission; nothing is written past Notes (G).
    assert row[3] == (f'=HYPERLINK("{submission().link}","Thandi Nkosi"&T(N("2026-10-02 11:00")))')
    assert len(row) == 7
    assert report.skipped["classroom not in My Classrooms"] == 1

    verifier = FakeVerifier()
    again = _scan(_classroom(), sheet, verifier)
    assert again.rows_written == 0 and again.already_logged == 1
    assert verifier.calls == 0  # already-logged turn-ins cost nothing


def test_appends_after_existing_rows():
    sheet = _sheet([["2026-10-01", LABEL, "X", "Someone", "Pass (100)", "", ""]])
    _scan(_classroom(), sheet)
    assert "Thandi Nkosi" in sheet.data[LOG][4][3]


def test_fail_row_has_reason_and_comment():
    sheet = _sheet()
    _scan(_classroom(), sheet, FakeVerifier(Outcome.FAIL, "name_not_visible"))
    row = sheet.data[LOG][3]
    assert row[4:6] == ["Fail (0)", "Name missing"]
    # Notes carry only findings: no grade, no suggested comment.
    assert "Grade" not in row[6] and "Suggested comment" not in row[6]


def test_needs_review_leaves_outcome_blank():
    sheet = _sheet()
    _scan(_classroom(), sheet, FakeVerifier(Outcome.NEEDS_REVIEW))
    row = sheet.data[LOG][3]
    assert row[4] == ""  # blank Outcome: not counted as marked until a marker decides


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
    # Typed by a marker on 3 Oct, after the turn-in on 2 Oct.
    sheet = _sheet(
        [["2026-10-03", LABEL, "SAP Analytics Cloud Basics", "Thandi Nkosi", "Pass (100)"]]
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
    issue = sheet.data["Issues"][2]  # data starts on row 3
    assert issue == ["2026-10-14", "Thandi", LABEL, "Week 2", "", "Ungraded assignment"]
    assert _scan(_classroom(work=work), sheet).rows_written == 0  # logged once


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
    assert sheet.data[LOG][3][6] == "Draft grade 100 is wrong, should be 0."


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
    sheet.dropdown_values = (["Pass", "Fail"], REASONS)  # an older dropdown
    with pytest.raises(ConfigError):
        _scan(_classroom(), sheet)
    assert sheet.writes == []


def test_dry_run_reports_dropdown_problems_as_warnings():
    sheet = _sheet()
    sheet.dropdown_values = (["Pass", "Fail"], REASONS)
    report = _scan(_classroom(), sheet, dry_run=True)
    assert any("Pass (100)" in w for w in report.warnings)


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


def test_a_resubmission_after_a_row_was_logged_by_hand_still_gets_checked():
    sheet = _sheet(
        [["2026-10-01", LABEL, "SAP Analytics Cloud Basics", "Thandi Nkosi", "Fail (0)"]]
    )
    resub = submission(
        history=(
            ("TURNED_IN", "2026-10-02T09:00:00Z"),
            ("RETURNED", "2026-10-03T09:00:00Z"),
            ("TURNED_IN", "2026-10-05T10:00:00Z"),
        ),
        assignedGrade=0,
    )
    verifier = FakeVerifier()
    report = _scan(_classroom([resub]), sheet, verifier)
    assert verifier.calls == 1 and report.rows_written == 1


def test_rows_typed_by_hand_with_a_different_learner_are_not_duplicates():
    sheet = _sheet(
        [["2026-10-01", LABEL, "SAP Analytics Cloud Basics", "Sipho Mokoena", "Pass (100)"]]
    )
    assert _scan(_classroom(), sheet).rows_written == 1


def test_a_hand_logged_row_from_before_the_latest_turn_in_does_not_cover_it():
    # The marker's row is from 1 Oct; the learner turned in (again) on 2 Oct.
    sheet = _sheet(
        [["2026-10-01", LABEL, "SAP Analytics Cloud Basics", "Thandi Nkosi", "Fail (0)"]]
    )
    assert _scan(_classroom(), sheet).rows_written == 1


def test_resubmitted_before_cert_ver_existed_is_logged_once():
    # Returned and turned in again before the first run: one row covers it, and re-runs
    # don't add more (the row's Notes record the turn-in time it covers).
    resub = submission(
        history=(
            ("TURNED_IN", "2026-09-01T09:00:00Z"),
            ("RETURNED", "2026-09-02T09:00:00Z"),
            ("TURNED_IN", "2026-09-09T03:26:00Z"),
        ),
        assignedGrade=0,
    )
    sheet = _sheet()
    assert _scan(_classroom([resub]), sheet).rows_written == 1
    # The turn-in time (South African time) rides inside the link formula, not in Notes.
    assert 'T(N("2026-09-09 05:26"))' in sheet.data[LOG][3][3]
    assert "Turned in" not in sheet.data[LOG][3][6]
    again = _scan(_classroom([resub]), sheet)
    assert again.rows_written == 0 and again.already_logged == 1


def test_rows_written_before_turn_in_notes_still_count_by_date():
    # Rows written on 15 Oct without a "Turned in" note cover turn-ins up to that date.
    url = submission().link
    sheet = _sheet(
        [
            [
                "2026-10-15",
                LABEL,
                "SAP Analytics Cloud Basics",
                f'=HYPERLINK("{url}","Thandi Nkosi")',
                "Pass (100)",
                "",
                "Grade 100",
            ]
        ]
    )
    verifier = FakeVerifier()
    report = _scan(_classroom(), sheet, verifier)
    assert verifier.calls == 0 and report.already_logged == 1


def test_rows_for_returned_work_are_kept_and_never_rewritten():
    # Wandile grades and returns the work: its row stays exactly as it was, and a new
    # turn-in from someone else is added below it.
    sheet = _sheet()
    _scan(_classroom(), sheet)
    kept = list(sheet.data[LOG][3])
    returned = submission(state="RETURNED", assignedGrade=100)
    other = submission(id="s2", user_id="u2")
    report = _scan(_classroom([returned, other]), sheet)
    assert sheet.data[LOG][3] == kept
    assert report.rows_written == 1 and "Sipho Mokoena" in sheet.data[LOG][4][3]


def test_rows_from_before_the_link_stamp_still_count_by_their_notes():
    # Rows written on 15 Oct kept the turn-in time at the end of Notes.
    url = submission().link
    sheet = _sheet(
        [
            [
                "2026-10-15",
                LABEL,
                "SAP Analytics Cloud Basics",
                f'=HYPERLINK("{url}","Thandi Nkosi")',
                "Pass (100)",
                "",
                "Grade 100 | Checks: ✓ ... | Turned in 2026-10-02 11:00",
            ]
        ]
    )
    verifier = FakeVerifier()
    assert _scan(_classroom(), sheet, verifier).already_logged == 1
    assert verifier.calls == 0


def test_no_attachment_is_logged_but_never_graded_or_counted():
    sheet = _sheet()
    _scan(_classroom([submission(attachments=())]), sheet, FakeVerifier(Outcome.NOT_GRADED))
    row = sheet.data[LOG][3]
    assert row[4:6] == ["", ""]  # blank Outcome and Reason: not counted as a Fail
