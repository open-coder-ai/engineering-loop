// The README's pictures from one mould: the covers' night sky, mark, type and white cards. engineering-loop.mjs calls
// these with a figure's JSON and palette.json (the cards' colours are its "mould") and writes the <svg> as it is: real
// text, one unit a pixel in GitHub's column. A wide form ("cover", "cards") and a narrow one for phones
// ("cover-narrow", "cards-narrow") share their words. Every text carries the width of its box (data-w), and the page
// throws when a text leaves less than 6 % of it spare, is shown too small or leaves the picture. Nothing is loaded
// from outside.
export const SANS = 'Arial,Helvetica Neue,Helvetica,sans-serif';
export const MONO = 'ui-monospace,SFMono-Regular,Menlo,Consolas,DejaVu Sans Mono,monospace';
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');
const STARS = [[4, 12], [9, 28], [13, 5], [19, 21], [26, 9], [31, 30], [38, 3], [44, 17], [53, 7], [58, 25], [64, 10], [71, 32], [76, 4],
  [82, 20], [89, 7], [95, 27], [2, 49], [48, 41], [56, 54], [61, 45], [97, 50], [52, 70], [1, 73], [98, 70]];

// GitHub's column shows a picture at most 838 px wide. There, or at its own width when that is less, a label is at
// least 13 px and every other word at least 15 px; no box is filled beyond 94 %.
// No star stands behind or beside a letter: each within CLEARANCE of a text's box is left out, then looked for again.
export const STARFREE = `(() => {
  const CLEARANCE = 6;
  const near = (star) => [...document.querySelectorAll('text')].some((t) => {
    const b = t.getBBox(), x = +star.getAttribute('cx'), y = +star.getAttribute('cy');
    return x > b.x - CLEARANCE && x < b.x + b.width + CLEARANCE && y > b.y - CLEARANCE && y < b.y + b.height + CLEARANCE;
  });
  document.querySelectorAll('.stars circle').forEach((star) => { if (near(star)) star.remove(); });
  if ([...document.querySelectorAll('.stars circle')].some(near)) throw new Error('a star beside a letter');
})()`;

export const CHECK = `(() => {
  const { width: W, height: H } = document.querySelector('svg').viewBox.baseVal, bad = [], rim = H - 42;
  const shown = Math.min(838, W) / W;
  ${STARFREE};
  document.querySelectorAll('rect[filter]').forEach((r) => {
    const b = r.getBBox();
    if (b.y + b.height > rim - 8) bad.push('a card reaches the sunrise: ' + Math.round(b.y + b.height) + '>' + (rim - 8));
  });
  document.querySelectorAll('text').forEach((t) => {
    const b = t.getBBox(), wide = t.getComputedTextLength(), least = t.classList.contains('label') ? 13 : 15;
    if (+t.getAttribute('font-size') * shown < least) bad.push('text under ' + least + ' px: ' + t.textContent);
    if (b.y + b.height > rim - 24) bad.push('text reaches the sunrise: ' + t.textContent);
    if (!t.dataset.w) bad.push('no width given: ' + t.textContent);
    else if (wide > 0.94 * t.dataset.w) bad.push('text wider than its box: ' + t.textContent + ' ' + Math.round(wide) + '>' + Math.round(0.94 * t.dataset.w));
    if (b.x < 0 || b.x + b.width > W) bad.push('text outside the picture: ' + t.textContent);
  });
  if (bad.length) throw new Error(bad.join('; '));
})()`;

const text = (x, y, size, fill, s, w, extra = '', family = SANS) =>
  `<text x="${x}" y="${y}" font-family="${family}" font-size="${size}" fill="${fill}" data-w="${w}"${extra}>${s}</text>`;
const bold = ' font-weight="700"';
const middle = ' font-weight="700" text-anchor="middle"';
const label = ' class="label"';
const rect = (x, y, w, h, rx, fill, extra = '') => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${rx}" fill="${fill}"${extra}/>`;

