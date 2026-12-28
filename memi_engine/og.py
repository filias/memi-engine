"""Link-preview images and app icons, drawn on the server.

A link shared in WhatsApp, Slack or a Reddit post is judged by its picture.
Without one it shows as a line of text, so every page gets one, made from the
game's own cards: a category's preview is a grid of six of its pictures, the
home page's a picture from each of six categories. Which pictures is decided
by a seeded shuffle, so the preview stays the same from one share to the next
but isn't just the first few items of the list (a row of big cats, every
time, for "animals").

Pictures come from each provider's own ``get_image``, so a category whose
images live on Commons, TMDB or the instance's static folder previews the
same way it plays.
"""

from __future__ import annotations

import io
import random
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

from memi_engine import images

WIDTH, HEIGHT = 1200, 630  # what Facebook, LinkedIn, X and WhatsApp all crop to
GAP = 6
TILES = 6
# Items tried to fill the six tiles: some have no picture, and an SVG (flags,
# shapes, maps) can't be drawn into a photo grid.
CANDIDATES = 18
# A preview that found no pictures is tried again after this long, in case the
# network was the reason.
RETRY_AFTER = 600
MAX_BYTES = 8_000_000
# Pictures fetched at once: the six needed and a spare or two.
ROUND = 8

ICON_SIZES = (180, 192, 512)

# A candidate is a way to get one picture: (get_image, item).
Candidate = tuple[Callable[[str], dict | None], str]

_cache: dict[str, tuple[bytes | None, float]] = {}
_lock = threading.Lock()


def pick(seed: str, items: Sequence, n: int = CANDIDATES, first=()) -> list:
    """``n`` of ``items`` in an order that depends only on ``seed``.

    ``first`` (a provider's ``preview_items``) go ahead of the rest, in the
    order given: a game's own choice of what its category looks like.
    """
    first = [i for i in first if i in items]  # a renamed or removed item
    rest = [i for i in items if i not in set(first)]
    random.Random(seed).shuffle(rest)
    return (list(first) + rest)[:n]


def _download(url: str) -> Image.Image | None:
    if not url or url.split("?")[0].lower().endswith(".svg"):
        return None
    try:
        resp = requests.get(url, headers=images.HEADERS, timeout=8)
        if resp.status_code != 200 or len(resp.content) > MAX_BYTES:
            return None
        img = Image.open(io.BytesIO(resp.content))
        img.load()
    except Exception:
        return None
    # Flags and logos are often transparent PNGs: on white, as on the card.
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        flat = Image.new("RGB", img.size, "white")
        flat.paste(img, mask=img.getchannel("A"))
        return flat
    return img.convert("RGB")


def _picture(candidate: Candidate, base_url: str) -> Image.Image | None:
    get_image, item = candidate
    try:
        found = get_image(item)
    except Exception:
        return None
    if not found or not found.get("image"):
        return None
    return _download(urljoin(base_url + "/", found["image"]))


def _grid(count: int) -> tuple[int, int]:
    """Columns and rows for ``count`` pictures (1 to 6)."""
    return {1: (1, 1), 2: (2, 1), 3: (3, 1), 4: (2, 2), 5: (2, 2)}.get(count, (3, 2))


def compose(pictures: list[Image.Image], color: str) -> bytes:
    """The preview: pictures in a grid on the game's colour, with its badge."""
    pictures = pictures[:TILES]
    cols, rows = _grid(len(pictures))
    pictures = pictures[: cols * rows]
    canvas = Image.new("RGB", (WIDTH, HEIGHT), color)
    tile_w = (WIDTH - GAP * (cols + 1)) // cols
    tile_h = (HEIGHT - GAP * (rows + 1)) // rows
    for i, picture in enumerate(pictures):
        col, row = i % cols, i // cols
        tile = ImageOps.fit(picture, (tile_w, tile_h), Image.Resampling.LANCZOS)
        canvas.paste(tile, (GAP + col * (tile_w + GAP), GAP + row * (tile_h + GAP)))
    badge = icon_image(112, color)
    canvas.paste(badge, (24, HEIGHT - 24 - 112), badge)
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=85, optimize=True)
    return out.getvalue()


