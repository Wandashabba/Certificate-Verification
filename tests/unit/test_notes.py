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
    d = Decision(outcome=Outcome.NEEDS_REVIEW, notes=("name unclear",))
    notes = build_notes(d, CheckKind.BLANK, None, RULES)
    assert notes.startswith("Needs review: name unclear")
    assert "certver" in notes
