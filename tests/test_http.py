"""Backoff behaviour seen on the real EA Hydrology API (429 after ~60 rapid requests)."""
import pytest
import requests

from sos import http


class FakeResp:
    def __init__(self, status, payload=None, headers=None):
        self.status_code = status
        self._payload = payload or {}
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def json(self):
        return self._payload


@pytest.fixture
def no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(http.time, "sleep", lambda s: slept.append(s))
    monkeypatch.setattr(http, "MIN_INTERVAL_S", 0)
    return slept


def fake_session(monkeypatch, responses):
    calls = iter(responses)

    class S:
        def get(self, *a, **k):
            return next(calls)

    monkeypatch.setattr(http, "session", lambda: S())


def test_429_honours_retry_after(monkeypatch, no_sleep):
    fake_session(monkeypatch, [FakeResp(429, headers={"Retry-After": "7"}), FakeResp(200, {"ok": 1})])
    assert http.get_json("https://environment.data.gov.uk/hydrology/x") == {"ok": 1}
    assert 7 <= no_sleep[0] < 8


def test_429_without_header_backs_off_harder(monkeypatch, no_sleep):
    fake_session(monkeypatch, [FakeResp(429), FakeResp(429), FakeResp(200, {"ok": 1})])
    assert http.get_json("https://h/x") == {"ok": 1}
    assert no_sleep[0] >= 4 and no_sleep[1] >= 8


def test_404_is_not_retried(monkeypatch, no_sleep):
    fake_session(monkeypatch, [FakeResp(404)])
    with pytest.raises(requests.HTTPError):
        http.get_json("https://h/x")
    assert no_sleep == []
