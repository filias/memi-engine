/* An edition's cover: a hand of five of its cards dealt on its map and
   shuffled every few seconds, drawn like a shared card (the "m" badge, the
   question on a round seal). A card opens its category with that very card
   first. The cards come from the edition's /api/deck (memi_engine/deck.py).

   <div class="memi-deck" data-src="/api/deck" data-map="/static/map.png"
        data-color="#0d9488" data-font="/static/fonts/bricolage-card.woff2"
        data-fill="#card" data-still></div>

   data-src: the edition's /api/deck, on any site (it answers CORS).
   data-fill: the element whose height the hand may grow into (a game card);
   without it the hand keeps a wide, low fan. The map is drawn once, whole:
   in a game card it sits above the middle, the hand dealt on its lower half;
   elsewhere it fills the space above the hand, down to the cards' middle,
   so it never peeks out below them. data-still: one hand, no
   shuffling. Until its cards come the stage stays hidden (display:none), so
   a page can show something else in its place (memi.games shows the map). */
(function () {
    // Each card's turn, and how far it sits below the middle one (in card
    // heights): a fan, as on the link preview.
    var TURN = [-12, -5, 2, 7, 13];
    var DROP = [0.15, 0.05, 0, 0.05, 0.15];
    var EVERY = 4500;
    // A new hand: the cards stay where they lie, and each fades to its new
    // picture, left to right.
    var FADE = 350, STAGGER = 140;
    // Wikimedia's standard thumbnail widths: the smallest that's sharp.
    var WIDTHS = [330, 500, 960];
    var TINY = 72; // a card narrower than this (pixels) shows no seal

    // Sizes in --cw, the card's width, so the whole card scales as one.
    var CSS =
        '.memi-deck:not(.dealt){display:none}' +
        // Above a game card's answer overlay, which is see-through but would take the clicks.
        '.memi-deck{position:relative;z-index:1;width:100%;margin:0 auto}' +
        '.memi-deck::before{content:"";position:absolute;inset:0;background:var(--deck-map);opacity:.35;' +
        '-webkit-mask:var(--deck-mask) center/contain no-repeat;mask:var(--deck-mask) center/contain no-repeat}' +
        '.memi-deck.placed::before{inset:auto 0;top:var(--my);height:var(--mh)}' +
        '.memi-deck .dc{position:absolute;z-index:1;width:var(--cw);height:calc(var(--cw)*1.3);left:var(--x);top:var(--y);' +
        'transform:rotate(var(--a));background:#fff;border-radius:calc(var(--cw)*.078);padding:calc(var(--cw)*.052);' +
        'box-shadow:0 calc(var(--cw)*.035) calc(var(--cw)*.12) rgb(0 0 0/.3);cursor:pointer}' +
        // Reset: the game's own card pictures are contained, not cut to fill.
        '.memi-deck .dc img{width:100%;height:100%;max-width:none;max-height:none;margin:0;padding:0;border:0;' +
        'box-shadow:none;object-fit:cover;object-position:50% 35%;border-radius:calc(var(--cw)*.052);display:block;' +
        'background:#f4f3f1;transition:opacity ' + FADE + 'ms}' +
        '.memi-deck .dm{position:absolute;left:calc(var(--cw)*.095);top:calc(var(--cw)*.095);width:calc(var(--cw)*.174);' +
        'height:calc(var(--cw)*.174);border-radius:calc(var(--cw)*.043);background:#222;color:#fff;' +
        'font:700 calc(var(--cw)*.125)/calc(var(--cw)*.167) "memi card",system-ui,sans-serif;text-align:center}' +
        '.memi-deck .ds{position:absolute;z-index:2;left:var(--sx);top:var(--sy);pointer-events:none;' +
        'width:calc(var(--cw)*.452);height:calc(var(--cw)*.452);border-radius:50%;background:#fff;' +
        'box-shadow:0 calc(var(--cw)*.05) calc(var(--cw)*.13) rgb(0 0 0/.16);display:grid;place-items:center}' +
        '.memi-deck .ds::before{content:"";position:absolute;inset:calc(var(--cw)*.061);' +
        'border:max(1px,calc(var(--cw)*.009)) solid #222;border-radius:50%}' +
        '.memi-deck .ds span{font:700 calc(var(--cw)*.13*var(--fit,1))/.9 "memi card",system-ui,sans-serif;color:#151515;' +
        'text-align:center;letter-spacing:calc(var(--cw)*-.005);transform:rotate(var(--a));transition:opacity ' + FADE + 'ms}' +
        // Cards too small for the seal's words to be read: no seals.
        '.memi-deck.tiny .ds{display:none}' +
        '.memi-deck .out{opacity:0}';

    var fontLoaded = false;

    function shuffled(list) {
        var a = list.slice();
        for (var i = a.length - 1; i > 0; i--) {
            var j = Math.floor(Math.random() * (i + 1)), t = a[i];
            a[i] = a[j]; a[j] = t;
        }
        return a;
    }

    // The seal's question on two lines as even as can be ("who / is it?",
    // "o que / é?"), smaller when its longer line is long.
    function sealWords(text) {
        var words = String(text || '').split(' '), best = null;
        for (var i = 1; i < words.length; i++) {
            var a = words.slice(0, i).join(' '), b = words.slice(i).join(' ');
            var longest = Math.max(a.length, b.length);
            if (!best || longest < best.longest) best = { a: a, b: b, longest: longest };
        }
        if (!best) best = { a: words[0] || '', b: '', longest: (words[0] || '').length };
        var esc = function (s) {
            return s.replace(/&/g, '&amp;').replace(/</g, '&lt;');
        };
        return {
            html: esc(best.a) + (best.b ? '<br>' + esc(best.b) : ''),
            fit: Math.min(1, 6.5 / Math.max(best.longest, 1)),
        };
    }

    // Five cards of five categories where the pool allows, one of its "w"
    // cards always among them, its "f" cards more often than not, and none
    // of the hand on the table (``last``) while the pool has enough.
    function hand(pool, last) {
        var rest = pool.filter(function (p) { return last.indexOf(p) < 0; });
        if (rest.length < 5) rest = pool;
        var out = [];
        var ws = rest.filter(function (p) { return p.w; });
        if (ws.length) out.push(ws[Math.floor(Math.random() * ws.length)]);
        rest.filter(function (p) { return p.f; }).forEach(function (p) {
            if (out.indexOf(p) < 0 && Math.random() < 0.6) out.push(p);
        });
        var order = shuffled(rest);
        order.forEach(function (p) {
            if (out.length < 5 && out.indexOf(p) < 0 &&
                !out.some(function (o) { return o.c === p.c; })) out.push(p);
        });
        order.forEach(function (p) { // fewer than five categories
            if (out.length < 5 && out.indexOf(p) < 0) out.push(p);
        });
        return shuffled(out.slice(0, 5));
    }

    function deal(stage, pool) {
        stage.style.setProperty('--deck-map', stage.dataset.color || '#0d9488');
        if (stage.dataset.map) stage.style.setProperty('--deck-mask', 'url("' + stage.dataset.map + '")');
        // The category menus are the way in for a screen reader; these are a picture.
        stage.setAttribute('aria-hidden', 'true');
        stage.classList.add('dealt');
        if (!fontLoaded && typeof FontFace !== 'undefined') {
            fontLoaded = true;
            new FontFace('memi card', 'url(' + (stage.dataset.font || '/static/fonts/bricolage-card.woff2') + ')')
                .load().then(function (f) { document.fonts.add(f); }, function () {});
        }
        var table = [];
        var cards = TURN.map(function (turn, i) {
            var el = document.createElement('div');
            el.className = 'dc';
            el.style.setProperty('--a', turn + 'deg');
            el.innerHTML = '<img alt=""><div class="dm">m</div>';
            el.addEventListener('click', function (e) {
                // On memi.games the hand sits in a link to the edition: this card, not its home page.
                e.preventDefault();
                e.stopPropagation();
                if (table[i]) window.location.href = table[i].u;
            });
            stage.appendChild(el);
            return el;
        });
        // The seals lie over every card, so a card never hides its
        // neighbour's question.
        var seals = TURN.map(function (turn) {
            var el = document.createElement('div');
            el.className = 'ds';
            el.style.setProperty('--a', (turn + 6) + 'deg');
            el.innerHTML = '<span></span>';
            stage.appendChild(el);
            return el;
        });

        var cardWidth = 0, ratio = 0.414; // the map's height to its width, until it loads
        if (stage.dataset.map) {
            var map = new Image();
            map.onload = function () {
                if (map.naturalWidth) { ratio = map.naturalHeight / map.naturalWidth; layout(); }
            };
            map.src = stage.dataset.map;
        }
        // The hand as big as the space allows: as wide as the stage, each
        // card showing at least two thirds of itself, and as tall as the card
        // it sits in leaves room for (data-fill).
        function layout() {
            var w = stage.clientWidth;
            if (!w) return;
            var fill = stage.dataset.fill && document.querySelector(stage.dataset.fill);
            var room = fill ? fill.clientHeight - 120 : w * 0.45;
            // In a game card (data-fill): the whole map once, the hand dealt
            // on its lower half, the two together in the middle of the space.
            var mapH = fill ? w * ratio : 0;
            var cw = Math.max(Math.min(w / 3.96, room / 1.75, (room - mapH / 2) / 1.65), w * 0.17);
            var ch = cw * 1.3, top = cw * 0.38, edge = cw * 0.62;
            var step = (w - 2 * edge) / 4;
            // Elsewhere, room above the hand for the map to show.
            var lift = Math.max(top, fill ? mapH / 2 : (stage.dataset.map ? ch * 0.55 : 0));
            var need = lift + ch * 1.27;
            var height = fill ? Math.max(need, room) : Math.max(need, w * 0.36);
            var drop = (height - need) / 2;
            // Elsewhere (a cover on memi.games) the map fills the space down
            // to the cards' middle: one shape behind the hand, not a top and
            // a bottom sticking out on either side of it.
            var mapTop = fill ? drop : 0;
            if (!fill) mapH = lift + drop + ch * 0.6;
            stage.classList.add('placed');
            stage.style.setProperty('--my', mapTop + 'px');
            stage.style.setProperty('--mh', mapH + 'px');
            var seal = cw * 0.452;
            cardWidth = cw;
            stage.classList.toggle('tiny', cw < TINY);
            stage.style.setProperty('--cw', cw + 'px');
            stage.style.height = height + 'px';
            cards.forEach(function (el, i) {
                var x = edge + i * step - cw / 2, y = lift + drop + DROP[i] * ch;
                el.style.setProperty('--x', x + 'px');
                el.style.setProperty('--y', y + 'px');
                // The seal just above the card's top edge, a little right of
                // centre, where the card's turn takes that point: it covers
                // only the picture's top sliver.
                var r = TURN[i] * Math.PI / 180, dx = cw * 0.08, dy = -ch / 2 - cw * 0.08;
                var cx = x + cw / 2 + dx * Math.cos(r) - dy * Math.sin(r);
                var cy = y + ch / 2 + dx * Math.sin(r) + dy * Math.cos(r);
                seals[i].style.setProperty('--sx', cx - seal / 2 + 'px');
                seals[i].style.setProperty('--sy', cy - seal / 2 + 'px');
            });
        }
        layout();
        if (window.ResizeObserver) new ResizeObserver(layout).observe(stage);

        // A Wikimedia picture at the smallest standard width that's sharp
        // for this card; an edition's own picture as it is.
        function src(p) {
            if (!p.thumb) return p.img;
            var need = (cardWidth || 200) * (window.devicePixelRatio || 1);
            var w = WIDTHS.filter(function (x) { return x >= need; })[0] || WIDTHS[WIDTHS.length - 1];
            return p.thumb.replace('{w}', w);
        }
        function put(i, p) {
            table[i] = p;
            var img = cards[i].querySelector('img');
            img.src = src(p);
            img.style.objectPosition = p.pos || '';
            cards[i].title = p.credit ? 'Photo: ' + p.credit + ' (Wikimedia Commons)' : '';
            var words = sealWords(p.seal);
            seals[i].firstChild.innerHTML = words.html;
            seals[i].style.setProperty('--fit', words.fit);
        }
        // One card to its new picture: out, the new one in once it has loaded.
        function change(i, p) {
            var img = cards[i].querySelector('img'), words = seals[i].firstChild;
            img.classList.add('out');
            words.classList.add('out');
            setTimeout(function () {
                put(i, p);
                var back = function () {
                    img.classList.remove('out');
                    words.classList.remove('out');
                };
                if (img.complete) back();
                else img.onload = img.onerror = back;
            }, FADE);
        }
        function preload(h) {
            h.forEach(function (p) { new Image().src = src(p); });
        }
        var first = hand(pool, []);
        table = first.slice();
        first.forEach(function (p, i) { put(i, p); });

        var still = stage.hasAttribute('data-still') ||
            (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
        if (still || pool.length <= 5) return; // one hand, no shuffling
        var next = hand(pool, table);
        function shuffle() {
            if (!stage.isConnected) return; // the game has started
            if (!document.hidden) {
                var h = next;
                h.forEach(function (p, i) {
                    setTimeout(function () { change(i, p); }, i * STAGGER);
                });
                next = hand(pool, h);
                setTimeout(function () { preload(next); }, FADE * 2 + 5 * STAGGER);
            }
            setTimeout(shuffle, EVERY);
        }
        setTimeout(function () { preload(next); }, 1500);
        setTimeout(shuffle, EVERY);
    }

    function deck(stage) {
        if (stage.dataset.asked) return;
        stage.dataset.asked = '1';
        fetch(stage.dataset.src || '/api/deck')
            .then(function (r) { return r.ok ? r.json() : { cards: [] }; })
            .then(function (d) {
                var pool = (d.cards || []).filter(function (p) { return p.img || p.thumb; });
                if (pool.length >= 5) deal(stage, pool);
            }, function () {}); // no cards: the stage stays hidden
    }

    function init() {
        if (!document.getElementById('memi-deck-css')) {
            var style = document.createElement('style');
            style.id = 'memi-deck-css';
            style.textContent = CSS;
            document.head.appendChild(style);
        }
        Array.prototype.forEach.call(document.querySelectorAll('.memi-deck'), deck);
    }

    window.memiDeck = init;
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
