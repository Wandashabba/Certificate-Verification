"""Experience Accelerator cohort report (`certver cohorts`): gigs, participants, learners.

Pure: built from Classroom data the CLI fetches, plus settings people keep in the tracker
sheet (class overrides, work types, merged accounts, milestone rules). One Classroom class is
one cohort's block, e.g. "XA-Sep26 TCX| XB2 | Umuzi Practice Gigs -28.09.2026" -> cohort
"XA Sep 2026 TCX", Block 2. Read-only on Classroom.
"""

import re
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from statistics import mean
from zoneinfo import ZoneInfo

from rapidfuzz import fuzz

BLOCK_NAMES = {
    1: "Setting Up for Success",
    2: "Umuzi Practice Gigs",
    3: "Social Gigs",
    4: "Experience Gigs",
    5: "Launch Lab",
}
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
GRADED_WORK = {"ASSIGNMENT", "SHORT_ANSWER_QUESTION", "MULTIPLE_CHOICE_QUESTION"}
# Partner names that appear in gig titles; anything else is an internal Umuzi gig.
CLIENTS = (
    "AGEC",
    "CommandHub",
    "IBM",
    "Accenture",
    "Coderbyte",
    "SA Youth",
    "Yoma",
    "Allan Gray",
    "Naspers",
    "Taxtim",
    "Tacit",
    "BeGreen",
    "Flo Career",
)

# Seeds the Classes tab's override for a class whose name says another cohort. Confirmed
# 2026-11-12: all 68 learners in "XA-Sept26 - TCX2 | XB4" are in the TCX classes.
COHORT_ALIASES = {"XA Sep 2026 TCX2": "XA Sep 2026 TCX"}
# A gig with no due date counts as due once it has been up this long.
NO_DUE_DATE_GRACE = timedelta(days=14)

# At-risk thresholds (learners): see the How to read tab in the sheet.
RISK_MISSING = 3
RISK_COMPLETION = 0.6
WATCH_COMPLETION = 0.8

DONE = "Turned in"
RETURNED = "Returned"
MISSING = "Missing"
NOT_SUBMITTED = "Not submitted"
OPEN = "Assigned (not due yet)"

# Work types (#3). First match wins; people can change any row in the Gig Register.
WORK_TYPES = ("Gig", "Learning", "Admin", "Survey")
ADMIN_WORDS = (
    "affidavit",
    "id copy",
    "certified",
    "eea1",
    "agreement",
    "nda",
    "bursary",
    "declaration",
    "logbook",
    "matric",
    "signed",
    "qualification",
    "sign-on",
    "register",
    "absence",
    "contract",
    "criminal record",
    "assessor",
)
SURVEY_WORDS = ("survey", "feedback", "check in", "check-in", "how is", "how are you")
GIG_WORDS = ("gig", "portfolio of evidence", "project report", "final report")

# Milestone payments from the XA addendum ("satisfactory completion of all Block N
# activities"). People can change them on the Milestones tab.
DEFAULT_MILESTONES = {1: (2000, 1.0), 2: (1000, 1.0), 3: (1500, 1.0), 4: (1500, 1.0)}
ELIGIBLE, NOT_YET, IN_PROGRESS = "Eligible", "Not yet", "In progress"
REPOSITORY_MATCH = 90


@dataclass(frozen=True)
class ClassInfo:
    course_id: str
    name: str
    cohort: str
    block: int | None

    @property
    def block_label(self) -> str:
        if self.block is None:
            return "Other"
        return f"Block {self.block}: {BLOCK_NAMES.get(self.block, '')}".rstrip(": ")


def parse_class(course_id: str, name: str, section: str | None) -> ClassInfo:
    """Cohort and block from a class name like "XA-APR2026 | XB3"."""
    full = f"{name} {section or ''}"
    block = re.search(r"XB\s*(\d)", full, re.I)
    head = re.split(r"XB\s*\d", name, flags=re.I)[0]
    cohort = cohort_name(head) or head.strip(" |-") or name
    return ClassInfo(course_id, name.strip(), cohort, int(block[1]) if block else None)