// The sky, the stars and the sunrise over the rim of the earth, which stays below every word.
export const ground = (C, W, H) => {
  const S = C.sky, half = W / 2, ry = W > 600 ? 90 : 64;
  const stop = (o, c, a = 1) => `<stop offset="${o}" stop-color="${c}" stop-opacity="${a}"/>`;
  const radial = (id, y, rx, r, inner) => `<radialGradient id="${id}" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1" gradientTransform="translate(${half} ${y}) scale(${rx} ${r})">${inner}</radialGradient>`;
  return `<defs>${radial('night', H, W * 0.82, Math.max(H * 0.6, 264), stop(0, S.low) + stop(0.66, S.middle) + stop(1, S.top))}
${radial('sun', H - 42, W * 0.35, ry * 0.78, stop(0.04, S.sun[0]) + stop(0.16, S.sun[1]) + stop(0.4, S.sun[2], 0.4) + stop(0.78, S.sun[2], 0))}
${radial('earth', H - 42, W * 0.51, 38, S.earth.map((c, i) => stop([0, 0.1, 0.27, 0.52, 1][i], c)).join(''))}
<filter id="glow" x="-5%" y="-30%" width="110%" height="160%"><feGaussianBlur stdDeviation="5"/></filter>
<filter id="shade" x="-20%" y="-30%" width="140%" height="180%"><feDropShadow dx="0" dy="10" stdDeviation="14" flood-color="${C.mould.shade}" flood-opacity=".45"/></filter></defs>`
    + rect(0, 0, W, H, 0, 'url(#night)')
    + `<g class="stars" opacity=".55">${STARS.map(([x, y], i) => `<circle cx="${(x * W / 100).toFixed(1)}" cy="${(y * H / 100).toFixed(1)}" r="1" fill="${i % 2 ? S.star : C.ink}"/>`).join('')}</g>`
    + rect(0, 0, W, H, 0, 'url(#sun)')
    + `<ellipse cx="${half}" cy="${H - 42 + ry - 2}" rx="${W * 0.85}" ry="${ry}" fill="${S.rim}" filter="url(#glow)" opacity=".9"/>`
    + `<ellipse cx="${half}" cy="${H - 42 + ry}" rx="${W * 0.85}" ry="${ry}" fill="url(#earth)" stroke="${C.ink}" stroke-width="1.6"/>`;
};

export const mark = (C, x, y) => rect(x, y, 38, 38, 10, C.sky.mark, ` stroke="${C.sky.mark_line}" stroke-width="1.2"`)
  + `<path transform="rotate(-24 ${x + 19} ${y + 19})" d="M${x + 13} ${y + 11.2}a10 10 0 1 0 12 0" fill="none" stroke="${C.sky.mark_ink}" stroke-width="3" stroke-linecap="round"/>`
  + `<circle cx="${x + 19}" cy="${y + 19}" r="2.8" fill="${C.sky.mark_ink}"/>`;

export const spans = (C, line) => line.map((s) => `<tspan${s.accent ? ` fill="${C.accent}"` : ''} xml:space="preserve">${esc(s.t)}</tspan>`).join('');

const page = (C, W, H, body) => ({
  HTML: `<!doctype html><html lang="en"><head><meta charset="utf-8"><style>body{margin:0;background:${C.sky.top}}.figure{width:${W}px;height:${H}px}svg{display:block}</style></head><body><div class="figure">
<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${ground(C, W, H)}${body}</svg></div></body></html>`,
  DRAW: CHECK, width: W,
});

