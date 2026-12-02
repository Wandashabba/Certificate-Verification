"""Runtime settings and secrets, loaded from the environment and `.env`."""

import re
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    google_oauth_client_file: Path = Path("secrets/client_secret.json")
    google_token_file: Path = Path("secrets/token.json")
    google_account: str | None = None
    google_workspace_domain: str = "umuzi.org"
    tracker_spreadsheet_id: str | None = None
    # `certver cohorts` output: the Experience Accelerator gig & learner tracker.
    cohort_spreadsheet_id: str | None = None
    # The team's Gig Management sheet (read only): Gig Repository and Gig Tracking tabs.
    gig_management_spreadsheet_id: str | None = None
    gemini_api_key: SecretStr | None = None
    # A dated release, not a `-latest` alias, so results stay reproducible and the cache valid.
    gemini_model: str = "gemini-3.5-flash"
    rules_file: Path = Path("config/rules.yaml")
    state_dir: Path = Path(".certver")
    # The web app's records (history, follow-ups, uploads, payouts, audit log). Holds learner
    # names, so it lives in the git-ignored state folder.
    app_db: Path = Path(".certver/app.db")
    # Who the app says made a change when nobody is signed in (running on your own computer).
    app_local_user: str = "Coordinator"
    # Where the app keeps those records: "sqlite" (app_db, on this computer) or "sheet" (hidden
    # tabs of the tracker sheet; used when hosted, so nothing is lost when the server restarts).
    app_store: str = "sqlite"
    timezone: str = "Africa/Johannesburg"


def set_env_value(path: Path, key: str, value: str) -> None:
    """Set KEY=value in a .env file, replacing an existing line or appending one."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    line = f"{key}={value}"
    pattern = re.compile(rf"^{re.escape(key)}=.*$", re.M)
    text = pattern.sub(line, text) if pattern.search(text) else text.rstrip("\n") + f"\n{line}\n"
    path.write_text(text, encoding="utf-8")
