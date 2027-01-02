"""Generic Flask app for memi instances.

All category-specific logic lives in CategoryProviders. This module
handles routing, filtering, and the game loop — without knowing
anything about specific categories.
"""

from __future__ import annotations

import fcntl
import hashlib
import logging
import os
import random
import subprocess
import tempfile
import threading
import time
from urllib.parse import quote
from xml.sax.saxutils import escape

from flask import (
    Flask,
    Response,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
)
from werkzeug.middleware.proxy_fix import ProxyFix

from memi_engine import deck, images, indexnow, og, registry, seo
from memi_engine.config import MemiConfig
from memi_engine.menu import build_menu

_logger = logging.getLogger(__name__)

# Items excluded via the review system
_excluded_items: set[str] = set()


def create_app(config: MemiConfig, instance_static: str | None = None) -> Flask:
    """Create a Flask app for a memi instance.

    Args:
        config: MemiConfig with title, themes, footers, etc.
        instance_static: Path to the instance's static folder (for logos, etc.).
            If provided, files here are served alongside the engine's static files.
    """
    images.set_wikipedia_lang(config.wikipedia_lang)
    images.set_details_lang(config.html_lang)

    engine_dir = os.path.dirname(__file__)
    engine_templates = os.path.join(engine_dir, "templates")
    engine_static = os.path.join(engine_dir, "static")

    # Disable Flask's built-in static handler — we'll handle it ourselves
    app = Flask(
        __name__,
        template_folder=engine_templates,
        static_folder=None,
    )

    # Every memi site runs behind Caddy, which terminates HTTPS and proxies to
    # gunicorn on localhost. Without this the app only ever sees the plain-HTTP
    # inner hop, and would publish canonical and og: URLs on http://127.0.0.1.
    # One hop, and only the two headers that decide the origin.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=1)

    # Custom static file handler: instance first, then engine
    static_dirs = (
        [instance_static, engine_static] if instance_static else [engine_static]
    )

    @app.route("/static/<path:filename>")
    def static(filename):
        for d in static_dirs:
            if d and os.path.isfile(os.path.join(d, filename)):
                # The pages ask for ?v=<release>: a new release is a new
                # address, so a browser may keep this one for good.
                if request.args.get("v"):
                    resp = send_from_directory(d, filename, max_age=31536000)
                    resp.cache_control.immutable = True
                    return resp
                return send_from_directory(d, filename)
        return "Not found", 404

    @app.route("/favicon.svg")
    def favicon():
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            f'<rect width="64" height="64" rx="14" fill="{config.favicon_color}"/>'
            '<text x="32" y="46" font-family="system-ui,-apple-system,sans-serif" '
            'font-size="40" font-weight="700" text-anchor="middle" fill="#fff" '
            'letter-spacing="-1">m</text>'
            "</svg>"
        )
        return Response(svg, mimetype="image/svg+xml")

    # Detect git version
    if not config.version:
        try:
            config.version = (
                subprocess.check_output(
                    ["git", "rev-parse", "--short", "HEAD"],
                    stderr=subprocess.DEVNULL,
                )
                .decode()
                .strip()
            )
        except Exception:
            config.version = "dev"

    # Load excluded items
    _load_excluded_items(app)

    # --- Languages ---
    #
    # The game's own language is served at /, each of config.languages under
    # /<code>/. Everything a page shows comes from that language's config.
    base_lang = config.lang
    configs = {base_lang: config}
    for code in config.languages:
        configs[code] = config.for_language(code)
    lang_cookie = "memi-lang"

    def _prefix(lang: str) -> str:
        return "" if lang == base_lang else f"/{lang}"

    def _switch(lang: str, path: str) -> list[dict]:
        """The header's language switch: each language's URL for this page."""
        if len(configs) < 2:
            return []
        return [
            {
                "code": code,
                "href": _prefix(code) + path if path != "/" else _prefix(code) + "/",
                "active": code == lang,
            }
            for code in configs
        ]

    def _preferred_elsewhere(lang: str, path: str):
        """Send a visitor who chose another language to that language's page.

        Only for the game's own language: a link shared in English stays in
        English for whoever opens it.
        """
        chosen = request.cookies.get(lang_cookie)
        if lang == base_lang and chosen in configs and chosen != base_lang:
            return redirect(_prefix(chosen) + path)
        return None

    # --- Routes ---

    def _site_url() -> str:
        """Origin that canonical, og: and sitemap URLs are built on."""
        pinned = config.site_url or os.environ.get("MEMI_SITE_URL")
        return (pinned or request.url_root).rstrip("/")

    def _preview_url(path: str) -> str | None:
        """Where a drawn link preview (see og.py) is served, unless turned off."""
        return _site_url() + quote(path) if config.og_previews else None

    def _page(
        meta: dict,
        path: str,
        lang: str = "",
        key: str | None = None,
        parent: tuple[str, str] | None = None,
        og_path: str | None = None,
    ) -> dict:
        """Head metadata for one page: what it is, and where it really lives.

        ``path`` is the page's path in the game's own language; ``lang`` picks
        which language's URL is canonical. With other languages, ``alternates``
        lists every version for hreflang. ``key`` marks a category's page;
        ``parent`` (the category's label and path) a filter option's page
        within it, whose preview is the category's (``og_path``).
        """
        lang = lang or base_lang
        cfg = configs[lang]
        full = (_prefix(lang) + path) if path != "/" else (_prefix(lang) + "/")
        canonical = _site_url() + quote(full)
        home = _site_url() + quote(_prefix(lang) + "/")
        if key:
            # A category shares as its own pictures; the instance's image is
            # the fallback. The home page is the other way round.
            og_image = _preview_url(f"/og{og_path or path}.jpg") or config.og_image
            if parent:
                parent = (parent[0], _site_url() + quote(_prefix(lang) + parent[1]))
            jsonld = seo.category_jsonld(
                cfg, key, meta, canonical, home, og_image, parent
            )
        else:
            og_image = config.og_image or _preview_url("/og.jpg")
            jsonld = seo.home_jsonld(cfg, home) if path == "/" else None
        return {
            "title": meta["title"],
            "description": meta["description"],
            "canonical": canonical,
            "og_image": og_image,
            # Drawn here, so its size is known: lets a chat app lay out the
            # card before the image has loaded.
            "og_drawn": bool(og_image) and og_image != config.og_image,
            "jsonld": jsonld,
            "alternates": [
                {"lang": code, "href": _site_url() + quote(link["href"])}
                for code, link in zip(configs, _switch(lang, path))
            ],
        }

    def _category_items(key: str) -> list[str]:
        provider = registry.get(key)
        if not provider:
            return []
        return [i for i in provider.items if i not in _excluded_items]

    def _category_page_meta(key: str, lang: str = "") -> dict:
        cfg = configs[lang or base_lang]
        return seo.category_meta(cfg, key, len(_category_items(key)))

    def _intro_picture(key: str, lang: str = "") -> dict | None:
        """The category's small picture under its description, alt in ``lang``."""
        provider = registry.get(key)
        picture = getattr(provider, "intro_picture", None) if provider else None
        if not picture or not picture.get("src"):
            return None
        lang = lang or base_lang
        alt = picture.get("alt", "")
        if alt and lang != base_lang:
            alt = provider.translate(alt, lang)
        return {"src": picture["src"], "href": picture.get("href", ""), "alt": alt}

    def _category_content(key: str, lang: str = "") -> dict:
        """The server-rendered half of a category landing page.

        The game itself is a canvas of JavaScript state, so without this the
        page is a heading and some buttons — roughly forty words, none of them
        about this category. The item names are the words people actually
        search, and they are already here; they just never reached the markup.
        """
        lang = lang or base_lang
        cfg = configs[lang]
        items = _category_items(key)
        shown = items[: cfg.contents_max]
        if lang != base_lang:
            provider = registry.get(key)
            shown = [provider.translate(i, lang) for i in shown]
        return {
            "label": seo.category_label(key, cfg.category_labels),
            "intro": seo.category_intro(cfg, key, len(items)),
            "picture": _intro_picture(key, lang),
            "count": len(items),
            # Not "items": Jinja resolves `category.items` to dict.items.
            "names": shown,
            "hidden": len(items) - len(shown),
            "links": _filter_links(key, lang),
        }

    def _filter_pages() -> dict:
        """seo.filter_pages over the cards the game plays (exclusions out)."""
        if not config.filter_pages:
            return {}
        pages = seo.filter_pages(registry.get_all(), config.filter_page_min)
        if not _excluded_items:
            return pages
        kept: dict = {}
        for key, options in pages.items():
            for slug, page in options.items():
                items = [i for i in page["items"] if i not in _excluded_items]
                if len(items) >= config.filter_page_min:
                    kept.setdefault(key, {})[slug] = {**page, "items": items}
        return kept

    _card_codes: dict = {}

    def _card_item(key: str | None, code: str) -> str | None:
        """The card a share code names in a category, if it still plays."""
        if not key or not registry.get(key):
            return None
        items = _category_items(key)
        codes = _card_codes.get(key)
        if codes is None or len(codes) != len(items):
            codes = {seo.card_code(key, item): item for item in items}
            _card_codes[key] = codes
        return codes.get(code)

    def _filter_page_slugs() -> dict:
        slugs: dict = {}
        for key, options in _filter_pages().items():
            for option_slug, page in options.items():
                by_filter = slugs.setdefault(key, {}).setdefault(page["filter"], {})
                by_filter[page["option"]] = option_slug
        return slugs

    def _filter_links(key: str, lang: str, current: str | None = None) -> list:
        """Links between a category's page and its options' pages."""
        cfg = configs[lang]
        slug = seo.canonical_slugs(registry.get_all()).get(key)
        options = _filter_pages().get(key, {})
        if not slug or not options:
            return []
        links = []
        if current:
            label = seo.category_label(key, cfg.category_labels)
            links.append({"text": label, "href": f"{_prefix(lang)}/{slug}"})
        links += [
            {"text": page["option"], "href": f"{_prefix(lang)}/{slug}/{option}"}
            for option, page in options.items()
            if option != current
        ]
        return links

    def _render_index(initial_category=None, page=None, category=None,
                      lang="", path="/", initial_filters=None, initial_card=None,
                      reveal=False):
        lang = lang or base_lang
        cfg = configs[lang]
        top_level, subs = build_menu(cfg.category_labels)
        # Collect all unique filters from all providers
        all_filters = _collect_filters()
        return render_template(
            "index.html",
            top_level=top_level,
            subcategories=subs,
            version=config.version,
            config=cfg,
            filters=all_filters,
            initial_category=initial_category,
            category_slugs=seo.canonical_slugs(registry.get_all()),
            # The side panel's heading and intro for whichever category is
            # playing; the game changes category without loading a page.
            category_info={
                key: {
                    "label": seo.category_label(key, cfg.category_labels),
                    # As the shared card names it: "countries › shapes".
                    "card": seo.card_category_label(
                        key, cfg.category_labels, cfg.card_category_names
                    ),
                    "intro": seo.category_intro(cfg, key, len(_category_items(key))),
                    "picture": _intro_picture(key, lang),
                }
                for key in registry.get_all()
            },
            category=category,
            initial_filters=initial_filters,
            initial_card=initial_card,
            # A card shared with its answer opens revealed.
            initial_reveal=reveal,
            # Which filter option has a page, so the address bar can follow
            # the filter bar: {key: {filter: {option: slug}}}.
            filter_page_slugs=_filter_page_slugs(),
            # Real links to every category page. The menu is buttons wired to
            # JavaScript, so until now nothing on the site linked to a landing
            # page — they existed, and only the sitemap said so.
            category_index=sorted(
                (seo.category_label(key, cfg.category_labels), slug)
                for key, slug in seo.canonical_slugs(registry.get_all()).items()
            ),
            page=page or _page(seo.home_meta(cfg), "/", lang),
            lang=lang,
            prefix=_prefix(lang),
            languages=_switch(lang, path),
            lang_cookie=lang_cookie,
        )

    def index(lang=""):
        lang = lang or base_lang
        # ?cat=<key> opens the game straight into a category (shareable link);
        # otherwise fall back to config.default_category so the home page lands
        # on a live card instead of an empty "pick a category" screen.
        cat = request.args.get("cat", "")
        initial = cat if registry.get(cat) else None
        if initial is None and registry.get(config.default_category or ""):
            initial = config.default_category
        if not cat:
            elsewhere = _preferred_elsewhere(lang, "/")
            if elsewhere:
                return elsewhere
        # `?cat=` is the same page as that category's own URL, so it points at
        # it rather than competing with it. A bare `/` is the home page and
        # canonicalises to itself, even when a default category is showing.
        page = None
        path = "/"
        if cat and initial:
            slug = seo.canonical_slugs(registry.get_all()).get(initial)
            if slug:
                path = f"/{slug}"
                page = _page(
                    _category_page_meta(initial, lang), path, lang, initial
                )
        category = _category_content(initial, lang) if page else None
        return _render_index(initial, page, category, lang, path)

    def category_landing(slug, lang=""):
        lang = lang or base_lang
        # Pretty per-category landing pages, e.g. /food -> culture:food.
        key = seo.category_slugs(registry.get_all()).get(slug)
        if key is None:
            abort(404)
        # A category with a unique last segment answers at both /food and
        # /culture-food. Both keep working; the canonical names the short one
        # so the pair is never indexed as two pages.
        canonical = seo.canonical_slugs(registry.get_all()).get(key, slug)
        elsewhere = _preferred_elsewhere(lang, f"/{canonical}")
        if elsewhere:
            return elsewhere
        return _render_index(
            key,
            _page(_category_page_meta(key, lang), f"/{canonical}", lang, key),
            _category_content(key, lang),
            lang,
            f"/{canonical}",
        )

    def filter_landing(slug, option, lang=""):
        """One filter option's page, e.g. /flags/africa: the game with it on."""
        lang = lang or base_lang
        key = seo.category_slugs(registry.get_all()).get(slug)
        page = _filter_pages().get(key or "", {}).get(option)
        if page is None:
            abort(404)
        canonical = seo.canonical_slugs(registry.get_all()).get(key, slug)
        path = f"/{canonical}/{option}"
        elsewhere = _preferred_elsewhere(lang, path)
        if elsewhere:
            return elsewhere
        cfg = configs[lang]
        provider = registry.get(key)
        items = page["items"]
        # As the filter bar shows it: options aren't translated.
        shown_option = page["option"]
        label = seo.category_label(key, cfg.category_labels)
        meta = seo.filter_meta(cfg, key, shown_option, len(items))
        meta["crumb"] = shown_option
        shown = items[: cfg.contents_max]
        if lang != base_lang:
            shown = [provider.translate(i, lang) for i in shown]
        content = {
            "label": f"{label}: {shown_option}",
            "intro": meta["intro"],
            "count": len(items),
            "names": shown,
            "hidden": len(items) - len(shown),
            "links": _filter_links(key, lang, option),
        }
        return _render_index(
            key,
            _page(meta, path, lang, key, (label, f"/{canonical}"), f"/{canonical}"),
            content,
            lang,
            path,
            {page["filter"]: [page["option"]]},
        )

    def _answer_name(provider, item: str, found: dict, lang: str) -> str:
        """A card's answer as the game shows it, in ``lang``."""
        if provider.override_name:
            name = item
        else:
            name = found.get("name", item)
            if "(" in name:  # "Mercury (planet)": the article's, not the answer
                name = name.split("(")[0].strip()
        return provider.translate(name, lang) if lang != base_lang else name

    def _answer_tag(provider, item: str, lang: str) -> str | None:
        tag = provider.get_tag(item)
        if tag and lang != base_lang:
            tag = provider.translate(tag, lang)
        return tag

    def _answer(key: str, item: str, lang: str) -> dict | None:
        """What a revealed card says: its answer, tag and first sentence."""
        provider = registry.get(key)
        found = provider.get_image(item)
        if not found or not found.get("image"):
            return None
        sentence = ""
        if config.layout == "enriched":
            token = images.use_details_lang(lang if lang != base_lang else None)
            try:
                details = provider.get_details(item) or {}
            finally:
                images.reset_details_lang(token)
            sentence = seo.first_sentence(details.get("text", ""))
        return {
            "name": _answer_name(provider, item, found, lang),
            "tag": _answer_tag(provider, item, lang) or "",
            "sentence": sentence,
            "found": found,
        }

    def _card_question(key: str, lang: str) -> str:
        """A category's question ("who is it?") in one of the game's languages."""
        provider = registry.get(key)
        question = provider.question or configs[lang].label_what_is_it
        if provider.question and lang != base_lang:
            question = provider.translate(provider.question, lang)
        return question

    def card_landing(slug, code, lang="", answer=False):
        """A shared card, /flags/c/3f9a2b1c: that card first, then the category.

        ``answer``: the card shared revealed, /flags/a/3f9a2b1c, which opens
        it revealed, its answer in the title and preview. A card since taken
        out of the game opens its category instead.
        """
        lang = lang or base_lang
        key = seo.category_slugs(registry.get_all()).get(slug)
        if key is None:
            abort(404)
        canonical = seo.canonical_slugs(registry.get_all()).get(key, slug)
        if _card_item(key, code) is None:
            return redirect(f"{_prefix(lang)}/{canonical}")
        path = f"/{canonical}/{'a' if answer else 'c'}/{code}"
        elsewhere = _preferred_elsewhere(lang, path)
        if elsewhere:
            return elsewhere
        cfg = configs[lang]
        revealed = _answer(key, _card_item(key, code), lang) if answer else None
        if revealed:
            meta = seo.answer_meta(
                cfg, key, revealed["name"], revealed["tag"], revealed["sentence"]
            )
        else:
            question = _card_question(key, lang)
            meta = seo.card_meta(cfg, key, question, len(_category_items(key)))
        page = _page(meta, path, lang)
        # Its own picture as the preview, the question (or the answer) in the
        # page's language; kept out of search results, where a page per card
        # would be thousands of near-empty pages.
        kind = "a" if revealed else "c"
        drawn_card = _preview_url(f"/og/{kind}/{canonical}/{code}.jpg")
        if drawn_card and lang != base_lang:
            drawn_card += f"?l={lang}"
        page["og_image"] = drawn_card or (
            _preview_url(f"/og/{canonical}.jpg") or config.og_image
        )
        drawn = page["og_image"] != config.og_image
        page["og_drawn"] = bool(page["og_image"]) and drawn
        page["robots"] = "noindex"
        return _render_index(
            key, page, None, lang, path, None, code, reveal=bool(revealed)
        )

    def answer_landing(slug, code, lang=""):
        return card_landing(slug, code, lang, answer=True)

    def about(lang=""):
        lang = lang or base_lang
        elsewhere = _preferred_elsewhere(lang, "/about")
        if elsewhere:
            return elsewhere
        cfg = configs[lang]
        return render_template(
            "about.html",
            version=config.version,
            config=cfg,
            page=_page(seo.about_meta(cfg), "/about", lang),
            lang=lang,
            prefix=_prefix(lang),
            languages=_switch(lang, "/about"),
            lang_cookie=lang_cookie,
        )

    app.add_url_rule("/", "index", index)
    app.add_url_rule("/<slug>", "category_landing", category_landing)
    app.add_url_rule("/<slug>/<option>", "filter_landing", filter_landing)
    app.add_url_rule("/<slug>/c/<code>", "card_landing", card_landing)
    app.add_url_rule("/<slug>/a/<code>", "answer_landing", answer_landing)
    app.add_url_rule("/about", "about", about)
    for code in configs:
        if code == base_lang:
            continue
        # /en -> /en/, so the language's home has one address. Permanent, so
        # search engines index only /en/ and stop listing /en.
        app.add_url_rule(
            f"/{code}", f"index_{code}_bare",
            lambda code=code: redirect(f"/{code}/", 301),
        )
        app.add_url_rule(
            f"/{code}/", f"index_{code}", lambda code=code: index(code)
        )
        app.add_url_rule(
            f"/{code}/about", f"about_{code}", lambda code=code: about(code)
        )
        app.add_url_rule(
            f"/{code}/<slug>", f"category_landing_{code}",
            lambda slug, code=code: category_landing(slug, code),
        )
        app.add_url_rule(
            f"/{code}/<slug>/<option>", f"filter_landing_{code}",
            lambda slug, option, code=code: filter_landing(slug, option, code),
        )
        app.add_url_rule(
            f"/{code}/<slug>/c/<card>", f"card_landing_{code}",
            lambda slug, card, code=code: card_landing(slug, card, code),
        )
        app.add_url_rule(
            f"/{code}/<slug>/a/<card>", f"answer_landing_{code}",
            lambda slug, card, code=code: answer_landing(slug, card, code),
        )

    @app.route("/robots.txt")
    def robots_txt():
        """Open the site to crawlers and point them at the sitemap.

        The game data endpoints are excluded: they answer with JSON a crawler
        can do nothing with, and /api/random is different on every request.
        """
        body = (
            "User-agent: *\n"
            "Allow: /\n"
            "Disallow: /api/\n"
            "\n"
            f"Sitemap: {_site_url()}/sitemap.xml\n"
        )
        return Response(body, mimetype="text/plain")

    def _sitemap_paths() -> list[str]:
        """Every page worth indexing, as paths: the sitemap's, and IndexNow's."""
        pages = ["/", "/about"]
        slugs = seo.canonical_slugs(registry.get_all())
        pages += [f"/{slug}" for slug in sorted(slugs.values())]
        # Each filter option's page, after its category's.
        filtered = _filter_pages()
        pages += [
            f"/{slugs[key]}/{option}"
            for key in sorted(filtered, key=lambda k: slugs[k])
            for option in filtered[key]
        ]
        return [
            (_prefix(code) + page) if page != "/" else (_prefix(code) + "/")
            for code in configs
            for page in pages
        ]

    @app.route("/sitemap.xml")
    def sitemap_xml():
        """Every page worth indexing, built from the registry.

        The category pages are reachable in the UI only by clicking a button,
        so without this a crawler finds the home page and nothing else. A new
        provider appears here the moment it registers — nothing to maintain.
        """
        base = _site_url()
        paths = _sitemap_paths()
        urls = "".join(
            f"<url><loc>{escape(base + quote(path))}</loc></url>" for path in paths
        )
        body = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            f"{urls}</urlset>"
        )
        return Response(body, mimetype="application/xml")

    # --- IndexNow: tell Bing and others what a deploy changed ---

    indexnow_key = config.indexnow_key or os.environ.get("MEMI_INDEXNOW_KEY", "")
    if indexnow_key and not indexnow.valid_key(indexnow_key):
        _logger.warning("IndexNow key is not 8-128 letters, digits or dashes; off")
        indexnow_key = ""

    if indexnow_key:
        app.add_url_rule(
            f"/{indexnow_key}.txt", "indexnow_key",
            lambda: Response(indexnow_key, mimetype="text/plain"),
        )

        indexnow_hosts: set[str] = set()

        @app.before_request
        def _indexnow_once():
            # The first request a new version serves knows the host; the
            # claim keeps it to one post per host and deploy, across workers.
            origin = _site_url()
            host = origin.split("://", 1)[-1].split("/", 1)[0].split(":")[0]
            if host in indexnow_hosts:
                return
            indexnow_hosts.add(host)
            if app.testing or not indexnow.claim(host, config.version or "dev"):
                return
            urls = [origin + quote(path) for path in _sitemap_paths()]
            indexnow.submit_in_background(
                host, indexnow_key, origin, urls, config.version or "dev"
            )

    # --- Link previews, icons and the app manifest ---

    @app.route("/og/<slug>.jpg")
    def og_category(slug):
        """A category's link preview: a grid of its own pictures (og.py)."""
        key = seo.category_slugs(registry.get_all()).get(slug)
        if key is None or not config.og_previews:
            abort(404)
        provider = registry.get(key)
        items = _category_items(key)
        items = og.pick(key, items, first=provider.preview_items)
        candidates = [(provider.get_image, item) for item in items]
        return _preview_response(f"cat:{key}", candidates)

    @app.route("/og/c/<slug>/<code>.jpg")
    def og_card(slug, code):
        """A shared card's preview: its own picture, else a question mark."""
        key = seo.category_slugs(registry.get_all()).get(slug)
        item = _card_item(key, code)
        if item is None or not config.og_previews:
            abort(404)
        provider = registry.get(key)
        lang = request.args.get("l", "")
        lang = lang if lang in configs else base_lang
        cfg = configs[lang]
        data = og.card_preview(
            f"card:{lang}:{key}:{item}", (provider.get_image, item), _site_url(),
            _card_question(key, lang),
            seo.card_category_label(
                key, cfg.category_labels, cfg.card_category_names
            ),
            cfg.title, provider.image_outline,
        )
        resp = Response(data, mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp

    @app.route("/og/a/<slug>/<code>.jpg")
    def og_answer(slug, code):
        """A card shared with its answer: its picture, answer and tag."""
        key = seo.category_slugs(registry.get_all()).get(slug)
        item = _card_item(key, code)
        if item is None or not config.og_previews:
            abort(404)
        provider = registry.get(key)
        lang = request.args.get("l", "")
        lang = lang if lang in configs else base_lang
        cfg = configs[lang]
        revealed = _answer(key, item, lang)
        if revealed is None:
            abort(404)
        data = og.answer_preview(
            f"answer:{lang}:{key}:{item}", (provider.get_image, item), _site_url(),
            revealed["name"], revealed["tag"],
            seo.card_category_label(
                key, cfg.category_labels, cfg.card_category_names
            ),
            cfg.title, provider.image_outline,
        )
        resp = Response(data, mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp

    @app.route("/og.jpg")
    def og_home():
        """The home page's preview: a picture from each of six categories."""
        if not config.og_previews:
            abort(404)
        candidates = []
        for key in og.pick("home", sorted(registry.get_all()), og.CANDIDATES):
            items = _category_items(key)
            if items:
                first = registry.get(key).preview_items
                item = og.pick(key, items, 1, first)[0]
                candidates.append((registry.get(key).get_image, item))
        return _preview_response("home", candidates)

    def _preview_response(cache_key, candidates):
        data = og.preview(cache_key, candidates, config.favicon_color, _site_url())
        if data is None:
            if config.og_image:
                return redirect(config.og_image)
            abort(404)
        resp = Response(data, mimetype="image/jpeg")
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp

    @app.route("/icon-<int:size>.png")
    def icon(size):
        """The favicon as a PNG, for home screens (manifest, apple-touch-icon)."""
        if size not in og.ICON_SIZES:
            abort(404)
        resp = Response(og.icon_png(size, config.favicon_color), mimetype="image/png")
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp

    @app.route("/manifest.webmanifest")
    def manifest():
        """Lets a player add the game to their home screen as an app."""
        body = {
            "name": config.title,
            "short_name": config.title,
            "description": seo.site_description(config),
            "lang": config.html_lang,
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "background_color": config.favicon_color,
            "theme_color": config.favicon_color,
            "icons": [
                {"src": f"/icon-{size}.png", "sizes": f"{size}x{size}",
                 "type": "image/png"}
                for size in og.ICON_SIZES if size != 180
            ] + [{"src": "/favicon.svg", "sizes": "any", "type": "image/svg+xml"}],
        }
        resp = jsonify(body)
        resp.mimetype = "application/manifest+json"
        return resp

    def _filtered_items(provider) -> list[str]:
        """The provider's items that the request's filters leave, unexcluded."""
        items = list(provider.items)
        for filter_name, filter_map in provider.filters.items():
            param = request.args.get(filter_name, "")
            if param:
                allowed = set()
                for val in param.split(","):
                    allowed.update(filter_map.get(val, []))
                items = [i for i in items if i in allowed]
        return [i for i in items if i not in _excluded_items]

    @app.route("/api/random")
    def random_item():
        # A game played in another of its languages: answers and tags in it,
        # and the details panel from that Wikipedia edition.
        lang = request.args.get("lang", "")
        if lang not in configs:
            lang = base_lang
        token = images.use_details_lang(lang if lang != base_lang else None)
        try:
            return _random_item(lang)
        finally:
            images.reset_details_lang(token)

    def _random_item(lang):
        cats = request.args.get("cats", "")
        cat_list = [c for c in cats.split(",") if registry.get(c)]
        if not cat_list:
            return jsonify({"error": "Unknown category"}), 400

        seen = _seen_items(provider_items_for=cat_list)

        # The card count over the filter bar: every card of the selected
        # categories, and those the filters leave.
        total = sum(
            len([i for i in registry.get(c).items if i not in _excluded_items])
            for c in cat_list
        )
        count = sum(len(_filtered_items(registry.get(c))) for c in cat_list)

        category = random.choice(cat_list)
        provider = registry.get(category)
        items = _filtered_items(provider)
        if not items:
            return jsonify({"error": "No items for these filters"}), 400
        unseen = [i for i in items if i not in seen]
        if not unseen:
            return jsonify({"error": "All items seen"}), 400
        candidates = random.sample(unseen, min(10, len(unseen)))
        # A shared card (see card_landing) first, whatever the filters say.
        shared = _card_item(category, request.args.get("card", ""))
        if shared:
            candidates = [shared, *[c for c in candidates if c != shared]]

        for item in candidates:
            result = provider.get_image(item)
            if not result or not result.get("image"):
                continue

            result["item"] = item
            result["image"] = images.card_picture(result["image"])
            result["share"] = seo.card_code(category, item)
            # Which category the card came from, for its share link: with
            # several categories on, the page's own address isn't the card's.
            result["share_category"] = category
            result["count"] = count
            result["total"] = total

            result["name"] = _answer_name(provider, item, result, lang)
            tag = _answer_tag(provider, item, lang)
            if tag:
                result["tag"] = tag
                if provider.tag_style:
                    result["tag_style"] = provider.tag_style

            # Clue
            clue = provider.get_clue(item)
            if clue:
                result["clue"] = clue

            if provider.light_bg:
                result["light_bg"] = True
            if provider.image_outline:
                result["image_outline"] = True

            # The panel's question, when the category asks its own.
            if provider.question:
                result["question"] = (
                    provider.translate(provider.question, lang)
                    if lang != base_lang
                    else provider.question
                )

            # Speaker button on reveal (any layout).
            audio = provider.get_audio(item)
            if audio:
                result["audio"] = audio

            # Details panel (enriched layout only — classic never shows it, so
            # don't pay for whatever the provider does to build it).
            if config.layout == "enriched":
                details = provider.get_details(item)
                if details:
                    result["details"] = details

            # Footers
            if provider.footers:
                result["footers"] = provider.footers

            return jsonify(result)

        return jsonify({"error": "No image found"}), 404

    @app.route("/api/report", methods=["POST"])
    def report():
        data = request.get_json(silent=True) or {}
        item = data.get("item", "")
        cats = data.get("cats", "")
        if item:
            _logger.info(f"REPORTED: {item} (categories: {cats})")
            logging.getLogger("reports").info(
                f"REPORTED: {item} (categories: {cats})"
            )
        return jsonify({"ok": True})

    @app.route("/api/deck")
    def api_deck():
        """The edition's cover cards (see deck.py), for memi.games too."""
        site = _site_url()
        slugs = seo.canonical_slugs(registry.get_all())
        cards = []
        for card in config.deck or deck.load(_edition_id()):
            key, item = card.get("category"), card.get("item")
            code = seo.card_code(key, item) if registry.get(key) else ""
            if not code or _card_item(key, code) is None:
                continue  # a card since taken out of the game
            img = card.get("img", "")
            out = {
                "c": key,
                "seal": _card_question(key, base_lang),
                "u": f"{site}/{slugs.get(key, key)}/c/{code}",
            }
            if img:
                out["img"] = site + img if img.startswith("/") else img
            if card.get("thumb"):
                out["thumb"] = card["thumb"]
            for field_name in ("pos", "w", "f", "credit"):
                if card.get(field_name):
                    out[field_name] = card[field_name]
            cards.append(out)
        resp = jsonify({"cards": cards})
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Cache-Control"] = "public, max-age=600"
        return resp

    @app.route("/healthz")
    def healthz():
        return jsonify({"status": "ok", "categories": len(registry.get_all())})

    if WARM_UP:
        _start_warm_up(config, configs, base_lang)

    return app


def _seen_items(provider_items_for: list[str]) -> set[str]:
    """The items this player has already seen, from the ``seen`` parameters.

    The page sends one ``seen=`` per item, since names can contain commas
    ("Pantheon, Rome"). A page loaded before that change still sends them
    joined by commas in a single value: split that, unless the whole value is
    itself an item.
    """
    values = request.args.getlist("seen")
    if len(values) == 1 and "," in values[0]:
        known = {
            item
            for key in provider_items_for
            for item in (registry.get(key).items if registry.get(key) else [])
        }
        if values[0] not in known:
            values = values[0].split(",")
    return {v for v in values if v}


def _collect_filters() -> dict:
    """Collect all unique filters across all providers.

    Returns a dict like:
    {
        "continents": {
            "categories": ["geography:countries:flags", ...],
            "options": ["africa", "america", "asia", ...],
            "by_category": {"geography:countries:flags": ["africa", ...], ...}
        },
        ...
    }

    Categories can share a filter's name with different options (monuments'
    difficulty is easy/hard, events' easy/medium/hard): ``options`` is every
    one of them and ``by_category`` says which belong to which category, so
    the page offers only the selected category's. Options keep the order the
    provider gives them (eras run oldest first), not the alphabet's.
    """
    filters: dict = {}
    for key, provider in registry.get_all().items():
        for filter_name, filter_map in provider.filters.items():
            entry = filters.setdefault(
                filter_name, {"categories": [], "options": [], "by_category": {}}
            )
            entry["categories"].append(key)
            entry["by_category"][key] = list(filter_map.keys())
            for option in filter_map:
                if option not in entry["options"]:
                    entry["options"].append(option)
    return filters


# Look up every card in the background once the app starts, and again each
# day, so a player's next card waits on the disk cache (images.DATA_CACHE)
# rather than on Wikipedia. Off in tests; MEMI_WARM_UP=0 turns it off.
WARM_UP = os.environ.get("MEMI_WARM_UP", "1") != "0"
WARM_UP_DELAY = 10  # let the workers take their first requests
WARM_UP_EVERY = 86400
# A polite pace for Wikimedia's APIs: one request every 1.5 seconds at most
# from the warm-up (a card is up to six), well under where they start to
# answer 429. Players' own requests aren't slowed.
WARM_UP_PAUSE = 1.5


def _edition_id() -> str:
    """This edition on its server: its folder, the same in every worker."""
    return hashlib.sha256(os.getcwd().encode()).hexdigest()[:12]


def _start_warm_up(config, configs, base_lang) -> None:
    # One worker of an edition warms, the others skip: a lock per edition
    # (its folder), held for as long as that worker lives.
    folder = _edition_id()
    lock_path = os.path.join(tempfile.gettempdir(), f"memi-warm-{folder}.lock")
    try:
        lock = open(lock_path, "w")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return

    # And one edition at a time on a server: all of them warming at once
    # is enough for Wikimedia to refuse the server (429) for everything.
    server_lock_path = os.path.join(tempfile.gettempdir(), "memi-warm.lock")

    def run():
        time.sleep(WARM_UP_DELAY)
        while True:
            # The cover's cards first, not waiting for the other editions:
            # a few lookups, most of them cached.
            if not config.deck:
                images.pace_requests(WARM_UP_PAUSE)
                try:
                    deck.refresh(folder, frozenset(_excluded_items))
                except Exception:
                    logging.getLogger(__name__).warning(
                        "deck: building the cover's cards failed", exc_info=True
                    )
            try:
                with open(server_lock_path, "w") as server_lock:
                    fcntl.flock(server_lock, fcntl.LOCK_EX)  # wait our turn
                    warm_up(config, configs, base_lang)
            except OSError:
                pass
            time.sleep(WARM_UP_EVERY)

    thread = threading.Thread(target=run, name="memi-warm-up", daemon=True)
    thread._memi_lock = lock  # kept open, and so held, with the thread
    thread.start()


def warm_up(config, configs, base_lang, pause: float = WARM_UP_PAUSE) -> int:
    """Look up every card's picture and details, in each of the game's languages.

    What's already in the cache costs nothing; returns how many cards were
    looked at. ``pause``: seconds between two of its requests.
    """
    images.pace_requests(pause)
    done = 0
    for key, provider in sorted(registry.get_all().items()):
        for item in list(provider.items):
            if item in _excluded_items:
                continue
            # Asked to slow down: wait it out rather than ask again.
            wait = images.backoff_remaining()
            if wait:
                time.sleep(wait)
            for lang in configs:
                token = images.use_details_lang(lang if lang != base_lang else None)
                try:
                    if lang == base_lang:
                        provider.get_image(item)
                    if config.layout == "enriched":
                        provider.get_details(item)
                except Exception:
                    logging.getLogger(__name__).debug(
                        "warm-up: %s / %s failed", key, item, exc_info=True
                    )
                finally:
                    images.reset_details_lang(token)
            done += 1
    return done


def _load_excluded_items(app):
    """Load excluded items from file if it exists."""
    # Use current working directory for data files, not the engine package
    data_dir = os.getcwd()
    excluded_file = os.path.join(data_dir, "excluded_items.txt")
    if os.path.isfile(excluded_file):
        with open(excluded_file) as f:
            for line in f:
                line = line.strip()
                if line:
                    _excluded_items.add(line)

    # Set up report logging (don't crash if we can't write)
    report_log = os.path.join(data_dir, "reported_items.log")
    try:
        handler = logging.FileHandler(report_log)
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(message)s")
        )
        logging.getLogger("reports").addHandler(handler)
    except PermissionError:
        pass  # Reports won't be saved but app still works
    logging.getLogger("reports").setLevel(logging.INFO)
