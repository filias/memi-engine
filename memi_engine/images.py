"""Generic image fetching utilities for memi.

These functions fetch images from Wikipedia, Wikimedia Commons, TMDB,
Fandom, and other sources. They are used by CategoryProviders to
resolve item names to image URLs.
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import re
import sqlite3
import tempfile
import threading
import time
from importlib.metadata import version as _pkg_version
from urllib.parse import quote, unquote, urlparse

import requests

_VERSION = _pkg_version("memi-engine")
# Wikimedia asks every client to say who it is and how to reach its owner:
# the site, and MEMI_CONTACT (an email) when the server sets one. Kept out of
# the code, which is public.
def user_agent(contact: str = "") -> str:
    contact = contact.strip()
    about = "https://world.memi.games" + (f"; {contact}" if contact else "")
    return f"memi-engine/{_VERSION} ({about})"


HEADERS = {"User-Agent": user_agent(os.environ.get("MEMI_CONTACT", ""))}
TMDB_API_KEY = os.environ.get("TMDB_API_KEY", "")
BONES_API_URL = os.environ.get("BONES_API_URL", "http://127.0.0.1:8081")

# Wikipedia language edition used by the default image/description helpers.
# Configurable via MemiConfig.wikipedia_lang or the MEMI_WIKIPEDIA_LANG env var.
_WIKIPEDIA_LANG = os.environ.get("MEMI_WIKIPEDIA_LANG", "en")


# Language the details panel is written in: the game's own (``html_lang``).
# An article found in another edition is swapped for its counterpart here
# when one exists. ``None`` keeps whatever edition the card links to.
_DETAILS_LANG: str | None = None


# The language of the request being served, when it isn't the game's own
# (a game played in a second language, see MemiConfig.languages).
_REQUEST_DETAILS_LANG: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "memi_details_lang", default=None
)


def details_lang() -> str | None:
    """The language the details panel should be written in right now."""
    return _REQUEST_DETAILS_LANG.get() or _DETAILS_LANG


def use_details_lang(lang: str | None):
    """Write the details panel in ``lang`` for the rest of this request.

    Returns a token for :func:`reset_details_lang`.
    """
    return _REQUEST_DETAILS_LANG.set(lang.split("-")[0].lower() if lang else None)


def reset_details_lang(token) -> None:
    _REQUEST_DETAILS_LANG.reset(token)


def set_details_lang(lang: str | None) -> None:
    """Set the language of the details panel (e.g. "pt"; "pt-PT" counts as "pt")."""
    global _DETAILS_LANG
    _DETAILS_LANG = lang.split("-")[0].lower() if lang else None


def set_wikipedia_lang(lang: str) -> None:
    """Set the Wikipedia language edition used by the default helpers (e.g. "pt")."""
    global _WIKIPEDIA_LANG
    if lang:
        _WIKIPEDIA_LANG = lang


def _wiki_api() -> str:
    """Return the Wikipedia action-API endpoint for the configured language."""
    return f"https://{_WIKIPEDIA_LANG}.wikipedia.org/w/api.php"


# How wide a picture to ask Wikimedia for. Enough for the desktop layout's
# picture beside the panel and for a phone's sharp screen, and about half the
# bytes of 1280, the download being most of the wait for the next card. One
# of Wikimedia's standard thumbnail widths, which it keeps ready.
THUMB_WIDTH = 960
_OLD_THUMB = re.compile(r"(wikimedia\.org/.*/thumb/.*/)1280px-")


def card_picture(url: str) -> str:
    """A card's picture at THUMB_WIDTH, also for lookups cached at 1280."""
    return _OLD_THUMB.sub(rf"\g<1>{THUMB_WIDTH}px-", url, count=1) if url else url

# Simple in-memory cache: {key: (result, timestamp)}
_cache: dict = {}
_CACHE_TTL = 3600  # 1 hour
_FAILED_TTL = 300  # a failed or empty lookup: 5 minutes


# --- Being a polite client ---
#
# Wikimedia answers 429 to a server that asks too much, and keeps answering it
# while the asking goes on. On the first 429 every lookup to its sites stops
# for a while (its Retry-After, at least a minute), failing at once instead.
_BACKOFF_MIN = 60
_BACKOFF_DEFAULT = 300
_backoff_until: dict[str, float] = {}


_log = logging.getLogger(__name__)

# A background thread (the warm-up) can space its own requests out; players'
# requests are never slowed.
_pace = threading.local()


def pace_requests(seconds: float) -> None:
    """Space this thread's requests at least ``seconds`` apart (0: don't)."""
    _pace.interval = seconds
    _pace.last = 0.0


