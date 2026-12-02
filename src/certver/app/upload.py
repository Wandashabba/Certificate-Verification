"""Reading an uploaded spreadsheet and lining it up with the tracker.

Nothing here writes anywhere. An upload is someone else's data: the app shows how it
matches Classroom and flags what it can't place, and marks all of it as not verified.
"""

from __future__ import annotations

import re

import pandas as pd
from rapidfuzz import fuzz, process

# What an upload can tell us, and header words that usually mean it.
FIELDS: dict[str, tuple[str, ...]] = {
    "Learner": ("learner", "name", "full name", "participant", "student", "learner name"),
    "Cohort": ("cohort", "intake", "group", "programme"),
    "Block": ("block", "stage", "phase"),
    "Gig Name": ("gig", "gig name", "assignment", "task", "project", "work", "activity"),
    "Status": ("status", "submission status", "state", "outcome"),
    "Grade": ("grade", "score", "mark", "result", "points"),
    "Turned In Date": ("turned in", "submitted", "submission date", "date submitted", "date"),
    "Email": ("email", "e-mail", "email address"),
}
MAP_MIN = 80  # header similarity needed to suggest a column
NAME_SURE = 92  # name similarity treated as the same learner
NAME_MAYBE = 80  # name similarity worth showing as "possibly"
NOT_MAPPED = "(not in this file)"


def read(file, name: str) -> dict[str, pd.DataFrame]:
    """Every tab of an .xlsx (or the one table in a .csv), as text, blank rows dropped.
    Title rows above the table are skipped."""
    if name.lower().endswith(".csv"):
        import csv
        import io

        text = file.read()
        if isinstance(text, bytes):
            text = text.decode("utf-8-sig", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))
        width = max((len(r) for r in rows), default=0)
        raw = {"Sheet": pd.DataFrame([r + [""] * (width - len(r)) for r in rows], dtype=str)}
    else:
        raw = pd.read_excel(file, sheet_name=None, header=None, dtype=str, keep_default_na=False)
    out = {}
    for tab, df in raw.items():
        df = _with_header(df.fillna("").astype(str))
        if df is None:
            continue
        df = df.loc[df.apply(lambda r: any(str(v).strip() for v in r), axis=1)]
        if not df.empty:
            out[str(tab)] = df.reset_index(drop=True)
    return out


def _with_header(df: pd.DataFrame) -> pd.DataFrame | None:
    """Use the first row that looks like headers (at least half the table's width filled,
    all words, no numbers) as the header. Typed-up sheets often have a title above it."""
    widths = [sum(bool(str(v).strip()) for v in df.iloc[i]) for i in range(len(df))]
    if not widths:
        return None
    wide = max(widths)
    for i in range(min(15, len(df))):
        row = [str(v).strip() for v in df.iloc[i]]
        filled = [v for v in row if v]
        if len(filled) >= max(2, (wide + 1) // 2) and all(not _is_number(v) for v in filled):
            body = df.iloc[i + 1 :].copy()
            names, seen = [], set()
            for j, v in enumerate(row):
                v = v or f"Column {j + 1}"
                while v in seen:
                    v += " (2)"
                seen.add(v)
                names.append(v)
            body.columns = names
            keep = [c for c, v in zip(names, row, strict=True) if v or body[c].str.strip().any()]
            return body[keep]
    return None


def _is_number(text: str) -> bool:
    return bool(re.fullmatch(r"[\d.,%\s-]+", text))


def suggest_mapping(columns: list[str]) -> dict[str, str]:
    """Our field -> the upload's column that most likely holds it (each column used once)."""
    scored = []
    for field, words in FIELDS.items():
        for col in columns:
            clean = " ".join(str(col).casefold().replace("_", " ").split())
            score = max(fuzz.ratio(clean, w) for w in (*words, field.casefold()))
            if clean in words or clean == field.casefold():
                score = 100
            scored.append((score, field, col))
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for score, field, col in sorted(scored, key=lambda s: -s[0]):
        if score >= MAP_MIN and field not in mapping and col not in used:
            mapping[field] = col
            used.add(col)
    return mapping


def normalise(name: str) -> str:
    return " ".join(re.sub(r"[^\w\s'-]", " ", str(name)).casefold().split())


def match_learners(
    names: list[str], known: pd.DataFrame, cohort: list[str] | None = None
) -> pd.DataFrame:
    """Each uploaded name against the tracker's learners.

    `known` has Learner, Cohort and Learner Key. When the upload has a cohort for a row, only
    that cohort's learners are considered. Result columns: Match (Found / Possibly / Not
    found), Learner Key, Similarity.
    """
    keys = known["Learner Key"].tolist()
    known_names = [normalise(n) for n in known["Learner"]]
    known_cohorts = [normalise(c) for c in known["Cohort"]]
    rows = []
    for i, name in enumerate(names):
        target = normalise(name)
        want = normalise(cohort[i]) if cohort and i < len(cohort) and cohort[i] else ""
        pool = [j for j, c in enumerate(known_cohorts) if not want or _same_cohort(want, c)]
        if not target or not pool:
            rows.append({"Match": "Not found", "Learner Key": "", "Similarity": 0})
            continue
        best = process.extractOne(
            target, [known_names[j] for j in pool], scorer=fuzz.token_sort_ratio
        )
        score = round(best[1]) if best else 0
        key = keys[pool[best[2]]] if best else ""
        if score >= NAME_SURE:
            rows.append({"Match": "Found", "Learner Key": key, "Similarity": score})
        elif score >= NAME_MAYBE:
            rows.append({"Match": "Possibly", "Learner Key": key, "Similarity": score})
        else:
            rows.append({"Match": "Not found", "Learner Key": "", "Similarity": score})
    return pd.DataFrame(rows)


def _same_cohort(uploaded: str, ours: str) -> bool:
    """'XA June 2026' vs 'xa jun 2026': same month (first 3 letters) and year."""

    def parts(text: str) -> tuple[str, str]:
        month = next((w[:3] for w in text.split() if w.isalpha() and w != "xa"), "")
        year = next((w for w in re.findall(r"\d{2,4}", text)), "")
        return month, year[-2:]

    u, o = parts(uploaded), parts(ours)
    return (u[0] == o[0] or not u[0]) and (u[1] == o[1] or not u[1])
