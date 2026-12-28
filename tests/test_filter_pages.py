"""Filter option pages: /flags/africa, the game with one filter option on."""

import json
import re

import pytest

from memi_engine import CategoryProvider, MemiConfig, create_app, register, seo

AFRICA = ["Angola", "Benin", "Chad", "Egypt", "Ghana", "Kenya"]
EUROPE = ["Austria", "Belgium", "Croatia", "Denmark", "Estonia", "France"]
TINY = ["Fiji", "Samoa"]


class Flags(CategoryProvider):
    key = "geography:flags"
    items = AFRICA + EUROPE + TINY
    filters = {
        "continents": {"africa": AFRICA, "europe": EUROPE, "oceania": TINY},
        # Everything: no narrower than the category page itself.
        "difficulty": {"any": AFRICA + EUROPE + TINY},
    }

    def get_image(self, item):
        return {"name": item, "image": f"http://img.test/{item}.png"}


class Eras(CategoryProvider):
    key = "history:events"
    items = [f"Event {n}" for n in range(12)]
    filters = {
        "eras": {"modern": [f"Event {n}" for n in range(6)]},
        # Same option name in a second filter: needs the filter in its slug.
        "regions": {"modern": [f"Event {n}" for n in range(6, 12)]},
    }

    def get_image(self, item):
        return {"name": item, "image": f"http://img.test/{item}.png"}


def make_client(**kwargs):
    register(Flags())
    register(Eras())
    defaults = dict(
        title="memi world",
        subtitle="practise your memory",
        description="Free picture quiz.",
        filter_page_min=5,
    )
    defaults.update(kwargs)
    return create_app(MemiConfig(**defaults)).test_client()


@pytest.fixture
def client():
    return make_client()


def text(client, path):
    resp = client.get(path)
    assert resp.status_code == 200, path
    return resp.data.decode()


def test_options_big_enough_and_narrower_than_the_category_get_a_page():
    register(Flags())
    pages = seo.filter_pages({"geography:flags": Flags()}, min_items=5)
    assert list(pages["geography:flags"]) == ["africa", "europe"]
    assert pages["geography:flags"]["africa"] == {
        "filter": "continents", "option": "africa", "items": AFRICA,
    }


def test_two_filters_with_one_option_name_keep_apart():
    pages = seo.filter_pages({"history:events": Eras()}, min_items=5)
    assert list(pages["history:events"]) == ["modern", "regions-modern"]


def test_filter_page_has_its_own_title_description_and_canonical(client):
    html = text(client, "/flags/africa")
    assert "<title>flags: africa — memi world</title>" in html
    description = "flags: africa (6). Free picture quiz."
    assert f'<meta name="description" content="{description}">' in html
    assert '<link rel="canonical" href="http://localhost/flags/africa">' in html
    assert "<h1>flags: africa</h1>" in html


def test_filter_page_lists_only_its_cards(client):
    html = text(client, "/flags/africa")
    contents = re.search(r'class="category-contents">.*?<p>(.*?)</p>', html, re.S)
    assert contents.group(1) == " · ".join(AFRICA)


def test_filter_page_opens_the_game_with_its_option_on(client):
    html = text(client, "/flags/africa")
    assert 'var INITIAL_CATEGORY = "geography:flags";' in html
    assert 'var INITIAL_FILTERS = {"continents": ["africa"]};' in html


def test_address_bar_knows_which_options_have_a_page(client):
    html = text(client, "/flags")
    pages = json.loads(re.search(r"var FILTER_PAGES = (.*?);\n", html).group(1))
    assert pages["geography:flags"] == {
        "continents": {"africa": "africa", "europe": "europe"}
    }
    assert pages["history:events"] == {
        "eras": {"modern": "modern"}, "regions": {"modern": "regions-modern"}
    }


def test_category_and_filter_pages_link_each_other(client):
    nav = re.search(
        r'class="category-filters">(.*?)</nav>', text(client, "/flags"), re.S
    )
    assert re.findall(r'href="([^"]+)"', nav.group(1)) == [
        "/flags/africa", "/flags/europe",
    ]
    nav = re.search(
        r'class="category-filters">(.*?)</nav>', text(client, "/flags/africa"), re.S
    )
    assert re.findall(r'href="([^"]+)"', nav.group(1)) == ["/flags", "/flags/europe"]


def test_breadcrumb_runs_through_the_category(client):
    html = text(client, "/flags/africa")
    ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    crumbs = json.loads(ld.group(1))["@graph"][1]["itemListElement"]
    assert [(c["position"], c["name"], c["item"]) for c in crumbs] == [
        (1, "memi world", "http://localhost/"),
        (2, "flags", "http://localhost/flags"),
        (3, "africa", "http://localhost/flags/africa"),
    ]


def test_preview_is_the_categorys(client):
    html = text(client, "/flags/africa")
    assert 'content="http://localhost/og/flags.jpg"' in html


def test_too_small_whole_or_unknown_options_have_no_page(client):
    for path in ("/flags/oceania", "/flags/any", "/flags/narnia", "/nope/africa"):
        assert client.get(path).status_code == 404, path


def test_an_older_slug_canonicalises_to_the_preferred_one(client):
    html = text(client, "/geography-flags/africa")
    assert '<link rel="canonical" href="http://localhost/flags/africa">' in html


def test_sitemap_lists_filter_pages_after_the_categories(client):
    xml = client.get("/sitemap.xml").data.decode()
    locs = re.findall(r"<loc>([^<]+)</loc>", xml)
    assert locs[-4:] == [
        "http://localhost/events/modern",
        "http://localhost/events/regions-modern",
        "http://localhost/flags/africa",
        "http://localhost/flags/europe",
    ]
    assert "http://localhost/flags/oceania" not in locs


def test_patterns_are_the_games_to_set():
    c = make_client(
        filter_title="{category} quiz: {option} | {title}",
        filter_description="{count} {category} from {option}.",
    )
    html = text(c, "/flags/europe")
    assert "<title>flags quiz: europe | memi world</title>" in html
    assert '<meta name="description" content="6 flags from europe.">' in html


def test_filter_pages_can_be_turned_off():
    c = make_client(filter_pages=False)
    assert c.get("/flags/africa").status_code == 404
    assert "/flags/africa" not in c.get("/sitemap.xml").data.decode()
    assert "category-filters" not in text(c, "/flags")


def test_filter_pages_in_a_second_language():
    c = make_client(
        html_lang="pt",
        filter_description="{category}: {option} ({count}) — pt",
        languages={"en": {"filter_description": "{category}: {option} ({count}) — en"}},
    )
    assert "flags: africa (6) — pt" in text(c, "/flags/africa")
    html = text(c, "/en/flags/africa")
    assert "flags: africa (6) — en" in html
    assert '<link rel="canonical" href="http://localhost/en/flags/africa">' in html
    xml = c.get("/sitemap.xml").data.decode()
    assert "http://localhost/en/flags/africa" in xml
