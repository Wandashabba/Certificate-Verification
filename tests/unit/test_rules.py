from pathlib import Path

import pytest
from pydantic import ValidationError

from certver.rules import Rules, load_rules

RULES_FILE = Path(__file__).parents[2] / "config" / "rules.yaml"


def test_shipped_rules_file_loads():
    rules = load_rules(RULES_FILE)
    assert rules.selection.max_points == 100
    assert rules.grades.pass_ == 100
    assert rules.grades.fail == 0
    assert rules.tracker.first_data_row == 4
    assert set(rules.sheet_values.outcomes) == {"pass", "fail", "needs_review", "not_graded"}


def test_every_reason_code_has_a_comment_except_none():
    rules = load_rules(RULES_FILE)
    assert set(rules.sheet_values.reasons) <= set(rules.comments)


def test_unknown_keys_are_rejected():
    import yaml

    data = yaml.safe_load(RULES_FILE.read_text())
    data["selection"]["max_point"] = 50  # typo must not be silently ignored
    with pytest.raises(ValidationError):
        Rules.model_validate(data)
