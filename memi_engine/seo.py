"""Search-engine metadata for a memi instance.

The engine serves one game from many URLs — ``/``, a ``/<slug>`` landing page
per category, and ``/about``. Until each of those carries its own title,
description and canonical they are, to a crawler, the same page repeated: the
category is only ever a JavaScript variable, so nothing in the markup says
which one you are looking at.

Everything here is derived from what an instance already declares — its title,
subtitle, about copy and registered categories — so a game gets per-page
metadata without adding configuration. The patterns on ``MemiConfig`` are the
override for instances that want their own wording.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter

# Roughly where Google truncates the snippet. Not a hard rule on their side,
# but a description that survives intact reads better than an ellipsis.
DESCRIPTION_MAX = 160

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_ENTITIES = {
    "&mdash;": "—", "&ndash;": "–", "&nbsp;": " ",
    "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'",
}


def strip_html(html: str) -> str:
    """Plain text from a fragment of HTML, whitespace collapsed.

    ``about_html`` is hand-written per instance and is the one place a game
    already describes itself in its own language, which makes it the best
    fallback for a meta description.
    """
    text = _TAG_RE.sub(" ", html or "")
    for entity, char in _ENTITIES.items():
        text = text.replace(entity, char)
    return _WS_RE.sub(" ", text).strip()


def shorten(text: str, limit: int = DESCRIPTION_MAX) -> str:
    """Trim to ``limit`` characters, preferring a sentence then a word break."""
    text = text.strip()
    if len(text) <= limit:
        return text
    window = text[: limit + 1]
    for end in (". ", "! ", "? "):
        cut = window.rfind(end)
        if cut > limit // 2:
            return window[: cut + 1].strip()
    cut = window.rfind(" ")
    trimmed = (window[:cut] if cut > 0 else window[:limit]).rstrip(" ,;:-–—")
    # A cut that happens to land on a full stop is already a clean ending; an
    # ellipsis after it just reads as a typo.
    return trimmed if trimmed.endswith((".", "!", "?")) else trimmed + "…"


def category_label(key: str, labels: dict[str, str] | None = None) -> str:
    """Display label for a category key — its last segment, as the menu shows it.

    ``"cultura:monumentos"`` -> ``"monumentos"``; with ``labels`` (a game in a
    second language) the segment's translation, ``"monuments"``.
    """
    segment = key.rsplit(":", 1)[-1]
    return (labels or {}).get(segment, segment)


def card_category_label(
    key: str,
    labels: dict[str, str] | None = None,
    names: dict[str, str] | None = None,
) -> str:
    """The category as a shared card names it: with the one it sits in.

    ``"geography:countries:shapes"`` -> ``"countries › shapes"``, since
    "shapes" alone doesn't say of what. A category named like the one it sits
    in says it once (``"culture:sports:sports"`` -> ``"sports"``), and a top
    category is only itself. ``names`` (the edition's card_category_names)
    overrides it for any key it lists.
    """
    if names and key in names:
        return names[key]
    segments = [(labels or {}).get(s, s) for s in key.split(":")]
    if len(segments) > 1 and segments[-2] != segments[-1]:
        return f"{segments[-2]} › {segments[-1]}"
    return segments[-1]


# Letters NFKD doesn't decompose into an ASCII base + accent.
_ASCII_FOLD = str.maketrans(
    {"ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "ß": "ss", "đ": "d"}
)
_APOSTROPHES = re.compile(r"['’ʼ`]")
_NON_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(text: str) -> str:
    """URL-safe form of a category name: ``"marta’s tips"`` -> ``"martas-tips"``.

    Lowercase ASCII letters and digits joined by dashes; accents are dropped
    (``"monumentos históricos"`` -> ``"monumentos-historicos"``) and apostrophes
    vanish rather than splitting the word. Empty when nothing ASCII is left
    (a name in a non-Latin script), and the caller then keeps the raw name.
    """
    folded = unicodedata.normalize("NFKD", text.translate(_ASCII_FOLD))
    ascii_text = folded.encode("ascii", "ignore").decode().lower()
    return _NON_SLUG.sub("-", _APOSTROPHES.sub("", ascii_text)).strip("-")


def _preferred_slugs(keys) -> dict[str, str]:
    """The one slug each key is shared and indexed under.

    The slugified last segment when no other key's last segment slugifies the
    same (``culture:food`` -> ``food``), else the slugified full key
    (``nature-all``). A name with nothing ASCII in it keeps its raw form.
    """
    def slug_or_raw(text):
        return slugify(text) or text

    short = {k: slug_or_raw(category_label(k)) for k in keys}
    counts = Counter(short.values())
    return {
        k: short[k] if counts[short[k]] == 1 else slug_or_raw(k.replace(":", "-"))
        for k in keys
    }


def category_slugs(keys) -> dict[str, str]:
    """Map every URL slug to its category key.

    Each key answers at its preferred slug (see :func:`canonical_slugs`) and,
    so that links already shared keep working, at the raw forms earlier
    versions used: the last segment when unique (``marta’s tips``) and the full
    dashed key (``culture-food``). The raw forms canonicalise to the preferred
    one, so the duplicates are never indexed.
    """
    keys = list(keys)
    preferred = _preferred_slugs(keys)
    last = {k: category_label(k) for k in keys}
    counts = Counter(last.values())
    slugs: dict[str, str] = {}
    for k in keys:
        slugs[preferred[k]] = k
    for k in keys:
        if counts[last[k]] == 1:
            slugs.setdefault(last[k], k)
        slugs.setdefault(k.replace(":", "-"), k)
        slugs.setdefault(slugify(k.replace(":", "-")) or k, k)
    return slugs


def canonical_slugs(keys) -> dict[str, str]:
    """Map each category key to the one slug that represents it.

    The inverse of :func:`category_slugs`: a category answers at several
    slugs (``/food`` and ``/culture-food``; ``/martas-tips`` and the raw
    ``/marta’s tips``). All keep working — links to them are already out
    there — but only this one goes in the sitemap and the address bar, and the
    others canonicalise to it, so they are never indexed as separate pages.
    """
    return _preferred_slugs(list(keys))


def site_description(config) -> str:
    """The instance's own description, in the instance's own language.

    ``MemiConfig.description`` when set, else the opening of ``about_html``,
    which every game writes in its own language. The title/subtitle pair is the
    last resort: short, but never empty and never the wrong language.
    """
    if config.description:
        return config.description
    about = shorten(strip_html(config.about_html or ""))
    return about or f"{config.title} — {config.subtitle}"


def _format(pattern: str, **values: str) -> str:
    """Apply a config pattern, tolerating a placeholder the instance dropped."""
    try:
        return pattern.format(**values).strip()
    except (KeyError, IndexError):
        return values.get("title", "")


def home_meta(config) -> dict[str, str]:
    return {
        "title": _format(
            config.home_title, title=config.title, subtitle=config.subtitle
        ),
        "description": site_description(config),
    }


def about_meta(config) -> dict[str, str]:
    return {
        "title": f"{config.label_about} — {config.title}",
        "description": site_description(config),
    }


def category_description(config, key: str, count: int) -> str:
    """The category's own description (``category_descriptions``), or ``""``."""
    pattern = config.category_descriptions.get(key)
    if not pattern:
        return ""
    return _format(
        pattern,
        category=category_label(key, config.category_labels),
        title=config.title,
        subtitle=config.subtitle,
        count=str(count),
    )


def category_intro(config, key: str, count: int) -> str:
    """The visible line under a category page's heading, or ``""``.

    The category's own description where it has one, else the game's
    ``category_intro`` pattern.
    """
    described = category_description(config, key, count)
    if described or not config.category_intro:
        return described
    return _format(
        config.category_intro,
        category=category_label(key, config.category_labels),
        title=config.title,
        subtitle=config.subtitle,
        count=str(count),
    )


def category_meta(config, key: str, count: int = 0) -> dict[str, str]:
    """Title and description for one category's landing page.

    ``count`` is how many items the category holds; it is not in either default
    pattern, but an instance can use ``{count}`` to say so ("monumentos — 34
    monumentos portugueses to name"). A category with its own description
    (``category_descriptions``) uses that instead of the pattern.
    """
    values = {
        "category": category_label(key, config.category_labels),
        "title": config.title,
        "subtitle": config.subtitle,
        "count": str(count),
    }
    # A category's own description says what this page is; the pattern
    # mostly repeats the site's, which every category page then shares.
    described = category_description(config, key, count)
    return {
        "title": _format(config.category_title, **values),
        "description": shorten(
            described
            or _format(
                config.category_description,
                description=site_description(config),
                **values,
            )
        ),
    }



def filter_pages(providers: dict, min_items: int = 5) -> dict[str, dict[str, dict]]:
    """The filter options that get a landing page, by category key.

    ``{key: {option_slug: {"filter": name, "option": option, "items": [...]}}}``,
    items in the category's own order. An option needs ``min_items`` cards and
    must leave some out: one holding the whole category is the category page
    again. Its slug is the option's (``"20th century"`` -> ``20th-century``),
    with the filter's name in front when two of a category's filters would
    share it.
    """
    pages: dict[str, dict[str, dict]] = {}
    for key, provider in providers.items():
        everything = list(provider.items)
        found: dict[str, dict] = {}
        for name, options in (provider.filters or {}).items():
            for option, members in options.items():
                wanted = set(members)
                items = [i for i in everything if i in wanted]
                if len(items) < min_items or len(items) >= len(set(everything)):
                    continue
                slug = slugify(option) or option
                if slug in found:
                    slug = f"{slugify(name) or name}-{slug}"
                if slug in found:
                    continue
                found[slug] = {"filter": name, "option": option, "items": items}
        if found:
            pages[key] = found
    return pages


def filter_meta(config, key: str, option: str, count: int) -> dict:
    """Title, description and visible intro for one filter option's page.

    Not the category's own description: that one speaks of the whole category
    ("the flags of all 197 countries"), and this page is a part of it.
    """
    values = {
        "category": category_label(key, config.category_labels),
        "option": option,
        "title": config.title,
        "subtitle": config.subtitle,
        "count": str(count),
        "site": site_description(config),
    }
    text = _format(config.filter_description, **values)
    return {
        "title": _format(config.filter_title, **values),
        "description": shorten(text),
        "intro": text,
    }


def card_code(key: str, item: str) -> str:
    """The code a shared card goes by: short, stable, and not its answer."""
    return hashlib.sha1(f"{key}\n{item}".encode()).hexdigest()[:8]


def card_meta(config, key: str, question: str, total: int) -> dict:
    """Title and description of a shared card's page."""
    values = {
        # "What is it?" as a title, though the panel says "what is it?".
        "question": question[:1].upper() + question[1:],
        "category": category_label(key, config.category_labels),
        "title": config.title,
        "subtitle": config.subtitle,
        "description": category_description(config, key, total)
        or site_description(config),
    }
    return {
        "title": _format(config.card_title, **values),
        "description": shorten(_format(config.card_description, **values)),
    }


# A sentence ends at . ! or ? after a word of at least two lower-case letters
# (or a digit or bracket), before a capital: "c. 1080" and "D. Afonso" don't.
_SENTENCE_END = re.compile(r"(?<=[a-zà-ÿ]{2}[.!?]|.[0-9)][.!?])\s+(?=[A-ZÀ-ÖØ-Þ])")


def first_sentence(text: str, limit: int = 200) -> str:
    """The opening sentence of a summary, for a revealed card's share."""
    text = " ".join((text or "").split())
    if not text:
        return ""
    for match in _SENTENCE_END.finditer(text):
        if match.start() >= 30:
            return shorten(text[: match.start()], limit)
    return shorten(text, limit)


def answer_meta(config, key: str, name: str, tag: str, sentence: str) -> dict:
    """Title and description of a card shared revealed: what it is, said.

    "Fernando Pessoa — pessoas · memi lisboa", and the summary's first
    sentence (else its tag) as the description: what a chat app shows under
    the preview.
    """
    category = category_label(key, config.category_labels)
    return {
        "title": f"{name} — {category} · {config.title}",
        "description": shorten(sentence or tag or name),
    }


# --- Structured data (JSON-LD) ---
#
# What the page is, in the vocabulary search engines read: the home page is a
# WebSite, a category page a Quiz inside it, with a breadcrumb back home.


def home_jsonld(config, url: str) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": config.title,
        "url": url,
        "description": site_description(config),
        "inLanguage": config.html_lang,
    }


def category_jsonld(
    config,
    key: str,
    meta: dict,
    url: str,
    home_url: str,
    image: str | None,
    parent: tuple[str, str] | None = None,
) -> dict:
    """A category page as a Quiz, with its breadcrumb.

    ``parent`` is ``(label, url)`` of the category a filter page belongs to:
    the breadcrumb then runs game › category › option.
    """
    label = category_label(key, config.category_labels)
    quiz = {
        "@type": "Quiz",
        "name": meta["title"],
        "description": meta["description"],
        "about": label,
        "url": url,
        "inLanguage": config.html_lang,
        "isAccessibleForFree": True,
        "educationalUse": "practice",
        "learningResourceType": "quiz",
        "isPartOf": {"@type": "WebSite", "name": config.title, "url": home_url},
    }
    if image:
        quiz["image"] = image
    trail = [(config.title, home_url)]
    if parent:
        trail.append(parent)
    trail.append((meta.get("crumb", label), url))
    breadcrumb = {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": n, "name": name, "item": item}
            for n, (name, item) in enumerate(trail, 1)
        ],
    }
    return {"@context": "https://schema.org", "@graph": [quiz, breadcrumb]}
