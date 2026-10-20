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
    assert detail == "Check the course: “Positioning SAP Busines...” fits more than one assignment"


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


# Cases from the first full dry run (2026-10-15).
HCM = [
    "Course 1: SAP SuccessFactors Platform Introduction Academy (THR80)",
    "Course 1: SAP SuccessFactors Platform Introduction Academy",
    "Course 2: SAP SuccessFactors Platform: Reporting Academy (THR92)",
    "Course 3: SAP Certified – SAP SuccessFactors People Analytics: Reporting (E_HR)",
    "Course 5: SAP SuccessFactors Employee Central Position Management Academy (THR83)",
]


def _hcm(assignment, seen):
    return course_verdict([assignment], [seen], TH, [t for t in HCM if t != assignment])


def test_same_course_in_two_assignments_is_not_a_rival():
    verdict, _, _ = _hcm(HCM[0], "SAP SuccessFactors Platform Introduction Academy")
    assert verdict is Verdict.YES


def test_long_cut_off_title_matches_when_it_names_one_course():
    verdict, _, _ = _hcm(HCM[0], "SAP SuccessFactors Platform Introduction Academ...")
    assert verdict is Verdict.YES


def test_title_shortened_in_the_middle_matches_piece_by_piece():
    verdict, _, _ = _hcm(HCM[4], "SAP SuccessFactors Employee Central Pos... Management Academy")
    assert verdict is Verdict.YES


def test_shortened_title_hiding_the_distinguishing_words_stays_unclear():
    # "People Analytics" is hidden: too little of the name is visible to be sure.
    verdict, _, _ = _hcm(HCM[3], "SAP Certified - SAP SuccessFac... Reporting")
    assert verdict is Verdict.UNCLEAR


def test_slightly_closer_to_another_assignment_is_never_a_fail():
    titles = [
        "Course 1: Positioning SAP Business Suite",
        "Course 4: SAP Certified - Positioning SAP Business Suite",
    ]
    seen = "SAP Certified - Positioning SAP Business AI Solutions as Part of SAP Business Suite"
    verdict, _, _ = course_verdict([titles[0]], [seen], TH, [titles[1]])
    assert verdict is Verdict.UNCLEAR


def test_another_courses_exact_title_is_a_different_course():
    verdict, _, _ = _hcm(HCM[3], "SAP SuccessFactors Platform: Reporting Academy")
    assert verdict is Verdict.NO


def test_cut_off_that_fits_two_courses_stays_unclear():
    verdict, _, _ = _hcm(HCM[0], "SAP SuccessFactors Pla...")
    assert verdict is Verdict.UNCLEAR


@pytest.mark.parametrize(
    ("given", "family", "seen", "expected"),
    [
        ("Habiba", "Ismail", "Habiba", Verdict.NO_EVIDENCE),  # only one name: fail
        ("Bridgette", "Matshidiso", "Matshidiso", Verdict.NO_EVIDENCE),
        ("Nangamso", "X", "Nangamso Xengana", Verdict.YES),  # roster has an initial
        ("Timmy", "Omburo", "Timothy Allan Omburo", Verdict.UNCLEAR),  # nickname: a person decides
        ("Lindy", "Cele", "Lindelo Cele", Verdict.UNCLEAR),
        ("Nthabiseng", "Hope", "Nthabiseng Selolo", Verdict.UNCLEAR),
        ("Sizwe", "", "Sizwe", Verdict.YES),  # roster without a surname
    ],
)
def test_names_from_the_real_run(given, family, seen, expected):
    assert name_verdict(given, family, seen, TH)[0] is expected


def test_page_listing_many_shortened_courses_picks_the_right_one():
    # One screenshot submitted for several assignments (real case, 2026-10-15).
    page = [
        "Exploring End-to-End Business Processes in SAP Busines...",
        "Positioning SAP Busines...",
        "Discovering SAP Business AI",
        "SAP S/4HANA Cloud Pri...",
    ]
    assignments = [
        "Course 1: Exploring End-to-End Business Processes in SAP Business Suite",
        "Course 1: Positioning SAP Business Suite",
        "Course 2: Discovering SAP Business AI",
        "Course 3: Positioning SAP Business Data Cloud",
    ]

    def verdict(a):
        return course_verdict([a], page, TH, [t for t in assignments if t != a])

    assert verdict(assignments[0])[:3:2] == (Verdict.YES, page[0])
    assert verdict(assignments[2])[0] is Verdict.YES
    # "Positioning SAP Busines..." fits two assignments: a person decides.
    assert verdict(assignments[1])[0] is Verdict.UNCLEAR
    assert verdict(assignments[3])[0] is Verdict.UNCLEAR


