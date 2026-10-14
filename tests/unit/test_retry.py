import httplib2
import pytest
from googleapiclient.errors import HttpError

from certver.workspace.retry import is_retryable


def _http_error(status, content=b"{}"):
    return HttpError(httplib2.Response({"status": status}), content)


@pytest.mark.parametrize("status", [429, 500, 503])
def test_transient_statuses_retry(status):
    assert is_retryable(_http_error(status))


def test_rate_limit_403_retries():
    body = b'{"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}'
    assert is_retryable(_http_error(403, body))


@pytest.mark.parametrize("status", [400, 401, 404])
def test_client_errors_do_not_retry(status):
    assert not is_retryable(_http_error(status))


def test_permission_403_does_not_retry():
    assert not is_retryable(_http_error(403, b'{"error": {"errors": [{"reason": "forbidden"}]}}'))


def test_network_errors_retry():
    assert is_retryable(ConnectionResetError())
    assert not is_retryable(ValueError())
