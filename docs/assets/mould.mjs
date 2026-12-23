// The README's pictures from one mould: the covers' night sky, mark, type and white cards. engineering-loop.mjs calls
// these with a figure's JSON and palette.json (the cards' colours are its "mould") and writes the <svg> as it is: real
// text, drawn one unit a pixel in GitHub's column (838 px wide, 358 on a 390 px phone), every box and word on a whole
// pixel. A wide form ("cover", "cards") and a narrow one for phones ("cover-narrow", "cards-narrow") share their words.
// Every text carries the width of its box (data-w), and the page throws when a text leaves less than 6 % of it spare,
// is shown too small, stands off the pixel grid or leaves the picture. Nothing is loaded from outside.
export const SANS = 'Arial,Helvetica Neue,Helvetica,sans-serif';
export const MONO = 'ui-monospace,SFMono-Regular,Menlo,Consolas,DejaVu Sans Mono,monospace';
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');
const STARS = [[4, 12], [9, 28], [13, 5], [19, 21], [26, 9], [31, 30], [38, 3], [44, 17], [53, 7], [58, 25], [64, 10], [71, 32], [76, 4],
  [82, 20], [89, 7], [95, 27], [2, 49], [48, 41], [56, 54], [61, 45], [97, 50], [52, 70], [1, 73], [98, 70]];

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

