from certver.rules import MyClassroomsConfig
from certver.sheet.tracker import (
    TabLayout,
    course_matches,
    map_courses,
    marker_tab,
    parse_my_classrooms,
    read_tab_state,
    sanitize,
)
from tests.factories import course

MC = MyClassroomsConfig(header_row=1, classroom_header="Classroom", marker_header="Marker")
TABS = ["My Classrooms", "Issues", "Thandi - Marking log", "Sipho - Marking log"]


def test_sanitize_blocks_formulas():
    assert sanitize("=IMPORTXML(1)") == "'=IMPORTXML(1)"
    assert sanitize("+27 82") == "'+27 82"
    assert sanitize("Thandi") == "Thandi"


def test_parse_my_classrooms():
    rows = [["Classroom name", "Assigned marker"], ["SAP Cohort A", "Thandi"], ["", "x"], ["B"]]
    entries, errors = parse_my_classrooms(rows, MC)
    assert errors == []
    assert [(e.classroom, e.marker) for e in entries] == [("SAP Cohort A", "Thandi")]


def test_parse_my_classrooms_reports_missing_headers():
    _, errors = parse_my_classrooms([["Name", "Who"]], MC)
    assert len(errors) == 2


def test_course_matches_id_link_or_name():
    c = course(id="123", name="SAP Cohort A", link="https://classroom.google.com/c/MTIz")
    assert course_matches(c, "123")
    assert course_matches(c, "https://classroom.google.com/c/MTIz/")
    assert course_matches(c, "sap cohort a")
    assert not course_matches(c, "SAP Cohort B")


def test_marker_tab_needs_a_single_match():
    assert marker_tab("Thandi", TABS, "Marking log") == "Thandi - Marking log"
    assert marker_tab("Lerato", TABS, "Marking log") is None


def test_map_courses():
    entries, _ = parse_my_classrooms(
        [["Classroom", "Marker"], ["SAP Cohort A", "Thandi"], ["SAP Cohort B", "Lerato"]], MC
    )
    courses = [course("a", "SAP Cohort A"), course("b", "SAP Cohort B"), course("c", "Other")]
    mapping, errors = map_courses(courses, entries, TABS, "Marking log")
    assert mapping == {"a": "Thandi - Marking log"}
    assert len(errors) == 1 and "Lerato" in errors[0]


LAYOUT = TabLayout(
    tab="Thandi - Marking log",
    first_row=4,
    columns={
        "date": "A",
        "classroom": "B",
        "course": "C",
        "learner": "D",
        "outcome": "E",
        "reason": "F",
        "notes": "G",
        "key": "H",
    },
)


def test_layout_ranges_and_cells():
    assert LAYOUT.data_range() == "'Thandi - Marking log'!A4:H"
    assert LAYOUT.row_range(10, 2) == "'Thandi - Marking log'!A10:H11"
    assert LAYOUT.to_cells({"date": "d", "key": "k"}) == ["d", "", "", "", "", "", "", "k"]


def test_read_tab_state():
    rows = [
        ["2026-10-01", "SAP Cohort A", "Course", "Thandi Nkosi", "Pass", "", "", "k1"],
        [],
        ["2026-10-02", "SAP Cohort A", "Course", "Sipho Mokoena", "Fail"],
    ]
    state = read_tab_state(LAYOUT, rows, ("classroom", "course", "learner"))
    assert state.keys == {"k1"}
    assert state.hand_logged == {("sap cohort a", "course", "sipho mokoena")}
    assert state.next_row == 7
