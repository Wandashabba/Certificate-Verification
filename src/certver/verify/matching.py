"""Deterministic name, course and completion checks on top of the model's observations."""

import re
import unicodedata

from rapidfuzz import fuzz

from certver.models import Extraction, Verdict
from certver.rules import Thresholds

COURSE_NUMBER = re.compile(r"^\s*course\s*\d+\s*[:.\-–]\s*", re.IGNORECASE)
CUT_OFF = re.compile(r"\s*(\.\.\.|…)\s*$")
MIN_CUT_OFF_CHARS = 12  # a cut-off title shorter than this can't identify a course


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
    if _incomplete(given_name, family_name, seen):
        # The marking guide: "only an initial or the name is cut off → Fail. Never guess."
        return Verdict.NO_EVIDENCE, f"Name incomplete: “{seen.strip()}”"
    return Verdict.UNCLEAR, f"Name unclear: “{seen.strip()}”"


def _incomplete(given_name: str, family_name: str, seen: str) -> bool:
    """Only an initial ("T. Nkosi") or a visibly cut-off name ("Thandi Nko...")."""
    if CUT_OFF.search(seen):
        return True
    tokens = normalize(seen).split()
    for part in (given_name, family_name):
        for word in normalize(part).split():
            if word not in tokens and any(
                len(t) <= 2 and len(t) < len(word) and word.startswith(t) for t in tokens
            ):
                return True
    return False


def _core(title: str) -> str:
    """'Course 2: Discovering SAP Business AI' -> 'discovering sap business ai'."""
    return normalize(COURSE_NUMBER.sub("", title))


def title_score(expected: str, seen: str, th: Thresholds) -> float:
    """0-100 match of a title seen in the file against an assignment title.

    SAP Learning cuts long titles off ("Discovering SAP Busine..."): those are compared
    by where they start, and too short a stem is capped in the unclear band.
    """
    if CUT_OFF.search(seen):
        stem = normalize(CUT_OFF.sub("", seen))
        score = fuzz.partial_ratio(stem, _core(expected)) if stem else 0.0
        if len(stem) < MIN_CUT_OFF_CHARS:
            score = min(score, (th.course_yes + th.course_no) / 2)
        return score
    return fuzz.token_set_ratio(_core(expected), normalize(seen))


def course_verdict(
    expected_titles: list[str],
    seen_titles: list[str],
    th: Thresholds,
    other_titles: list[str] = (),
) -> tuple[Verdict, str, str | None]:
    """Returns (verdict, detail, the seen title that matched best).

    `other_titles` are the classroom's other assignments. A title that fits one of them
    at least as well is ambiguous ("Positioning SAP Busines..." could be two courses),
    so it can never count as a match.
    """
    seen = [s.strip() for s in seen_titles if normalize(s)]
    if not seen:
        return Verdict.NO_EVIDENCE, "Course not visible", None
    expected = [e for e in expected_titles if normalize(e)]
    best_score, best_seen = max((title_score(e, s, th), s) for e in expected for s in seen)
    rival = max((title_score(o, best_seen, th) for o in other_titles), default=0.0)

    if rival >= th.course_yes and rival > best_score:
        # Another assignment in this classroom fits better: it's that course, not this one.
        return Verdict.NO, f"Course is different: “{best_seen}”", best_seen
    if best_score >= th.course_yes:
        if rival >= best_score:
            return (
                Verdict.UNCLEAR,
                f"Course unclear: “{best_seen}” also fits another assignment",
                best_seen,
            )
        return Verdict.YES, "Course matches", best_seen
    if best_score < th.course_no or (rival >= th.course_yes and rival > best_score):
        return Verdict.NO, f"Course is different: “{best_seen}”", best_seen
    return Verdict.UNCLEAR, f"Course unclear: “{best_seen}”", best_seen


def completion_verdict(extraction: Extraction, course_title: str | None) -> tuple[Verdict, str]:
    """Completion of the matched course; page-level signals only when that course has none."""
    entry = next(
        (c for c in extraction.courses if course_title and c.title.strip() == course_title),
        None,
    )
    if entry and entry.status == "completed":
        return Verdict.YES, "Completion shown"
    if entry and entry.status == "in_progress":
        return Verdict.NO, "Course not finished yet"

    evidence = extraction.completion_evidence
    statuses = {c.status for c in extraction.courses}
    if evidence and "in_progress" not in statuses:
        return Verdict.YES, "Completion shown"
    if not evidence and statuses == {"in_progress"}:
        return Verdict.NO, "Course not finished yet"
    if not evidence:
        return Verdict.NO_EVIDENCE, "Completion not shown"
    return Verdict.UNCLEAR, "Completion unclear: shows both completed and in progress"
