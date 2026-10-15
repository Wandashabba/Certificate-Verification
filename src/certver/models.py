"""Domain models shared across the pipeline."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, populate_by_name=True)


# --- Classroom -------------------------------------------------------------------------


class Course(_Frozen):
    id: str
    name: str
    section: str | None = None
    alternate_link: str | None = Field(default=None, alias="alternateLink")
    course_state: str = Field(alias="courseState")


class CourseWork(_Frozen):
    id: str
    course_id: str = Field(alias="courseId")
    title: str
    work_type: str = Field(default="ASSIGNMENT", alias="workType")
    state: str = "PUBLISHED"
    max_points: float | None = Field(default=None, alias="maxPoints")
    alternate_link: str | None = Field(default=None, alias="alternateLink")
    # True when this Cloud project created it: the only coursework Google lets us grade.
    created_by_certver: bool = Field(default=False, alias="associatedWithDeveloper")


class Learner(_Frozen):
    user_id: str
    given_name: str
    family_name: str

    @property
    def full_name(self) -> str:
        return f"{self.given_name} {self.family_name}".strip()

    @classmethod
    def from_api(cls, student: dict) -> "Learner":
        name = student.get("profile", {}).get("name", {})
        return cls(
            user_id=student["userId"],
            given_name=name.get("givenName", ""),
            family_name=name.get("familyName", ""),
        )


AttachmentKind = Literal["drive_file", "link", "youtube", "form", "unknown"]


class Attachment(_Frozen):
    kind: AttachmentKind
    id: str | None = None
    title: str = ""
    url: str | None = None

    @classmethod
    def from_api(cls, raw: dict) -> "Attachment":
        if f := raw.get("driveFile"):
            return cls(
                kind="drive_file", id=f["id"], title=f.get("title", ""), url=f.get("alternateLink")
            )
        if link := raw.get("link"):
            return cls(kind="link", title=link.get("title", ""), url=link.get("url"))
        if video := raw.get("youTubeVideo"):
            return cls(kind="youtube", title=video.get("title", ""), url=video.get("alternateLink"))
        if form := raw.get("form"):
            return cls(kind="form", title=form.get("title", ""), url=form.get("formUrl"))
        return cls(kind="unknown")


class StateEvent(_Frozen):
    state: str
    at: datetime


class Submission(_Frozen):
    id: str
    course_id: str
    course_work_id: str
    user_id: str
    state: str
    assigned_grade: float | None = None
    draft_grade: float | None = None
    update_time: datetime | None = None
    link: str | None = None  # opens this learner's submission in Classroom
    attachments: tuple[Attachment, ...] = ()
    history: tuple[StateEvent, ...] = ()

    @classmethod
    def from_api(cls, raw: dict) -> "Submission":
        history = tuple(
            StateEvent(state=h["stateHistory"]["state"], at=h["stateHistory"]["stateTimestamp"])
            for h in raw.get("submissionHistory", [])
            if "stateHistory" in h and "stateTimestamp" in h["stateHistory"]
        )
        attachments = raw.get("assignmentSubmission", {}).get("attachments", [])
        return cls(
            id=raw["id"],
            course_id=raw["courseId"],
            course_work_id=raw["courseWorkId"],
            user_id=raw["userId"],
            state=raw["state"],
            assigned_grade=raw.get("assignedGrade"),
            draft_grade=raw.get("draftGrade"),
            update_time=raw.get("updateTime"),
            link=raw.get("alternateLink"),
            attachments=tuple(Attachment.from_api(a) for a in attachments),
            history=tuple(sorted(history, key=lambda e: e.at)),
        )

    @property
    def turned_in_at(self) -> datetime | None:
        """Time of the latest turn-in (falls back to the last update)."""
        turn_ins = [e.at for e in self.history if e.state == "TURNED_IN"]
        return turn_ins[-1] if turn_ins else self.update_time

    @property
    def is_resubmission(self) -> bool:
        """Returned at some point, then turned in again."""
        latest = self.turned_in_at
        returned_before = any(
            e.state == "RETURNED" and (latest is None or e.at < latest) for e in self.history
        )
        return returned_before or self.assigned_grade is not None

    @property
    def turn_ins(self) -> int:
        """How many times this was turned in for marking: 1, plus 1 per return-and-resubmit.

        Each turn-in deserves one row, so a submission with fewer rows than this still
        needs checking.
        """
        latest = self.turned_in_at
        returns = sum(
            e.state == "RETURNED" and (latest is None or e.at < latest) for e in self.history
        )
        return 1 + returns

    @property
    def key(self) -> str:
        """Idempotency key: one per turn-in, so resubmissions get their own row."""
        at = self.turned_in_at.isoformat() if self.turned_in_at else "unknown"
        return f"{self.course_id}:{self.course_work_id}:{self.id}:{at}"


# --- Verification ----------------------------------------------------------------------


DocumentKind = Literal[
    "completed_page",
    "my_certifications",
    "certificate_pdf",
    "badge",
    "in_progress_page",
    "other",
    "unreadable",
]
CompletionEvidence = Literal[
    "completed_tab",
    "badge",
    "youre_up_to_date",
    "course_completion",
    "certificate",
    "progress_100",
]


class CourseOnPage(BaseModel):
    """One course shown in the file, with its own status (a page can list several)."""

    title: str = Field(
        description="The title exactly as shown, ending in '...' where the page cuts it off."
    )
    status: Literal["completed", "in_progress", "not_shown"] = Field(
        description=(
            "completed: listed under Completed, marked complete, or the subject of a "
            "certificate or badge. in_progress: a progress bar under 100%, 'Continue', or "
            "'In progress'. not_shown: the page doesn't say."
        )
    )


class Extraction(BaseModel):
    """What the model observed in one attachment. Observations only: no pass/fail judgement."""

    document_kind: DocumentKind
    person_name_text: str | None = Field(
        description="The learner's name exactly as shown, or null if no person's name is visible."
    )
    name_location: Literal["profile_menu", "certificate_body", "header", "other", "none"]
    courses: list[CourseOnPage] = Field(description="Every course shown, each with its status.")
    completion_evidence: list[CompletionEvidence] = Field(
        description="Page-level completion signals, e.g. a Completed tab or a certificate."
    )
    image_quality: Literal["clear", "cropped", "blurry", "phone_photo_of_screen"]
    looks_edited: bool = Field(description="True only for obvious signs of editing or tampering.")
    notes: str = Field(description="At most one short sentence for a human reviewer.")


class Verdict(StrEnum):
    YES = "yes"
    NO = "no"
    NO_EVIDENCE = "no_evidence"
    UNCLEAR = "unclear"


class Outcome(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    NEEDS_REVIEW = "needs_review"


class Assessment(_Frozen):
    """Verdicts for one attachment. `problem` set means it couldn't be assessed at all."""

    attachment_title: str
    name: Verdict = Verdict.UNCLEAR
    course: Verdict = Verdict.UNCLEAR
    completion: Verdict = Verdict.UNCLEAR
    image_quality: str = "clear"
    looks_edited: bool = False
    problem: str | None = None
    name_detail: str = ""
    course_detail: str = ""
    completion_detail: str = ""


class Decision(_Frozen):
    outcome: Outcome
    reason_code: str | None = None
    comment: str | None = None
    checks: str | None = None  # every check's result, e.g. "✗ Name not visible · ✓ Course …"
    notes: tuple[str, ...] = ()
