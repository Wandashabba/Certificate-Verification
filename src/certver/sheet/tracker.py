"""Pure logic for the tracker sheet: classroom→marker mapping, tab state, row building.

No API calls here, so everything is unit-testable.
"""

import re

from pydantic import BaseModel, ConfigDict

from certver.models import Course
from certver.rules import MyClassroomsConfig
from certver.sheet.schema import a1, column_index
from certver.verify.matching import normalize

FORMULA_PREFIXES = ("=", "+", "-", "@")


def sanitize(value: str) -> str:
    """Stop learner-controlled text being interpreted as a formula (USER_ENTERED writes)."""
    return "'" + value if value.startswith(FORMULA_PREFIXES) else value


CLASSROOM_LINK = re.compile(r"^https://classroom\.google\.com/[A-Za-z0-9/_\-?=&#.%]+$")


def hyperlink(url: str | None, text: str) -> str:
    """A clickable cell: =HYPERLINK(url, text). Plain text unless the URL is a Classroom link.

    Both parts are string literals inside the formula, with quotes doubled, so neither can
    inject a formula of its own.
    """
    if not url or not CLASSROOM_LINK.match(url):
        return sanitize(text)
    return '=HYPERLINK("{}","{}")'.format(url.replace('"', '""'), text.replace('"', '""'))


# --- My Classrooms ---------------------------------------------------------------------


class ClassroomEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    classroom: str
    marker: str


def parse_my_classrooms(
    rows: list[list[str]], cfg: MyClassroomsConfig
) -> tuple[list[ClassroomEntry], list[str]]:
    """`rows` starts at the header row. Returns (entries, errors)."""
    if not rows:
        return [], ["My Classrooms tab is empty"]
    header = [normalize(h) for h in rows[0]]

    def find(label: str) -> int | None:
        wanted = normalize(label)
        return next((i for i, h in enumerate(header) if wanted and wanted in h), None)

    c_idx, m_idx = find(cfg.classroom_header), find(cfg.marker_header)
    errors = [
        f"no {label!r} column in the My Classrooms header row"
        for label, idx in ((cfg.classroom_header, c_idx), (cfg.marker_header, m_idx))
        if idx is None
    ]
    if errors:
        return [], errors

    entries = []
    for row in rows[1:]:
        classroom = row[c_idx].strip() if c_idx < len(row) else ""
        marker = row[m_idx].strip() if m_idx < len(row) else ""
        if classroom and marker:
            entries.append(ClassroomEntry(classroom=classroom, marker=marker))
    return entries, []


QUALIFIED_NAME = re.compile(r"^(?P<name>.*?)\s*\((?P<section>[^()]*)\)\s*$")


class ClassroomTarget(BaseModel):
    """Where a course's rows go: the marker's tab, and the label the tracker uses for it."""

    model_config = ConfigDict(frozen=True)

    tab: str
    label: str  # the My Classrooms cell, written as-is so the tracker's counts match
    marker: str


def course_matches(course: Course, cell: str) -> bool:
    """A My Classrooms cell may hold the classroom's ID, link, name, or "Name (Section)".

    Several classrooms can share a name, so "SAP Support Generalist (LB3-Supp-Gen)" also
    checks the section: equal to it, or the start of it ("Prep-central" matches the
    section "Prep-central-LB3-Supp-Gen").
    """
    cell = cell.strip()
    if cell == course.id:
        return True
    if course.alternate_link and cell.rstrip("/") == course.alternate_link.rstrip("/"):
        return True
    if normalize(cell) == normalize(course.name):
        return True
    m = QUALIFIED_NAME.match(cell)
    if not m or not course.section or normalize(m["name"]) != normalize(course.name):
        return False
    wanted, section = normalize(m["section"]), normalize(course.section)
    return bool(wanted) and (section == wanted or section.startswith(wanted + " "))


def marker_tab(marker: str, tabs: list[str], log_tab_match: str) -> str | None:
    """The single Marking log tab whose name contains the marker's name."""
    wanted, match = normalize(marker), normalize(log_tab_match)
    candidates = [t for t in tabs if match in normalize(t) and wanted in normalize(t)]
    return candidates[0] if len(candidates) == 1 else None


def map_courses(
    courses: list[Course], entries: list[ClassroomEntry], tabs: list[str], log_tab_match: str
) -> tuple[dict[str, ClassroomTarget], list[str]]:
    """Map course ID → where its rows go. Returns (mapping, errors). Unlisted courses are absent."""
    mapping: dict[str, ClassroomTarget] = {}
    errors: list[str] = []
    for course in courses:
        matched = [e for e in entries if course_matches(course, e.classroom)]
        if not matched:
            continue
        name = f"{course.name} ({course.section})" if course.section else course.name
        markers = {e.marker for e in matched}
        labels = {e.classroom for e in matched}
        if len(markers) > 1 or len(labels) > 1:
            errors.append(
                f"{name}: matches several My Classrooms rows ({', '.join(sorted(labels))})"
            )
            continue
        marker = markers.pop()
        tab = marker_tab(marker, tabs, log_tab_match)
        if tab is None:
            errors.append(f"{name}: no single {log_tab_match!r} tab for marker {marker!r}")
        else:
            mapping[course.id] = ClassroomTarget(tab=tab, label=labels.pop(), marker=marker)
    return mapping, errors


# --- Tab state and rows ----------------------------------------------------------------


class TabLayout(BaseModel):
    """Where a log tab's fields live. Must include a `key` column."""

    model_config = ConfigDict(frozen=True)

    tab: str
    first_row: int
    columns: dict[str, str]  # field name -> column letter

    @property
    def first_col(self) -> str:
        return min(self.columns.values(), key=column_index)

    @property
    def last_col(self) -> str:
        return max(self.columns.values(), key=column_index)

    def data_range(self) -> str:
        return a1(self.tab, f"{self.first_col}{self.first_row}:{self.last_col}")

    def row_range(self, start_row: int, count: int) -> str:
        return a1(self.tab, f"{self.first_col}{start_row}:{self.last_col}{start_row + count - 1}")

    def to_cells(self, values: dict[str, str]) -> list[str]:
        """One sheet row: values placed by column, blanks in between."""
        offset = column_index(self.first_col)
        cells = [""] * (column_index(self.last_col) - offset + 1)
        for field, letter in self.columns.items():
            cells[column_index(letter) - offset] = values.get(field, "")
        return cells


class TabState(BaseModel):
    keys: set[str]
    outcomes: dict[str, str] = {}  # key -> Outcome cell as it is now (markers may edit it)
    hand_logged: set[tuple[str, ...]]  # normalised identity of rows without a key
    next_row: int


def read_tab_state(
    layout: TabLayout, rows: list[list[str]], identity: tuple[str, ...] = ()
) -> TabState:
    """`rows` is the result of reading `layout.data_range()`."""
    offset = column_index(layout.first_col)

    def cell(row: list[str], field: str) -> str:
        i = column_index(layout.columns[field]) - offset
        return row[i].strip() if i < len(row) else ""

    keys: set[str] = set()
    outcomes: dict[str, str] = {}
    hand_logged: set[tuple[str, ...]] = set()
    for row in rows:
        if key := cell(row, "key"):
            keys.add(key)
            if "outcome" in layout.columns:
                outcomes[key] = cell(row, "outcome")
        elif identity and any(row):
            hand_logged.add(tuple(normalize(cell(row, f)) for f in identity))
    return TabState(
        keys=keys,
        outcomes=outcomes,
        hand_logged=hand_logged,
        next_row=layout.first_row + len(rows),
    )
