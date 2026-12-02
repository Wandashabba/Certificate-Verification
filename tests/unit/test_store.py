from datetime import date

import pandas as pd
import pytest

from certver.app import access, data
from certver.sheet_store import SheetStore
from certver.store import Store


class FakeTabs:
    """Sheet tabs in memory; values come back as strings, like the Sheets API."""

    def __init__(self):
        self.data: dict[str, list[list[str]]] = {}

    def ensure(self, tables):
        for t, cols in tables.items():
            self.data.setdefault(t, [list(cols)])

    def read(self, tab):
        return [list(r) for r in self.data[tab]]

    def write(self, tab, rows):
        self.data[tab] = [[str(c) for c in r] for r in rows]

    def append(self, tab, rows):
        self.data[tab] += [[str(c) for c in r] for r in rows]


@pytest.fixture(params=["sqlite", "sheet"])
def kind(request):
    return request.param


@pytest.fixture
def make(kind):
    if kind == "sqlite":
        return lambda: Store(":memory:")
    tabs = FakeTabs()
    return lambda: SheetStore(tabs)


BLOCKS = [
    {
        "Cohort": "C",
        "Block": "Block 1",
        "Learners": 2,
        "Due": 10,
        "Turned In": 8,
        "Missing": 2,
        "Late": 1,
        "At Risk": 1,
        "Watch": 0,
        "On Track": 1,
    }
]
LEARNERS = [
    {
        "Learner Key": "Ann · C",
        "Cohort": "C",
        "Status": "Active",
        "Completion %": 1.0,
        "Missing": 0,
        "At-Risk Status": "On track",
    },
    {
        "Learner Key": "Ben · C",
        "Cohort": "C",
        "Status": "Active",
        "Completion %": 0.5,
        "Missing": 2,
        "At-Risk Status": "At risk",
    },
]


def test_one_snapshot_per_day_and_history(make):
    s = make()
    s.save_snapshot(date(2026, 12, 1), BLOCKS, LEARNERS)
    s.save_snapshot(date(2026, 12, 1), BLOCKS, LEARNERS)  # same day replaces
    s.save_snapshot(date(2026, 12, 8), [{**BLOCKS[0], "Turned In": 9}], LEARNERS)
    assert s.days() == ["2026-12-01", "2026-12-08"]
    h = s.overall_history()
    assert [round(r["completion"], 2) for r in h] == [0.8, 0.9]
    assert h[0]["at_risk"] == 1
    assert len(s.learner_history("Ben · C")) == 2
    assert s.learners_on("2026-12-01")["Ben · C"]["risk"] == "At risk"


def test_outcomes_latest_per_learner_and_audit(make):
    s = make()
    s.add_outcome("Ben · C", "Me", "Called", "No answer first", "")
    s.add_outcome("Ben · C", "Me", "Messaged", "Sent WhatsApp", "Call Friday")
    assert s.latest_outcomes()["Ben · C"]["kind"] == "Messaged"
    assert [o["kind"] for o in s.outcomes("Ben · C")] == ["Messaged", "Called"]
    assert s.audit()[0]["action"] == "follow-up"


def test_uploads_need_approval_before_showing(make):
    s = make()
    uid = s.save_upload(
        "june.xlsx",
        "Me",
        {"Learner": "Name"},
        [
            {
                "Learner": "Ben",
                "Cohort": "C",
                "Match": "Found",
                "Learner Key": "Ben · C",
                "data": {"Learner": "Ben", "Grade": "70"},
            },
            {"Learner": "Zed", "Cohort": "C", "Match": "Not found", "Learner Key": "", "data": {}},
        ],
    )
    assert s.uploads()[0]["status"] == "Not verified"
    assert s.approved_rows_for("Ben · C") == []
    s.review_upload(uid, "Approved", "Boss")
    rows = s.approved_rows_for("Ben · C")
    assert rows[0]["data"]["Grade"] == "70" and rows[0]["reviewed_by"] == "Boss"
    s.delete_upload(uid, "Boss")
    assert s.uploads() == []


def test_payouts_marked_paid_and_unmarked(make):
    s = make()
    s.set_paid("Ann · C", 1, 2000, True, "Me")
    assert ("Ann · C", 1) in s.paid()
    s.set_paid("Ann · C", 1, 2000, False, "Me")
    assert s.paid() == {}


