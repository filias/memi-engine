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

import functools
import hashlib
import io
import os
import random
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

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

# Drawn card previews also go to disk, where every worker of the site finds
# them and a restart doesn't lose them. Chat apps (WhatsApp, Signal) give up
# on a preview that takes more than a few seconds, and drawing one from cold
# means fetching its picture. MEMI_OG_CACHE names the folder; kept a day, so
# a card whose picture an edition changes is drawn again by the next day.
DISK_CACHE = os.environ.get(
    "MEMI_OG_CACHE", os.path.join(tempfile.gettempdir(), "memi-og")
)
DISK_TTL = 86400
# Wikimedia's thumbnails come at set widths. The card's picture is drawn about
# 600 pixels wide, so the 960 one is plenty; a lookup cached before 0.19.0
# still names the 1280 one.
_WIKIMEDIA_THUMB = "/1280px-"
_PREVIEW_THUMB = "/960px-"


def _disk_path(key: str) -> str:
    name = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    return os.path.join(DISK_CACHE, name + ".jpg")


def _disk_get(key: str) -> bytes | None:
    path = _disk_path(key)
    try:
        if time.time() - os.path.getmtime(path) > DISK_TTL:
            return None
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _disk_put(key: str, data: bytes) -> None:
    try:
        os.makedirs(DISK_CACHE, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=DISK_CACHE, suffix=".part")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, _disk_path(key))  # whole or not at all, for the other workers
    except OSError:
        pass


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
    if "wikimedia.org/" in url and _WIKIMEDIA_THUMB in url:
        url = url.replace(_WIKIMEDIA_THUMB, _PREVIEW_THUMB, 1)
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


# --- A shared card: the memi card (design "C4": a card dealt on a table) ---
#
# The card to guess lies face up on a light table, a memi card back beside it,
# and the question is a round seal on its corner. Black, white and greys: the
# picture is the only colour. The square picture a phone shares is drawn the
# same way in the browser (static/js/app.js, drawShareCard), which can read
# pictures the server can't; this is the link preview, 1200×630.

TABLE = "#e2e1dd"
INK = "#151515"
CHARCOAL = "#222222"
GREY = "#707070"
WELL = "#f4f3f1"
FONT_FILE = os.path.join(
    os.path.dirname(__file__), "static", "fonts", "bricolage-card.ttf"
)
SCALE = 2  # drawn at twice the size and scaled down, for smooth edges


@functools.lru_cache(maxsize=32)
def card_font(size: int) -> ImageFont.FreeTypeFont:
    """Bricolage Grotesque, bold and a little condensed (static/fonts, OFL)."""
    return ImageFont.truetype(FONT_FILE, size)


def seal_lines(question: str, font_size: int, width: float) -> tuple[list[str], int]:
    """The question in one or two balanced lines, and the size that fits ``width``."""
    words = question.split()
    options = [[question]]
    for k in range(1, len(words)):
        options.append([" ".join(words[:k]), " ".join(words[k:])])
    size = font_size
    while True:
        font = card_font(size)
        best = min(options, key=lambda ls: max(font.getlength(x) for x in ls))
        if max(font.getlength(x) for x in best) <= width or size <= 24:
            return best, size
        size -= 2


def _rgba(color: str, alpha: float = 1.0) -> tuple[int, int, int, int]:
    color = color.lstrip("#")
    return (*(int(color[k : k + 2], 16) for k in (0, 2, 4)), round(255 * alpha))


def _spaced(draw, xy, text, font, fill, spacing=0.0, anchor="ls"):
    """Text with letter-spacing, which Pillow doesn't do: a letter at a time."""
    width = sum(font.getlength(c) for c in text) + spacing * (len(text) - 1)
    x, y = xy
    if anchor[0] == "r":
        x -= width
    elif anchor[0] == "m":
        x -= width / 2
    for c in text:
        draw.text((x, y), c, font=font, fill=fill, anchor="l" + anchor[1])
        x += font.getlength(c) + spacing
    return width


