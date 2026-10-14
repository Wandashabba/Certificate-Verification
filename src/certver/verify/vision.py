"""Gemini extraction step: one request per attachment, returning a validated `Extraction`.

Errors are sorted three ways:
- ExtractionError: this file can't be read automatically → the submission goes to Needs review.
- TransientExtractionError: outage or rate limit → no row; the next run retries.
- FatalExtractionError: bad key, no access or unknown model → the whole run stops.
"""

from importlib import resources

import httpx
from google import genai
from google.genai import errors, types

from certver.models import Extraction
from certver.verify.media import Media

PROMPT_VERSION = "verify_v1"
SYSTEM_PROMPT = resources.files("certver.prompts").joinpath(f"{PROMPT_VERSION}.md").read_text()
USER_PROMPT = "Report what this submitted file shows."

NETWORK_ERRORS = (httpx.TransportError, ConnectionError, TimeoutError)
FATAL_STATUS = {401, 403, 404}
DECLINED = {
    types.FinishReason.SAFETY,
    types.FinishReason.PROHIBITED_CONTENT,
    types.FinishReason.BLOCKLIST,
    types.FinishReason.SPII,
    types.FinishReason.IMAGE_SAFETY,
    types.FinishReason.IMAGE_PROHIBITED_CONTENT,
    types.FinishReason.RECITATION,
}


class ExtractionError(Exception):
    """The file can't be checked automatically; a human should look at it."""


class TransientExtractionError(Exception):
    """Temporary failure; retry on the next run."""


class FatalExtractionError(Exception):
    """Configuration problem (key, access, model); stop the run."""


def make_client(api_key: str) -> genai.Client:
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=120_000,  # ms
            retry_options=types.HttpRetryOptions(attempts=4, initial_delay=2.0, max_delay=30.0),
        ),
    )


class Extractor:
    def __init__(self, client: genai.Client, model: str) -> None:
        self._client = client
        self.model = model

    def extract(self, media: Media) -> Extraction:
        try:
            response = self._client.models.generate_content(
                model=self.model,
                contents=[
                    types.Part.from_bytes(data=media.data, mime_type=media.media_type),
                    USER_PROMPT,
                ],
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    response_schema=Extraction,
                ),
            )
        except errors.ClientError as exc:
            if exc.code in FATAL_STATUS:
                raise FatalExtractionError(f"Gemini API {exc.code}: {exc.message}") from exc
            if exc.code == 429:
                raise TransientExtractionError("Gemini rate limit or quota reached") from exc
            raise ExtractionError(f"file rejected by the API: {exc.message}") from exc
        except errors.ServerError as exc:
            raise TransientExtractionError(f"Gemini API {exc.code}") from exc
        except NETWORK_ERRORS as exc:
            raise TransientExtractionError("could not reach the Gemini API") from exc

        feedback = response.prompt_feedback
        if feedback and feedback.block_reason:
            raise ExtractionError("model declined to read this file")
        candidate = response.candidates[0] if response.candidates else None
        if candidate is None:
            raise ExtractionError("model returned no answer")
        if candidate.finish_reason in DECLINED:
            raise ExtractionError("model declined to read this file")
        if candidate.finish_reason == types.FinishReason.MAX_TOKENS:
            raise ExtractionError("model output was cut off")
        if not isinstance(response.parsed, Extraction):
            raise ExtractionError("model output did not match the expected format")
        return response.parsed
