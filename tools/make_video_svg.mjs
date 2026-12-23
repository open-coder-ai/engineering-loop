// The moving picture a page shows for a video: one SVG with real text that holds every scene of
// docs/videos/src/<name>.json as a group and shows them in turn with CSS keyframes inside the file (no script, nothing
// loaded from outside). Drawn with the sky, mark and fonts of docs/assets/mould.mjs, 838 wide and 358 for phones; both
// forms hold the same words. Who asks for reduced motion sees one still list of the steps instead. Gold is the person.
// movingSvg(scenes, palette, narrow) returns the drawing without its styles, for the mould's check, and the styles.
import { ground, mark, MONO, SANS } from '../docs/assets/mould.mjs';

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const FADE = 0.35, LINGER = 2;  // seconds: each fade, and how much longer the last scene stands

const text = (x, y, size, fill, said, w, extra = '') =>
  `<text x="${x}" y="${y}" font-size="${size}" fill="${fill}" data-w="${w}"${extra}>${said}</text>`;
const rect = (x, y, w, h, rx, fill, extra = '') =>
  `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${rx}" fill="${fill}"${extra}/>`;
const bold = ' font-weight="700"', label = ' class="label"';
const mono = ` font-family="${MONO}" xml:space="preserve"`;

// No last row of one word: the word before it comes down to it, when the row above keeps two or more. A row cut inside
// a path or name (after / @ :) stays as it is, as the two parts are one word.
const paired = (rows) => {
  const last = rows.length - 1;
  if (last < 1 || rows[last].trim().includes(' ') || /[/@:]$/.test(rows[last - 1])) return rows;
  const above = rows[last - 1].trim().split(' ');
  if (above.length < 3) return rows;
  const at = rows[last - 1].lastIndexOf(' '), indent = rows[last].length - rows[last].trimStart().length;
  const down = `${' '.repeat(indent)}${rows[last - 1].slice(at + 1)} ${rows[last].trim()}`;
  return [...rows.slice(0, last - 1), rows[last - 1].slice(0, at), down];
};

// Words over as many lines as a box of width w needs; `each` is the usual width of a letter, in font sizes.
const filled = (said, w, size, each) => said.split(' ').reduce((rows, word) => {
  const last = rows.length - 1, joined = `${rows[last]} ${word}`;
  if (last >= 0 && joined.length * size * each <= 0.93 * w) rows[last] = joined;
  else rows.push(word);
  return rows;
}, []);
const wrap = (said, w, size, each = 0.54) => paired(filled(said, w, size, each));

// A title or headline breaks between its sentences first: sentences share a row only when all of each fits there. A
// sentence too long for one row is evened out over the fewest rows it needs.
const titled = (said, w, size) => {
  const fits = (s) => s.length * size * 0.54 <= 0.93 * w;
  const sentences = said.split(/(?<=[.?!]) /).reduce((rows, s) => {
    const last = rows.length - 1;
    if (last >= 0 && fits(`${rows[last]} ${s}`)) rows[last] = `${rows[last]} ${s}`;
    else rows.push(s);
    return rows;
  }, []);
  return sentences.flatMap((s) => {
    if (fits(s)) return [s];
    const rows = filled(s, w, size, 0.54).length;
    let narrowest = w;
    while (narrowest > 100 && filled(s, narrowest - 8, size, 0.54).length === rows) narrowest -= 8;
    return wrap(s, narrowest, size);
  });
};

// Terminal and prompt text: cut after a space or a joint of a path or name (/ @ :), else mid-word; later rows indented.
const cut = (said, w) => said.split('\n').flatMap((row) => {
  const most = Math.floor(0.935 * w / (17 * 0.603)), out = [];  // 0.603: a monospace letter, in font sizes
  let rest = row;
  while (rest.length > most) {
    const joints = ['/', '@', ':'].map((c) => rest.lastIndexOf(c, most - 1) + 1);
    const joint = Math.max(rest.lastIndexOf(' ', most), ...joints);
    const at = joint > most / 3 ? joint : most;
    out.push(rest.slice(0, at).trimEnd());
    rest = `  ${rest.slice(at).trimStart()}`;
  }
  return paired([...out, rest]);
});

const lines = (rows, x, y, step, size, fill, w, extra = '') =>
  rows.map((row, i) => text(x, y + i * step, size, fill, esc(row), w, extra)).join('');

// Each body below a scene's headline: how tall it is, and how it is drawn with its top at y.
const card = (C, F, s) => {
  const M = C.mould, w = F.W - 2 * F.left, pad = F.narrow ? 12 : 18, inner = w - 2 * pad;
  const rows = s.card.lines.flatMap((l) => cut(l, inner));
  const h = 50 + rows.length * 26;
  return { h, draw: (y) => rect(F.left, y, w, h, 13, s.you ? M.you_fill : M.card,
    ` filter="url(#shade)"${s.you ? ` stroke="${C.accent}" stroke-width="2"` : ''}`)
    + text(F.left + pad, y + 28, 14, s.you ? M.you_ink : M.quiet, esc(s.card.label.toUpperCase()), inner, bold + label)
    + lines(rows, F.left + pad, y + 58, 26, 17, M.title, inner, mono) };
};

