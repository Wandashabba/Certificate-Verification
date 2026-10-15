import pytest

from certver.models import Verdict
from certver.verify.matching import (
    completion_verdict,
    course_verdict,
    name_verdict,
    normalize,
)
from tests.factories import extraction, rules

TH = rules().thresholds


def test_normalize():
    assert normalize("  Zoë  O'Brien-Smith ") == "zoe o brien smith"


@pytest.mark.parametrize(
    ("seen", "expected"),
    [
        ("Thandi Nkosi", Verdict.YES),
        ("thandi nkosi", Verdict.YES),
        ("NKOSI, THANDI", Verdict.YES),
        ("Thandi Precious Nkosi", Verdict.YES),
        ("Thandiwe Nkosi", Verdict.UNCLEAR),  # close but not the same: a human decides
        ("T. Nkosi", Verdict.NO_EVIDENCE),  # only an initial: the guide says fail
        ("Thandi Nko...", Verdict.NO_EVIDENCE),  # cut off
        ("Sipho Mokoena", Verdict.NO),
        (None, Verdict.NO_EVIDENCE),
        ("", Verdict.NO_EVIDENCE),
    ],
)
def test_name_verdict(seen, expected):
    verdict, _ = name_verdict("Thandi", "Nkosi", seen, TH)
    assert verdict is expected


def test_multi_word_surname():
    verdict, _ = name_verdict("Anika", "van der Merwe", "Anika Van Der Merwe", TH)
    assert verdict is Verdict.YES


@pytest.mark.parametrize(
    ("seen", "expected"),
    [
        (["SAP Analytics Cloud Basics"], Verdict.YES),
        (["sap analytics cloud basics"], Verdict.YES),
        (["Learning Journey", "SAP Analytics Cloud Basics"], Verdict.YES),
        (["Discovering SAP Analytics Cloud"], Verdict.UNCLEAR),
        (["ABAP Programming for Beginners"], Verdict.NO),
        ([], Verdict.NO_EVIDENCE),
    ],
)
def test_course_verdict(seen, expected):
    verdict, _, _ = course_verdict(["SAP Analytics Cloud Basics"], seen, TH)
    assert verdict is expected


def test_course_alias_matches():
    verdict, _, _ = course_verdict(
        ["SAP Analytics Cloud Basics", "Exploring SAP Analytics Cloud"],
        ["Exploring SAP Analytics Cloud"],
        TH,
    )
    assert verdict is Verdict.YES


# Real titles from "Cohort 2: SAP Support Generalist".
ASSIGNMENTS = [
    "Course 1: Positioning SAP Business Suite",
    "Course 2: Discovering SAP Business AI",
    "Course 3: Positioning SAP Business Data Cloud",
    "Course 3: Implementation Consultant - End-to-End Business Processes for SAP Business Suite",
]


def _verdict(assignment, seen):
    others = [t for t in ASSIGNMENTS if t != assignment]
    return course_verdict([assignment], seen, TH, others)


def test_cut_off_title_matches_by_its_start():
    verdict, _, matched = _verdict(ASSIGNMENTS[1], ["Discovering SAP Busine..."])
    assert verdict is Verdict.YES and matched == "Discovering SAP Busine..."


def test_cut_off_title_that_fits_two_assignments_is_never_a_match():
    # "Positioning SAP Busines..." could be Business Suite or Business Data Cloud.
    verdict, detail, _ = _verdict(ASSIGNMENTS[0], ["Positioning SAP Busines..."])
    assert verdict is Verdict.UNCLEAR
    assert "also fits another assignment" in detail


def test_very_short_cut_off_title_is_unclear():
    verdict, _, _ = _verdict(ASSIGNMENTS[1], ["Discoverin..."])
    assert verdict is Verdict.UNCLEAR


def test_full_title_of_another_assignment_is_a_different_course():
    verdict, _, _ = _verdict(ASSIGNMENTS[0], ["Positioning SAP Business Data Cloud"])
    assert verdict is Verdict.NO


def test_certificate_wording_still_matches():
    verdict, _, _ = _verdict(
        ASSIGNMENTS[3],
        [
            "SAP Certified - Implementation Consultant - End-to-End Business Processes "
            "for SAP Business Suite"
        ],
    )
    assert verdict is Verdict.YES


def _page(*courses, evidence=()):
    return extraction(
        courses=[{"title": t, "status": s} for t, s in courses],
        completion_evidence=list(evidence),
    )


def test_completion_uses_the_matched_courses_own_status():
    # One course completed, another in progress on the same screenshot.
    page = _page(("SAP Analytics Cloud Basics", "completed"), ("ABAP Basics", "in_progress"))
    assert completion_verdict(page, "SAP Analytics Cloud Basics")[0] is Verdict.YES
    assert completion_verdict(page, "ABAP Basics")[0] is Verdict.NO


@pytest.mark.parametrize(
    ("courses", "evidence", "expected"),
    [
        ((("X", "not_shown"),), ["completed_tab"], Verdict.YES),
        ((("X", "not_shown"),), ["certificate", "badge"], Verdict.YES),
        ((("X", "in_progress"),), [], Verdict.NO),
        ((("X", "not_shown"),), [], Verdict.NO_EVIDENCE),
        ((("X", "not_shown"), ("Y", "in_progress")), ["completed_tab"], Verdict.UNCLEAR),
    ],
)
def test_completion_falls_back_to_page_signals(courses, evidence, expected):
    assert completion_verdict(_page(*courses, evidence=evidence), "X")[0] is expected
