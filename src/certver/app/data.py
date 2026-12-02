"""Reads the tracker sheet into tables for the app.

The sheet stays the source of truth: `certver cohorts` builds it from Classroom (with the
overrides, merges and notes people keep there), and the app only reads it. So the app and
the sheet always show the same numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from certver import cohorts
from certver.sheet import cohort_sheet
from certver.sheet.schema import a1

DASHBOARD = "Dashboard"
NUMBER_COLUMNS = {
    "Learners",
    "Gigs",
    "Due",
    "Turned In",
    "Late",
    "Missing",
    "At Risk",
    "Watch",
    "On Track",
    "Milestone Eligible",
    "Milestone Payout (R)",
    "Gigs Assigned",
    "Milestones Earned (R)",
    "Participants",
    "Started",
    "Active",
    "Left",
    "Grade",
    "Max Points",
}


@dataclass
class Tracker:
    updated: str
    kpis: dict[str, str]
    learners: pd.DataFrame
    gigs: pd.DataFrame
    participants: pd.DataFrame
    classes: pd.DataFrame
    blocks: pd.DataFrame
    retention: pd.DataFrame
    milestones: dict[int, tuple[float, float]] = field(default_factory=dict)

    @property
    def active(self) -> pd.DataFrame:
        return self.learners[self.learners["Status"] == "Active"]


def to_number(value: str) -> float | None:
    """'79%' -> 0.79, '1,000' -> 1000.0, '' -> None."""
    text = str(value).strip().replace(",", "").replace("R", "").strip()
    if not text or text == "-":
        return None
    try:
        return float(text[:-1]) / 100 if text.endswith("%") else float(text)
    except ValueError:
        return None


def frame(rows: list[list[str]]) -> pd.DataFrame:
    """A tab (header row first) as a DataFrame, with % and count columns as numbers."""
    records = cohort_sheet.records(rows)
    df = pd.DataFrame(records, columns=rows[0] if rows else [])
    for col in df.columns:
        if col.endswith("%") or col in NUMBER_COLUMNS:
            df[col] = df[col].map(to_number)
    return df


def dashboard_table(rows: list[list[str]], first_header: str, second_header: str) -> pd.DataFrame:
    """The Dashboard table whose header starts with these two cells, up to the next blank row."""
    for start, row in enumerate(rows):
        if row[:2] == [first_header, second_header]:
            body = []
            for r in rows[start + 1 :]:
                if not any(c.strip() for c in r):
                    break
                body.append(r)
            return frame([row, *body])
    return pd.DataFrame()


def parse(tabs: dict[str, list[list[str]]]) -> Tracker:
    dash = tabs[DASHBOARD]
    updated = next((r[0] for r in dash if r and r[0].startswith("Updated")), "")
    blocks = dashboard_table(dash, "Cohort", "Block")
    if "Chart label" in blocks.columns:
        blocks = blocks.drop(columns="Chart label")
    kpis: dict[str, str] = {}
    for i, row in enumerate(dash[:-1]):
        if row[:2] == ["Active learners", "Gigs"]:
            kpis = dict(zip(row, dash[i + 1], strict=False))
            break
    return Tracker(
        updated=updated,
        kpis=kpis,
        learners=frame(tabs[cohort_sheet.LEARNERS]),
        gigs=frame(tabs[cohort_sheet.GIGS]),
        participants=frame(tabs[cohort_sheet.PARTICIPANTS]),
        classes=frame(tabs[cohort_sheet.CLASSES]),
        blocks=blocks,
        retention=dashboard_table(dash, "Cohort", "Started"),
        milestones=cohorts.parse_milestones(tabs.get(cohort_sheet.MILESTONES, [])),
    )


def load(svc, spreadsheet_id: str) -> Tracker:
    from certver.workspace import sheets

    names = [
        DASHBOARD,
        cohort_sheet.LEARNERS,
        cohort_sheet.GIGS,
        cohort_sheet.PARTICIPANTS,
        cohort_sheet.CLASSES,
        cohort_sheet.MILESTONES,
    ]
    values = sheets.batch_read_values(svc, spreadsheet_id, [a1(n, "A1:AZ") for n in names])
    return parse(dict(zip(names, values, strict=True)))


def follow_up_reason(row: pd.Series) -> str:
    """Why a learner needs a follow-up, in plain words."""
    parts = []
    missing = row.get("Missing") or 0
    if missing:
        parts.append(f"{int(missing)} missing")
    completion = row.get("Completion %")
    if completion is not None and not pd.isna(completion):
        parts.append(f"{completion:.0%} of due work turned in")
    late = row.get("Late") or 0
    if late:
        parts.append(f"{int(late)} late")
    return ", ".join(parts)


def only_cohorts(t: Tracker, allowed: set[str] | None) -> Tracker:
    """The tracker limited to some cohorts (a facilitator's view). None means everything."""
    if allowed is None:
        return t

    def keep(df: pd.DataFrame) -> pd.DataFrame:
        return df[df["Cohort"].isin(allowed)] if "Cohort" in df.columns else df

    return Tracker(
        updated=t.updated,
        kpis=kpis_for(keep(t.learners), keep(t.blocks), keep(t.gigs)),
        learners=keep(t.learners),
        gigs=keep(t.gigs),
        participants=keep(t.participants),
        classes=keep(t.classes),
        blocks=keep(t.blocks),
        retention=keep(t.retention),
        milestones=t.milestones,
    )


def kpis_for(learners: pd.DataFrame, blocks: pd.DataFrame, gigs: pd.DataFrame) -> dict[str, str]:
    """The Dashboard's headline numbers, worked out for a subset of cohorts."""
    active = learners[learners["Status"] == "Active"]
    due = blocks["Due"].sum()
    return {
        "Active learners": str(len(active)),
        "Gigs": str(len(gigs)),
        "Completion": f"{blocks['Turned In'].sum() / due:.0%}" if due else "–",
        "Late": str(int(blocks["Late"].sum())),
        "Missing": str(int(blocks["Missing"].sum())),
        "At risk": str(int((active["At-Risk Status"] == "At risk").sum())),
    }


def why(row: pd.Series, work: pd.DataFrame) -> str:
    """One line on where a learner stands: missing work by block, and when they last
    turned something in."""
    missing = work[work["Status"] == cohorts.MISSING]
    parts = []
    if len(missing):
        by_block = missing.groupby(missing["Block"].str.split(":").str[0]).size()
        parts.append(", ".join(f"{n} missing in {b}" for b, n in by_block.items()))
    else:
        parts.append("Nothing missing")
    last = row.get("Last Turned In")
    parts.append(f"last turned in {last}" if last else "nothing turned in yet")
    return "; ".join(parts) + "."


def payouts(t: Tracker) -> pd.DataFrame:
    """One row per learner and block marked Eligible, with the payment from the Milestones
    tab."""
    rows = []
    for _, r in t.learners.iterrows():
        for n in range(1, 5):
            if r.get(f"Block {n} Milestone") == cohorts.ELIGIBLE:
                amount = t.milestones.get(n, cohorts.DEFAULT_MILESTONES.get(n, (0, 1)))[0]
                rows.append(
                    {
                        "Learner Key": r["Learner Key"],
                        "Learner": r["Learner"],
                        "Cohort": r["Cohort"],
                        "Block": n,
                        "Amount (R)": amount,
                        "Learner Status": r["Status"],
                    }
                )
    cols = ["Learner Key", "Learner", "Cohort", "Block", "Amount (R)", "Learner Status"]
    return pd.DataFrame(rows, columns=cols)


def digest(t: Tracker, before: dict[str, dict], outcomes: dict[str, dict], days: int) -> list[dict]:
    """Per cohort: at-risk now, newly at risk and recovered since `before` (a learner
    snapshot from about `days` days ago), and at-risk learners with no follow-up logged."""
    out = []
    for cohort, group in t.active.groupby("Cohort", sort=True):
        now_risk = set(group.loc[group["At-Risk Status"] == "At risk", "Learner Key"])
        was_risk = {
            k for k, r in before.items() if r.get("cohort") == cohort and r.get("risk") == "At risk"
        }
        names = dict(zip(group["Learner Key"], group["Learner"], strict=True))
        out.append(
            {
                "Cohort": cohort,
                "At risk": len(now_risk),
                "Change": (len(now_risk) - len(was_risk)) if before else None,
                "New": sorted(names[k] for k in now_risk - was_risk) if before else [],
                "Recovered": sorted(names[k] for k in was_risk - now_risk if k in names),
                "Not contacted": sorted(names[k] for k in now_risk if k not in outcomes),
                "Days": days,
            }
        )
    return out


def digest_text(items: list[dict], updated: str) -> str:
    """The digest as plain text, ready to paste into an email or message."""
    lines = ["XA Tracker weekly summary", updated, ""]
    for d in items:
        change = ""
        if d["Change"] is not None:
            change = f" ({d['Change']:+d} in {d['Days']} days)" if d["Change"] else " (no change)"
        lines.append(f"{d['Cohort']}: {d['At risk']} at risk{change}")
        if d["New"]:
            lines.append("  Newly at risk: " + ", ".join(d["New"]))
        if d["Recovered"]:
            lines.append("  No longer at risk: " + ", ".join(d["Recovered"]))
        if d["Not contacted"]:
            lines.append("  No follow-up logged: " + ", ".join(d["Not contacted"]))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def set_learner_cell(svc, spreadsheet_id: str, key: str, column: str, value: str) -> bool:
    """Write one cell on the Learners tab, in the row for `key`. False if not found."""
    from certver.workspace import sheets

    table = sheets.read_values(svc, spreadsheet_id, a1(cohort_sheet.LEARNERS, "A1:AZ"))
    if not table or column not in table[0]:
        return False
    col = table[0].index(column)
    for i, row in enumerate(table[1:], start=2):
        if row and row[0] == key:
            letter = _letters(col)
            sheets.batch_write_values(
                svc, spreadsheet_id, [(a1(cohort_sheet.LEARNERS, f"{letter}{i}"), [[value]])]
            )
            return True
    return False


def _letters(index: int) -> str:
    out = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out