// GitHub's column shows a picture at most 838 px wide. There, or at its own width when that is less, a label is at
// least 14 px and every other word at least 17 px; no box is filled beyond 94 %.
export const CHECK = `(() => {
  const { width: W, height: H } = document.querySelector('svg').viewBox.baseVal, bad = [], rim = H - 42;
  const shown = Math.min(838, W) / W;
  ${STARFREE};
  document.querySelectorAll('rect[filter]').forEach((r) => {
    const b = r.getBBox();
    if (b.y + b.height > rim - 8) bad.push('a card reaches the sunrise: ' + Math.round(b.y + b.height) + '>' + (rim - 8));
  });
  document.querySelectorAll('rect,text').forEach((e) => {
    for (const name of ['x', 'y', 'width', 'height', 'font-size']) {
      if (e.hasAttribute(name) && !Number.isInteger(+e.getAttribute(name))) bad.push('off the pixel grid: ' + name + ' ' + e.getAttribute(name));
    }
  });
  document.querySelectorAll('text').forEach((t) => {
    const b = t.getBBox(), wide = t.getComputedTextLength(), least = t.classList.contains('label') ? 14 : 17;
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

// About how wide a line of Arial is: enough to choose where to break it and how wide a pill is; the page measures it.
const wide = (s, size, heavy) => [...s].reduce((sum, c) => sum + (/[ijl.,:;'|!]/.test(c) ? 0.26
  : /[ftr ()-]/.test(c) ? 0.32 : /[mwMW]/.test(c) ? 0.85 : /[A-Z]/.test(c) ? 0.69 : 0.56), 0) * size * (heavy ? 1.08 : 1);
const even = (n) => 2 * Math.ceil(n / 2);

// Words run over as many lines as a box of width `w` needs.
const wrap = (words, w, size, heavy = false) => words.split(' ').reduce((rows, word) => {
  const last = rows[rows.length - 1];
  if (last && wide(`${last} ${word}`, size, heavy) <= 0.93 * w) rows[rows.length - 1] = `${last} ${word}`;
  else rows.push(word);
  return rows;
}, []);

// The given lines when each fits, else their words run anew.
const fit = (lines, w, size) => (lines.every((line) => wide(line, size) <= 0.93 * w) ? lines : wrap(lines.join(' '), w, size));

const [READ, TITLE, LABEL, GOLD] = [17, 19, 14, 16]; // reading text, a title, a label, the small gold line
const LINE = 23; // from one line of reading text to the next
const NAME = 24; // from one line of a title to the next

const markAt = (C, x, y) => `<g transform="translate(${x} ${y}) scale(${30 / 38})">${mark(C, 0, 0)}</g>`;

// A card's number and who does the step: gold is the person.
const badge = (C, x, y, n, step) => {
  const M = C.mould, ink = step.you ? M.you_ink : M.quiet, fill = step.you ? M.you_fill : M.quiet_fill, w = step.you ? 50 : 72;
  return `<circle cx="${x + 13}" cy="${y}" r="13" fill="${fill}"/>` + text(x + 13, y + 5, LABEL, ink, n, 22, middle + label)
    + rect(x + 31, y - 13, w, 26, 13, fill) + text(x + 31 + w / 2, y + 5, LABEL, ink, step.you ? 'You' : 'Agents', w, middle + label);
};

// The cards of a picture: every shadow first, then every white card, so that no shadow falls on a neighbour.
const sheets = (C, boxes) => boxes.map(([x, y, w, h]) => rect(x, y, w, h, 13, C.mould.card, ' filter="url(#shade)"')).join('')
  + boxes.map(([x, y, w, h]) => rect(x, y, w, h, 13, C.mould.card)).join('');

// One step's card: what stands in it, and how tall that makes it. Its lines are broken by sense, in the JSON.
const card = (step, rows, inner) => {
  const names = wrap(step.name, inner, TITLE, true);
  return { names, rows, tall: 50 + names.length * NAME + 8 + rows.length * LINE + 14 };
};
const inside = (C, x, y, inset, inner, n, step, c) => badge(C, x + inset, y + 26, n, step)
  + c.names.map((line, i) => text(x + inset, y + 68 + i * NAME, TITLE, C.mould.title, esc(line), inner, bold)).join('')
  + c.rows.map((line, i) => text(x + inset, y + 68 + (c.names.length - 1) * NAME + 28 + i * LINE, READ, C.mould.text, esc(line), inner)).join('');

// A footer's box in the last row's free place: no number and no shadow, a dark ground with a thin line.
const aside = (C, [x, y, w, h], said, inset) => {
  const inner = w - 2 * inset, rows = wrap(said, inner, READ), top = y + Math.round((h - rows.length * LINE) / 2) + READ;
  return rect(x, y, w, h, 13, C.mould.tag, ` stroke="${C.sky.mark_line}" stroke-width="1"`)
    + rows.map((line, i) => text(x + inset, top + i * LINE, READ, C.ink, esc(line), inner)).join('');
};

// The steps of one path, three to a row. A footer takes the last row's free place, else it stands below the cards.
export const cards = (C, F, T) => {
  const W = F.width, left = 16, gap = 8, inset = 12, w = Math.floor((W - 2 * left - 2 * gap) / 3), inner = w - 2 * inset;
  const made = T.steps.map((step) => card(step, step.wide || step.lines, inner));
  let next = 116;
  const at = [];
  for (let row = 0; row < made.length; row += 3) {
    const tall = Math.max(...made.slice(row, row + 3).map((c) => c.tall));
    made.slice(row, row + 3).forEach((c, i) => at.push([left + i * (w + gap), next, w, tall]));
    next += tall + gap;
  }
  const n = made.length, free = T.footer && n % 3 ? [left + (n % 3) * (w + gap), at[n - 1][1], w, at[n - 1][3]] : null;
  const footer = T.footer && !free ? wrap(T.footer, W - 2 * left, READ) : [];
  const H = next + (footer.length ? 12 + footer.length * LINE : 0) + 66;
  return page(C, W, H, markAt(C, left, 20)
    + text(left + 40, 41, GOLD, C.accent, esc(T.eyebrow), 500, label, MONO)
    + text(left, 92, 32, C.ink, spans(C, T.headline.flatMap((line, i) => (i ? [{ t: ' ' }, ...line] : line))), W - 2 * left, bold)
    + sheets(C, at)
    + T.steps.map((step, i) => inside(C, at[i][0], at[i][1], inset, inner, i + 1, step, made[i])).join('')
    + (free ? aside(C, free, T.footer, inset) : '')
    + footer.map((line, i) => text(left, next + 22 + i * LINE, READ, C.mould.lede, esc(line), W - 2 * left)).join(''));
};

// The same steps one under the other, for a phone: each card is as tall as its words.
export const cardsNarrow = (C, F, T) => {
  const W = F.width, left = 12, w = W - 2 * left, inset = 14, inner = w - 2 * inset;
  const made = T.steps.map((step) => card(step, fit(step.lines, inner, READ), inner));
  let next = 76 + T.headline.length * 36;
  const at = made.map((c) => {
    const box = [left, next, w, c.tall];
    next += c.tall + 10;
    return box;
  });
  const footer = T.footer ? wrap(T.footer, w, READ) : [];
  const H = next + footer.length * LINE + 80;
  return page(C, W, H, markAt(C, left, 18)
    + text(left + 40, 39, GOLD, C.accent, esc(T.eyebrow), w - 40, label, MONO)
    + T.headline.map((line, i) => text(left, 90 + i * 36, 30, C.ink, spans(C, line), w, bold)).join('')
    + sheets(C, at)
    + T.steps.map((step, i) => inside(C, left, at[i][1], inset, inner, i + 1, step, made[i])).join('')
    + footer.map((line, i) => text(left, next + 16 + i * LINE, READ, C.mould.lede, esc(line), w)).join(''));
};

// The cover's four words in pills: one row where they fit in `w`, else two a row.
const pills = (C, list, x, y, w) => {
  const own = list.map((l) => even(wide(l.t, LABEL, true)) + 22);
  const oneRow = own.reduce((sum, one) => sum + one + 8, -8) <= w;
  let at = x, down = y;
  return list.map((l, i) => {
    if (!oneRow && i && i % 2 === 0) { at = x; down += 38; }
    const drawn = rect(at, down, own[i], 30, 15, l.you ? C.mould.tag_you : C.mould.tag)
      + text(at + own[i] / 2, down + 20, LABEL, l.you ? C.accent : C.ink, esc(l.t), own[i], middle + label);
    at += own[i] + 8;
    return drawn;
  }).join('');
};

// The example card: what the person approves, what they get, and the command that starts it.
const example = (C, E, x, y, w) => {
  const M = C.mould, inner = w - 32, words = inner - 24, tag = even(wide(E.tag, LABEL, true)) + 28;
  const title = wrap(E.title, inner, TITLE, true);
  let at = y + 60 + title.length * NAME;
  let out = rect(x + 16, y + 14, tag, 26, 13, M.you_fill) + text(x + 16 + tag / 2, y + 32, LABEL, M.you_ink, esc(E.tag), tag, middle + label)
    + title.map((line, i) => text(x + 16, y + 68 + i * NAME, TITLE, M.title, esc(line), inner, bold)).join('');
  for (const [block, ink, fill] of [[E.approve, M.quiet, M.quiet_fill], [E.get, M.get_ink, M.get_fill]]) {
    const shown = fit(block.lines, words, READ), tall = 38 + shown.length * LINE;
    out += rect(x + 16, at, inner, tall, 12, fill)
      + text(x + 28, at + 23, LABEL, ink, esc(block.label), words, `${bold}${label}`)
      + shown.map((line, i) => text(x + 28, at + 47 + i * LINE, READ, M.title, esc(line), words)).join('');
    at += tall + 10;
  }
  const tall = at - y + 74;
  return {
    tall,
    drawn: rect(x, y, w, tall, 15, M.card, ' filter="url(#shade)"') + out
      + text(x + 16, at + 16, READ, M.title, esc(E.start), inner)
      + rect(x + 16, at + 28, inner, 34, 7, M.quiet_fill)
      + text(x + 28, at + 51, READ, M.code_ink, esc(E.command), words, '', MONO),
  };
};

const description = (lines, w) => fit(lines, w, READ);

export const cover = (C, F, T) => {
  const W = F.width, left = 24, side = 332, column = W - side - 3 * left + 8;
  const shown = example(C, T.card, W - 16 - side, 20, side);
  const lines = description(T.description, column);
  const under = 214 + lines.length * LINE;
  const H = Math.max(shown.tall + 20 + 62, under + 70 + 74);
  return page(C, W, H, markAt(C, left, 28)
    + text(left + 40, 50, TITLE, C.ink, esc(T.name), column - 40, bold)
    + text(left, 92, GOLD, C.accent, esc(T.eyebrow), column, label, MONO)
    + T.headline.map((line, i) => text(left, 140 + i * 44, 40, C.ink, spans(C, line), column, bold)).join('')
    + lines.map((line, i) => text(left, 222 + i * LINE, READ, C.mould.lede, esc(line), column)).join('')
    + pills(C, T.labels, left, under + 2, column)
    + shown.drawn);
};

export const coverNarrow = (C, F, T) => {
  const W = F.width, left = 12, column = W - 2 * left, lines = description(T.description, column);
  const under = 196 + lines.length * LINE;
  const shown = example(C, T.card, left, under + 82, column);
  const H = under + 82 + shown.tall + 70;
  return page(C, W, H, markAt(C, left, 18)
    + text(left + 38, 40, TITLE - 1, C.ink, esc(T.name), column - 38, bold)
    + text(left, 82, GOLD, C.accent, esc(T.eyebrow), column, label, MONO)
    + T.headline.map((line, i) => text(left, 126 + i * 42, 36, C.ink, spans(C, line), column, bold)).join('')
    + lines.map((line, i) => text(left, 204 + i * LINE, READ, C.mould.lede, esc(line), column)).join('')
    + pills(C, T.labels, left, under + 2, 300)
    + shown.drawn);
};
