"""Deterministic name, course and completion checks on top of the model's observations."""

import re
import unicodedata

from rapidfuzz import fuzz

from certver.models import Extraction, Verdict
from certver.rules import Thresholds


def normalize(text: str) -> str:
    """Casefold, strip accents and punctuation, collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", text)
    no_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", no_accents.casefold()).strip()


def _part_score(expected_part: str, seen_tokens: list[str]) -> float:
    """Average best-match score of each token in a name part (e.g. 'van der merwe')."""
    tokens = normalize(expected_part).split()
    if not tokens:
        return 0.0
    return sum(max(fuzz.ratio(t, s) for s in seen_tokens) for t in tokens) / len(tokens)


def name_verdict(
    given_name: str, family_name: str, seen: str | None, th: Thresholds
) -> tuple[Verdict, str]:
    if not seen or not normalize(seen):
        return Verdict.NO_EVIDENCE, "Name not visible"
    seen_tokens = normalize(seen).split()
    given = _part_score(given_name, seen_tokens)
    family = _part_score(family_name, seen_tokens)
    if given >= th.name_yes and family >= th.name_yes:
        return Verdict.YES, "Name matches"
    if given < th.name_no and family < th.name_no:
        return Verdict.NO, f"Name is different: “{seen.strip()}”"
    return Verdict.UNCLEAR, f"Name unclear: “{seen.strip()}”"


def course_verdict(
    expected_titles: list[str], seen_titles: list[str], th: Thresholds
) -> tuple[Verdict, str]:
    seen = [s.strip() for s in seen_titles if normalize(s)]
    if not seen:
        return Verdict.NO_EVIDENCE, "Course not visible"
    expected = [normalize(e) for e in expected_titles if normalize(e)]
    best_score, best_seen = max(
        (fuzz.token_set_ratio(e, normalize(s)), s) for e in expected for s in seen
    )
    if best_score >= th.course_yes:
        return Verdict.YES, "Course matches"
    if best_score < th.course_no:
        return Verdict.NO, f"Course is different: “{best_seen}”"
    return Verdict.UNCLEAR, f"Course unclear: “{best_seen}”"


def completion_verdict(extraction: Extraction) -> tuple[Verdict, str]:
    evidence = extraction.completion_evidence
    if evidence and not extraction.in_progress_evidence:
        return Verdict.YES, "Completion shown"
    if extraction.in_progress_evidence and not evidence:
        return Verdict.NO, "Course not finished yet"
    if not evidence:
        return Verdict.NO_EVIDENCE, "Completion not shown"
    return Verdict.UNCLEAR, "Completion unclear: shows both completed and in progress"