const flow = (C, F, s) => {
  const M = C.mould, n = s.flow.length, gap = 32, w = F.W - 2 * F.left;
  const one = F.narrow ? w : Math.floor((w - (n - 1) * gap) / n), tall = F.narrow ? 48 : 84;
  const node = (f, x, y) => {
    const you = f.fill === 'you', rows = wrap(f.text, one - 16, 19, 0.6);
    const top = y + tall / 2 + 7 - (rows.length - 1) * 12, middle = `${bold} text-anchor="middle"`;
    return rect(x, y, one, tall, 13, you ? M.you_fill : M.card,
      ` filter="url(#shade)"${you ? ` stroke="${C.accent}" stroke-width="2"` : ''}`)
      + lines(rows, x + Math.floor(one / 2), top, 24, 19, you ? M.you_ink : M.title, one - 8, middle);
  };
  // an arrow points right in a row and down in a stack
  const head = (x, y) => (F.narrow ? `M${x} ${y - 9}v17m-6 -6l6 6l6 -6` : `M${x - 9} ${y}h17m-6 -6l6 6l-6 6`);
  const arrow = (x, y) => `<path d="${head(x, y)}" fill="none" stroke="${C.flow}" stroke-width="2"/>`;
  const placed = (f, i, y) => {
    const down = y + i * (tall + gap), along = F.left + i * (one + gap);
    if (F.narrow) return (i ? arrow(F.W / 2, down - gap / 2) : '') + node(f, F.left, down);
    return (i ? arrow(along - gap / 2, y + tall / 2) : '') + node(f, along, y);
  };
  return { h: F.narrow ? n * tall + (n - 1) * gap : tall, draw: (y) => s.flow.map((f, i) => placed(f, i, y)).join('') };
};

const terminal = (C, F, s) => {
  const w = F.W - 2 * F.left, pad = F.narrow ? 10 : 14, x = F.left + pad;
  // a wide box has room to the right: its rows may run nearly to the edge
  const inner = F.narrow ? w - 2 * pad : w;
  const rows = s.lines.flatMap((l) => [
    ...cut(`$ ${l.cmd}`, inner).map((row) => ({ row, fill: C.ink })),
    ...(l.out ? cut(l.out, inner).map((row) => ({ row, fill: C.soft })) : [])]);
  const box = 52 + rows.length * 23 + 6, title = wrap(s.title, w - 82, 14, 0.6), note = wrap(s.note, w, 17);
  const bar = 16 + title.length * 18, h = box + bar - 34 + 12 + note.length * 23;
  const painted = (row) => (row.startsWith('$ ') ? `<tspan fill="${C.ok}">$</tspan>${esc(row.slice(1))}` : esc(row));
  return { h, draw: (y) => rect(F.left, y, w, box + bar - 34, 13, C.deep, ` stroke="${C.edge}" stroke-width="2"`)
    + [0, 1, 2].map((i) => `<circle cx="${x + 5 + i * 17}" cy="${y + 17}" r="5" fill="${C.muted}"/>`).join('')
    + lines(title, x + 56, y + 22, 18, 14, C.soft, w - 82, label)
    + `<path d="M${F.left} ${y + bar}h${w}" stroke="${C.edge}" stroke-width="2"/>`
    + rows.map((r, i) => text(x, y + bar + 26 + i * 23, 17, r.fill, painted(r.row), inner, mono)).join('')
    + lines(note, F.left, y + box + bar - 34 + 28, 23, 17, C.mould.lede, w) };
};

const checklist = (C, F, s) => {
  const w = F.W - 2 * F.left - 46, items = s.items.map((t) => wrap(t, w, 19));
  return { h: items.reduce((sum, rows) => sum + rows.length * 25 + 18, -18), draw: (y) => {
    let at = y;
    return items.map((rows) => {
      const top = at;
      at += rows.length * 25 + 18;
      return rect(F.left, top, 30, 30, 9, C.ok)
        + `<path d="M${F.left + 8} ${top + 16}l5 5l9 -11" fill="none" stroke="${C.on_accent}" stroke-width="3"/>`
        + lines(rows, F.left + 46, top + 22, 25, 19, C.ink, w);
    }).join('');
  } };
};

const BODY = { card, flow, terminal, checklist };

// The mark and the small gold line: the step's number where the scene has one.
const brow = (C, F, said) => `<g transform="translate(${F.left} 20) scale(${30 / 38})">${mark(C, 0, 0)}</g>`
  + text(F.left + 40, 41, 16, C.accent, esc(said), F.W - F.left - 50, `${label} font-family="${MONO}"`);

const headline = (C, F, said) => {
  const size = F.narrow ? 22 : 28, step = size + 8, rows = titled(said, F.W - 2 * F.left, size);
  return { below: 86 + (rows.length - 1) * step + 24,
    drawn: lines(rows, F.left, 86, step, size, C.ink, F.W - 2 * F.left, bold) };
};