def compose_card(
    picture: Image.Image | None, color: str, outline: bool = False
) -> bytes:
    """One card's preview: its whole picture on a white card, on the game's colour.

    Fitted, not cropped: a flag or a portrait cut to fill the frame would lose
    the very part that is the question. ``outline`` (a category's
    ``image_outline``) draws its edge, as the card does, for white flags.

    With no picture (an SVG, or a host that turns servers away) the card shows
    a big question mark instead: still a card to guess, never the answer and
    never the site's own picture, which says nothing about the question.
    """
    canvas = Image.new("RGB", (WIDTH, HEIGHT), color)
    inset, pad = 28, 24
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        (inset, inset, WIDTH - inset, HEIGHT - inset), radius=28, fill="white"
    )
    if picture is None:
        font = ImageFont.load_default(size=420)
        draw.text(
            (WIDTH / 2, HEIGHT / 2), "?", font=font, fill=color, anchor="mm",
            stroke_width=10, stroke_fill=color,
        )
    else:
        box = (WIDTH - 2 * (inset + pad), HEIGHT - 2 * (inset + pad))
        shown = ImageOps.contain(picture, box, Image.Resampling.LANCZOS)
        left, top = (WIDTH - shown.width) // 2, (HEIGHT - shown.height) // 2
        canvas.paste(shown, (left, top))
        if outline:
            draw.rectangle(
                (left - 1, top - 1, left + shown.width, top + shown.height),
                outline=(170, 170, 170), width=2,
            )
    badge = icon_image(96, color)
    canvas.paste(badge, (inset + 12, HEIGHT - inset - 12 - 96), badge)
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=85, optimize=True)
    return out.getvalue()


def card_preview(
    cache_key: str,
    candidate: Candidate,
    color: str,
    base_url: str,
    outline: bool = False,
) -> bytes:
    """A shared card's preview: its picture, or a question mark without one.

    The question mark is kept only for a while, then the picture is tried
    again, in case the network was the reason.
    """
    with _lock:
        cached = _cache.get(cache_key)
    if cached and (cached[0] is not None or time.time() - cached[1] < RETRY_AFTER):
        return cached[0] or compose_card(None, color)
    picture = _picture(candidate, base_url)
    data = compose_card(picture, color, outline)
    with _lock:
        _cache[cache_key] = (data if picture is not None else None, time.time())
    return data


def preview(
    cache_key: str, candidates: Sequence[Candidate], color: str, base_url: str
) -> bytes | None:
    """A JPEG preview from the first pictures ``candidates`` yield, or None.

    Drawn once and kept: a shared link is fetched by every chat app it lands
    in, and the pictures behind it rarely change.
    """
    with _lock:
        cached = _cache.get(cache_key)
    if cached and (cached[0] is not None or time.time() - cached[1] < RETRY_AFTER):
        return cached[0]
    # In rounds, stopping once there are enough: most items have a picture,
    # so the first round usually fills the grid.
    pictures: list[Image.Image] = []
    with ThreadPoolExecutor(max_workers=ROUND) as pool:
        for start in range(0, len(candidates), ROUND):
            batch = candidates[start : start + ROUND]
            found = pool.map(lambda c: _picture(c, base_url), batch)
            pictures += [p for p in found if p is not None]
            if len(pictures) >= TILES:
                break
    pictures = pictures[:TILES]
    data = compose(pictures, color) if pictures else None
    with _lock:
        _cache[cache_key] = (data, time.time())
    return data


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def icon_image(size: int, color: str) -> Image.Image:
    """The favicon as a picture: a rounded square in the game's colour, "m"."""
    # Drawn at 4x and scaled down, for smooth corners.
    big = size * 4
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=big * 14 // 64, fill=color)
    font = ImageFont.load_default(size=big * 40 // 64)
    # The favicon's "m" is bold; the built-in font isn't, so thicken it.
    draw.text(
        (big / 2, big * 46 / 64), "m", font=font, fill="white", anchor="ms",
        stroke_width=max(1, big // 64), stroke_fill="white",
    )
    return img.resize((size, size), Image.Resampling.LANCZOS)


def icon_png(size: int, color: str) -> bytes:
    out = io.BytesIO()
    icon_image(size, color).save(out, "PNG", optimize=True)
    return out.getvalue()
