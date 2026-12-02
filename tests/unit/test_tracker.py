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
    assert {k: (t.tab, t.label, t.marker) for k, t in mapping.items()} == {
        "a": ("Thandi - Marking log", "SAP Cohort A", "Thandi")
    }
    assert len(errors) == 1 and "Lerato" in errors[0]


def test_name_with_section_in_brackets():
    lb3 = course("a", "SAP Support Generalist", section="LB3-Supp-Gen")
    prep = course("b", "SAP Support Generalist", section="Prep-central-LB3-Supp-Gen")
    assert course_matches(lb3, "SAP Support Generalist (LB3-Supp-Gen)")
    assert not course_matches(prep, "SAP Support Generalist (LB3-Supp-Gen)")
    assert course_matches(prep, "SAP Support Generalist (Prep-central)")  # start of section
    assert not course_matches(lb3, "SAP Support Generalist (Prep-central)")
    assert not course_matches(lb3, "SAP Human Capital Management (LB3-Supp-Gen)")


def test_real_tracker_rows_map_to_the_right_classrooms():
    rows = [
        ["Explorer", "Track", "Google Classroom"],
        ["Wandile", "Support Generalist", "SAP Support Generalist (LB3-Supp-Gen)"],
        ["Wandile", "Support Generalist", "SAP Support Generalist (Prep-central)"],
        ["Wandile", "HCM", "Cohort 1: SAP Human Capital Management"],
        ["", "", "TOTAL"],
    ]
    cfg = MyClassroomsConfig(
        header_row=2, classroom_header="Google Classroom", marker_header="Explorer"
    )
    entries, errors = parse_my_classrooms(rows, cfg)
    assert errors == [] and len(entries) == 3
    courses = [
        course("lb3", "SAP Support Generalist", section="LB3-Supp-Gen"),
        course("prep", "SAP Support Generalist", section="Prep-central-LB3-Supp-Gen"),
        course("hcm", "Cohort 1: SAP Human Capital Management", section="LB3-HCM"),
    ]
    tabs = ["Wandile – Marking log"]
    mapping, errors = map_courses(courses, entries, tabs, "Marking log")
    assert errors == []
    assert mapping["lb3"].label == "SAP Support Generalist (LB3-Supp-Gen)"
    assert mapping["prep"].label == "SAP Support Generalist (Prep-central)"
    assert mapping["hcm"].tab == "Wandile – Marking log"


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
    },
)


def test_layout_ranges_and_cells():
    assert LAYOUT.data_range() == "'Thandi - Marking log'!A4:G"
    assert LAYOUT.row_range(10, 2) == "'Thandi - Marking log'!A10:G11"
    assert LAYOUT.to_cells({"date": "d", "notes": "n"}) == ["d", "", "", "", "", "", "n"]


def test_read_tab_state_tells_linked_rows_from_rows_typed_by_hand():
    url = "https://classroom.google.com/c/1/a/2/submissions/student/3"
    shown = [
        ["2026-10-01", "SAP Cohort A", "Course", "Thandi Nkosi", "Pass (100)"],
        [],
        ["2026-10-02", "SAP Cohort A", "Course", "Sipho Mokoena", "Fail (0)"],
    ]
    formulas = [
        ["46296", "SAP Cohort A", "Course", f'=HYPERLINK("{url}","Thandi Nkosi")', "Pass (100)"],
        [],
        ["46297", "SAP Cohort A", "Course", "Sipho Mokoena", "Fail (0)"],
    ]
    state = read_tab_state(LAYOUT, shown, formulas, ("classroom", "course", "learner"), "learner")
    (linked,) = state.by_link[url]
    assert linked.outcome == "Pass (100)"
    assert linked.logged_on.isoformat() == "2026-10-01"  # Sheets serial 46296
    (typed,) = state.by_identity[("sap cohort a", "course", "sipho mokoena")]
    assert typed.outcome == "Fail (0)"
    assert state.next_row == 7


def test_turn_in_time_is_read_back_from_notes():
    shown = [
        ["2026-10-15", "A", "C", "N", "Pass (100)", "", "Grade 100 | Turned in 2026-09-09 05:26"]
    ]
    state = read_tab_state(LAYOUT, shown, shown, ("classroom", "course", "learner"), "learner")
    (row,) = state.by_identity[("a", "c", "n")]
    assert row.turned_in == "2026-09-09 05:26"


def test_learner_name_links_to_the_submission():
    from certver.sheet.tracker import hyperlink

    url = "https://classroom.google.com/c/ODY3/a/ODY4/submissions/by-status/and-sort-name/student/ODQw"
    assert hyperlink(url, "Lindo Testname") == f'=HYPERLINK("{url}","Lindo Testname")'


def test_hyperlink_is_safe():
    from certver.sheet.tracker import hyperlink

    url = "https://classroom.google.com/c/x"
    # Quotes in a name are doubled, so they stay inside the text literal.
    assert hyperlink(url, 'A "B" C') == '=HYPERLINK("https://classroom.google.com/c/x","A ""B"" C")'
    # Anything that isn't a Classroom link is written as plain, formula-safe text.
    assert hyperlink("https://evil.example/x", "=cmd") == "'=cmd"
    assert hyperlink('https://classroom.google.com/c/x")+IMPORTXML("', "N") == "N"
    assert hyperlink(None, "Thandi") == "Thandi"
