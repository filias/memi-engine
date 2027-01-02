# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.20.5] - 2027-01-02

### Changed
- The about page's opening is as wide as the two columns under it.

## [0.20.4] - 2027-01-02

### Changed
- A deck outside a game card (the covers on memi.games) draws its map once,
  above and behind the hand, down to the cards' middle: before, the cards
  covered its middle and its top and bottom showed like two maps.
- A deck never deals the same picture twice (a portrait that is a card in two
  categories).
- The about page's opening runs across both columns as a lead, a heading at
  the top of a column lines up with the other's, lists stay in one column,
  and the other games are headed like a section (no trailing colon).

## [0.20.3] - 2027-01-02

### Changed
- The about page uses the width of a wide screen: its text flows into columns
  (a screen or so tall rather than a narrow strip to scroll), with the other
  games and the way back across the whole width underneath.
- The other memi games (`related_sites`) show as small cards: a picture from
  each game's own `/api/deck`, its name underneath. A site without a deck
  borrows a card from the others; when no deck answers, they stay buttons.

## [0.20.2] - 2027-01-02

### Fixed
- A card's details panel could come up empty ("Sinking of the Titanic"): once
  its summary was two weeks old, the next player to draw it had it fetched
  again, and a slow or failed Wikipedia answer just then left the panel blank.
  A refresh that fails now keeps the summary (and picture, and translated
  title) the card had, and tries again later.

## [0.20.1] - 2027-01-02

### Changed
- The deck's map is drawn once, whole. In a game card (world's home) it sat
  split, its top half above the hand and its bottom half below, which on a
  tall window read as two maps; now the hand is dealt on its lower half and
  the two sit together in the middle of the card.

## [0.20.0] - 2027-01-02

### Added
- `/api/deck`: an edition's cover cards, a hand memi.games shows on the
  edition's card. The engine picks them once a day, in the warm-up's thread,
  from the edition's own cards (`memi_engine/deck.py`): photographs from
  Wikimedia Commons at least 960 pixels wide, a few a category, public
  domain and CC0 first, others with their credit when those are too few. Or
  an edition names its own cards: `MemiConfig.deck`. It answers any site
  (CORS).
- `static/js/deck.js` draws a hand: five cards dealt on the edition's map,
  shuffled every few seconds, a card opening its category with that card
  first. World's home card shows it, and memi.games loads it from there.

## [0.19.0] - 2027-01-01

### Changed
- Card pictures are asked for 960 pixels wide, not 1280: about half the
  bytes, and the next card shows sooner, the picture's download being most
  of the wait. Lookups cached at 1280 are served at 960 too, through the new
  `images.card_picture`.

## [0.18.2] - 2026-12-30