class RateLimited(Exception):
    """A lookup skipped: the site asked us to slow down."""


def _site(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host.endswith(("wikipedia.org", "wikimedia.org", "wikidata.org")):
        return "wikimedia"
    return host


def backoff_remaining() -> float:
    """Seconds until Wikimedia may be asked again (0 when it may now)."""
    return max(0.0, _backoff_until.get("wikimedia", 0.0) - time.time())


def _get(url: str, **kwargs):
    site = _site(url)
    if time.time() < _backoff_until.get(site, 0.0):
        raise RateLimited(site)
    interval = getattr(_pace, "interval", 0.0)
    if interval:
        wait = _pace.last + interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _pace.last = time.monotonic()
    resp = requests.get(url, **kwargs)
    if getattr(resp, "status_code", 200) == 429:
        headers = getattr(resp, "headers", None) or {}
        try:
            wait = int(headers.get("Retry-After", _BACKOFF_DEFAULT))
        except (TypeError, ValueError):
            wait = _BACKOFF_DEFAULT
        wait = max(wait, _BACKOFF_MIN)
        _backoff_until[site] = time.time() + wait
        _log.warning("%s answered 429: no lookups for %ss", site, wait)
    return resp


# What Wikipedia, Wikidata and Commons said about each card, kept on disk too:
# shared by a server's workers and its editions, and still there after a
# deploy restarts them, so a card is three slow lookups once rather than once
# an hour in every worker. MEMI_DATA_CACHE names the file ("" turns it off).
# Found answers only, for two weeks: a failed lookup is tried again, and a
# refresh that fails keeps the old answer rather than losing it.
DATA_CACHE = os.environ.get(
    "MEMI_DATA_CACHE", os.path.join(tempfile.gettempdir(), "memi-data.sqlite")
)
DATA_TTL = 14 * 86400
_MISSING = object()
_db_local = threading.local()


def _db() -> sqlite3.Connection | None:
    """This thread's connection to the disk cache, or ``None`` when it's off."""
    if not DATA_CACHE:
        return None
    if getattr(_db_local, "path", None) != DATA_CACHE:
        conn = sqlite3.connect(DATA_CACHE, timeout=2)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS cache"
            " (key TEXT PRIMARY KEY, value TEXT NOT NULL, ts REAL NOT NULL)"
        )
        _db_local.conn, _db_local.path = conn, DATA_CACHE
    return _db_local.conn


def _store_get(key: str, stale: bool = False):
    """The disk cache's fresh answer for ``key``, or ``_MISSING``.

    ``stale=True`` takes it however old: what a card had is better than
    nothing when the lookup that should have refreshed it failed.
    """
    try:
        conn = _db()
        row = conn and conn.execute(
            "SELECT value, ts FROM cache WHERE key = ?", (key,)
        ).fetchone()
    except (sqlite3.Error, OSError):
        return _MISSING
    if not row or (not stale and time.time() - row[1] > DATA_TTL):
        return _MISSING
    return json.loads(row[0])


def _store_put(key: str, value) -> None:
    """Keep ``value`` on disk; a cache that can't be written is no cache."""
    try:
        data = json.dumps(value)
        conn = _db()
        if conn:
            conn.execute(
                "INSERT OR REPLACE INTO cache (key, value, ts) VALUES (?, ?, ?)",
                (key, data, time.time()),
            )
            conn.commit()
    except (TypeError, ValueError, sqlite3.Error, OSError):
        pass


def _cached(key: str, fn):
    """Return cached result or call fn() and cache it."""
    now = time.time()
    if key in _cache:
        result, ts = _cache[key]
        if now - ts < _CACHE_TTL:
            return dict(result) if isinstance(result, dict) else result
    # Some lookups ask the configured Wikipedia edition: each edition's own.
    disk_key = f"{_WIKIPEDIA_LANG}|{key}"
    result = _store_get(disk_key)
    if isinstance(result, dict):
        _cache[key] = (result, now)
        return dict(result)
    result = fn()
    if isinstance(result, dict):
        _store_put(disk_key, result)
    else:
        # A refresh that failed keeps what the card had, until the next one.
        kept = _store_get(disk_key, stale=True)
        if isinstance(kept, dict):
            _cache[key] = (kept, now - _CACHE_TTL + _FAILED_TTL)
            return dict(kept)
        # Nothing found, or the lookup failed: try again in a few minutes,
        # not an hour, so a blip (or a 429) doesn't hide a card for long.
        _cache[key] = (result, now - _CACHE_TTL + _FAILED_TTL)
        return result
    _cache[key] = (result, now)
    if len(_cache) > 5000:
        cutoff = now - _CACHE_TTL
        to_delete = [k for k, (_, ts) in _cache.items() if ts < cutoff]
        for k in to_delete:
            del _cache[k]
    return result


