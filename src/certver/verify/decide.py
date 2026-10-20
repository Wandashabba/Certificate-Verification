"""Combine per-attachment verdicts into Pass / Fail / Needs review (ARCHITECTURE.md §4.4)."""

from certver.models import Assessment, Decision, Extraction, Learner, Outcome, Verdict
from certver.rules import Rules
from certver.verify.matching import completion_verdict, course_verdict, name_verdict

LENIENCY = {Outcome.PASS: 2, Outcome.NEEDS_REVIEW: 1, Outcome.FAIL: 0}
POOR_QUALITY = {"cropped", "blurry", "phone_photo_of_screen"}
CHECK_LABELS = (("name", "Name"), ("course", "Course"), ("completion", "Completion"))
MARK = {Verdict.YES: "✓", Verdict.NO: "✗", Verdict.NO_EVIDENCE: "✗", Verdict.UNCLEAR: "?"}


def assess(
    title: str,
    extraction: Extraction,
    learner: Learner,
    expected_titles: list[str],
    rules: Rules,
    other_titles: list[str] = (),
) -> Assessment:
    th = rules.thresholds
    name, name_detail = name_verdict(
        learner.given_name, learner.family_name, extraction.person_name_text, th
    )
    course, course_detail, matched = course_verdict(
        expected_titles, [c.title for c in extraction.courses], th, other_titles
    )
    completion, completion_detail = completion_verdict(
        extraction, matched if course is Verdict.YES else None
    )
    problem = "file unreadable" if extraction.document_kind == "unreadable" else None
    return Assessment(
        attachment_title=title,
        name=name,
        course=course,
        completion=completion,
        image_quality=extraction.image_quality,
        looks_edited=extraction.looks_edited,
        problem=problem,
        name_detail=name_detail,
        course_detail=course_detail,
        completion_detail=completion_detail,
    )


def checks_line(a: Assessment) -> str:
    """Every check's result for one attachment, e.g. "✗ Name not visible · ✓ Course matches"."""
    return " · ".join(
        f"{MARK[getattr(a, field)]} {getattr(a, field + '_detail')}" for field, _ in CHECK_LABELS
    )


def decide(assessments: list[Assessment], assignment_title: str, rules: Rules) -> Decision:
    if not assessments:
        # Nothing to check, so nothing to grade (owner, 2026-10-20; this replaces the
        # marking guide's "grade 0 + comment"). A later turn-in with a file is checked.
        return Decision(
            outcome=Outcome.NOT_GRADED,
            checks="No attachment",
            notes=("No attachment: not graded",),
        )

    decisions = [_decide_one(a, assignment_title, rules) for a in assessments]
    for decision in decisions:
        if decision.outcome is Outcome.PASS:
            return decision

    assessable = [a for a in assessments if a.problem is None]
    split_evidence = (
        len(assessable) > 1
        and not any(_yes_count(a) == 3 for a in assessable)
        and all(
            any(getattr(a, check) is Verdict.YES for a in assessable)
            for check in ("name", "course", "completion")
        )
    )
    if split_evidence:
        return Decision(
            outcome=Outcome.NEEDS_REVIEW,
            checks=" | ".join(f"[{a.attachment_title}] {checks_line(a)}" for a in assessable),
            notes=("No single screenshot shows the name, course and completion together",),
        )

    _, best = max(
        zip(assessments, decisions, strict=True),
        key=lambda pair: (_yes_count(pair[0]), LENIENCY[pair[1].outcome]),
    )
    return best


def _decide_one(a: Assessment, assignment_title: str, rules: Rules) -> Decision:
    where = f"[{a.attachment_title}] " if a.attachment_title else ""
    if a.problem:
        return Decision(
            outcome=Outcome.NEEDS_REVIEW,
            checks=f"{where}Not checked: {a.problem}",
            notes=(f"Couldn't check the attachment: {a.problem}",),
        )
    line = checks_line(a)
    findings = tuple(
        getattr(a, field + "_detail")
        for field, _ in CHECK_LABELS
        if getattr(a, field) is not Verdict.YES
    )
    verdicts = {"name": a.name, "course": a.course, "completion": a.completion}
    poorly_readable = a.image_quality in POOR_QUALITY and any(
        v is not Verdict.YES for v in verdicts.values()
    )
    if poorly_readable and not a.looks_edited:
        # The marking guide: "blurry, cropped or too small to read → Fail".
        codes = ["image_quality", *(c for c in _failed_codes(a) if c != "image_quality")]
        return _fail(
            codes, assignment_title, rules, line, ("Screenshot is cropped or unclear", *findings)
        )
    if Verdict.UNCLEAR in verdicts.values() or a.looks_edited:
        edited = ("Check the image: it looks edited",) if a.looks_edited else ()
        return Decision(outcome=Outcome.NEEDS_REVIEW, checks=line, notes=(*findings, *edited))

    failed = _failed_codes(a)
    if failed:
        return _fail(failed, assignment_title, rules, line, findings)
    return Decision(outcome=Outcome.PASS, checks=line)


def _failed_codes(a: Assessment) -> list[str]:
    """Reason codes for every failed check; the clearest problem first (it fills Reason)."""
    mismatches, missing = [], []
    if a.name is Verdict.NO:
        mismatches.append("name_mismatch")
    if a.course is Verdict.NO:
        mismatches.append("course_mismatch")
    if a.completion is Verdict.NO:
        mismatches.append("not_completed")
    if a.name is Verdict.NO_EVIDENCE:
        missing.append("image_quality" if a.image_quality in POOR_QUALITY else "name_not_visible")
    if a.course is Verdict.NO_EVIDENCE:
        missing.append("course_not_visible")
    if a.completion is Verdict.NO_EVIDENCE:
        missing.append("not_completed")
    return list(dict.fromkeys(mismatches + missing))


def _fail(
    codes: list[str],
    assignment_title: str,
    rules: Rules,
    checks: str,
    findings: tuple[str, ...] = (),
) -> Decision:
    """Fail with the first code as the Reason, and one comment covering every failed check."""
    comments = [
        rules.comments[c].format(assignment=assignment_title) for c in codes if c in rules.comments
    ]
    return Decision(
        outcome=Outcome.FAIL,
        reason_code=codes[0],
        comment=" ".join(dict.fromkeys(comments)) or None,
        checks=checks,
        notes=findings,
    )


def _yes_count(a: Assessment) -> int:
    return sum(v is Verdict.YES for v in (a.name, a.course, a.completion))
