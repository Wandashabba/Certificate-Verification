import io

import httplib2
import pytest
from googleapiclient.errors import HttpError
from PIL import Image

from certver.cache import ExtractionCache
from certver.models import Attachment, Outcome
from certver.verify.submission import BudgetExhausted, Verifier
from certver.workspace.drive import DriveFile
from tests.factories import extraction, learner, rules

TITLE = "SAP Analytics Cloud Basics"


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format="PNG")
    return buf.getvalue()


class FakeExtractor:
    model = "fake-model"

    def __init__(self, result):
        self.result, self.calls = result, 0

    def extract(self, media):
        self.calls += 1
        return self.result


def _verifier(tmp_path, fetch=None, result=None, max_calls=10):
    fetch = fetch or (
        lambda fid: DriveFile(id=fid, name="shot.png", mime_type="image/png", data=_png())
    )
    extractor = FakeExtractor(result or extraction())
    cache = ExtractionCache(tmp_path / "cache.db")
    return Verifier(fetch, extractor, cache, rules(), max_calls), extractor


FILE = Attachment(kind="drive_file", id="f1", title="shot.png")


def test_pass_and_cache_hit(tmp_path):
    verifier, extractor = _verifier(tmp_path)
    assert verifier.verify((FILE,), learner(), TITLE).outcome is Outcome.PASS
    assert verifier.verify((FILE,), learner(), TITLE).outcome is Outcome.PASS
    assert extractor.calls == 1 and verifier.calls == 1


def test_link_attachment_needs_review(tmp_path):
    verifier, extractor = _verifier(tmp_path)
    link = Attachment(kind="link", url="https://credly.com/x")
    decision = verifier.verify((link,), learner(), TITLE)
    assert decision.outcome is Outcome.NEEDS_REVIEW
    assert extractor.calls == 0


def test_inaccessible_file_needs_review(tmp_path):
    def fetch(fid):
        raise HttpError(httplib2.Response({"status": 404}), b"{}")

    verifier, _ = _verifier(tmp_path, fetch=fetch)
    decision = verifier.verify((FILE,), learner(), TITLE)
    assert decision.outcome is Outcome.NEEDS_REVIEW
    assert "not accessible" in decision.checks


def test_drive_outage_propagates(tmp_path):
    def fetch(fid):
        raise HttpError(httplib2.Response({"status": 500}), b"{}")

    verifier, _ = _verifier(tmp_path, fetch=fetch)
    with pytest.raises(HttpError):
        verifier.verify((FILE,), learner(), TITLE)


def test_unsupported_file_needs_review(tmp_path):
    verifier, _ = _verifier(
        tmp_path,
        fetch=lambda fid: DriveFile(id=fid, name="a.zip", mime_type="application/zip", data=b"PK"),
    )
    assert verifier.verify((FILE,), learner(), TITLE).outcome is Outcome.NEEDS_REVIEW


def test_budget(tmp_path):
    verifier, _ = _verifier(tmp_path, max_calls=0)
    with pytest.raises(BudgetExhausted):
        verifier.verify((FILE,), learner(), TITLE)


def test_no_attachments_is_not_graded(tmp_path):
    verifier, _ = _verifier(tmp_path)
    assert verifier.verify((), learner(), TITLE).outcome is Outcome.NOT_GRADED