# --- Wikipedia ---


def get_wikipedia_image(title: str) -> dict | None:
    """Get the main image from a Wikipedia article.

    Redirects are followed: articles get renamed ("Guimarães Castle" is now
    "Castle of Guimarães"), and a title that became a redirect would
    otherwise lose its card's picture without a word.
    """
    return _cached(f"wp_img:{title}", lambda: _fetch_wikipedia_image(title))


def _fetch_wikipedia_image(title):
    try:
        resp = _get(
            _wiki_api(),
            params={
                "action": "query",
                "titles": title,
                "prop": "pageimages",
                "pithumbsize": THUMB_WIDTH,
                "redirects": 1,
                "format": "json",
            },
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            thumb = page.get("thumbnail", {}).get("source")
            if thumb:
                page_title = page.get("title", title)
                slug = quote(page_title.replace(" ", "_"))
                return {
                    "name": page_title,
                    "image": thumb,
                    "url": f"https://{_WIKIPEDIA_LANG}.wikipedia.org/wiki/{slug}",
                }
    except Exception:
        pass
    return None


def find_wikipedia_image(query: str, lang: str | None = None) -> dict | None:
    """The lead image of the Wikipedia article ``query`` names, more forgiving.

    Unlike :func:`get_wikipedia_image` it follows redirects, and when the
    title has no picture it takes the first search result's: natural names
    ("Wawel Cathedral", "Lake Gaube") land on their article. ``lang`` picks
    the Wikipedia edition (default: the configured one).
    """
    lang = lang or _WIKIPEDIA_LANG
    return _cached(
        f"wp_find:{lang}:{query}", lambda: _fetch_found_image(query, lang)
    )


def _fetch_found_image(query, lang):
    def fetch(extra):
        resp = _get(
            f"https://{lang}.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "prop": "pageimages",
                "piprop": "thumbnail",
                "pithumbsize": THUMB_WIDTH,
                "redirects": 1,
                **extra,
            },
            headers=HEADERS,
            timeout=10,
        )
        resp.raise_for_status()
        for page in resp.json().get("query", {}).get("pages", {}).values():
            thumb = page.get("thumbnail", {}).get("source")
            if thumb:
                title = page.get("title", query)
                slug = quote(title.replace(" ", "_"))
                return {
                    "name": title,
                    "image": thumb,
                    "url": f"https://{lang}.wikipedia.org/wiki/{slug}",
                }
        return None

    try:
        return fetch({"titles": query}) or fetch(
            {"generator": "search", "gsrsearch": query, "gsrlimit": 1}
        )
    except Exception:
        return None


def get_wikipedia_file_image(filename: str) -> dict | None:
    """Get a thumbnail URL for a file hosted on English Wikipedia."""
    return _cached(
        f"wp_file:{filename}", lambda: _fetch_wikipedia_file_image(filename)
    )


