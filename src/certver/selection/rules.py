"""The marking rules from ARCHITECTURE.md §3, as pure functions."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from certver.models import Course, CourseWork, Submission
from certver.rules import SelectionConfig


class Action(StrEnum):
    CHECK = "check"
    SKIP = "skip"
    ISSUE = "issue"


class CheckKind(StrEnum):
    BLANK = "blank"  # __/100
    DRAFT_100 = "draft_100"
    DRAFT_0 = "draft_0"
    INVALID_DRAFT = "invalid_draft"
    RESUBMISSION = "resubmission"


class Selection(BaseModel):
    model_config = ConfigDict(frozen=True)

    action: Action
    reason: str = ""
    detail: str = ""  # e.g. the ungraded assignments' titles
    kind: CheckKind | None = None


def _contains_any(text: str, needles: list[str]) -> bool:
    lowered = text.casefold()
    return any(n.casefold() in lowered for n in needles)


def _is_skipped_title(cw: CourseWork, cfg: SelectionConfig) -> bool:
    return _contains_any(cw.title, cfg.skip_assignment_title_contains)


def course_action(course: Course, course_work: list[CourseWork], cfg: SelectionConfig) -> Selection:
    """Course-level rules C2 and C3."""
    if _contains_any(course.name, cfg.skip_course_name_contains):
        return Selection(action=Action.SKIP, reason="Hands-on Practice course")

    # Skip-listed assignments (e.g. the Learner Commitment Declaration) are ignored here,
    # so an ungraded declaration doesn't take the whole course out of scope.
    ungraded = [
        cw.title
        for cw in course_work
        if cw.work_type == "ASSIGNMENT"
        and not _is_skipped_title(cw, cfg)
        and not cw.max_points  # None (Ungraded) or 0
    ]
    if ungraded:
        return Selection(
            action=Action.ISSUE, reason="Ungraded assignment", detail="; ".join(sorted(ungraded))
        )
    return Selection(action=Action.CHECK)


def course_work_action(cw: CourseWork, cfg: SelectionConfig) -> Selection:
    """Assignment-level rules A1-A4."""
    if cw.work_type != "ASSIGNMENT":
        return Selection(action=Action.SKIP, reason=f"not an assignment ({cw.work_type})")
    if _is_skipped_title(cw, cfg):
        return Selection(action=Action.SKIP, reason="skip-listed assignment")
    if cw.state != "PUBLISHED":
        return Selection(action=Action.SKIP, reason=f"assignment {cw.state.lower()}")
    if cw.max_points != cfg.max_points:
        return Selection(action=Action.SKIP, reason=f"worth {cw.max_points} points")
    return Selection(action=Action.CHECK)


def submission_action(sub: Submission) -> Selection:
    """Submission-level rules S1-S7b."""
    if sub.state != "TURNED_IN":
        return Selection(action=Action.SKIP, reason=f"state {sub.state}")
    if sub.is_resubmission:
        return Selection(action=Action.CHECK, kind=CheckKind.RESUBMISSION)
    if sub.draft_grade is None:
        return Selection(action=Action.CHECK, kind=CheckKind.BLANK)
    if sub.draft_grade == 100:
        return Selection(action=Action.CHECK, kind=CheckKind.DRAFT_100)
    if sub.draft_grade == 0:
        return Selection(action=Action.CHECK, kind=CheckKind.DRAFT_0)
    return Selection(action=Action.CHECK, kind=CheckKind.INVALID_DRAFT)
