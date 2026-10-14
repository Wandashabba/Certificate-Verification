from types import SimpleNamespace

import httpx
import pytest
from google.genai import errors, types

from certver.verify.media import Media
from certver.verify.vision import (
    SYSTEM_PROMPT,
    ExtractionError,
    Extractor,
    FatalExtractionError,
    TransientExtractionError,
)
from tests.factories import extraction

MEDIA = Media(kind="image", media_type="image/png", data=b"png-bytes")


class FakeModels:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.kwargs = response, error, None

    def generate_content(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.response


def _response(parsed=None, finish=types.FinishReason.STOP, block=None):
    return SimpleNamespace(
        parsed=parsed,
        prompt_feedback=SimpleNamespace(block_reason=block) if block else None,
        candidates=[SimpleNamespace(finish_reason=finish)],
    )


def _extractor(response=None, error=None):
    models = FakeModels(response, error)
    return Extractor(SimpleNamespace(models=models), model="gemini-3.5-flash"), models


def test_request_shape_and_result():
    ex = extraction()
    extractor, models = _extractor(_response(ex))
    assert extractor.extract(MEDIA) == ex
    kw = models.kwargs
    assert kw["model"] == "gemini-3.5-flash"
    part = kw["contents"][0]
    assert part.inline_data.mime_type == "image/png" and part.inline_data.data == b"png-bytes"
    config = kw["config"]
    assert config.system_instruction == SYSTEM_PROMPT
    assert config.response_mime_type == "application/json"
    assert config.response_schema.__name__ == "Extraction"


def test_only_the_file_is_sent_not_the_expected_learner():
    extractor, models = _extractor(_response(extraction()))
    extractor.extract(MEDIA)
    assert models.kwargs["contents"][1] == "Report what this submitted file shows."


@pytest.mark.parametrize(
    "response",
    [
        _response(None, block="SAFETY"),
        _response(None, finish=types.FinishReason.SAFETY),
        _response(None, finish=types.FinishReason.MAX_TOKENS),
        _response(None),
        SimpleNamespace(parsed=None, prompt_feedback=None, candidates=[]),
    ],
)
def test_unusable_responses_go_to_review(response):
    extractor, _ = _extractor(response)
    with pytest.raises(ExtractionError):
        extractor.extract(MEDIA)


def _client_error(code):
    return errors.ClientError(code, {"error": {"code": code, "message": "x", "status": "S"}})


def test_bad_file_goes_to_review():
    extractor, _ = _extractor(error=_client_error(400))
    with pytest.raises(ExtractionError):
        extractor.extract(MEDIA)


@pytest.mark.parametrize(
    "error",
    [
        _client_error(429),
        errors.ServerError(503, {"error": {"code": 503, "message": "x", "status": "S"}}),
        httpx.ConnectError("down"),
    ],
)
def test_outages_are_transient(error):
    extractor, _ = _extractor(error=error)
    with pytest.raises(TransientExtractionError):
        extractor.extract(MEDIA)


@pytest.mark.parametrize("code", [401, 403, 404])
def test_key_or_model_problems_are_fatal(code):
    extractor, _ = _extractor(error=_client_error(code))
    with pytest.raises(FatalExtractionError):
        extractor.extract(MEDIA)