def _fetch_wikipedia_file_image(filename):
    try:
        resp = _get(
            _wiki_api(),
            params={
                "action": "query",
                "titles": f"File:{filename}",
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": THUMB_WIDTH,
                "format": "json",
            },
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            if "imageinfo" in page:
                info = page["imageinfo"][0]
                thumb = info.get("thumburl") or info.get("url")
                if thumb:
                    return {"name": filename, "image": thumb}
    except Exception:
        pass
    return None


def get_wikipedia_description(title: str) -> str:
    """Get the short description of a Wikipedia article."""
    return _cached(
        f"wp_desc:{title}", lambda: _fetch_wikipedia_description(title)
    )


def _fetch_wikipedia_description(title):
    try:
        resp = _get(
            f"https://{_WIKIPEDIA_LANG}.wikipedia.org/api/rest_v1/page/summary/{title}",
            headers=HEADERS,
            timeout=5,
        )
        if resp.status_code == 200:
            return resp.json().get("description", "")
    except Exception:
        pass
    return ""


# --- Wikipedia articles (the enriched layout's details panel) ---

_WIKI_URL = re.compile(r"^https?://([a-z][a-z-]*)\.(?:m\.)?wikipedia\.org/wiki/([^?#]+)")


def wikipedia_title_from_url(url: str) -> tuple[str, str] | None:
    """``(lang, title)`` of a Wikipedia article URL, or ``None`` for any other URL.

    ``"https://pt.wikipedia.org/wiki/Torre_de_Bel%C3%A9m"`` ->
    ``("pt", "Torre de Belém")``.
    """
    match = _WIKI_URL.match(url or "")
    if not match:
        return None
    return match.group(1), unquote(match.group(2)).replace("_", " ")


# Successful lookups only: a failed request (a network blip, a rate limit)
# must not hide a card's details until the process restarts.
_article_cache: dict = {}
_ARTICLE_CACHE_MAX = 5000


def get_wikipedia_article(title: str, lang: str | None = None) -> dict | None:
    """The opening paragraph and coordinates of a Wikipedia article.

    Returns ``{"intro": str, "coords": (lat, lon) | None}``, or ``None`` when
    the lookup fails. ``lang`` defaults to the configured Wikipedia language.

    Coordinates come from the article's Wikidata item (P625) rather than from
    Wikipedia: the article's own are often only "secondary" (missing from the
    default API answer) and sometimes plainly wrong.
    """
    lang = lang or _WIKIPEDIA_LANG
    key = (title, lang)
    if key in _article_cache:
        return _article_cache[key]
    disk_key = f"article|{lang}|{title}"
    stored = _store_get(disk_key)
    if isinstance(stored, dict):
        coords = stored.get("coords")
        article = {"intro": stored.get("intro", ""),
                   "coords": tuple(coords) if coords else None}
        _article_cache[key] = article
        return article
    try:
        resp = _get(
            f"https://{lang}.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "prop": "extracts|pageprops",
                "exintro": 1,
                "explaintext": 1,
                "ppprop": "wikibase_item",
                "redirects": 1,
                "titles": title,
            },
            headers=HEADERS,
            timeout=5,
        )
        resp.raise_for_status()
        query = resp.json()["query"]
        page = next(iter(query["pages"].values()))
        if "missing" in page:
            return None
        intro = wikipedia_intro(page.get("extract", ""))
        # A minor character's title often redirects to a section of a list
        # page ("Lobot" -> "List of Star Wars characters#Lobot"): the list's
        # own opening says nothing about them, their entry there does.
        redirects = query.get("redirects") or []
        fragment = redirects[-1].get("tofragment") if redirects else None
        if fragment:
            entry = _redirect_entry(
                page.get("title", title), lang, redirects[0]["from"], fragment
            )
            if entry:
                intro = wikipedia_intro(entry)
        qid = page.get("pageprops", {}).get("wikibase_item")
        coords = None
        if qid:
            resp = _get(
                "https://www.wikidata.org/w/api.php",
                params={
                    "action": "wbgetclaims",
                    "format": "json",
                    "entity": qid,
                    "property": "P625",
                },
                headers=HEADERS,
                timeout=5,
            )
            resp.raise_for_status()
            claims = resp.json().get("claims", {}).get("P625", [])
            if claims:
                value = claims[0]["mainsnak"]["datavalue"]["value"]
                coords = (value["latitude"], value["longitude"])
    except Exception:
        # Wikipedia slow or down just as the two weeks ran out: the panel
        # keeps the summary it had rather than going blank.
        kept = _store_get(disk_key, stale=True)
        if isinstance(kept, dict):
            coords = kept.get("coords")
            return {"intro": kept.get("intro", ""),
                    "coords": tuple(coords) if coords else None}
        return None
    article = {"intro": intro, "coords": coords}
    _store_put(disk_key, article)
    if len(_article_cache) >= _ARTICLE_CACHE_MAX:
        _article_cache.clear()
    _article_cache[key] = article
    return article



# Whole-page extracts of the list pages minor characters redirect to: many
# characters share one page, so it is fetched once. Successes only.
_page_text_cache: dict = {}
_PAGE_TEXT_CACHE_MAX = 64

_HEADING = re.compile(r"^(=+)\s*(.*?)\s*=+\s*$")


def _redirect_entry(page_title: str, lang: str, name: str, fragment: str):
    """The paragraph about ``name`` on the page a redirect sent it to, or ``None``."""
    key = (page_title, lang)
    text = _page_text_cache.get(key)
    if text is None:
        try:
            resp = _get(
                f"https://{lang}.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "format": "json",
                    "prop": "extracts",
                    "explaintext": 1,
                    "exsectionformat": "wiki",
                    "titles": page_title,
                },
                headers=HEADERS,
                timeout=5,
            )
            resp.raise_for_status()
            page = next(iter(resp.json()["query"]["pages"].values()))
            text = page.get("extract") or ""
        except Exception:
            return None
        if len(_page_text_cache) >= _PAGE_TEXT_CACHE_MAX:
            _page_text_cache.clear()
        _page_text_cache[key] = text
    return find_entry(text, name, fragment)


def _plain(text: str) -> str:
    """``"Finn (Star Wars)"`` -> ``"finn"``: casefolded, minus disambiguation."""
    return " ".join(re.sub(r"\([^)]*\)", " ", text).split()).casefold()


