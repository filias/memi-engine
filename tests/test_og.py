"""Tests for drawn link previews, app icons, the manifest, structured data,
the category page's <h1> and the share button.

Picture downloads are replaced with in-memory images, so nothing here touches
the network.
"""

import io
import json
import re

import pytest
from PIL import Image

from memi_engine import (
    CategoryProvider,
    MemiConfig,
    create_app,
    og,
    register,
    registry,
    seo,
)


class Animals(CategoryProvider):
    key = "nature:animals"
    items = [f"Animal {i}" for i in range(30)]
    calls = 0

    def get_image(self, item):
        Animals.calls += 1
        return {"name": item, "image": f"http://img.test/{item}.jpg"}


class Flags(CategoryProvider):
    key = "flags"
    items = ["Portugal", "Slovakia"]

    def get_image(self, item):
        # SVGs can't go in a photo grid, so this category has nothing to draw.
        return {"name": item, "image": f"http://img.test/{item}.svg"}


@pytest.fixture(autouse=True)
def fake_downloads(monkeypatch):
    og.clear_cache()
    Animals.calls = 0
    downloaded = []

    def fake_get(url, **kwargs):
        downloaded.append(url)

        class Resp:
            status_code = 200
            content = _jpeg((640, 480), "red")

        return Resp()

    monkeypatch.setattr(og.requests, "get", fake_get)
    yield downloaded
    og.clear_cache()


def _jpeg(size, color):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return out.getvalue()


def make_client(**kwargs):
    register(Animals())
    register(Flags())
    defaults = dict(title="memi world", favicon_color="#0d9488")
    defaults.update(kwargs)
    return create_app(MemiConfig(**defaults)).test_client()


def html_of(client, path):
    return client.get(path).data.decode()


def jsonld_of(html):
    found = re.search(r'<script type="application/ld\+json">(.*?)</script>', html)
    return json.loads(found.group(1)) if found else None


# --- Drawing ---


def test_pick_is_stable_and_not_just_the_first_items():
    items = list(range(100))
    assert og.pick("nature:animals", items) == og.pick("nature:animals", items)
    assert og.pick("nature:animals", items) != items[: og.CANDIDATES]
    assert og.pick("flags", items) != og.pick("nature:animals", items)


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5, 6, 7])
def test_compose_is_a_preview_sized_jpeg(count):
    pictures = [Image.new("RGB", (300, 500), "blue")] * count
    img = Image.open(io.BytesIO(og.compose(pictures, "#0d9488")))
    assert img.format == "JPEG"
    assert img.size == (og.WIDTH, og.HEIGHT)


def test_transparent_pictures_go_on_white(monkeypatch):
    rgba = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    out = io.BytesIO()
    rgba.save(out, "PNG")

    class Resp:
        status_code = 200
        content = out.getvalue()

    monkeypatch.setattr(og.requests, "get", lambda url, **kw: Resp())
    picture = og._download("http://img.test/flag.png")
    assert picture.mode == "RGB"
    assert picture.getpixel((5, 5)) == (255, 255, 255)


# --- /og/<slug>.jpg and /og.jpg ---


def test_category_preview_is_drawn_from_its_pictures(fake_downloads):
    resp = make_client().get("/og/animals.jpg")
    assert resp.status_code == 200
    assert resp.mimetype == "image/jpeg"
    assert "max-age" in resp.headers["Cache-Control"]
    assert Image.open(io.BytesIO(resp.data)).size == (og.WIDTH, og.HEIGHT)
    assert fake_downloads and all("Animal" in url for url in fake_downloads)


def test_category_preview_is_drawn_once():
    client = make_client()
    client.get("/og/animals.jpg")
    calls = Animals.calls
    assert client.get("/og/animals.jpg").status_code == 200
    assert Animals.calls == calls


def test_nothing_to_draw_is_404_or_the_instance_image():
    assert make_client().get("/og/flags.jpg").status_code == 404
    og.clear_cache()
    resp = make_client(og_image="https://x.test/card.png").get("/og/flags.jpg")
    assert resp.status_code == 302
    assert resp.headers["Location"] == "https://x.test/card.png"


