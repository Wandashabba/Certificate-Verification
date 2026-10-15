"""Dropdown (data-validation) discovery and checks against `rules.yaml`.

The sheet's dropdowns are the contract: we never write an Outcome or Reason
value that isn't in the live list.
"""

from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict

from certver.rules import SheetValues


class Dropdown(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: str  # ONE_OF_LIST, ONE_OF_RANGE, or another validation type we don't support
    values: tuple[str, ...] = ()
    source_range: str | None = None  # A1 range for ONE_OF_RANGE

    def with_values(self, values: Iterable[str]) -> "Dropdown":
        cleaned = dict.fromkeys(v.strip() for v in values if v and v.strip())
        return self.model_copy(update={"values": tuple(cleaned)})


def a1(tab: str, cells: str) -> str:
    """A1 notation with the tab name quoted (handles spaces and apostrophes)."""
    return "'" + tab.replace("'", "''") + "'!" + cells


def column_index(letters: str) -> int:
    """'A' -> 0, 'Z' -> 25, 'AA' -> 26."""
    n = 0
    for ch in letters.upper():
        if not "A" <= ch <= "Z":
            raise ValueError(f"Not a column letter: {letters!r}")
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n - 1


def parse_validation(rule: dict | None) -> Dropdown | None:
    """Turn a Sheets `dataValidation` object into a Dropdown (values unresolved for ranges)."""
    if not rule:
        return None
    condition = rule.get("condition", {})
    kind = condition.get("type", "UNKNOWN")
    raw = [v.get("userEnteredValue", "") for v in condition.get("values", [])]
    if kind == "ONE_OF_LIST":
        return Dropdown(kind=kind).with_values(raw)
    if kind == "ONE_OF_RANGE":
        return Dropdown(kind=kind, source_range=raw[0].lstrip("=") if raw else None)
    return Dropdown(kind=kind)


def check_mapping(
    sheet_values: SheetValues, outcome: Dropdown | None, reason: Dropdown | None
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for rules.yaml values vs. the live dropdowns."""
    errors: list[str] = []
    warnings: list[str] = []

    for label, mapping, dropdown in (
        ("Outcome", sheet_values.outcomes, outcome),
        ("Reason", sheet_values.reasons, reason),
    ):
        if dropdown is None or not dropdown.values:
            errors.append(f"{label} column has no dropdown list to check against.")
            continue
        for code, value in mapping.items():
            if value is None:
                warnings.append(f"{label} code '{code}' is not mapped to a dropdown value yet.")
            elif value == "":
                continue  # deliberately left blank in the sheet (allowed by any dropdown)
            elif value not in dropdown.values:
                errors.append(
                    f"{label} code '{code}' maps to {value!r}, which is not in the dropdown."
                )
    return errors, warnings
