"""OAuth for the coordinator account.

Courses and rosters are read-only. Coursework is writable so Cert Ver can create SAP
assignments and grade and return them. Google only allows that on coursework this Cloud
project created, so assignments teachers made in Classroom stay untouched (owner's
decision, 2026-10-14).

The account's own learner side (classes it is enrolled in) is read-only: `certver mywork`
lists its assignments and submissions (owner, 2026-11-12).
"""

import json
import os
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from certver.settings import Settings

SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.students",
    "https://www.googleapis.com/auth/classroom.rosters.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.me.readonly",
    "https://www.googleapis.com/auth/classroom.topics.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
)

# Google may return a scope under an older, equivalent name.
SCOPE_ALIASES: dict[str, frozenset[str]] = {
    "https://www.googleapis.com/auth/classroom.coursework.students": frozenset(
        {"https://www.googleapis.com/auth/classroom.student-submissions.students"}
    ),
    "https://www.googleapis.com/auth/classroom.coursework.me.readonly": frozenset(
        {"https://www.googleapis.com/auth/classroom.student-submissions.me.readonly"}
    ),
}


class AuthError(Exception):
    """Credentials are missing, revoked or lack a required scope."""


def login(settings: Settings) -> Credentials:
    """Run the browser sign-in flow and store the refresh token."""
    client_file = settings.google_oauth_client_file
    if not client_file.exists():
        raise AuthError(f"OAuth client file not found: {client_file} (see README, step 3).")

    # Accept equivalent scope names in the token response (see SCOPE_ALIASES); the granted
    # scopes are still checked below.
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"
    flow = InstalledAppFlow.from_client_secrets_file(str(client_file), scopes=list(SCOPES))
    auth_params = {"access_type": "offline", "prompt": "consent"}
    if settings.google_workspace_domain:
        auth_params["hd"] = settings.google_workspace_domain
    if settings.google_account:
        auth_params["login_hint"] = settings.google_account
    creds = flow.run_local_server(port=0, open_browser=True, **auth_params)
    missing = missing_scopes(creds)
    if missing:
        raise AuthError(
            "Google did not grant: " + ", ".join(missing) + ". Sign in again and allow all access."
        )
    _save(creds, settings.google_token_file)
    return creds


def load_credentials(settings: Settings) -> Credentials:
    """Load stored credentials, refreshing them if needed."""
    token_file = settings.google_token_file
    if not token_file.exists():
        raise AuthError("Not signed in. Run `certver auth login`.")

    creds = Credentials.from_authorized_user_file(str(token_file))
    missing = missing_scopes(creds)
    if missing:
        raise AuthError(
            "Stored token is missing scopes: "
            + ", ".join(missing)
            + ". Run `certver auth login` again."
        )
    if not creds.valid:
        if not creds.refresh_token:
            raise AuthError("Stored token has no refresh token. Run `certver auth login` again.")
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            raise AuthError(
                f"Token refresh failed ({exc}). Run `certver auth login` again."
            ) from exc
        try:
            _save(creds, token_file)
        except OSError:
            # Read-only mount (e.g. a Secret Manager volume on Cloud Run). Google refresh
            # tokens don't rotate, so the stored file stays valid without saving.
            pass
    return creds


def missing_scopes(creds: Credentials) -> list[str]:
    granted = set(getattr(creds, "granted_scopes", None) or creds.scopes or [])
    return [s for s in SCOPES if s not in granted and not (SCOPE_ALIASES.get(s, set()) & granted)]


def _save(creds: Credentials, path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(json.loads(creds.to_json()), f, indent=2)