### Fixed
- `images.get_wikipedia_image` follows redirects. A card whose English
  article had been renamed ("Guimarães Castle" is now "Castle of
  Guimarães") lost its picture without a word and was never drawn: 63 cards
  across memi portugal, united states and romania.

## [0.18.1] - 2026-12-30

### Fixed
- A card with no tag (Slovakia's regions) couldn't draw its answer's link
  preview: `/og/a/...` answered 500.

## [0.18.0] - 2026-12-30

### Added
- Sharing the answer. Once a card is revealed, the share button opens a
  choice: *ask a friend* (the card unrevealed, as before) or *share the
  answer*. The answer's link, `/<slug>/a/<code>`, opens the card revealed;
  its title is the answer, its description the first sentence of the card's
  summary, and its preview `/og/a/<slug>/<code>.jpg` the card with its
  answer and tag. On phones the share sheet gets the card drawn with its
  answer. New labels: `label_ask_friend`, `label_share_answer`.
- `seo.first_sentence`, `seo.answer_meta`, `og.compose_answer`,
  `og.answer_preview`.

## [0.17.0] - 2026-12-29

### Added
- `images.find_wikipedia_image(query, lang=None)`: the lead image of the
  article a name lands on, following redirects and falling back to a search,
  in any Wikipedia edition. Cached like the rest, so editions that looked
  pictures up with `requests` of their own can use it instead.
- `MEMI_CONTACT`: an email for the User-Agent, set on the server rather than
  in the code.

### Changed
- The User-Agent is `memi-engine/<version> (https://world.memi.games)`, plus
  `MEMI_CONTACT` when set. It named an address no one reads.

## [0.16.3] - 2026-12-29

### Fixed
- Cards could come without their details (the Wikipedia summary) for a while:
  the warm-up paced itself per card, but a card is up to six requests, enough
  for Wikimedia to answer 429 now and then, which stops all its lookups for a
  minute or more. The warm-up's requests are now at least 1.5 seconds apart;
  players' own requests are never slowed.

### Added
- A 429 from Wikimedia is logged as a warning, so the server's log shows it.

## [0.16.2] - 2026-12-29

### Fixed
- The first letter of the details text was clipped a little at its top
  left in the wide layout: the panel's scroll box had no room inside its
  edge. It has a little now, without moving the text.

## [0.16.1] - 2026-12-29

### Fixed
- 0.16.0's warm-up ran in every edition on a server at once, and Wikimedia
  answered with 429 (too many requests) for everything, so cards failed
  across the games. Now:
  - One edition warms at a time on a server, at one card a second at most.
  - On a 429 every lookup to Wikipedia, Wikidata and Commons stops for its
    `Retry-After` (at least a minute), failing at once instead of asking
    again; the warm-up waits it out.
  - A failed or empty lookup is remembered for 5 minutes, not an hour, so a
    blip doesn't hide a card for long.

## [0.16.0] - 2026-12-29

### Changed
- A new card no longer waits seconds on Wikipedia, Wikidata and Commons. What
  they answer (pictures, article openings, coordinates, other-language titles)
  is kept for two weeks in a disk cache, `MEMI_DATA_CACHE` (a SQLite file in
  the system's temporary folder; `""` turns it off). The cache is shared by
  a server's workers and editions and survives deploys. Failed lookups are
  not kept.
- After the app starts, and again every day, one worker per edition looks up
  every card in the background, in each of the game's languages, so the
  cache is ready before players ask. `MEMI_WARM_UP=0` turns it off.
- Versioned static files (`?v=<release>`) are sent with a one-year
  `immutable` Cache-Control, so returning players don't download them again.

## [0.15.9] - 2026-12-29

### Added
- A category can show a small picture under its description in the side
  panel, such as a map of a metro network, that opens a larger one: the
  provider's `intro_picture`, `{"src", "href", "alt"}`. Its alt text is
  translated like answers. It follows the game when the player switches
  category.

## [0.15.8] - 2026-12-29

### Changed
- The clues and report buttons sit at the bottom of the panel, above the
  image credits.
- On wide screens the share button is a round icon on the question's line, at
  its right, and then beside the answer. It opens to say "link copied". On
  phones, where the panel shows no question, it keeps its word, under the hint.

### Added
- Hover hints on the share, clues and report buttons, saying what each does.
  New settings `label_clues_tip` and `label_report_tip` hold the words.

## [0.15.7] - 2026-12-29

### Fixed
- A shared card's link preview no longer fails in WhatsApp and Signal, which
  give up on a preview that takes more than a few seconds. The share button
  asks the server to draw the preview while the link is on its way to the
  chat; drawn previews are kept on disk (`MEMI_OG_CACHE`, a day), where every
  worker finds them and a restart doesn't lose them; and a Wikimedia picture
  is fetched at 960 pixels, plenty for the preview, not 1280.

## [0.15.6] - 2026-12-29

### Changed
- A shared card names its category with the one it sits in,
  "countries › shapes" rather than "shapes", on the phone's card and the
  link's preview alike; a long name shrinks to fit beside the card.

### Added
- `card_category_names`: how a shared card names a category, by its key, for
  where the automatic name is too long or says too little.

## [0.15.5] - 2026-12-29

### Changed
- On a computer the share button copies the card's link again, and no longer
  its picture: Signal and WhatsApp keep only the picture of a paste and drop
  its link. Pasted, the link becomes the memi card the server draws for it,
  which the friend taps to play. `label_card_copied` is no longer shown.

## [0.15.4] - 2026-12-29

### Changed
- On a computer the share button always copies the memi card, its picture
  with the card's link as text, and no longer opens the share sheet that
  Chrome and Safari have on a Mac: that sheet's Copy kept only the picture
  file, which chat apps pasted twice, and dropped the link. Phones and
  tablets keep the share sheet.

### Added
- `label_card_progress` ("card {seen} of {count}"): once a card is dealt, the
  count over the picture says how far along the game is, of the cards being
  played under the filters. Set it empty to keep the plain count (an edition
  that rewrites the count itself, as memi family does, should).

## [0.15.3] - 2026-12-29

### Changed
- The shared card's picture goes with its link again, written without its
  `https://` (`world.memi.games/flags/c/…`), on a computer's clipboard and in
  a phone's share alike. Chat apps still make it a link to tap, to play the
  card, but draw previews only of `https://` links, so the card shows once.

## [0.15.2] - 2026-12-29

### Changed
- On a computer, share copies the memi card's picture alone: with its link
  beside it, a chat app such as Signal added its own preview of the link,
  and one paste showed the card twice.

## [0.15.1] - 2026-12-29

### Changed
- On a computer with no share sheet, the share button copies the memi card
  itself, its picture with the card's link as text, so pasting into a chat
  sends the card instead of leaving it to the chat app to preview the link.
  The button then says `label_card_copied` ("card copied"); where the
  clipboard can't take a picture it copies the link, as before.

## [0.15.0] - 2026-12-28

### Changed
- A shared card is a memi card: the card to guess dealt face up on a light
  table, a memi card back beside it, its question on a round seal, the
  category on the card and the game's name in the corner. Black, white and
  greys, so the picture is the only colour. The phone's share sends it square
  (1080, drawn in the browser, which can read pictures the server can't);
  the link's preview is the same card, wide (1200×630, drawn by the server),
  with a question mark in the card where its picture can't be fetched.
- Its text is Bricolage Grotesque, bold and a little condensed, shipped in
  `static/fonts` (SIL Open Font License, `OFL-bricolage.txt`).
- A card page in a second language asks in that language on its preview
  (`/og/c/<slug>/<code>.jpg?l=<lang>`).

## [0.14.11] - 2026-12-28

### Changed
- Sharing a card on a phone (or any device whose share sheet takes files)
  sends the card's picture itself, with the question and the link as its
  text, so the chat shows the picture to guess. This covers pictures the
  server can't fetch to draw the link's preview (Fandom's characters turn
  servers away), which previewed as a question mark. The picture is read in
  the player's browser when the card is dealt, on white, at most 1200 pixels;
  a host that doesn't allow it being read back leaves the link alone.

## [0.14.10] - 2026-12-28

### Fixed
- Sharing while several categories are played sends the card, not the page:
  `/api/random` names each card's category (`share_category`) and the share
  link is built on it. The share button shows for any dealt card.
- A shared card whose picture can't be drawn (an SVG, or a host that refuses
  servers, like Fandom's) previews as a question mark on the white card, not
  as its category's grid (which could show the answer) or the site's picture.
  It's drawn again after a while, in case the network was why.
- A shared card's title starts with a capital: "Who is it? — actors · memi".

## [0.14.9] - 2026-12-28

### Added
- Share a card: the share button sends the card on screen, to ask a friend.
  Its link, `/<slug>/c/<code>`, opens that card first (not yet revealed,
  whatever the filters), then the category plays on. The code is a short hash,
  not the answer; the link previews as the card's own picture, fitted whole on
  a white card in the game's colour (outlined for `image_outline` categories),
  with the question as its title (`card_title`, `card_description`). Pages are
  `noindex` and stay out of the sitemap. A picture that can't be drawn (SVG,
  or a host that refuses servers) previews as its category; a card since taken
  out of the game opens its category. Every `/api/random` card carries its
  `share` code; `card=<code>` deals that card first.
- IndexNow: with `indexnow_key` (or `MEMI_INDEXNOW_KEY`), the game serves the
  key at `/<key>.txt` and, once per deploy and host, posts every sitemap URL
  to IndexNow, so Bing and the others recrawl within hours. Local hosts are
  skipped; a refused post is retried by the next process.

## [0.14.8] - 2026-12-28

### Added
- A landing page per filter option: `/flags/africa`, `/animals/dinosaurs`,
  `/events/20th-century`, for the searches that name one. It opens the game
  with that option on, lists only its cards, links to the category and the
  category's other options (and the category page to them), has its own
  title, description, canonical and three-step breadcrumb, and is in the
  sitemap. An option gets one when it holds at least `filter_page_min` (5)
  cards and fewer than the whole category. `filter_title` and
  `filter_description` set the wording; `filter_pages=False` turns it off.
- The address bar follows the filter bar: with one option of one filter on,
  it shows that option's page, so a shared link opens the same selection.

## [0.14.7] - 2026-12-28

### Added
- `MemiConfig.category_descriptions`: a sentence or two on each category, by
  key, with the same placeholders as `category_intro`. A category that has one
  shows it in place of the intro on its landing page and in the side panel,
  and uses it as the page's meta description (and the Quiz's in JSON-LD), so
  no two category pages share a snippet. Set per language in `languages`.

## [0.14.6] - 2026-12-28

### Changed
- The details panel describes a minor character (or anything else) whose
  Wikipedia title redirects into a list page with their own entry there —
  "Lobot is Lando Calrissian's cyborg aide…", "Cornelius Fudge – Minister for
  Magic…" — rather than the list's opening ("This is a list of…"). When the
  page has no entry that clearly names them, the panel keeps the page's
  opening as before.

## [0.14.5] - 2026-12-27

### Changed
- A language's bare address (`/en`) redirects permanently (301) to its home
  (`/en/`), so search engines index only `/en/` and drop `/en`.

## [0.14.4] - 2026-12-23

### Changed
- The game's name in the top bar links to the home page.

## [0.14.3] - 2026-12-23

### Added
- `image_outline` on a category draws a thin line along its pictures' own
  edges, so a flag's white keeps apart from a white card (dark line on the
  light themes, light line on grey and dark).

## [0.14.2] - 2026-12-22

### Changed
- A card's clue (the country a currency or capital belongs to) stays bright
  once the answer is out, above the card's dimming, and is larger on desktop.

## [0.14.1] - 2026-12-22

### Changed
- A card's reveal picture (`reveal_image`, a currency's notes) shows in the
  panel once the answer is out, at the panel's full width: under the answer
  on desktop, under the card on phones. It was a 100px thumbnail in the
  card's corner.

