// The README's pictures from one mould: the covers' night sky, mark, type and white cards. engineering-loop.mjs calls
// these with a figure's JSON and palette.json (the cards' colours are its "mould"). A wide form ("cover", "cards") and a narrow one for phones
// ("cover-narrow", "cards-narrow") share their words. Every text carries the width it may use (data-w), and the page
// throws when a text is wider or leaves the picture. Nothing is loaded from outside.
export const SANS = 'Arial,Helvetica Neue,Helvetica,sans-serif';
export const MONO = 'ui-monospace,SFMono-Regular,Menlo,Consolas,DejaVu Sans Mono,monospace';
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');
const STARS = [[4, 12], [9, 28], [13, 5], [19, 21], [26, 9], [31, 30], [38, 3], [44, 17], [53, 7], [58, 25], [64, 10], [71, 32], [76, 4],
  [82, 20], [89, 7], [95, 27], [2, 49], [48, 41], [56, 54], [61, 45], [97, 50], [52, 70], [1, 73], [98, 70]];

const CHECK = `(() => {
  const { width: W, height: H } = document.querySelector('svg').viewBox.baseVal, bad = [], rim = H - 42;
  document.querySelectorAll('rect[filter]').forEach((r) => {
    const b = r.getBBox();
    if (b.y + b.height > rim - 8) bad.push('a card reaches the sunrise: ' + Math.round(b.y + b.height) + '>' + (rim - 8));
  });
  document.querySelectorAll('text').forEach((t) => {
    const b = t.getBBox(), wide = t.getComputedTextLength();
    if (b.y + b.height > rim - 30) bad.push('text reaches the sunrise: ' + t.textContent);
    if (!t.dataset.w) bad.push('no width given: ' + t.textContent);
    else if (wide > +t.dataset.w + 0.5) bad.push('text wider than its box: ' + t.textContent + ' ' + Math.round(wide) + '>' + t.dataset.w);
    if (b.x < 0 || b.x + b.width > W) bad.push('text outside the picture: ' + t.textContent);
  });
  if (bad.length) throw new Error(bad.join('; '));
})()`;

const text = (x, y, size, fill, s, w, extra = '', family = SANS) =>
  `<text x="${x}" y="${y}" font-family="${family}" font-size="${size}" fill="${fill}" data-w="${w}"${extra}>${s}</text>`;
const bold = ' font-weight="700"';
const middle = ' font-weight="700" text-anchor="middle"';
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
    + `<g opacity=".55">${STARS.map(([x, y], i) => `<circle cx="${(x * W / 100).toFixed(1)}" cy="${(y * H / 100).toFixed(1)}" r="1" fill="${i % 2 ? S.star : C.ink}"/>`).join('')}</g>`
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

// A card's number and who does the step: gold is the person.
const badge = (C, x, y, n, step) => {
  const M = C.mould, ink = step.you ? M.you_ink : M.quiet, fill = step.you ? M.you_fill : M.quiet_fill, w = step.you ? 58 : 82;
  return `<circle cx="${x + 15}" cy="${y}" r="15" fill="${fill}"/>` + text(x + 15, y + 6, 17, ink, n, 24, middle)
    + rect(x + 38, y - 14, w, 28, 14, fill) + text(x + 38 + w / 2, y + 5.5, 15.5, ink, step.you ? 'You' : 'Agents', w - 8, middle);
};

// The cards of a picture: every shadow first, then every white card, so that no shadow falls on a neighbour.
const sheets = (C, boxes) => boxes.map(([x, y, w, h]) => rect(x, y, w, h, 17, C.mould.card, ' filter="url(#shade)"')).join('')
  + boxes.map(([x, y, w, h]) => rect(x, y, w, h, 17, C.mould.card)).join('');

// Words run over lines of at most `most` characters; the page still measures each line.
const wrap = (words, most) => words.split(' ').reduce((rows, word) => {
  const last = rows[rows.length - 1];
  if (last && `${last} ${word}`.length <= most) rows[rows.length - 1] = `${last} ${word}`;
  else rows.push(word);
  return rows;
}, []);

const INSET = 18; // a card's words keep this much from both its sides

// The steps of one path, side by side, with the cover's left and right edge.
export const cards = (C, F, T) => {
  const W = F.width, H = F.height, n = T.steps.length, gap = 12, left = 64, w = (W - 2 * left - gap * (n - 1)) / n;
  const at = T.steps.map((step, i) => [left + i * (w + gap), 164, w, 184]);
  return page(C, W, H, mark(C, left, 34)
    + text(left + 50, 59, 18, C.accent, esc(T.eyebrow), 500, '', MONO)
    + text(left, 130, 44, C.ink, spans(C, T.headline.flatMap((line, i) => (i ? [{ t: ' ' }, ...line] : line))), W - 2 * left, `${bold} letter-spacing="-1.2"`)
    + sheets(C, at)
    + T.steps.map((step, i) => {
      const [x, y] = at[i];
      return badge(C, x + INSET, y + 36, i + 1, step)
        + text(x + INSET, y + 93, 22.5, C.mould.title, esc(step.name), w - 2 * INSET, `${bold} letter-spacing="-.6"`)
        + step.lines.map((line, j) => text(x + INSET, y + 127 + j * 27, 18, C.mould.text, esc(line), w - 2 * INSET)).join('');
    }).join('')
    + (T.footer ? text(left, 384, 19, C.soft, esc(T.footer), W - 2 * left) : ''));
};

