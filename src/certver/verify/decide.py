"""Combine per-attachment verdicts into Pass / Fail / Needs review (ARCHITECTURE.md §4.4)."""

from certver.models import Assessment, Decision, Extraction, Learner, Outcome, Verdict
from certver.rules import Rules
from certver.verify.matching import completion_verdict, course_verdict, name_verdict

LENIENCY = {Outcome.PASS: 2, Outcome.NEEDS_REVIEW: 1, Outcome.FAIL: 0}
POOR_QUALITY = {"cropped", "blurry", "phone_photo_of_screen"}


def assess(
    title: str, extraction: Extraction, learner: Learner, expected_titles: list[str], rules: Rules
) -> Assessment:
    th = rules.thresholds
    name, name_detail = name_verdict(
        learner.given_name, learner.family_name, extraction.person_name_text, th
    )
    course, course_detail = course_verdict(expected_titles, extraction.course_titles_text, th)
    completion, completion_detail = completion_verdict(extraction)
    problem = "file unreadable" if extraction.document_kind == "unreadable" else None
    return Assessment(
        attachment_title=title,
        name=name,
        course=course,
        completion=completion,
        image_quality=extraction.image_quality,
        looks_edited=extraction.looks_edited,
        problem=problem,
        detail="; ".join(d for d in (name_detail, course_detail, completion_detail) if d),
    )


def decide(assessments: list[Assessment], assignment_title: str, rules: Rules) -> Decision:
    if not assessments:
        return _fail("no_attachment", assignment_title, rules)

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
            notes=("Evidence split across screenshots: no single attachment shows all three",),
        )

    _, best = max(
        zip(assessments, decisions, strict=True),
        key=lambda pair: (_yes_count(pair[0]), LENIENCY[pair[1].outcome]),
    )
    return best


def _decide_one(a: Assessment, assignment_title: str, rules: Rules) -> Decision:
    where = f"[{a.attachment_title}] " if a.attachment_title else ""
    if a.problem:
        return Decision(outcome=Outcome.NEEDS_REVIEW, notes=(f"{where}{a.problem}",))
    checks = {"name": a.name, "course": a.course, "completion": a.completion}
    if Verdict.UNCLEAR in checks.values() or a.looks_edited:
        unclear = [k for k, v in checks.items() if v is Verdict.UNCLEAR]
        why = ", ".join(f"{k} unclear" for k in unclear)
        if a.looks_edited:
            why = ", ".join(filter(None, [why, "looks edited"]))
        return Decision(outcome=Outcome.NEEDS_REVIEW, notes=(f"{where}{why}: {a.detail}",))

    if a.name is Verdict.NO:
        return _fail("name_mismatch", assignment_title, rules, a.detail)
    if a.course is Verdict.NO:
        return _fail("course_mismatch", assignment_title, rules, a.detail)
    if a.completion is Verdict.NO:
        return _fail("not_completed", assignment_title, rules, a.detail)

    if a.name is Verdict.NO_EVIDENCE:
        code = "image_quality" if a.image_quality in POOR_QUALITY else "name_not_visible"
        return _fail(code, assignment_title, rules, a.detail)
    if a.course is Verdict.NO_EVIDENCE:
        return _fail("course_not_visible", assignment_title, rules, a.detail)
    if a.completion is Verdict.NO_EVIDENCE:
        return _fail("not_completed", assignment_title, rules, a.detail)

    return Decision(outcome=Outcome.PASS)


def _fail(code: str, assignment_title: str, rules: Rules, detail: str = "") -> Decision:
    template = rules.comments.get(code, "")
    comment = template.format(assignment=assignment_title) if template else None
    return Decision(
        outcome=Outcome.FAIL,
        reason_code=code,
        comment=comment,
        notes=(detail,) if detail else (),
    )


def _yes_count(a: Assessment) -> int:
    return sum(v is Verdict.YES for v in (a.name, a.course, a.completion))
