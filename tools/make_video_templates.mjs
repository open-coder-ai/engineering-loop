// The video kit's HTML: a title card, a diagram step, a terminal window and a checklist, in the palette of
// docs/assets/palette.json. buildHtml(scenes, palette) returns one page; show(i) in it displays scene i, and
// the CSS animations replay each time a scene is shown, except the first scene, which is drawn in full from the
// first frame (no fade from black: a still GIF or poster must show the title). Used by tools/make_videos.mjs.
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

const css = (C) => `
*{box-sizing:border-box;margin:0}
html,body{width:1280px;height:541px;overflow:hidden;background:${C.paper};color:${C.ink};
 font-family:"Instrument Sans","DejaVu Sans",system-ui,sans-serif;font-weight:600}
.mono{font-family:"JetBrains Mono","DejaVu Sans Mono",ui-monospace,monospace;font-weight:500}
.scene{display:none;position:absolute;inset:0;padding:28px 96px;align-items:center;justify-content:center}
.scene.on{display:flex}
.block{width:100%;max-width:1088px;text-align:left}
.eyebrow{font-size:15px;letter-spacing:.12em;text-transform:uppercase;color:${C.accent}}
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
.card .label{font-size:13px;letter-spacing:.1em;text-transform:uppercase;color:${C.highlight};margin-bottom:10px}
.card .line{font-size:22px;line-height:1.6;color:${C.ink}}
.flow{display:flex;align-items:center;gap:14px;margin-top:32px}
.node{flex:1;text-align:center;padding:30px 18px;border:2px solid ${C.edge};border-radius:14px;font-size:22px;white-space:nowrap}
.arrow{font-size:28px;color:${C.accent}}
.term{margin-top:24px;width:100%;border:2px solid ${C.edge};border-radius:14px;background:${C.deep};overflow:hidden}
.bar{display:flex;align-items:center;gap:12px;padding:9px 18px;background:${C.raised};color:${C.soft};font-size:14px}
.bar i{width:11px;height:11px;border-radius:50%;background:${C.muted};display:inline-block}
.body{padding:22px 32px 26px;font-size:21px;line-height:1.6;white-space:pre-wrap;word-break:break-word;min-height:150px}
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
  return `<!doctype html><html><head><meta charset="utf-8"><style>${css(C)}</style></head><body>${html}` +
    `<script>${script}</script></body></html>`;
}
