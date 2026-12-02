from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from certver import cohorts
from certver.sheet import cohort_sheet
from certver.sheet.cohort_sheet import cell, merge_manual

TZ = ZoneInfo("Africa/Johannesburg")
NOW = datetime(2026, 11, 12, 14, 0, tzinfo=TZ)


@pytest.mark.parametrize(
    ("name", "section", "cohort", "block"),
    [
        ("XA-APR2026 | XB3", "Social Gigs - 08.06.2026", "XA Apr 2026", 3),
        ("XA-Apr26 | XB1", "Setting Up for Success - 20.04.26", "XA Apr 2026", 1),
        ("XA-Sep26 TCX| XB2", "Umuzi Practice Gigs -28.09.2026", "XA Sep 2026 TCX", 2),
        ("XA-SEP26 TCX | XB1", None, "XA Sep 2026 TCX", 1),
        ("XA-Sept26 - TCX2 | XB4", None, "XA Sep 2026 TCX2", 4),  # fixed on the Classes tab
        ("XA-Wesbank-Jul26 | XB1", None, "XA Jul 2026 Wesbank", 1),
        ("XA-Jul26 XB2", "Umuzi Practice Gigs", "XA Jul 2026", 2),
    ],
)
def test_parse_class(name, section, cohort, block):
    info = cohorts.parse_class("1", name, section)
    assert (info.cohort, info.block) == (cohort, block)


def test_block_label():
    assert cohorts.parse_class("1", "XA-Jul26 XB2", None).block_label == (
        "Block 2: Umuzi Practice Gigs"
    )


def test_due_time_is_converted_from_utc():
    work = {
        "dueDate": {"year": 2026, "month": 6, "day": 30},
        "dueTime": {"hours": 21, "minutes": 59},
    }
    assert cohorts.due_at(work, TZ) == datetime(2026, 6, 30, 23, 59, tzinfo=TZ)


def test_submission_status():
    past, future = datetime(2026, 11, 1, tzinfo=TZ), datetime(2026, 11, 20, tzinfo=TZ)
    assert cohorts.submission_status({"state": "RETURNED"}, past, NOW) == cohorts.RETURNED
    assert cohorts.submission_status({"state": "TURNED_IN"}, past, NOW) == cohorts.DONE
    assert cohorts.submission_status({"state": "CREATED"}, past, NOW) == cohorts.MISSING
    assert cohorts.submission_status({"state": "CREATED"}, future, NOW) == cohorts.OPEN
    assert cohorts.submission_status({"state": "NEW"}, None, NOW) == cohorts.NOT_SUBMITTED


@pytest.mark.parametrize(
    ("missing", "completion", "status"),
    [
        (3, 0.95, "At risk"),
        (0, 0.5, "At risk"),
        (1, 0.95, "Watch"),
        (0, 0.7, "Watch"),
        (0, 0.9, "On track"),
        (0, None, "On track"),
    ],
)
def test_learner_risk(missing, completion, status):
    assert cohorts.learner_risk(missing, completion) == status


def _class(work, subs, students):
    return cohorts.ClassData(
        info=cohorts.parse_class("c1", "XA-Jul26 XB2", None),
        work=work,
        submissions=subs,
        students=students,
        teachers={"t1": "Simamkele Gayika"},
        topics={"p1": "Umuzi Sandbox Gigs"},
    )


def _work(id_, due_day=None, created="2026-10-01T08:00:00Z"):
    w = {
        "id": id_,
        "title": f"Gig {id_}",
        "workType": "ASSIGNMENT",
        "creationTime": created,
        "creatorUserId": "t1",
        "topicId": "p1",
        "maxPoints": 100,
    }
    if due_day:
        w["dueDate"] = {"year": 2026, "month": 11, "day": due_day}
        w["dueTime"] = {"hours": 21, "minutes": 59}
    return w


