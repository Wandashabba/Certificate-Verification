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


def _token_score(expected: str, seen: str) -> float:
    # A roster initial ("Nangamso X") matches the full word it stands for.
    if len(expected) == 1:
        return 100.0 if seen.startswith(expected) else 0.0
    return fuzz.ratio(expected, seen)


def _part_score(expected_part: str, seen_tokens: list[str]) -> float:
    """Average best-match score of each token in a name part (e.g. 'van der merwe')."""
    tokens = normalize(expected_part).split()
    if not tokens:
        return 0.0
    return sum(max(_token_score(t, s) for s in seen_tokens) for t in tokens) / len(tokens)


def name_verdict(
    given_name: str, family_name: str, seen: str | None, th: Thresholds
) -> tuple[Verdict, str]:
    if not seen or not normalize(seen):
        return Verdict.NO_EVIDENCE, "Name not visible"
    seen_tokens = normalize(seen).split()
    # A roster with no surname (or no first name) has nothing to check for that part.
    given = _part_score(given_name, seen_tokens) if normalize(given_name) else 100.0
    family = _part_score(family_name, seen_tokens) if normalize(family_name) else 100.0
    if given >= th.name_yes and family >= th.name_yes:
        return Verdict.YES, "Name matches"
    if given < th.name_no and family < th.name_no:
        return Verdict.NO, f"Different name: “{seen.strip()}”"
    if _incomplete(given_name, family_name, seen) or (
        # Only one of the two names is shown ("Habiba", "Matshidiso").
        len(seen_tokens) == 1 and max(given, family) >= th.name_yes
    ):
        # The marking guide: "only an initial or the name is cut off → Fail. Never guess."
        return Verdict.NO_EVIDENCE, f"Only part of the name shown: “{seen.strip()}”"
    return Verdict.UNCLEAR, f"Check the name: shows “{seen.strip()}”"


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


PARENTHETICAL = re.compile(r"\([^)]*\)?\s*$")  # "(THR80)", or "(E" when cut off
ELLIPSIS = re.compile(r"\.\.\.|…")
CLEARLY_CLOSER = 10  # closeness points that decide between two assignments that both fit
MIN_VISIBLE_SHARE = 0.7  # a shortened title must show this much of the course name


def _core(title: str) -> str:
    """'Course 2: Discovering SAP Business AI (THR80)' -> 'discovering sap business ai'."""
    return normalize(PARENTHETICAL.sub("", COURSE_NUMBER.sub("", title)))


def _fragments(seen: str) -> list[str]:
    """The visible pieces of a title shortened with '...' (at the end or in the middle)."""
    return [f for f in (normalize(p) for p in ELLIPSIS.split(seen)) if f]


def title_score(expected: str, seen: str, th: Thresholds, require_share: bool = True) -> float:
    """0-100 match of a title seen in the file against an assignment title.

    SAP pages shorten long titles with "..." at the end ("Discovering SAP Busine...") or
    in the middle ("SAP Certified - Implemen... End Business Processes f..."). Those match
    when every visible piece appears in the assignment title, in order. Too little visible
    text stays in the unclear band.
    """
    core = _core(expected)
    if ELLIPSIS.search(seen):
        pieces = _fragments(seen)
        visible = sum(len(p.replace(" ", "")) for p in pieces)
        at = 0
        for piece in pieces:
            found = core.find(piece, at)
            if found < 0:
                # Not every visible piece is in this course's name: a weak fit at most.
                score = min(max((fuzz.partial_ratio(p, core) for p in pieces), default=0), 60.0)
                break
            at = found + len(piece)
        else:
            score = 100.0 if pieces else 0.0
        # The hidden part may be what tells two courses apart, so too little visible text
        # is never a match.
        too_little = require_share and visible < MIN_VISIBLE_SHARE * len(core.replace(" ", ""))
        if visible < MIN_CUT_OFF_CHARS or too_little:
            score = min(score, (th.course_yes + th.course_no) / 2)
        return score
    score = fuzz.token_set_ratio(core, _core(seen))
    if _swapped_words(core, _core(seen)):
        # Each title has words the other lacks ("People Analytics: Reporting" vs
        # "Platform: Reporting"): possibly a rename, possibly another course. Never an
        # automatic match; a confirmed rename goes in rules.yaml course_aliases.
        score = min(score, (th.course_yes + th.course_no) / 2)
    return score