def _tracker():
    learners = pd.DataFrame(
        [
            {
                "Learner Key": "Ann · C",
                "Learner": "Ann",
                "Cohort": "C",
                "Status": "Active",
                "At-Risk Status": "On track",
                "Block 1 Milestone": "Eligible",
                "Block 2 Milestone": "Not yet",
                "Block 3 Milestone": "",
                "Block 4 Milestone": "",
            },
            {
                "Learner Key": "Ben · C",
                "Learner": "Ben",
                "Cohort": "C",
                "Status": "Active",
                "At-Risk Status": "At risk",
                "Block 1 Milestone": "Eligible",
                "Block 2 Milestone": "Eligible",
                "Block 3 Milestone": "",
                "Block 4 Milestone": "",
            },
            {
                "Learner Key": "Cee · D",
                "Learner": "Cee",
                "Cohort": "D",
                "Status": "Active",
                "At-Risk Status": "At risk",
                "Block 1 Milestone": "",
                "Block 2 Milestone": "",
                "Block 3 Milestone": "",
                "Block 4 Milestone": "",
            },
        ]
    )
    blocks = pd.DataFrame(
        [
            {"Cohort": "C", "Block": "Block 1", "Due": 10, "Turned In": 8, "Late": 1, "Missing": 2},
            {"Cohort": "D", "Block": "Block 1", "Due": 10, "Turned In": 2, "Late": 0, "Missing": 8},
        ]
    )
    empty = pd.DataFrame({"Cohort": []})
    return data.Tracker(
        "Updated today",
        {},
        learners,
        empty,
        empty,
        empty,
        blocks,
        empty,
        {1: (2000, 1.0), 2: (1000, 1.0)},
    )


def test_payouts_use_milestone_amounts():
    p = data.payouts(_tracker())
    assert list(zip(p["Learner"], p["Block"], p["Amount (R)"], strict=True)) == [
        ("Ann", 1, 2000),
        ("Ben", 1, 2000),
        ("Ben", 2, 1000),
    ]


def test_facilitator_sees_only_their_cohorts_with_their_own_totals():
    t = data.only_cohorts(_tracker(), frozenset({"C"}))
    assert set(t.learners["Cohort"]) == {"C"}
    assert t.kpis["Active learners"] == "2" and t.kpis["Completion"] == "80%"
    assert t.kpis["At risk"] == "1"
    assert data.only_cohorts(_tracker(), None).learners.shape[0] == 3


def test_digest_new_recovered_and_not_contacted():
    before = {
        "Ann · C": {"cohort": "C", "risk": "At risk"},
        "Ben · C": {"cohort": "C", "risk": "On track"},
    }
    items = data.digest(_tracker(), before, {}, 7)
    c = next(d for d in items if d["Cohort"] == "C")
    assert (c["At risk"], c["Change"], c["New"], c["Recovered"]) == (1, 0, ["Ben"], ["Ann"])
    assert c["Not contacted"] == ["Ben"]
    text = data.digest_text(items, "Updated today")
    assert "C: 1 at risk (no change)" in text and "Newly at risk: Ben" in text


def test_why_line():
    work = pd.DataFrame(
        {
            "Status": ["Missing", "Missing", "Turned in"],
            "Block": ["Block 2: X", "Block 2: X", "Block 1: Y"],
        }
    )
    row = pd.Series({"Last Turned In": "16 Nov 2026"})
    assert data.why(row, work) == "2 missing in Block 2; last turned in 16 Nov 2026."


def test_column_letters():
    assert [data._letters(i) for i in (0, 25, 26, 27)] == ["A", "Z", "AA", "AB"]


def test_access_roles():
    rules = {"coordinators": ["Boss@umuzi.org"], "facilitators": {"fac@umuzi.org": ["C"]}}
    assert access.resolve("boss@umuzi.org", "", rules, "umuzi.org").can_edit
    fac = access.resolve("fac@umuzi.org", "Fac", rules, "umuzi.org")
    assert fac.cohorts == frozenset({"C"}) and not fac.can_edit
    assert access.resolve("someone@umuzi.org", "", rules, "umuzi.org") is None
    assert access.resolve("boss@gmail.com", "", rules, "umuzi.org") is None


def test_sheet_store_reads_back_what_it_wrote():
    tabs = FakeTabs()
    SheetStore(tabs).add_outcome("Ben · C", "Me", "Called", "hello")
    fresh = SheetStore(tabs)  # a restart: nothing cached
    assert fresh.latest_outcomes()["Ben · C"]["note"] == "hello"
    fresh.save_snapshot(date(2026, 12, 1), BLOCKS, LEARNERS)
    again = SheetStore(tabs)
    assert again.learners_on("2026-12-01")["Ben · C"]["completion"] == 0.5
    assert again.overall_history()[0]["completion"] == 0.8


def test_access_from_sheet_rows_and_merge():
    rows = [
        ["Email", "Role", "Cohorts"],
        ["A@umuzi.org", "Coordinator", ""],
        ["f@umuzi.org", "Facilitator", "C; D"],
        ["", "", ""],
    ]
    rules = access.merge({"coordinators": ["boss@umuzi.org"]}, access.rules_from_rows(rows))
    assert access.resolve("a@umuzi.org", "", rules, "umuzi.org").can_edit
    assert access.resolve("boss@umuzi.org", "", rules, "umuzi.org").can_edit
    assert access.resolve("f@umuzi.org", "", rules, "umuzi.org").cohorts == frozenset({"C", "D"})
