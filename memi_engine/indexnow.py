"""Tell search engines which pages a deploy changed, through IndexNow.

Bing, Yandex, Seznam, Naver and others share one IndexNow endpoint: a site
posts its URLs and they crawl them within hours instead of whenever they next
come round. Bing's index also serves DuckDuckGo, Ecosia and ChatGPT search.

The site proves it owns the host by serving its key at ``/<key>.txt`` (the key
is public by design). memi posts every sitemap URL once per deploy: on the
first request a new version of the game serves, so the host is known, and only
once however many worker processes start — a marker file per host and version
says it was done.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
import threading

import requests

from memi_engine import images

ENDPOINT = "https://api.indexnow.org/indexnow"
JSON = "application/json; charset=utf-8"
# What the protocol allows in one post.
MAX_URLS = 10_000
_LOCAL = re.compile(r"^(localhost|127\.\d+\.\d+\.\d+|\[::1\]|.*\.(localhost|test))$")

_log = logging.getLogger(__name__)


def valid_key(key: str) -> bool:
    """8 to 128 characters of letters, digits and dashes, as IndexNow requires."""
    return bool(re.fullmatch(r"[A-Za-z0-9-]{8,128}", key or ""))


def _marker(host: str, version: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9.-]", "_", f"{host}-{version}")
    folder = os.path.join(tempfile.gettempdir(), "memi-indexnow")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, safe)


def claim(host: str, version: str) -> bool:
    """True for the one process that should post this host's URLs this deploy."""
    if not host or _LOCAL.match(host):
        return False
    try:
        fd = os.open(_marker(host, version), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    except OSError:
        return False
    os.close(fd)
    return True


def submit(host: str, key: str, origin: str, urls: list[str], version: str) -> bool:
    """Post ``urls`` for ``host``. On failure the claim is let go, to try again."""
    body = {
        "host": host,
        "key": key,
        "keyLocation": f"{origin}/{key}.txt",
        "urlList": urls[:MAX_URLS],
    }
    try:
        resp = requests.post(
            ENDPOINT,
            json=body,
            headers={**images.HEADERS, "Content-Type": JSON},
            timeout=15,
        )
        ok = resp.status_code in (200, 202)
    except Exception:
        ok = False
    if ok:
        _log.info("IndexNow: sent %d URLs for %s", len(body["urlList"]), host)
    else:
        _log.warning("IndexNow: not accepted for %s; will retry", host)
        try:
            os.remove(_marker(host, version))
        except OSError:
            pass
    return ok


def submit_in_background(*args) -> threading.Thread:
    thread = threading.Thread(target=submit, args=args, daemon=True)
    thread.start()
    return thread
