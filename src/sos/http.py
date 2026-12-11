"""Cached, retrying downloads. Raw files are kept unchanged so every load is reproducible."""
from __future__ import annotations

import hashlib
import json
import logging
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

log = logging.getLogger(__name__)
USER_AGENT = "storm-overflow-scorecard/0.1 (open-data research)"

_session: requests.Session | None = None


def session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers["User-Agent"] = USER_AGENT
    return _session


def ea_file_url(base: str, file_name: str) -> str:
    # EA file names contain spaces; they must be percent-encoded.
    return base + quote(file_name)


# Politeness: minimum gap between API calls to the same host, and how long we will wait
# in total when a server keeps answering 429/503. The EA Hydrology API starts returning 429
# after ~60 rapid requests (seen on the first real run, 3 Dec 2026).
MIN_INTERVAL_S = 0.5
MAX_BACKOFF_S = 120
_last_call: dict[str, float] = {}


def _throttle(url: str) -> None:
    host = urlparse(url).netloc
    gap = time.monotonic() - _last_call.get(host, 0.0)
    if gap < MIN_INTERVAL_S:
        time.sleep(MIN_INTERVAL_S - gap)
    _last_call[host] = time.monotonic()


def _retry_after(r: requests.Response | None) -> float | None:
    if r is None:
        return None
    v = r.headers.get("Retry-After")
    if not v:
        return None
    try:
        return max(0.0, float(v))
    except ValueError:
        try:
            dt = parsedate_to_datetime(v)
            return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError):
            return None


def get_json(url: str, params: dict | None = None, retries: int = 8, timeout: int = 60) -> dict:
    for attempt in range(retries):
        r = None
        try:
            _throttle(url)
            r = session().get(url, params=params, timeout=timeout)
            r.raise_for_status()
            data = r.json()
            if isinstance(data, dict) and "error" in data and "features" not in data:
                raise RuntimeError(f"ArcGIS error from {url}: {data['error']}")
            return data
        except (requests.RequestException, ValueError, RuntimeError) as e:
            if attempt == retries - 1:
                raise
            status = r.status_code if r is not None else None
            if status is not None and 400 <= status < 500 and status != 429:
                raise  # a bad request will not get better by retrying
            wait = _retry_after(r)
            if wait is None:
                wait = min(MAX_BACKOFF_S, 2 ** (attempt + (2 if status in (429, 503) else 0)))
            wait = min(wait, MAX_BACKOFF_S) + random.uniform(0, 1)
            log.warning("GET %s failed (%s); retry %d/%d in %.0fs", url, e, attempt + 1, retries - 1, wait)
            time.sleep(wait)
    raise AssertionError("unreachable")


def download(url: str, dest: Path, refresh: bool = False, retries: int = 4) -> dict:
    """Download url to dest unless it already exists. Returns a manifest record."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not refresh:
        log.info("cached  %s", dest.name)
    else:
        tmp = dest.with_suffix(dest.suffix + ".part")
        for attempt in range(retries):
            try:
                with session().get(url, stream=True, timeout=300) as r:
                    r.raise_for_status()
                    with open(tmp, "wb") as fh:
                        for chunk in r.iter_content(1 << 20):
                            fh.write(chunk)
                tmp.replace(dest)
                log.info("fetched %s (%.1f MB)", dest.name, dest.stat().st_size / 1e6)
                break
            except requests.RequestException as e:
                if attempt == retries - 1:
                    raise
                wait = 2 ** attempt
                log.warning("download %s failed (%s); retrying in %ss", url, e, wait)
                time.sleep(wait)
    rec = {
        "url": url,
        "path": str(dest),
        "bytes": dest.stat().st_size,
        "sha256": sha256(dest),
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    manifest = dest.parent / "_manifest.jsonl"
    with open(manifest, "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    return rec


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