def cohort_name(text: str) -> str | None:
    """'XA-Sep26 TCX' -> 'XA Sep 2026 TCX'; 'XPL Accelerator - April 2026' -> 'XA Apr 2026'."""
    month = re.search(
        r"(?i)(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s*-?\s*(\d{2,4})", text
    )
    if not month:
        return None
    year = int(month[2]) if len(month[2]) == 4 else 2000 + int(month[2])
    rest = text[: month.start()] + " " + text[month.end() :]
    skip = {"XA", "XPL", "ACCELERATOR"}
    tags = [t for t in re.findall(r"[A-Za-z]+\d*", rest) if t.upper() not in skip]
    name = f"XA {month[1][:3].title()} {year}"
    return f"{name} {' '.join(tags)}" if tags else name


def with_override(info: ClassInfo, cohort: str, block: str) -> ClassInfo:
    """Apply the Classes tab's override cells (blank keeps what was read from the name)."""
    digits = re.search(r"\d", block or "")
    return replace(
        info,
        cohort=cohort.strip() or info.cohort,
        block=int(digits[0]) if digits else info.block,
    )


@dataclass
class ClassData:
    """Everything fetched for one class."""

    info: ClassInfo
    work: list[dict]
    submissions: list[dict]
    students: dict[str, str]  # userId -> full name
    teachers: dict[str, str]  # userId -> full name
    topics: dict[str, str]  # topicId -> name


@dataclass
class Settings:
    """What people set in the tracker sheet; all optional."""

    work_types: dict[str, str] = field(default_factory=dict)  # coursework ID -> type
    same_as: dict[tuple[str, str], str] = field(default_factory=dict)  # (cohort, uid) -> uid
    milestones: dict[int, tuple[float, float]] = field(
        default_factory=lambda: dict(DEFAULT_MILESTONES)
    )
    repository: list[dict] = field(default_factory=list)  # Gig Management: Gig Repository


@dataclass
class Report:
    gigs: list[dict] = field(default_factory=list)
    participants: list[dict] = field(default_factory=list)
    learners: list[dict] = field(default_factory=list)
    blocks: list[dict] = field(default_factory=list)
    retention: list[dict] = field(default_factory=list)
    types: list[dict] = field(default_factory=list)
    skipped_submissions: int = 0


GIG_COLUMNS = (
    "Unique Ref. No.",
    "Cohort",
    "Block",
    "Gig Name",
    "Type",
    "Gig Manager",
    "Client",
    "Source",
    "Description / Deliverables",
    "Streams",
    "Start Date",
    "End Date",
    "Timeline (Days)",
    "Participants",
    "Turned In",
    "Late",
    "Missing",
    "Completion %",
    "Avg Grade %",
    "Status",
    "Overdue",
    "At-Risk Status",
    "Output",
    "Access Restrictions",
    "Access Contact",
    "Output Link Check",
    "Repository Gig",
    "Repository Type",
    "Core Skills",
    "Duration (Weeks)",
    "Stipend",
    "Notes",
    "Classroom ID",
)
# Typed by people in the sheet; a refresh keeps them (matched on Classroom ID / Learner Key).
# Type is read before the report is built, since the totals depend on it.
GIG_MANUAL = ("Client", "Access Contact", "Notes")
PARTICIPANT_COLUMNS = (
    "Cohort",
    "Block",
    "Unique Ref. No.",
    "Gig Name",
    "Type",
    "Learner",
    "Learner Status",
    "Status",
    "Late",
    "Turned In Date",
    "Grade",
    "Max Points",
    "Grade %",
    "Files",
    "End Date",
    "Submission Link",
    "Learner Key",
)
LEARNER_COLUMNS = (
    "Learner Key",
    "Learner",
    "Cohort",
    "Status",
    "Current Block",
    "Block 1 %",
    "Block 2 %",
    "Block 3 %",
    "Block 4 %",
    "Gigs Assigned",
    "Due",
    "Turned In",
    "Late",
    "Missing",
    "Completion %",
    "Gig Completion %",
    "Avg Grade %",
    "Last Turned In",
    "At-Risk Status",
    "Block 1 Milestone",
    "Block 2 Milestone",
    "Block 3 Milestone",
    "Block 4 Milestone",
    "Milestones Earned (R)",
    "Check",
    "Same As",
    "Notes",
    "Classroom User ID",
)
LEARNER_MANUAL = ("Same As", "Notes")
BLOCK_COLUMNS = (
    "Cohort",
    "Block",
    "Learners",
    "Gigs",
    "Due",
    "Turned In",
    "Completion %",
    "Gig Completion %",
    "Late",
    "Missing",
    "At Risk",
    "Watch",
    "On Track",
    "Milestone Eligible",
    "Milestone Payout (R)",
)
RETENTION_COLUMNS = (
    "Cohort",
    "Started",
    "Active",
    "Left",
    "Retention %",
    "Left After",
)
TYPE_COLUMNS = ("Type", "Items", "Due", "Turned In", "Completion %", "Missing")