// About how wide a line of Arial is: enough to choose where to break it; the page then measures it.
const wide = (s, size, heavy) => [...s].reduce((sum, c) => sum + (/[ijl.,:;'|!]/.test(c) ? 0.26
  : /[ftr ()-]/.test(c) ? 0.32 : /[mwMW]/.test(c) ? 0.85 : /[A-Z]/.test(c) ? 0.69 : 0.56), 0) * size * (heavy ? 1.08 : 1);

// Words run over as many lines as a box of width `w` needs.
const wrap = (words, w, size, heavy = false) => words.split(' ').reduce((rows, word) => {
  const last = rows[rows.length - 1];
  if (last && wide(`${last} ${word}`, size, heavy) <= 0.93 * w) rows[rows.length - 1] = `${last} ${word}`;
  else rows.push(word);
  return rows;
}, []);

// As few lines as wrap() needs, of about one length: no word is left alone on the last.
const even = (words, w, size) => {
  const least = wrap(words, w, size);
  let best = least;
  for (let at = w - 4; at > w / 2; at -= 4) {
    const rows = wrap(words, at, size);
    if (rows.length > least.length) break;
    best = rows;
  }
  return best;
};

// The given lines when each fits, else their words run anew.
const fit = (lines, w, size) => (lines.every((line) => wide(line, size) <= 0.93 * w) ? lines : even(lines.join(' '), w, size));

const markAt = (C, x, y) => `<g transform="translate(${x} ${y}) scale(${30 / 38})">${mark(C, 0, 0)}</g>`;

// A card's number and who does the step: gold is the person.
const badge = (C, x, y, n, step) => {
  const M = C.mould, ink = step.you ? M.you_ink : M.quiet, fill = step.you ? M.you_fill : M.quiet_fill, w = step.you ? 48 : 68;
  return `<circle cx="${x + 12}" cy="${y}" r="12" fill="${fill}"/>` + text(x + 12, y + 5, 14, ink, n, 20, middle + label)
    + rect(x + 29, y - 12, w, 24, 12, fill) + text(x + 29 + w / 2, y + 5, 14, ink, step.you ? 'You' : 'Agents', w, middle + label);
};

// The cards of a picture: every shadow first, then every white card, so that no shadow falls on a neighbour.
const sheets = (C, boxes) => boxes.map(([x, y, w, h]) => rect(x, y, w, h, 13, C.mould.card, ' filter="url(#shade)"')).join('')
  + boxes.map(([x, y, w, h]) => rect(x, y, w, h, 13, C.mould.card)).join('');

const LINE = 21; // from one line of reading text to the next
const NAME = 22; // from one line of a step's name to the next

// One step's card: what stands in it, and how tall that makes it. Its lines are broken by sense, in the JSON.
const card = (step, rows, inner, size) => {
  const names = wrap(step.name, inner, size, true);
  return { names, rows, tall: 46 + names.length * NAME + 8 + rows.length * LINE + 14 };
};
const inside = (C, x, y, inset, inner, size, n, step, c) => badge(C, x + inset, y + 24, n, step)
  + c.names.map((line, i) => text(x + inset, y + 62 + i * NAME, size, C.mould.title, esc(line), inner, bold)).join('')
  + c.rows.map((line, i) => text(x + inset, y + 62 + (c.names.length - 1) * NAME + 26 + i * LINE, 16, C.mould.text, esc(line), inner)).join('');

// The steps of one path, side by side.
export const cards = (C, F, T) => {
  const W = F.width, n = T.steps.length, gap = 8, left = 24, w = (W - 2 * left - gap * (n - 1)) / n;
  const inset = n > 3 ? 10 : 12, inner = w - 2 * inset, size = 17;
  const made = T.steps.map((step) => card(step, step.wide || step.lines, inner, size));
  const tall = Math.max(...made.map((c) => c.tall)), top = 116;
  const at = made.map((c, i) => [left + i * (w + gap), top, w, tall]);
  const footer = T.footer ? wrap(T.footer, W - 2 * left, 16) : [];
  const H = top + tall + (footer.length ? 14 + footer.length * LINE : 0) + 66;
  return page(C, W, H, markAt(C, left, 22)
    + text(left + 40, 42, 15, C.accent, esc(T.eyebrow), 500, label, MONO)
    + text(left, 92, 31, C.ink, spans(C, T.headline.flatMap((line, i) => (i ? [{ t: ' ' }, ...line] : line))), W - 2 * left, `${bold} letter-spacing="-.7"`)
    + sheets(C, at)
    + T.steps.map((step, i) => inside(C, at[i][0], top, inset, inner, size, i + 1, step, made[i])).join('')
    + footer.map((line, i) => text(left, top + tall + 30 + i * LINE, 16, C.soft, esc(line), W - 2 * left)).join(''));
};

// The same steps one under the other, for a phone: each card is as tall as its words.
export const cardsNarrow = (C, F, T) => {
  const W = F.width, left = 16, w = W - 2 * left, inner = w - 28;
  const made = T.steps.map((step) => card(step, step.lines, inner, 17));
  let next = 76 + T.headline.length * 36;
  const at = made.map((c) => {
    const box = [left, next, w, c.tall];
    next += c.tall + 10;
    return box;
  });
  const footer = T.footer ? wrap(T.footer, w, 16) : [];
  const H = next + footer.length * LINE + 80;
  return page(C, W, H, markAt(C, left, 18)
    + text(left + 40, 38, 15, C.accent, esc(T.eyebrow), w - 40, label, MONO)
    + T.headline.map((line, i) => text(left, 88 + i * 36, 30, C.ink, spans(C, line), w, `${bold} letter-spacing="-.7"`)).join('')
    + sheets(C, at)
    + T.steps.map((step, i) => inside(C, left, at[i][1], 14, inner, 17, i + 1, step, made[i])).join('')
    + footer.map((line, i) => text(left, next + 14 + i * LINE, 16, C.soft, esc(line), w)).join(''));
};

// The cover's four words, in pills as wide as they need, over at most `w`.
const pills = (C, list, x, y, w) => {
  let at = x, down = y;
  return list.map((l) => {
    const own = Math.ceil(wide(l.t, 14, true)) + 24;
    if (at + own > x + w) { at = x; down += 36; }
    const drawn = rect(at, down, own, 28, 14, l.you ? C.mould.tag_you : C.mould.tag)
      + text(at + own / 2, down + 19, 14, l.you ? C.accent : C.soft, esc(l.t), own, middle + label);
    at += own + 8;
    return drawn;
  }).join('');
};

// The example card: what the person approves, what they get, and the command that starts it.
const example = (C, E, x, y, w) => {
  const M = C.mould, inner = w - 36, words = inner - 24, tag = Math.ceil(wide(E.tag, 14, true)) + 28;
  const title = wrap(E.title, inner, 19, true);
  let at = y + 58 + title.length * 24;
  let out = rect(x + 18, y + 14, tag, 24, 12, M.you_fill) + text(x + 18 + tag / 2, y + 31, 14, M.you_ink, esc(E.tag), tag, middle + label)
    + title.map((line, i) => text(x + 18, y + 64 + i * 24, 19, M.title, esc(line), inner, bold)).join('');
  for (const [block, ink, fill] of [[E.approve, M.quiet, M.quiet_fill], [E.get, M.get_ink, M.get_fill]]) {
    const shown = fit(block.lines, words, 16), tall = 36 + shown.length * LINE;
    out += rect(x + 18, at, inner, tall, 12, fill)
      + text(x + 30, at + 21, 14, ink, esc(block.label), words, `${bold} letter-spacing=".8"${label}`)
      + shown.map((line, i) => text(x + 30, at + 43 + i * LINE, 16, M.title, esc(line), words)).join('');
    at += tall + 10;
  }
  const tall = at - y + 38;
  return {
    tall,
    drawn: rect(x, y, w, tall, 15, M.card, ' filter="url(#shade)"') + out
      + text(x + 18, at + 21, 16, M.quiet, esc(E.start), 80)
      + rect(x + 100, at + 3, 224, 26, 6, M.quiet_fill)
      + text(x + 212, at + 21, 16, M.code_ink, esc(E.command), 222, ' text-anchor="middle"', MONO),
  };
};

const description = (lines, w) => wrap(lines.join(' '), w, 17).length > lines.length ? wrap(lines.join(' '), w, 17) : lines;

export const cover = (C, F, T) => {
  const W = F.width, left = 24, side = 340, column = W - side - 3 * left;
  const shown = example(C, T.card, W - left - side, 22, side);
  const lines = description(T.description, column);
  const H = Math.max(shown.tall + 22 + 62, 222 + lines.length * 24 + 32 + 74);
  return page(C, W, H, markAt(C, left, 30)
    + text(left + 40, 51, 17, C.ink, esc(T.name), column - 40, bold)
    + text(left, 94, 15, C.accent, esc(T.eyebrow), column, label, MONO)
    + T.headline.map((line, i) => text(left, 142 + i * 44, 40, C.ink, spans(C, line), column, `${bold} letter-spacing="-1.2"`)).join('')
    + lines.map((line, i) => text(left, 222 + i * 24, 17, C.mould.lede, esc(line), column)).join('')
    + pills(C, T.labels, left, 222 + lines.length * 24 + 4, column)
    + shown.drawn);
};

export const coverNarrow = (C, F, T) => {
  const W = F.width, left = 16, column = W - 2 * left, lines = description(T.description, column);
  const under = 202 + lines.length * 24;
  const shown = example(C, T.card, left, under + 80, column);
  const H = under + 80 + shown.tall + 70;
  return page(C, W, H, markAt(C, left, 18)
    + text(left + 40, 39, 17, C.ink, esc(T.name), column - 40, bold)
    + text(left, 80, 15, C.accent, esc(T.eyebrow), column, label, MONO)
    + T.headline.map((line, i) => text(left, 126 + i * 42, 36, C.ink, spans(C, line), column, `${bold} letter-spacing="-1"`)).join('')
    + lines.map((line, i) => text(left, 206 + i * 24, 17, C.mould.lede, esc(line), column)).join('')
    + pills(C, T.labels, left, under + 4, 300)
    + shown.drawn);
};
