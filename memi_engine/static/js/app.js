let selectedCategories = [];
let revealed = false;
let loaded = false;
let clueMode = false;
let currentName = '';
let currentTag = '';
let currentTagStyle = '';
let currentMoreUrl = '';
let currentRevealImage = '';
let currentDetails = null;
let currentAudio = null;
let playingAudio = null;
let currentItem = '';
// The card on screen's share code (/flags/c/<code>), and a shared card still
// waiting to be dealt: the one a /<slug>/c/<code> link opened.
let currentShare = '';
let currentShareCategory = '';
// The card's picture as a file, sent with the link where the device shares
// files: the chat then shows the picture itself, even one the server can't
// fetch to draw the link's preview (Fandom turns servers away). Made when the
// card is dealt, since a share has to start right from the tap.
let currentShareFile = null;
let shareFileToken = 0;
// The card drawn again with its answer, for "share the answer" on a phone.
let currentAnswerFile = null;
let answerFileToken = 0;
let currentImageSrc = '';
let currentShareInfo = {};
let pendingCard = (typeof INITIAL_CARD !== 'undefined' && INITIAL_CARD) || null;
// A card shared with its answer (/<slug>/a/<code>) opens revealed: once.
let pendingReveal = (typeof INITIAL_REVEAL !== 'undefined' && INITIAL_REVEAL) || false;
let currentCats = '';
let lettersRevealed = 0;
let seenItems = [];
let prefetchedData = null;
let prefetchedImage = null;
let prefetchedCats = '';
// Bumped by each load and preload, so an older one that finishes late can't
// put its card on screen over a newer one.
let loadGeneration = 0;
let prefetchGeneration = 0;

// Generic filter state: {filterName: [selectedValues]}
let activeFilters = {};

const subcategories = JSON.parse(document.getElementById('subcategories-data').textContent);

function selectCategory(cat) {
    selectedCategories = [cat];
    seenItems = [];
    document.querySelectorAll('#main-categories button').forEach(b => {
        if (b.classList.contains('back-btn')) return;
        b.classList.remove('active');
    });
    updateFilters();
    loadNew();
}

let currentGroup = null;
let menuStack = [];

function renderSubmenu(items, group) {
    const main = document.getElementById('main-categories');
    const submenu = document.getElementById('submenu');
    const buttons = document.getElementById('submenu-buttons');
    currentGroup = group;

    buttons.innerHTML = '';
    for (const sub of items) {
        const btn = document.createElement('button');
        btn.textContent = sub.text || sub.label;
        // The key segment, for deep links: what's shown may be a translation.
        btn.dataset.label = sub.label;
        if (sub.children) {
            btn.onclick = function() {
                menuStack.push({items, group: currentGroup});
                renderSubmenu(sub.children, sub.label);
                startSubmenuDefault(sub.children);
            };
        } else {
            btn.dataset.key = sub.key;
            btn.onclick = function() { selectSubcategory(sub.key, this); };
            if (selectedCategories.length === 1 && selectedCategories[0] === sub.key) {
                btn.classList.add('active');
            }
        }
        buttons.appendChild(btn);
    }

    main.style.display = 'none';
    submenu.style.display = 'flex';
}

// Opening a menu only shows its categories: the card on screen keeps playing
// until another category is picked, so a click on it always has a next card.
function toggleSubmenu(parent) {
    menuStack = [];
    renderSubmenu(subcategories[parent], parent);
    startSubmenuDefault(subcategories[parent]);
}

// A submenu can name the category it opens on (a provider's submenu_default):
// opening it then starts that one instead of waiting for a choice. Skipped
// while a shared link opens its own category, so it doesn't load twice.
let openingInitialCategory = false;

function startSubmenuDefault(items) {
    if (openingInitialCategory) return;
    const sub = items.find(s => s.default && s.key);
    if (!sub) return;
    const btn = document.querySelector('#submenu-buttons [data-key="' + CSS.escape(sub.key) + '"]');
    if (btn) btn.click();
}

function markSubmenuActive(btn) {
    document.querySelectorAll('#submenu-buttons button').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
}

// A tap switches to that category: one at a time, like the top-level buttons.
// Tapping the one already playing changes nothing.
function selectSubcategory(key, btn) {
    if (selectedCategories.length === 1 && selectedCategories[0] === key) return;
    selectedCategories = [key];
    seenItems = [];
    markSubmenuActive(btn);
    updateFilters();
    loadNew();
}

function toggleClueMode() {
    clueMode = !clueMode;
    const btn = document.getElementById('clue-toggle');
    btn.textContent = clueMode ? LABELS.cluesOn : LABELS.cluesOff;
    btn.classList.toggle('active', clueMode);
    document.getElementById('clue-area').style.display = (clueMode && loaded && !revealed) ? 'block' : 'none';
}

function revealLetter() {
    if (lettersRevealed >= currentName.length) return;
    lettersRevealed++;
    updateClueDisplay();
}

function updateClueDisplay() {
    let display = '';
    for (let i = 0; i < currentName.length; i++) {
        if (currentName[i] === ' ') {
            display += '  ';
        } else if (i < lettersRevealed) {
            display += currentName[i];
        } else {
            display += '_';
        }
    }
    document.getElementById('clue-letters').textContent = display;
}

function closeSubmenu() {
    if (menuStack.length > 0) {
        const prev = menuStack.pop();
        renderSubmenu(prev.items, prev.group);
    } else {
        document.getElementById('main-categories').style.display = 'flex';
        document.getElementById('submenu').style.display = 'none';
    }
}

// --- Generic filter system ---

