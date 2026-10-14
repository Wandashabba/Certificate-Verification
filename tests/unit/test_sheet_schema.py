import pytest

from certver.rules import SheetValues
from certver.sheet.schema import Dropdown, a1, check_mapping, column_index, parse_validation


@pytest.mark.parametrize(("letters", "index"), [("A", 0), ("H", 7), ("Z", 25), ("AA", 26)])
def test_column_index(letters, index):
    assert column_index(letters) == index


def test_column_index_rejects_non_letters():
    with pytest.raises(ValueError):
        column_index("E4")


def test_a1_quotes_tab_names():
    assert a1("Marking log", "E4:F4") == "'Marking log'!E4:F4"
    assert a1("Thandi's log", "A1") == "'Thandi''s log'!A1"


def test_parse_one_of_list():
    rule = {
        "condition": {
            "type": "ONE_OF_LIST",
            "values": [
                {"userEnteredValue": "Pass"},
                {"userEnteredValue": " Fail "},
                {"userEnteredValue": "Pass"},
                {"userEnteredValue": ""},
            ],
        }
    }
    assert parse_validation(rule) == Dropdown(kind="ONE_OF_LIST", values=("Pass", "Fail"))


def test_parse_one_of_range():
    rule = {"condition": {"type": "ONE_OF_RANGE", "values": [{"userEnteredValue": "=Lists!A2:A9"}]}}
    dropdown = parse_validation(rule)
    assert dropdown.source_range == "Lists!A2:A9"
    assert dropdown.values == ()


def test_parse_no_rule():
    assert parse_validation(None) is None


def _values(reasons):
    return SheetValues(
        outcomes={"pass": "Pass", "fail": "Fail", "needs_review": "Needs review"},
        reasons=reasons,
    )


OUTCOMES = Dropdown(kind="ONE_OF_LIST", values=("Pass", "Fail", "Needs review"))


def test_mapping_ok():
    reasons = Dropdown(kind="ONE_OF_LIST", values=("No attachment",))
    errors, warnings = check_mapping(_values({"no_attachment": "No attachment"}), OUTCOMES, reasons)
    assert errors == [] and warnings == []


def test_mapping_flags_value_not_in_dropdown_and_unmapped_codes():
    reasons = Dropdown(kind="ONE_OF_LIST", values=("No attachment",))
    errors, warnings = check_mapping(
        _values({"no_attachment": "No Attachment", "name_mismatch": None}), OUTCOMES, reasons
    )
    assert len(errors) == 1 and "No Attachment" in errors[0]
    assert len(warnings) == 1 and "name_mismatch" in warnings[0]


def test_mapping_fails_without_dropdown():
    errors, _ = check_mapping(_values({}), None, None)
    assert len(errors) == 2