def due_at(work: dict, tz: ZoneInfo) -> datetime | None:
    """Due moment in local time. Classroom stores due date and time in UTC."""
    d = work.get("dueDate")
    if not d:
        return None
    t = work.get("dueTime", {})
    utc = datetime.combine(
        date(d["year"], d["month"], d["day"]),
        time(t.get("hours", 23), t.get("minutes", 59)),
        tzinfo=UTC,
    )
    return utc.astimezone(tz)


def submission_status(sub: dict, due: datetime | None, now: datetime) -> str:
    state = sub.get("state", "")
    if state == "RETURNED":
        return RETURNED
    if state == "TURNED_IN":
        return DONE
    if due is None:
        return NOT_SUBMITTED
    return MISSING if due < now else OPEN


def learner_risk(missing: int, completion: float | None) -> str:
    if missing >= RISK_MISSING or (completion is not None and completion < RISK_COMPLETION):
        return "At risk"
    if missing or (completion is not None and completion < WATCH_COMPLETION):
        return "Watch"
    return "On track"


def gig_risk(status: str, completion: float | None, missing_share: float) -> str:
    if status != "Closed" or completion is None:
        return "-"
    if completion < 0.5:
        return "At risk"
    if missing_share > 0.25:
        return "Watch"
    return "On track"


def client_for(title: str) -> str:
    return next((c for c in CLIENTS if c.lower() in title.lower()), "Umuzi")


def work_type(title: str, topic: str) -> str:
    text = f"{title} {topic}".lower()
    for kind, words in (("Admin", ADMIN_WORDS), ("Survey", SURVEY_WORDS), ("Gig", GIG_WORDS)):
        if any(re.search(rf"\b{re.escape(w)}", text) for w in words):
            return kind
    return "Learning"


def match_repository(title: str, repository: list[dict]) -> dict | None:
    """The Gig Repository row with the same gig name, if one is close enough."""
    clean = re.sub(r"^[\d.\s-]+|\bgig\b", " ", title, flags=re.I).strip()
    best, best_score = None, 0.0
    for row in repository:
        name = (row.get("Name") or "").strip()
        if len(name) < 8:
            continue
        score = fuzz.token_set_ratio(clean.lower(), name.lower())
        if score > best_score:
            best, best_score = row, score
    return best if best_score >= REPOSITORY_MATCH else None


