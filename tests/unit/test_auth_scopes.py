from certver.workspace.auth import SCOPES

CLASSROOM = "https://www.googleapis.com/auth/classroom."


def test_classroom_scopes_are_all_read_only():
    classroom_scopes = [s for s in SCOPES if s.startswith(CLASSROOM)]
    assert classroom_scopes, "expected Classroom scopes"
    assert all(s.endswith(".readonly") for s in classroom_scopes)


def test_drive_is_read_only():
    drive_scopes = [s for s in SCOPES if "/auth/drive" in s]
    assert drive_scopes == ["https://www.googleapis.com/auth/drive.readonly"]


def test_legacy_scope_name_counts_as_granted():
    from types import SimpleNamespace

    from certver.workspace.auth import missing_scopes

    legacy = "https://www.googleapis.com/auth/classroom.student-submissions.students.readonly"
    granted = [s for s in SCOPES if "coursework.students" not in s] + [legacy]
    assert missing_scopes(SimpleNamespace(granted_scopes=granted, scopes=None)) == []
    assert missing_scopes(SimpleNamespace(granted_scopes=granted[1:], scopes=None)) == [SCOPES[0]]