def test_page_with_two_shortened_employee_central_courses_is_unclear_not_wrong():
    page = ["SAP SuccessFactors Pla...", "SAP SuccessFactors Em..."]
    verdict, _, matched = _hcm(
        "Course 3: SAP SuccessFactors Employee Central Core Academy (THR81)", page[1]
    )
    assert verdict is Verdict.UNCLEAR
    verdict, _, matched = course_verdict(
        ["Course 3: SAP SuccessFactors Employee Central Core Academy (THR81)"],
        page,
        TH,
        HCM + ["Course 3: SAP SuccessFactors Employee Central Core Academy (THR81)"],
    )
    assert matched == page[1] and verdict is Verdict.UNCLEAR


def test_certificate_is_never_matched_to_a_learning_course_instead_of_the_exam():
    # Real case (2026-10-20): the exam assignment and its certificate have different
    # wording (SAP renamed it); the closer "Academy" title is a course, not an exam.
    exam = "Course 3: SAP Certified – SAP SuccessFactors People Analytics: Reporting (Exam)"
    academy = "Course 2: SAP SuccessFactors Platform: Reporting Academy (THR92)"
    seen = "SAP Certified - SAP SuccessFactors Platform: Reporting"
    verdict, detail, _ = course_verdict([exam], [seen], TH, [academy])
    assert verdict is Verdict.UNCLEAR
    assert detail == f"Check the course: shows “{seen}”"


def test_a_different_certification_is_still_a_different_course():
    exam = "Course 3: SAP Certified – SAP SuccessFactors People Analytics: Reporting (Exam)"
    other_exam = (
        "Course 7: SAP Certified – SAP SuccessFactors Employee Central Core and Position Management"
    )
    seen = "SAP Certified - SAP SuccessFactors Employee Central Core and Position Management"
    assert course_verdict([exam], [seen], TH, [other_exam])[0] is Verdict.NO


def test_confirmed_rename_in_rules_passes():
    # rules.yaml course_aliases: C_THR92 under its new name (confirmed via Credly).
    exam = "Course 3: SAP Certified – SAP SuccessFactors People Analytics: Reporting (Exam)"
    aliases = rules().course_aliases[exam]
    academy = "Course 2: SAP SuccessFactors Platform: Reporting Academy (THR92)"
    seen = "SAP Certified - SAP SuccessFactors Platform: Reporting"
    assert course_verdict([exam, *aliases], [seen], TH, [academy])[0] is Verdict.YES


def test_a_course_merely_listed_on_my_certifications_is_not_proof():
    # Real case (2026-10-20): Aminah's My Certifications page listed the exam without a
    # passed status, and she had failed it. Listed is not completed.
    page = extraction(
        document_kind="my_certifications",
        courses=[{"title": "SAP Certified - SAP SuccessFactors Plat...", "status": "not_shown"}],
        completion_evidence=[],
    )
    verdict = completion_verdict(page, "SAP Certified - SAP SuccessFactors Plat...")[0]
    assert verdict is Verdict.NO_EVIDENCE


def test_an_earn_this_badge_page_is_not_proof():
    page = extraction(
        document_kind="badge",
        person_name_text=None,
        courses=[{"title": "SAP Certified - X", "status": "not_shown"}],
        completion_evidence=[],
    )
    assert completion_verdict(page, "SAP Certified - X")[0] is Verdict.NO_EVIDENCE


def test_in_progress_on_a_certifications_page_is_still_not_completed():
    page = extraction(
        document_kind="my_certifications",
        courses=[{"title": "X", "status": "in_progress"}],
        completion_evidence=[],
    )
    assert completion_verdict(page, "X")[0] is Verdict.NO