def find_entry(extract: str, name: str, fragment: str) -> str | None:
    """The paragraph about ``name`` in a page's plain-text extract, or ``None``.

    ``extract`` keeps its ``== headings ==`` (``exsectionformat=wiki``);
    ``fragment`` is the section the redirect points at. Looks, in order, for:

    - the section headed ``fragment``, when the heading names the character
      (``=== Lobot ===``) or the section holds their entry;
    - an entry anywhere that starts with the name — a paragraph beginning
      "Cornelius Fudge – Minister for Magic…", "Lobot is…" or "The Great
      Goblin, whose…";
    - an entry for the name's last word ("Professor Binns" -> "Cuthbert Binns
      – …"), but only when exactly one entry has it: "Tonks" could be several.

    A section that is about something else ("Sundering", "Characters") is no
    answer on its own: better the page's opening than a wrong paragraph.
    """
    target = _plain(name)
    if not target:
        return None
    words = target.split()
    surname = words[-1] if len(words) > 1 and len(words[-1]) >= 4 else None

    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in extract.split("\n"):
        heading = _HEADING.match(line.strip())
        if heading:
            sections.append((heading.group(2), []))
        elif line.strip():
            sections[-1][1].append(line.strip())

    def names(para: str, who: str) -> bool:
        head = para.split(" – ", 1)[0] if " – " in para[:120] else None
        if head is not None and re.search(rf"\b{re.escape(who)}\b", _plain(head)):
            return True
        return re.match(rf"(the )?{re.escape(who)}\b", _plain(para)) is not None

    def tidy(para: str) -> str:
        # A cast list's "Jon Favreau as Pre Vizsla – …": the character only.
        head, dash, rest = para.partition(" – ")
        if dash and " as " in head:
            return head.split(" as ", 1)[1] + dash + rest
        return para

    wanted = _plain(fragment)
    for heading, paras in sections:
        if not paras or _plain(heading) != wanted:
            continue
        for para in paras:
            if names(para, target):
                return tidy(para)
        if target in wanted or wanted in target:
            return tidy(paras[0])

    every = [para for _, paras in sections[1:] for para in paras]
    for para in every:
        if names(para, target):
            return tidy(para)
    if surname:
        found = [para for para in every if names(para, surname)]
        if len(found) == 1:
            return tidy(found[0])
    return None


_langlink_cache: dict = {}


def wikipedia_langlink(title: str, from_lang: str, to_lang: str) -> str | None:
    """Title of the ``to_lang`` edition's article on the same subject, or ``None``.

    ``("Belém Tower", "en", "pt")`` -> ``"Torre de Belém"``. Found titles are
    cached; failed lookups are not, so a network blip isn't remembered (and
    one that fails keeps the title found before, however old).
    """
    if from_lang == to_lang:
        return title
    key = (title, from_lang, to_lang)
    if key in _langlink_cache:
        return _langlink_cache[key]
    disk_key = f"langlink|{from_lang}|{to_lang}|{title}"
    stored = _store_get(disk_key)
    if isinstance(stored, dict):
        _langlink_cache[key] = stored.get("title")
        return stored.get("title")
    try:
        resp = _get(
            f"https://{from_lang}.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "prop": "langlinks",
                "lllang": to_lang,
                "redirects": 1,
                "titles": title,
            },
            headers=HEADERS,
            timeout=5,
        )
        resp.raise_for_status()
        page = next(iter(resp.json()["query"]["pages"].values()))
    except Exception:
        kept = _store_get(disk_key, stale=True)
        return kept.get("title") if isinstance(kept, dict) else None
    links = page.get("langlinks") or []
    found = links[0].get("*") if links else None
    _store_put(disk_key, {"title": found})
    if len(_langlink_cache) >= _ARTICLE_CACHE_MAX:
        _langlink_cache.clear()
    _langlink_cache[key] = found
    return found


