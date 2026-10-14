from certver.models import Decision, Outcome
from certver.pipeline import build_notes, draft_note
from certver.selection.rules import CheckKind
from tests.factories import rules

RULES = rules()


def test_draft_note():
    assert draft_note(CheckKind.DRAFT_100, 100, Outcome.PASS, RULES) == "Draft 100: correct"
    assert draft_note(CheckKind.DRAFT_0, 0, Outcome.PASS, RULES) == (
        "Draft 0: INCORRECT, should be 100"
    )
    assert draft_note(CheckKind.DRAFT_100, 100, Outcome.NEEDS_REVIEW, RULES) == (
        "Draft 100: unconfirmed"
    )
    assert "invalid" in draft_note(CheckKind.INVALID_DRAFT, 50, Outcome.PASS, RULES)
    assert draft_note(CheckKind.BLANK, None, Outcome.PASS, RULES) is None


def test_notes_for_needs_review():
    d = Decision(outcome=Outcome.NEEDS_REVIEW, checks="? Name unclear", notes=("Name unclear",))
    notes = build_notes(d, CheckKind.BLANK, None, RULES)
    assert notes == "Grade: marker decides | Checks: ? Name unclear | Needs review: Name unclear"


def test_notes_for_fail_lead_with_grade_then_checks_then_comment():
    d = Decision(
        outcome=Outcome.FAIL,
        reason_code="name_not_visible",
        comment="Fix it.",
        checks="✗ Name not visible · ✓ Course matches · ✓ Completion shown",
    )
    notes = build_notes(d, CheckKind.DRAFT_100, 100, RULES)
    assert notes == (
        "Grade 0 | Checks: ✗ Name not visible · ✓ Course matches · ✓ Completion shown"
        " | Suggested comment: Fix it. | Draft 100: INCORRECT, should be 0"
    )


def test_notes_for_pass():
    d = Decision(outcome=Outcome.PASS, checks="✓ Name matches")
    assert build_notes(d, CheckKind.BLANK, None, RULES) == "Grade 100 | Checks: ✓ Name matches"