// Keep the address bar on the shareable URL of what's being played: /<slug>
// while exactly one category is selected, / otherwise. replaceState, so moving
// between categories doesn't pile up back-button entries.
function syncUrl() {
    if (typeof CATEGORY_SLUGS === 'undefined' || !window.history.replaceState) return;
    const slug = selectedCategories.length === 1 ? CATEGORY_SLUGS[selectedCategories[0]] : null;
    const prefix = typeof PATH_PREFIX === 'string' ? PATH_PREFIX : '';
    let path = prefix + (slug ? '/' + encodeURIComponent(slug) : '/');
    const option = slug && filterPageSlug(selectedCategories[0]);
    if (option) path += '/' + encodeURIComponent(option);
    if (window.location.pathname !== path || window.location.search) {
        window.history.replaceState(null, '', path);
    }
    const shareBtn = document.getElementById('share-btn');
    // A dealt card is shareable whatever is being played: its link names it.
    if (shareBtn) shareBtn.hidden = !slug && !currentShare;
}

// The page of the one filter option that's on (/flags/africa), if it has one:
// exactly one option of one filter, so the address names what's being played.
function filterPageSlug(key) {
    const pages = (typeof FILTER_PAGES !== 'undefined' && FILTER_PAGES[key]) || {};
    const on = Object.entries(activeFilters).filter(([, values]) => values.length > 0);
    if (on.length !== 1 || on[0][1].length !== 1) return null;
    const [filterName, values] = on[0];
    return (pages[filterName] || {})[values[0]] || null;
}

// --- The memi card a phone shares ---
//
// Design "C4": the card to guess dealt face up on a light table, a memi card
// back beside it, the question on a round seal. Drawn here, in the player's
// browser, because it can read pictures the server can't (Fandom turns
// servers away); og.py draws the same card as the link's preview, wide.
const CARD = {
    table: '#e2e1dd', ink: '#151515', charcoal: '#222222', grey: '#707070',
    well: '#f4f3f1', ivory: 'rgba(251,249,244,', size: 1080,
};
let cardFont = null;

function loadCardFont() {
    // Bricolage Grotesque, bold and a little condensed (static/fonts, OFL).
    if (!cardFont) {
        cardFont = typeof FontFace === 'undefined' ? Promise.resolve() :
            new FontFace('memi card', 'url(/static/fonts/bricolage-card.woff2)').load()
                .then(face => { document.fonts.add(face); }, () => {});
    }
    return cardFont;
}

function cardFontOf(size) {
    return '700 ' + size + 'px "memi card", system-ui, sans-serif';
}

function roundedPath(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
}

// Letter-spacing a letter at a time: not every browser has ctx.letterSpacing.
function spacedText(ctx, text, x, y, spacing, align) {
    const chars = Array.from(text);
    const widths = chars.map(c => ctx.measureText(c).width);
    const total = widths.reduce((a, b) => a + b, 0) + spacing * (chars.length - 1);
    let left = align === 'right' ? x - total : align === 'center' ? x - total / 2 : x;
    ctx.textAlign = 'left';
    chars.forEach((c, k) => { ctx.fillText(c, left, y); left += widths[k] + spacing; });
}

// A glyph centred on its own ink, not on the line's height.
function centredGlyph(ctx, text, cx, cy) {
    const m = ctx.measureText(text);
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillText(text,
        cx - (m.actualBoundingBoxRight - m.actualBoundingBoxLeft) / 2,
        cy + (m.actualBoundingBoxAscent - m.actualBoundingBoxDescent) / 2);
}

// A box at left, top turned angle degrees about its centre, as CSS would.
function turned(ctx, left, top, w, h, angle, draw) {
    ctx.save();
    ctx.translate(left + w / 2, top + h / 2);
    ctx.rotate(angle * Math.PI / 180);
    ctx.translate(-w / 2, -h / 2);
    draw();
    ctx.restore();
}

function withShadow(ctx, dy, blur, alpha, fill) {
    ctx.save();
    ctx.shadowColor = 'rgba(0,0,0,' + alpha + ')';
    ctx.shadowBlur = blur;
    ctx.shadowOffsetY = dy;
    fill();
    ctx.restore();
}

// The question in one or two balanced lines, at the size that fits.
function sealLines(ctx, question, size, width) {
    const words = question.split(/\s+/).filter(Boolean);
    const options = [[question]];
    for (let k = 1; k < words.length; k++) {
        options.push([words.slice(0, k).join(' '), words.slice(k).join(' ')]);
    }
    for (;;) {
        ctx.font = cardFontOf(size);
        const widest = ls => Math.max(...ls.map(l => ctx.measureText(l).width));
        const best = options.reduce((a, b) => (widest(b) < widest(a) ? b : a));
        if (widest(best) <= width || size <= 24) return { lines: best, size: size };
        size -= 2;
    }
}