GENERIC_WORDS = {"sap", "certified", "academy", "exam", "course", "for", "in", "the", "and", "of"}


def _swapped_words(a: str, b: str) -> bool:
    """True when both titles have distinctive words the other doesn't."""
    words_a, words_b = set(a.split()) - GENERIC_WORDS, set(b.split()) - GENERIC_WORDS
    return bool(words_a - words_b) and bool(words_b - words_a)


def _is_certification(title: str) -> bool:
    return "sap certified" in normalize(title)


def closeness(expected: str, seen: str) -> float:
    """How alike two titles are as a whole (breaks ties between assignments that both fit)."""
    if ELLIPSIS.search(seen):
        return 0.0  # a shortened title can't be closer to one course than another
    return fuzz.ratio(_core(expected), _core(seen))


def course_verdict(
    expected_titles: list[str],
    seen_titles: list[str],
    th: Thresholds,
    other_titles: list[str] = (),
) -> tuple[Verdict, str, str | None]:
    """Returns (verdict, detail, the seen title that matched best).

    `other_titles` are the classroom's other assignments. One for the same course (same
    title apart from "Course N:" and codes like "(THR80)") is not a rival. When another
    course fits as well, the clearly closer title wins; otherwise it's unclear
    ("SAP SuccessFactors Pla..." could be two courses), never a match.
    """
    seen = [s.strip() for s in seen_titles if normalize(s)]
    if not seen:
        return Verdict.NO_EVIDENCE, "Course name not visible", None
    expected = [e for e in expected_titles if normalize(e)]
    # Pick the title on the page that fits this assignment best, judged on the visible text
    # alone (a page can list many courses, often shortened). The share rule then decides
    # whether that fit is confident enough. Rivals are compared on the same visible-text
    # fit on both sides, so a longer course name never looks like a better or worse fit.
    best_fit, best_score, best_close, best_seen = max(
        (
            title_score(e, s, th, require_share=False),
            title_score(e, s, th),
            closeness(e, s),
            s,
        )
        for e in expected
        for s in seen
    )
    same_course = {_core(e) for e in expected}
    rivals = [o for o in other_titles if _core(o) not in same_course]
    if _is_certification(best_seen) and any(_is_certification(e) for e in expected):
        # An SAP certificate can only be for a certification assignment, so a learning
        # course ("...Reporting Academy") is never the real match for it (owner's run,
        # 2026-10-20: a renamed exam certificate was wrongly failed as another course).
        rivals = [o for o in rivals if _is_certification(o)]
    rival_fit, rival_close = max(
        (
            (title_score(o, best_seen, th, require_share=False), closeness(o, best_seen))
            for o in rivals
        ),
        default=(0.0, 0.0),
    )

    different = f"Different course: “{best_seen}”"
    if rival_fit >= th.course_yes and rival_fit > best_fit:
        return Verdict.NO, different, best_seen  # it's another assignment's course
    if rival_fit >= th.course_yes and rival_fit >= best_fit - 0.5:
        if best_score >= th.course_yes and best_close - rival_close >= CLEARLY_CLOSER:
            return Verdict.YES, "Course matches", best_seen
        # Another course fits about as well: never a match, and not clearly a mismatch.
        return (
            Verdict.UNCLEAR,
            f"Check the course: “{best_seen}” fits more than one assignment",
            best_seen,
        )
    if best_score >= th.course_yes:
        return Verdict.YES, "Course matches", best_seen
    if best_fit < th.course_no:
        return Verdict.NO, different, best_seen
    return Verdict.UNCLEAR, f"Check the course: shows “{best_seen}”", best_seen


EARNED_PROOF = {"my_certifications", "certificate_pdf", "badge"}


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
    if entry and extraction.document_kind in EARNED_PROOF:
        # The marking guide accepts a "My Certifications" screenshot or an SAP certificate
        # or badge: a certification only appears there once it's earned.
        return Verdict.YES, "Completion shown"

    evidence = extraction.completion_evidence
    statuses = {c.status for c in extraction.courses}
    if evidence and "in_progress" not in statuses:
        return Verdict.YES, "Completion shown"
    if not evidence and statuses == {"in_progress"}:
        return Verdict.NO, "Course not finished yet"
    if not evidence:
        return Verdict.NO_EVIDENCE, "Completion not shown"
    return Verdict.UNCLEAR, "Check completion: the page shows finished and unfinished courses"