def milestone(rows: list[dict], minimum: float) -> str:
    """One learner's milestone for one block, from that block's rows."""
    expected = [r for r in rows if r["_due"]]
    if any(not r["_due"] for r in rows) or not expected:
        return IN_PROGRESS
    done = sum(r["Status"] in (DONE, RETURNED) for r in expected)
    return ELIGIBLE if done / len(expected) >= minimum - 1e-9 else NOT_YET


def build(classes: list[ClassData], now: datetime, settings: Settings | None = None) -> Report:
    settings = settings or Settings()
    tz = now.tzinfo if isinstance(now.tzinfo, ZoneInfo) else ZoneInfo("Africa/Johannesburg")
    report = Report()
    classes = sorted(classes, key=lambda c: (c.info.cohort, c.info.block or 0))

    # Learners are (cohort, userId); a "Same As" merge points one account at another.
    def canon(cohort: str, uid: str) -> str:
        return settings.same_as.get((cohort, uid), uid)

    names: dict[tuple[str, str], str] = {}
    latest: dict[str, int] = {}
    for cls in classes:
        latest[cls.info.cohort] = max(latest.get(cls.info.cohort, 0), cls.info.block or 0)
        for uid, name in cls.students.items():
            names.setdefault((cls.info.cohort, uid), name)
    keys = _learner_keys(names)
    # Only merges inside one cohort, onto an account that still exists, are honoured.
    settings.same_as = {
        (c, u): t
        for (c, u), t in settings.same_as.items()
        if (c, u) in names and (c, t) in names and t != u
    }
    blocks_in: dict[tuple[str, str], set[int]] = {}
    for cls in classes:
        for uid in cls.students:
            key = (cls.info.cohort, canon(cls.info.cohort, uid))
            blocks_in.setdefault(key, set()).add(cls.info.block or 0)
    learner_rows: dict[tuple[str, str], list[dict]] = {
        (c, canon(c, u)): [] for c, u in names if (c, u) not in settings.same_as
    }

    for cls in classes:
        info = cls.info
        code = _cohort_code(info)
        subs_by_work: dict[str, list[dict]] = {}
        for s in cls.submissions:
            subs_by_work.setdefault(s["courseWorkId"], []).append(s)
        work = [
            w
            for w in cls.work
            if w.get("state", "PUBLISHED") == "PUBLISHED" and w.get("workType") in GRADED_WORK
        ]
        for seq, w in enumerate(sorted(work, key=lambda w: w.get("creationTime", "")), 1):
            ref = f"{code}-{seq:02d}"
            topic = cls.topics.get(w.get("topicId", ""), "")
            kind = settings.work_types.get(w["id"]) or work_type(w["title"], topic)
            due = due_at(w, tz)
            start = _local_date(w.get("creationTime"), tz)
            posted = _moment(w.get("creationTime"))
            counts_as_due = due < now if due else bool(posted and now - posted >= NO_DUE_DATE_GRACE)
            max_points = w.get("maxPoints")
            rows = []
            for s in subs_by_work.get(w["id"], []):
                if s["userId"] not in cls.students:  # removed from the class
                    report.skipped_submissions += 1
                    continue
                uid = canon(info.cohort, s["userId"])
                status = submission_status(s, due, now)
                grade = s.get("assignedGrade")
                turned = [
                    h["stateHistory"]["stateTimestamp"]
                    for h in s.get("submissionHistory", [])
                    if h.get("stateHistory", {}).get("state") == "TURNED_IN"
                ]
                row = {
                    "Cohort": info.cohort,
                    "Block": info.block_label,
                    "Unique Ref. No.": ref,
                    "Gig Name": w["title"],
                    "Type": kind,
                    "Learner": names[(info.cohort, uid)],
                    "Learner Status": _status(blocks_in[(info.cohort, uid)], latest[info.cohort]),
                    "Status": status,
                    # Classroom also flags missing work as late; Late means turned in late.
                    "Late": "Yes" if s.get("late") and (status == DONE or turned) else "",
                    "Turned In Date": _local_date(max(turned), tz) if turned else None,
                    "Grade": grade,
                    "Max Points": max_points,
                    "Grade %": grade / max_points if grade is not None and max_points else None,
                    "Files": len(s.get("assignmentSubmission", {}).get("attachments", [])),
                    "End Date": due.date() if due else None,
                    "Submission Link": s.get("alternateLink", ""),
                    "Learner Key": keys[(info.cohort, uid)],
                    "_due": counts_as_due,
                    "_block": info.block or 0,
                }
                rows.append(row)
                learner_rows[(info.cohort, uid)].append(row)
            report.participants.extend(rows)
            report.gigs.append(_gig_row(cls, w, rows, ref, kind, topic, start, due, now, settings))

    for (cohort, uid), rows in sorted(learner_rows.items(), key=lambda kv: keys[kv[0]]):
        report.learners.append(
            _learner_row(
                keys[(cohort, uid)],
                names[(cohort, uid)],
                cohort,
                uid,
                rows,
                blocks_in[(cohort, uid)],
                latest[cohort],
                settings,
            )
        )
    for (cohort, uid), target in settings.same_as.items():
        if (cohort, uid) in names and (cohort, target) in keys:
            report.learners.append(
                {
                    "Learner Key": keys[(cohort, uid)],
                    "Learner": names[(cohort, uid)],
                    "Cohort": cohort,
                    "Status": "Merged",
                    "Same As": keys[(cohort, target)],
                    "Classroom User ID": uid,
                }
            )
    _flag_duplicates(report.learners)

    report.blocks = _block_summary(report, settings)
    report.retention = _retention(report.learners)
    report.types = _type_summary(report.participants, report.gigs)
    return report


