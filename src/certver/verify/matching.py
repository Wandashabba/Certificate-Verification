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
        return Verdict.NO_EVIDENCE, "no name visible"
    seen_tokens = normalize(seen).split()
    given = _part_score(given_name, seen_tokens)
    family = _part_score(family_name, seen_tokens)
    detail = f"name seen {seen!r} (first {given:.0f}, surname {family:.0f})"
    if given >= th.name_yes and family >= th.name_yes:
        return Verdict.YES, detail
    if given < th.name_no and family < th.name_no:
        return Verdict.NO, detail
    return Verdict.UNCLEAR, detail


def course_verdict(
    expected_titles: list[str], seen_titles: list[str], th: Thresholds
) -> tuple[Verdict, str]:
    seen = [normalize(s) for s in seen_titles if normalize(s)]
    if not seen:
        return Verdict.NO_EVIDENCE, "no course title visible"
    expected = [normalize(e) for e in expected_titles if normalize(e)]
    best_score, best_seen = max((fuzz.token_set_ratio(e, s), s) for e in expected for s in seen)
    detail = f"course seen {best_seen!r} (score {best_score:.0f})"
    if best_score >= th.course_yes:
        return Verdict.YES, detail
    if best_score < th.course_no:
        return Verdict.NO, detail
    return Verdict.UNCLEAR, detail


def completion_verdict(extraction: Extraction) -> tuple[Verdict, str]:
    evidence = extraction.completion_evidence
    if evidence and not extraction.in_progress_evidence:
        return Verdict.YES, "completed: " + ", ".join(evidence)
    if extraction.in_progress_evidence and not evidence:
        return Verdict.NO, "shows the course in progress"
    if not evidence:
        return Verdict.NO_EVIDENCE, "no completion shown"
    return Verdict.UNCLEAR, "shows both completion and in-progress signs"
