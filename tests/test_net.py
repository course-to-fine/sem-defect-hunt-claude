"""Transport retries, call timeouts, and flushed operator logs."""

from __future__ import annotations

import io

import pytest

from semhunt.twin import (
    TWIN_CONNECT_TIMEOUT_S,
    TWIN_READ_TIMEOUT_S,
    apply_client_timeout,
    transport_retry_delay_s,
    with_retry,
)


class ConnectError(Exception):
    pass


class ReadTimeout(Exception):
    pass


class _Echo(io.StringIO):
    def __init__(self) -> None:
        super().__init__()
        self.n_flush = 0

    def flush(self) -> None:
        self.n_flush += 1
        super().flush()


def test_transport_retry_policy() -> None:
    assert transport_retry_delay_s(ConnectError("down"), 0, method="POST") == 2.0
    assert transport_retry_delay_s(ConnectError("down"), 2, method="POST") == 8.0
    assert transport_retry_delay_s(ConnectionRefusedError("no"), 0, method="POST") == 2.0
    assert transport_retry_delay_s(ReadTimeout("slow"), 0, method="POST") is None
    assert transport_retry_delay_s(ReadTimeout("slow"), 0, method="GET") == 2.0
    assert transport_retry_delay_s(TimeoutError("slow"), 0, method="POST") is None
    assert transport_retry_delay_s(TimeoutError("slow"), 0, method="get") == 2.0
    assert transport_retry_delay_s(ValueError("no"), 0, method="GET") is None

    class _Refusal(Exception):
        def __init__(self) -> None:
            super().__init__("refused")
            self.status = 422

    assert transport_retry_delay_s(_Refusal(), 0, method="GET") is None


def test_httpx_timeout_classes_match_policy() -> None:
    httpx = pytest.importorskip("httpx")
    assert transport_retry_delay_s(httpx.ConnectTimeout("x"), 0, method="POST") == 2.0
    assert transport_retry_delay_s(httpx.ConnectError("x"), 0, method="POST") == 2.0
    assert transport_retry_delay_s(httpx.PoolTimeout("x"), 0, method="POST") == 2.0
    assert transport_retry_delay_s(httpx.ReadTimeout("x"), 0, method="POST") is None
    assert transport_retry_delay_s(httpx.ReadTimeout("x"), 0, method="GET") == 2.0
    assert transport_retry_delay_s(httpx.WriteTimeout("x"), 0, method="POST") is None
    assert (
        transport_retry_delay_s(httpx.RemoteProtocolError("x"), 0, method="GET") == 2.0
    )
    assert (
        transport_retry_delay_s(httpx.RemoteProtocolError("x"), 0, method="POST")
        is None
    )


def test_with_retry_repeats_connect_on_a_write() -> None:
    calls: list[str] = []
    slept: list[float] = []

    def _request(method: str, path: str, **kw: object) -> dict[str, object]:
        calls.append(method)
        if len(calls) < 2:
            raise ConnectError("down")
        return {"ok": True}

    wrapped = with_retry(_request, attempts=3, sleep=slept.append)
    assert wrapped("POST", "/v1/sessions/abc/controls") == {"ok": True}
    assert calls == ["POST", "POST"]
    assert slept == [2.0]


def test_with_retry_does_not_repeat_a_write_read_timeout() -> None:
    calls = 0

    def _request(method: str, path: str, **kw: object) -> None:
        nonlocal calls
        calls += 1
        raise ReadTimeout("held")

    with pytest.raises(ReadTimeout):
        with_retry(_request, attempts=4, sleep=lambda _s: None)(
            "POST", "/v1/sessions/abc/wait"
        )
    assert calls == 1


def test_with_retry_repeats_a_get_read_timeout() -> None:
    calls = 0

    def _request(method: str, path: str, **kw: object) -> bytes:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise ReadTimeout("held")
        return b"png"

    out = with_retry(_request, attempts=4, sleep=lambda _s: None)(
        "GET", "/v1/sessions/abc/image"
    )
    assert out == b"png"
    assert calls == 3


def test_apply_client_timeout_splits_connect_and_read() -> None:
    httpx = pytest.importorskip("httpx")

    class _Holder:
        def __init__(self) -> None:
            self.http = httpx.Client(timeout=120.0)

    client = _Holder()
    try:
        apply_client_timeout(client)
        assert float(client.http.timeout.connect) == TWIN_CONNECT_TIMEOUT_S
        assert float(client.http.timeout.read) == TWIN_READ_TIMEOUT_S
    finally:
        client.http.close()

