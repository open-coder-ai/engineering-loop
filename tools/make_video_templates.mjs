// The video kit's HTML: a title card, a diagram step, a terminal window and a checklist, in the look of the README's
// pictures: the sky, mark and fonts of docs/assets/mould.mjs and the colours of docs/assets/palette.json. Gold is the
// person. buildHtml(scenes, palette) returns one page; show(i) in it displays scene i, and the CSS animations replay
// each time a scene is shown, except the first scene, which is drawn in full from the first frame (no fade from black:
// a still GIF or poster must show the title). Used by tools/make_videos.mjs.
import { ground, mark, MONO, SANS } from '../docs/assets/mould.mjs';

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

// The mould's ground stands lower than the frame: its sunrise stays under all words, and its bright rim leaves the
// frame at the bottom before it reaches a side.
const sky = (C) => `<svg class="sky" width="1280" height="541" viewBox="0 0 1280 541">${ground(C, 1280, 576)}</svg>`;

// Every scene keeps its mark this far under the top of the frame, and its last words above the sunrise.
const ABOVE = 36, BELOW = 503;

const css = (C) => {
  const M = C.mould;
  return `
*{box-sizing:border-box;margin:0}
html,body{width:1280px;height:541px;overflow:hidden;background:${C.sky.top};color:${C.ink};font-family:${SANS}}
.mono{font-family:${MONO}}
.sky{position:absolute;left:0;top:0}
.scene{display:none;position:absolute;z-index:1;inset:0;padding:${ABOVE}px 96px ${541 - BELOW}px;align-items:center;justify-content:center}
.scene.on{display:flex}
.block{width:100%;max-width:1088px;text-align:left}
.brow{display:flex;align-items:center;gap:12px;font-size:21px;color:${C.accent}}
.head{font-size:34px;font-weight:700;letter-spacing:-.6px;line-height:1.2;margin-top:8px;max-width:1080px}
.fade{opacity:0;animation:in .6s ease forwards}
.still .fade{opacity:1;animation:none}
@keyframes in{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
.title h1{font-size:56px;font-weight:700;letter-spacing:-1.6px;line-height:1.1;margin-top:22px}
.title h1 b{color:${C.accent}}
.title p{font-size:25px;color:${M.lede};margin-top:18px}
.card{margin-top:14px;width:100%;border:2px solid ${M.card};border-radius:17px;background:${M.card};color:${M.title};
 padding:12px 36px 14px;box-shadow:0 10px 28px ${M.shade}73}
.card.person{background:${M.you_fill};border-color:${C.accent}}
.card .label{font-size:20px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:${M.quiet};margin-bottom:6px}
.card.person .label{color:${M.you_ink}}
.card .line{font-size:22px;line-height:1.25}
.flow{display:flex;align-items:center;gap:14px;margin-top:32px}
.node{flex:1;text-align:center;padding:30px 18px;border:2px solid ${M.card};border-radius:17px;background:${M.card};
 color:${M.title};font-size:23px;font-weight:700;white-space:nowrap;box-shadow:0 10px 28px ${M.shade}73}
.node.person{background:${M.you_fill};border-color:${C.accent};color:${M.you_ink}}
.arrow{font-size:28px;color:${C.flow}}
.term{margin-top:14px;width:100%;border:2px solid ${C.edge};border-radius:17px;background:${C.deep};overflow:hidden}
.bar{display:flex;align-items:center;gap:12px;padding:6px 18px;background:${C.raised};color:${C.soft};font-size:20px}
.bar i{width:11px;height:11px;border-radius:50%;background:${C.muted};display:inline-block}
.body{padding:12px 32px 14px;font-size:21px;line-height:1.25;white-space:pre-wrap;word-break:break-word;min-height:150px}
.cmd{color:${C.ink}}.cmd b{color:${C.ok}}.out{color:${C.soft};margin-top:10px}
.note{font-size:21px;color:${C.soft};margin-top:10px}
.list{margin-top:28px;display:flex;flex-direction:column;gap:20px}
.item{display:flex;align-items:center;gap:18px;font-size:24px}
.tick{width:34px;height:34px;border-radius:9px;background:${C.ok};color:${C.on_accent};font-size:22px;
 display:flex;align-items:center;justify-content:center}
`;
};

// The mould's heading line: the mark and one small gold line.
const brow = (C, line) => `<div class="brow fade"><svg width="38" height="38" viewBox="0 0 38 38">${mark(C, 0, 0)}</svg>`
  + `<span class="mono">${esc(line)}</span></div>`;

const step = (s, C) => {
  let body = '';
  if (s.card) {
    body = `<div class="card fade${s.you ? ' person' : ''}" style="animation-delay:.5s"><div class="label">${esc(s.card.label)}</div>` +
      s.card.lines.map((l, i) => `<div class="line mono fade" style="animation-delay:${0.9 + i * 0.6}s">${esc(l)}</div>`).join('') +
      '</div>';
  } else if (s.flow) {
    body = '<div class="flow">' + s.flow.map((f, i) =>
      (i ? `<div class="arrow fade" style="animation-delay:${0.6 + i * 0.7}s">→</div>` : '') +
      `<div class="node fade${f.fill === 'you' ? ' person' : ''}" style="animation-delay:${0.5 + i * 0.7}s">${esc(f.text)}</div>`).join('') + '</div>';
  }
  return `${brow(C, s.eyebrow)}<div class="head fade">${esc(s.head)}</div>${body}`;
};