## [0.14.0] - 2026-12-22

### Removed
- The submenu's dashed "all" chip, which played every category of a group
  together. A group is played one category at a time, the same everywhere.
  `label_all` stays: it is what a filter with nothing picked shows ("eras:
  all").

## [0.13.3] - 2026-12-21

### Fixed
- Going back in the category menu, or opening another group, no longer leaves
  the game stuck: the card on screen keeps playing its category until another
  one is picked, so clicking it always brings the next card.
- A card loaded or preloaded for one category or filter can no longer show up
  after switching to another, and two loads at once can't leave the picture
  on "loading".

## [0.13.2] - 2026-12-20

### Added
- `CategoryProvider.question`: what the panel asks before the reveal, for a
  category that doesn't ask "what is it?" (a poster category asking for the
  year). `/api/random` returns it as `question`.

## [0.13.1] - 2026-12-20

### Fixed
- On desktop, the answer and its tag (a year, a date) show on the picture
  again when revealed, as they did before 0.13.0. The panel keeps them too.

## [0.13.0] - 2026-12-20

### Changed
- A new desktop layout. From 900px wide the game fits the window without
  scrolling. There is a top bar (name, menu, links, themes), then a bar with
  the filters and the card count, then the picture beside a fixed side panel.
  The picture takes all the room the panel leaves. The panel's top names the
  category; its bottom holds the question, then the answer, details and
  buttons. Its size never changes, so nothing moves when the answer shows.
  Phones keep the single column.