def test_unknown_category_preview_404():
    assert make_client().get("/og/nope.jpg").status_code == 404


def test_home_preview():
    resp = make_client().get("/og.jpg")
    assert resp.status_code == 200
    assert resp.mimetype == "image/jpeg"


def test_previews_can_be_turned_off():
    client = make_client(og_previews=False)
    assert client.get("/og/animals.jpg").status_code == 404
    assert client.get("/og.jpg").status_code == 404


# --- og:image in the head ---


def test_category_page_shares_its_own_preview():
    html = html_of(make_client(og_image="https://x.test/card.png"), "/animals")
    assert 'property="og:image" content="http://localhost/og/animals.jpg"' in html
    assert '<meta property="og:image:width" content="1200">' in html


def test_home_page_prefers_the_instance_image():
    html = html_of(make_client(og_image="https://x.test/card.png"), "/")
    assert 'property="og:image" content="https://x.test/card.png"' in html
    assert 'og:image:width' not in html


def test_home_page_without_an_image_gets_the_drawn_one():
    html = html_of(make_client(), "/")
    assert 'property="og:image" content="http://localhost/og.jpg"' in html


def test_other_language_category_uses_the_same_preview():
    html = html_of(make_client(languages={"pt": {}}), "/pt/animals")
    assert 'property="og:image" content="http://localhost/og/animals.jpg"' in html


# --- Icons and manifest ---


@pytest.mark.parametrize("size", og.ICON_SIZES)
def test_icon_png(size):
    resp = make_client().get(f"/icon-{size}.png")
    assert resp.status_code == 200
    assert resp.mimetype == "image/png"
    assert Image.open(io.BytesIO(resp.data)).size == (size, size)


def test_icon_other_sizes_404():
    assert make_client().get("/icon-100.png").status_code == 404


def test_manifest():
    resp = make_client().get("/manifest.webmanifest")
    assert resp.mimetype == "application/manifest+json"
    body = resp.get_json()
    assert body["name"] == "memi world"
    assert body["display"] == "standalone"
    assert body["theme_color"] == "#0d9488"
    sizes = {icon["sizes"] for icon in body["icons"]}
    assert {"192x192", "512x512"} <= sizes


def test_head_links_manifest_and_touch_icon():
    html = html_of(make_client(), "/")
    assert '<link rel="manifest" href="/manifest.webmanifest">' in html
    assert 'rel="apple-touch-icon" href="/icon-180.png' in html


# --- Structured data ---


def test_home_is_a_website():
    data = jsonld_of(html_of(make_client(), "/"))
    assert data["@type"] == "WebSite"
    assert data["name"] == "memi world"
    assert data["url"] == "http://localhost/"


def test_category_is_a_quiz_with_a_breadcrumb():
    data = jsonld_of(html_of(make_client(), "/animals"))
    quiz, crumbs = data["@graph"]
    assert quiz["@type"] == "Quiz"
    assert quiz["about"] == "animals"
    assert quiz["url"] == "http://localhost/animals"
    assert quiz["image"] == "http://localhost/og/animals.jpg"
    assert [i["name"] for i in crumbs["itemListElement"]] == ["memi world", "animals"]


def test_about_has_no_structured_data():
    assert jsonld_of(html_of(make_client(), "/about")) is None


def test_structured_data_cannot_close_its_script():
    class Sneaky(CategoryProvider):
        key = "</script><b>x"
        items = ["A"]

    register(Sneaky())
    client = make_client()
    slug = seo.canonical_slugs(registry.get_all())[Sneaky.key]
    html = html_of(client, f"/{slug}")
    body = re.search(r'application/ld\+json">(.*?)</script>', html, re.S).group(1)
    assert "</script" not in body
    assert jsonld_of(html)["@graph"][0]["about"] == "</script><b>x"


# --- The page's <h1> and the share button ---


def test_category_page_h1_is_the_category():
    html = html_of(make_client(), "/animals")
    assert html.count("<h1") == 1
    assert "<h1>animals</h1>" in html
    assert '<p class="site-title"><a href="/">memi world</a></p>' in html


