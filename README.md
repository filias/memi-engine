# memi-engine

[![CI](https://github.com/filias/memi-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/filias/memi-engine/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/memi-engine.svg)](https://pypi.org/project/memi-engine/)
[![Python versions](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://pypi.org/project/memi-engine/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

> In a world where a language model will answer almost anything in an instant, the
> part of your mind that *recalls* — that retrieves what you know on its own — gets
> little exercise. **memi** is a small counterweight: a game built on *active
> recall*. You look at an image, try to name it before revealing the answer, and
> follow the *know more* link to learn more. Each round strengthens the link
> between what you see and what you know. The answer is always one tap away — the
> point is to reach for it yourself first.

`memi-engine` lets you build your own [memi](https://memi.games) game — a
tap-to-reveal flashcard trainer — from a list of names and where to find their
images.

You define **categories** (countries, animals, monuments, movies…); the engine
gives you the responsive web UI, the menu, image fetching from Wikipedia and
friends, filters, clue mode, a **"know more" link** to each item's Wikipedia
(or source) page on reveal, theming, and a reporting system.

```bash
pip install memi-engine
```

```python
from memi_engine import CategoryProvider, MemiConfig, create_app, register


class Animals(CategoryProvider):
    key = "nature:animals"
    items = ["Lion", "Tiger", "Elephant", "Aardvark"]


register(Animals())
app = create_app(MemiConfig(title="My Memi"))

if __name__ == "__main__":
    app.run(debug=True)
```

Open <http://localhost:5000>, pick **nature → animals**, and play. Images are
resolved from Wikipedia automatically from each item's name.

## Concepts

A memi game is just a set of **category providers** registered with the engine.
Each provider declares:

- **`items`** — the list of names to guess.
- **`key`** — where the category sits in the menu (see below).
- **how to get an image** for an item (default: Wikipedia), and optionally a
  **tag** (a subtitle shown on reveal) and a **clue**.

The engine handles routing, the random game loop (`/api/random`), filtering,
prefetching, and rendering.

### Keys *are* the menu

A category `key` is a colon-separated path. The engine splits it to build a
nested menu, and **renders each segment verbatim as the on-screen label** — so
the key is also your menu copy. This is why localized games keep their keys in
the game's language:

| Key                          | Menu shown to the player        |
| ---------------------------- | ------------------------------- |
| `"space"`                    | space                           |
| `"nature:animals"`           | nature → animals                |
| `"nature:plants:flowers"`    | nature → plants → flowers       |
| `"geografia:freguesias"`     | geografia → freguesias          |

Up to four levels are supported. A child labelled `all` always sorts first.

## `CategoryProvider`

Subclass it and set at least `key` and `items`. Override the methods you need.

```python
class Monuments(CategoryProvider):
    key = "culture:monuments"
    items = ["Belém Tower", "Eiffel Tower"]
    override_name = True            # show the item name, not the article title

    def get_tag(self, item):       # subtitle on the revealed card
        return PARISHES.get(item)
```

Register each provider with `register(Monuments())`, or use `@register` as a
class decorator on the definition.

**Attributes**

| Attribute        | Default | Meaning                                                             |
| ---------------- | ------- | ------------------------------------------------------------------ |
| `key`            | `""`    | Menu path (see above).                                             |
| `items`          | `[]`    | List of item names.                                                |
| `filters`        | `{}`    | `{filter_name: {value: [items]}}` — auto-generates filter UI.      |
| `single_select`  | `False` | Only one subcategory active at a time.                             |
| `light_bg`       | `False` | Light card background (good for logos).                            |
| `override_name`  | `False` | Use the item key as the display name, not the article title.       |
| `footers`        | `[]`    | Footer IDs (attribution) to show when this category is active.     |
| `tag_style`      | `None`  | `"plain"`, `"scientific"`, or `None` (auto-detect) — tag styling.  |
| `submenu_default` | `False` | Opening its submenu starts this category (and lists it first).   |
| `map_zoom`       | `None`  | Zoom of the details panel's map (enriched layout); `None` = no map. |
| `map_bounds`     | `None`  | `((lat_min, lat_max), (lon_min, lon_max))` — no map outside it.    |
| `preview_items`  | `[]`    | Items to draw the category's link preview from, first (see below). |
| `question`       | `None`  | The panel's question for this category ("which station is it?"); `None` = the game's `label_what_is_it`. |
| `intro_picture`  | `None`  | `{"src", "href", "alt"}` — a small picture under the category's description (a metro map, say), linking to a larger one. |
| `translations`   | `{}`    | `{lang: {text: translation}}` — answers, tags, questions and alt texts in the game's other languages. |

**Methods**

| Method                 | Returns                                                        |
| ---------------------- | ------------------------------------------------------------- |
| `get_image(item)`      | `{"name": ..., "image": ..., "url": ...}` or `None`. Default: Wikipedia. |
| `get_tag(item)`        | A short subtitle for the revealed card, or `None`.            |
| `get_clue(item)`       | A clue shown *before* reveal, or `None`.                      |
| `get_details(item)`    | `{"text", "area": {"name", "url"}, "map": {"lat", "lon", "zoom"}}` for the enriched layout's panel, or `None`. Default: the Wikipedia article's intro (+ map if `map_zoom`). |
| `get_wikipedia_title(item)` | `(lang, title)` of the article the panel describes. Default: from the `url` of `get_image`. |
| `get_audio(item)`      | `{"text", "lang", "src"}` for a speaker button on reveal (add `"before_reveal": True` to show it before), or `None`. |

**The details panel.** With `MemiConfig(layout="enriched")` a panel opens beside
the card on reveal. By default it holds the opening paragraph of the card's
Wikipedia article (the one *know more* links to), in the game's `html_lang`
when that edition has the article. Set `map_zoom` on categories of places to pin
a map on the article's coordinates; override `get_wikipedia_title` for cards
whose link isn't a Wikipedia article, or `get_details` to write your own.

The optional **`url`** in the `get_image` result is the item's source page; the
engine turns it into the *"know more"* link shown on reveal (label set via
`MemiConfig.label_more`). The built-in image helpers populate it automatically —
e.g. `get_wikipedia_image` returns the Wikipedia article URL — so Wikipedia-backed
categories get the link for free.

### Scientific names

`ScientificNameProvider` tags each item with its Latin name. It ships a bundled
English database (`SCIENTIFIC_NAMES`, ~1500 species) used by default; pass your
own mapping for other languages. The tag is shown only when the Latin name
differs from the display name, in italic *scientific* style.

```python
from memi_engine import ScientificNameProvider, register

class Animals(ScientificNameProvider):
    key = "nature:animals"
    items = ["Lion", "Tiger"]      # → "Panthera leo", "Panthera tigris"

class Plantas(ScientificNameProvider):
    key = "natureza:plantas"
    items = ["Sobreiro"]
    scientific_names = {"Sobreiro": "Quercus suber"}
```

### Filters

A filter maps option values to subsets of `items`. The engine renders the filter
buttons and applies the choice via a URL parameter.

```python
class Countries(CategoryProvider):
    key = "geography:countries"
    items = ["France", "Spain", "Japan"]
    filters = {
        "continent": {"europe": ["France", "Spain"], "asia": ["Japan"]},
    }
```

## Images

`memi_engine.images` resolves item names to image URLs. Providers call these
from `get_image`:

`get_wikipedia_image`, `find_wikipedia_image` (follows redirects, falls back
to a search, any Wikipedia edition), `get_wikipedia_file_image`, `get_commons_file_image`,
`get_tmdb_image`, `get_tmdb_tv_image`, `get_fandom_image`, `get_country_shape`,
`get_album_cover`, `get_logo_image`, and more.

Some sources need configuration via environment variables:

| Variable        | Used by                         | Default                  |
| --------------- | ------------------------------- | ------------------------ |
| `TMDB_API_KEY`  | `get_tmdb_image` (movies / TV)  | _(unset — TMDB skipped)_ |
| `BONES_API_URL` | anatomy image service           | `http://127.0.0.1:8081`  |

**Caching.** A card asks Wikipedia, Wikidata and Commons for its picture, its
article's opening and its coordinates: seconds when they come from the
network. So every answer is cached twice:

- **in memory**, per worker, for an hour;
- **on disk**, in a SQLite file shared by every worker and every edition on
  the server, for two weeks. It survives restarts and deploys. Only found
  answers are kept, so a lookup that failed is tried again next time.

And the cache is filled before players ask. Ten seconds after the app starts,
and then once a day, one worker per edition looks up every card in the
background, in each of the game's languages, its requests at least 1.5
seconds apart (players' own requests are never slowed). Editions on one server take turns (a lock in
the temp folder): together they would be too much for Wikimedia.

If Wikimedia answers 429 (too many requests), every lookup to it stops for
the time it asks (at least a minute) and fails at once meanwhile; the warm-up
waits, and the server's log says so (a warning from `memi_engine.images`).
Meanwhile a card not yet cached comes without its details. A failed lookup is
retried after 5 minutes. Cards already cached cost nothing, so after the
first run only new or expired cards are fetched. A first run takes a while
(about 10 minutes for 200 cards in two languages, longer while another edition takes its turn); the game works meanwhile,
just more slowly on cards not yet cached.

| Variable          | Meaning                                       | Default                                 |
| ----------------- | --------------------------------------------- | --------------------------------------- |
| `MEMI_DATA_CACHE` | The disk cache's file; `""` turns it off.     | `memi-data.sqlite` in the temp folder   |
| `MEMI_WARM_UP`    | `0` turns the background warm-up off.         | on                                      |
| `MEMI_OG_CACHE`   | The folder drawn link previews are kept in.   | `memi-og` in the temp folder            |

**Who's asking.** Every request says who it is, as Wikimedia asks:
`memi-engine/<version> (https://world.memi.games)`. Set **`MEMI_CONTACT`** on
the server to an email Wikimedia can write to before it blocks anyone; it is
added to that line and stays out of the code. Editions should fetch through
these helpers rather than with `requests` of their own: only these share the
cache, the warm-up and the pause after a 429, and a server refused is refused
for every edition on it.

## `MemiConfig`

Passed to `create_app`. Common fields:

| Field             | Default              | Purpose                                  |
| ----------------- | -------------------- | ---------------------------------------- |
| `title`           | `"memi"`             | Header title.                            |
| `subtitle`        | `"practise…"`        | Header subtitle.                         |
| `themes`          | 8 built-in themes    | Available colour themes.                 |
| `default_theme`   | `"light"`            | Initial theme.                           |
| `sponsor_url`     | `None`               | Sponsor link (hidden if `None`).         |
| `about_html`      | `None`               | Custom HTML for the about page.          |
| `analytics_html`  | `None`               | Analytics snippet injected on the page.  |
| `favicon_color`   | `"#b8860b"`          | Favicon background colour.               |
| `wikipedia_lang`  | `"en"`               | Wikipedia edition for default images / *know more* links. |
| `related_sites`   | `[]`                 | Sibling games to link from the about page. |
| `label_*`         | English strings      | UI labels (for localization), incl. `label_share` / `label_link_copied` and the card count (below). |
| `html_lang`       | `"en"`               | `<html lang>` — set it for a non-English game; also the details panel's language. |
| `site_url`        | `None`               | Canonical origin; taken from the request if unset. |
| `description`     | `""`                 | Home page meta description; falls back to `about_html`. |
| `og_image`        | `None`               | Home page link-preview image (absolute URL); fallback for categories. |
| `og_previews`     | `True`               | Draw link previews from the game's own pictures (see below). |
| `category_intro`  | `""`                 | Visible line on a category page; pattern with `{category}`/`{count}`. |
| `label_contents`  | `"what's in…"`       | Summary of a category page's collapsed item list. |
| `contents_max`    | `200`                | Most item names that list will show.     |
| `layout`          | `"classic"`          | `"enriched"` adds the details panel and a prominent *know more*. |
| `category_labels` | `{}`                 | What the menu shows for key segments, e.g. `{"cultura": "culture"}`. |
| `category_descriptions` | `{}`           | A sentence or two per category key, for its page, side panel and meta description. |
| `filter_pages`    | `True`               | A landing page per filter option (see below). |
| `card_category_names` | `{}`             | How a shared card names a category, by key, where the automatic name won't do. |
| `indexnow_key`    | `None`               | Tells Bing and others about new pages on each deploy (see below). |
| `languages`       | `{}`                 | Other languages the game is also played in — see below. |

For a non-English game, set `wikipedia_lang` so the default image lookup and the
*"know more"* link resolve against that language's Wikipedia (e.g. `"pt"`). It
can also be set with the `MEMI_WIKIPEDIA_LANG` environment variable.

All UI strings are `label_*` fields, so a fully localized game keeps its labels
and `about_html` in its own language while the code stays English.

The **card count** over the picture is three of them. `label_card_total`
(`"{total} cards"`) and `label_card_count` (`"{count} of {total} cards"`, when
filters narrow the category) say how many cards there are; once a card is
dealt, `label_card_progress` (`"card {seen} of {count}"`) says how far along
the game is instead. Set it to `""` to keep the plain count — an edition that
rewrites the count itself must.

### More than one language

A game can be played in a second language too. List it in `languages`, with
the fields that read differently in it:

```python
config = MemiConfig(
    html_lang="pt",
    subtitle="pratica a tua memória",
    label_about="sobre",
    # ...the game's own language, as usual...
    languages={
        "en": {
            "subtitle": "practise your memory",
            "label_about": "about",
            "about_html": "<p>...</p>",
            "category_labels": {"cultura": "culture", "monumentos": "monuments"},
            # ...every label_* field, and anything else that's in Portuguese
        },
    },
)
```

The game's own language stays at `/`; English is served under `/en/` (`/en/`,
`/en/about`, `/en/<slug>` — slugs are shared), and the header gets a
`pt | en` switch linking each page to its counterpart. The choice is remembered
in a cookie: a visitor who picked English and opens `/monumentos` is sent to
`/en/monumentos`. Pages carry `hreflang` alternates, and the sitemap lists every
language.

The cards follow: `/api/random?lang=en` writes the details panel from English
Wikipedia, and each provider's `translations` turns its answers and tags into
English — anything without an entry shows as it is:

```python
class Animals(CategoryProvider):
    translations = {"en": {"Golfinho-roaz": "Bottlenose dolphin", "rei": "king"}}
```

### Instance static files

To serve your own logo or images, point `create_app` at a static folder; its
files take precedence over the engine's:

```python
app = create_app(config, instance_static="/path/to/static")
# served at /static/... , falling back to the engine's static files
```

## Search discoverability

One game is served from many URLs: `/`, a `/<slug>` landing page per category,
and `/about`. The category you are playing is a JavaScript variable, so nothing
in the markup distinguishes those pages — left alone they are one page repeated,
and a crawler indexes one and discards the rest.

The engine gives each of them its own metadata, derived from what the instance
already declares:

| Page | Title | Description | Canonical |
| --- | --- | --- | --- |
| `/` | `{title} — {subtitle}` | `description`, else the opening of `about_html` | `/` |
| `/<slug>` | `{category} — {title}` | `{category} — {description}` | the category's short slug |
| `/about` | `{label_about} — {title}` | as the home page | `/about` |

The title and description patterns are `home_title`, `category_title` and
`category_description` on `MemiConfig`; a category pattern can also use
`{count}`, the number of items in it. Defaults are punctuation only, so a
localized game stays in its own language without touching them.

A category page also renders content a crawler can read, since the game above
it is pure JavaScript state: the page's `<h1>`, which is the category's label
(the game's name above keeps its look, but isn't the heading there), the optional
`category_intro` line, and the category's item names in a `<details>` that is
**closed by default** — the names are the answers the game asks players to
recall, so they belong in the markup without being shown to a player who didn't
ask for them. The whole block is hidden from view (it is for crawlers and
screen readers, not for people). `label_contents` is that block's summary (localize it like any
other label); `contents_max` caps a long list at 200 names.

Every page also carries a `<nav>` of real links to each category page, hidden
from view (the menu already offers them) but in the markup. The menu
itself is buttons wired to JavaScript, so without it nothing on the site links
to a landing page at all.

Two more things fall out of this:

- **`/robots.txt`** opens the site, excludes `/api/` (JSON a crawler can do
  nothing with) and names the sitemap.
- **`/sitemap.xml`** lists `/`, `/about` and every category — built from the
  registry, so a new provider appears without an edit. A category whose last
  segment is unique answers at both `/food` and `/culture-food`; only the short
  one is listed, and the long one canonicalises to it.

Pages also say what they are in **structured data** (JSON-LD): the home page is
a `WebSite`, a category page a `Quiz` within it, with a `BreadcrumbList` back to
the home page.

**`category_descriptions`** gives a category a sentence or two of its own, by
key, with the same placeholders as `category_intro`. It shows in place of the
intro on the landing page and in the side panel, and is the page's meta
description, so no two category pages share a search snippet. Set it per
language in `languages`.

**Filter pages.** Each filter option holding at least `filter_page_min` (5)
cards, and fewer than the whole category, gets a landing page of its own —
`/flags/africa`, `/animals/dinosaurs` — for the searches that name one. It
opens the game with that option on, lists only its cards, links to its
category and the other options, and is in the sitemap. `filter_title` and
`filter_description` set its wording; `filter_pages=False` turns them off.
With one option of one filter on, the address bar shows that option's page.

**IndexNow.** With `indexnow_key` (or `MEMI_INDEXNOW_KEY`), the game serves the
key at `/<key>.txt` and, once per deploy and host, posts every sitemap URL to
IndexNow, so Bing and the others recrawl within hours rather than weeks. Local
hosts are skipped; a refused post is retried by the next process. The key is
public by design: it only proves the site is yours to the search engines.

### Link previews, sharing and home screens

A link shared in a chat app is judged by its picture, so the engine draws one
per page from the game's own cards (`memi_engine/og.py`, with Pillow):

- **`/og/<slug>.jpg`**: a 1200×630 grid of six of the category's pictures, with
  the game's badge in `favicon_color`. Which six is a shuffle seeded by the
  category key, so the preview is the same every time. To choose instead, list
  items in the provider's **`preview_items`**; they go first, in order.
- **`/og.jpg`**: one picture from each of six categories, for the home page,
  unless the instance sets its own `og_image`.

Pictures come from each provider's `get_image`; SVGs (flags as files, maps)
are skipped. A preview is drawn on its first request and kept on disk for a
day (`MEMI_OG_CACHE`), so every worker serves it at once. One
with no pictures to draw redirects to `og_image`, or is a 404. Set
`og_previews=False` to turn all of this off.

**Sharing a card.** The **share** button sends the card on screen, to ask a
friend (memi keeps no score to share). Each card has a link,
`/<slug>/c/<code>`, that opens that card first, not yet revealed, and then
plays its category on. The code is a short hash, not the answer. Card pages
are `noindex` and stay out of the sitemap.

- **On a computer** the button copies the card's link. Pasted into a chat, the
  app shows its preview, **`/og/c/<slug>/<code>.jpg`**: a memi card drawn by
  the server, with the card's picture, its question on a seal ("who is it?")
  and the game's name. A picture the server can't fetch (an SVG, a host that
  refuses servers, such as Fandom's) shows a question mark in its place.
  Computers have a share sheet too, but its *Copy* keeps only a picture,
  which chat apps paste without the link, so the engine doesn't use it there.
- **On a phone or tablet** the button opens the share sheet with the same card
  drawn by the browser (square, 1080×1080), with the link as text.

**Sharing the answer.** Once a card is revealed, the share button opens a
choice of two: *ask a friend* (a question in a speech bubble), the link
above, and *share the answer* (a lightbulb), for a card worth telling about.
The answer's link, **`/<slug>/a/<code>`**, opens the card revealed, with its
details, and the game carries on from it. Its title is the answer
("Fernando Pessoa — people · memi"), its description the first sentence of
the card's summary (else its tag), which chat apps show under the preview,
**`/og/a/<slug>/<code>.jpg`**: the card with, in the seal's place, its answer
and tag. A phone shares the same card drawn square, with the answer and the
summary's first sentence as text. `label_ask_friend` and
`label_share_answer` name the two choices.

The card names its category with the one it sits in, `countries › shapes`, as
`shapes` alone doesn't say of what; a category named like its parent says it
once. Where that reads badly, `card_category_names` names it instead, by key:
`{"culture:sports:olympics:summer": "summer olympics"}`. `card_title` and
`card_description` set the card page's title and description.

The cards are lettered in Bricolage Grotesque (a bold, narrow instance shipped
in `memi_engine/static/fonts/`, under the SIL Open Font License — see
`OFL-bricolage.txt` there).

**`/manifest.webmanifest`** and the PNG icons **`/icon-{180,192,512}.png`**
(the favicon, drawn) let a player add the game to their home screen as an app.

Canonical and `og:` URLs need the site's real origin. Behind a reverse proxy
that sends `X-Forwarded-Proto` and `X-Forwarded-Host` (Caddy does by default)
the engine works it out per request. Set `site_url` — or `MEMI_SITE_URL` — to
pin it instead.

Set **`html_lang`** per instance. It defaults to `"en"`, and a Portuguese game
that tells Google it is English is a game shown to the wrong people.

## Deployment

The app is a standard WSGI Flask app. For production, install the `server`
extra and run under gunicorn:

```bash
pip install "memi-engine[server]"
gunicorn "yourgame:app"
```

Two optional data files are read from the working directory at runtime:
`excluded_items.txt` (items to hide) and `reported_items.log` (written when
players report a bad card).

**Speed.** The pages ask for their CSS and JS as `?v=<release>`, and the engine
sends those with a one-year `immutable` Cache-Control: a new release is a new
address, so returning players download them once per release. Compression is
the reverse proxy's job; with Caddy, put `encode zstd gzip` in the site's
block. The card cache (see [Images](#images)) lives in the system's temp
folder by default; point `MEMI_DATA_CACHE` elsewhere to keep it across
reboots.

## Live examples

Real games built on this engine, all linked from
[memi.games](https://memi.games): [memi world](https://world.memi.games) ·
[memi portugal](https://pt.memi.games) · [memi lisboa](https://lx.memi.games) ·
[memi slovensko](https://sk.memi.games) · [memi US](https://us.memi.games).

## Development

```bash
uv sync --extra dev
pytest          # run the test suite
ruff check .    # lint
```

## License

MIT — see [LICENSE](LICENSE). The card font, Bricolage Grotesque, is under the
SIL Open Font License 1.1 (`memi_engine/static/fonts/OFL-bricolage.txt`).