def _gig_row(cls, w, rows, ref, kind, topic, start, due, now, settings) -> dict:
    info = cls.info
    done = [r for r in rows if r["Status"] in (DONE, RETURNED)]
    expected = [r for r in rows if r["_due"]]
    missing = sum(r["Status"] == MISSING for r in rows)
    expected_done = sum(r["Status"] in (DONE, RETURNED) for r in expected)
    completion = expected_done / len(expected) if expected else None
    grades = [r["Grade %"] for r in rows if r["Grade %"] is not None]
    status = "No due date" if due is None else ("Closed" if due < now else "Open")
    manager = cls.teachers.get(w.get("creatorUserId", ""), "")
    repo = match_repository(w["title"], settings.repository) or {}
    return {
        "Unique Ref. No.": ref,
        "Cohort": info.cohort,
        "Block": info.block_label,
        "Gig Name": w["title"],
        "Type": kind,
        "Gig Manager": manager,
        "Client": client_for(w["title"]),
        "Source": f"Google Classroom: {info.name}",
        "Description / Deliverables": " ".join((w.get("description") or "").split())[:500],
        "Streams": topic,
        "Start Date": start,
        "End Date": due.date() if due else None,
        "Timeline (Days)": (due.date() - start).days if due and start else None,
        "Participants": len(rows),
        "Turned In": len(done),
        "Late": sum(r["Late"] == "Yes" for r in rows),
        "Missing": missing,
        "Completion %": completion,
        "Avg Grade %": mean(grades) if grades else None,
        "Status": status,
        "Overdue": "Yes" if missing else "No",
        "At-Risk Status": gig_risk(status, completion, missing / len(rows) if rows else 0),
        "Output": f"{sum(r['Files'] for r in done)} files",
        "Access Restrictions": "Class members only",
        "Access Contact": manager,
        "Output Link Check": w.get("alternateLink", ""),
        "Repository Gig": repo.get("Name", ""),
        "Repository Type": repo.get("Type", ""),
        "Core Skills": repo.get("Core Skills", ""),
        "Duration (Weeks)": repo.get("Duration (weeks)", ""),
        "Stipend": repo.get("Stipend", ""),
        "Notes": "",
        "Classroom ID": w["id"],
    }