def test_build_counts_and_risk():
    work = [_work("w1", due_day=5), _work("w2", due_day=20), _work("w3")]
    subs = [
        {"courseWorkId": "w1", "userId": "a", "state": "RETURNED", "assignedGrade": 80},
        {"courseWorkId": "w1", "userId": "b", "state": "CREATED", "late": True},
        {"courseWorkId": "w2", "userId": "a", "state": "CREATED"},
        {"courseWorkId": "w2", "userId": "b", "state": "CREATED"},
        {"courseWorkId": "w3", "userId": "a", "state": "TURNED_IN", "late": True},
        {"courseWorkId": "w3", "userId": "b", "state": "NEW"},
        {"courseWorkId": "w3", "userId": "gone", "state": "NEW"},
    ]
    report = cohorts.build([_class(work, subs, {"a": "Ann Dube", "b": "Ben Zulu"})], NOW)

    assert report.skipped_submissions == 1
    w1 = next(g for g in report.gigs if g["Classroom ID"] == "w1")
    assert (w1["Status"], w1["Missing"], w1["Completion %"]) == ("Closed", 1, 0.5)
    assert w1["Gig Manager"] == "Simamkele Gayika"
    assert w1["Streams"] == "Umuzi Sandbox Gigs"
    assert w1["Unique Ref. No."] == "JUL2026-B2-01"
    assert next(g for g in report.gigs if g["Classroom ID"] == "w2")["Status"] == "Open"

    learners = {r["Learner"]: r for r in report.learners}
    # w1 is past due; w3 has no due date but was posted 6 weeks ago; w2 isn't due yet.
    assert (learners["Ann Dube"]["Due"], learners["Ann Dube"]["Turned In"]) == (2, 2)
    assert learners["Ann Dube"]["At-Risk Status"] == "On track"
    assert learners["Ann Dube"]["Avg Grade %"] == 0.8
    assert learners["Ben Zulu"]["Missing"] == 1
    # Classroom flags Ben's missing w1 as late; Late only counts work turned in late.
    assert (learners["Ann Dube"]["Late"], learners["Ben Zulu"]["Late"]) == (1, 0)
    assert learners["Ben Zulu"]["At-Risk Status"] == "At risk"  # 0 of 2 due turned in

    (block,) = report.blocks
    assert (block["Learners"], block["Due"], block["Turned In"], block["Missing"]) == (2, 4, 2, 1)


def test_new_gig_without_due_date_is_not_due_yet():
    work = [_work("w1", created="2026-11-10T08:00:00Z")]
    subs = [{"courseWorkId": "w1", "userId": "a", "state": "NEW"}]
    report = cohorts.build([_class(work, subs, {"a": "Ann Dube"})], NOW)
    assert report.learners[0]["Due"] == 0
    assert report.learners[0]["At-Risk Status"] == "On track"


def test_formula_like_text_is_written_as_text():
    assert cell("=IMPORTRANGE(1)") == "'=IMPORTRANGE(1)"
    assert cell("Gig 1") == "Gig 1"
    assert cell(None) == ""


def test_manual_columns_survive_refresh():
    rows = [{"Classroom ID": "w1", "Client": "Umuzi", "Notes": ""}]
    existing = [["Classroom ID", "Client", "Notes"], ["w1", "AGEC", "Paid gig"]]
    merge_manual(rows, existing, "Classroom ID", ("Client", "Notes"))
    assert rows[0] == {"Classroom ID": "w1", "Client": "AGEC", "Notes": "Paid gig"}


def test_override_from_classes_tab():
    info = cohorts.parse_class("9", "XA-Sept26 - TCX2 | XB4", None)
    fixed = cohorts.with_override(info, cohorts.COHORT_ALIASES[info.cohort], "")
    assert (fixed.cohort, fixed.block) == ("XA Sep 2026 TCX", 4)
    assert cohorts.with_override(info, "", "Block 3").block == 3


def test_cohort_name_from_gig_management():
    assert cohorts.cohort_name("XPL Accelerator - April 2026") == "XA Apr 2026"
    assert cohorts.cohort_name("XA-Sept-TCX") is None  # no year: not matched