function drawShareCard(img, card) {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = CARD.size;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = CARD.table;
    ctx.fillRect(0, 0, CARD.size, CARD.size);
    // The memi card back.
    turned(ctx, 250, 90, 620, 840, 9, () => {
        withShadow(ctx, 12, 34, 0.14, () => {
            ctx.fillStyle = CARD.charcoal;
            roundedPath(ctx, 0, 0, 620, 840, 40);
            ctx.fill();
        });
        ctx.strokeStyle = CARD.ivory + '0.45)';
        ctx.lineWidth = 2;
        roundedPath(ctx, 24, 24, 572, 792, 24);
        ctx.stroke();
        ctx.fillStyle = CARD.ivory + '0.4)';
        ctx.font = cardFontOf(200);
        centredGlyph(ctx, 'm', 310, 420);
    });
    // The card to guess: badge, category, and its picture, whole.
    turned(ctx, 170, 110, 620, 840, -4, () => {
        withShadow(ctx, 18, 50, 0.18, () => {
            ctx.fillStyle = '#ffffff';
            roundedPath(ctx, 0, 0, 620, 840, 40);
            ctx.fill();
        });
        ctx.fillStyle = CARD.charcoal;
        roundedPath(ctx, 30, 30, 60, 60, 15);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.font = cardFontOf(44);
        centredGlyph(ctx, 'm', 60, 60);
        ctx.fillStyle = CARD.charcoal;
        // A long category name shrinks rather than run under the seal.
        const label = card.category.toUpperCase();
        let labelSize = 26;
        ctx.font = cardFontOf(labelSize);
        while (labelSize > 14 && ctx.measureText(label).width + 4 * label.length > 440) {
            ctx.font = cardFontOf(--labelSize);
        }
        const capital = ctx.measureText('P').actualBoundingBoxAscent;
        spacedText(ctx, label, 108, 60 + capital / 2, 4, 'left');
        // Revealed, the picture makes room for its answer and tag below it.
        const wellH = card.answer ? 500 : 700;
        ctx.fillStyle = CARD.well;
        roundedPath(ctx, 30, 110, 560, wellH, 20);
        ctx.fill();
        const w = img.naturalWidth || 800, h = img.naturalHeight || 600;
        const scale = Math.min(512 / w, (wellH - 48) / h);
        const dw = w * scale, dh = h * scale;
        const dx = 54 + (512 - dw) / 2, dy = 134 + (wellH - 48 - dh) / 2;
        ctx.drawImage(img, dx, dy, dw, dh);
        if (card.outline) {  // a white flag's edge, as the game draws it
            ctx.strokeStyle = '#c8c8c8';
            ctx.lineWidth = 2;
            ctx.strokeRect(dx - 1, dy - 1, dw + 2, dh + 2);
        }
        if (card.answer) drawAnswer(ctx, card.answer, card.tag || '', 30, 650, 560);
    });
    if (!card.answer) drawSeal(ctx, card.question);
    // The game's name.
    ctx.fillStyle = CARD.ink;
    ctx.font = cardFontOf(38);
    spacedText(ctx, card.title, CARD.size - 56, CARD.size - 50, 3, 'right');
    return canvas;
}

// Words in lines no wider than width, at most `most` of them, at the largest
// size from `size` down that fits.
function fitLines(ctx, text, size, width, most) {
    const words = text.split(/\s+/).filter(Boolean);
    for (;;) {
        ctx.font = cardFontOf(size);
        const lines = [];
        for (const word of words) {
            const line = lines.length ? lines[lines.length - 1] + ' ' + word : word;
            if (lines.length && ctx.measureText(line).width <= width) lines[lines.length - 1] = line;
            else lines.push(word);
        }
        const fits = lines.every(l => ctx.measureText(l).width <= width);
        if ((fits && lines.length <= most) || size <= 26) return { lines: lines.slice(0, most), size: size };
        size -= 2;
    }
}

// The answer, as the revealed card says it, and its tag under it.
function drawAnswer(ctx, answer, tag, left, top, width) {
    const fit = fitLines(ctx, answer, 60, width, 2);
    ctx.font = cardFontOf(fit.size);
    ctx.fillStyle = CARD.ink;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    let y = top + fit.size;
    fit.lines.forEach(line => { spacedText(ctx, line, left, y, -1, 'left'); y += fit.size * 1.02; });
    if (!tag) return;
    const small = fitLines(ctx, tag, 28, width, 1);
    ctx.font = cardFontOf(small.size);
    ctx.fillStyle = CARD.grey;
    ctx.fillText(small.lines[0], left, y + 10);
}

// The question, on a round seal.
function drawSeal(ctx, question) {
    withShadow(ctx, 12, 30, 0.16, () => {
        ctx.fillStyle = '#ffffff';
        ctx.beginPath();
        ctx.arc(850, 210, 160, 0, 2 * Math.PI);
        ctx.fill();
    });
    ctx.strokeStyle = CARD.charcoal;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(850, 210, 145, 0, 2 * Math.PI);
    ctx.stroke();
    turned(ctx, 690, 50, 320, 320, 6, () => {
        const fit = sealLines(ctx, question, 82, 230);
        ctx.font = cardFontOf(fit.size);
        ctx.fillStyle = CARD.ink;
        const step = fit.size * 0.9;
        const ascent = ctx.measureText('h').actualBoundingBoxAscent;
        let y = (320 - (step * (fit.lines.length - 1) + ascent)) / 2 + ascent;
        fit.lines.forEach(line => { spacedText(ctx, line, 160, y, -2, 'center'); y += step; });
    });
}

function prepareShareFile(src, card, answer) {
    const token = answer ? ++answerFileToken : ++shareFileToken;
    const current = () => token === (answer ? answerFileToken : shareFileToken);
    if (answer) currentAnswerFile = null; else currentShareFile = null;
    if (!src || !navigator.canShare) return;
    const img = new Image();
    img.crossOrigin = 'anonymous';  // a host that doesn't allow it: no file
    img.onload = () => {
        loadCardFont().then(() => {
            if (!current()) return;
            try {
                drawShareCard(img, card).toBlob(blob => {
                    if (!blob || !current()) return;
                    const file = new File([blob], 'memi.jpg', { type: 'image/jpeg' });
                    if (answer) currentAnswerFile = file; else currentShareFile = file;
                }, 'image/jpeg', 0.9);
            } catch (e) {
                // A picture the page may show but not read back: the link alone.
            }
        });
    };
    img.src = src;
}