# Copulas that follow an article's subject, for the asides below ("The Cloth
# Hall (…), is a …", "A Torre de Belém (…) é uma …").
_VERB = r"(?:is|are|was|were|é|foi|são|era|eram|foram|fue|es|est|war|ist)"
# A parenthetical that is pronunciation or another language's name — "(Polish:
# Sukiennice, pronounced [sukʲɛˈɲːit͡sɛ])", "(in Polish. Kopiec Krakusa)",
# "(pronúncia: [ˈtoʁɨ])" — rather
# than content. A comma right after it belonged to the aside when the
# sentence carries on with its verb.
_ASIDE = re.compile(
    r"\s*\((?=[^()]*(?:\[|:|pronounc|pronúnc|pronunc|listen|ouvir|escutar"
    r"|\b(?:in|em|en) [^\W\d]+\.\s))[^()]*\)"
    rf"(?:,(?=\s+{_VERB}\b))?"
)
_IPA = re.compile(r"\s*\[[^\[\]]*\]")
# English pronunciation respellings ("NASH-vil", "kə-LIST-oh", "YUK-ə"), as
# the extract leaves them: right after an opening parenthesis and a space.
_RESPELL = r"(?:[A-Za-zə]+-)+[A-Za-zə]+|[A-Za-z]*ə[A-Za-zə]*"
_RESPELLING = re.compile(
    rf"\(\s+(?:{_RESPELL})(?:\s+or\s+(?:{_RESPELL}))*\s*(?:;\s*|(?=\)))"
)
_HONOURS = re.compile(r"(?:\s+[A-Z][A-Za-z]{0,6}\s+•)+\s+[A-Z][A-Za-z]{0,6}(?=[\s,(])")
# A full stop that ends a sentence, not an abbreviation ("St. Mary's", "Sr.
# Jesus", "séc. XVI", "ul. Lipowa") or an initial ("Jan A. Kowalski", "D.
# Manuel", "n. 1950").
_SENTENCE_END = re.compile(
    r"(?<!\bSt\.)(?<!\bSr\.)(?<!\bSt[oa]\.)(?<!\bMt\.)(?<!\bDr\.)"
    r"(?<!\bProf\.)(?<!\bséc\.)(?<!\bul\.)(?<!\blit\.)(?<!\b[A-Za-z]\.)"
    r"(?<=[.!?])\s+(?=[A-ZÀ-ÝŁŚŻŹĆŃ])"
)


def wikipedia_intro(extract: str, limit: int = 600) -> str:
    """First paragraph of a plain-text extract, minus pronunciation asides.

    Trimmed to whole sentences within ``limit`` characters (the first sentence
    is always kept).
    """
    para = next((p.strip() for p in extract.split("\n") if p.strip()), "")
    # Transcriptions go first: they can hold parentheses of their own
    # ("[ˈspɔɾtĩɡ(ɨ)]") that would stop the aside around them from matching.
    para = _IPA.sub("", para)
    # Respellings, and separators orphaned by what the extract already dropped:
    # "Nashville ( NASH-vil)", "Huston ( HEW-stən; August 5, 1906 – …)",
    # "Gamelan (;Javanese: …)".
    para = _RESPELLING.sub("(", para)
    para = re.sub(r"\(\s*[;,]\s*", "(", para)
    # Innermost asides first, so nested ones — "(Polish: […]; colloquially
    # kremówka (Polish: […]))" — peel away level by level.
    for _ in range(3):
        para = _ASIDE.sub("", para)
    # Honours after a name: "Sporting Clube de Portugal ComC • MHIH • OB".
    para = _HONOURS.sub("", para)
    # Whatever is left of an aside that never closed ("Napoleonka (Polish: ;
    # colloquially kremówka is a …"): drop it up to its verb, within the
    # sentence.
    para = re.sub(
        rf"\s*\((?![^()]*\))[^().]*?[;:][^().]*?(?=\s{_VERB}\b)", "", para
    )
    # An aside emptied of everything but punctuation: "Lisboa ( ) é …".
    para = re.sub(r"\s*\([\s,;:]*\)", "", para)
    para = re.sub(r"\s+([,.;])", r"\1", re.sub(r"\s{2,}", " ", para)).strip()
    # A quoted name leading the paragraph: "”Manggha” Museum …".
    para = re.sub(r'^["“”„]([^"“”„]+)["“”„]', r"\1", para)
    if len(para) <= limit:
        return para
    sentences = _SENTENCE_END.split(para)
    kept = sentences[0]
    for sentence in sentences[1:]:
        if len(kept) + 1 + len(sentence) > limit:
            break
        kept += " " + sentence
    return kept


# --- Wikimedia Commons ---


def get_commons_file_image(filename: str) -> dict | None:
    """Get a thumbnail URL for a Wikimedia Commons file."""
    return _cached(
        f"commons:{filename}", lambda: _fetch_commons_file_image(filename)
    )


def _fetch_commons_file_image(filename):
    try:
        resp = _get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "titles": f"File:{filename}",
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": THUMB_WIDTH,
                "format": "json",
            },
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            if "imageinfo" in page:
                info = page["imageinfo"][0]
                thumb = info.get("thumburl") or info.get("url")
                if thumb:
                    slug = quote(filename.replace(" ", "_"))
                    return {
                        "name": filename,
                        "image": thumb,
                        "url": f"https://commons.wikimedia.org/wiki/File:{slug}",
                    }
    except Exception:
        pass
    return None


