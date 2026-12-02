import io

import pandas as pd

from certver.app import data, upload


def test_to_number():
    assert data.to_number("79%") == 0.79
    assert data.to_number("1,000") == 1000
    assert data.to_number("") is None
    assert data.to_number("-") is None


def test_dashboard_tables_and_kpis_are_read():
    dash = [
        ["XA Gig & Learner Tracker"],
        ["Updated 02 Dec 2026 10:00. 12 Google Classroom classes."],
        ["Active learners", "Gigs", "Completion", "Late", "Missing", "At risk"],
        ["274", "212", "79%", "832", "345", "60"],
        [],
        ["Cohort", "Block", "Learners", "Completion %", "Chart label"],
        ["XA Apr 2026", "Block 1", "25", "86%", "x"],
        [""],
        ["Cohort", "Started", "Active", "Retention %"],
        ["XA Apr 2026", "25", "20", "80%"],
    ]
    empty = [["Learner Key", "Learner", "Cohort", "Status", "Completion %"]]
    t = data.parse(
        {
            "Dashboard": dash,
            "Learners": empty,
            "Gig Register": [["Cohort"]],
            "Participants": [["Cohort"]],
            "Classes": [["Cohort"]],
        }
    )
    assert t.kpis["At risk"] == "60"
    assert t.updated.startswith("Updated 02 Dec")
    assert list(t.blocks.columns) == ["Cohort", "Block", "Learners", "Completion %"]
    assert t.blocks.iloc[0]["Completion %"] == 0.86
    assert t.retention.iloc[0]["Retention %"] == 0.8


def test_follow_up_reason():
    row = pd.Series({"Missing": 3.0, "Completion %": 0.5, "Late": 0.0})
    assert data.follow_up_reason(row) == "3 missing, 50% of due work turned in"


def test_columns_are_suggested_from_headers():
    m = upload.suggest_mapping(["Full Name", "Cohort", "Assignment", "Score", "Email Address"])
    assert m == {
        "Learner": "Full Name",
        "Cohort": "Cohort",
        "Gig Name": "Assignment",
        "Grade": "Score",
        "Email": "Email Address",
    }


def test_learners_match_within_their_cohort():
    known = pd.DataFrame(
        {
            "Learner": ["Lindo Testname", "Sipho Examplename", "Lindo Testname"],
            "Cohort": ["XA Jul 2026", "XA Nov 2026 TCX", "XA Apr 2026"],
            "Learner Key": [
                "Lindo Testname · XA Jul 2026",
                "Sipho · Nov",
                "Lindo Testname · XA Apr 2026",
            ],
        }
    )
    out = upload.match_learners(
        ["lindo  testname", "Sipho Examplenam", "Nobody Here"],
        known,
        ["XA April 2026", "XA Nov 2026", "XA Jul 2026"],
    )
    assert out["Match"].tolist() == ["Found", "Found", "Not found"]
    assert out["Learner Key"][0] == "Lindo Testname · XA Apr 2026"


def test_title_rows_above_the_table_are_skipped():
    raw = "XA June learners,,\n,,\nName,Cohort,Status\nLindo,XA June 2026,Done\n"
    tables = upload.read(io.StringIO(raw), "x.csv")
    df = tables["Sheet"]
    assert list(df.columns) == ["Name", "Cohort", "Status"]
    assert df.iloc[0]["Name"] == "Lindo"


def test_ragged_title_line_in_csv():
    raw = "Test upload (made up)\n\nFull Name,Cohort,Score\nMpho,XA Oct 2026,80\n"
    df = upload.read(io.StringIO(raw), "x.csv")["Sheet"]
    assert list(df.columns) == ["Full Name", "Cohort", "Score"]
    assert len(df) == 1


def test_cards_escape_what_people_typed():
    from certver.app import components as ui

    row = pd.Series(
        {
            "Learner": "<b>Ann</b>",
            "Cohort": "XA Jul 2026",
            "Current Block": "Block 1",
            "At-Risk Status": "At risk",
            "Missing": 2.0,
            "Completion %": 0.5,
            "Last Turned In": "",
            "Notes": "<script>x</script>",
        }
    )
    out = ui.person_card(row)
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert "<b>Ann</b>" not in out
    assert "2 missing" in out and "Nothing turned in" in out


def test_timeline_only_links_to_classroom():
    from certver.app import components as ui

    work = pd.DataFrame(
        [
            {
                "Gig Name": "G",
                "Type": "Gig",
                "Block": "Block 1: X",
                "Status": "Missing",
                "Late": "",
                "Grade %": None,
                "End Date": "1 Dec 2026",
                "Submission Link": "javascript:alert(1)",
            }
        ]
    )
    assert "javascript:" not in ui.timeline(work)
