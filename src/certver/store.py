"""The app's own records: daily history, follow-up outcomes, uploads, payouts, decisions and
an audit log. SQLite in the state folder (git-ignored: it holds learner names).

Classroom stays the source of truth for work and grades; this only keeps what Classroom
doesn't: what people did, and how the numbers looked on earlier days.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS block_history (
  day TEXT, cohort TEXT, block TEXT, learners INTEGER, due INTEGER, turned_in INTEGER,
  missing INTEGER, late INTEGER, at_risk INTEGER, watch INTEGER, on_track INTEGER,
  PRIMARY KEY (day, cohort, block));
CREATE TABLE IF NOT EXISTS learner_history (
  day TEXT, learner_key TEXT, cohort TEXT, status TEXT, completion REAL, missing INTEGER,
  risk TEXT, PRIMARY KEY (day, learner_key));
CREATE TABLE IF NOT EXISTS outcomes (
  id INTEGER PRIMARY KEY, learner_key TEXT, at TEXT, by TEXT, kind TEXT, note TEXT,
  next_step TEXT);
CREATE INDEX IF NOT EXISTS outcomes_key ON outcomes (learner_key, at);
CREATE TABLE IF NOT EXISTS uploads (
  id INTEGER PRIMARY KEY, name TEXT, at TEXT, by TEXT, status TEXT, reviewed_by TEXT,
  reviewed_at TEXT, mapping TEXT, row_count INTEGER);
CREATE TABLE IF NOT EXISTS upload_rows (
  upload_id INTEGER, row_no INTEGER, learner TEXT, cohort TEXT, match TEXT,
  learner_key TEXT, data TEXT, PRIMARY KEY (upload_id, row_no));
CREATE TABLE IF NOT EXISTS payouts (
  learner_key TEXT, block INTEGER, amount REAL, paid_at TEXT, by TEXT,
  PRIMARY KEY (learner_key, block));
CREATE TABLE IF NOT EXISTS decisions (
  learner_key TEXT PRIMARY KEY, decision TEXT, at TEXT, by TEXT);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY, at TEXT, who TEXT, action TEXT, detail TEXT);
"""

