"""Tests for memi_engine.images, with the network mocked out."""

import pytest

from memi_engine import images


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise OSError(self.status_code)


@pytest.fixture
def mock_get(monkeypatch):
    """Patch images.requests.get; tests push canned responses and read calls."""
    calls = []
    box = {"response": FakeResponse({})}

    def fake_get(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return box["response"]

    monkeypatch.setattr(images.requests, "get", fake_get)
    box["calls"] = calls
    return box


@pytest.fixture(autouse=True)
def reset_state():
    """Clear the image cache and restore the default Wikipedia language."""
    images._cache.clear()
    images._article_cache.clear()
    images._langlink_cache.clear()
    images._page_text_cache.clear()
    images._backoff_until.clear()
    saved = images._WIKIPEDIA_LANG
    yield
    images._backoff_until.clear()
    images._cache.clear()
    images._article_cache.clear()
    images._langlink_cache.clear()
    images._page_text_cache.clear()
    images.set_wikipedia_lang(saved)


_PAGE = {
    "query": {"pages": {"1": {"title": "Lion", "thumbnail": {"source": "http://img/lion.jpg"}}}}
}


def test_wikipedia_image_success(mock_get):
    mock_get["response"] = FakeResponse(_PAGE)
    result = images.get_wikipedia_image("Lion")
    assert result["image"] == "http://img/lion.jpg"
    assert result["url"] == "https://en.wikipedia.org/wiki/Lion"
    assert mock_get["calls"][0]["url"] == "https://en.wikipedia.org/w/api.php"


def test_wikipedia_image_follows_redirects(mock_get):
    # A renamed article: the old title redirects, and the picture and link
    # are the new article's.
    mock_get["response"] = FakeResponse(
        {
            "query": {
                "redirects": [
                    {"from": "Guimarães Castle", "to": "Castle of Guimarães"}
                ],
                "pages": {
                    "1": {
                        "title": "Castle of Guimarães",
                        "thumbnail": {"source": "http://img/castle.jpg"},
                    }
                },
            }
        }
    )
    result = images.get_wikipedia_image("Guimarães Castle")
    assert mock_get["calls"][0]["params"]["redirects"] == 1
    assert result["image"] == "http://img/castle.jpg"
    assert result["url"] == "https://en.wikipedia.org/wiki/Castle_of_Guimar%C3%A3es"


def test_wikipedia_image_failure_returns_none(mock_get):
    mock_get["response"] = FakeResponse({}, status_code=404)
    assert images.get_wikipedia_image("Nope") is None


def test_wikipedia_lang_is_configurable(mock_get):
    images.set_wikipedia_lang("pt")
    mock_get["response"] = FakeResponse(_PAGE)
    result = images.get_wikipedia_image("Leão")
    assert mock_get["calls"][0]["url"] == "https://pt.wikipedia.org/w/api.php"
    assert result["url"].startswith("https://pt.wikipedia.org/wiki/")


def test_commons_uses_commons_host_regardless_of_lang(mock_get):
    images.set_wikipedia_lang("pt")
    payload = {"query": {"pages": {"1": {"imageinfo": [{"url": "http://c/x.jpg"}]}}}}
    mock_get["response"] = FakeResponse(payload)
    result = images.get_commons_file_image("X.jpg")
    assert result["image"] == "http://c/x.jpg"
    assert mock_get["calls"][0]["url"] == "https://commons.wikimedia.org/w/api.php"


def test_result_is_cached(mock_get):
    mock_get["response"] = FakeResponse(_PAGE)
    images.get_wikipedia_image("Lion")
    images.get_wikipedia_image("Lion")
    assert len(mock_get["calls"]) == 1  # second call served from cache


def test_tmdb_skipped_without_api_key(monkeypatch, mock_get):
    monkeypatch.setattr(images, "TMDB_API_KEY", "")
    assert images.get_tmdb_image("Some Movie") is None
    assert mock_get["calls"] == []  # never hit the network


# --- Wikipedia articles (details panel) ---


def test_wikipedia_title_from_url():
    assert images.wikipedia_title_from_url(
        "https://pt.wikipedia.org/wiki/Torre_de_Bel%C3%A9m"
    ) == ("pt", "Torre de Belém")
    assert images.wikipedia_title_from_url(
        "https://en.m.wikipedia.org/wiki/Wawel_Castle#History"
    ) == ("en", "Wawel Castle")
    commons = "https://commons.wikimedia.org/wiki/File:X.jpg"
    assert images.wikipedia_title_from_url(commons) is None
    assert images.wikipedia_title_from_url("") is None


def _article_responses(monkeypatch, extract, coords):
    """Fake Wikipedia (``extract``, item Q1) and Wikidata (``coords``) answers."""
    calls = []

    def fake_get(url, **kwargs):
        calls.append({"url": url, **kwargs})
        if "wikidata" in url:
            claims = {}
            if coords:
                value = {"latitude": coords[0], "longitude": coords[1]}
                claims = {"P625": [{"mainsnak": {"datavalue": {"value": value}}}]}
            return FakeResponse({"claims": claims})
        page = {"extract": extract, "pageprops": {"wikibase_item": "Q1"}}
        return FakeResponse({"query": {"pages": {"1": page}}})

    monkeypatch.setattr(images.requests, "get", fake_get)
    return calls


def test_article_has_intro_and_wikidata_coords(monkeypatch):
    calls = _article_responses(monkeypatch, "A tower.\nMore.", (38.69, -9.21))
    article = images.get_wikipedia_article("Torre de Belém", "pt")
    assert article == {"intro": "A tower.", "coords": (38.69, -9.21)}
    assert calls[0]["url"] == "https://pt.wikipedia.org/w/api.php"
    assert calls[1]["params"]["entity"] == "Q1"


def test_article_defaults_to_configured_language(monkeypatch):
    images.set_wikipedia_lang("sk")
    calls = _article_responses(monkeypatch, "Hrad.", None)
    assert images.get_wikipedia_article("Bratislavský hrad")["coords"] is None
    assert calls[0]["url"] == "https://sk.wikipedia.org/w/api.php"


def test_missing_article_is_none(mock_get):
    mock_get["response"] = FakeResponse({"query": {"pages": {"-1": {"missing": ""}}}})
    assert images.get_wikipedia_article("No Such Thing") is None


def test_article_failures_are_not_cached(monkeypatch):
    def boom(*a, **k):
        raise OSError("network down")

    monkeypatch.setattr(images.requests, "get", boom)
    assert images.get_wikipedia_article("Wawel Castle", "en") is None
    assert images._article_cache == {}


def test_article_successes_are_cached(monkeypatch):
    calls = _article_responses(monkeypatch, "A castle.", None)
    images.get_wikipedia_article("Wawel Castle", "en")
    images.get_wikipedia_article("Wawel Castle", "en")
    assert len(calls) == 2  # one Wikipedia + one Wikidata request, once



_LIST = """This is a list of notable characters.


== Main characters ==


=== Luke Skywalker ===
Luke is a Jedi.


=== Lobot ===
Lobot is Lando's cyborg aide on Bespin.
He is played by John Hollis.


== By surname ==
Andromeda Tonks – Sister to Bellatrix, mother to Nymphadora Tonks.
Nymphadora Tonks – A Metamorphmagus and Auror.
Ted Tonks – A Muggle-born wizard.
Cuthbert Binns – The History of Magic professor, a ghost.
Jon Favreau as Pre Vizsla – The leader of Death Watch.


== Goblins ==
Azog, who killed Thror in Moria.
The Great Goblin, whose kingdom lies under the Misty Mountains.


== Sundering ==
The Valar summoned the Elves to Valinor.
"""


@pytest.mark.parametrize(
    "name, fragment, start",
    [
        ("Lobot", "Lobot", "Lobot is Lando's"),  # its own section
        ("Nymphadora Tonks", "Nymphadora Tonks", "Nymphadora Tonks – A Meta"),
        ("Professor Binns", "Cuthbert Binns", "Cuthbert Binns"),  # one Binns
        ("Pre Vizsla", "Characters", "Pre Vizsla – The leader"),  # no actor
        ("Great Goblin", "Goblins", "The Great Goblin, whose"),  # not Azog
        ("Finn (Star Wars)", "Finn", None),  # nothing about him
        ("Círdan", "Sundering", None),  # a section about something else
        ("Professor Tonks", "Tonks", None),  # three Tonkses: no guessing
    ],
)
def test_find_entry_picks_the_characters_own_paragraph(name, fragment, start):
    entry = images.find_entry(_LIST, name, fragment)
    if start is None:
        assert entry is None
    else:
        assert entry.startswith(start)


def test_article_redirected_to_a_list_reads_the_characters_entry(monkeypatch):
    calls = []

    def fake_get(url, **kwargs):
        calls.append(kwargs["params"])
        if "wikidata" in url:
            return FakeResponse({"claims": {}})
        if kwargs["params"].get("exintro"):
            page = {"title": "List of characters", "extract": "This is a list."}
            redirects = [
                {"from": "Lobot", "to": "List of characters", "tofragment": "Lobot"}
            ]
            query = {"pages": {"1": page}, "redirects": redirects}
            return FakeResponse({"query": query})
        page = {"title": "List of characters", "extract": _LIST}
        return FakeResponse({"query": {"pages": {"1": page}}})

    monkeypatch.setattr(images.requests, "get", fake_get)
    article = images.get_wikipedia_article("Lobot", "en")
    assert article["intro"] == "Lobot is Lando's cyborg aide on Bespin."
    assert calls[1]["titles"] == "List of characters"
    # The list page is fetched once for every character redirected to it.
    images._article_cache.clear()
    images.get_wikipedia_article("Lobot", "en")
    assert sum(1 for c in calls if c.get("exsectionformat")) == 1


def test_article_redirected_to_an_unhelpful_section_keeps_the_opening(monkeypatch):
    def fake_get(url, **kwargs):
        if kwargs["params"].get("exintro"):
            page = {"title": "Elves", "extract": "Elves are a people."}
            redirects = [{"from": "Círdan", "to": "Elves", "tofragment": "Sundering"}]
            query = {"pages": {"1": page}, "redirects": redirects}
            return FakeResponse({"query": query})
        page = {"title": "Elves", "extract": _LIST}
        return FakeResponse({"query": {"pages": {"1": page}}})

    monkeypatch.setattr(images.requests, "get", fake_get)
    article = images.get_wikipedia_article("Círdan", "en")
    assert article["intro"] == "Elves are a people."


def test_intro_drops_pronunciation_asides():
    raw = (
        "The Cloth Hall (Polish: Sukiennice, pronounced [sukʲɛˈɲːit͡sɛ]), is a "
        "historic cloth hall.\nSecond paragraph."
    )
    assert images.wikipedia_intro(raw) == "The Cloth Hall is a historic cloth hall."
    nested = (
        "Napoleonka (Polish: [napɔlɛˈɔnka] ; colloquially kremówka (Polish: "
        "[krɛˈmufka] ), is a Polish type of cream pie. It is made of puff pastry."
    )
    intro = images.wikipedia_intro(nested)
    assert intro.startswith("Napoleonka is a Polish type of cream pie.")


def test_intro_drops_other_language_names():
    raw = (
        "Krakus' Mound (in Polish. Kopiec Krakusa), also called Krak's Mound, "
        "is a tumulus."
    )
    assert images.wikipedia_intro(raw) == (
        "Krakus' Mound, also called Krak's Mound, is a tumulus."
    )


def test_intro_drops_english_respellings():
    cases = {
        "Nashville ( NASH-vil) is the capital of Tennessee.":
            "Nashville is the capital of Tennessee.",
        "Yucca ( YUK-ə) is a genus.": "Yucca is a genus.",
        "Castilleja ( kə-STIL-ee-ə or KAS-til-AY-ə), commonly known as paintbrush, "
        "is a genus.": "Castilleja, commonly known as paintbrush, is a genus.",
        "John Huston ( HEW-stən; August 5, 1906 – August 28, 1987) was a director.":
            "John Huston (August 5, 1906 – August 28, 1987) was a director.",
    }
    for raw, clean in cases.items():
        assert images.wikipedia_intro(raw) == clean
    # Hyphenated words in an ordinary aside stay.
    raw = "The war (Franco-Prussian, 1870) ended."
    assert images.wikipedia_intro(raw) == raw


def test_intro_drops_orphaned_separators():
    raw = "Gamelan (;Javanese: ꦒꦩꦼꦭꦤ꧀, romanized: gamelan) is an ensemble."
    assert images.wikipedia_intro(raw) == "Gamelan is an ensemble."


def test_intro_drops_portuguese_asides():
    raw = (
        "O Sporting Clube de Portugal ComC • MHIH • OB (pronúncia em português: "
        "[ˈspɔɾtĩɡ(ɨ) ˈkluβ(ɨ)]), mais conhecido como Sporting, é um clube."
    )
    assert images.wikipedia_intro(raw) == (
        "O Sporting Clube de Portugal, mais conhecido como Sporting, é um clube."
    )
    raw = "Lisboa (pronúncia em português europeu: [liʒˈβoɐ]) é a capital de Portugal."
    assert images.wikipedia_intro(raw) == "Lisboa é a capital de Portugal."
    raw = "O Porto (AFI: [ˈpoɾtu] ( ouvir)) é uma cidade portuguesa."
    assert images.wikipedia_intro(raw) == "O Porto é uma cidade portuguesa."


def test_intro_trims_at_sentences_not_abbreviations():
    raw = "First sentence here. Second one is near St. Mary's altar. " + "Long " * 30
    assert images.wikipedia_intro(raw, limit=80) == (
        "First sentence here. Second one is near St. Mary's altar."
    )
    raw = "Foi rei de Portugal. Filho de D. Afonso Henriques, n. 1154. " + "Longo " * 30
    assert images.wikipedia_intro(raw, limit=80) == (
        "Foi rei de Portugal. Filho de D. Afonso Henriques, n. 1154."
    )


def test_intro_keeps_first_sentence_even_when_long():
    raw = "Word " * 200 + ". Next."
    assert images.wikipedia_intro(raw, limit=50).startswith("Word Word")


def test_langlink_finds_the_other_editions_title(mock_get):
    page = {"langlinks": [{"lang": "pt", "*": "Torre de Belém"}]}
    mock_get["response"] = FakeResponse({"query": {"pages": {"1": page}}})
    assert images.wikipedia_langlink("Belém Tower", "en", "pt") == "Torre de Belém"
    assert mock_get["calls"][0]["params"]["lllang"] == "pt"
    assert images.wikipedia_langlink("Belém Tower", "en", "pt") == "Torre de Belém"
    assert len(mock_get["calls"]) == 1  # cached


def test_langlink_same_language_needs_no_request(mock_get):
    assert images.wikipedia_langlink("Tagus", "en", "en") == "Tagus"
    assert mock_get["calls"] == []


def test_langlink_missing_and_failed(monkeypatch, mock_get):
    mock_get["response"] = FakeResponse({"query": {"pages": {"1": {"title": "X"}}}})
    assert images.wikipedia_langlink("X", "en", "pt") is None

    def boom(*a, **k):
        raise OSError("network down")

    monkeypatch.setattr(images.requests, "get", boom)
    assert images.wikipedia_langlink("Y", "en", "pt") is None
    assert ("Y", "en", "pt") not in images._langlink_cache


def test_details_lang_takes_the_primary_subtag():
    saved = images._DETAILS_LANG
    images.set_details_lang("pt-PT")
    assert images._DETAILS_LANG == "pt"
    images.set_details_lang(None)
    assert images._DETAILS_LANG is None
    images._DETAILS_LANG = saved


# --- The disk cache (shared by workers, kept across restarts) ---


def _forget_memory():
    """What a fresh worker knows: nothing but the disk cache."""
    images._cache.clear()
    images._article_cache.clear()
    images._langlink_cache.clear()
    images._db_local.__dict__.clear()


def test_image_lookup_survives_a_restart(mock_get):
    mock_get["response"] = FakeResponse(_PAGE)
    images.get_wikipedia_image("Lion")
    _forget_memory()
    mock_get["response"] = FakeResponse({}, status_code=500)
    assert images.get_wikipedia_image("Lion")["image"] == "http://img/lion.jpg"
    assert len(mock_get["calls"]) == 1


def test_disk_cache_is_per_wikipedia_edition(mock_get):
    mock_get["response"] = FakeResponse(_PAGE)
    images.get_wikipedia_image("Lion")
    _forget_memory()
    images.set_wikipedia_lang("pt")
    images.get_wikipedia_image("Lion")
    assert len(mock_get["calls"]) == 2


def test_failed_image_lookup_is_not_kept_on_disk(mock_get):
    mock_get["response"] = FakeResponse({}, status_code=500)
    assert images.get_wikipedia_image("Lion") is None
    _forget_memory()
    mock_get["response"] = FakeResponse(_PAGE)
    assert images.get_wikipedia_image("Lion")["image"] == "http://img/lion.jpg"


def test_article_survives_a_restart_with_its_coords(monkeypatch):
    calls = _article_responses(monkeypatch, "A tower.", (38.69, -9.21))
    images.get_wikipedia_article("Torre de Belém", "pt")
    _forget_memory()
    article = images.get_wikipedia_article("Torre de Belém", "pt")
    assert article == {"intro": "A tower.", "coords": (38.69, -9.21)}
    assert len(calls) == 2  # Wikipedia and Wikidata, once


def _expire_disk_cache(monkeypatch):
    """Let the two weeks pass for everything on disk."""
    real = images.time.time
    monkeypatch.setattr(images.time, "time", lambda: real() + images.DATA_TTL + 60)


def test_expired_article_is_kept_when_its_refresh_fails(monkeypatch):
    _article_responses(monkeypatch, "RMS Titanic sank in 1912.", (41.7, -49.9))
    images.get_wikipedia_article("Sinking of the Titanic", "en")
    _forget_memory()
    _expire_disk_cache(monkeypatch)

    def slow(*a, **k):
        raise OSError("timed out")

    monkeypatch.setattr(images.requests, "get", slow)
    article = images.get_wikipedia_article("Sinking of the Titanic", "en")
    assert article == {"intro": "RMS Titanic sank in 1912.", "coords": (41.7, -49.9)}


def test_expired_article_is_refreshed_when_wikipedia_answers(monkeypatch):
    _article_responses(monkeypatch, "Old summary.", None)
    images.get_wikipedia_article("Sinking of the Titanic", "en")
    _forget_memory()
    _expire_disk_cache(monkeypatch)
    _article_responses(monkeypatch, "New summary.", None)
    article = images.get_wikipedia_article("Sinking of the Titanic", "en")
    assert article["intro"] == "New summary."


def test_expired_picture_is_kept_when_its_refresh_fails(mock_get, monkeypatch):
    mock_get["response"] = FakeResponse(_PAGE)
    images.get_wikipedia_image("Lion")
    _forget_memory()
    _expire_disk_cache(monkeypatch)
    mock_get["response"] = FakeResponse({}, status_code=500)
    assert images.get_wikipedia_image("Lion")["image"] == "http://img/lion.jpg"


def test_expired_langlink_is_kept_when_its_refresh_fails(mock_get, monkeypatch):
    mock_get["response"] = FakeResponse(
        {"query": {"pages": {"1": {"langlinks": [{"*": "Leão"}]}}}}
    )
    assert images.wikipedia_langlink("Lion", "en", "pt") == "Leão"
    _forget_memory()
    _expire_disk_cache(monkeypatch)
    mock_get["response"] = FakeResponse({}, status_code=500)
    assert images.wikipedia_langlink("Lion", "en", "pt") == "Leão"


def test_langlink_survives_a_restart_even_when_there_is_none(mock_get):
    mock_get["response"] = FakeResponse({"query": {"pages": {"1": {}}}})
    assert images.wikipedia_langlink("Lion", "en", "pt") is None
    _forget_memory()
    assert images.wikipedia_langlink("Lion", "en", "pt") is None
    assert len(mock_get["calls"]) == 1


def test_no_disk_cache_when_turned_off(mock_get, monkeypatch):
    monkeypatch.setattr(images, "DATA_CACHE", "")
    mock_get["response"] = FakeResponse(_PAGE)
    images.get_wikipedia_image("Lion")
    _forget_memory()
    images.get_wikipedia_image("Lion")
    assert len(mock_get["calls"]) == 2


def test_unwritable_disk_cache_is_no_cache(mock_get, monkeypatch, tmp_path):
    monkeypatch.setattr(images, "DATA_CACHE", str(tmp_path / "no" / "such" / "x.db"))
    mock_get["response"] = FakeResponse(_PAGE)
    assert images.get_wikipedia_image("Lion")["image"] == "http://img/lion.jpg"


# --- Rate limits ---


def test_a_429_stops_wikimedia_lookups_for_a_while(mock_get):
    mock_get["response"] = FakeResponse({}, 429, {"Retry-After": "120"})
    assert images.get_wikipedia_image("Lion") is None
    assert 60 < images.backoff_remaining() <= 120
    mock_get["response"] = FakeResponse(_PAGE)
    assert images.get_wikipedia_article("Lion", "en") is None
    assert images.get_commons_file_image("Lion.jpg") is None
    assert len(mock_get["calls"]) == 1  # the others never left


def test_backoff_is_at_least_a_minute(mock_get):
    mock_get["response"] = FakeResponse({}, 429, {"Retry-After": "1"})
    images.get_wikipedia_image("Lion")
    assert images.backoff_remaining() > 59


def test_lookups_resume_after_the_backoff(mock_get, monkeypatch):
    mock_get["response"] = FakeResponse({}, 429)
    images.get_wikipedia_image("Lion")
    images._backoff_until["wikimedia"] = 0
    images._cache.clear()
    mock_get["response"] = FakeResponse(_PAGE)
    assert images.get_wikipedia_image("Lion")["image"] == "http://img/lion.jpg"


def test_a_failed_lookup_is_retried_within_minutes(mock_get, monkeypatch):
    mock_get["response"] = FakeResponse({}, status_code=500)
    images.get_wikipedia_image("Lion")
    mock_get["response"] = FakeResponse(_PAGE)
    assert images.get_wikipedia_image("Lion") is None  # remembered briefly
    later = images.time.time() + images._FAILED_TTL + 1
    monkeypatch.setattr(images.time, "time", lambda: later)
    assert images.get_wikipedia_image("Lion")["image"] == "http://img/lion.jpg"


def test_a_paced_thread_spaces_its_requests(mock_get, monkeypatch):
    slept = []
    clock = iter([100.0, 100.0, 100.2, 101.5, 101.5])
    monkeypatch.setattr(images.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(images.time, "sleep", slept.append)
    mock_get["response"] = FakeResponse(_PAGE)
    images.pace_requests(1.5)
    try:
        images.get_wikipedia_image("Lion")
        images.get_wikipedia_image("Tiger")
    finally:
        images.pace_requests(0)
    assert slept == [pytest.approx(1.3)]
    assert len(mock_get["calls"]) == 2


def test_unpaced_requests_never_wait(mock_get, monkeypatch):
    slept = []
    monkeypatch.setattr(images.time, "sleep", slept.append)
    mock_get["response"] = FakeResponse(_PAGE)
    images.get_wikipedia_image("Lion")
    images.get_wikipedia_image("Tiger")
    assert slept == []


# --- Who we say we are ---


def test_user_agent_names_the_engine_and_the_site():
    ua = images.user_agent()
    assert ua.startswith("memi-engine/")
    assert ua.endswith("(https://world.memi.games)")
    assert "@" not in images.HEADERS["User-Agent"]  # no address in public code


def test_user_agent_adds_the_servers_contact():
    ua = images.user_agent(" someone@example.org ")
    assert ua.endswith("(https://world.memi.games; someone@example.org)")


def test_every_request_says_who_we_are(mock_get):
    mock_get["response"] = FakeResponse(_PAGE)
    images.get_wikipedia_image("Lion")
    images.find_wikipedia_image("Lion", "pl")
    assert all(c["headers"] is images.HEADERS for c in mock_get["calls"])


# --- find_wikipedia_image ---


def test_find_follows_redirects_in_the_chosen_edition(mock_get):
    mock_get["response"] = FakeResponse(_PAGE)
    result = images.find_wikipedia_image("Lions", "pl")
    call = mock_get["calls"][0]
    assert call["url"] == "https://pl.wikipedia.org/w/api.php"
    assert call["params"]["redirects"] == 1
    assert result == {
        "name": "Lion",
        "image": "http://img/lion.jpg",
        "url": "https://pl.wikipedia.org/wiki/Lion",
    }


def test_find_falls_back_to_a_search(monkeypatch):
    calls = []

    def fake_get(url, **kwargs):
        calls.append(kwargs["params"])
        if "gsrsearch" in kwargs["params"]:
            return FakeResponse(_PAGE)
        return FakeResponse({"query": {"pages": {"1": {"title": "Lake Gaube"}}}})

    monkeypatch.setattr(images.requests, "get", fake_get)
    assert images.find_wikipedia_image("Lake Gaube", "fr")["image"] == "http://img/lion.jpg"
    assert calls[1]["gsrsearch"] == "Lake Gaube"


def test_find_is_cached_per_edition(mock_get):
    mock_get["response"] = FakeResponse(_PAGE)
    images.find_wikipedia_image("Lion", "pl")
    images.find_wikipedia_image("Lion", "pl")
    images.find_wikipedia_image("Lion", "es")
    assert len(mock_get["calls"]) == 2


def test_card_picture_asks_for_960():
    from memi_engine import images

    assert images.THUMB_WIDTH == 960
    old = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/X.jpg/1280px-X.jpg"
    assert images.card_picture(old) == (
        "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/X.jpg/960px-X.jpg"
    )
    svg = "https://upload.wikimedia.org/wikipedia/commons/thumb/f/f1/F.svg/1280px-F.svg.png"
    assert images.card_picture(svg).endswith("/960px-F.svg.png")
    # An original (no thumb folder) and other hosts stay as they are.
    original = "https://upload.wikimedia.org/wikipedia/commons/6/6e/1280px-Y.jpg"
    assert images.card_picture(original) == original
    assert images.card_picture("http://img.test/1280px-X.jpg") == "http://img.test/1280px-X.jpg"
    assert images.card_picture("") == ""
