"""Sharing a card: /flags/c/<code> opens that card for a friend to answer."""

import io
import re

import pytest
from PIL import Image

from memi_engine import CategoryProvider, MemiConfig, create_app, og, register, seo

FLAGS = ["Angola", "Benin", "Chad", "Egypt", "Ghana", "Kenya", "Mali", "Togo"]


class Flags(CategoryProvider):
    key = "geography:flags"
    items = FLAGS
    filters = {"continents": {"africa": FLAGS[:6]}}

    def get_image(self, item):
        return {"name": item, "image": f"http://img.test/{item}.png"}


class People(CategoryProvider):
    key = "history:people"
    items = ["Ada Lovelace", "Alan Turing"]
    question = "who is it?"
    translations = {"en": {"who is it?": "who is this?"}}

    def get_image(self, item):
        return {"name": item, "image": f"http://img.test/{item}.png"}


def make_client(**kwargs):
    register(Flags())
    register(People())
    defaults = dict(title="memi world", subtitle="practise your memory",
                    description="Free picture quiz.")
    defaults.update(kwargs)
    return create_app(MemiConfig(**defaults)).test_client()


@pytest.fixture
def client():
    og.clear_cache()
    return make_client()


CHAD = seo.card_code("geography:flags", "Chad")


def test_codes_are_short_stable_and_not_the_answer():
    assert CHAD == seo.card_code("geography:flags", "Chad")
    assert len(CHAD) == 8 and "chad" not in CHAD.lower()
    assert CHAD != seo.card_code("geography:capitals", "Chad")
    codes = {seo.card_code("geography:flags", i) for i in FLAGS}
    assert len(codes) == len(FLAGS)


def test_every_card_carries_its_share_code(client):
    data = client.get("/api/random?cats=geography:flags").get_json()
    assert data["share"] == seo.card_code("geography:flags", data["item"])


def test_a_shared_card_is_dealt_first(client):
    for _ in range(5):
        url = f"/api/random?cats=geography:flags&card={CHAD}"
        assert client.get(url).get_json()["item"] == "Chad"


def test_even_outside_the_filters(client):
    togo = seo.card_code("geography:flags", "Togo")
    url = f"/api/random?cats=geography:flags&continents=africa&card={togo}"
    assert client.get(url).get_json()["item"] == "Togo"


def test_an_unknown_code_deals_as_usual(client):
    data = client.get("/api/random?cats=geography:flags&card=nope").get_json()
    assert data["item"] in FLAGS


def test_card_page_asks_without_answering(client):
    resp = client.get(f"/flags/c/{CHAD}")
    assert resp.status_code == 200
    html = resp.data.decode()
    assert "<title>What is it? — flags · memi world</title>" in html
    assert f'var INITIAL_CARD = "{CHAD}";' in html
    assert 'var INITIAL_CATEGORY = "geography:flags";' in html
    head = html.split("</head>")[0]
    assert "Chad" not in head


def test_card_page_previews_as_its_own_picture(client):
    html = client.get(f"/flags/c/{CHAD}").data.decode()
    image = f"http://localhost/og/c/flags/{CHAD}.jpg"
    assert f'property="og:image" content="{image}"' in html
    assert 'property="og:image:width" content="1200"' in html


def test_card_page_is_kept_out_of_search(client):
    html = client.get(f"/flags/c/{CHAD}").data.decode()
    assert '<meta name="robots" content="noindex">' in html
    assert "/c/" not in client.get("/sitemap.xml").data.decode()
    # Ordinary pages stay indexable.
    assert 'name="robots"' not in client.get("/flags").data.decode()


def test_the_categorys_question_and_description(client):
    c = make_client(category_descriptions={"history:people": "Famous people."})
    code = seo.card_code("history:people", "Alan Turing")
    html = c.get(f"/people/c/{code}").data.decode()
    assert "<title>Who is it? — people · memi world</title>" in html
    assert '<meta name="description" content="Famous people.">' in html


def test_in_a_second_language():
    c = make_client(html_lang="pt", languages={"en": {}})
    code = seo.card_code("history:people", "Alan Turing")
    html = c.get(f"/en/people/c/{code}").data.decode()
    assert "<title>Who is this? — people · memi world</title>" in html


def test_a_card_taken_out_opens_its_category(client):
    resp = client.get("/flags/c/00000000")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/flags")
    assert client.get(f"/nope/c/{CHAD}").status_code == 404


def test_preview_image_is_drawn_from_the_card(client, monkeypatch):
    seen = []

    def fake_picture(candidate, base_url):
        get_image, item = candidate
        seen.append(item)
        return Image.new("RGB", (300, 200), "red")

    monkeypatch.setattr(og, "_picture", fake_picture)
    resp = client.get(f"/og/c/flags/{CHAD}.jpg")
    assert resp.status_code == 200 and resp.mimetype == "image/jpeg"
    assert seen == ["Chad"]
    assert Image.open(io.BytesIO(resp.data)).size == (1200, 630)


