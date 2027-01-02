"""A hand of an edition's own cards for its cover: /api/deck.

memi.games shows each edition's hand on the edition's card there, shuffled
(static/js/deck.js draws it), and an edition's home page can show it too.

An edition can name its cards (``MemiConfig.deck``: pictures of its own, cut
to fit). Otherwise the engine picks them from the edition's cards, a few a
category, once a day in the warm-up's thread: photographs from Wikimedia
Commons at least 960 pixels wide, public domain or CC0 first. When those are
too few it adds others, each with its credit. The hand is kept on disk, so
every worker of the edition answers the same one and a restart keeps it.
"""

from __future__ import annotations

import html
import logging
import random
import re
import time
from urllib.parse import unquote

from memi_engine import images, registry

DECK_SIZE = 30  # cards in a hand, at most
PER_CATEGORY = 3  # from one category, at most
LOOK_AT = 8  # cards looked at in each category
ENOUGH = 15  # public domain and CC0 cards below this: others fill in
MIN_WIDTH = 960  # the picture's own width: the cover asks for 960 at most
DECK_TTL = 86400  # a new hand each day
_FREE = ("pd", "cc0")
_PHOTO = (".jpg", ".jpeg", ".png", ".webp")
# A Commons picture, thumbnail or not: its hash folders and its file name.
_COMMONS = re.compile(
    r"//(?:upload|thumb)\.wikimedia\.org/wikipedia/commons/(?:thumb/)?"
    r"([0-9a-f]/[0-9a-f]{2})/([^/?#]+)"
)
_COMMONS_API = "https://commons.wikimedia.org/w/api.php"
_log = logging.getLogger(__name__)


def commons_file(url: str) -> tuple[str, str] | None:
    """A Commons picture's hash folders and file name, from any of its URLs."""
    m = _COMMONS.search(url or "")
    return (m.group(1), m.group(2)) if m else None


def thumb_template(url: str) -> str | None:
    """The picture at any width: ``{w}`` stands for it (330, 500, 960)."""
    found = commons_file(url)
    if not found:
        return None
    folders, name = found
    return (
        "https://upload.wikimedia.org/wikipedia/commons/thumb/"
        f"{folders}/{name}/{{w}}px-{name}"
    )


def _plain(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", text or ""))
    return " ".join(text.split())


def licences(names: list[str]) -> dict[str, dict]:
    """What Commons says of each file: ``{name: {licence, short, artist, width}}``.

    Kept on disk for two weeks; asked fifty files at a time.
    """
    out: dict[str, dict] = {}
    missing = []
    for name in dict.fromkeys(names):
        kept = images._store_get(f"licence|{name}")
        if isinstance(kept, dict):
            out[name] = kept
        else:
            missing.append(name)
    for start in range(0, len(missing), 50):
        batch = missing[start:start + 50]
        titles = {f"File:{unquote(n).replace('_', ' ')}": n for n in batch}
        try:
            resp = images._get(
                _COMMONS_API,
                params={
                    "action": "query",
                    "format": "json",
                    "prop": "imageinfo",
                    "iiprop": "extmetadata|size",
                    "iiextmetadatafilter": "License|LicenseShortName|Artist",
                    "titles": "|".join(titles),
                },
                headers=images.HEADERS,
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            query = resp.json().get("query", {})
        except Exception:
            _log.debug("deck: licences failed", exc_info=True)
            continue
        renamed = {n["to"]: n["from"] for n in query.get("normalized", [])}
        for page in query.get("pages", {}).values():
            title = renamed.get(page.get("title"), page.get("title"))
            name = titles.get(title)
            info = (page.get("imageinfo") or [None])[0]
            if not name or not info:
                continue
            meta = info.get("extmetadata", {})
            found = {
                "licence": meta.get("License", {}).get("value", "").lower(),
                "short": _plain(meta.get("LicenseShortName", {}).get("value", "")),
                "artist": _plain(meta.get("Artist", {}).get("value", ""))[:60],
                "width": info.get("width") or 0,
            }
            images._store_put(f"licence|{name}", found)
            out[name] = found
    return out


def build(excluded: set | frozenset = frozenset(), rng=random) -> list[dict]:
    """A new hand from the edition's cards (see the module's doc)."""
    looked = []
    keys = sorted(registry.get_all())
    rng.shuffle(keys)
    for key in keys:
        provider = registry.get(key)
        # Flags, logos and outlines: drawn on white, not cut to fill a card.
        if provider.light_bg or provider.image_outline:
            continue
        items = [i for i in provider.items if i not in excluded]
        for item in rng.sample(items, min(LOOK_AT, len(items))):
            try:
                found = provider.get_image(item)
            except Exception:
                continue
            url = (found or {}).get("image") or ""
            file = commons_file(url)
            if file and file[1].lower().endswith(_PHOTO):
                looked.append((key, item, url, file[1]))
    known = licences([name for *_, name in looked])

    def pick(free: bool, per_category: int, size: int, hand: list) -> None:
        taken = {(c["category"], c["item"]) for c in hand}
        # One picture once: the same portrait can be a card in two categories.
        shown = {c["thumb"] for c in hand}
        count: dict[str, int] = {}
        for c in hand:
            count[c["category"]] = count.get(c["category"], 0) + 1
        for key, item, url, name in looked:
            info = known.get(name)
            if len(hand) >= size or not info or (key, item) in taken:
                continue
            if thumb_template(url) in shown:
                continue
            if info["width"] < MIN_WIDTH or (info["licence"] in _FREE) != free:
                continue
            if count.get(key, 0) >= per_category:
                continue
            count[key] = count.get(key, 0) + 1
            shown.add(thumb_template(url))
            credit = "" if free else ", ".join(
                p for p in (info["artist"], info["short"]) if p
            )
            hand.append({
                "category": key, "item": item,
                "thumb": thumb_template(url), "credit": credit,
            })

    hand: list[dict] = []
    pick(True, PER_CATEGORY, DECK_SIZE, hand)
    if len(hand) < ENOUGH:
        pick(False, PER_CATEGORY, ENOUGH, hand)
    return hand


def _key(edition: str) -> str:
    return f"deck|{edition}"


def load(edition: str) -> list[dict]:
    """The edition's hand as last built, or ``[]`` before the first."""
    kept = images._store_get(_key(edition))
    return kept.get("cards", []) if isinstance(kept, dict) else []


def refresh(edition: str, excluded: set | frozenset = frozenset()) -> None:
    """Build the edition's hand again, unless today's is there."""
    kept = images._store_get(_key(edition))
    if isinstance(kept, dict) and time.time() - kept.get("built", 0) < DECK_TTL:
        return
    cards = build(excluded)
    if cards:
        images._store_put(_key(edition), {"built": time.time(), "cards": cards})
