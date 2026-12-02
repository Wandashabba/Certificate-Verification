"""Classroom access: reads everything; writes only grades/returns on Cert Ver's own assignments."""

from datetime import date

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from certver.models import Course, CourseWork, Learner, Submission
from certver.workspace.retry import execute


def service(creds: Credentials):
    return build("classroom", "v1", credentials=creds, cache_discovery=False)


def list_teaching_courses(svc) -> list[Course]:
    """Active courses where the signed-in account is a teacher."""
    courses = _paginate(
        lambda token: svc.courses().list(
            teacherId="me",
            courseStates=["ACTIVE"],
            pageSize=100,
            pageToken=token,
            fields="nextPageToken,courses(id,name,section,alternateLink,courseState)",
        ),
        "courses",
    )
    return [Course.model_validate(c) for c in courses]


def list_course_work(svc, course_id: str) -> list[CourseWork]:
    course_work = _paginate(
        lambda token: (
            svc.courses()
            .courseWork()
            .list(
                courseId=course_id,
                courseWorkStates=["PUBLISHED"],
                pageSize=100,
                pageToken=token,
                fields=(
                    "nextPageToken,courseWork(id,courseId,title,workType,state,maxPoints,"
                    "associatedWithDeveloper)"
                ),
            )
        ),
        "courseWork",
    )
    return [CourseWork.model_validate(cw) for cw in course_work]


def list_students(svc, course_id: str) -> dict[str, Learner]:
    students = _paginate(
        lambda token: (
            svc.courses()
            .students()
            .list(
                courseId=course_id,
                pageSize=100,
                pageToken=token,
                fields="nextPageToken,students(userId,profile(name(givenName,familyName)))",
            )
        ),
        "students",
    )
    return {s["userId"]: Learner.from_api(s) for s in students}


def list_turned_in(svc, course_id: str, course_work_id: str) -> list[Submission]:
    """Only TURNED_IN submissions: the marking rules skip every other state."""
    submissions = _paginate(
        lambda token: (
            svc.courses()
            .courseWork()
            .studentSubmissions()
            .list(
                courseId=course_id,
                courseWorkId=course_work_id,
                states=["TURNED_IN"],
                pageSize=100,
                pageToken=token,
                fields=(
                    "nextPageToken,studentSubmissions(id,courseId,courseWorkId,userId,state,"
                    "assignedGrade,draftGrade,updateTime,alternateLink,assignmentSubmission,"
                    "submissionHistory)"
                ),
            )
        ),
        "studentSubmissions",
    )
    return [Submission.from_api(s) for s in submissions]


def create_assignment(
    svc,
    course_id: str,
    title: str,
    description: str = "",
    due: date | None = None,
    publish: bool = True,
    max_points: int = 100,
) -> CourseWork:
    """Create an assignment owned by this Cloud project, so Cert Ver may grade it."""
    body: dict = {
        "title": title,
        "description": description,
        "workType": "ASSIGNMENT",
        "state": "PUBLISHED" if publish else "DRAFT",
        "maxPoints": max_points,
    }
    if due:
        body["dueDate"] = {"year": due.year, "month": due.month, "day": due.day}
        body["dueTime"] = {"hours": 21, "minutes": 59}  # UTC = 23:59 in South Africa
    created = execute(svc.courses().courseWork().create(courseId=course_id, body=body))
    return CourseWork.model_validate(created)


def grade_and_return(
    svc, course_id: str, course_work_id: str, submission_id: str, grade: int
) -> None:
    """Set the final grade, then return the work to the learner."""
    submissions = svc.courses().courseWork().studentSubmissions()
    execute(
        submissions.patch(
            courseId=course_id,
            courseWorkId=course_work_id,
            id=submission_id,
            updateMask="assignedGrade,draftGrade",
            body={"assignedGrade": grade, "draftGrade": grade},
        )
    )
    execute(
        submissions.return_(
            courseId=course_id, courseWorkId=course_work_id, id=submission_id, body={}
        )
    )


def list_enrolled_courses(svc) -> list[Course]:
    """Active courses where the signed-in account is a learner."""
    courses = _paginate(
        lambda token: svc.courses().list(
            studentId="me",
            courseStates=["ACTIVE"],
            pageSize=100,
            pageToken=token,
            fields="nextPageToken,courses(id,name,section,alternateLink,courseState)",
        ),
        "courses",
    )
    return [Course.model_validate(c) for c in courses]


