"""Who is using the app and what they may see.

On your own computer (no sign-in set up) you are the coordinator and see everything.
Once Google sign-in is set up (see docs/APP.md), people sign in with their Umuzi account:
- coordinators (listed in the access file) see every cohort and can fix data and approve
  uploads;
- facilitators (listed with their cohorts) see only those cohorts;
- anyone else with an Umuzi account is turned away.

The access file holds staff emails, so it lives in secrets/ (git-ignored):

    coordinators:
      - name@umuzi.org
    facilitators:
      other@umuzi.org: [XA Oct 2026 TCX, XA Nov 2026 TCX]
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

ACCESS_FILE = Path("secrets/access.yaml")
COORDINATOR, FACILITATOR = "coordinator", "facilitator"


@dataclass(frozen=True)
class User:
    email: str
    name: str
    role: str
    cohorts: frozenset[str] | None  # None: every cohort

    @property
    def can_edit(self) -> bool:
        return self.role == COORDINATOR

    @property
    def label(self) -> str:
        return self.name or self.email


def read_access(path: Path = ACCESS_FILE) -> dict:
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def resolve(email: str, name: str, access: dict, domain: str) -> User | None:
    """The signed-in person's role, or None if they may not use the app."""
    email = (email or "").strip().lower()
    if not email.endswith("@" + domain.lower()):
        return None
    coordinators = {e.strip().lower() for e in access.get("coordinators") or []}
    if email in coordinators:
        return User(email, name, COORDINATOR, None)
    facilitators = {k.strip().lower(): v for k, v in (access.get("facilitators") or {}).items()}
    if email in facilitators:
        return User(email, name, FACILITATOR, frozenset(facilitators[email] or []))
    return None


def local_user(name: str) -> User:
    return User("", name, COORDINATOR, None)


ACCESS_TAB = "App · Access"
ACCESS_COLUMNS = ("Email", "Role", "Cohorts")


def rules_from_rows(rows: list[list[str]]) -> dict:
    """The App · Access tab (Email, Role, Cohorts separated by ';') as access rules."""
    out: dict = {"coordinators": [], "facilitators": {}}
    for r in rows[1:]:
        r = [*r, "", "", ""]
        email, role, cohorts = r[0].strip().lower(), r[1].strip().lower(), r[2]
        if not email:
            continue
        if role == COORDINATOR:
            out["coordinators"].append(email)
        elif role == FACILITATOR:
            out["facilitators"][email] = [c.strip() for c in cohorts.split(";") if c.strip()]
    return out


def merge(*rules: dict) -> dict:
    out: dict = {"coordinators": [], "facilitators": {}}
    for r in rules:
        out["coordinators"] += list(r.get("coordinators") or [])
        out["facilitators"].update(dict(r.get("facilitators") or {}))
    return out