@pytest.mark.parametrize(
    ("title", "topic", "kind"),
    [
        ("Certified ID Copy", "Design Thinking - Admin", "Admin"),
        ("Umuzi Skills and Readiness Survey", "", "Survey"),
        ("Technical Business Support gig", "Umuzi Sandbox Gigs", "Gig"),
        ("Portfolio of Evidence", "Social Gig Final Submission", "Gig"),
        ("4.1 Wealthy Me - Lesson 1", "Work Readiness", "Learning"),
    ],
)
def test_work_type(title, topic, kind):
    assert cohorts.work_type(title, topic) == kind


def test_repository_match():
    repo = [
        {"Name": "Google Classroom API Research", "Type": "Sandbox"},
        {"Name": "Website Testing"},
    ]
    assert (
        cohorts.match_repository("3.2 Google Classroom API Research Gig", repo)["Type"] == "Sandbox"
    )
    assert cohorts.match_repository("4.1 Wealthy Me - Lesson 1", repo) is None


def test_parse_milestones_reads_the_tab():
    table = [list(cohorts.MILESTONE_COLUMNS), ["1", "Setting Up", "R2,000", "80%"]]
    parsed = cohorts.parse_milestones(table)
    assert parsed[1] == (2000.0, 0.8)
    assert parsed[2] == cohorts.DEFAULT_MILESTONES[2]


def _two_blocks(students_b1, students_b2, subs_b1=(), subs_b2=()):
    def cls(cid, block, students, subs):
        return cohorts.ClassData(
            info=cohorts.parse_class(cid, f"XA-Jul26 XB{block}", None),
            work=[_work(f"w{block}", due_day=5)],
            submissions=list(subs),
            students=students,
            teachers={},
            topics={},
        )

    return [cls("c1", 1, students_b1, subs_b1), cls("c2", 2, students_b2, subs_b2)]


def test_status_milestones_and_retention():
    done = {"state": "TURNED_IN"}
    classes = _two_blocks(
        {"a": "Ann Dube", "b": "Ben Zulu"},
        {"a": "Ann Dube"},
        subs_b1=[
            {"courseWorkId": "w1", "userId": "a", **done},
            {"courseWorkId": "w1", "userId": "b", "state": "CREATED"},
        ],
        subs_b2=[{"courseWorkId": "w2", "userId": "a", **done}],
    )
    report = cohorts.build(classes, NOW)
    learners = {r["Learner"]: r for r in report.learners}
    assert learners["Ann Dube"]["Status"] == "Active"
    assert learners["Ben Zulu"]["Status"] == "Left after Block 1"
    assert learners["Ben Zulu"]["At-Risk Status"] == "-"
    assert learners["Ann Dube"]["Block 1 Milestone"] == cohorts.ELIGIBLE
    assert learners["Ann Dube"]["Milestones Earned (R)"] == 3000
    assert learners["Ben Zulu"]["Block 1 Milestone"] == cohorts.NOT_YET
    (retention,) = report.retention
    assert (retention["Started"], retention["Active"], retention["Retention %"]) == (2, 1, 0.5)
    assert retention["Left After"] == "Block 1: 1"
    block1 = report.blocks[0]
    assert (block1["Milestone Eligible"], block1["Milestone Payout (R)"]) == (1, 2000)


def test_duplicate_names_are_flagged_and_can_be_merged():
    subs = [
        {"courseWorkId": "w1", "userId": "a", "state": "TURNED_IN"},
        {"courseWorkId": "w1", "userId": "a2", "state": "CREATED"},
    ]
    classes = _two_blocks({"a": "Zola Samplename", "a2": "Zola samplename"}, {}, subs_b1=subs)
    report = cohorts.build(classes, NOW)
    assert all(r["Check"].startswith("Same name as") for r in report.learners)

    merged = cohorts.build(
        _two_blocks({"a": "Zola Samplename", "a2": "Zola samplename"}, {}, subs_b1=subs),
        NOW,
        cohorts.Settings(same_as={("XA Jul 2026", "a2"): "a"}),
    )
    main = next(r for r in merged.learners if r["Status"] != "Merged")
    gone = next(r for r in merged.learners if r["Status"] == "Merged")
    assert main["Gigs Assigned"] == 2
    assert gone["Same As"] == main["Learner Key"]
    assert not main["Check"]


