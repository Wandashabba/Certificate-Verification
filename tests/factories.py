"""Builders for test data shaped like Classroom API responses."""

from pathlib import Path

from certver.models import (
    Assessment,
    Course,
    CourseWork,
    Extraction,
    Learner,
    Submission,
    Verdict,
)
from certver.rules import Rules, load_rules

RULES_FILE = Path(__file__).parents[1] / "config" / "rules.yaml"


def rules() -> Rules:
    return load_rules(RULES_FILE)


def course(id="c1", name="SAP Cohort A", link=None, section=None) -> Course:
    return Course(id=id, name=name, section=section, alternateLink=link, courseState="ACTIVE")


def course_work(id="w1", title="SAP Analytics Cloud Basics", max_points=100.0, **kw) -> CourseWork:
    return CourseWork(
        id=id, courseId=kw.pop("course_id", "c1"), title=title, maxPoints=max_points, **kw
    )


def learner(given="Thandi", family="Nkosi", user_id="u1") -> Learner:
    return Learner(user_id=user_id, given_name=given, family_name=family)


def drive_attachment(id="f1", title="shot.png") -> dict:
    return {"driveFile": {"id": id, "title": title, "alternateLink": f"https://drive/{id}"}}


def submission_raw(
    id="s1",
    state="TURNED_IN",
    history=(("CREATED", "2026-10-01T08:00:00Z"), ("TURNED_IN", "2026-10-02T09:00:00Z")),
    attachments=None,
    **fields,
) -> dict:
    if attachments is None:
        attachments = (drive_attachment(),)
    course_id = fields.pop("course_id", "c1")
    course_work_id = fields.pop("course_work_id", "w1")
    user_id = fields.pop("user_id", "u1")
    raw = {
        "id": id,
        "courseId": course_id,
        "courseWorkId": course_work_id,
        "userId": user_id,
        "state": state,
        "updateTime": "2026-10-02T09:00:00Z",
        "alternateLink": (
            f"https://classroom.google.com/c/{course_id}/a/{course_work_id}"
            f"/submissions/by-status/and-sort-name/student/{user_id}"
        ),
        "assignmentSubmission": {"attachments": list(attachments)},
        "submissionHistory": [
            {"stateHistory": {"state": s, "stateTimestamp": t}} for s, t in history
        ],
    }
    raw.update(fields)
    return raw


def submission(**kw) -> Submission:
    return Submission.from_api(submission_raw(**kw))


def extraction(**overrides) -> Extraction:
    data = {
        "document_kind": "completed_page",
        "person_name_text": "Thandi Nkosi",
        "name_location": "profile_menu",
        "courses": [{"title": "SAP Analytics Cloud Basics", "status": "completed"}],
        "completion_evidence": ["completed_tab"],
        "image_quality": "clear",
        "looks_edited": False,
        "notes": "",
    }
    data.update(overrides)
    return Extraction.model_validate(data)


def assessment(name=Verdict.YES, course=Verdict.YES, completion=Verdict.YES, **kw) -> Assessment:
    return Assessment(
        attachment_title=kw.pop("title", "shot.png"),
        name=name,
        course=course,
        completion=completion,
        **kw,
    )
