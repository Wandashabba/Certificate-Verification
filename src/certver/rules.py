"""Schema and loader for `config/rules.yaml`."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

OutcomeCode = Literal["pass", "fail", "needs_review"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TrackerColumns(_Strict):
    date: str
    classroom: str
    course: str
    learner: str
    outcome: str
    reason: str
    notes: str
    key: str


class MyClassroomsConfig(_Strict):
    header_row: int
    classroom_header: str
    marker_header: str


class IssuesColumns(_Strict):
    date: str
    marker: str | None = None
    classroom: str
    course: str | None = None
    issue: str
    key: str


class TrackerConfig(_Strict):
    my_classrooms_tab: str
    my_classrooms: MyClassroomsConfig
    issues_tab: str
    runs_tab: str
    issues_first_data_row: int
    issues_columns: IssuesColumns
    marking_log_tab_match: str
    first_data_row: int
    columns: TrackerColumns


class SelectionConfig(_Strict):
    max_points: int
    skip_course_name_contains: list[str]
    skip_assignment_title_contains: list[str]


class SheetValues(_Strict):
    outcomes: dict[OutcomeCode, str]
    reasons: dict[str, str | None]


class Grades(_Strict):
    pass_: int = Field(alias="pass")
    fail: int
    auto_grade_and_return: bool


class Thresholds(_Strict):
    name_yes: int
    name_no: int
    course_yes: int
    course_no: int


class Rules(_Strict):
    tracker: TrackerConfig
    selection: SelectionConfig
    sheet_values: SheetValues
    grades: Grades
    comments: dict[str, str]
    thresholds: Thresholds
    course_aliases: dict[str, list[str]]


def load_rules(path: Path) -> Rules:
    with path.open(encoding="utf-8") as f:
        return Rules.model_validate(yaml.safe_load(f))