def test_same_account_in_two_cohorts_is_flagged():
    learners = [
        {
            "Learner Key": "Ann · Oct",
            "Learner": "Ann",
            "Cohort": "Oct",
            "Status": "Active",
            "Check": "",
            "Classroom User ID": "u1",
        },
        {
            "Learner Key": "Ann · Nov",
            "Learner": "Ann",
            "Cohort": "Nov",
            "Status": "Active",
            "Check": "",
            "Classroom User ID": "u1",
        },
        {
            "Learner Key": "Ben · Oct",
            "Learner": "Ben",
            "Cohort": "Oct",
            "Status": "Active",
            "Check": "",
            "Classroom User ID": "u2",
        },
    ]
    cohorts._flag_duplicates(learners)
    assert learners[0]["Check"] == "Same account also in Ann · Nov"
    assert learners[1]["Check"] == "Same account also in Ann · Oct"
    assert learners[2]["Check"] == ""


def test_plan_rows_match_active_cohorts():
    report = cohorts.build(_two_blocks({"a": "Ann Dube"}, {"a": "Ann Dube"}), NOW)
    tracking = [
        ["Cohort Name", "Number of people", "Block/Current Stage", "XPL end date"],
        ["Active"],
        ["XPL Accelerator - July 2026", "30", "2", "13 Oct"],
        ["XPL Accelerator - June 2026", "60", "1", "17 Aug"],
        ["DONE"],
        ["Naspers (PM)", "2", "4", "Apr 27"],
    ]
    plan = cohorts.plan_rows(tracking, report)
    assert [p["Plan Cohort"] for p in plan] == [
        "XPL Accelerator - July 2026",
        "XPL Accelerator - June 2026",
    ]
    assert (plan[0]["Active Learners"], plan[0]["Current Block"]) == (1, 2)
    assert plan[1]["Classroom Cohort"] == "Not in these classes"


def test_filters_survive_a_column_move():
    crit = {"condition": {"type": "TEXT_EQ", "values": [{"userEnteredValue": "At risk"}]}}
    meta = [
        {
            "properties": {"sheetId": cohort_sheet.SHEET_IDS[cohort_sheet.LEARNERS]},
            "basicFilter": {
                "filterSpecs": [{"columnIndex": 1, "filterCriteria": crit}],
                "sortSpecs": [{"dimensionIndex": 0, "sortOrder": "DESCENDING"}],
            },
        }
    ]
    kept = cohort_sheet.kept_filters(
        meta, {cohort_sheet.LEARNERS: ["Learner Key", "At-Risk Status"]}
    )
    req = cohort_sheet._basic_filter(3, cohorts.LEARNER_COLUMNS, kept[cohort_sheet.LEARNERS])
    filt = req["setBasicFilter"]["filter"]
    assert filt["filterSpecs"][0]["columnIndex"] == cohorts.LEARNER_COLUMNS.index("At-Risk Status")
    assert filt["sortSpecs"][0] == {"dimensionIndex": 0, "sortOrder": "DESCENDING"}


def test_old_number_formats_are_cleared_before_new_ones():
    reqs = cohort_sheet.format_requests(5)
    sid = cohort_sheet.SHEET_IDS[cohort_sheet.GIGS]
    tab = [
        r["repeatCell"]
        for r in reqs
        if "repeatCell" in r
        and r["repeatCell"]["range"]["sheetId"] == sid
        and "numberFormat" in r["repeatCell"]["fields"]
    ]
    assert tab[0]["cell"] == {"userEnteredFormat": {}}
    assert "startColumnIndex" not in tab[0]["range"]
    assert len(tab) > 1
