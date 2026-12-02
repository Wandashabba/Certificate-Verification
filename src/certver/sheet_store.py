"""The app's records kept in hidden tabs of the tracker sheet, for hosting without a paid
database. Same methods as `store.Store`; pick it with APP_STORE=sheet.

The tracker refresh only rewrites its own tabs, so these tabs are never touched by it.
Everyone who can open the sheet can unhide them; they hold the same learner names as the
rest of the sheet, plus follow-up notes.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Protocol

from certver.store import UPLOAD_STATUSES

TABLES: dict[str, tuple[str, ...]] = {
    "App · Block History": (
        "day",
        "cohort",
        "block",
        "learners",
        "due",
        "turned_in",
        "missing",
        "late",
        "at_risk",
        "watch",
        "on_track",
    ),
    "App · Learner History": (
        "day",
        "learner_key",
        "cohort",
        "status",
        "completion",
        "missing",
        "risk",
    ),
    "App · Follow-ups": ("id", "learner_key", "at", "by", "kind", "note", "next_step"),
    "App · Uploads": (
        "id",
        "name",
        "at",
        "by",
        "status",
        "reviewed_by",
        "reviewed_at",
        "mapping",
        "row_count",
    ),
    "App · Upload Rows": (
        "upload_id",
        "row_no",
        "learner",
        "cohort",
        "match",
        "learner_key",
        "data",
    ),
    "App · Payouts": ("learner_key", "block", "amount", "paid_at", "by"),
    "App · Decisions": ("learner_key", "decision", "at", "by"),
    "App · Activity": ("id", "at", "who", "action", "detail"),
}
BLOCKS, LEARNERS, OUTCOMES, UPLOADS, UPLOAD_ROWS, PAYOUTS, DECISIONS, AUDIT = TABLES
NUMBERS = {
    "learners",
    "due",
    "turned_in",
    "missing",
    "late",
    "at_risk",
    "watch",
    "on_track",
    "id",
    "row_count",
    "upload_id",
    "row_no",
    "block",
}
FLOATS = {"completion", "amount"}


class Tabs(Protocol):
    def ensure(self, tables: dict[str, tuple[str, ...]]) -> None: ...
    def read(self, tab: str) -> list[list[str]]: ...
    def write(self, tab: str, rows: list[list]) -> None: ...  # header + rows, replaces all
    def append(self, tab: str, rows: list[list]) -> None: ...


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _cell(v):
    return "" if v is None else v


def _parse(col: str, v: str):
    if v == "" or v is None:
        return None
    if col in NUMBERS:
        try:
            return int(float(v))
        except ValueError:
            return v
    if col in FLOATS:
        try:
            return float(v)
        except ValueError:
            return None
    return v


class SheetStore:
    def __init__(self, tabs: Tabs) -> None:
        self.tabs = tabs
        self.tabs.ensure(TABLES)
        self._cache: dict[str, list[dict]] = {}

    def close(self) -> None:
        pass

    # ------------------------------------------------------------ table access
    def _all(self, tab: str) -> list[dict]:
        if tab not in self._cache:
            cols = TABLES[tab]
            rows = self.tabs.read(tab)[1:]
            self._cache[tab] = [
                {c: _parse(c, r[i] if i < len(r) else "") for i, c in enumerate(cols)}
                for r in rows
                if any(str(x).strip() for x in r)
            ]
        return [dict(r) for r in self._cache[tab]]

    def _save(self, tab: str, rows: list[dict]) -> None:
        cols = TABLES[tab]
        self.tabs.write(tab, [list(cols), *[[_cell(r.get(c)) for c in cols] for r in rows]])
        self._cache[tab] = [dict(r) for r in rows]

    def _add(self, tab: str, rows: list[dict]) -> None:
        cols = TABLES[tab]
        current = self._all(tab)
        self.tabs.append(tab, [[_cell(r.get(c)) for c in cols] for r in rows])
        self._cache[tab] = current + [dict(r) for r in rows]

    def _next_id(self, tab: str) -> int:
        return max((r["id"] or 0 for r in self._all(tab)), default=0) + 1

    # ------------------------------------------------------------ history
    def save_snapshot(self, day: date, blocks: list[dict], learners: list[dict]) -> None:
        d = day.isoformat()
        b = [r for r in self._all(BLOCKS) if r["day"] != d] + [
            {
                "day": d,
                "cohort": x["Cohort"],
                "block": x["Block"],
                "learners": x.get("Learners"),
                "due": x.get("Due"),
                "turned_in": x.get("Turned In"),
                "missing": x.get("Missing"),
                "late": x.get("Late"),
                "at_risk": x.get("At Risk"),
                "watch": x.get("Watch"),
                "on_track": x.get("On Track"),
            }
            for x in blocks
        ]
        lrn = [r for r in self._all(LEARNERS) if r["day"] != d] + [
            {
                "day": d,
                "learner_key": x["Learner Key"],
                "cohort": x["Cohort"],
                "status": x.get("Status"),
                "completion": x.get("Completion %"),
                "missing": x.get("Missing"),
                "risk": x.get("At-Risk Status"),
            }
            for x in learners
        ]
        self._save(BLOCKS, b)
        self._save(LEARNERS, lrn)

    def days(self) -> list[str]:
        return sorted({r["day"] for r in self._all(BLOCKS)})

    def overall_history(self) -> list[dict]:
        out = []
        learners = self._all(LEARNERS)
        for d in self.days():
            rows = [r for r in self._all(BLOCKS) if r["day"] == d]
            due = sum(r["due"] or 0 for r in rows)
            out.append(
                {
                    "day": d,
                    "completion": sum(r["turned_in"] or 0 for r in rows) / due if due else None,
                    "missing": sum(r["missing"] or 0 for r in rows),
                    "at_risk": sum(
                        1
                        for r in learners
                        if r["day"] == d and r["status"] == "Active" and r["risk"] == "At risk"
                    ),
                }
            )
        return out

    def cohort_history(self) -> list[dict]:
        groups: dict[tuple[str, str], list[dict]] = {}
        for r in self._all(BLOCKS):
            groups.setdefault((r["day"], r["cohort"]), []).append(r)
        out = []
        for (d, c), rows in sorted(groups.items()):
            due = sum(r["due"] or 0 for r in rows)
            done = sum(r["turned_in"] or 0 for r in rows)
            out.append({"day": d, "cohort": c, "completion": done / due if due else None})
        return out

    def learner_history(self, key: str) -> list[dict]:
        rows = [r for r in self._all(LEARNERS) if r["learner_key"] == key]
        return [
            {k: r[k] for k in ("day", "completion", "missing", "risk")}
            for r in sorted(rows, key=lambda r: r["day"])
        ]

    def learners_on(self, day: str) -> dict[str, dict]:
        return {r["learner_key"]: r for r in self._all(LEARNERS) if r["day"] == day}

    # ------------------------------------------------------------ outcomes
    def add_outcome(
        self, key: str, by: str, kind: str, note: str = "", next_step: str = ""
    ) -> None:
        self._add(
            OUTCOMES,
            [
                {
                    "id": self._next_id(OUTCOMES),
                    "learner_key": key,
                    "at": _now(),
                    "by": by,
                    "kind": kind,
                    "note": note.strip(),
                    "next_step": next_step.strip(),
                }
            ],
        )
        self.log(by, "follow-up", f"{kind}: {key}")

    def outcomes(self, key: str) -> list[dict]:
        rows = [r for r in self._all(OUTCOMES) if r["learner_key"] == key]
        return sorted(rows, key=lambda r: (r["at"], r["id"]), reverse=True)

    def latest_outcomes(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for r in sorted(self._all(OUTCOMES), key=lambda r: r["id"]):
            out[r["learner_key"]] = r
        return out

    # ------------------------------------------------------------ uploads
    def save_upload(self, name: str, by: str, mapping: dict, rows: list[dict]) -> int:
        uid = self._next_id(UPLOADS)
        self._add(
            UPLOADS,
            [
                {
                    "id": uid,
                    "name": name,
                    "at": _now(),
                    "by": by,
                    "status": "Not verified",
                    "reviewed_by": "",
                    "reviewed_at": "",
                    "mapping": json.dumps(mapping),
                    "row_count": len(rows),
                }
            ],
        )
        self._add(
            UPLOAD_ROWS,
            [
                {
                    "upload_id": uid,
                    "row_no": i,
                    "learner": r.get("Learner", ""),
                    "cohort": r.get("Cohort", ""),
                    "match": r.get("Match", ""),
                    "learner_key": r.get("Learner Key", ""),
                    "data": json.dumps(r.get("data", {})),
                }
                for i, r in enumerate(rows)
            ],
        )
        self.log(by, "upload saved", f"{name} ({len(rows)} rows)")
        return uid

    def uploads(self) -> list[dict]:
        return sorted(self._all(UPLOADS), key=lambda r: r["id"], reverse=True)

    def upload_rows(self, upload_id: int) -> list[dict]:
        rows = [r for r in self._all(UPLOAD_ROWS) if r["upload_id"] == upload_id]
        for r in rows:
            r["data"] = json.loads(r["data"] or "{}")
        return sorted(rows, key=lambda r: r["row_no"])

    def review_upload(self, upload_id: int, status: str, by: str) -> None:
        if status not in UPLOAD_STATUSES:
            raise ValueError(status)
        rows = self._all(UPLOADS)
        for r in rows:
            if r["id"] == upload_id:
                r.update(status=status, reviewed_by=by, reviewed_at=_now())
        self._save(UPLOADS, rows)
        self.log(by, f"upload {status.lower()}", str(upload_id))

    def delete_upload(self, upload_id: int, by: str) -> None:
        self._save(UPLOAD_ROWS, [r for r in self._all(UPLOAD_ROWS) if r["upload_id"] != upload_id])
        self._save(UPLOADS, [r for r in self._all(UPLOADS) if r["id"] != upload_id])
        self.log(by, "upload deleted", str(upload_id))

    def approved_rows_for(self, key: str) -> list[dict]:
        ups = {u["id"]: u for u in self._all(UPLOADS) if u["status"] == "Approved"}
        out = []
        for r in self._all(UPLOAD_ROWS):
            u = ups.get(r["upload_id"])
            if u and r["learner_key"] == key and r["match"] == "Found":
                out.append(
                    {
                        **r,
                        "data": json.loads(r["data"] or "{}"),
                        "name": u["name"],
                        "reviewed_by": u["reviewed_by"],
                        "reviewed_at": u["reviewed_at"],
                    }
                )
        return out

    # ------------------------------------------------------------ payouts
    def paid(self) -> dict[tuple[str, int], dict]:
        return {(r["learner_key"], r["block"]): r for r in self._all(PAYOUTS)}

    def set_paid(self, key: str, block: int, amount: float, paid: bool, by: str) -> None:
        rows = [r for r in self._all(PAYOUTS) if (r["learner_key"], r["block"]) != (key, block)]
        if paid:
            rows.append(
                {"learner_key": key, "block": block, "amount": amount, "paid_at": _now(), "by": by}
            )
        self._save(PAYOUTS, rows)
        self.log(by, "payout paid" if paid else "payout unmarked", f"{key} block {block}")

    # ------------------------------------------------------------ decisions and audit
    def decide(self, key: str, decision: str, by: str) -> None:
        rows = [r for r in self._all(DECISIONS) if r["learner_key"] != key]
        rows.append({"learner_key": key, "decision": decision, "at": _now(), "by": by})
        self._save(DECISIONS, rows)
        self.log(by, "data fix", f"{key}: {decision}")

    def decisions(self) -> dict[str, dict]:
        return {r["learner_key"]: r for r in self._all(DECISIONS)}

    def log(self, who: str, action: str, detail: str = "") -> None:
        self._add(
            AUDIT,
            [
                {
                    "id": self._next_id(AUDIT),
                    "at": _now(),
                    "who": who,
                    "action": action,
                    "detail": detail,
                }
            ],
        )

    def audit(self, limit: int = 200) -> list[dict]:
        return sorted(self._all(AUDIT), key=lambda r: r["id"], reverse=True)[:limit]


class GoogleTabs:
    """Hidden tabs in a Google Sheet."""

    def __init__(self, svc, spreadsheet_id: str) -> None:
        self.svc = svc
        self.sid = spreadsheet_id
        self.ids: dict[str, int] = {}

    def ensure(self, tables: dict[str, tuple[str, ...]]) -> None:
        from certver.workspace import sheets
        from certver.workspace.retry import execute

        def titles() -> dict[str, int]:
            meta = execute(
                self.svc.spreadsheets().get(
                    spreadsheetId=self.sid, fields="sheets.properties(title,sheetId)"
                )
            )
            return {
                s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])
            }

        self.ids = titles()
        missing = [t for t in tables if t not in self.ids]
        if not missing:
            return
        sheets.batch_update(
            self.svc,
            self.sid,
            [{"addSheet": {"properties": {"title": t, "hidden": True}}} for t in missing],
        )
        self.ids = titles()
        sheets.batch_write_values(
            self.svc, self.sid, [(self._a1(t, "A1"), [list(tables[t])]) for t in missing]
        )

    @staticmethod
    def _a1(tab: str, cells: str) -> str:
        return "'" + tab.replace("'", "''") + "'!" + cells

    def read(self, tab: str) -> list[list[str]]:
        from certver.workspace import sheets

        return sheets.read_values(self.svc, self.sid, self._a1(tab, "A1:Z"))

    def write(self, tab: str, rows: list[list]) -> None:
        from certver.workspace import sheets
        from certver.workspace.retry import execute

        # A sheet only takes as many rows as its grid has; make room first.
        sheets.set_row_count(self.svc, self.sid, self.ids[tab], max(len(rows) + 100, 1000))
        sheets.clear_ranges(self.svc, self.sid, [self._a1(tab, "A1:Z")])
        execute(
            self.svc.spreadsheets()
            .values()
            .update(
                spreadsheetId=self.sid,
                range=self._a1(tab, "A1"),
                valueInputOption="RAW",
                body={"values": rows},
            )
        )

    def append(self, tab: str, rows: list[list]) -> None:
        from certver.workspace.retry import execute

        execute(
            self.svc.spreadsheets()
            .values()
            .append(
                spreadsheetId=self.sid,
                range=self._a1(tab, "A1"),
                valueInputOption="RAW",
                insertDataOption="INSERT_ROWS",
                body={"values": rows},
            )
        )