OUTCOME_KINDS = ("Called", "Messaged", "Met", "Emailed", "No answer", "Other")
UPLOAD_STATUSES = ("Not verified", "Approved", "Rejected")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def _rows(self, sql: str, args: Iterable = ()) -> list[dict]:
        with closing(self.db.execute(sql, tuple(args))) as cur:
            return [dict(r) for r in cur.fetchall()]

    # ------------------------------------------------------------ history
    def save_snapshot(self, day: date, blocks: list[dict], learners: list[dict]) -> None:
        """One snapshot per day; a later refresh on the same day replaces it."""
        d = day.isoformat()
        with self.db:
            self.db.execute("DELETE FROM block_history WHERE day = ?", (d,))
            self.db.execute("DELETE FROM learner_history WHERE day = ?", (d,))
            self.db.executemany(
                "INSERT INTO block_history VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        d,
                        b["Cohort"],
                        b["Block"],
                        b.get("Learners"),
                        b.get("Due"),
                        b.get("Turned In"),
                        b.get("Missing"),
                        b.get("Late"),
                        b.get("At Risk"),
                        b.get("Watch"),
                        b.get("On Track"),
                    )
                    for b in blocks
                ],
            )
            self.db.executemany(
                "INSERT INTO learner_history VALUES (?,?,?,?,?,?,?)",
                [
                    (
                        d,
                        r["Learner Key"],
                        r["Cohort"],
                        r.get("Status"),
                        r.get("Completion %"),
                        r.get("Missing"),
                        r.get("At-Risk Status"),
                    )
                    for r in learners
                ],
            )

    def days(self) -> list[str]:
        return [r["day"] for r in self._rows("SELECT DISTINCT day FROM block_history ORDER BY day")]

    def overall_history(self) -> list[dict]:
        """Per day: completion of due work, missing and at-risk across all cohorts."""
        return self._rows(
            "SELECT b.day, SUM(b.turned_in) * 1.0 / NULLIF(SUM(b.due), 0) AS completion, "
            "SUM(b.missing) AS missing, "
            "(SELECT COUNT(*) FROM learner_history l WHERE l.day = b.day "
            " AND l.status = 'Active' AND l.risk = 'At risk') AS at_risk "
            "FROM block_history b GROUP BY b.day ORDER BY b.day"
        )

    def cohort_history(self) -> list[dict]:
        return self._rows(
            "SELECT day, cohort, SUM(turned_in) * 1.0 / NULLIF(SUM(due), 0) AS completion "
            "FROM block_history GROUP BY day, cohort ORDER BY day"
        )

    def learner_history(self, key: str) -> list[dict]:
        return self._rows(
            "SELECT day, completion, missing, risk FROM learner_history WHERE learner_key = ? "
            "ORDER BY day",
            (key,),
        )

    def learners_on(self, day: str) -> dict[str, dict]:
        rows = self._rows("SELECT * FROM learner_history WHERE day = ?", (day,))
        return {r["learner_key"]: r for r in rows}

    # ------------------------------------------------------------ outcomes
    def add_outcome(
        self, key: str, by: str, kind: str, note: str = "", next_step: str = ""
    ) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO outcomes (learner_key, at, by, kind, note, next_step) "
                "VALUES (?,?,?,?,?,?)",
                (key, _now(), by, kind, note.strip(), next_step.strip()),
            )
        self.log(by, "follow-up", f"{kind}: {key}")

    def outcomes(self, key: str) -> list[dict]:
        return self._rows(
            "SELECT * FROM outcomes WHERE learner_key = ? ORDER BY at DESC, id DESC", (key,)
        )

    def latest_outcomes(self) -> dict[str, dict]:
        rows = self._rows(
            "SELECT o.* FROM outcomes o JOIN (SELECT learner_key, MAX(id) AS id FROM outcomes "
            "GROUP BY learner_key) m ON o.id = m.id"
        )
        return {r["learner_key"]: r for r in rows}

    # ------------------------------------------------------------ uploads
    def save_upload(self, name: str, by: str, mapping: dict, rows: list[dict]) -> int:
        """rows: Learner, Cohort, Match, Learner Key, plus the mapped fields as `data`."""
        with self.db:
            cur = self.db.execute(
                "INSERT INTO uploads (name, at, by, status, mapping, row_count) "
                "VALUES (?,?,?,?,?,?)",
                (name, _now(), by, "Not verified", json.dumps(mapping), len(rows)),
            )
            uid = cur.lastrowid
            self.db.executemany(
                "INSERT INTO upload_rows VALUES (?,?,?,?,?,?,?)",
                [
                    (
                        uid,
                        i,
                        r.get("Learner", ""),
                        r.get("Cohort", ""),
                        r.get("Match", ""),
                        r.get("Learner Key", ""),
                        json.dumps(r.get("data", {})),
                    )
                    for i, r in enumerate(rows)
                ],
            )
        self.log(by, "upload saved", f"{name} ({len(rows)} rows)")
        return int(uid)

    def uploads(self) -> list[dict]:
        return self._rows("SELECT * FROM uploads ORDER BY id DESC")

    def upload_rows(self, upload_id: int) -> list[dict]:
        rows = self._rows(
            "SELECT * FROM upload_rows WHERE upload_id = ? ORDER BY row_no", (upload_id,)
        )
        for r in rows:
            r["data"] = json.loads(r["data"] or "{}")
        return rows

    def review_upload(self, upload_id: int, status: str, by: str) -> None:
        if status not in UPLOAD_STATUSES:
            raise ValueError(status)
        with self.db:
            self.db.execute(
                "UPDATE uploads SET status = ?, reviewed_by = ?, reviewed_at = ? WHERE id = ?",
                (status, by, _now(), upload_id),
            )
        self.log(by, f"upload {status.lower()}", str(upload_id))

    def delete_upload(self, upload_id: int, by: str) -> None:
        with self.db:
            self.db.execute("DELETE FROM upload_rows WHERE upload_id = ?", (upload_id,))
            self.db.execute("DELETE FROM uploads WHERE id = ?", (upload_id,))
        self.log(by, "upload deleted", str(upload_id))

    def approved_rows_for(self, key: str) -> list[dict]:
        rows = self._rows(
            "SELECT r.*, u.name, u.reviewed_by, u.reviewed_at FROM upload_rows r "
            "JOIN uploads u ON u.id = r.upload_id "
            "WHERE u.status = 'Approved' AND r.learner_key = ? AND r.match = 'Found'",
            (key,),
        )
        for r in rows:
            r["data"] = json.loads(r["data"] or "{}")
        return rows

    # ------------------------------------------------------------ payouts
    def paid(self) -> dict[tuple[str, int], dict]:
        return {(r["learner_key"], r["block"]): r for r in self._rows("SELECT * FROM payouts")}

    def set_paid(self, key: str, block: int, amount: float, paid: bool, by: str) -> None:
        with self.db:
            if paid:
                self.db.execute(
                    "INSERT OR REPLACE INTO payouts VALUES (?,?,?,?,?)",
                    (key, block, amount, _now(), by),
                )
            else:
                self.db.execute(
                    "DELETE FROM payouts WHERE learner_key = ? AND block = ?", (key, block)
                )
        self.log(by, "payout paid" if paid else "payout unmarked", f"{key} block {block}")

    # ------------------------------------------------------------ decisions and audit
    def decide(self, key: str, decision: str, by: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO decisions VALUES (?,?,?,?)", (key, decision, _now(), by)
            )
        self.log(by, "data fix", f"{key}: {decision}")

    def decisions(self) -> dict[str, dict]:
        return {r["learner_key"]: r for r in self._rows("SELECT * FROM decisions")}

    def log(self, who: str, action: str, detail: str = "") -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO audit (at, who, action, detail) VALUES (?,?,?,?)",
                (_now(), who, action, detail),
            )

    def audit(self, limit: int = 200) -> list[dict]:
        return self._rows("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))


def open_store(settings, svc=None):
    """The configured store: SQLite on this computer, or hidden sheet tabs when hosted."""
    if settings.app_store == "sheet":
        from certver.sheet_store import GoogleTabs, SheetStore

        if svc is None or not settings.cohort_spreadsheet_id:
            raise ValueError("APP_STORE=sheet needs the tracker sheet and a Sheets service")
        return SheetStore(GoogleTabs(svc, settings.cohort_spreadsheet_id))
    return Store(settings.app_db)