def _learner_row(key, name, cohort, uid, rows, blocks, latest, settings) -> dict:
    expected = [r for r in rows if r["_due"]]
    done = [r for r in expected if r["Status"] in (DONE, RETURNED)]
    missing = sum(r["Status"] == MISSING for r in rows)
    completion = len(done) / len(expected) if expected else None
    gig_expected = [r for r in expected if r["Type"] == "Gig"]
    grades = [r["Grade %"] for r in rows if r["Grade %"] is not None]
    turned = [r["Turned In Date"] for r in rows if r["Turned In Date"]]
    status = _status(blocks, latest)
    row = {
        "Learner Key": key,
        "Learner": name,
        "Cohort": cohort,
        "Status": status,
        "Current Block": f"Block {max(blocks)}" if max(blocks) else "Other",
    }
    earned = 0.0
    for b in range(1, 5):
        mine = [r for r in rows if r["_block"] == b]
        exp = [r for r in mine if r["_due"]]
        row[f"Block {b} %"] = _share(exp)
        amount, minimum = settings.milestones.get(b, (0, 1.0))
        result = milestone(mine, minimum) if b in blocks and mine else ""
        row[f"Block {b} Milestone"] = result
        if result == ELIGIBLE:
            earned += amount
    row.update(
        {
            "Gigs Assigned": len(rows),
            "Due": len(expected),
            "Turned In": sum(r["Status"] in (DONE, RETURNED) for r in rows),
            "Late": sum(r["Late"] == "Yes" for r in rows),
            "Missing": missing,
            "Completion %": completion,
            "Gig Completion %": _share(gig_expected),
            "Avg Grade %": mean(grades) if grades else None,
            "Last Turned In": max(turned) if turned else None,
            "At-Risk Status": learner_risk(missing, completion) if status == "Active" else "-",
            "Milestones Earned (R)": earned,
            "Check": "",
            "Same As": "",
            "Notes": "",
            "Classroom User ID": uid,
        }
    )
    return row


def _status(blocks: set[int], latest: int) -> str:
    return "Active" if latest in blocks else f"Left after Block {max(blocks)}"


def _share(rows: list[dict]) -> float | None:
    return sum(r["Status"] in (DONE, RETURNED) for r in rows) / len(rows) if rows else None


def _learner_keys(names: dict[tuple[str, str], str]) -> dict:
    """'Name · Cohort', numbered when two accounts in a cohort have the same name."""
    keys, seen = {}, {}
    for (cohort, uid), name in sorted(names.items(), key=lambda kv: (kv[0][0], kv[1], kv[0][1])):
        base = f"{name} · {cohort}"
        seen[base] = seen.get(base, 0) + 1
        keys[(cohort, uid)] = base if seen[base] == 1 else f"{base} ({seen[base]})"
    return keys