// The card's link without its https://, to go with the card's picture.
// Chat apps still make it a link to tap, but draw a preview only of links
// that start with https:// — a second copy of the card under the first.
function bareLink(url) {
    return url.replace(/^https?:\/\//, '');
}

// Ask the server to draw the card's link preview now, while the link is on
// its way to the chat: WhatsApp and Signal give up on a preview that takes
// more than a few seconds, and drawing one means fetching its picture first.
function warmPreview(slug, code, kind) {
    const prefix = typeof PATH_PREFIX === 'string' ? PATH_PREFIX : '';
    const lang = prefix ? '?l=' + encodeURIComponent(prefix.replace(/^\//, '')) : '';
    const url = window.location.origin + '/og/' + kind + '/' + encodeURIComponent(slug) + '/' + code + '.jpg' + lang;
    try { fetch(url, { priority: 'low' }).catch(() => {}); } catch (e) { /* old browsers */ }
}

// The share button. Before the answer, it asks a friend straight away; once
// revealed, it opens a choice: ask a friend (the card still unanswered) or
// share the answer.
function shareButton() {
    if (!revealed || !currentShare) {
        shareCard('ask');
        return;
    }
    const menu = document.getElementById('share-menu');
    if (menu.hidden) openShareMenu(); else closeShareMenu();
}

function openShareMenu() {
    const menu = document.getElementById('share-menu');
    menu.hidden = false;
    document.getElementById('share-btn').setAttribute('aria-expanded', 'true');
    const first = menu.querySelector('button');
    if (first) first.focus();
}

function closeShareMenu() {
    const menu = document.getElementById('share-menu');
    if (!menu || menu.hidden) return;
    menu.hidden = true;
    document.getElementById('share-btn').setAttribute('aria-expanded', 'false');
}

document.addEventListener('click', e => {
    if (!e.target.closest('.share-wrap')) closeShareMenu();
});
document.addEventListener('keydown', e => {
    const menu = document.getElementById('share-menu');
    if (!menu || menu.hidden) return;
    if (e.key === 'Escape') {
        closeShareMenu();
        document.getElementById('share-btn').focus();
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        const items = Array.from(menu.querySelectorAll('button'));
        const at = items.indexOf(document.activeElement);
        const next = (at + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length;
        items[next].focus();
        e.preventDefault();
    }
});

// A card shared with its answer: once dealt, reveal it.
function revealSharedCard() {
    if (!pendingReveal) return;
    pendingReveal = false;
    if (!revealed) handleClick();
}

// The opening sentence of the card's summary, as the server cuts it
// (seo.first_sentence): "c. 1080" and "D. Afonso" don't end one.
function firstSentence(text, limit) {
    text = (text || '').replace(/\s+/g, ' ').trim();
    const end = /([a-zà-ÿ]{2}[.!?]|.[0-9)][.!?])\s+(?=[A-ZÀ-ÖØ-Þ])/g;
    let m;
    while ((m = end.exec(text))) {
        const stop = m.index + m[1].length;
        if (stop >= 30) { text = text.slice(0, stop); break; }
    }
    if (text.length > (limit || 200)) text = text.slice(0, (limit || 200) - 1).replace(/\s+\S*$/, '') + '…';
    return text;
}

// Share the card on screen. 'ask': to ask a friend, its link opens that card
// not yet revealed and previews as its picture and question (never the
// answer). 'answer': its link opens it revealed, previewed with its answer.
// Before any card, the page itself. The phone's share sheet where there is
// one, else copy the link. A card, not a score: memi keeps none, on purpose.
function shareCard(kind) {
    kind = kind === 'answer' ? 'answer' : 'ask';
    closeShareMenu();
    const btn = document.getElementById('share-btn');
    let url = window.location.origin + window.location.pathname;
    // The card's own category, so the link previews the card even when
    // several categories are being played.
    const slug = CATEGORY_SLUGS[currentShareCategory]
        || (selectedCategories.length === 1 ? CATEGORY_SLUGS[selectedCategories[0]] : null);
    const answer = kind === 'answer' && revealed && currentShare && slug;
    const segment = answer ? 'a' : 'c';
    if (currentShare && slug) {
        const prefix = typeof PATH_PREFIX === 'string' ? PATH_PREFIX : '';
        url = window.location.origin + prefix + '/' + encodeURIComponent(slug) + '/' + segment + '/' + currentShare;
        warmPreview(slug, currentShare, segment);
    }
    // The share sheet on phones and tablets only. Computers have one too
    // (Chrome and Safari on a Mac), but its Copy keeps only the picture file,
    // which chat apps paste twice and without the link: there the link is
    // copied instead, below.
    const touch = window.matchMedia && window.matchMedia('(pointer: coarse)').matches;
    if (navigator.share && touch) {
        let text;
        if (answer) {
            const sentence = firstSentence(currentDetails && currentDetails.text);
            const tag = document.getElementById('panel-tag').textContent || '';
            text = currentName + (tag ? ' · ' + tag : '') + (sentence ? '\n' + sentence : '');
        } else {
            const asked = document.getElementById('panel-question').textContent || '';
            text = asked.charAt(0).toUpperCase() + asked.slice(1);
        }
        const file = answer ? currentAnswerFile : currentShareFile;
        const withPicture = file && navigator.canShare && navigator.canShare({ files: [file] });
        // With a picture the link goes in the text: some apps drop `url`
        // when files come with it.
        const data = withPicture
            ? { files: [file], text: text + '\n' + bareLink(url) }
            : { text: text, url: url };
        navigator.share(data).catch(() => {});
        return;
    }
    // On a computer: copy the card's link. Pasted into a chat, the app turns
    // it into the memi card (the server draws it, /og/c/... or /og/a/...)
    // that the friend taps to play. A pasted picture would lose the link:
    // chat apps keep only the picture.
    if (!navigator.clipboard) return;
    navigator.clipboard.writeText(url).then(() => {
        // Beside the question the button is only its icon: it opens to say so.
        const label = document.getElementById('share-label') || btn;
        label.textContent = LABELS.linkCopied;
        btn.classList.add('copied');
        setTimeout(() => {
            label.textContent = LABELS.share;
            btn.classList.remove('copied');
        }, 2000);
    }, () => {});
}

function updateFilters() {
    syncUrl();
    updatePanelHead();
    for (const [filterName, filterInfo] of Object.entries(FILTER_CONFIG)) {
        const box = document.getElementById(filterName + '-filter-box');
        const el = document.getElementById(filterName + '-filter');
        if (!box || !el) continue;
        // Only the options the selected categories have: two categories can
        // share a filter's name with different options.
        const allowed = new Set();
        for (const c of selectedCategories) {
            for (const o of ((filterInfo.by_category || {})[c] || [])) allowed.add(o);
        }
        // In the category's own order (easy, medium, hard), not the merged one.
        for (const o of allowed) {
            const b = el.querySelector('button[data-option="' + CSS.escape(o) + '"]');
            if (b) el.appendChild(b);
        }
        box.hidden = allowed.size === 0;
        if (box.hidden) box.open = false;
        el.querySelectorAll('button').forEach(b => {
            const ok = allowed.has(b.dataset.option);
            b.hidden = !ok;
            if (!ok && b.classList.contains('active')) {
                b.classList.remove('active');
                const arr = activeFilters[filterName] || [];
                const i = arr.indexOf(b.dataset.option);
                if (i !== -1) arr.splice(i, 1);
            }
        });
        updateFilterValue(filterName);
    }
}

// A filter's dropdown shows what it is set to: "region: asia, africa".
function updateFilterValue(filterName) {
    const el = document.getElementById(filterName + '-filter-value');
    if (!el) return;
    const values = activeFilters[filterName] || [];
    el.textContent = values.length ? values.join(', ') : LABELS.all;
}

// Close an open filter dropdown when the click lands outside it.
document.addEventListener('click', e => {
    document.querySelectorAll('details.filter[open]').forEach(d => {
        if (!d.contains(e.target)) d.open = false;
    });
});

// The panel's top: the category being played and a line about it; on the
// home page, the game's description.
function updatePanelHead() {
    const head = document.getElementById('panel-head');
    const title = document.getElementById('panel-title');
    const intro = document.getElementById('panel-intro');
    if (!head) return;
    let t = '', i = '';
    if (selectedCategories.length === 1) {
        const info = (typeof CATEGORY_INFO !== 'undefined' && CATEGORY_INFO[selectedCategories[0]]) || {};
        t = info.label || '';
        i = info.intro || '';
    } else {
        i = LABELS.homeIntro || '';
    }
    title.textContent = t;
    title.hidden = !t;
    intro.textContent = i;
    intro.hidden = !i;
    // The category's small picture (a metro map), when it has one.
    const pictureLink = document.getElementById('panel-picture');
    if (pictureLink) {
        const info = selectedCategories.length === 1
            && typeof CATEGORY_INFO !== 'undefined' && CATEGORY_INFO[selectedCategories[0]];
        const picture = info && info.picture;
        const img = document.getElementById('panel-picture-img');
        if (picture) {
            if (img.getAttribute('src') !== picture.src) img.src = picture.src;
            img.alt = picture.alt || '';
            if (picture.href) pictureLink.href = picture.href;
            else pictureLink.removeAttribute('href');
        }
        pictureLink.hidden = !picture;
    }
    head.hidden = !t && !i;
    if (selectedCategories.length === 0) {
        document.getElementById('panel-question').hidden = true;
        const count = document.getElementById('card-count');
        if (count) count.textContent = '';
    }
}

// "23 of 100 cards" over the picture, from the card the server just sent.
function updateCount(data) {
    const el = document.getElementById('card-count');
    if (!el || !data || typeof data.total !== 'number') return;
    // "card 12 of 111": the cards shown so far of those being played.
    const seen = Math.min(seenItems.length, data.count);
    let label = data.count < data.total ? LABELS.cardCount : LABELS.cardTotal;
    if (LABELS.cardProgress && seen > 0) label = LABELS.cardProgress;
    el.textContent = label.replace('{seen}', seen)
        .replace('{count}', data.count).replace('{total}', data.total);
}

function toggleFilter(filterName, value, btn) {
    if (!activeFilters[filterName]) activeFilters[filterName] = [];
    const arr = activeFilters[filterName];
    const idx = arr.indexOf(value);
    if (idx === -1) {
        arr.push(value);
        btn.classList.add('active');
    } else {
        arr.splice(idx, 1);
        btn.classList.remove('active');
    }
    updateFilterValue(filterName);
    syncUrl();
    seenItems = [];
    // The preloaded card was picked under the old filters.
    prefetchedData = null;
    prefetchedImage = null;
    prefetchGeneration++;
    if (loaded || selectedCategories.length > 0) loadNew();
}

function buildFetchUrl(withCard) {
    const cats = selectedCategories.join(',');
    let url = `/api/random?cats=${encodeURIComponent(cats)}`;
    if (withCard && pendingCard) url += `&card=${encodeURIComponent(pendingCard)}`;
    if (typeof GAME_LANG === 'string' && GAME_LANG) {
        url += `&lang=${encodeURIComponent(GAME_LANG)}`;
    }
    // One seen= per item: names can contain commas ("Pantheon, Rome").
    for (const item of seenItems) {
        url += `&seen=${encodeURIComponent(item)}`;
    }
    for (const [filterName, values] of Object.entries(activeFilters)) {
        if (values.length > 0) {
            url += `&${filterName}=${encodeURIComponent(values.join(','))}`;
        }
    }
    return url;
}

// --- Footer management ---

function updateFooters(data) {
    document.querySelectorAll('footer[id$="-footer"]').forEach(f => {
        if (f.id !== 'wikipedia-footer') f.style.display = 'none';
    });
    if (data && data.footers) {
        for (const fid of data.footers) {
            const el = document.getElementById(fid + '-footer');
            if (el) el.style.display = 'block';
        }
    }
}

// --- Load & display ---

async function loadNew() {
    if (selectedCategories.length === 0) return;
    const generation = ++loadGeneration;

    const card = document.getElementById('card');
    const image = document.getElementById('image');
    const clue = document.getElementById('clue');
    const answer = document.getElementById('answer');
    const status = document.getElementById('status');
    const hint = document.getElementById('hint');
    const tag = document.getElementById('tag');

    card.classList.remove('revealed');
    card.classList.remove('light-bg', 'outlined');
    image.style.display = 'none';
    clue.style.display = 'none';
    clue.textContent = '';
    tag.style.display = 'none';
    tag.textContent = '';
    const revealHint = document.getElementById('reveal-hint');
    if (revealHint) revealHint.textContent = '';
    const moreLink = document.getElementById('more-link');
    if (moreLink) { moreLink.style.display = 'none'; moreLink.href = ''; }
    hideDetails();
    stopSpeaking();
    document.getElementById('speak-btn').hidden = true;
    const revealImage = document.getElementById('reveal-image');
    revealImage.hidden = true;
    revealImage.removeAttribute('src');
    const doneArt2 = document.getElementById('done-art');
    if (doneArt2) doneArt2.style.display = 'none';
    status.style.display = 'block';
    status.textContent = LABELS.loading;
    status.className = 'loading';
    hint.textContent = '';
    document.getElementById('panel-question').hidden = true;
    document.getElementById('panel-answer').hidden = true;
    document.getElementById('panel-tag').hidden = true;
    const reportBtn = document.getElementById('report-btn');
    reportBtn.style.display = 'none';
    reportBtn.textContent = LABELS.report;
    reportBtn.disabled = false;
    reportBtn.style.color = '';
    reportBtn.style.borderColor = '';
    revealed = false;
    loaded = false;

    updateFilters();

    if (prefetchedData && prefetchedImage && prefetchedCats === selectedCategories.join(',')) {
        const data = prefetchedData;
        image.src = prefetchedImage.src;
        prefetchedData = null;
        prefetchedImage = null;

        seenItems.push(data.item || data.name);
        status.style.display = 'none';
        image.style.display = 'block';
        reportBtn.style.display = 'inline-block';
        if (data.light_bg) card.classList.add('light-bg');
        if (data.image_outline) card.classList.add('outlined');
        clue.style.display = 'none';
        if (data.clue) { clue.textContent = data.clue; clue.style.display = 'block'; }
        setCurrent(data);
        lettersRevealed = 0;
        loaded = true;
        hint.textContent = '';
        if (revealHint) revealHint.textContent = LABELS.clickToReveal;
        updateFooters(data);

        const clueArea = document.getElementById('clue-area');
        if (clueMode) { updateClueDisplay(); clueArea.style.display = 'block'; }
        else { clueArea.style.display = 'none'; }
        revealSharedCard();
        return;
    }

    const maxRetries = 5;
    for (let attempt = 0; attempt < maxRetries; attempt++) {
        try {
            const resp = await fetch(buildFetchUrl(true));
            const data = await resp.json();
            if (generation !== loadGeneration) return;

            if (data.error) continue;

            // Load off screen, then show: a newer load can't take this one's
            // onload and leave it waiting.
            const img = new Image();
            const loaded_ok = await new Promise(resolve => {
                img.onload = () => resolve(true);
                img.onerror = () => resolve(false);
                img.src = data.image;
            });
            if (generation !== loadGeneration) return;

            if (!loaded_ok) continue;
            image.src = img.src;

            seenItems.push(data.item || data.name);
            status.style.display = 'none';
            image.style.display = 'block';
            reportBtn.style.display = 'inline-block';
            if (data.light_bg) card.classList.add('light-bg');
            if (data.image_outline) card.classList.add('outlined');
            clue.style.display = 'none';
            if (data.clue) {
                clue.textContent = data.clue;
                clue.style.display = 'block';
            }
            setCurrent(data);
            lettersRevealed = 0;
            loaded = true;
            hint.textContent = '';
            if (revealHint) revealHint.textContent = LABELS.clickToReveal;
            updateFooters(data);

            const clueArea = document.getElementById('clue-area');
            if (clueMode) {
                updateClueDisplay();
                clueArea.style.display = 'block';
            } else {
                clueArea.style.display = 'none';
            }
            revealSharedCard();
            return;
        } catch (e) {
            if (generation !== loadGeneration) return;
            continue;
        }
    }
    if (generation !== loadGeneration) return;
    seenItems = [];
    loaded = false;
    const doneArt = document.getElementById('done-art');
    if (doneArt) {
        status.style.display = 'none';
        doneArt.style.display = 'flex';
        hint.textContent = LABELS.allDone;
    } else {
        status.textContent = LABELS.allDone;
        status.className = 'loading';
    }
}

// Remember the loaded card's answer-side data until it is revealed. Both load
// paths (prefetched and fetched) go through here so they can't drift apart.
function setCurrent(data) {
    currentName = data.name;
    currentTag = data.tag || '';
    currentTagStyle = data.tag_style || '';
    currentMoreUrl = data.url || '';
    currentRevealImage = data.reveal_image || '';
    currentDetails = data.details || null;
    currentAudio = data.audio || null;
    currentItem = data.item || data.name;
    currentShare = data.share || '';
    currentShareCategory = data.share_category || '';
    const shareInfo = (typeof CATEGORY_INFO !== 'undefined' && CATEGORY_INFO[currentShareCategory]) || {};
    currentImageSrc = data.image || '';
    currentShareInfo = {
        category: shareInfo.card || shareInfo.label || '',
        title: LABELS.title || '',
        outline: !!data.image_outline,
    };
    closeShareMenu();
    answerFileToken++;
    currentAnswerFile = null;
    prepareShareFile(data.image, {
        ...currentShareInfo,
        question: data.question || LABELS.whatIsIt,
    });
    const shareBtn = document.getElementById('share-btn');
    if (shareBtn && currentShare) shareBtn.hidden = false;
    pendingCard = null;  // dealt, or another card came first: once only
    currentCats = selectedCategories.join(',');
    updateCount(data);
    const question = document.getElementById('panel-question');
    question.textContent = data.question || LABELS.whatIsIt;
    question.hidden = false;
    // Audio that is part of the question (hear it, then answer) is playable
    // before the reveal; otherwise the button waits for the answer.
    document.getElementById('speak-btn').hidden =
        !(currentAudio && currentAudio.before_reveal && canSpeak(currentAudio));
}

// --- Details panel (layout="enriched" only; absent from the classic page) ---

function hideDetails() {
    const panel = document.getElementById('details');
    if (!panel) return;
    panel.hidden = true;
    // Drop the map iframe so a hidden panel never keeps loading tiles.
    document.getElementById('details-map').innerHTML = '';
}

// OpenStreetMap embed centred on lat/lon. The embed takes a bounding box, so
// derive one from the zoom level and the map box's size (Web Mercator: the
// world is 256 * 2^zoom px wide, and a degree of latitude is 1/cos(lat) taller).
function osmEmbedUrl(lat, lon, zoom, width, height) {
    const degPerPx = 360 / (256 * Math.pow(2, zoom));
    const dLon = (degPerPx * width) / 2;
    const dLat = (degPerPx * height * Math.cos(lat * Math.PI / 180)) / 2;
    const bbox = [lon - dLon, lat - dLat, lon + dLon, lat + dLat].map(n => n.toFixed(6)).join(',');
    return 'https://www.openstreetmap.org/export/embed.html?bbox=' + bbox +
        '&layer=mapnik&marker=' + lat + ',' + lon;
}

function showDetails(details) {
    const panel = document.getElementById('details');
    if (!panel || !details) return;
    // Headed by the card's answer; the area (if any) sits underneath it.
    document.getElementById('details-title').textContent = currentName;
    const area = document.getElementById('details-area');
    const text = document.getElementById('details-text');
    const map = document.getElementById('details-map');
    const mapLink = document.getElementById('details-map-link');

    area.hidden = !(details.area && details.area.name);
    if (!area.hidden) {
        area.textContent = details.area.name;
        if (details.area.url) area.href = details.area.url;
        else area.removeAttribute('href');
    }

    text.hidden = !details.text;
    text.textContent = details.text || '';

    const m = details.map;
    const hasMap = m && typeof m.lat === 'number' && typeof m.lon === 'number';
    map.hidden = mapLink.hidden = !hasMap;
    // Show the panel before sizing the map so its box has real dimensions.
    panel.hidden = area.hidden && text.hidden && !hasMap;
    if (hasMap) {
        const zoom = m.zoom || 17;
        const iframe = document.createElement('iframe');
        iframe.title = details.area && details.area.name ? details.area.name : 'map';
        iframe.loading = 'lazy';
        iframe.src = osmEmbedUrl(m.lat, m.lon, zoom, map.clientWidth || 320, map.clientHeight || 240);
        map.innerHTML = '';
        map.appendChild(iframe);
        mapLink.href = 'https://www.openstreetmap.org/?mlat=' + m.lat + '&mlon=' + m.lon +
            '#map=' + zoom + '/' + m.lat + '/' + m.lon;
    }
}

// --- Speaker button: a recording, or the browser's own voice as fallback ---

const synth = window.speechSynthesis || null;
// Chrome fills the voice list asynchronously; asking once warms it up so the
// first tap already finds a matching voice.
if (synth) synth.getVoices();

function canSpeak(audio) {
    return !!audio && (!!audio.src || (!!synth && !!audio.text));
}

function stopSpeaking() {
    if (playingAudio) { playingAudio.pause(); playingAudio = null; }
    if (synth) synth.cancel();
}

function speakText(audio) {
    if (!synth || !audio.text) return;
    synth.cancel();
    const utterance = new SpeechSynthesisUtterance(audio.text);
    if (audio.lang) {
        utterance.lang = audio.lang;
        // Prefer a voice for the language itself, so a phone set to English
        // doesn't read Polish with English sounds.
        const want = audio.lang.toLowerCase().split('-')[0];
        const voice = synth.getVoices().find(v => v.lang.toLowerCase().replace('_', '-').split('-')[0] === want);
        if (voice) utterance.voice = voice;
    }
    synth.speak(utterance);
}

function speak(event) {
    // The button sits on the card, whose own click means "next card".
    if (event) event.stopPropagation();
    const audio = currentAudio;
    if (!audio) return;
    stopSpeaking();
    if (!audio.src) { speakText(audio); return; }
    const player = new Audio(audio.src);
    playingAudio = player;
    let fellBack = false;
    const fallBack = () => {
        if (fellBack || playingAudio !== player) return;
        fellBack = true;
        speakText(audio);
    };
    player.onerror = fallBack;
    player.play().catch(fallBack);
}

function showTag(tagEl) {
    if (currentTagStyle === 'plain') {
        tagEl.textContent = currentTag.replace(/[,\s]+$/, '');
        tagEl.style.display = 'block';
        return;
    }
    if (currentTagStyle === 'scientific') {
        tagEl.innerHTML = '<em class="tag-dates">' + currentTag + '</em>';
        tagEl.style.display = 'block';
        return;
    }
    const dateMatch = currentTag.match(/^(.*?)(\d{3,4}[–—-]?\d{0,4})\s*$/);
    const sciMatch = currentTag.match(/^[A-Z][a-z]+(\s[a-z]+)?$/);
    if (dateMatch && dateMatch[1].trim()) {
        const namePart = dateMatch[1].trim().replace(/[,\s]+$/, '');
        tagEl.innerHTML = namePart + ', <span class="tag-dates">' + dateMatch[2] + '</span>';
    } else if (dateMatch) {
        tagEl.textContent = dateMatch[2];
    } else if (sciMatch) {
        tagEl.innerHTML = '<em class="tag-dates">' + currentTag + '</em>';
    } else {
        tagEl.textContent = currentTag.replace(/[,\s]+$/, '');
    }
    tagEl.style.display = 'block';
}

async function reportItem() {
    const btn = document.getElementById('report-btn');
    btn.textContent = LABELS.reported;
    btn.disabled = true;
    btn.style.color = 'var(--accent)';
    btn.style.borderColor = 'var(--accent)';
    try {
        await fetch('/api/report', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({item: currentItem, cats: currentCats}),
        });
    } catch (e) {}
}

async function prefetchNext() {
    if (selectedCategories.length === 0) return;
    const generation = ++prefetchGeneration;
    const cats = selectedCategories.join(',');
    prefetchedData = null;
    prefetchedImage = null;
    try {
        const resp = await fetch(buildFetchUrl());
        const data = await resp.json();
        if (data.error) return;
        const img = new Image();
        const ok = await new Promise(resolve => {
            img.onload = () => resolve(true);
            img.onerror = () => resolve(false);
            img.src = data.image;
        });
        if (ok && generation === prefetchGeneration) {
            prefetchedData = data;
            prefetchedImage = img;
            prefetchedCats = cats;
        }
    } catch (e) {}
}

function handleClick() {
    if (!loaded && selectedCategories.length > 0) {
        loadNew();
        return;
    }
    if (!loaded) return;
    if (!revealed) {
        document.getElementById('answer').textContent = currentName;
        document.getElementById('card').classList.add('revealed');
        document.getElementById('panel-question').hidden = true;
        const panelAnswer = document.getElementById('panel-answer');
        panelAnswer.textContent = currentName;
        panelAnswer.hidden = false;
        document.getElementById('hint').textContent = LABELS.clickForNew;
        document.getElementById('clue-area').style.display = 'none';
        const revealHintEl = document.getElementById('reveal-hint');
        if (revealHintEl) revealHintEl.textContent = '';
        if (currentTag) {
            showTag(document.getElementById('tag'));
            const panelTag = document.getElementById('panel-tag');
            panelTag.innerHTML = document.getElementById('tag').innerHTML;
            panelTag.hidden = false;
        }
        if (currentMoreUrl) {
            const moreLink = document.getElementById('more-link');
            moreLink.href = currentMoreUrl;
            moreLink.style.display = 'inline-block';
        }
        if (currentDetails) {
            showDetails(currentDetails);
        }
        document.getElementById('speak-btn').hidden = !canSpeak(currentAudio);
        if (currentRevealImage) {
            const revealImg = document.getElementById('reveal-image');
            revealImg.src = currentRevealImage;
            revealImg.alt = currentName;
            revealImg.hidden = false;
        }
        revealed = true;
        prepareShareFile(currentImageSrc, {
            ...currentShareInfo, answer: currentName, tag: currentTag,
        }, true);
        prefetchNext();
    } else if (selectedCategories.length > 0) {
        loadNew();
    }
}

// --- Deep-link: open straight into a category from a shareable URL ---
// The server resolves /<slug> or ?cat=<key> to a category key and injects it as
// INITIAL_CATEGORY. We drive the real menu buttons so the selected state and the
// game load exactly as if the user had clicked through.
function startInitialCategory(key) {
    openingInitialCategory = true;
    try {
        clickThroughTo(key);
    } finally {
        openingInitialCategory = false;
    }
}

function clickThroughTo(key) {
    const parts = key.split(':');
    const top = Array.prototype.slice
        .call(document.querySelectorAll('#main-categories button'))
        .find(b => b.dataset.label === parts[0]);
    if (!top) return;
    top.click();  // top-level: selects & loads; parent: opens its submenu
    // Walk any intermediate group levels, then click the leaf subcategory.
    for (let i = 1; i < parts.length - 1; i++) {
        const group = Array.prototype.slice
            .call(document.querySelectorAll('#submenu-buttons button'))
            .find(b => b.dataset.label === parts[i] && !b.dataset.key);
        if (group) group.click();
    }
    if (parts.length > 1) {
        const leaf = document.querySelector('#submenu-buttons [data-key="' + key + '"]');
        if (leaf) leaf.click();
    }
}

// A filter option's page (/flags/africa) opens with that option on: set
// before the category loads, so its first card is already one of them.
if (typeof INITIAL_FILTERS !== 'undefined' && INITIAL_FILTERS) {
    for (const [filterName, values] of Object.entries(INITIAL_FILTERS)) {
        activeFilters[filterName] = values.slice();
        for (const value of values) {
            const btn = document.querySelector('#' + CSS.escape(filterName + '-filter') +
                ' button[data-option="' + CSS.escape(value) + '"]');
            if (btn) btn.classList.add('active');
        }
        updateFilterValue(filterName);
    }
}

if (typeof INITIAL_CATEGORY !== 'undefined' && INITIAL_CATEGORY) {
    startInitialCategory(INITIAL_CATEGORY);
}

// Space does what a click on the card does: reveal, then the next card. Not
// while a control has the focus (space presses it) or something is typed.
document.addEventListener('keydown', e => {
    if (e.key !== ' ' || e.ctrlKey || e.metaKey || e.altKey) return;
    const t = e.target;
    if (t && t.closest && t.closest('button, a, input, textarea, select, summary, [contenteditable]')) return;
    e.preventDefault();
    handleClick();
});
