// The video kit's HTML: a title card, a diagram step, a terminal window and a checklist, in the palette of
// docs/assets/palette.json. buildHtml(scenes, palette) returns one page; show(i) in it displays scene i, and
// the CSS animations replay each time a scene is shown. Used by tools/make_videos.mjs.
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

const css = (C) => `
*{box-sizing:border-box;margin:0}
html,body{width:1280px;height:720px;overflow:hidden;background:${C.paper};color:${C.ink};
 font-family:"Instrument Sans","DejaVu Sans",system-ui,sans-serif;font-weight:600}
.mono{font-family:"JetBrains Mono","DejaVu Sans Mono",ui-monospace,monospace;font-weight:500}
.scene{display:none;position:absolute;inset:0;padding:64px 80px}
.scene.on{display:block}
.eyebrow{font-size:26px;letter-spacing:.12em;text-transform:uppercase;color:${C.accent}}
.head{font-size:62px;line-height:1.12;margin-top:18px;max-width:1100px}
.fade{opacity:0;animation:in .6s ease forwards}
@keyframes in{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
.title{display:flex;flex-direction:column;justify-content:center;height:100%}
.title h1{font-size:110px;line-height:1.05}
.title p{font-size:46px;color:${C.soft};margin-top:28px;font-weight:500}
.rule{width:140px;height:8px;border-radius:4px;background:${C.accent};margin-top:36px}
.card{margin-top:56px;max-width:980px;border:3px solid ${C.edge};border-radius:22px;background:${C.panel};
 padding:30px 40px 34px}
.card .label{font-size:24px;letter-spacing:.1em;text-transform:uppercase;color:${C.highlight};margin-bottom:18px}
.card .line{font-size:44px;line-height:1.35;color:${C.ink}}
.flow{display:flex;align-items:center;gap:18px;margin-top:80px}
.node{padding:30px 28px;border:3px solid ${C.edge};border-radius:22px;font-size:40px;white-space:nowrap}
.arrow{font-size:52px;color:${C.accent}}
.term{margin-top:40px;border:3px solid ${C.edge};border-radius:18px;background:${C.deep};overflow:hidden}
.bar{display:flex;align-items:center;gap:12px;padding:14px 22px;background:${C.raised};color:${C.soft};font-size:22px}
.bar i{width:16px;height:16px;border-radius:50%;background:${C.muted};display:inline-block}
.body{padding:26px 34px 30px;font-size:29px;line-height:1.5;white-space:pre-wrap;word-break:break-word;min-height:300px}
.cmd{color:${C.ink}}.cmd b{color:${C.ok}}.out{color:${C.warm};margin-top:10px}
.note{font-size:30px;color:${C.soft};margin-top:26px;font-weight:500}
.list{margin-top:56px;display:flex;flex-direction:column;gap:26px}
.item{display:flex;align-items:center;gap:26px;font-size:50px}
.tick{width:58px;height:58px;border-radius:14px;background:${C.ok};color:${C.on_accent};font-size:44px;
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
  const html = scenes.map((s, i) => `<section class="scene" id="s${i}">${KINDS[s.kind](
    s.flow ? { ...s, flow: s.flow.map((f) => ({ ...f, color: C.fill[f.fill] || C.panel })) } : s)}</section>`).join('');
  const script = `window.show=(i)=>{document.querySelectorAll('.scene').forEach((e,k)=>{e.classList.remove('on');` +
    `if(k===i){void e.offsetWidth;e.classList.add('on')}})}`;
  return `<!doctype html><html><head><meta charset="utf-8"><style>${css(C)}</style></head><body>${html}` +
    `<script>${script}</script></body></html>`;
}