// The same steps one under the other, for a phone: each card is as tall as its words.
export const cardsNarrow = (C, F, T) => {
  const W = F.width, left = 24, w = W - 2 * left;
  const rows = T.steps.map((step) => wrap(step.lines.join(' '), 44));
  let next = 92 + T.headline.length * 38;
  const at = rows.map((lines) => {
    const box = [left, next, w, 93 + lines.length * 23];
    next += box[3] + 12;
    return box;
  });
  const footer = T.footer ? wrap(T.footer, 46) : [];
  const H = next + footer.length * 22 + 100;
  return page(C, W, H, mark(C, left, 22)
    + text(left + 50, 47, 16, C.accent, esc(T.eyebrow), w - 50, '', MONO)
    + T.headline.map((line, i) => text(left, 104 + i * 38, 32, C.ink, spans(C, line), w, `${bold} letter-spacing="-.8"`)).join('')
    + sheets(C, at)
    + T.steps.map((step, i) => {
      const [x, y] = at[i];
      return badge(C, x + INSET, y + 29, i + 1, step)
        + text(x + INSET, y + 72, 22, C.mould.title, esc(step.name), w - 2 * INSET, `${bold} letter-spacing="-.5"`)
        + rows[i].map((line, j) => text(x + INSET, y + 98 + j * 23, 17.5, C.mould.text, esc(line), w - 2 * INSET)).join('');
    }).join('')
    + footer.map((line, i) => text(left, next + 14 + i * 22, 15.5, C.soft, esc(line), w)).join(''));
};

const labels = (C, list, x, y, columns) => list.map((l, i) => {
  const w = 134, at = x + (i % columns) * (w + 12), down = y + Math.floor(i / columns) * 44;
  return rect(at, down, w, 34, 17, l.you ? C.mould.tag_you : C.mould.tag)
    + text(at + w / 2, down + 23, 17.5, l.you ? C.accent : C.soft, esc(l.t), w - 12, middle);
}).join('');

// The example card: what the person approves, what they get, and the command that starts it.
const example = (C, E, x, y, w, lines) => {
  const M = C.mould, inner = w - 52;
  let at = y + 104, out = rect(x + 26, y + 24, 150, 28, 14, M.you_fill)
    + text(x + 101, y + 43, 16, M.you_ink, esc(E.tag), 138, middle)
    + text(x + 26, y + 86, 26, M.title, esc(E.title), inner, `${bold} letter-spacing="-.5"`);
  for (const [block, ink, fill] of [[E.approve, M.quiet, M.quiet_fill], [E.get, M.get_ink, M.get_fill]]) {
    const shown = lines(block);
    const tall = 56 + shown.length * 22;
    out += rect(x + 26, at, inner, tall, 14, fill)
      + text(x + 44, at + 27, 15.5, ink, esc(block.label), inner - 36, `${bold} letter-spacing="1"`)
      + shown.map((line, i) => text(x + 44, at + 54 + i * 22, 18, M.title, esc(line), inner - 30)).join('');
    at += tall + 12;
  }
  const height = at - y + 52;
  return rect(x, y, w, height, 19, M.card, ' filter="url(#shade)"') + out
    + text(x + 26, at + 25, 17, M.quiet, esc(E.start), 84)
    + rect(x + 116, at + 6, 224, 28, 6, M.quiet_fill)
    + text(x + 228, at + 25, 16, M.code_ink, esc(E.command), 214, ' text-anchor="middle"', MONO);
};

export const cover = (C, F, T) => {
  const W = F.width, H = F.height;
  return page(C, W, H, mark(C, 64, 44)
    + text(114, 71, 23, C.ink, esc(T.name), 600, `${bold} letter-spacing="-.5"`)
    + text(64, 122, 18, C.accent, esc(T.eyebrow), 600, '', MONO)
    + T.headline.map((line, i) => text(64, 180 + i * 58, 54, C.ink, spans(C, line), 660, `${bold} letter-spacing="-1.6"`)).join('')
    + T.description.map((line, i) => text(64, 276 + i * 27, 21.5, C.mould.lede, esc(line), 660)).join('')
    + labels(C, T.labels, 64, 324, 4)
    + example(C, T.card, 764, 40, 452, (block) => [block.lines.join(' ')]));
};

export const coverNarrow = (C, F, T) => {
  const W = F.width, H = F.height;
  return page(C, W, H, mark(C, 24, 24)
    + text(74, 50, 20, C.ink, esc(T.name), W - 98, `${bold} letter-spacing="-.5"`)
    + text(24, 98, 15, C.accent, esc(T.eyebrow), W - 48, '', MONO)
    + T.headline.map((line, i) => text(24, 146 + i * 46, 42, C.ink, spans(C, line), W - 48, `${bold} letter-spacing="-1.2"`)).join('')
    + T.description.map((line, i) => text(24, 234 + i * 24, 17, C.mould.lede, esc(line), W - 48)).join('')
    + labels(C, T.labels, 24, 278, 2)
    + example(C, T.card, 24, 382, W - 48, (block) => block.lines));
};