const terminal = (s, C) => {
  const rows = s.lines.map((l) => `<div class="cmd fade" style="animation-delay:.8s"><b>$</b> ${esc(l.cmd)}</div>` +
    `<div class="out fade" style="animation-delay:2s">${esc(l.out)}</div>`).join('');
  return `${brow(C, s.eyebrow)}<div class="head fade">${esc(s.head)}</div><div class="term fade" style="animation-delay:.3s">` +
    `<div class="bar"><i></i><i></i><i></i><span>${esc(s.title)}</span></div><div class="body mono">${rows}</div></div>` +
    `<div class="note fade" style="animation-delay:3s">${esc(s.note)}</div>`;
};

const checklist = (s, C) => `${brow(C, s.eyebrow)}<div class="head fade">${esc(s.head)}</div>` +
  '<div class="list">' + s.items.map((t, i) => `<div class="item fade" style="animation-delay:${0.6 + i * 0.8}s">` +
  `<div class="tick">✓</div><span>${esc(t)}</span></div>`).join('') + '</div>';

// A title card's last words are gold, as on the README's pictures: `gold` is the end of `text`.
const title = (s, C) => {
  if (!s.text.endsWith(s.gold)) throw new Error(`gold is not the end of the title: ${s.text}`);
  return `<div class="title">${brow(C, s.eyebrow)}<h1 class="fade">${esc(s.text.slice(0, -s.gold.length))}<b>${esc(s.gold)}</b></h1>` +
    `<p class="fade" style="animation-delay:.5s">${esc(s.sub)}</p></div>`;
};

const KINDS = { title, step, terminal, checklist };

// A numbered scene says its step; any other carries the title card's small line.
const line = (s, first) => (s.n ? `Step ${s.n} of 6` : first.eyebrow);

// The card a page shows in place of a video: the title card's words (or its "card" words, where the page's picture
// beside it already says the title), how long the video is and a play sign. It is one
// SVG with real text, held to the same check as the README's pictures; the page that shows it links it to the mp4.
export function cardHtml(scenes, C) {
  const W = 838, H = 236, first = scenes[0], seconds = Math.floor(scenes.reduce((sum, s) => sum + s.seconds, 0));
  const said = first.card || first;
  if (!said.text.endsWith(said.gold)) throw new Error(`gold is not the end of the title: ${said.text}`);
  const text = (x, y, size, fill, said, w, extra = '', family = SANS) =>
    `<text x="${x}" y="${y}" font-family="${family}" font-size="${size}" fill="${fill}" data-w="${w}"${extra}>${said}</text>`;
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><style>body{margin:0}svg{display:block}</style></head><body>`
    + `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${ground(C, W, H)}`
    + `<g transform="translate(32 24) scale(.79)">${mark(C, 0, 0)}</g>`
    + text(72, 45, 16, C.accent, esc(first.eyebrow), 400, ' class="label"', MONO)
    + text(32, 102, 32, C.ink, `${esc(said.text.slice(0, -said.gold.length))}<tspan fill="${C.accent}">${esc(said.gold)}</tspan>`,
      W - 64, ' font-weight="700" letter-spacing="-.7" xml:space="preserve"')
    + `<circle cx="51" cy="142" r="19" fill="${C.ink}"/><path d="M45 132 L62 142 L45 152 Z" fill="${C.sky.top}"/>`
    + text(82, 148, 18, C.ink, `Watch, ${seconds} seconds`, 300, ' font-weight="700"')
    + '</svg></body></html>';
}

export function buildHtml(scenes, C) {
  const html = scenes.map((s, i) => `<section class="scene${i ? '' : ' on still'}" id="s${i}"><div class="block">${KINDS[s.kind](
    { ...s, eyebrow: line(s, scenes[0]) }, C)}</div></section>`).join('');
  const script = `window.show=(i)=>{document.querySelectorAll('.scene').forEach((e,k)=>{e.classList.remove('on');` +
    `if(k===i){void e.offsetWidth;e.classList.add('on');if(i===0)e.classList.add('still')}})};` +
    // the recorder checks each scene: room above the mark, no words under the sunrise, none cut at the sides
    `window.fits=()=>[...document.querySelectorAll('.scene')].flatMap((e,k)=>{e.classList.add('on');` +
    `const b=e.querySelector('.block').getBoundingClientRect();if(k)e.classList.remove('on');` +
    `return b.top<${ABOVE}||b.bottom>${BELOW}||b.right>1272?['scene '+k+' is '+Math.round(b.top)+'..'+Math.round(b.bottom)]:[]})`;
  return `<!doctype html><html><head><meta charset="utf-8"><style>${css(C)}</style></head><body>${sky(C)}${html}` +
    `<script>${script}</script></body></html>`;
}