// A title card: large words, their end in gold, and one line under them; it stands in the middle of the picture.
const title = (C, F, s) => {
  if (!s.text.endsWith(s.gold)) throw new Error(`gold is not the end of the title: ${s.text}`);
  const w = F.W - 2 * F.left, size = F.narrow ? 32 : 40, step = size + 10, rows = titled(s.text, w, size);
  const words = s.text.split(' ').length, first = words - s.gold.split(' ').length, sub = wrap(s.sub, w, 19);
  let seen = 0;
  const painted = rows.map((row) => {
    const own = row.split(' '), plain = Math.max(0, Math.min(own.length, first - seen));
    seen += own.length;
    const gold = own.slice(plain).join(' ');
    const tail = gold ? `<tspan fill="${C.accent}">${plain ? ' ' : ''}${esc(gold)}</tspan>` : '';
    return esc(own.slice(0, plain).join(' ')) + tail;
  });
  const look = `${bold} xml:space="preserve"`;
  return { h: rows.length * step + 8 + sub.length * 26, draw: (y) =>
    painted.map((row, i) => text(F.left, y + size + i * step, size, C.ink, row, w, look)).join('')
    + lines(sub, F.left, y + rows.length * step + 28, 26, 19, C.mould.lede, w) };
};

// What stands still for reduced motion: the title and every scene's headline, numbered as the scenes are.
const still = (C, F, scenes) => {
  const first = scenes[0], head = headline(C, F, (first.card || first).text), w = F.W - 2 * F.left - 40;
  const numbered = scenes.some((s) => s.n);
  let at = head.below, out = head.drawn;
  scenes.slice(1).forEach((s, i) => {
    const rows = wrap(s.head, w, 17), n = numbered ? s.n : i + 1;
    out += (n ? text(F.left + 12, at + 17, 17, s.you ? C.accent : C.soft, n, 24, `${bold} text-anchor="middle"`)
      : `<circle cx="${F.left + 12}" cy="${at + 11}" r="3" fill="${C.soft}"/>`)
      + lines(rows, F.left + 40, at + 17, 23, 17, C.ink, w);
    at += rows.length * 23 + 10;
  });
  return { bottom: at - 10, drawn: brow(C, F, first.eyebrow) + out };
};

// The styles: each scene's seconds on one clock, the line at the lower edge and the still form.
const styles = (scenes) => {
  const total = scenes.reduce((sum, s) => sum + s.seconds, 0) + LINGER + FADE;
  const p = (t) => `${+(100 * t / total).toFixed(3)}%`;
  const clock = `${+total.toFixed(2)}s linear infinite`;
  let start = 0;
  const each = scenes.map((s, i) => {
    const end = start + s.seconds + (i === scenes.length - 1 ? LINGER : 0);
    const frames = i === 0
      ? `0%,${p(end - FADE)}{opacity:1}${p(end)},${p(total - FADE)}{opacity:0}100%{opacity:1}`
      : `0%,${p(start)}{opacity:0}${p(start + FADE)},${p(end - FADE)}{opacity:1}${p(end)},100%{opacity:0}`;
    start = end;
    return `.s${i}{animation:k${i} ${clock}}@keyframes k${i}{${frames}}`;
  }).join('');
  return `<style>.sc{opacity:0}.s0{opacity:1}.still{display:none}${each}`
    + `.bar{animation:bar ${clock}}@keyframes bar{from{transform:scaleX(0)}to{transform:scaleX(1)}}`
    + '@media (prefers-reduced-motion:reduce){.sc,.bar{display:none}.still{display:inline}}</style>';
};

export function movingSvg(scenes, C, narrow) {
  const F = narrow ? { W: 358, left: 12, narrow } : { W: 838, left: 24, narrow };
  const first = scenes[0];
  const made = scenes.map((s) => {
    const eyebrow = s.n ? `Step ${s.n} of 6` : first.eyebrow;
    if (s.kind === 'title') return { eyebrow, body: title(C, F, s) };
    const head = headline(C, F, s.head), kind = s.kind !== 'step' ? s.kind : s.card ? 'card' : 'flow';
    return { eyebrow, head, body: BODY[kind](C, F, s) };
  });
  const list = still(C, F, scenes);
  // words stay 70 above the lower edge, clear of the sunrise
  const H = Math.max(list.bottom, ...made.map((m) => (m.head ? m.head.below : 80) + m.body.h)) + 70;
  // a scene with no headline is the title card: it stands in the middle
  const middle = (body) => Math.round((H - 14 - body.h) / 2);
  const drawn = (m) => (m.head ? m.head.drawn + m.body.draw(m.head.below) : m.body.draw(middle(m.body)));
  const groups = made.map((m, i) =>
    `<g class="sc s${i}" data-seconds="${scenes[i].seconds}">${brow(C, F, m.eyebrow)}${drawn(m)}</g>`).join('');
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${F.W}" height="${H}" viewBox="0 0 ${F.W} ${H}" `
    + `font-family="${SANS}">${ground(C, F.W, H)}${groups}<g class="still">${list.drawn}</g>`
    + `${rect(0, H - 3, F.W, 3, 0, C.flow, ' class="bar"')}</svg>`;
  return { svg, style: styles(scenes) };
}
