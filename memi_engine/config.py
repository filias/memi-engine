"""Configuration for a memi instance."""

from __future__ import annotations

from dataclasses import dataclass, field, fields, replace

LAYOUTS = ("classic", "enriched")


@dataclass
class MemiConfig:
    """Configuration for a memi game instance.

    Attributes:
        title: Game title shown in the header.
        subtitle: Subtitle shown below the title.
        themes: List of available theme names.
        default_theme: Initial theme.
        sponsor_url: URL for the sponsor link (None to hide).
        sponsor_text: Text next to the heart icon.
        about_html: Custom HTML for the about page body.
        analytics_html: Analytics script HTML (e.g. GoatCounter).
        footers: Dict of footer_id -> HTML content for attribution footers.
        related_sites: List of sibling memi games to link from the about page.
            Each item is {"name": ..., "url": ...}.
        default_category: Category key to open into on the home page when no
            ?cat= / slug is given, so visitors land on a live card instead of an
            empty "pick a category" screen. None keeps the empty initial state.
        layout: Card layout. ``"classic"`` is the original single-column game.
            ``"enriched"`` adds a details panel beside the card (below it on
            phones) for providers that implement ``get_details`` — longer text,
            an area link and a map — and makes "know more" a prominent button,
            pinned to the bottom of the screen on phones.
        version: Version string shown in the footer (auto-detected from git).
    """

    title: str = "memi"
    subtitle: str = "practise your memory"
    themes: list[str] = field(
        default_factory=lambda: [
            "light", "yellow", "pink", "blue",
            "green", "brown", "grey", "dark",
        ]
    )
    default_theme: str = "light"
    sponsor_url: str | None = None
    sponsor_text: str = "sponsor"
    about_html: str | None = None
    analytics_html: str | None = None
    footers: dict[str, str] = field(default_factory=dict)
    related_sites: list[dict[str, str]] = field(default_factory=list)
    default_category: str | None = None
    layout: str = "classic"  # "classic" or "enriched"
    version: str = ""

    # UI labels (for i18n)
    label_theme: str = "theme"
    label_about: str = "about"
    label_report: str = "report"
    label_reported: str = "reported"
    label_clues_on: str = "clues: on"
    label_clues_off: str = "clues: off"
    label_show_letter: str = "show letter"
    # Hover hints on the panel's buttons, saying what each one does.
    label_clues_tip: str = "show the answer's letters, one at a time"
    label_report_tip: str = "something wrong with this card? let us know"
    label_pick_category: str = "pick a category"
    label_loading: str = "loading..."
    label_all_done: str = "all done! click to start over"
    label_click_to_reveal: str = "click the image to reveal the answer"
    label_click_for_new: str = "click again for a new one"
    label_back: str = "back to playing"
    label_related_sites: str = "more memi games"
    label_more: str = "know more"
    label_open_map: str = "open map"
    label_listen: str = "listen"
    label_all: str = "all"  # a filter with nothing picked: "eras: all"
    label_share: str = "share"  # shares the card on screen, to ask a friend
    label_link_copied: str = "link copied"  # where the browser can't share
    # Once a card is revealed, share opens a choice of two.
    label_ask_friend: str = "ask a friend"  # the card unrevealed: a challenge
    label_share_answer: str = "share the answer"  # the card revealed
    # No longer shown: computers copy the card's link (label_link_copied).
    # Kept so editions that set it still load.
    label_card_copied: str = "card copied"
    # The desktop side panel, before the answer is revealed.
    label_what_is_it: str = "what is it?"
    # The card count over the picture: {count} the filters leave of {total};
    # label_card_total when no filter narrows it.
    label_card_count: str = "{count} of {total} cards"
    label_card_total: str = "{total} cards"
    # How far along the game is, once a card is dealt: {seen} cards shown of
    # the {count} being played ({total}: every card of the category). Empty:
    # the count above instead.
    label_card_progress: str = "card {seen} of {count}"
    done_html: str = ""  # Custom HTML shown when all items are done

    # Favicon: background of the rounded square (default dark goldenrod)
    favicon_color: str = "#b8860b"

    # Wikipedia language edition for the default image / "know more" helpers.
    wikipedia_lang: str = "en"

    # The edition's cover cards, at /api/deck (memi.games shows them; see
    # memi_engine/deck.py). Empty: the engine picks them from the cards. Or
    # name them, each {"category": key, "item": item, "img": "/static/..."},
    # with "pos" (the picture's CSS object-position), "w": 1 (a hand always
    # holds one of these) and "f": 1 (in most hands) if wanted.
    deck: list[dict] = field(default_factory=list)

    # --- Search engines and link previews ---
    #
    # Every field here has a working default derived from the fields above, so
    # a game gets per-page titles, descriptions and canonicals without setting
    # any of them. See memi_engine/seo.py.

    # Canonical origin, e.g. "https://pt.memi.games". Leave None to take it
    # from the request (correct behind the usual Caddy reverse proxy, which
    # sends X-Forwarded-Proto and X-Forwarded-Host). Set it — or the
    # MEMI_SITE_URL env var — to pin canonical URLs to one host regardless of
    # what a request claims.
    site_url: str | None = None

    # <html lang>. The engine is English; the games mostly are not, and a page
    # that declares the wrong language is a page Google shows to the wrong
    # people. Set it per instance ("pt", "sk", "ca"). The enriched layout's
    # details panel is written in this language too, where Wikipedia has it.
    html_lang: str = "en"

    # Meta description for the home page. Empty falls back to the opening of
    # about_html, which is already written in the instance's language.
    description: str = ""

    # Absolute URL of the link-preview image (og:image). None omits the tag;
    # the card still renders from the title and description.
    og_image: str | None = None

    # Draw each page's link preview from the game's own pictures: a category's
    # is a grid of six of its cards, the home page's one card from each of six
    # categories (see memi_engine/og.py). og_image, when set, stays the home
    # page's picture and is the fallback for a category with none to draw.
    og_previews: bool = True

    # Title patterns. Placeholders: {title}, {subtitle} and, for a category
    # page, {category} — the category's label as the menu shows it.
    home_title: str = "{title} — {subtitle}"
    category_title: str = "{category} — {title}"

    # Description pattern for a category page. {description} is the site
    # description resolved above.
    category_description: str = "{category} — {description}"

    # Visible copy on a category landing page. Without it the page is a card
    # and some buttons — nothing a search engine can match a query against.
    #
    # The heading is the category's own label, so it needs no translation. This
    # is the line under it: a pattern like category_title, with {category},
    # {count}, {title} and {subtitle}. Empty renders no paragraph.
    category_intro: str = ""

    # What each category is, in a sentence or two, by category key:
    # {"geography:countries:flags": "The flags of all {count} countries…"}.
    # Where a category has one it replaces category_intro — on its landing
    # page and in the side panel — and becomes the page's meta description,
    # so each page says something no other page does. Same placeholders as
    # category_intro. Set it per language in ``languages``, like the others.
    category_descriptions: dict[str, str] = field(default_factory=dict)

    # A landing page per filter option — /flags/africa, /animals/dinosaurs —
    # for the searches that name one ("african flags quiz"). It opens the game
    # with that option on, lists only its cards, and is in the sitemap. An
    # option gets one when it holds at least filter_page_min cards and fewer
    # than the whole category.
    filter_pages: bool = True
    filter_page_min: int = 5

    # Its title and description. Placeholders: {category}, {option} (as the
    # filter bar shows it), {count} (the option's cards), {title}, {subtitle},
    # and in the description {site}, the site's description. Write them in
    # the game's language (and per language in ``languages``).
    filter_title: str = "{category}: {option} — {title}"
    filter_description: str = "{category}: {option} ({count}). {site}"

    # A shared card's page, /flags/c/3f9a2b1c: that card, not yet revealed,
    # for a friend to answer; then the category plays on. Its preview is the
    # card's own picture, its title the question, and the address a code, so
    # neither gives the answer away. Not for search engines (noindex).
    # Placeholders: {question} (the card's, as the panel asks it),
    # {category}, {title}, {subtitle}, and {description}: the category's
    # own, else the site's.
    card_title: str = "{question} — {category} · {title}"
    card_description: str = "{description}"

    # IndexNow key (8–128 letters, digits, dashes), or the MEMI_INDEXNOW_KEY
    # env var. With one, the game serves it at /<key>.txt and, once per
    # deploy, sends every sitemap URL to IndexNow (Bing and others) so they
    # recrawl within hours. Public by design: the file proves the site is
    # yours. See memi_engine/indexnow.py.
    indexnow_key: str | None = None

    # Summary of the collapsed list of the category's items. Closed by default:
    # the names are the answers the game asks players to recall, so they are in
    # the markup for a crawler to read without being shown to a player who
    # didn't ask. Set it in the game's language, like the other label_* fields.
    label_contents: str = "what's in this category"

    # How many item names that list holds at most. A long category costs bytes
    # on every page load, and a crawler has seen the point long before the
    # five-hundredth name.
    contents_max: int = 200

    # --- Other languages ---
    #
    # Menu and page-heading labels for category key segments, e.g.
    # {"cultura": "culture", "monumentos": "monuments"}. A segment with no
    # entry shows as itself, as before.
    category_labels: dict[str, str] = field(default_factory=dict)
    # How a shared card names a category, by its key, where the automatic
    # name (the category with the one it sits in, "countries › shapes") is
    # too long or says too little: {"culture:cinema:characters:marvel": "marvel"}.
    card_category_names: dict[str, str] = field(default_factory=dict)
    # Other languages the game can also be played in, by code: each is a dict
    # of the fields above to use in that language instead — the label_*
    # fields, subtitle, about_html, description, category_intro,
    # category_labels, done_html… For example:
    #
    #     languages={"en": {"subtitle": "practise your memory",
    #                       "label_about": "about", ...}}
    #
    # The game's own language (html_lang) stays at /; each other one is served
    # under /<code>/, and the header gets a switch between them. Card answers
    # and tags are translated by each provider's ``translations``.
    languages: dict[str, dict] = field(default_factory=dict)

    @property
    def lang(self) -> str:
        """The bare language code of html_lang: "pt-PT" -> "pt"."""
        return self.html_lang.split("-")[0].lower()

    def for_language(self, code: str) -> MemiConfig:
        """This config as it reads in ``code``: one of ``languages``, or itself."""
        if code == self.lang or code not in self.languages:
            return self
        overrides = dict(self.languages[code])
        known = {f.name for f in fields(self)}
        unknown = set(overrides) - known
        if unknown:
            raise ValueError(
                f"languages[{code!r}] sets unknown fields: {', '.join(sorted(unknown))}"
            )
        overrides.setdefault("html_lang", code)
        return replace(self, **overrides)

    def __post_init__(self) -> None:
        if self.layout not in LAYOUTS:
            raise ValueError(
                f"layout must be one of {', '.join(LAYOUTS)}, got {self.layout!r}"
            )