def _centred_glyph(draw, box, text, font, fill):
    """``text`` centred on its own ink in ``box``, not on the line's height."""
    left, top, right, bottom = font.getbbox(text, anchor="ls")
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    draw.text((cx - (left + right) / 2, cy - (top + bottom) / 2), text,
              font=font, fill=fill, anchor="ls")


def _place(canvas, layer, left, top, angle, shadow=None):
    """Paste ``layer`` turned ``angle`` degrees clockwise about its centre, as
    CSS would place a box at ``left``, ``top`` with ``rotate(angle)``.
    ``shadow`` is (offset down, blur, opacity)."""
    cx, cy = left + layer.width / 2, top + layer.height / 2
    turned = layer.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=True)
    x, y = round(cx - turned.width / 2), round(cy - turned.height / 2)
    if shadow:
        dy, blur, alpha = shadow
        pad = blur * 3
        shade = Image.new("RGBA", (turned.width + 2 * pad, turned.height + 2 * pad))
        mask = turned.getchannel("A").point(lambda a: round(a * alpha))
        shade.paste((0, 0, 0, 255), (pad, pad), mask)
        shade = shade.filter(ImageFilter.GaussianBlur(blur / 2))
        canvas.alpha_composite(shade, (x - pad, y - pad + dy))
    canvas.alpha_composite(turned, (x, y))


