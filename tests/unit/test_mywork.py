from datetime import date

from certver.models import Course
from certver.mywork import GIG_COLUMNS, gig_row

COURSE = Course(id="1", name="XA-June26 | XB2", courseState="ACTIVE")
TODAY = date(2026, 11, 12)


def work(**extra):
    return {
        "id": "42",
        "title": "Technical Business Support gig",
        "creationTime": "2026-06-30T08:00:00Z",
        "dueDate": {"year": 2026, "month": 7, "day": 13},
        "maxPoints": 100,
        "topicId": "t1",
        "creatorUserId": "u7",
        **extra,
    }


def test_graded_submission():
    sub = {
        "state": "RETURNED",
        "assignedGrade": 95.83,
        "assignmentSubmission": {"attachments": [{}, {}]},
        "submissionHistory": [
            {"stateHistory": {"state": "TURNED_IN", "stateTimestamp": "2026-07-12T10:00:00Z"}}
        ],
    }
    row = gig_row(
        COURSE, work(), sub, {"t1": "Umuzi Sandbox Gigs"}, {"u7": "Simamkele Gayika"}, TODAY
    )
    assert list(row) == list(GIG_COLUMNS)
    assert row["Status"] == "Graded 95.83/100"
    assert row["Output"] == "Grade 95.83; 2 file(s) submitted"
    assert row["Streams"] == "Umuzi Sandbox Gigs"
    assert row["Gig Manager"] == "Simamkele Gayika"
    assert (row["Start Date"], row["End Date"], row["Timeline (Days)"]) == (
        "2026-06-30",
        "2026-07-13",
        "13",
    )
    assert row["Overdue"] == "No"
    assert row["Notes"] == "Last turned in 2026-07-12"


def test_past_due_and_not_turned_in_is_missing():
    row = gig_row(COURSE, work(), {"state": "CREATED"}, {}, {}, TODAY)
    assert row["Overdue"] == "Yes (missing)"
    assert row["Output"] == "Nothing submitted"


def test_open_assignment_is_not_overdue():
    due = {"year": 2026, "month": 11, "day": 18}
    row = gig_row(COURSE, work(dueDate=due), {"state": "CREATED"}, {}, {}, TODAY)
    assert row["Status"] == "Assigned"
    assert row["Overdue"] == "No"
    assert row["Notes"] == "Not turned in yet, due 2026-11-18"


def test_late_turn_in():
    row = gig_row(COURSE, work(), {"state": "TURNED_IN", "late": True}, {}, {}, TODAY)
    assert row["Overdue"] == "Yes (done late)"
    assert row["Output"] == "Submitted (no file attached)"
