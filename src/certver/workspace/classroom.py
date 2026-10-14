"""Read-only Classroom access."""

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
                fields="nextPageToken,courseWork(id,courseId,title,workType,state,maxPoints)",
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
                    "assignedGrade,draftGrade,updateTime,assignmentSubmission,submissionHistory)"
                ),
            )
        ),
        "studentSubmissions",
    )
    return [Submission.from_api(s) for s in submissions]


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