def _card_back(w, h, radius, inset, m_size):
    s = SCALE
    layer = Image.new("RGBA", (w * s, h * s))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle(
        (0, 0, w * s - 1, h * s - 1), radius=radius * s, fill=CHARCOAL
    )
    draw.rounded_rectangle(
        (inset * s, inset * s, (w - inset) * s, (h - inset) * s),
        radius=(radius - inset // 2) * s, outline=_rgba("#fbf9f4", 0.45), width=2 * s,
    )
    _centred_glyph(draw, (0, 0, w * s, h * s), "m", card_font(m_size * s),
                   _rgba("#fbf9f4", 0.4))
    return layer


def _badge(draw, x, y, size, s=SCALE):
    draw.rounded_rectangle((x * s, y * s, (x + size) * s, (y + size) * s),
                           radius=size * s // 4, fill=CHARCOAL)
    _centred_glyph(draw, (x * s, y * s, (x + size) * s, (y + size) * s), "m",
                   card_font(round(size * 0.72) * s), "white")


def _well(layer, box, radius, pad, picture, outline):
    """The picture, whole, on a light well; a question mark without one."""
    s = SCALE
    draw = ImageDraw.Draw(layer)
    x0, y0, x1, y1 = (v * s for v in box)
    draw.rounded_rectangle((x0, y0, x1, y1), radius=radius * s, fill=WELL)
    inner = (x1 - x0 - 2 * pad * s, y1 - y0 - 2 * pad * s)
    if picture is None:
        font = card_font(round(inner[1] * 0.6))
        _centred_glyph(draw, (x0, y0, x1, y1), "?", font, CHARCOAL)
        return
    shown = ImageOps.contain(picture, inner, Image.Resampling.LANCZOS)
    left = x0 + (x1 - x0 - shown.width) // 2
    top = y0 + (y1 - y0 - shown.height) // 2
    layer.paste(shown, (left, top))
    if outline:  # a white flag's edge, as the game draws it
        draw.rectangle((left - s, top - s, left + shown.width, top + shown.height),
                       outline=(200, 200, 200, 255), width=2 * s)


def _seal(canvas, left, top, diameter, angle, question, font_size):
    """The question on a round seal. A circle looks the same turned, so only
    its words are: a thin ring turned by resampling would come out wobbly."""
    s = SCALE
    d = diameter * s
    disk = Image.new("RGBA", (d, d))
    draw = ImageDraw.Draw(disk)
    draw.ellipse((0, 0, d - 1, d - 1), fill="white")
    ring = 14 * s
    draw.ellipse((ring, ring, d - ring, d - ring), outline=CHARCOAL, width=2 * s)
    _place(canvas, disk, left, top, 0, (12 * s, 30 * s, 0.16))
    words = Image.new("RGBA", (d, d))
    draw = ImageDraw.Draw(words)
    lines, size = seal_lines(question, font_size * s, d * 0.72)
    font = card_font(size)
    step = size * 0.9
    ascent = font.getbbox("h", anchor="ls")[1]  # negative: above the baseline
    block = step * (len(lines) - 1) - ascent
    y = (d - block) / 2 - ascent
    for line in lines:
        _spaced(draw, (d / 2, y), line, font, INK, spacing=-2 * s, anchor="ms")
        y += step
    _place(canvas, words, left, top, angle)


def compose_card(
    picture: Image.Image | None,
    question: str,
    category: str,
    title: str,
    outline: bool = False,
) -> bytes:
    """A shared card's link preview: the memi card dealt on the table.

    Its picture whole (a flag or a portrait cut to fill the frame would lose
    the very part that is the question); with none (an SVG, or a host that
    turns servers away), a question mark in its place. ``outline`` (the
    category's ``image_outline``) draws the picture's edge, for white flags.
    """
    s = SCALE
    canvas = Image.new("RGBA", (WIDTH * s, HEIGHT * s), TABLE)
    _place(canvas, _card_back(720, 490, 34, 20, 150), 110 * s, 70 * s, 6,
           (12 * s, 34 * s, 0.14))
    front = Image.new("RGBA", (720 * s, 490 * s))
    draw = ImageDraw.Draw(front)
    draw.rounded_rectangle(
        (0, 0, 720 * s - 1, 490 * s - 1), radius=34 * s, fill="white"
    )
    _badge(draw, 24, 24, 52)
    _well(front, (94, 24, 696, 466), 18, 20, picture, outline)
    _place(canvas, front, 60 * s, 75 * s, -3, (18 * s, 50 * s, 0.18))
    _seal(canvas, 820 * s, 70 * s, 300, 6, question, 76)
    draw = ImageDraw.Draw(canvas)
    right, bottom = (WIDTH - 50) * s, (HEIGHT - 50) * s
    # A long category ("characters › lord of the rings") shrinks rather than
    # run under the front card.
    label, size = category.upper(), 22
    while size > 14 and (
        card_font(size * s).getlength(label) + 3 * s * len(label) > 330 * s
    ):
        size -= 1
    _spaced(draw, (right, bottom), label, card_font(size * s), GREY,
            spacing=3 * s, anchor="rs")
    _spaced(draw, (right, bottom - 40 * s), title, card_font(34 * s), INK,
            spacing=3 * s, anchor="rs")
    out = io.BytesIO()
    canvas.convert("RGB").resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS).save(
        out, "JPEG", quality=88, optimize=True
    )
    return out.getvalue()


def answer_lines(
    answer: str, font_size: int, width: float, most: int = 3
) -> tuple[list[str], int]:
    """The answer in as few lines as fit ``width`` (at most ``most``), at the
    largest size that fits; a word too long for a line gets its own."""
    words = answer.split() or [answer]
    size = font_size
    while True:
        font = card_font(size)
        lines: list[str] = []
        for word in words:
            line = f"{lines[-1]} {word}" if lines else word
            if lines and font.getlength(line) <= width:
                lines[-1] = line
            else:
                lines.append(word)
        fits = all(font.getlength(x) <= width for x in lines)
        if (fits and len(lines) <= most) or size <= 28:
            return lines[:most], size
        size -= 2


def compose_answer(
    picture: Image.Image | None,
    answer: str,
    tag: str,
    category: str,
    title: str,
    outline: bool = False,
) -> bytes:
    """A revealed card's link preview: the card as the game deals it, and in
    the seal's place what it is, its answer and its tag, as the panel shows
    them once revealed."""
    s = SCALE
    canvas = Image.new("RGBA", (WIDTH * s, HEIGHT * s), TABLE)
    _place(canvas, _card_back(720, 490, 34, 20, 150), 110 * s, 70 * s, 6,
           (12 * s, 34 * s, 0.14))
    front = Image.new("RGBA", (720 * s, 490 * s))
    draw = ImageDraw.Draw(front)
    draw.rounded_rectangle(
        (0, 0, 720 * s - 1, 490 * s - 1), radius=34 * s, fill="white"
    )
    _badge(draw, 24, 24, 52)
    _well(front, (94, 24, 696, 466), 18, 20, picture, outline)
    _place(canvas, front, 60 * s, 75 * s, -3, (18 * s, 50 * s, 0.18))
    draw = ImageDraw.Draw(canvas)
    # The answer, then its tag, in the column right of the cards.
    left, width = 872 * s, 288 * s
    lines, size = answer_lines(answer, 64 * s, width)
    font = card_font(size)
    step = round(size * 1.02)
    tag_font = card_font(26 * s)
    tag_lines = answer_lines(tag, 26 * s, width, most=2)[0] if tag else []
    block = step * len(lines) + (18 * s + 34 * s * len(tag_lines) if tag_lines else 0)
    y = max(110 * s, (400 * s - block) // 2 + 60 * s) + size
    for line in lines:
        _spaced(draw, (left, y), line, font, INK, spacing=-1 * s)
        y += step
    y += 18 * s - step + 34 * s
    for line in tag_lines:
        draw.text((left, y), line, font=tag_font, fill=GREY, anchor="ls")
        y += 34 * s
    right, bottom = (WIDTH - 50) * s, (HEIGHT - 50) * s
    label, size = category.upper(), 22
    while size > 14 and (
        card_font(size * s).getlength(label) + 3 * s * len(label) > 330 * s
    ):
        size -= 1
    _spaced(draw, (right, bottom), label, card_font(size * s), GREY,
            spacing=3 * s, anchor="rs")
    _spaced(draw, (right, bottom - 40 * s), title, card_font(34 * s), INK,
            spacing=3 * s, anchor="rs")
    out = io.BytesIO()
    canvas.convert("RGB").resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS).save(
        out, "JPEG", quality=88, optimize=True
    )
    return out.getvalue()


def answer_preview(
    cache_key: str,
    candidate: Candidate,
    base_url: str,
    answer: str,
    tag: str,
    category: str,
    title: str,
    outline: bool = False,
) -> bytes:
    """A revealed card's preview: as :func:`card_preview`, with its answer."""
    with _lock:
        cached = _cache.get(cache_key)
    if cached and (cached[0] is not None or time.time() - cached[1] < RETRY_AFTER):
        return cached[0] or compose_answer(None, answer, tag, category, title)
    disk_key = "\0".join(("answer", base_url, cache_key, answer, tag, category, title))
    data = _disk_get(disk_key)
    if data is not None:
        with _lock:
            _cache[cache_key] = (data, time.time())
        return data
    picture = _picture(candidate, base_url)
    data = compose_answer(picture, answer, tag, category, title, outline)
    with _lock:
        _cache[cache_key] = (data if picture is not None else None, time.time())
    if picture is not None:
        _disk_put(disk_key, data)
    return data


def card_preview(
    cache_key: str,
    candidate: Candidate,
    base_url: str,
    question: str,
    category: str,
    title: str,
    outline: bool = False,
) -> bytes:
    """A shared card's preview: its picture, or a question mark without one.

    The question mark is kept only for a while, then the picture is tried
    again, in case the network was the reason.
    """
    with _lock:
        cached = _cache.get(cache_key)
    if cached and (cached[0] is not None or time.time() - cached[1] < RETRY_AFTER):
        return cached[0] or compose_card(None, question, category, title)
    # On disk by everything the drawing shows, and the site: editions on one
    # server share the folder.
    disk_key = "\0".join((base_url, cache_key, question, category, title))
    data = _disk_get(disk_key)
    if data is not None:
        with _lock:
            _cache[cache_key] = (data, time.time())
        return data
    picture = _picture(candidate, base_url)
    data = compose_card(picture, question, category, title, outline)
    with _lock:
        _cache[cache_key] = (data if picture is not None else None, time.time())
    if picture is not None:
        _disk_put(disk_key, data)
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
