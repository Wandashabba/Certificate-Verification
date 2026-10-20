"""Grading and returning in Classroom, on assignments Cert Ver created."""

import httplib2
from googleapiclient.errors import HttpError

from certver.models import Decision, Outcome
from certver.pipeline import scan
from tests.factories import course, course_work, learner, submission
from tests.integration.fakes import FakeClassroom, _displayed
from tests.integration.test_pipeline import LOG, TODAY, _rules, _sheet

THANDI, SIPHO, LERATO = "s1", "s2", "s3"


class ByLearner:
    """Verifier stand-in: a fixed outcome per learner."""

    def __init__(self, outcomes):
        self.outcomes, self.calls = outcomes, 0

    def verify(self, attachments, lrn, title, other_titles=()):
        self.calls += 1
        outcome = self.outcomes[lrn.full_name]
        reason = "name_not_visible" if outcome is Outcome.FAIL else None
        return Decision(outcome=outcome, reason_code=reason)


VERDICTS = {
    "Thandi Nkosi": Outcome.PASS,
    "Sipho Mokoena": Outcome.FAIL,
    "Lerato Dube": Outcome.NEEDS_REVIEW,
}


def _classroom(created_by_certver=True, grade_error=None):
    subs = [
        submission(id=THANDI, user_id="u1"),
        submission(id=SIPHO, user_id="u2"),
        submission(id=LERATO, user_id="u3"),
    ]
    people = {
        "u1": learner("Thandi", "Nkosi", "u1"),
        "u2": learner("Sipho", "Mokoena", "u2"),
        "u3": learner("Lerato", "Dube", "u3"),
    }
    return FakeClassroom(
        courses=[course("c1", "SAP Support Generalist", section="LB3-Supp-Gen")],
        course_work={"c1": [course_work(associatedWithDeveloper=created_by_certver)]},
        students={"c1": people},
        submissions={("c1", "w1"): subs},
        grade_error=grade_error,
    )


def _scan(classroom, sheet, dry_run=False, rules=None):
    return scan(
        classroom, sheet, ByLearner(VERDICTS), rules or _rules(), today=TODAY, dry_run=dry_run
    )


def _outcome_cell(sheet, learner_name):
    return next(r for r in sheet.data[LOG][3:] if _displayed(r[3]) == learner_name)


def test_pass_and_fail_are_graded_and_returned_needs_review_is_not():
    classroom, sheet = _classroom(), _sheet()
    report = _scan(classroom, sheet)
    assert classroom.graded == {THANDI: 100, SIPHO: 0}
    assert report.graded == 2
    assert (
        _outcome_cell(sheet, "Thandi Nkosi")[6] == "Graded and returned in Classroom by Cert Ver."
    )
    assert (
        "Cert Ver grades and returns it on the next run" in _outcome_cell(sheet, "Lerato Dube")[6]
    )


def test_rows_are_written_before_anything_is_graded():
    classroom, sheet = _classroom(), _sheet()
    real = classroom.grade_and_return

    def checked(*args):
        assert sheet.writes, "graded before the sheet row was written"
        real(*args)

    classroom.grade_and_return = checked
    _scan(classroom, sheet)
    assert classroom.graded


def test_assignments_made_in_classroom_are_never_graded():
    classroom, sheet = _classroom(created_by_certver=False), _sheet()
    report = _scan(classroom, sheet)
    assert classroom.graded == {} and report.to_grade == []
    assert "Cert Ver" not in _outcome_cell(sheet, "Thandi Nkosi")[6]


def test_dry_run_grades_nothing():
    classroom = _classroom()
    report = _scan(classroom, _sheet(), dry_run=True)
    assert classroom.graded == {}
    assert len(report.to_grade) == 2


def test_switch_off_in_rules():
    r = _rules()
    off = r.model_copy(
        update={"grades": r.grades.model_copy(update={"auto_grade_and_return": False})}
    )
    classroom = _classroom()
    _scan(classroom, _sheet(), rules=off)
    assert classroom.graded == {}


def test_failed_grading_is_retried_next_run_from_the_sheet():
    classroom, sheet = (
        _classroom(grade_error=HttpError(httplib2.Response({"status": 503}), b"")),
        _sheet(),
    )
    report = _scan(classroom, sheet)
    assert report.rows_written == 3 and report.graded == 0
    assert any("will retry next run" in e for e in report.errors)

    classroom.grade_error = None
    again = _scan(classroom, sheet)
    assert again.rows_written == 0 and again.already_logged == 3
    assert classroom.graded == {THANDI: 100, SIPHO: 0}


def test_marker_resolves_needs_review_in_the_sheet():
    classroom, sheet = _classroom(), _sheet()
    _scan(classroom, sheet)
    assert LERATO not in classroom.graded

    _outcome_cell(sheet, "Lerato Dube")[4] = "Pass (100)"  # marker picks Pass in the dropdown
    report = _scan(classroom, sheet)
    assert classroom.graded[LERATO] == 100
    assert report.to_grade[0].from_sheet


def test_returned_work_is_left_alone():
    classroom, sheet = _classroom(), _sheet()
    _scan(classroom, sheet)
    graded_before = dict(classroom.graded)
    report = _scan(classroom, sheet)
    assert classroom.graded == graded_before and report.to_grade == []


def test_no_attachment_is_never_graded_in_classroom():
    classroom = FakeClassroom(
        courses=[course("c1", "SAP Support Generalist", section="LB3-Supp-Gen")],
        course_work={"c1": [course_work(associatedWithDeveloper=True)]},
        students={"c1": {"u1": learner("Kenny", "Mohale", "u1")}},
        submissions={("c1", "w1"): [submission(id="k1", user_id="u1", attachments=())]},
    )

    class NoFile:
        calls = 0

        def verify(self, attachments, lrn, title, other_titles=()):
            from certver.verify.decide import decide
            from tests.factories import rules

            return decide([], title, rules())

    report = scan(classroom, _sheet(), NoFile(), _rules(), today=TODAY, dry_run=False)
    assert classroom.graded == {} and report.to_grade == []