def test_a_card_whose_picture_cant_be_drawn_previews_as_a_question_mark(
    client, monkeypatch
):
    # Not the category's grid (it could show the answer) nor the site's own
    # picture: the memi card, a question mark where its picture would be.
    monkeypatch.setattr(og, "_picture", lambda c, b: None)
    monkeypatch.setattr(
        og, "preview", lambda *a: pytest.fail("no category grid for a card")
    )
    resp = client.get(f"/og/c/flags/{CHAD}.jpg")
    assert resp.status_code == 200 and resp.mimetype == "image/jpeg"
    img = Image.open(io.BytesIO(resp.data)).convert("RGB")
    assert img.size == (1200, 630)
    # The table, and the question mark drawn in the card's well.
    assert all(abs(a - b) < 6 for a, b in zip(img.getpixel((6, 6)), (226, 225, 221)))
    well = [
        img.getpixel((x, y)) for x in range(400, 520, 4) for y in range(220, 420, 6)
    ]
    assert any(max(p) < 80 for p in well)


def test_the_preview_asks_in_the_pages_language(monkeypatch):
    c = make_client(html_lang="pt", languages={"en": {}})
    code = seo.card_code("history:people", "Alan Turing")
    html = c.get(f"/en/people/c/{code}").data.decode()
    assert f"/og/c/people/{code}.jpg?l=en" in html
    asked = []
    monkeypatch.setattr(og, "_picture", lambda c, b: None)
    def compose(picture, question, category, title, outline=False):
        asked.append(question)
        return b"jpg"

    monkeypatch.setattr(og, "compose_card", compose)
    c.get(f"/og/c/people/{code}.jpg?l=en")
    c.get(f"/og/c/people/{code}.jpg")
    assert asked == ["who is this?", "who is it?"]


def test_the_seal_breaks_the_question_into_balanced_lines():
    lines, size = og.seal_lines("who is it?", 76, 216)
    assert lines == ["who", "is it?"] and size == 76
    lines, size = og.seal_lines("ce monument este acesta?", 76, 216)
    assert len(lines) == 2 and size < 76
    assert max(og.card_font(size).getlength(x) for x in lines) <= 216


def test_the_card_font_ships_with_the_engine():
    font = og.card_font(40)
    assert "Bricolage" in font.getname()[0]
    assert font.getlength("šťžăîșț") > 0


def test_without_its_picture_the_card_is_tried_again_later(client, monkeypatch):
    found = []
    monkeypatch.setattr(og, "_picture", lambda c, b: found.append(1) or None)
    client.get(f"/og/c/flags/{CHAD}.jpg")
    client.get(f"/og/c/flags/{CHAD}.jpg")
    assert len(found) == 1  # not every fetch, but…
    monkeypatch.setattr(og.time, "time", lambda: 10**10)
    client.get(f"/og/c/flags/{CHAD}.jpg")
    assert len(found) == 2  # …again once RETRY_AFTER has passed


def test_the_api_names_the_cards_own_category(client):
    data = client.get("/api/random?cats=geography:flags,history:people").get_json()
    assert data["share_category"] in ("geography:flags", "history:people")


def test_share_button_shares_the_card(client):
    html = client.get("/flags").data.decode()
    assert re.search(r'id="share-btn"[^>]*onclick="shareButton\(\)"', html)
    assert re.search(r'id="share-btn"[^>]*aria-haspopup="menu"', html)


def test_once_revealed_share_offers_a_choice_of_two(client):
    html = client.get("/flags").data.decode()
    menu = html.split('id="share-menu"')[1].split("</div>")[0]
    assert "onclick=\"shareCard('ask')\"" in menu
    assert "onclick=\"shareCard('answer')\"" in menu
    assert "ask a friend" in menu and "share the answer" in menu
    assert menu.count("<svg") == 2


def test_the_choice_speaks_the_editions_language():
    c = make_client(
        label_ask_friend="desafiar", label_share_answer="partilhar a resposta"
    )
    html = c.get("/flags").data.decode()
    assert "desafiar" in html and "partilhar a resposta" in html


# --- Shared with its answer: /flags/a/<code> ---


class Painters(CategoryProvider):
    key = "art:painters"
    items = ["Paula Rego"]
    question = "who is it?"

    def get_image(self, item):
        return {"name": item, "image": f"http://img.test/{item}.png"}

    def get_tag(self, item):
        return "Painter, 1935–2022"

    def get_details(self, item):
        return {"text": "Paula Rego was a Portuguese painter. She lived in London."}


REGO = seo.card_code("art:painters", "Paula Rego")


def answer_client(**kwargs):
    register(Painters())
    return make_client(layout="enriched", **kwargs)


def test_answer_page_says_what_it_is():
    c = answer_client()
    resp = c.get(f"/painters/a/{REGO}")
    assert resp.status_code == 200
    html = resp.data.decode()
    assert "<title>Paula Rego — painters · memi world</title>" in html
    sentence = "Paula Rego was a Portuguese painter."
    assert f'<meta name="description" content="{sentence}">' in html
    assert f'var INITIAL_CARD = "{REGO}";' in html
    assert "var INITIAL_REVEAL = true;" in html


