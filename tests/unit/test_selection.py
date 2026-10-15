import pytest

from certver.selection.rules import (
    Action,
    CheckKind,
    course_action,
    course_work_action,
    submission_action,
)
from tests.factories import course, course_work, rules, submission

CFG = rules().selection


def test_hands_on_practice_course_is_skipped():
    result = course_action(course(name="SAP Hands-on Practice B"), [course_work()], CFG)
    assert result.action is Action.SKIP


def test_ungraded_assignment_flags_the_whole_course():
    work = [course_work(), course_work(id="w2", title="Week 2", max_points=None)]
    result = course_action(course(), work, CFG)
    assert result.action is Action.ISSUE
    assert result.reason == "Ungraded assignment"
    assert result.detail == "Week 2"


def test_ungraded_learner_commitment_declaration_does_not_flag_course():
    work = [
        course_work(),
        course_work(id="w2", title="Learner Commitment Declaration", max_points=None),
    ]
    assert course_action(course(), work, CFG).action is Action.CHECK


def test_ungraded_material_does_not_flag_course():
    work = [course_work(), course_work(id="w2", max_points=None, workType="MATERIAL")]
    assert course_action(course(), work, CFG).action is Action.CHECK


@pytest.mark.parametrize(
    ("work", "expected"),
    [
        (course_work(), Action.CHECK),
        (course_work(max_points=50), Action.SKIP),
        (course_work(title="Learner Commitment Declaration"), Action.SKIP),
        (course_work(title="Hands-on Practice: Week 1"), Action.SKIP),
        (course_work(workType="SHORT_ANSWER_QUESTION"), Action.SKIP),
        (course_work(state="DRAFT"), Action.SKIP),
    ],
)
def test_course_work_action(work, expected):
    assert course_work_action(work, CFG).action is expected


RETURNED_THEN_TURNED_IN = (
    ("TURNED_IN", "2026-10-02T09:00:00Z"),
    ("RETURNED", "2026-10-03T09:00:00Z"),
    ("TURNED_IN", "2026-10-05T10:00:00Z"),
)


@pytest.mark.parametrize(
    ("sub", "action", "kind"),
    [
        (submission(state="CREATED"), Action.SKIP, None),
        (submission(state="NEW"), Action.SKIP, None),
        (submission(state="RECLAIMED_BY_STUDENT"), Action.SKIP, None),
        (submission(state="RETURNED", assignedGrade=100), Action.SKIP, None),
        (submission(), Action.CHECK, CheckKind.BLANK),
        (submission(draftGrade=100), Action.CHECK, CheckKind.DRAFT_100),
        (submission(draftGrade=0), Action.CHECK, CheckKind.DRAFT_0),
        (submission(draftGrade=50), Action.CHECK, CheckKind.INVALID_DRAFT),
        (submission(assignedGrade=0), Action.CHECK, CheckKind.RESUBMISSION),
        (submission(history=RETURNED_THEN_TURNED_IN), Action.CHECK, CheckKind.RESUBMISSION),
    ],
)
def test_submission_action(sub, action, kind):
    result = submission_action(sub)
    assert result.action is action
    assert result.kind is kind