def test_home_page_h1_is_the_game():
    html = html_of(make_client(), "/")
    assert html.count("<h1") == 1
    assert '<h1><a href="/">memi world</a></h1>' in html


def test_share_button_is_labelled_from_config():
    html = html_of(make_client(label_share="partilhar", label_link_copied="copiado"),
                   "/animals")
    assert 'id="share-btn"' in html
    # Its word for phones; its hint and name for the icon beside the question.
    assert '<span class="share-label" id="share-label">partilhar</span>' in html
    assert 'aria-label="partilhar" data-tip="partilhar"' in html
    assert 'linkCopied: "copiado"' in html


def test_preview_items_go_first():
    items = [f"x{i}" for i in range(50)]
    picked = og.pick("k", items, 6, first=["x40", "x3"])
    assert picked[:2] == ["x40", "x3"]
    assert len(set(picked)) == 6


def test_category_preview_draws_preview_items_first(fake_downloads):
    class Chosen(Animals):
        preview_items = ["Animal 29", "Animal 28", "not an item"]

    register(Chosen())
    create_app(MemiConfig(title="t")).test_client().get("/og/animals.jpg")
    assert fake_downloads[:2] == [
        "http://img.test/Animal 29.jpg",
        "http://img.test/Animal 28.jpg",
    ]


def test_drawing_stops_once_the_grid_is_full(fake_downloads):
    make_client().get("/og/animals.jpg")
    assert len(fake_downloads) == og.ROUND


# --- A shared card's preview, kept on disk ---


def _card(calls):
    def get_image(item):
        calls.append(item)
        return {"name": item, "image": f"http://img.test/{item}.png"}
    return (get_image, "Chad")


def _draw(candidate):
    return og.card_preview("card:en:flags:Chad", candidate, "https://a.test",
                           "what is it?", "flags", "memi world")


def test_a_drawn_card_is_kept_on_disk_for_every_worker(fake_downloads):
    calls = []
    first = _draw(_card(calls))
    og.clear_cache()  # another worker, or after a restart
    assert _draw(_card(calls)) == first
    assert calls == ["Chad"]


def test_the_disk_copy_is_drawn_again_after_a_day(fake_downloads, monkeypatch):
    calls = []
    _draw(_card(calls))
    og.clear_cache()
    monkeypatch.setattr(og, "DISK_TTL", -1)
    _draw(_card(calls))
    assert calls == ["Chad", "Chad"]


def test_another_site_does_not_get_this_ones_card(fake_downloads):
    calls = []
    _draw(_card(calls))
    og.clear_cache()
    og.card_preview("card:en:flags:Chad", _card(calls), "https://b.test",
                    "what is it?", "flags", "memi world")
    assert calls == ["Chad", "Chad"]


def test_a_card_without_its_picture_is_not_kept_on_disk(monkeypatch):
    monkeypatch.setattr(og, "_download", lambda url: None)
    calls = []
    _draw(_card(calls))
    og.clear_cache()
    _draw(_card(calls))
    assert calls == ["Chad", "Chad"]


def test_wikimedia_pictures_are_fetched_at_preview_size(monkeypatch):
    seen = []

    class Resp:
        status_code = 404
        content = b""

    def fake_get(url, **kw):
        seen.append(url)
        return Resp()

    monkeypatch.setattr(og.requests, "get", fake_get)
    og._download("https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/X.jpg/1280px-X.jpg")
    og._download("http://img.test/1280px-X.jpg")
    assert seen == [
        "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/X.jpg/960px-X.jpg",
        "http://img.test/1280px-X.jpg",
    ]


def test_clues_and_report_have_hover_hints():
    client = make_client(label_clues_tip="as letras", label_report_tip="avisa")
    html = html_of(client, "/animals")
    assert re.search(r'id="clue-toggle"[^>]*data-tip="as letras"', html)
    assert re.search(r'id="report-btn"[^>]*data-tip="avisa"', html)
    assert '<span class="visually-hidden" id="clue-tip">as letras</span>' in html