# --- TMDB ---


def get_tmdb_image(title: str, image_type: str = "backdrop") -> dict | None:
    """Search TMDB for a movie and return its backdrop or poster."""
    return _cached(
        f"tmdb:{title}:{image_type}",
        lambda: _fetch_tmdb_image(title, image_type),
    )


def _fetch_tmdb_image(title, image_type="backdrop"):
    if not TMDB_API_KEY:
        return None
    search_term = title.split("(")[0].strip()
    try:
        resp = _get(
            "https://api.themoviedb.org/3/search/movie",
            params={"query": search_term},
            headers={**HEADERS, "Authorization": f"Bearer {TMDB_API_KEY}"},
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        results = resp.json().get("results", [])
        if not results:
            return None
        movie = results[0]
        path = (
            movie.get("backdrop_path")
            if image_type == "backdrop"
            else movie.get("poster_path")
        )
        if not path:
            path = movie.get("poster_path") or movie.get("backdrop_path")
        if not path:
            return None
        size = "w780" if image_type == "backdrop" else "w500"
        return {"name": title, "image": f"https://image.tmdb.org/t/p/{size}{path}"}
    except Exception:
        return None


def get_tmdb_tv_image(title: str, image_type: str = "backdrop") -> dict | None:
    """Search TMDB for a TV show and return its backdrop or poster."""
    return _cached(
        f"tmdb_tv:{title}:{image_type}",
        lambda: _fetch_tmdb_tv_image(title, image_type),
    )


def _fetch_tmdb_tv_image(title, image_type="backdrop"):
    if not TMDB_API_KEY:
        return None
    search_term = title.split("(")[0].strip()
    try:
        resp = _get(
            "https://api.themoviedb.org/3/search/tv",
            params={"query": search_term},
            headers={**HEADERS, "Authorization": f"Bearer {TMDB_API_KEY}"},
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        results = resp.json().get("results", [])
        if not results:
            return None
        show = results[0]
        path = (
            show.get("backdrop_path")
            if image_type == "backdrop"
            else show.get("poster_path")
        )
        if not path:
            path = show.get("poster_path") or show.get("backdrop_path")
        if not path:
            return None
        size = "w780" if image_type == "backdrop" else "w500"
        return {"name": title, "image": f"https://image.tmdb.org/t/p/{size}{path}"}
    except Exception:
        return None


# --- Fandom ---


def get_fandom_image(title: str, wiki: str) -> dict | None:
    """Get an image from a Fandom wiki."""
    return _cached(
        f"fandom:{wiki}:{title}", lambda: _fetch_fandom_image(title, wiki)
    )


def _fetch_fandom_image(title, wiki):
    clean = title.split("(")[0].strip().replace(" ", "_")
    try:
        resp = _get(
            f"https://{wiki}.fandom.com/api.php",
            params={"action": "imageserving", "wisTitle": clean, "format": "json"},
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        image_url = data.get("image", {}).get("imageserving")
        if image_url:
            image_url = image_url.split("/revision/")[0]
            return {"name": title, "image": image_url}
    except Exception:
        pass
    return None


# --- Specialized fetchers ---


def get_dino_image(name: str) -> dict | None:
    """Search Wikimedia Commons for a dinosaur life restoration."""
    return _cached(f"dino:{name}", lambda: _fetch_dino_image(name))


def _fetch_dino_image(name):
    try:
        resp = _get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srnamespace": 6,
                "srsearch": f"{name} restoration OR reconstruction OR paleoart",
                "srlimit": 10,
                "format": "json",
            },
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        results = resp.json().get("query", {}).get("search", [])
        name_lower = name.lower().split()[0]
        skip = ["skeleton", "skull", "fossil", "bone", "tooth", "mount", "cast"]
        chosen = None
        for r in results:
            title = r["title"].lower()
            if name_lower in title and not any(bad in title for bad in skip):
                chosen = r["title"]
                break
        if not chosen:
            return None
        result = get_commons_file_image(chosen.replace("File:", ""))
        if result:
            result["name"] = name
        return result
    except Exception:
        return None


def get_river_map(title: str) -> dict | None:
    """Find a river map/basin image from Wikipedia."""
    try:
        resp = _get(
            _wiki_api(),
            params={
                "action": "query",
                "titles": title,
                "prop": "images",
                "imlimit": 100,
                "format": "json",
            },
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        pages = resp.json().get("query", {}).get("pages", {})
        map_keywords = ["map", "basin", "watershed", "course", "locator"]
        map_files = []
        river_name = (
            title.split("(")[0]
            .replace("River", "")
            .replace("river", "")
            .strip()
            .lower()
        )
        for page in pages.values():
            for img in page.get("images", []):
                fname = img["title"].lower()
                is_map = any(kw in fname for kw in map_keywords)
                if is_map and "commons-logo" not in fname:
                    map_files.append(img["title"])
        if not map_files:
            return None
        chosen = None
        for f in map_files:
            if any(word in f.lower() for word in river_name.split() if len(word) > 2):
                chosen = f
                break
        if not chosen:
            chosen = map_files[0]
        resp2 = _get(
            _wiki_api(),
            params={
                "action": "query",
                "titles": chosen,
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": THUMB_WIDTH,
                "format": "json",
            },
            headers=HEADERS,
            timeout=10,
        )
        if resp2.status_code != 200:
            return None
        pages2 = resp2.json().get("query", {}).get("pages", {})
        for page in pages2.values():
            if "imageinfo" in page:
                thumb = page["imageinfo"][0].get("thumburl")
                if thumb:
                    return {"name": title, "image": thumb}
    except Exception:
        pass
    return None


def get_country_shape(country: str) -> dict | None:
    """Fetch an orthographic projection map of a country."""
    return _cached(f"shape:{country}", lambda: _fetch_country_shape(country))


def _fetch_country_shape(country):
    filename = f"File:{country} (orthographic projection).svg"
    try:
        resp = _get(
            _wiki_api(),
            params={
                "action": "query",
                "titles": filename,
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": THUMB_WIDTH,
                "format": "json",
            },
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            if "imageinfo" in page:
                thumb = page["imageinfo"][0].get("thumburl")
                if thumb:
                    return {"name": country, "image": thumb}
    except Exception:
        pass
    return None


def get_grays_anatomy_image(title: str) -> dict | None:
    """Search Commons for a Gray's Anatomy illustration."""
    try:
        search_term = title.split("(")[0].strip()
        resp = _get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srnamespace": 6,
                "srsearch": f'"Gray\'s Anatomy" {search_term} png',
                "srlimit": 5,
                "format": "json",
            },
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        results = resp.json().get("query", {}).get("search", [])
        if not results:
            return None
        chosen = results[0]["title"]
        for r in results:
            if search_term.lower().split()[0] in r["title"].lower():
                chosen = r["title"]
                break
        return get_commons_file_image(chosen.replace("File:", ""))
    except Exception:
        return None


def get_bone_image(bone_id: str) -> dict | None:
    """Fetch a bone image from the Bones API."""
    try:
        resp = _get(
            f"{BONES_API_URL}/bones/{bone_id}", headers=HEADERS, timeout=10
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not data.get("has_image"):
            return None
        return {
            "name": data["name"],
            "image": f"/api/bones/image/{bone_id}",
            "tag": data.get("region", ""),
        }
    except Exception:
        return None


def get_album_cover(album_name: str, mbid: str | None) -> dict | None:
    """Get an album cover from Cover Art Archive using a MusicBrainz ID."""
    if not mbid:
        return None
    return {
        "name": album_name,
        "image": f"https://coverartarchive.org/release-group/{mbid}/front-500",
    }


def get_logo_image(title: str) -> dict | None:
    """Search a Wikipedia article for logo images."""
    try:
        resp = _get(
            _wiki_api(),
            params={
                "action": "query",
                "titles": title,
                "prop": "images",
                "imlimit": 50,
                "format": "json",
            },
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code != 200:
            return None
        pages = resp.json().get("query", {}).get("pages", {})
        logo_files = []
        name_lower = title.split("(")[0].strip().lower()
        for page in pages.values():
            for img in page.get("images", []):
                fname = img["title"].lower()
                if "logo" in fname and "commons-logo" not in fname:
                    logo_files.append(img["title"])
        if not logo_files:
            return None
        logo_file = None
        for f in logo_files:
            if any(
                word in f.lower() for word in name_lower.split() if len(word) > 2
            ):
                logo_file = f
                break
        if not logo_file:
            logo_file = logo_files[0]
        resp2 = _get(
            _wiki_api(),
            params={
                "action": "query",
                "titles": logo_file,
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": THUMB_WIDTH,
                "format": "json",
            },
            headers=HEADERS,
            timeout=10,
        )
        if resp2.status_code != 200:
            return None
        pages2 = resp2.json().get("query", {}).get("pages", {})
        for page in pages2.values():
            if "imageinfo" in page:
                thumb = page["imageinfo"][0].get("thumburl")
                if thumb:
                    return {"name": title, "image": thumb}
    except Exception:
        pass
    return None
