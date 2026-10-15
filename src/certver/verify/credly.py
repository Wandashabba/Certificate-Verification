"""Credly badge links: read the public badge page instead of a screenshot.

The marking guide accepts a Credly link ("click it and check the name, badge and date").
A public badge page's title says "<badge> was issued by <issuer> to <earner>.", which
gives exactly the name, the course and that it was earned. Only credly.com is fetched,
and only badges issued by SAP count.
"""

import html
import re

import httpx

from certver.models import Extraction

BADGE_ID = re.compile(
    r"^https?://(?:www\.)?credly\.com/(?:badges|earner/earned/badge)/"
    r"(?P<id>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
    re.IGNORECASE,
)
CREDLY_HOSTS = {"credly.com", "www.credly.com"}
OG_TITLE = re.compile(r'<meta\s+property="og:title"\s+content="([^"]*)"', re.IGNORECASE)
ISSUED = re.compile(r"^(?P<badge>.+?) was issued by (?P<issuer>.+?) to (?P<name>.+?)\.?$")
TRUSTED_ISSUERS = {"SAP"}


class CredlyError(Exception):
    """The link couldn't be read as an SAP Credly badge; a person should look at it."""


def is_credly(url: str | None) -> bool:
    if not url:
        return False
    host = httpx.URL(url).host.lower() if url.startswith(("http://", "https://")) else ""
    return host in CREDLY_HOSTS


class CredlyReader:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(
            timeout=20.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 CertVer"}
        )

    def read(self, url: str) -> Extraction:
        badge_id = self._badge_id(url)
        page = self._get(f"https://www.credly.com/badges/{badge_id}")
        m = OG_TITLE.search(page)
        title = html.unescape(m.group(1)).strip() if m else ""
        issued = ISSUED.match(title)
        if not issued:
            raise CredlyError("Credly page doesn't say who the badge was issued to")
        if issued["issuer"].strip() not in TRUSTED_ISSUERS:
            raise CredlyError(f"Credly badge issued by {issued['issuer']!r}, not SAP")
        assertion = self._get_json(f"https://api.credly.com/v1/obi/v2/badge_assertions/{badge_id}")
        if assertion.get("revoked"):
            raise CredlyError("Credly badge has been revoked")
        return Extraction(
            document_kind="badge",
            person_name_text=issued["name"].strip(),
            name_location="certificate_body",
            courses=[{"title": issued["badge"].strip(), "status": "completed"}],
            completion_evidence=["badge"],
            image_quality="clear",
            looks_edited=False,
            notes="Read from the public Credly badge page.",
        )

    def _badge_id(self, url: str) -> str:
        if m := BADGE_ID.match(url):
            return m["id"].lower()
        # Short links (credly.com/go/...) redirect to the badge page.
        final = str(self._head(url))
        if m := BADGE_ID.match(final):
            return m["id"].lower()
        raise CredlyError("not a Credly badge link")

    def _head(self, url: str) -> httpx.URL:
        if not is_credly(url):
            raise CredlyError("not a Credly link")
        try:
            response = self._client.get(url)
        except httpx.HTTPError as exc:
            raise CredlyError("couldn't reach Credly") from exc
        if response.url.host.lower() not in CREDLY_HOSTS:
            raise CredlyError("Credly link redirects elsewhere")
        return response.url

    def _get(self, url: str) -> str:
        try:
            response = self._client.get(url)
        except httpx.HTTPError as exc:
            raise CredlyError("couldn't reach Credly") from exc
        if response.status_code == 404:
            raise CredlyError("Credly badge not found (private or deleted)")
        if response.status_code != 200:
            raise CredlyError(f"Credly returned HTTP {response.status_code}")
        return response.text

    def _get_json(self, url: str) -> dict:
        try:
            response = self._client.get(url)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise CredlyError("couldn't read the Credly badge record") from exc
