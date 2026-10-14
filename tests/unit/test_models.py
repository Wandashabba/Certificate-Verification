from datetime import UTC, datetime

from certver.models import Attachment, Extraction
from tests.factories import submission


def test_parses_submission_fields():
    sub = submission(draftGrade=100)
    assert sub.state == "TURNED_IN"
    assert sub.draft_grade == 100
    assert sub.attachments[0].kind == "drive_file"
    assert sub.turned_in_at == datetime(2026, 10, 2, 9, tzinfo=UTC)


def test_key_changes_on_resubmission():
    first = submission()
    again = submission(
        history=(
            ("TURNED_IN", "2026-10-02T09:00:00Z"),
            ("RETURNED", "2026-10-03T09:00:00Z"),
            ("TURNED_IN", "2026-10-05T10:00:00Z"),
        ),
        assignedGrade=0,
    )
    assert first.id == again.id
    assert first.key != again.key
    assert again.key.endswith("2026-10-05T10:00:00+00:00")


def test_resubmission_detection():
    assert not submission().is_resubmission
    returned_then_turned_in = submission(
        history=(
            ("TURNED_IN", "2026-10-02T09:00:00Z"),
            ("RETURNED", "2026-10-03T09:00:00Z"),
            ("TURNED_IN", "2026-10-05T10:00:00Z"),
        )
    )
    assert returned_then_turned_in.is_resubmission
    assert submission(assignedGrade=0).is_resubmission


def test_falls_back_to_update_time_without_history():
    sub = submission(history=())
    assert sub.turned_in_at == datetime(2026, 10, 2, 9, tzinfo=UTC)


def test_attachment_kinds():
    assert Attachment.from_api({"link": {"url": "https://credly.com/x"}}).kind == "link"
    assert Attachment.from_api({"youTubeVideo": {"id": "v"}}).kind == "youtube"
    assert Attachment.from_api({"form": {"formUrl": "f"}}).kind == "form"
    assert Attachment.from_api({}).kind == "unknown"


def test_extraction_schema_has_no_verdict_fields():
    # The model only observes; the decision is made in code.
    fields = set(Extraction.model_fields)
    assert not fields & {"name_match", "course_match", "completed", "confidence", "outcome"}
