from certver.models import Outcome, Verdict
from certver.verify.decide import assess, decide
from tests.factories import assessment, extraction, learner, rules

RULES = rules()
TITLE = "SAP Analytics Cloud Basics"


def test_no_attachment_is_not_graded():
    # Owner, 2026-10-20: nothing to check means nothing to grade (not a Fail).
    d = decide([], TITLE, RULES)
    assert d.outcome is Outcome.NOT_GRADED
    assert d.reason_code is None and d.comment is None


def test_all_yes_passes():
    assert decide([assessment()], TITLE, RULES).outcome is Outcome.PASS


def test_any_unclear_needs_review_never_pass():
    d = decide([assessment(name=Verdict.UNCLEAR)], TITLE, RULES)
    assert d.outcome is Outcome.NEEDS_REVIEW


def test_looks_edited_needs_review():
    d = decide([assessment(looks_edited=True)], TITLE, RULES)
    assert d.outcome is Outcome.NEEDS_REVIEW
    assert "looks edited" in d.notes[0]


def test_problem_needs_review():
    d = decide([assessment(problem="Attachment not accessible")], TITLE, RULES)
    assert d.outcome is Outcome.NEEDS_REVIEW


def test_clear_mismatch_fails():
    d = decide([assessment(name=Verdict.NO)], TITLE, RULES)
    assert (d.outcome, d.reason_code) == (Outcome.FAIL, "name_mismatch")
    d = decide([assessment(course=Verdict.NO)], TITLE, RULES)
    assert (d.outcome, d.reason_code) == (Outcome.FAIL, "course_mismatch")
    assert TITLE in d.comment


def test_name_not_visible_fails_and_mentions_profile_menu():
    d = decide([assessment(name=Verdict.NO_EVIDENCE)], TITLE, RULES)
    assert d.reason_code == "name_not_visible"
    assert "profile menu" in d.comment


def test_cropped_screenshot_gets_the_pc_comment():
    d = decide([assessment(name=Verdict.NO_EVIDENCE, image_quality="cropped")], TITLE, RULES)
    assert d.reason_code == "image_quality"
    assert "PC" in d.comment


def test_in_progress_fails():
    d = decide([assessment(completion=Verdict.NO)], TITLE, RULES)
    assert d.reason_code == "not_completed"


def test_one_good_attachment_is_enough():
    d = decide([assessment(name=Verdict.NO_EVIDENCE), assessment()], TITLE, RULES)
    assert d.outcome is Outcome.PASS


def test_evidence_split_across_screenshots_needs_review():
    name_only = assessment(course=Verdict.NO_EVIDENCE, completion=Verdict.NO_EVIDENCE)
    rest_only = assessment(name=Verdict.NO_EVIDENCE)
    d = decide([name_only, rest_only], TITLE, RULES)
    assert d.outcome is Outcome.NEEDS_REVIEW
    assert d.notes == ("No single screenshot shows the name, course and completion together",)


def test_single_edited_screenshot_is_not_called_split():
    d = decide([assessment(looks_edited=True)], TITLE, RULES)
    assert "split" not in d.notes[0]


def test_best_attachment_decides_otherwise():
    blank = assessment(
        name=Verdict.NO_EVIDENCE, course=Verdict.NO_EVIDENCE, completion=Verdict.NO_EVIDENCE
    )
    close = assessment(name=Verdict.UNCLEAR)
    assert decide([blank, close], TITLE, RULES).outcome is Outcome.NEEDS_REVIEW


def test_assess_end_to_end_from_extraction():
    a = assess("shot.png", extraction(), learner(), [TITLE], RULES)
    assert (a.name, a.course, a.completion) == (Verdict.YES, Verdict.YES, Verdict.YES)
    a = assess("x.png", extraction(document_kind="unreadable"), learner(), [TITLE], RULES)
    assert a.problem == "file unreadable"


def test_every_failed_check_is_listed_and_commented():
    a = assessment(
        name=Verdict.NO_EVIDENCE,
        course=Verdict.NO,
        completion=Verdict.NO_EVIDENCE,
        name_detail="Name not visible",
        course_detail="Course is different: “ABAP”",
        completion_detail="Completion not shown",
    )
    d = decide([a], TITLE, RULES)
    assert d.outcome is Outcome.FAIL
    assert d.reason_code == "course_mismatch"  # a clear mismatch outranks missing evidence
    assert d.checks == (
        "✗ Name not visible · ✗ Course is different: “ABAP” · ✗ Completion not shown"
    )
    assert "different course" in d.comment
    assert "name isn't visible" in d.comment
    assert "doesn't show as completed" in d.comment


def test_pass_lists_all_checks_as_passed():
    a = assess("shot.png", extraction(), learner(), [TITLE], RULES)
    d = decide([a], TITLE, RULES)
    assert d.checks == "✓ Name matches · ✓ Course matches · ✓ Completion shown"


def test_unclear_check_is_marked_with_a_question_mark():
    a = assess("x.png", extraction(person_name_text="Thandiwe Nkosi"), learner(), [TITLE], RULES)
    d = decide([a], TITLE, RULES)
    assert d.outcome is Outcome.NEEDS_REVIEW
    assert d.notes == ("Check the name: shows “Thandiwe Nkosi”",)


def test_no_attachment_says_nothing_was_checked():
    assert decide([], TITLE, RULES).notes == ("No attachment: not graded",)


def test_initials_only_is_a_fail_not_a_guess():
    a = assess("x.png", extraction(person_name_text="T. Nkosi"), learner(), [TITLE], RULES)
    d = decide([a], TITLE, RULES)
    assert (d.outcome, d.reason_code) == (Outcome.FAIL, "name_not_visible")
    assert d.notes == ("Only part of the name shown: “T. Nkosi”",)


def test_cropped_or_blurry_fails_unless_everything_is_still_readable():
    unclear = assess(
        "x.png",
        extraction(person_name_text="Thandiwe Nkosi", image_quality="blurry"),
        learner(),
        [TITLE],
        RULES,
    )
    d = decide([unclear], TITLE, RULES)
    assert (d.outcome, d.reason_code) == (Outcome.FAIL, "image_quality")

    readable = assess("x.png", extraction(image_quality="cropped"), learner(), [TITLE], RULES)
    assert decide([readable], TITLE, RULES).outcome is Outcome.PASS