def test_answer_page_previews_with_its_answer():
    c = answer_client()
    html = c.get(f"/painters/a/{REGO}").data.decode()
    image = f"http://localhost/og/a/painters/{REGO}.jpg"
    assert f'property="og:image" content="{image}"' in html
    assert '<meta name="robots" content="noindex">' in html
    assert f"/a/{REGO}" not in c.get("/sitemap.xml").data.decode()


def test_without_details_the_tag_describes_it(client):
    html = client.get(f"/flags/a/{CHAD}").data.decode()
    assert "<title>Chad — flags · memi world</title>" in html
    assert '<meta name="description" content="Chad">' in html


def test_the_unrevealed_card_page_doesnt_reveal(client):
    html = client.get(f"/flags/c/{CHAD}").data.decode()
    assert "var INITIAL_REVEAL = false;" in html


def test_answer_page_in_a_second_language():
    c = answer_client(html_lang="pt", languages={"en": {}})
    resp = c.get(f"/en/painters/a/{REGO}")
    assert resp.status_code == 200
    assert "Paula Rego —" in resp.data.decode()


def test_an_answer_taken_out_opens_its_category(client):
    resp = client.get("/flags/a/00000000")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/flags")


def test_answer_preview_is_drawn_with_the_answer(monkeypatch):
    c = answer_client()
    drawn = []
    red = Image.new("RGB", (300, 200), "red")
    monkeypatch.setattr(og, "_picture", lambda cand, b: red)
    real = og.compose_answer

    def spy(picture, answer, tag, category, title, outline=False):
        drawn.append((answer, tag, category, title))
        return real(picture, answer, tag, category, title, outline)

    monkeypatch.setattr(og, "compose_answer", spy)
    resp = c.get(f"/og/a/painters/{REGO}.jpg")
    assert resp.status_code == 200 and resp.mimetype == "image/jpeg"
    assert Image.open(io.BytesIO(resp.data)).size == (1200, 630)
    assert drawn == [
        ("Paula Rego", "Painter, 1935–2022", "art › painters", "memi world")
    ]
    assert c.get("/og/a/painters/00000000.jpg").status_code == 404


def test_a_long_answer_takes_more_lines_and_a_smaller_size():
    answer = "Paris Peace Conference (Treaty of Versailles)"
    lines, size = og.answer_lines(answer, 128, 576)
    assert 1 < len(lines) <= 3 and size <= 128
    assert og.answer_lines("Chad", 128, 576) == (["Chad"], 128)


@pytest.mark.parametrize("text, first", [
    ("Egas Moniz (c. 1080 – 1146) foi um rico-homem. Era filho de Monio.",
     "Egas Moniz (c. 1080 – 1146) foi um rico-homem."),
    ("D. Afonso Henriques foi o primeiro rei de Portugal. Nasceu em 1109.",
     "D. Afonso Henriques foi o primeiro rei de Portugal."),
    ("The crisis was a 13-day confrontation in 1962. It followed.",
     "The crisis was a 13-day confrontation in 1962."),
    ("Short.", "Short."),
    ("", ""),
])
def test_first_sentence(text, first):
    assert seo.first_sentence(text) == first


def test_the_page_carries_the_card_progress_label(client):
    html = client.get("/").data.decode()
    assert '"card {seen} of {count}"' in html


def test_the_card_names_its_category_with_the_one_it_sits_in():
    from memi_engine.seo import card_category_label

    assert card_category_label("geography:countries:shapes") == "countries › shapes"
    assert card_category_label("history:people") == "history › people"
    assert card_category_label("culture:sports:sports") == "sports"
    assert card_category_label("flags") == "flags"
    labels = {"countries": "países", "shapes": "formas"}
    shown = card_category_label("geography:countries:shapes", labels)
    assert shown == "países › formas"


def test_an_edition_can_name_a_category_for_its_cards():
    from memi_engine.seo import card_category_label

    names = {"culture:cinema:characters:marvel": "marvel"}
    marvel = card_category_label("culture:cinema:characters:marvel", None, names)
    dc = card_category_label("culture:cinema:characters:dc", None, names)
    assert (marvel, dc) == ("marvel", "characters › dc")


def test_an_answer_without_a_tag_is_drawn_too():
    picture = Image.new("RGB", (300, 200), "red")
    for tag in ("", "Painter, 1935–2022"):
        data = og.compose_answer(picture, "Trenčiansky kraj", tag, "kraje", "memi")
        assert Image.open(io.BytesIO(data)).size == (1200, 630)
    assert og.compose_answer(None, "Chad", "", "flags", "memi")


def test_a_tagless_answer_preview_is_served(client, monkeypatch):
    red = Image.new("RGB", (300, 200), "red")
    monkeypatch.setattr(og, "_picture", lambda cand, b: red)
    resp = client.get(f"/og/a/flags/{CHAD}.jpg")
    assert resp.status_code == 200 and resp.mimetype == "image/jpeg"
