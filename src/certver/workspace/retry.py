"""Retry policy for Google API requests (429, 5xx, rate-limit 403s, network errors)."""

from googleapiclient.errors import HttpError
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential_jitter

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
RATE_LIMIT_REASONS = (b"ratelimitexceeded", b"userratelimitexceeded")


def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, HttpError):
        status = exc.resp.status
        if status in RETRYABLE_STATUS:
            return True
        return status == 403 and any(r in (exc.content or b"").lower() for r in RATE_LIMIT_REASONS)
    return isinstance(exc, (ConnectionError, TimeoutError))


@retry(
    retry=retry_if_exception(is_retryable),
    wait=wait_exponential_jitter(initial=1, max=30),
    stop=stop_after_attempt(5),
    reraise=True,
)
def execute(request):
    """Execute a googleapiclient request with backoff."""
    return request.execute()
