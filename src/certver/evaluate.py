"""`certver eval`: run the verifier on a labelled golden set (no Classroom, no sheet).

Cases file (CSV, git-ignored because it holds learner data):
    file,given_name,family_name,assignment,expected
    shots/thandi.png,Thandi,Nkosi,SAP Analytics Cloud Basics,Pass

`expected` is Pass, Fail or Needs review. File paths are relative to the CSV.
"""

import csv
import mimetypes
from collections import Counter
from pathlib import Path

from pydantic import BaseModel, Field

from certver.models import Attachment, Learner, Outcome
from certver.verify.submission import Verifier
from certver.workspace.drive import DriveFile

LABELS = {"pass": Outcome.PASS, "fail": Outcome.FAIL, "needs review": Outcome.NEEDS_REVIEW}


class EvalCase(BaseModel):
    file: Path
    learner: Learner
    assignment: str
    expected: Outcome


class EvalResult(BaseModel):
    confusion: Counter[tuple[Outcome, Outcome]] = Field(default_factory=Counter)
    false_passes: list[str] = Field(default_factory=list)
    mismatches: list[str] = Field(default_factory=list)
    total: int = 0

    @property
    def correct(self) -> int:
        return sum(n for (exp, got), n in self.confusion.items() if exp is got)


def load_cases(path: Path) -> list[EvalCase]:
    with path.open(newline="", encoding="utf-8") as f:
        return [
            EvalCase(
                file=path.parent / row["file"],
                learner=Learner(
                    user_id=f"case-{i}",
                    given_name=row["given_name"],
                    family_name=row["family_name"],
                ),
                assignment=row["assignment"],
                expected=LABELS[row["expected"].strip().casefold()],
            )
            for i, row in enumerate(csv.DictReader(f), start=1)
        ]


def local_fetch(file_id: str) -> DriveFile:
    """Stand-in for the Drive download: `file_id` is a local path."""
    path = Path(file_id)
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return DriveFile(id=file_id, name=path.name, mime_type=mime, data=path.read_bytes())


def run_eval(cases: list[EvalCase], verifier: Verifier) -> EvalResult:
    result = EvalResult()
    for case in cases:
        attachment = Attachment(kind="drive_file", id=str(case.file), title=case.file.name)
        got = verifier.verify((attachment,), case.learner, case.assignment).outcome
        result.total += 1
        result.confusion[(case.expected, got)] += 1
        if got is not case.expected:
            line = f"{case.file.name}: expected {case.expected.value}, got {got.value}"
            result.mismatches.append(line)
            if got is Outcome.PASS:
                result.false_passes.append(line)
    return result
