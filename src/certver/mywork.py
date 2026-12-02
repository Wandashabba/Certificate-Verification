"""The account's own learner work, as rows for a gig tracker (`certver mywork`).

Read-only: built from Classroom coursework and the account's own submissions.
"""

from datetime import date

from certver.models import Course

GIG_COLUMNS: tuple[str, ...] = (
    "Gig Name",
    "Unique Ref. No.",
    "Gig Manager",
    "Client",
    "Source",
    "Description / Deliverables",
    "Streams",
    "Start Date",
    "End Date",
    "Timeline (Days)",
    "Status",
    "Overdue",
    "Output",
    "Access Restrictions",
    "Access Contact",
    "Output Link Check",
    "Notes",
)

STATES = {
    "TURNED_IN": "Turned in",
    "RETURNED": "Returned",
    "CREATED": "Assigned",
    "NEW": "Assigned",
    "RECLAIMED_BY_STUDENT": "Unsubmitted",
}


def gig_row(
    course: Course,
    work: dict,
    submission: dict | None,
    topics: dict[str, str],
    teachers: dict[str, str],
    today: date,
) -> dict[str, str]:
    """One tracker row for one assignment. Columns Classroom can't fill are left blank.

    Gig Manager is the teacher who posted the assignment (may be a shared team account).
    """
    sub = submission or {}
    start = date.fromisoformat(work["creationTime"][:10]) if work.get("creationTime") else None
    due = _due(work)
    state = sub.get("state", "")
    done = state in ("TURNED_IN", "RETURNED")
    grade = sub.get("assignedGrade")
    max_points = work.get("maxPoints")

    status = STATES.get(state, state.title() or "Not assigned")
    if grade is not None:
        status = f"Graded {grade:g}/{max_points:g}" if max_points else f"Graded {grade:g}"
    missing = not done and due is not None and due < today

    if missing:
        overdue = "Yes (missing)"
    elif sub.get("late"):
        overdue = "Yes (done late)"
    else:
        overdue = "No"

    files = sub.get("assignmentSubmission", {}).get("attachments", [])
    output = (
        f"{len(files)} file(s) submitted"
        if files
        else ("Submitted (no file attached)" if done else "Nothing submitted")
    )
    if grade is not None:
        output = f"Grade {grade:g}; {output}"

    turned_in = [
        h["stateHistory"]["stateTimestamp"][:10]
        for h in sub.get("submissionHistory", [])
        if h.get("stateHistory", {}).get("state") == "TURNED_IN"
    ]
    notes = [f"Last turned in {max(turned_in)}"] if turned_in else []
    if missing:
        notes.append("Missing")
    elif not done and due is not None:
        notes.append(f"Not turned in yet, due {due.isoformat()}")

    return {
        "Gig Name": work["title"],
        "Unique Ref. No.": work["id"],
        "Gig Manager": teachers.get(work.get("creatorUserId", ""), ""),
        "Client": "",
        "Source": f"Google Classroom: {course.name}",
        "Description / Deliverables": " ".join((work.get("description") or "").split())[:300],
        "Streams": topics.get(work.get("topicId", ""), ""),
        "Start Date": start.isoformat() if start else "",
        "End Date": due.isoformat() if due else "",
        "Timeline (Days)": str((due - start).days) if start and due else "",
        "Status": status,
        "Overdue": overdue,
        "Output": output,
        "Access Restrictions": "Class members only (Umuzi Google account)",
        "Access Contact": "",
        "Output Link Check": work.get("alternateLink", ""),
        "Notes": "; ".join(notes),
    }


def _due(work: dict) -> date | None:
    d = work.get("dueDate")
    return date(d["year"], d["month"], d["day"]) if d else None
