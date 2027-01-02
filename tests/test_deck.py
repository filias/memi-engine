"""The cover's cards: /api/deck and how the engine picks them."""

import random

from memi_engine import CategoryProvider, MemiConfig, create_app, deck, register, seo

COMMONS = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/{0}.jpg/960px-{0}.jpg"
ANIMALS = [f"Animal{i}" for i in range(10)]
PEOPLE = ["Ada", "Alan", "Grace"]


class Animals(CategoryProvider):
    key = "nature:animals"
    items = ANIMALS

    def get_image(self, item):
        return {"name": item, "image": COMMONS.format(item)}


class People(CategoryProvider):
    key = "people"
    items = PEOPLE
    question = "who is it?"

    def get_image(self, item):
        return {"name": item, "image": COMMONS.format(item)}


class Flags(CategoryProvider):
    key = "flags"
    items = ["Chad"]
    light_bg = True

    def get_image(self, item):
        return {"name": item, "image": COMMONS.format(item)}


def fake_licences(free=(), narrow=()):
    def licences(names):
        return {
            n: {
                "licence": "pd" if n.split(".")[0] in free else "cc-by-sa-4.0",
                "short": "Public domain" if n.split(".")[0] in free else "CC BY-SA 4.0",
                "artist": "Someone",
                "width": 500 if n.split(".")[0] in narrow else 2000,
            }
            for n in names
        }
    return licences


def test_commons_file_and_any_width():
    url = COMMONS.format("Red_panda")
    assert deck.commons_file(url) == ("a/ab", "Red_panda.jpg")
    assert deck.thumb_template(url) == (
        "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/"
        "Red_panda.jpg/{w}px-Red_panda.jpg"
    )
    original = "https://upload.wikimedia.org/wikipedia/commons/6/6e/Frog.jpg"
    assert deck.thumb_template(original).endswith("/6/6e/Frog.jpg/{w}px-Frog.jpg")
    local = "https://upload.wikimedia.org/wikipedia/en/a/ab/Logo.jpg"
    assert deck.commons_file(local) is None  # English Wikipedia's own, often not free
    assert deck.commons_file("http://img.test/x.jpg") is None


def test_free_pictures_first_a_few_a_category(monkeypatch):
    register(Animals())
    register(People())
    register(Flags())
    monkeypatch.setattr(deck, "licences", fake_licences(free=ANIMALS + PEOPLE))
    monkeypatch.setattr(deck, "ENOUGH", 5)
    hand = deck.build(rng=random.Random(1))
    assert {c["category"] for c in hand} == {"nature:animals", "people"}  # no flags
    assert sum(c["category"] == "nature:animals" for c in hand) == deck.PER_CATEGORY
    assert all(c["credit"] == "" for c in hand)
    assert all("{w}px-" in c["thumb"] for c in hand)


class Heroes(CategoryProvider):
    key = "heroes"
    items = ["Ada"]

    def get_image(self, item):
        return {"name": item, "image": COMMONS.format(item)}


def test_a_picture_in_two_categories_is_dealt_once(monkeypatch):
    register(People())
    register(Heroes())
    monkeypatch.setattr(deck, "licences", fake_licences(free=PEOPLE))
    hand = deck.build(rng=random.Random(3))
    assert sum(c["item"] == "Ada" for c in hand) == 1


def test_others_fill_in_with_their_credit(monkeypatch):
    register(Animals())
    register(People())
    monkeypatch.setattr(
        deck, "licences", fake_licences(free=["Ada"], narrow=["Animal0"])
    )
    hand = deck.build(rng=random.Random(2))
    free = [c for c in hand if not c["credit"]]
    assert [c["item"] for c in free] == ["Ada"]
    assert len(hand) == 1 + deck.PER_CATEGORY + 2  # people: Ada plus two others
    assert all(c["credit"] == "Someone, CC BY-SA 4.0" for c in hand if c["credit"])
    assert "Animal0" not in {c["item"] for c in hand}  # too narrow


def test_the_hand_is_kept_and_answered(monkeypatch):
    register(Animals())
    register(People())
    monkeypatch.setattr(deck, "licences", fake_licences(free=ANIMALS + PEOPLE))
    deck.refresh("ed1")
    kept = deck.load("ed1")
    assert kept and deck.load("other") == []
    monkeypatch.setattr(deck, "build", lambda *a, **k: 1 / 0)
    deck.refresh("ed1")  # today's is there: not built again

    from memi_engine import app as app_module

    monkeypatch.setattr(app_module, "_edition_id", lambda: "ed1")
    client = create_app(MemiConfig(site_url="https://x.memi.games")).test_client()
    resp = client.get("/api/deck")
    assert resp.headers["Access-Control-Allow-Origin"] == "*"
    cards = resp.get_json()["cards"]
    assert len(cards) == len(kept)
    person = next(c for c in cards if c["c"] == "people")
    assert person["seal"] == "who is it?"
    item = next(k["item"] for k in kept if k["category"] == "people")
    code = seo.card_code("people", item)
    assert person["u"] == f"https://x.memi.games/people/c/{code}"
    animal = next(c for c in cards if c["c"] == "nature:animals")
    assert animal["seal"] == "what is it?" and "{w}" in animal["thumb"]


def test_an_edition_names_its_own_cards():
    register(Animals())
    register(People())
    config = MemiConfig(site_url="https://x.memi.games", deck=[
        {"category": "people", "item": "Ada", "img": "/static/deck/ada.jpg", "w": 1},
        {"category": "people", "item": "Nobody", "img": "/static/deck/n.jpg"},
        {"category": "nature:animals", "item": "Animal1",
         "img": "https://elsewhere.test/a.jpg", "pos": "50% 20%"},
    ])
    cards = create_app(config).test_client().get("/api/deck").get_json()["cards"]
    assert [c.get("img") for c in cards] == [
        "https://x.memi.games/static/deck/ada.jpg", "https://elsewhere.test/a.jpg"
    ]  # a card not in the game is left out
    assert cards[0]["w"] == 1 and cards[1]["pos"] == "50% 20%"


def test_no_hand_yet():
    register(Animals())
    client = create_app(MemiConfig()).test_client()
    assert client.get("/api/deck").get_json() == {"cards": []}


def test_the_deck_script_ships_with_the_engine():
    client = create_app(MemiConfig()).test_client()
    assert client.get("/static/js/deck.js").status_code == 200
