// The video kit's HTML: a title card, a diagram step, a terminal window and a checklist, in the palette of
// docs/assets/palette.json. buildHtml(scenes, palette) returns one page; show(i) in it displays scene i, and
// the CSS animations replay each time a scene is shown, except the first scene, which is drawn in full from the
// first frame (no fade from black: a still GIF or poster must show the title). Used by tools/make_videos.mjs.
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

const sky = (C) => {
  const S = C.sky, stop = (o, c, a = 1) => `<stop offset="${o}" stop-color="${c}" stop-opacity="${a}"/>`;
  const radial = (id, rx, ry, inner) => `<radialGradient id="${id}" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1" gradientTransform="translate(640 541) scale(${rx} ${ry})">${inner}</radialGradient>`;
  const stars = [[30, 40], [180, 18], [470, 26], [760, 12], [1010, 34], [1228, 22], [52, 250], [1236, 210], [40, 420], [1200, 390]]
    .map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="1.3" fill="${i % 2 ? S.star : C.ink}"/>`).join('');
  return `<svg class="sky" width="1280" height="541" viewBox="0 0 1280 541"><defs>${radial('sun', 420, 34, stop(0.04, S.sun[0]) + stop(0.16, S.sun[1]) + stop(0.4, S.sun[2], 0.4) + stop(0.8, S.sun[2], 0))}`
    + `${radial('rim', 560, 24, stop(0, C.ink) + stop(0.45, S.rim) + stop(1, S.rim, 0))}</defs><g opacity=".55">${stars}</g>`
    + '<rect y="500" width="1280" height="41" fill="url(#sun)"/><path d="M80 541 Q640 527 1200 541" fill="none" stroke="url(#rim)" stroke-width="2.5"/></svg>';
};

const css = (C) => `
*{box-sizing:border-box;margin:0}
html,body{width:1280px;height:541px;overflow:hidden;background:linear-gradient(180deg,${C.sky.top},${C.sky.middle} 68%,${C.sky.low} 135%);color:${C.ink};
 font-family:"Instrument Sans","DejaVu Sans",system-ui,sans-serif;font-weight:600}
.mono{font-family:"JetBrains Mono","DejaVu Sans Mono",ui-monospace,monospace;font-weight:500}
.sky{position:absolute;left:0;top:0}
.scene{display:none;position:absolute;z-index:1;inset:0;padding:8px 96px 34px;align-items:center;justify-content:center}
.scene.on{display:flex}
.block{width:100%;max-width:1088px;text-align:left}
.eyebrow{font-weight:700;font-size:21px;letter-spacing:.12em;text-transform:uppercase;color:${C.accent}}
.head{font-size:32px;line-height:1.2;margin-top:12px;max-width:1080px}
.fade{opacity:0;animation:in .6s ease forwards}
.still .fade{opacity:1;animation:none}
@keyframes in{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
.title{display:flex;flex-direction:column}
.title h1{font-size:56px;line-height:1.05}
.title p{font-size:24px;color:${C.soft};margin-top:18px;font-weight:500}
.rule{width:80px;height:5px;border-radius:3px;background:${C.accent};margin-top:24px}
.card{margin-top:26px;width:100%;border:2px solid ${C.edge};border-radius:14px;
 background:${C.panel};padding:22px 36px 26px}
.card .label{font-size:20px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:${C.highlight};margin-bottom:10px}
.card .line{font-size:22px;line-height:1.42;color:${C.ink}}
.flow{display:flex;align-items:center;gap:14px;margin-top:32px}
.node{flex:1;text-align:center;padding:30px 18px;border:2px solid ${C.edge};border-radius:14px;font-size:22px;white-space:nowrap}
.arrow{font-size:28px;color:${C.accent}}
.term{margin-top:24px;width:100%;border:2px solid ${C.edge};border-radius:14px;background:${C.deep};overflow:hidden}
.bar{display:flex;align-items:center;gap:12px;padding:9px 18px;background:${C.raised};color:${C.soft};font-size:20px}
.bar i{width:11px;height:11px;border-radius:50%;background:${C.muted};display:inline-block}
.body{padding:18px 32px 20px;font-size:21px;line-height:1.5;white-space:pre-wrap;word-break:break-word;min-height:150px}
.cmd{color:${C.ink}}.cmd b{color:${C.ok}}.out{color:${C.warm};margin-top:10px}
.note{font-size:21px;color:${C.soft};margin-top:16px;font-weight:500}
.list{margin-top:28px;display:flex;flex-direction:column;gap:20px}
.item{display:flex;align-items:center;gap:18px;font-size:24px}
.tick{width:34px;height:34px;border-radius:9px;background:${C.ok};color:${C.on_accent};font-size:22px;
 display:flex;align-items:center;justify-content:center}
`;

const step = (s) => {
  const n = s.n ? `<div class="eyebrow">Step ${s.n} of 6</div>` : '';
  let body = '';
  if (s.card) {
    body = `<div class="card fade" style="animation-delay:.5s"><div class="label">${esc(s.card.label)}</div>` +
      s.card.lines.map((l, i) => `<div class="line mono fade" style="animation-delay:${0.9 + i * 0.6}s">${esc(l)}</div>`).join('') +
      '</div>';
  } else if (s.flow) {
    body = '<div class="flow">' + s.flow.map((f, i) =>
      (i ? `<div class="arrow fade" style="animation-delay:${0.6 + i * 0.7}s">→</div>` : '') +
      `<div class="node fade" style="animation-delay:${0.5 + i * 0.7}s;background:${f.color}">${esc(f.text)}</div>`).join('') + '</div>';
  }
  return `${n}<div class="head fade">${esc(s.head)}</div>${body}`;
};

const terminal = (s) => {
  const rows = s.lines.map((l) => `<div class="cmd fade" style="animation-delay:.8s"><b>$</b> ${esc(l.cmd)}</div>` +
    `<div class="out fade" style="animation-delay:2s">${esc(l.out)}</div>`).join('');
  return `<div class="head fade">${esc(s.head)}</div><div class="term fade" style="animation-delay:.3s">` +
    `<div class="bar"><i></i><i></i><i></i><span>${esc(s.title)}</span></div><div class="body mono">${rows}</div></div>` +
    `<div class="note fade" style="animation-delay:3s">${esc(s.note)}</div>`;
};

const checklist = (s) => `<div class="eyebrow">Step ${s.n} of 6</div><div class="head fade">${esc(s.head)}</div>` +
  '<div class="list">' + s.items.map((t, i) => `<div class="item fade" style="animation-delay:${0.6 + i * 0.8}s">` +
  `<div class="tick">✓</div><span>${esc(t)}</span></div>`).join('') + '</div>';

const title = (s) => `<div class="title"><h1 class="fade">${esc(s.text)}</h1>` +
  `<p class="fade" style="animation-delay:.5s">${esc(s.sub)}</p><div class="rule fade" style="animation-delay:.9s"></div></div>`;

const KINDS = { title, step, terminal, checklist };

export function buildHtml(scenes, C) {
  const html = scenes.map((s, i) => `<section class="scene${i ? '' : ' on still'}" id="s${i}"><div class="block">${KINDS[s.kind](
    s.flow ? { ...s, flow: s.flow.map((f) => ({ ...f, color: C.fill[f.fill] || C.panel })) } : s)}</div></section>`).join('');
  const script = `window.show=(i)=>{document.querySelectorAll('.scene').forEach((e,k)=>{e.classList.remove('on');` +
    `if(k===i){void e.offsetWidth;e.classList.add('on');if(i===0)e.classList.add('still')}})}`;
  return `<!doctype html><html><head><meta charset="utf-8"><style>${css(C)}</style></head><body>${sky(C)}${html}` +
    `<script>${script}</script></body></html>`;
}