def _flag_duplicates(learners: list[dict]) -> None:
    """Two accounts with the same name in one cohort are probably one person."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in learners:
        if row.get("Status") == "Merged":
            continue
        name = " ".join(row["Learner"].casefold().split())
        groups.setdefault((row["Cohort"], name), []).append(row)
    for rows in groups.values():
        if len(rows) > 1:
            for row in rows:
                others = [r["Learner Key"] for r in rows if r is not row]
                row["Check"] = "Same name as " + "; ".join(others)
    # One Classroom account in two cohorts is one person counted twice: someone decides which.
    accounts: dict[str, list[dict]] = {}
    for row in learners:
        if row.get("Status") != "Merged" and row.get("Classroom User ID"):
            accounts.setdefault(row["Classroom User ID"], []).append(row)
    for rows in accounts.values():
        if len({r["Cohort"] for r in rows}) > 1:
            for row in rows:
                others = [r["Learner Key"] for r in rows if r is not row]
                note = "Same account also in " + "; ".join(others)
                row["Check"] = f"{row['Check']}. {note}" if row["Check"] else note


def _block_summary(report: Report, settings: Settings) -> list[dict]:
    out = []
    by_key: dict[tuple[str, str], list[dict]] = {}
    for p in report.participants:
        by_key.setdefault((p["Cohort"], p["Block"]), []).append(p)
    for cohort, block in sorted({(g["Cohort"], g["Block"]) for g in report.gigs}):
        rows = by_key.get((cohort, block), [])
        learners: dict[str, list[dict]] = {}
        for r in rows:
            learners.setdefault(r["Learner Key"], []).append(r)
        expected = [r for r in rows if r["_due"]]
        done = sum(r["Status"] in (DONE, RETURNED) for r in expected)
        number = int(block.split()[1].rstrip(":")) if block.startswith("Block ") else 0
        amount, minimum = settings.milestones.get(number, (0, 1.0))
        risk: dict[str, int] = {}
        eligible = 0
        for mine in learners.values():
            exp = [r for r in mine if r["_due"]]
            status = learner_risk(sum(r["Status"] == MISSING for r in mine), _share(exp))
            risk[status] = risk.get(status, 0) + 1
            eligible += milestone(mine, minimum) == ELIGIBLE
        out.append(
            {
                "Cohort": cohort,
                "Block": block,
                "Learners": len(learners),
                "Gigs": sum(1 for g in report.gigs if (g["Cohort"], g["Block"]) == (cohort, block)),
                "Due": len(expected),
                "Turned In": done,
                "Completion %": done / len(expected) if expected else None,
                "Gig Completion %": _share([r for r in expected if r["Type"] == "Gig"]),
                "Late": sum(r["Late"] == "Yes" for r in rows),
                "Missing": sum(r["Status"] == MISSING for r in rows),
                "At Risk": risk.get("At risk", 0),
                "Watch": risk.get("Watch", 0),
                "On Track": risk.get("On track", 0),
                "Milestone Eligible": eligible,
                "Milestone Payout (R)": eligible * amount,
            }
        )
    return out


def _retention(learners: list[dict]) -> list[dict]:
    out = []
    for cohort in sorted({r["Cohort"] for r in learners}):
        mine = [r for r in learners if r["Cohort"] == cohort and r["Status"] != "Merged"]
        left = [r for r in mine if r["Status"].startswith("Left")]
        after: dict[str, int] = {}
        for r in left:
            block = r["Status"].removeprefix("Left after ")
            after[block] = after.get(block, 0) + 1
        out.append(
            {
                "Cohort": cohort,
                "Started": len(mine),
                "Active": len(mine) - len(left),
                "Left": len(left),
                "Retention %": (len(mine) - len(left)) / len(mine) if mine else None,
                "Left After": ", ".join(f"{b}: {n}" for b, n in sorted(after.items())),
            }
        )
    return out


def _type_summary(participants: list[dict], gigs: list[dict]) -> list[dict]:
    out = []
    for kind in WORK_TYPES:
        rows = [p for p in participants if p["Type"] == kind]
        expected = [r for r in rows if r["_due"]]
        out.append(
            {
                "Type": kind,
                "Items": sum(g["Type"] == kind for g in gigs),
                "Due": len(expected),
                "Turned In": sum(r["Status"] in (DONE, RETURNED) for r in expected),
                "Completion %": _share(expected),
                "Missing": sum(r["Status"] == MISSING for r in rows),
            }
        )
    return out


def plan_rows(tracking: list[list[str]], report: Report) -> list[dict]:
    """Active cohorts on Gig Management's Gig Tracking tab, next to what Classroom shows."""
    if not tracking:
        return []
    header = tracking[0]
    out, active = [], False
    for raw in tracking[1:]:
        first = (raw[0] if raw else "").strip()
        if first.lower() == "active":
            active = True
            continue
        if first.lower() == "done":
            break
        if not active or not first:
            continue
        row = dict(zip(header, raw + [""] * (len(header) - len(raw)), strict=False))
        cohort = cohort_name(first)
        mine = [
            r
            for r in report.learners
            if cohort and r["Cohort"] == cohort and r["Status"] != "Merged"
        ]
        active_now = [r for r in mine if r["Status"] == "Active"]
        blocks = [
            int(r["Current Block"].split()[-1])
            for r in active_now
            if r["Current Block"][-1].isdigit()
        ]
        out.append(
            {
                "Plan Cohort": first,
                "Planned People": row.get("Number of people", ""),
                "Planned Block": row.get("Block/Current Stage", ""),
                "XPL End Date": row.get("XPL end date", ""),
                "Classroom Cohort": cohort if mine else "Not in these classes",
                "Active Learners": len(active_now) if mine else "",
                "Current Block": max(blocks) if blocks else "",
            }
        )
    return out


