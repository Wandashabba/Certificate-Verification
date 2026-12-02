from types import SimpleNamespace

from certver.workspace.auth import SCOPES, missing_scopes

CLASSROOM = "https://www.googleapis.com/auth/classroom."
COURSEWORK = "https://www.googleapis.com/auth/classroom.coursework.students"


def test_only_coursework_is_writable_in_classroom():
    # Courses and rosters stay read-only; coursework is writable so Cert Ver can create
    # assignments and grade/return them (Google limits that to coursework it created).
    writable = [s for s in SCOPES if s.startswith(CLASSROOM) and not s.endswith(".readonly")]
    assert writable == [COURSEWORK]
    assert f"{CLASSROOM}courses.readonly" in SCOPES
    assert f"{CLASSROOM}rosters.readonly" in SCOPES


def test_drive_is_read_only():
    drive_scopes = [s for s in SCOPES if "/auth/drive" in s]
    assert drive_scopes == ["https://www.googleapis.com/auth/drive.readonly"]


def test_legacy_scope_name_counts_as_granted():
    legacy = "https://www.googleapis.com/auth/classroom.student-submissions.students"
    granted = [s for s in SCOPES if s != COURSEWORK] + [legacy]
    assert missing_scopes(SimpleNamespace(granted_scopes=granted, scopes=None)) == []
    assert missing_scopes(SimpleNamespace(granted_scopes=granted[1:], scopes=None)) == [SCOPES[0]]


def test_learner_side_is_read_only():
    # `certver mywork` reads the account's own learner work and topics, nothing more.
    assert f"{CLASSROOM}coursework.me.readonly" in SCOPES
    assert f"{CLASSROOM}topics.readonly" in SCOPES
    assert f"{CLASSROOM}coursework.me" not in SCOPES