- Filters are dropdowns that show what they are set to ("region: asia,
  africa").
- Pictures are requested 1280px wide (from 400–800px), so the larger picture
  stays sharp.

### Added
- The card count: "23 of 100 cards" (`label_card_count`), or "100 cards"
  when no filter narrows it (`label_card_total`). `/api/random` returns
  `count` and `total`.
- `label_what_is_it`, the panel's question before the reveal.
- Space reveals the answer, then moves to the next card.

### Fixed
- When two categories share a filter's name with different options, each now
  offers its own. Before, only the first category's options were offered
  (historical events had no "medium" difficulty). Options also keep the
  provider's order, not the alphabet's, so eras run oldest first.

## [0.12.2] - 2026-12-19

### Changed
- A category page's note (its heading, intro line and "what's in this
  category" list) is hidden from view as well. It stays in the page for
  search engines and screen readers.

## [0.12.1] - 2026-12-19

### Changed
- The links to every category at the foot of each page are hidden from view.
  They stay in the page for search engines (and screen readers), since the
  menu's buttons are the only other way to reach a category page.

## [0.12.0] - 2026-12-17

### Added
- **Link previews drawn from the game's own pictures.** A category page's
  `og:image` is `/og/<slug>.jpg`, a 1200×630 grid of six of its cards with the
  game's badge; the home page's is `/og.jpg`, a card from each of six
  categories, unless `og_image` is set. The choice is stable per category;
  `CategoryProvider.preview_items` picks it instead. Drawn on first request
  and kept in memory. `MemiConfig.og_previews=False` turns it off.
- **A share button** while one category is being played: the phone's share
  sheet, or copy the link (`label_share`, `label_link_copied`).
- **Structured data**: `WebSite` on the home page; `Quiz` and a
  `BreadcrumbList` on each category page.
- **Add to home screen**: `/manifest.webmanifest`, PNG icons at
  `/icon-{180,192,512}.png` and an `apple-touch-icon`.

### Changed
- On a category page the category's label is the page's `<h1>`; the game's
  name above it keeps its look as `<p class="site-title">`.
- Pillow is now a dependency.

## [0.11.1] - 2026-10-20

### Fixed
- **An item whose name has a comma never counted as seen** ("Pantheon, Rome",
  "nota, vă rog"): the page sent the seen items joined by commas, so such a
  card could come back again and a category holding one never reached "all
  done". The page now sends one `seen=` per item; the old comma-joined form
  is still understood, for pages opened before the update.

## [0.11.0] - 2026-10-20

### Added
- **A game can be played in more than one language.** `MemiConfig.languages`
  lists the others (`{"en": {...fields that read differently...}}`). The
  game's own language stays at `/`, each other one is served under `/<code>/`
  (home, about and every category page), and the header shows a `pt | en`
  switch linking each page to its counterpart. A visitor's choice is
  remembered in a cookie, so the game's own pages send them on to theirs.
  Pages carry `hreflang` alternates and the sitemap lists every language.
- **`CategoryProvider.translations`** — `{lang: {text: translation}}` for a
  card's answer and tag in another language. `/api/random?lang=<code>` applies
  it, and writes the details panel from that language's Wikipedia.
- **`MemiConfig.category_labels`** — what the menu and category pages show for
  a key segment, so category keys can stay as they are while the menu reads
  in the visitor's language.

### Changed
- The about page's theme label uses `label_theme` instead of a fixed "theme".

## [0.10.0] - 2026-10-15

### Added
- **Audio before the reveal.** `get_audio` can return `"before_reveal": True`
  when hearing it is part of the question (listen, then name it); the speaker
  button then shows as soon as the card loads instead of after the reveal.

### Fixed
- Details panel intros kept English pronunciation respellings ("Nashville
  ( NASH-vil) is …", "John Huston ( HEW-stən; August 5, 1906 – …)") and
  separators orphaned by what Wikipedia's extract drops ("Gamelan (;Javanese:
  …"). Both are removed now.

## [0.9.0] - 2026-10-15

### Added
- **A category landing page now says what it is, in the markup.** `/<slug>`
  renders a heading with the category's label, an optional line of copy
  (`MemiConfig.category_intro`, a pattern like the title ones, with `{count}`),
  and the category's item names in a `<details>` closed by default. The game
  above it is JavaScript state, so this is the only part of the page a crawler
  can read — and the item names are what people actually search for. Closed,
  because those names are the answers the game asks players to recall: in the
  markup for a crawler, not on screen for a player who didn't ask.
  `label_contents` is the summary line (localize it like any other label) and
  `contents_max` caps how many names a long category lists (default 200).
- **Real links to every category page**, as a quiet `<nav>` on each page. The
  menu is buttons wired to JavaScript, so nothing on the site linked to a
  landing page before this — they existed, and only the sitemap said so.

## [0.8.0] - 2026-10-15

### Added
- **A submenu can open on a category.** Set `submenu_default = True` on a
  provider and opening its submenu starts that category playing, listed first,
  instead of waiting for a choice. A shared link to another category of the
  same submenu still opens that one.

## [0.7.0] - 2026-10-15

### Added
- **The details panel fills itself from Wikipedia.** `get_details` used to
  return `None` unless a provider wrote its own; the default now reads the
  card's Wikipedia article — the one its "know more" link points at — and
  shows its opening paragraph, cleaned of pronunciations, transcriptions,
  other-language names and honours. So a game turns on `layout="enriched"` and
  every Wikipedia-backed card gets a panel with no provider code. It is only
  called in the enriched layout; classic games are unaffected.
- **Maps per category.** `CategoryProvider.map_zoom` (default `None`, no map)
  pins the panel's map on the article's Wikidata coordinates; `map_bounds`
  drops coordinates outside an area, since some belong to something other than
  the card (a river's point is its mouth).
- **The panel speaks the game's language.** It shows the article from the
  `html_lang` edition of Wikipedia when there is one, so a Portuguese game
  whose cards link to English Wikipedia still gets Portuguese text; otherwise
  it keeps the linked edition.
- `CategoryProvider.get_wikipedia_title(item)` names the article for cards
  whose link isn't a Wikipedia article (a local logo, a map file). New
  helpers in `memi_engine.images`: `get_wikipedia_article`,
  `wikipedia_intro`, `wikipedia_langlink`, `wikipedia_title_from_url`.
  Failed lookups are not cached, so a network blip doesn't hide a card's
  panel until restart.

## [0.6.0] - 2026-10-14

### Changed
- **Submenu categories are one at a time.** Tapping a category inside a group
  used to add it to the ones already playing, which most people read as
  switching; now it switches, like the top-level buttons, and tapping the one
  already playing does nothing. Groups that were one-at-a-time already (countries,
  movies, …) behave as before, minus deselect-on-second-tap.

### Added
- **An "all" chip** at the end of each submenu plays every category of that
  level together (dashed until chosen). It isn't added to one-at-a-time groups,
  to a level with a single category, or where the game already registers its own
  `…:all` category. Label: `label_all`.

## [0.5.1] - 2026-10-14

### Fixed
- Links in the about copy were the browser's default dark blue, invisible on
  the dark theme. They now take the theme's accent colour, underlined; the
  related-sites pills and the back link keep their own styles.
- The about page's theme dots pasted theme names raw into their `onclick`
  handlers; they are JSON-encoded now, as on the game page since 0.4.0.

## [0.5.0] - 2026-10-14

### Added
- **Audio: a speaker button on reveal.** A provider's new
  `get_audio(item)` returns `{"text", "lang", "src"}`; the card then shows a
  round speaker button once revealed (any layout). It plays the recording at
  `src` and falls back to the browser's speech synthesis of `text` in `lang`
  when there is no recording, or when it fails to play (Chromium can't decode
  the AAC in phone voice memos, for one). The browser voice is picked by
  language, so a phone set to English still reads Polish with a Polish voice.
  Tapping the button doesn't advance the card; loading the next card stops any
  playback. `AggregateProvider` delegates it; the label is `label_listen`.

## [0.4.2] - 2026-10-14

### Changed
- **Category URLs are plain ASCII slugs.** `/<slug>` used the raw category name,
  so a name with a space, apostrophe, `&` or accent (`marta’s tips`, `road
  signs`, `mestá`) gave a link that chat apps cut at the space or turned into
  `%C3%A1`. Slugs are now lowercase ASCII words joined by dashes (`/martas-tips`,
  `/road-signs`, `/mesta`) — `seo.slugify`. The old raw URLs keep working and
  canonicalise to the new ones, so links already shared don't break. Names with
  nothing ASCII in them (a non-Latin script) keep their raw slug.

### Added
- **The address bar follows the game.** Picking a category replaces the URL with
  its shareable `/<slug>` (and with `/` when none, or several, are selected), so
  the link to share is right there to copy. `replaceState`, not `pushState`:
  switching categories doesn't fill the back button. The page gets the slugs as
  `CATEGORY_SLUGS`.

## [0.4.1] - 2026-10-14

### Changed
- The enriched layout's details panel is headed by the card's name, with the
  area underneath it. It used to open with the area, which read as the panel's
  title ("KAZIMIERZ" above Hevre's notes); panels with only a map now get a
  title too.

## [0.4.0] - 2026-10-14

### Added
- **Two layouts: `MemiConfig.layout = "classic" | "enriched"`.** `"classic"`
  (the default) is the game exactly as before, so existing instances don't
  change. `"enriched"` adds:
  - a **details panel** that appears on reveal, beside the card on wide screens
    (≥1200px, hanging off the card so the card never shifts) and below it
    otherwise. It shows a provider's longer text, a linked area name, and an
    OpenStreetMap view pinned on the item, with an "open map" link
    (`label_open_map`);
  - a prominent **"know more"** button (an accent pill instead of grey text).
    On phones it is pinned to the bottom of the screen while showing: the square
    card fills the width and used to push it below the fold.
- **`CategoryProvider.get_details(item)`** feeds the panel:
  `{"text", "area": {"name", "url"}, "map": {"lat", "lon", "zoom"}}`, every key
  optional. It is only called in the enriched layout; `AggregateProvider`
  delegates it to the item's owner.

### Fixed
- Category names with an apostrophe (`"marta's tips"`) broke their menu button:
  keys were pasted raw into `onclick="selectCategory('…')"`, closing the JS
  string early, so clicking did nothing. Keys, submenu labels, filter values and
  theme names are now JSON-encoded into the handlers.
- Sitemap `<loc>` and canonical URLs are percent-encoded (and XML-escaped), so a
  category with a space or non-ASCII character in its name gets a valid URL.
- A freshly fetched card (as opposed to a prefetched one) didn't reset the tag
  style, so it could inherit the previous card's `plain`/`scientific` styling.

## [0.3.0] - 2026-09-17

### Added
- **Per-page search metadata.** The home page, `/about` and every `/<slug>`
  category landing page now carry their own `<title>`, `meta description`,
  `link rel=canonical` and `og:`/`twitter:` tags. Until now they shared one
  title and had no description or canonical at all: the active category is a
  JavaScript variable, so to a crawler every URL on a site was the same page.
  Titles and descriptions come from patterns on `MemiConfig` (`home_title`,
  `category_title`, `category_description`, with `{category}`, `{title}`,
  `{subtitle}`, `{count}` and `{description}`), and the description falls back
  to the opening of `about_html` — already written in the instance's language —
  so a game gets all of it without configuration. New module: `memi_engine.seo`.
- **`/robots.txt` and `/sitemap.xml`.** The sitemap is built from the registry
  and lists `/`, `/about` and one URL per category; a new provider appears in it
  with no edit. `robots.txt` opens the site, excludes `/api/`, and points at the
  sitemap. The category pages are reachable in the UI only by clicking a button,
  so without the sitemap a crawler found the home page and stopped.
- **`MemiConfig.html_lang`.** `<html lang>` was hardcoded `en` while most games
  are not English. Defaults to `"en"`; set it per instance.
- **`MemiConfig.site_url`** (or the `MEMI_SITE_URL` env var) to pin the origin
  used for canonical, `og:` and sitemap URLs. Unset, it comes from the request:
  the app now runs behind `ProxyFix` (one hop, proto and host only), so the URLs
  it publishes are the public HTTPS ones rather than the proxy's inner hop.
- **`MemiConfig.og_image`** for the link-preview image.

### Changed
- A category with a unique last segment is still reachable at both `/food` and
  `/culture-food`, but the pair now canonicalises to the short form and only
  that one is in the sitemap, so the two are never indexed as separate pages.
- The about page title uses `label_about` instead of a hardcoded English
  "About", and both templates share one `head.html`.

## [0.2.0] - 2026-07-29

### Added
- **Shareable category landing pages.** Opening `/<slug>` (e.g. `/food`) or
  `/?cat=<key>` starts the game with that category already selected and playing.
  Slugs are derived from the registry — a key's last `:`-segment when it is
  unique (`culture:food` → `/food`), with the full dashed key (`/culture-food`)
  always available and the sole slug for colliding segments (several `…:all`).
  A new `INITIAL_CATEGORY` template var drives `app.js` to open into it on load.
- **`MemiConfig.default_category`.** When set, the home page opens straight into
  that category (a live card) instead of the empty "pick a category" screen. An
  explicit `?cat=` / `/<slug>` still wins; an unknown default is ignored.

### Changed
- The "click to reveal" prompt now sits as a right-aligned line just above the
  card (previously plain text below it), so it reads as a caption on the image.
  The text is still `MemiConfig.label_click_to_reveal`.

## [0.1.1] - 2026-06-24

### Fixed
- `User-Agent` header is now `memi-engine/<version>` with the version read
  dynamically from package metadata instead of being hardcoded as `Memi/1.0`.
- TMDB movie and TV fetchers now send the `User-Agent` header alongside their
  `Authorization` header (previously omitted).
- Bones API fetcher now sends the `User-Agent` header (previously no headers
  were sent).

## [0.1.0] - 2026-06-23

Initial public release.

### Added
- `AggregateProvider` — an "all" category whose items, images and tags are the
  auto-derived union of its sibling providers, delegating each lookup to the
  member that owns the item; new sibling categories flow in automatically.
- `ScientificNameProvider` and the exported `SCIENTIFIC_NAMES` database — a
  category that tags items with their Latin name (bundled English default, or a
  custom per-language mapping).
- `MemiConfig.wikipedia_lang` (and the `MEMI_WIKIPEDIA_LANG` env var) to choose
  the Wikipedia language edition used by the default image / "know more" helpers.
- `register` can now be used as a class decorator (`@register`) in addition to
  `register(Provider())`.
- `/healthz` endpoint returning service status and category count.
- `py.typed` marker — the package now ships its type hints (PEP 561).
- Test suite (pytest) covering the registry, menu builder, config, providers,
  scientific names, the image helpers (mocked), and the app routes.
- Continuous integration (GitHub Actions) running ruff and pytest on
  Python 3.10–3.13.

### Changed
- `CategoryProvider` instances no longer share their class-level `items` /
  `filters` / `footers` containers, preventing accidental cross-instance
  mutation.
- Rewrote the README into a full reference with usage badges.

### Fixed
- Removed the broken `/review` route (rendered a non-existent template).
- `/api/report` no longer errors on a non-JSON request body.

### Removed
- Stopped shipping the runtime `reported_items.log` inside the package.
