from certver.settings import set_env_value
from certver.sheet.sandbox import format_requests, header_values, spreadsheet_body
from tests.factories import rules

RULES = rules()


def test_tabs_match_what_the_pipeline_expects():
    body = spreadsheet_body("T", ["Wandile", "Thandi"], RULES)
    titles = [s["properties"]["title"] for s in body["sheets"]]
    assert titles == [
        "My Classrooms",
        "Issues",
        "Wandile - Marking log",
        "Thandi - Marking log",
        "Runs",
    ]


def test_headers_sit_just_above_the_first_data_row():
    data = dict(header_values(["Wandile"], RULES))
    assert data["'Wandile - Marking log'!A3"][0][:5] == [
        "Date",
        "Google Classroom",
        "Course",
        "Learner name",
        "Outcome",
    ]
    assert len(data["'Wandile - Marking log'!A3"][0]) == 7  # no extra columns
    assert data["'My Classrooms'!A2"] == [["Google Classroom", "Explorer"]]
    assert data["'Issues'!A2"][0][:4] == ["Date", "Explorer", "Google Classroom", "Course"]
    assert data["'Issues'!A2"][0][5] == "Issue"
    assert data["'Runs'!A1"][0][:3] == ["Started", "Duration (s)", "Status"]


def test_dropdowns_use_every_rules_value():
    requests = format_requests(["Wandile"], RULES)
    dropdowns = [r["setDataValidation"] for r in requests if "setDataValidation" in r]
    values = [[v["userEnteredValue"] for v in d["rule"]["condition"]["values"]] for d in dropdowns]
    assert values[0] == [v for v in RULES.sheet_values.outcomes.values() if v]
    assert set(values[1]) == {v for v in RULES.sheet_values.reasons.values() if v}
    assert all(d["range"]["startRowIndex"] == 3 for d in dropdowns)  # row 4


def test_set_env_value(tmp_path):
    env = tmp_path / ".env"
    env.write_text("A=1\nTRACKER_SPREADSHEET_ID=\nB=2\n")
    set_env_value(env, "TRACKER_SPREADSHEET_ID", "abc")
    assert env.read_text() == "A=1\nTRACKER_SPREADSHEET_ID=abc\nB=2\n"
    set_env_value(env, "NEW", "x")
    assert env.read_text().endswith("B=2\nNEW=x\n")
