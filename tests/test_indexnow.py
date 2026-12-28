"""IndexNow: the key file, and one post of the sitemap's URLs per deploy."""

import tempfile

import pytest

from memi_engine import CategoryProvider, MemiConfig, create_app, indexnow, register

KEY = "a1b2c3d4e5f6a7b8"
WORLD = "https://world.memi.games"


class Flags(CategoryProvider):
    key = "geography:flags"
    items = ["Chad", "Mali"]

    def get_image(self, item):
        return {"name": item, "image": f"http://img.test/{item}.png"}


@pytest.fixture(autouse=True)
def own_tempdir(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def posts(monkeypatch):
    sent = []
    monkeypatch.setattr(indexnow, "submit_in_background", lambda *a: sent.append(a))
    return sent


def make_app(**kwargs):
    register(Flags())
    return create_app(MemiConfig(title="memi world", version="abc123", **kwargs))


def test_keys_follow_the_protocol():
    assert indexnow.valid_key(KEY)
    assert not indexnow.valid_key("short")
    assert not indexnow.valid_key("has spaces in it")
    assert not indexnow.valid_key("")


def test_the_key_file_proves_the_site(posts):
    client = make_app(indexnow_key=KEY).test_client()
    resp = client.get(f"/{KEY}.txt")
    assert resp.status_code == 200
    assert resp.data.decode() == KEY and resp.mimetype == "text/plain"


def test_without_a_key_there_is_nothing(posts):
    client = make_app().test_client()
    assert client.get(f"/{KEY}.txt").status_code == 404
    client.get("/", base_url=WORLD)
    assert posts == []


def test_a_new_deploy_sends_every_sitemap_url_once(posts):
    client = make_app(indexnow_key=KEY).test_client()
    client.get("/", base_url=WORLD)
    client.get("/flags", base_url=WORLD)
    # Another worker process of the same deploy.
    make_app(indexnow_key=KEY).test_client().get("/", base_url=WORLD)
    assert len(posts) == 1
    host, key, origin, urls, version = posts[0]
    assert (host, key, origin, version) == (
        "world.memi.games", KEY, "https://world.memi.games", "abc123"
    )
    assert urls == [
        "https://world.memi.games/",
        "https://world.memi.games/about",
        "https://world.memi.games/flags",
    ]


def test_each_host_is_its_own(posts):
    client = make_app(indexnow_key=KEY).test_client()
    client.get("/", base_url=WORLD)
    client.get("/", base_url="https://www.memi.games")
    assert [p[0] for p in posts] == ["world.memi.games", "www.memi.games"]


def test_local_runs_send_nothing(posts):
    client = make_app(indexnow_key=KEY).test_client()
    client.get("/")
    client.get("/", base_url="http://127.0.0.1:8090")
    client.get("/", base_url="http://memi.test")
    assert posts == []


def test_the_key_can_come_from_the_environment(posts, monkeypatch):
    monkeypatch.setenv("MEMI_INDEXNOW_KEY", KEY)
    assert make_app().test_client().get(f"/{KEY}.txt").status_code == 200


def test_an_invalid_key_turns_it_off(posts):
    make_app(indexnow_key="no").test_client().get("/", base_url=WORLD)
    assert posts == []


def test_submit_posts_the_protocols_body(monkeypatch):
    calls = []

    class Resp:
        status_code = 202

    monkeypatch.setattr(
        indexnow.requests, "post", lambda url, **kw: calls.append((url, kw)) or Resp()
    )
    assert indexnow.claim("world.memi.games", "v1")
    ok = indexnow.submit(
        "world.memi.games", KEY, "https://world.memi.games",
        ["https://world.memi.games/flags"], "v1",
    )
    assert ok
    url, kw = calls[0]
    assert url == "https://api.indexnow.org/indexnow"
    assert kw["json"] == {
        "host": "world.memi.games",
        "key": KEY,
        "keyLocation": f"https://world.memi.games/{KEY}.txt",
        "urlList": ["https://world.memi.games/flags"],
    }
    assert not indexnow.claim("world.memi.games", "v1")  # done for this deploy


def test_a_refused_post_is_tried_again(monkeypatch):
    class Resp:
        status_code = 429

    monkeypatch.setattr(indexnow.requests, "post", lambda url, **kw: Resp())
    assert indexnow.claim("world.memi.games", "v2")
    assert not indexnow.submit("world.memi.games", KEY, "https://w", [], "v2")
    assert indexnow.claim("world.memi.games", "v2")  # the next process retries
