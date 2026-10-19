from certver.models import Decision, Outcome
from certver.pipeline import build_notes, draft_note
from certver.selection.rules import CheckKind
from tests.factories import rules

RULES = rules()


def test_draft_note_only_flags_what_matters():
    assert draft_note(CheckKind.DRAFT_100, 100, Outcome.PASS, RULES) is None  # draft is right
    assert draft_note(CheckKind.DRAFT_0, 0, Outcome.PASS, RULES) == (
        "Draft grade 0 is wrong, should be 100"
    )
    assert draft_note(CheckKind.DRAFT_100, 100, Outcome.NEEDS_REVIEW, RULES) == (
        "Draft grade is 100"
    )
    assert draft_note(CheckKind.INVALID_DRAFT, 50, Outcome.PASS, RULES) == (
        "Draft grade 50 isn't 0 or 100"
    )
    assert draft_note(CheckKind.BLANK, None, Outcome.PASS, RULES) is None


def test_pass_leaves_notes_empty():
    d = Decision(outcome=Outcome.PASS, checks="✓ Name matches")
    assert build_notes(d, CheckKind.BLANK, None, RULES) == ""


def test_fail_notes_say_only_what_is_wrong():
    d = Decision(
        outcome=Outcome.FAIL,
        reason_code="name_not_visible",
        comment="Your name isn't visible. Please resubmit.",
        checks="✗ Name not visible · ✓ Course matches · ✓ Completion shown",
        notes=("Name not visible",),
    )
    assert build_notes(d, CheckKind.DRAFT_100, 100, RULES) == (
        "Name not visible. Draft grade 100 is wrong, should be 0."
    )


def test_review_notes_say_what_to_check():
    d = Decision(outcome=Outcome.NEEDS_REVIEW, notes=("Check the name: shows “T. Nkosi”",))
    assert build_notes(d, CheckKind.RESUBMISSION, None, RULES) == (
        "Check the name: shows “T. Nkosi”. Resubmission."
    )


def test_no_symbols_scores_or_boilerplate():
    d = Decision(
        outcome=Outcome.FAIL,
        reason_code="course_mismatch",
        comment="This screenshot is for a different course.",
        checks="✓ Name matches · ✗ Different course: “X” · ✓ Completion shown",
        notes=("Different course: “X”",),
    )
    notes = build_notes(d, CheckKind.BLANK, None, RULES)
    for slop in ("✓", "✗", "Checks:", "Grade ", "Suggested comment", "Turned in", "|"):
        assert slop not in notes
