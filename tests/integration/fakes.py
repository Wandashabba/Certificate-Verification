"""In-memory stand-ins for Classroom and the tracker sheet."""

import re

from certver.models import Decision, Outcome
from certver.sheet.schema import Dropdown, column_index

HYPERLINK = re.compile(r'^=HYPERLINK\("(?:[^"]|"")*","((?:[^"]|"")*)"(?:&T\(N\("[^"]*"\)\))?\)$')


def _displayed(value: str) -> str:
    """What a cell shows: a =HYPERLINK shows its text; a leading ' is hidden."""
    if m := HYPERLINK.match(value):
        return m.group(1).replace('""', '"')
    return value[1:] if value.startswith("'") else value


A1 = re.compile(r"^'(?P<tab>(?:[^']|'')*)'!(?P<c1>[A-Z]+)(?P<r1>\d+):(?P<c2>[A-Z]+)(?P<r2>\d*)$")


class FakeClassroom:
    def __init__(self, courses, course_work, students, submissions, grade_error=None):
        self._courses, self._work = courses, course_work
        self._students, self._subs = students, submissions
        self.grade_error = grade_error
        self.graded: dict[str, int] = {}  # submission id -> grade set and returned

    def grade_and_return(self, course_id, course_work_id, submission_id, grade):
        if self.grade_error:
            raise self.grade_error
        subs = self._subs[(course_id, course_work_id)]
        for i, s in enumerate(subs):
            if s.id == submission_id:
                subs[i] = s.model_copy(update={"state": "RETURNED", "assigned_grade": grade})
        self.graded[submission_id] = grade

    def courses(self):
        return self._courses

    def course_work(self, course_id):
        return self._work.get(course_id, [])

    def students(self, course_id):
        return self._students.get(course_id, {})

    def turned_in(self, course_id, course_work_id):
        return [
            s for s in self._subs.get((course_id, course_work_id), []) if s.state == "TURNED_IN"
        ]


class FakeSheet:
    """Tabs are lists of rows; row 1 is index 0."""

    def __init__(self, tabs: dict[str, list[list[str]]], outcomes, reasons):
        self.data = tabs
        self.dropdown_values = (outcomes, reasons)
        self.writes: list[list[tuple[str, list[list[str]]]]] = []

    def tabs(self):
        return list(self.data)

    def read(self, range_a1, formulas=False):
        """Cells as stored (formulas=True) or as displayed, like the Sheets API."""
        m = A1.match(range_a1)
        tab = m["tab"].replace("''", "'")
        c1, c2 = column_index(m["c1"]), column_index(m["c2"])
        r1 = int(m["r1"])
        rows = [r[c1 : c2 + 1] for r in self.data[tab][r1 - 1 :]]
        if not formulas:
            rows = [[_displayed(v) for v in r] for r in rows]
        while rows and not any(rows[-1]):
            rows.pop()
        return rows

    def batch_read(self, ranges, formulas=False):
        return [self.read(r, formulas) for r in ranges]

    def write(self, data):
        self.writes.append(data)
        count = 0
        for range_a1, rows in data:
            m = A1.match(range_a1)
            tab, start = m["tab"].replace("''", "'"), int(m["r1"])
            sheet = self.data[tab]
            for i, row in enumerate(rows):
                while len(sheet) < start + i:
                    sheet.append([])
                sheet[start + i - 1] = row
                count += 1
        return count

    def dropdowns(self, tab, row, columns):
        outcomes, reasons = self.dropdown_values
        return {
            columns[0]: Dropdown(kind="ONE_OF_LIST", values=tuple(outcomes)),
            columns[1]: Dropdown(kind="ONE_OF_LIST", values=tuple(reasons)),
        }


class FakeVerifier:
    def __init__(self, outcome=Outcome.PASS, reason=None, error=None):
        self.calls = 0
        self._decision = Decision(
            outcome=outcome, reason_code=reason, comment="Please resubmit." if reason else None
        )
        self._error = error
        self.seen: list[str] = []

    def verify(self, attachments, learner, assignment_title, other_titles=()):
        self.calls += 1
        self.seen.append(learner.full_name)
        if self._error:
            raise self._error
        return self._decision