def list_topics(svc, course_id: str) -> dict[str, str]:
    topics = _paginate(
        lambda token: (
            svc.courses().topics().list(courseId=course_id, pageSize=100, pageToken=token)
        ),
        "topic",
    )
    return {t["topicId"]: t["name"] for t in topics}


def list_teachers(svc, course_id: str) -> dict[str, str]:
    """Teacher user ID -> full name."""
    teachers = _paginate(
        lambda token: (
            svc.courses()
            .teachers()
            .list(
                courseId=course_id,
                pageSize=100,
                pageToken=token,
                fields="nextPageToken,teachers(userId,profile(name(fullName)))",
            )
        ),
        "teachers",
    )
    return {t["userId"]: t.get("profile", {}).get("name", {}).get("fullName", "") for t in teachers}


def list_all_work(svc, course_id: str) -> list[dict]:
    """Every published coursework item in a class the account teaches (raw API dicts)."""
    return _paginate(
        lambda token: (
            svc.courses()
            .courseWork()
            .list(
                courseId=course_id,
                courseWorkStates=["PUBLISHED"],
                pageSize=100,
                pageToken=token,
                fields=(
                    "nextPageToken,courseWork(id,title,description,workType,state,maxPoints,"
                    "topicId,creationTime,dueDate,dueTime,alternateLink,creatorUserId)"
                ),
            )
        ),
        "courseWork",
    )


def list_all_submissions(svc, course_id: str) -> list[dict]:
    """Every learner's submission for every coursework item in a class (raw API dicts)."""
    return _paginate(
        lambda token: (
            svc.courses()
            .courseWork()
            .studentSubmissions()
            .list(
                courseId=course_id,
                courseWorkId="-",
                pageSize=300,
                pageToken=token,
                fields=(
                    "nextPageToken,studentSubmissions(courseWorkId,userId,state,late,"
                    "assignedGrade,alternateLink,assignmentSubmission(attachments),"
                    "submissionHistory(stateHistory))"
                ),
            )
        ),
        "studentSubmissions",
    )


def list_my_work(svc, course_id: str) -> list[tuple[dict, dict | None]]:
    """Each assignment in a course the account is enrolled in, with its own submission."""
    work = _paginate(
        lambda token: (
            svc.courses()
            .courseWork()
            .list(
                courseId=course_id,
                pageSize=100,
                pageToken=token,
                fields=(
                    "nextPageToken,courseWork(id,title,description,workType,maxPoints,topicId,"
                    "creationTime,dueDate,dueTime,alternateLink,creatorUserId)"
                ),
            )
        ),
        "courseWork",
    )
    submissions = _paginate(
        lambda token: (
            svc.courses()
            .courseWork()
            .studentSubmissions()
            .list(
                courseId=course_id,
                courseWorkId="-",
                userId="me",
                pageSize=100,
                pageToken=token,
                fields=(
                    "nextPageToken,studentSubmissions(courseWorkId,state,late,assignedGrade,"
                    "assignmentSubmission,submissionHistory)"
                ),
            )
        ),
        "studentSubmissions",
    )
    mine = {s["courseWorkId"]: s for s in submissions}
    return [(w, mine.get(w["id"])) for w in work]


def _paginate(make_request, items_key: str) -> list[dict]:
    items: list[dict] = []
    page_token = None
    while True:
        resp = execute(make_request(page_token))
        items.extend(resp.get(items_key, []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            return items


class GoogleClassroom:
    """The Classroom reads the pipeline needs, bound to one service."""

    def __init__(self, svc) -> None:
        self._svc = svc

    def courses(self) -> list[Course]:
        return list_teaching_courses(self._svc)

    def course_work(self, course_id: str) -> list[CourseWork]:
        return list_course_work(self._svc, course_id)

    def students(self, course_id: str) -> dict[str, Learner]:
        return list_students(self._svc, course_id)

    def turned_in(self, course_id: str, course_work_id: str) -> list[Submission]:
        return list_turned_in(self._svc, course_id, course_work_id)

    def grade_and_return(
        self, course_id: str, course_work_id: str, submission_id: str, grade: int
    ) -> None:
        grade_and_return(self._svc, course_id, course_work_id, submission_id, grade)
