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
        ("T. Nkosi", Verdict.UNCLEAR),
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
    verdict, _ = course_verdict(["SAP Analytics Cloud Basics"], seen, TH)
    assert verdict is expected


def test_course_alias_matches():
    verdict, _ = course_verdict(
        ["SAP Analytics Cloud Basics", "Exploring SAP Analytics Cloud"],
        ["Exploring SAP Analytics Cloud"],
        TH,
    )
    assert verdict is Verdict.YES


@pytest.mark.parametrize(
    ("evidence", "in_progress", "expected"),
    [
        (["completed_tab"], False, Verdict.YES),
        (["certificate", "badge"], False, Verdict.YES),
        ([], True, Verdict.NO),
        ([], False, Verdict.NO_EVIDENCE),
        (["completed_tab"], True, Verdict.UNCLEAR),
    ],
)
def test_completion_verdict(evidence, in_progress, expected):
    ex = extraction(completion_evidence=evidence, in_progress_evidence=in_progress)
    assert completion_verdict(ex)[0] is expected
