import httpx
import pytest

from certver.models import Attachment, Outcome
from certver.verify.credly import CredlyError, CredlyReader, is_credly
from tests.factories import learner, rules

BADGE = "6e615ec3-288b-4cbb-8108-7e1b681236ca"
URL = f"https://www.credly.com/badges/{BADGE}/public_url"
TITLE = "SAP Certified - Implementation Consultant - End-to-End Business Processes in SAP"


def _page(title):
    return f'<html><head><meta property="og:title" content="{title}"></head></html>'


def _reader(og_title=None, status=200, revoked=False):
    og_title = og_title or f"{TITLE} was issued by SAP to Thandi Nkosi."

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.credly.com":
            return httpx.Response(200, json={"revoked": revoked})
        return httpx.Response(status, text=_page(og_title))

    return CredlyReader(httpx.Client(transport=httpx.MockTransport(handler)))


def test_reads_name_badge_and_completion():
    ex = _reader().read(URL)
    assert ex.person_name_text == "Thandi Nkosi"
    assert [(c.title, c.status) for c in ex.courses] == [(TITLE, "completed")]


def test_html_entities_are_decoded():
    ex = _reader(f"{TITLE} was issued by SAP to Zo&#235; O&#39;Brien.").read(URL)
    assert ex.person_name_text == "Zoë O'Brien"


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"og_title": f"{TITLE} was issued by Acme to Thandi Nkosi."}, "not SAP"),
        ({"og_title": "Something else"}, "who the badge was issued to"),
        ({"status": 404}, "not found"),
        ({"revoked": True}, "revoked"),
    ],
)
def test_anything_doubtful_is_an_error(kwargs, message):
    with pytest.raises(CredlyError, match=message):
        _reader(**kwargs).read(URL)


def test_only_credly_links_are_followed():
    assert is_credly(URL)
    assert not is_credly("https://credly.com.evil.example/badges/x")
    assert not is_credly("https://example.com/badges/x")
    assert not is_credly(None)


def test_credly_link_is_checked_like_a_certificate(tmp_path):
    from certver.cache import ExtractionCache
    from certver.verify.submission import Verifier

    verifier = Verifier(
        fetch=lambda fid: None,
        extractor=None,
        cache=ExtractionCache(tmp_path / "c.db"),
        rules=rules(),
        max_calls=0,
        credly=_reader(),
    )
    link = Attachment(kind="link", url=URL, title="Credly")
    title = "Course 3: Implementation Consultant - End-to-End Business Processes in SAP"
    assert verifier.verify((link,), learner(), title).outcome is Outcome.PASS
    # A badge earned by someone else fails on the name.
    other = learner("Sipho", "Mokoena", "u2")
    assert verifier.verify((link,), other, title).reason_code == "name_mismatch"