CLASS_COLUMNS = (
    "Classroom ID",
    "Class Name",
    "Read As Cohort",
    "Read As Block",
    "Cohort Override",
    "Block Override",
    "Cohort",
    "Block",
    "Learners",
    "Gigs",
)
CLASS_MANUAL = ("Cohort Override", "Block Override")
MILESTONE_COLUMNS = ("Block", "Name", "Payment (R)", "Minimum Completion %")


def class_rows(read: list[ClassInfo], used: list[ClassData], report: Report) -> list[dict]:
    """The Classes tab: how each class name was read, and the override cells."""
    out = []
    for raw, cls in zip(read, used, strict=True):
        info = cls.info
        out.append(
            {
                "Classroom ID": info.course_id,
                "Class Name": info.name,
                "Read As Cohort": raw.cohort,
                "Read As Block": raw.block or "",
                "Cohort Override": info.cohort if info.cohort != raw.cohort else "",
                "Block Override": info.block if info.block != raw.block else "",
                "Cohort": info.cohort,
                "Block": info.block_label,
                "Learners": len(cls.students),
                "Gigs": sum(g["Source"] == f"Google Classroom: {info.name}" for g in report.gigs),
            }
        )
    return out


def milestone_rows(milestones: dict[int, tuple[float, float]]) -> list[dict]:
    return [
        {
            "Block": b,
            "Name": BLOCK_NAMES.get(b, ""),
            "Payment (R)": amount,
            "Minimum Completion %": minimum,
        }
        for b, (amount, minimum) in sorted(milestones.items())
    ]


def parse_milestones(table: list[list[str]]) -> dict[int, tuple[float, float]]:
    """The Milestones tab as {block: (payment, minimum share)}; defaults where unreadable."""
    out = dict(DEFAULT_MILESTONES)
    if not table:
        return out
    header = table[0]
    for raw in table[1:]:
        row = dict(zip(header, raw, strict=False))
        try:
            block = int(re.sub(r"\D", "", row.get("Block", "")))
            amount = float(re.sub(r"[^\d.]", "", row.get("Payment (R)", "")) or 0)
            pct = row.get("Minimum Completion %", "").strip()
            minimum = float(pct.rstrip("%")) / 100 if pct.endswith("%") else float(pct or 1)
        except ValueError:
            continue
        out[block] = (amount, minimum)
    return out


PLAN_COLUMNS = (
    "Plan Cohort",
    "Planned People",
    "Planned Block",
    "XPL End Date",
    "Classroom Cohort",
    "Active Learners",
    "Current Block",
)


def _cohort_code(info: ClassInfo) -> str:
    code = re.sub(r"[^A-Za-z0-9]", "", info.cohort.removeprefix("XA ")).upper()
    return f"{code}-B{info.block}" if info.block else code


def _moment(stamp: str | None) -> datetime | None:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None


def _local_date(stamp: str | None, tz: ZoneInfo) -> date | None:
    moment = _moment(stamp)
    return moment.astimezone(tz).date() if moment else None
