// Draws a README figure, <name>.png, from <name>.json. Every word comes from the JSON; the browser lays the cards
// out and a script in the page draws the arrows between them. engineering-loop.json is the single-run figure;
// project-loop.json ("layout": "project") is the project figure, a vertical flow whose arrows the JSON lists;
// hero.json ("layout": "hero") is the README banner, one SVG that loads no font and nothing else from outside;
// small-task.json ("layout": "steps") is the picture of one small task, a narrow list of steps, drawn like the banner,
// and small-task-wide.json ("layout": "steps-wide") is the same words for a wide screen;
// skills-and-agents.json ("layout": "catalog") is the picture of every skill and agent, written by tools/gen_skills_picture.py.
// Usage: node docs/assets/engineering-loop.mjs [name]   (default engineering-loop; needs `playwright`;
// CHROMIUM=/path uses a preinstalled Chromium)
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

// require, not import: it also finds a Playwright installed globally (NODE_PATH).
const { chromium } = createRequire(import.meta.url)('playwright');
const HERE = path.dirname(fileURLToPath(import.meta.url));
const NAME = process.argv[2] || 'engineering-loop';
if (!/^[\w-]+$/.test(NAME)) throw new Error(`not a figure name: ${NAME}`);
const F = JSON.parse(readFileSync(path.join(HERE, `${NAME}.json`), 'utf8'));
// Every colour comes from palette.json, the one palette of all the figures.
const C = JSON.parse(readFileSync(path.join(HERE, 'palette.json'), 'utf8'));
const SKY = { ...C.sky, gold: C.accent };
const P = { paper: C.paper, ink: C.ink, soft: C.soft, line: C.muted, border: C.edge, accent: C.accent, grey: C.muted, chip: C.deep, band: C.band, fill: C.fill };
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');

// The Horizon sky round a figure: a few stars, and a sunrise over the rim of the earth in a strip below all words.
const DAWN = 84;
const dawnArt = (W, y0) => {
  const half = W / 2, rim = y0 + DAWN - 30, at = [0, 0.1, 0.27, 0.52, 1];
  const stop = (o, c, a = 1) => `<stop offset="${o}" stop-color="${c}" stop-opacity="${a}"/>`;
  const radial = (id, rx, ry, inner) => `<radialGradient id="${id}" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1" gradientTransform="translate(${half} ${rim}) scale(${rx} ${ry})">${inner}</radialGradient>`;
  return `<defs>${radial('dawn-sun', W * 0.35, 46, stop(0.04, SKY.sun[0]) + stop(0.16, SKY.sun[1]) + stop(0.4, SKY.sun[2], 0.4) + stop(0.78, SKY.sun[2], 0))}`
    + `${radial('dawn-earth', W * 0.51, 30, SKY.earth.map((c, i) => stop(at[i], c)).join(''))}<filter id="dawn-glow" x="-5%" y="-30%" width="110%" height="160%"><feGaussianBlur stdDeviation="4"/></filter></defs>`
    + `<rect x="0" y="${y0}" width="${W}" height="${DAWN}" fill="url(#dawn-sun)"/>`
    + `<ellipse cx="${half}" cy="${rim + 62}" rx="${W * 0.85}" ry="64" fill="${SKY.rim}" filter="url(#dawn-glow)" opacity=".9"/>`
    + `<ellipse cx="${half}" cy="${rim + 64}" rx="${W * 0.85}" ry="64" fill="url(#dawn-earth)" stroke="${C.ink}" stroke-width="1.2"/>`;
};
const starArt = (W, H) => `<g opacity=".55">${[[1, 12], [14, 4], [37, 9], [58, 3], [73, 14], [88, 6], [98, 18], [1.5, 160], [98.6, 230], [1, 420], [99, 520], [96, 44], [66, 40]]
  .filter(([, y]) => y < H).map(([x, y], i) => `<circle cx="${(x * W / 100).toFixed(1)}" cy="${y}" r=".9" fill="${i % 2 ? SKY.star : C.ink}"/>`).join('')}</g>`;
const skyLayer = () => `<svg class="stars" width="880" height="560">${starArt(880, 560)}</svg><svg class="dawn" width="880" height="${DAWN}">${dawnArt(880, 0)}</svg>`;

// Runs in the page before the arrows are drawn: throws when a line lies outside its box, or when two things
// placed by hand on a board (boxes, zone headings, the signs above a box) lie on each other.
const FITS = `(() => {
  const bad = [], rect = (e) => e.getBoundingClientRect(), name = (e) => e.id || e.textContent.slice(0, 30);
  document.querySelectorAll('.card').forEach((card) => {
    const c = rect(card);
    card.querySelectorAll('.name,.line,.badge,.cycle,.where,.chips,.agent,.caption').forEach((e) => {
      const r = rect(e);
      if (r.bottom > c.bottom - 4 || r.right > c.right - 4 || e.scrollWidth > e.clientWidth + 1) bad.push('outside its box: ' + name(card) + ' / ' + e.textContent.slice(0, 30));
    });
  });
  const placed = [...document.querySelectorAll('.box,.zone,.actors')];
  placed.forEach((a, i) => placed.slice(i + 1).forEach((b) => {
    if (a.contains(b) || b.contains(a)) return;
    const p = rect(a), q = rect(b);
    if (p.left < q.right && q.left < p.right && p.top < q.bottom && q.top < p.bottom) bad.push('overlap: ' + name(a) + ' / ' + name(b));
  }));
  if (bad.length) throw new Error(bad.join('; '));
})()`;

const CSS = `
*{box-sizing:border-box}
body{margin:0;background:${P.paper};color:${P.ink};font-family:"Instrument Sans",system-ui,sans-serif;font-weight:500}
.mono{font-family:"JetBrains Mono",ui-monospace,monospace}
.figure{position:relative;width:880px;padding:20px 20px ${DAWN}px;background:linear-gradient(180deg,${SKY.top} 0,${SKY.middle} 55%,${SKY.low} 100%)}
.figure>.stars,.figure>.dawn{position:absolute;left:0;z-index:0}.figure>.stars{top:0}.figure>.dawn{bottom:0}
.figure>:not(svg){position:relative;z-index:1}
h1{margin:0 0 56px;font-size:20px;line-height:1.35;font-weight:600}
.grid{position:relative;display:grid;grid-template-columns:16px 250px 70px 270px 56px 24px 16px 122px 16px;row-gap:52px;align-items:start}
.frame{border:2px dashed ${P.line};border-radius:18px;align-self:stretch;position:relative;margin:-30px 0 -18px}
.frame b{position:absolute;left:16px;top:-12px;padding:0 8px;border-radius:6px;background:${SKY.top};color:${P.accent};font-size:14px;font-weight:700;line-height:18px;white-space:nowrap}
.frame.repo b{left:6px;padding:0 5px}
.band{align-self:stretch;margin:-16px -10px -12px;border:1.5px dashed ${P.grey};border-radius:16px;background:${P.band};position:relative}
.tag{display:inline-flex;align-items:center;gap:6px;padding:1px 8px;border-radius:999px;font-size:13px;line-height:16px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;white-space:nowrap;background:${P.paper};color:${P.accent};border:1.5px solid ${P.grey}}
.tag .mono{font-size:13px;color:${P.soft};font-weight:500;letter-spacing:0;text-transform:none}
.band .tag{position:absolute;left:14px;top:-10px}
.tag.outer{color:${P.accent};border-color:${P.accent};position:absolute;z-index:3}
.cycle{display:flex;align-items:flex-start;gap:6px;margin-top:8px;font-size:13px;line-height:16px;font-weight:600;color:${P.ink}}
.cycle i{flex:none;font-style:normal;font-size:14px;line-height:15px}
.swatch.loop{border-style:dashed;border-color:${P.grey};background:${P.band}}
.glyph{flex:none;width:14px;text-align:center;font-size:15px;line-height:14px;color:${P.ink}}
.stroke{flex:none;width:14px;height:0;border-top:3px solid ${P.accent}}
.card{position:relative;z-index:2;border:1.5px solid ${P.border};border-radius:12px;padding:10px 10px 8px}
.card .name{font-size:14px;font-weight:700;line-height:18px}
.card .line{font-size:13.5px;line-height:17px;color:${P.soft};margin-top:4px}
.where{font-size:13px;line-height:16px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:${P.ink};margin-top:6px}
.swatch{flex:none;width:12px;height:12px;border-radius:4px;border:1.5px solid ${P.grey}}
.badge{display:flex;align-items:center;gap:6px;margin-top:4px;padding:3px 7px;border-radius:999px;background:${P.chip};font-size:13px;line-height:16px;font-weight:600;white-space:nowrap}
.badge:first-of-type{margin-top:8px}
.diamond{flex:none;width:9px;height:9px;transform:rotate(45deg);border:2px solid ${P.grey};background:${P.paper}}
.gate{color:${P.accent}}.gate .diamond,.diamond.gate{border-color:${P.accent};background:${P.accent}}
.script{color:${P.grey}}
.chips{display:flex;flex-wrap:wrap;gap:5px;margin-top:6px}
.caption{font-size:13px;line-height:16px;font-weight:700;color:${P.soft};margin-top:8px}
.caption:first-child{margin-top:0}
.agent{display:inline-flex;align-items:center;gap:6px;padding:3px 8px;border:1.5px solid ${P.border};border-radius:999px;background:${P.chip};font-size:13px;line-height:16px;font-weight:600;white-space:nowrap}
.dot{flex:none;width:8px;height:8px;border-radius:50%;background:${P.ink}}
.grid svg,.board svg{position:absolute;left:0;top:0;z-index:1;overflow:visible}
.label{position:absolute;z-index:3;font-size:13px;line-height:15px;font-weight:600;color:${P.soft};white-space:nowrap;background:${P.paper};padding:0 3px}
.key{display:flex;align-items:center;gap:12px;font-size:14px;font-weight:600;color:${P.soft};margin-top:10px}
.key .diamond{width:11px;height:11px}.key .dot{width:10px;height:10px}
.eyebrow{font-family:"JetBrains Mono",ui-monospace,monospace;font-size:14px;letter-spacing:.14em;text-transform:uppercase;color:${P.accent};margin-top:26px}
.rules{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:12px}
.rule{padding:4px 8px;border:1.5px solid ${P.border};border-radius:999px;background:${P.chip};font-size:13px;font-weight:600;white-space:nowrap}
.own{display:inline-flex;flex-direction:column;align-items:center;padding:3px 10px;border:1.5px dashed ${P.accent};border-radius:14px;color:${P.accent};font-size:13px;font-weight:700;white-space:nowrap}
.own span{font-size:13px;font-weight:500;color:${P.ink}}
.footer{font-size:16px;color:${P.soft};margin-top:22px}
.note{font-size:14px;line-height:19px;color:${P.ink};margin-top:14px;padding:8px 12px;border:1.5px dashed ${P.accent};border-radius:12px}
`;

const singleRun = () => {
  const lands = (id, r, row) => card(id, r.where === 'specs repo' ? P.fill.specs : P.fill.production, r.name, r.line, row, 8, `<div class="where">${esc(r.where)}</div>`);
  const card = (id, fill, name, line, row, col, inner = '') =>
    `<div class="card" id="${id}" style="grid-row:${row};grid-column:${col};background:${fill}"><div class="name">${esc(name)}</div><div class="line">${esc(line)}</div>${inner}</div>`;
  const badge = (c) => `<div class="badge ${c.gate ? 'gate' : 'script'}"><span class="diamond"></span>${esc(c.label)}</div>`;
  const agents = (s, row) => `<div class="card" id="agents-${s.id}" style="grid-row:${row};grid-column:2;background:${P.fill[s.id]}">${s.groups
    .map((g) => `${g.caption ? `<div class="caption">${esc(g.caption)}</div>` : ''}<div class="chips">${g.agents.map((a) => `<span class="agent"><span class="dot"></span>${esc(a.label)}</span>`).join('')}</div>`)
    .join('')}</div>`;

  const FIRST = 3, last = FIRST + F.stages.length - 1;
  const tag = (t, skill, cls = '') => `<span class="tag ${cls}">${esc(t.tag)}<span class="mono">${esc(skill)}</span></span>`;
  const cycle = (s) => `<div class="cycle"><i>↻</i><span>${esc(s.loop)}</span></div>`;
  const rows = F.stages
    .map((s, i) => `<div class="band" style="grid-row:${FIRST + i};grid-column:2/5">${tag(F.inner, F.inner.skill + s.id)}</div>`
      + agents(s, FIRST + i) + card(`stage-${s.id}`, P.fill[s.id], s.name, s.line, FIRST + i, 4, cycle(s) + s.checks.map(badge).join(''))
      + lands(`repo-${s.id}`, s.repo, FIRST + i))
    .join('');

  // Runs in the page: draws each arrow between the cards the browser has laid out, and puts its label beside it.
  const DRAW = `(() => {
    const F = ${JSON.stringify({ arrows: F.arrows, ids: F.stages.map((s) => s.id) })};
    const grid = document.querySelector('.grid'), svg = grid.querySelector('svg'), g0 = grid.getBoundingClientRect();
    const box = (id) => { const r = document.getElementById(id).getBoundingClientRect(); return { x: r.left - g0.left, y: r.top - g0.top, w: r.width, h: r.height, r: r.right - g0.left, b: r.bottom - g0.top }; };
    svg.setAttribute('width', g0.width); svg.setAttribute('height', g0.height);
    const line = (d, outer) => { const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', d); p.setAttribute('fill', 'none'); p.setAttribute('stroke', outer ? '${P.accent}' : '${P.line}'); p.setAttribute('stroke-width', outer ? '2.6' : '1.8'); p.setAttribute('marker-end', outer ? 'url(#outer-end)' : 'url(#end)'); svg.appendChild(p); };
    const label = (text, x, y, anchor) => { const e = document.createElement('div'); e.className = 'label'; e.textContent = text; grid.appendChild(e); const w = e.getBoundingClientRect().width; e.style.left = (anchor === 'center' ? x - w / 2 : anchor === 'right' ? x - w : x) + 'px'; e.style.top = (y - 7) + 'px'; };
    const you = box('you'), orch = box('orchestrator'), first = box('stage-' + F.ids[0]);
    line('M' + you.r + ' ' + (you.y + 26) + ' H' + orch.x); label(F.arrows.ask, (you.r + orch.x) / 2, you.y + 10, 'center');
    line('M' + (orch.x + 24) + ' ' + orch.b + ' V' + first.y, true);
    const outer = document.getElementById('outer'); outer.style.left = (orch.x + 38) + 'px'; outer.style.top = (orch.b + 12) + 'px';
    label(F.arrows.run, orch.x + 38, orch.b + 44, 'left');
    const branch = box('branch'); line('M' + orch.r + ' ' + (orch.y + 26) + ' H' + branch.x); label(F.arrows.branch, orch.r + 37, orch.y + 10, 'center');
    F.ids.forEach((id, i) => {
      const s = box('stage-' + id), a = box('agents-' + id), r = box('repo-' + id), y = s.y + 26;
      line('M' + s.x + ' ' + (s.y + 16) + ' H' + a.r); label(F.arrows.start, (s.x + a.r) / 2, s.y + 3, 'center');
      line('M' + a.r + ' ' + (s.y + 34) + ' H' + s.x); label(F.arrows.back_files, (s.x + a.r) / 2, s.y + 47, 'center');
      line('M' + s.r + ' ' + y + ' H' + r.x); label(i === F.ids.length - 1 ? F.arrows.open : F.arrows.commit, s.r + 37, y - 16, 'center');
      if (i === 0) return;
      const up = box('stage-' + F.ids[i - 1]);
      line('M' + (s.x + 24) + ' ' + up.b + ' V' + s.y, true);
      if (id === 'verify') { line('M' + (s.r - 30) + ' ' + s.y + ' V' + up.b, true); label(F.arrows.back, s.r - 42, up.b + 12, 'right'); }
    });
  })()`;

  const HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8">
  <link href="https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400..700&family=JetBrains+Mono:wght@400..700&display=swap" rel="stylesheet">
  <style>${CSS}</style></head><body><div class="figure">${skyLayer()}
  <h1>${esc(F.title)}</h1>
  <div class="grid">
  <svg xmlns="http://www.w3.org/2000/svg"><defs>
  <marker id="end" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto"><path d="M1 1 L9 5 L1 9" fill="none" stroke="${P.line}" stroke-width="1.7"/></marker>
  <marker id="outer-end" markerWidth="8" markerHeight="8" refX="6.4" refY="4" orient="auto"><path d="M1 1 L7 4 L1 7" fill="none" stroke="${P.accent}" stroke-width="1.4"/></marker>
  </defs></svg>
  <div class="frame" style="grid-row:1/${last + 1};grid-column:1/6"><b>${esc(F.frame)}</b></div>
  <div class="frame repo" style="grid-row:1/${last + 1};grid-column:7/10"><b>${esc(F.repo_frame)}</b></div>
  ${card('you', P.fill.you, F.you.name, F.you.line, 1, 2)}${lands('branch', F.branch, 1)}${card('orchestrator', P.fill.orchestrator, F.orchestrator.name, F.orchestrator.line, 1, 4)}
  <span id="outer" class="tag outer">${esc(F.outer.tag)}<span class="mono">${esc(F.outer.skill)}</span></span>
  ${rows}
  </div>
  <div style="margin-top:44px">
  <div class="key"><span class="diamond gate"></span>${esc(F.key.gate)}</div>
  <div class="key"><span class="diamond"></span>${esc(F.key.script)}</div>
  <div class="key"><span class="stroke"></span>${esc(F.key.outer)}</div>
  <div class="key"><span class="swatch loop"></span>${esc(F.key.inner)}</div>
  <div class="key"><span class="dot"></span>${esc(F.key.agent)}</div>
  <div class="key"><span class="swatch" style="background:${P.fill.production}"></span>${esc(F.key.production)}</div>
  <div class="key"><span class="swatch" style="background:${P.fill.specs}"></span>${esc(F.key.specs)}</div>
  </div>
  <div class="eyebrow">${esc(F.rules_title)}</div>
  <div class="rules">${F.rules.map((r) => `<span class="rule">${esc(r)}</span>`).join('')}<span class="own">${esc(F.optional.label)}<span>${esc(F.optional.line)}</span></span></div>
  <div class="footer">${esc(F.footer)}</div>
  ${F.project_note ? `<div class="note">${esc(F.project_note)}</div>` : ''}
  </div></body></html>`;
  return { HTML, DRAW };
};

// The project figure: a vertical flow of cards in two columns, a band round the per-item cards, and the arrows the
// JSON lists, each drawn between the cards the browser has laid out.
const KEYMARK = {
  client: '<span class="dot"></span>', gate: '<span class="diamond gate"></span>', script: '<span class="diamond"></span>',
  stroke: '<span class="stroke"></span>', grey: `<span class="stroke" style="border-top:3px dashed ${P.line};width:18px"></span>`, loop: '<span class="swatch loop"></span>', loopglyph: '<span class="glyph">↻</span>',
  you: `<span class="swatch" style="background:${P.fill.you}"></span>`,
};
const projectFlow = () => {
  const block = (c) => `<div class="card" id="${c.id}" style="grid-row:${c.row}${c.rows ? `/${c.row + c.rows}` : ''};grid-column:${c.col === 1 ? 2 : 4};background:${P.fill[c.fill]}">`
    + `<div class="name">${esc(c.name)}</div><div class="line">${esc(c.line)}</div>`
    + (c.cycle ? `<div class="cycle"><i>↻</i><span>${esc(c.cycle)}</span></div>` : '')
    + (c.agents ? `<div class="chips">${c.agents.map((a) => `<span class="agent"><span class="dot"></span>${esc(a.label)}</span>`).join('')}</div>` : '')
    + (c.checks || []).map((k) => `<div class="badge ${k.gate ? 'gate' : 'script'}"><span class="diamond"></span>${esc(k.label)}</div>`).join('')
    + (c.where ? `<div class="where">${esc(c.where)}</div>` : '') + '</div>';
  const at = (id) => F.cards.find((c) => c.id === id);
  const bandOf = (b) => `<div class="band" style="grid-row:${at(b.from).row}/${at(b.to).row + 1};grid-column:1/3"><span class="tag">${esc(b.tag)}<span class="mono">${esc(b.skill)}</span></span></div>`;
  const band = [F.intake_band, F.band].filter(Boolean).map(bandOf).join('');
  const DRAW = `(() => {
  const F = ${JSON.stringify({ arrows: F.arrows })};
  const grid = document.querySelector('.grid'), svg = grid.querySelector('svg'), g0 = grid.getBoundingClientRect();
  const box = (id) => { const r = document.getElementById(id).getBoundingClientRect(); return { x: r.left - g0.left, y: r.top - g0.top, w: r.width, h: r.height, r: r.right - g0.left, b: r.bottom - g0.top }; };
  svg.setAttribute('width', g0.width); svg.setAttribute('height', g0.height);
  const line = (d, strong) => { const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', d); p.setAttribute('fill', 'none'); p.setAttribute('stroke', strong ? '${P.accent}' : '${P.line}'); p.setAttribute('stroke-width', strong ? '2.6' : '1.8'); p.setAttribute('marker-end', strong ? 'url(#outer-end)' : 'url(#end)'); svg.appendChild(p); };
  const label = (text, x, y, anchor, turned) => { const e = document.createElement('div'); e.className = 'label'; e.textContent = text; if (turned) e.style.cssText = 'writing-mode:vertical-rl;transform:rotate(180deg)'; grid.appendChild(e); const r = e.getBoundingClientRect(); e.style.left = (turned ? x - r.width / 2 : anchor === 'center' ? x - r.width / 2 : x) + 'px'; e.style.top = (turned ? y - r.height / 2 : y - 7) + 'px'; };
  F.arrows.forEach((a) => {
    const s = box(a.from), t = box(a.to), strong = !!a.strong;
    if (a.dir === 'down') { line('M' + (s.x + 24) + ' ' + s.b + ' V' + t.y, strong); if (a.label) label(a.label, s.x + 36, (s.b + t.y) / 2, 'left'); }
    else if (a.dir === 'right') { const y = Math.min(Math.max(s.y + 26, t.y + 20), t.b - 20); line('M' + s.r + ' ' + y + ' H' + t.x); label(a.label, (s.r + t.x) / 2, y - 12, 'center'); }
    else if (a.dir === 'both') { line('M' + s.r + ' ' + (s.y + 22) + ' H' + t.x); label(a.label, (s.r + t.x) / 2, s.y + 9, 'center'); line('M' + t.x + ' ' + (s.y + 44) + ' H' + s.r); label(a.label2, (s.r + t.x) / 2, s.y + 57, 'center'); }
    else if (a.dir === 'back') { const x = s.x - 17; line('M' + s.x + ' ' + (s.y + s.h / 2) + ' H' + x + ' V' + (t.y + t.h / 2) + ' H' + t.x, true); label(a.label, x, (s.y + t.b) / 2, 'center', true); }
  });
})()`;
  const HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400..700&family=JetBrains+Mono:wght@400..700&display=swap" rel="stylesheet">
<style>${CSS}.grid.flow{grid-template-columns:34px 470px 96px 240px;row-gap:46px}.grid.flow .band{margin:-16px -10px -12px}.grid.flow .band .tag{left:auto;right:14px}</style></head><body><div class="figure">${skyLayer()}
<h1>${esc(F.title)}</h1>
<div class="grid flow">
<svg xmlns="http://www.w3.org/2000/svg"><defs>
<marker id="end" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto"><path d="M1 1 L9 5 L1 9" fill="none" stroke="${P.line}" stroke-width="1.7"/></marker>
<marker id="outer-end" markerWidth="8" markerHeight="8" refX="6.4" refY="4" orient="auto"><path d="M1 1 L7 4 L1 7" fill="none" stroke="${P.accent}" stroke-width="1.4"/></marker>
</defs></svg>
${band}${F.cards.map(block).join('')}
</div>
<div style="margin-top:44px">
<div class="key"><span class="diamond gate"></span>${esc(F.key.gate)}</div>
<div class="key"><span class="diamond"></span>${esc(F.key.script)}</div>
<div class="key"><span class="stroke"></span>${esc(F.key.flow)}</div>
<div class="key"><span class="swatch loop"></span>${esc(F.key.item)}</div>
${F.key.intake ? `<div class="key"><span class="swatch loop"></span>${esc(F.key.intake)}</div>` : ''}
<div class="key"><span class="dot"></span>${esc(F.key.agent)}</div>
<div class="key"><span class="swatch" style="background:${P.fill.production}"></span>${esc(F.key.production)}</div>
<div class="key"><span class="swatch" style="background:${P.fill.specs}"></span>${esc(F.key.specs)}</div>
</div>
<div class="footer">${esc(F.footer)}</div>
</div></body></html>`;
  return { HTML, DRAW };
};

// The overview: boxes placed by x, y and width on one canvas, labelled frames, and arrows between box sides with an
// elbow route, drawn after the browser has measured the boxes. Every word comes from the JSON.
const boardFlow = () => {
  const chip = (k) => k.kind === 'loop'
    ? `<div class="badge loop"><span class="glyph">↻</span>${esc(k.label)}</div>`
    : k.kind === 'client' ? `<div class="badge client"><span class="dot"></span>${esc(k.label)}</div>`
    : `<div class="badge ${k.kind}"><span class="diamond"></span>${esc(k.label)}</div>`;
  // Actor badges: simple vector icons drawn here, one per actor; a word pill where no icon says it.
  const ICONS = {
    HUMAN: '<circle cx="12" cy="8" r="4" fill="currentColor"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7z" fill="currentColor"/>',
    AGENT: '<path d="M12 7V3.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="2.8" r="1.8" fill="currentColor"/><rect x="3.5" y="7" width="17" height="14" rx="4" fill="currentColor"/><rect x="1" y="11.5" width="2.5" height="5" rx="1.2" fill="currentColor"/><rect x="20.5" y="11.5" width="2.5" height="5" rx="1.2" fill="currentColor"/><circle cx="8.8" cy="13.4" r="2.1" style="fill:var(--bg)"/><circle cx="15.2" cy="13.4" r="2.1" style="fill:var(--bg)"/><rect x="8.5" y="17.2" width="7" height="1.8" rx=".9" style="fill:var(--bg)"/>',
    SCRIPT: '<rect x="1.5" y="3.5" width="21" height="17" rx="3.5" fill="currentColor"/><path d="M6.5 9l4 3.2-4 3.2" fill="none" style="stroke:var(--bg)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M12.8 16h5" style="stroke:var(--bg)" stroke-width="2.2" stroke-linecap="round"/>',
  };
  const tag = (a) => ICONS[a]
    ? `<span class="ico ${a.toLowerCase()}" title="${esc(a)}"><svg viewBox="0 0 24 24" width="20" height="20">${ICONS[a]}</svg></span>`
    : `<span class="actor ${a.toLowerCase().replace(/\W+/g, '')}">${esc(a)}</span>`;
  const tags = (b) => (b.actor || []).map(tag).join('');
  const box = (b) => `<div class="card box${(b.actor || []).join() === 'AGENT' ? ' agentbox' : ''}" id="${b.id}" style="left:${b.x}px;top:${b.y}px;width:${b.w}px;${b.h ? `min-height:${b.h}px;` : ''}background:${P.fill[b.fill]}">`
    + `${b.actor ? `<div class="actors">${tags(b)}</div>` : ''}<div class="name">${esc(b.name)}</div><div class="line">${esc(b.line)}</div>${(b.chips || []).map(chip).join('')}`
    + (b.where ? `<div class="where">${esc(b.where)}</div>` : '') + '</div>';
  const frame = (f) => `<div class="frame" style="left:${f.x}px;top:${f.y}px;width:${f.w}px;height:${f.h}px"><b>${esc(f.label)}</b></div>`;
  const zone = (z) => `<div class="zone" style="left:${z.x}px;top:${z.y}px">${esc(z.label)}${z.command ? ` <span class="mono">${esc(z.command)}</span>` : ''}</div>`;
  const label = (l) => `<div class="label tiny" style="left:${l.x}px;top:${l.y}px">${esc(l.text)}</div>`;
  const DRAW = `(() => {
  const arrows = ${JSON.stringify(F.arrows)};
  const board = document.querySelector('.board'), svg = board.querySelector('svg'), b0 = board.getBoundingClientRect();
  svg.setAttribute('width', b0.width); svg.setAttribute('height', b0.height);
  const at = (id, side, off) => { const r = document.getElementById(id).getBoundingClientRect(), x = r.left - b0.left, y = r.top - b0.top;
    return side === 'l' ? [x, y + (off ?? r.height / 2)] : side === 'r' ? [x + r.width, y + (off ?? r.height / 2)]
      : side === 't' ? [x + (off ?? r.width / 2), y] : [x + (off ?? r.width / 2), y + r.height]; };
  arrows.forEach((a) => {
    const p = at(a.from, a.fs, a.fo), q = at(a.to, a.ts, a.to_off), m = a.mid;
    // side to side with no elbow: boxes of different height still give one level line
    if (!a.route && 'lr'.includes(a.fs) && 'lr'.includes(a.ts)) p[1] = q[1] = Math.min(p[1], q[1]);
    const d = a.route === 'hvh' ? 'M' + p + ' H' + m + ' V' + q[1] + ' H' + q[0] : a.route === 'vhv' ? 'M' + p + ' V' + m + ' H' + q[0] + ' V' + q[1]
      : a.route === 'hv' ? 'M' + p + ' H' + q[0] + ' V' + q[1] : a.route === 'vh' ? 'M' + p + ' V' + q[1] + ' H' + q[0] : 'M' + p + ' L' + q;
    const e = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    e.setAttribute('d', d); e.setAttribute('fill', 'none'); e.setAttribute('stroke', a.strong ? '${P.accent}' : '${P.line}');
    e.setAttribute('stroke-width', a.strong ? '2.4' : '1.8'); if (a.dash) e.setAttribute('stroke-dasharray', '5 4'); e.setAttribute('marker-end', a.strong ? 'url(#outer-end)' : 'url(#end)'); svg.appendChild(e);
  });
})()`;
  const HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400..700&family=JetBrains+Mono:wght@400..700&display=swap" rel="stylesheet">
<style>${CSS}.figure{width:880px;padding:20px 0 ${DAWN}px}h1{margin:0 28px 14px}.board{position:relative;width:880px;height:${F.height}px}
.box{position:absolute;padding:9px 9px 10px}.box .name{font-size:14.5px;line-height:18px}.box .line{font-size:13.5px;line-height:17px}
.box .badge{white-space:normal;font-size:13px;line-height:15px;border-radius:10px;align-items:flex-start;padding:3px 6px;margin-top:5px}
.box .badge .diamond,.box .badge .glyph{margin-top:2px}.box .where{font-size:13px}
.box.agentbox{border:2px solid ${C.accent2}}.actors{position:absolute;right:7px;top:-24px;display:flex;gap:4px;z-index:4}
.ico{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;border-radius:50%;background:var(--c);--bg:var(--c);color:${C.on_accent};flex:none}
.ico svg{position:static;overflow:hidden}.ico.human{--c:${C.warm};--bg:${P.paper};background:${P.paper};color:${C.warm};border:2px solid ${C.warm}}.ico.agent{--c:${C.accent};width:37px;height:37px}.ico.agent svg{width:25px;height:25px}.ico.script{--c:${C.ok}}
.actor{padding:1px 4px;border-radius:999px;font-size:13px;line-height:15px;font-weight:700;letter-spacing:.02em;white-space:nowrap;border:1.5px solid ${P.ink};background:${P.paper};color:${P.ink}}
.actors .actor{position:relative;top:31px}
.actor.claudecode{border-style:dashed;border-color:${P.grey};color:${P.soft}}
.frame{position:absolute;margin:0;align-self:auto;z-index:0}.frame b{font-size:14px}.frame.repo b{left:12px}
.zone{position:absolute;font-size:13px;font-weight:700;letter-spacing:.1em;color:${P.accent};text-transform:uppercase;z-index:1}
.zone .mono{font-size:13px;color:${P.soft};letter-spacing:0;text-transform:none;font-weight:500}.tiny{font-size:13px;white-space:pre;text-align:center;line-height:15px;padding:0 2px}
.below{padding:0 28px}.below .keys{display:flex;flex-wrap:wrap;gap:0 18px;margin-top:6px}.below .key{margin-top:8px}.below .eyebrow{margin-top:22px}</style></head><body><div class="figure">${skyLayer()}
<h1>${esc(F.title)}</h1>
<div class="board">
<svg xmlns="http://www.w3.org/2000/svg"><defs>
<marker id="end" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto"><path d="M1 1 L9 5 L1 9" fill="none" stroke="${P.line}" stroke-width="1.7"/></marker>
<marker id="outer-end" markerWidth="8" markerHeight="8" refX="6.4" refY="4" orient="auto"><path d="M1 1 L7 4 L1 7" fill="none" stroke="${P.accent}" stroke-width="1.4"/></marker>
</defs></svg>
${F.frames.map(frame).join('')}${F.zones.map(zone).join('')}${F.boxes.map(box).join('')}${F.labels.map(label).join('')}
</div>
<div class="below">
<div class="keys">${F.legend.map((k) => `<div class="key">${k.tag ? tags({ actor: [k.tag] }) : KEYMARK[k.kind]}${esc(k.text)}</div>`).join('')}</div>
<div class="eyebrow">${esc(F.pills_title)}</div>
<div class="rules">${F.pills.map((r) => `<span class="rule">${esc(r)}</span>`).join('')}${F.own ? `<span class="own">${esc(F.own.label)}<span>${esc(F.own.line)}</span></span>` : ''}</div>
<div class="footer">${esc(F.footer)}</div>
</div></div></body></html>`;
  return { HTML, DRAW };
};

// The banner: one SVG in the Horizon look the three products share (night sky, sunrise, gold). Left, the name, an
// eyebrow, the headline, a description and the project's path; right, a dotted ring of what one run step does for one
// item. Fonts are the machine's own; nothing is fetched.
const heroBanner = () => {
  const W = F.width, H = F.height, R = F.ring, S = SKY, cx = 690, cy = 158, r = 84, n = R.nodes.length, half = W / 2, rim = H - 26;
  const SANS = 'Arial,Helvetica Neue,Helvetica,sans-serif', MONO = 'ui-monospace,SFMono-Regular,DejaVu Sans Mono,Menlo,Consolas,monospace';
  const at = (deg, rad = r) => [cx + rad * Math.cos(deg * Math.PI / 180), cy + rad * Math.sin(deg * Math.PI / 180)];
  const angle = (i) => -90 + i * 360 / n;
  const spans = (line, on) => line.map((s) => `<tspan${on(s)}>${esc(s.t)}</tspan>`).join('');
  const end = angle(R.lit - 1) + 180 / n, a0 = at(-90), a1 = at(end);
  const nodes = R.nodes.map((label, i) => {
    const [x, y] = at(angle(i)), lit = i < R.lit, side = i === 0 ? 0 : x > cx ? 1 : -1;
    const text = side === 0 ? `x="${x}" y="${y - 20}" text-anchor="middle"` : `x="${x + side * 20}" y="${y + 4}" text-anchor="${side > 0 ? 'start' : 'end'}"`;
    return `<circle cx="${x}" cy="${y}" r="12" fill="${S.node}" stroke="${lit ? S.gold : C.muted}" stroke-width="${lit ? 2 : 1.5}"/>`
      + `<text x="${x}" y="${y + 4}" text-anchor="middle" font-family="${MONO}" font-size="11" font-weight="700" fill="${lit ? S.gold : C.soft}">${i + 1}</text>`
      + `<text ${text} font-family="${SANS}" font-size="12.5" font-weight="700" fill="${lit ? C.ink : C.soft}">${esc(label)}</text>`;
  }).join('');
  const steps = F.steps.map((s) => `<tspan fill="${s.you ? S.gold : C.ink}"${s.you ? ' font-weight="700"' : ''}>${esc(s.t)}</tspan>`).join(`<tspan fill="${S.star}"> → </tspan>`);
  const stop = (at_, colour, seen = 1) => `<stop offset="${at_}" stop-color="${colour}" stop-opacity="${seen}"/>`;
  const radial = (id, y, rx, ry, inner) => `<radialGradient id="${id}" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1" gradientTransform="translate(${half} ${y}) scale(${rx} ${ry})">${inner}</radialGradient>`;
  const stars = [[2, 60], [9, 20], [22, 24], [38, 14], [47, 70], [53, 26], [58, 118], [55, 190], [61, 44], [97, 30], [98, 210], [94, 96], [51, 246], [1, 260], [60, 252]]
    .map(([x, y], i) => `<circle cx="${(x * W / 100).toFixed(1)}" cy="${y}" r=".8" fill="${i % 2 ? S.star : C.ink}"/>`).join('');
  const HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8"><style>body{margin:0;background:${S.top}}.figure{width:${W}px;height:${H}px}svg{display:block}</style></head><body><div class="figure">
<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
<defs>
${radial('night', H, W * 0.82, H * 0.6, stop(0, S.low) + stop(0.66, S.middle) + stop(1, S.top))}
${radial('sun', rim, W * 0.35, 50, stop(0.04, S.sun[0]) + stop(0.16, S.sun[1]) + stop(0.4, S.sun[2], 0.4) + stop(0.78, S.sun[2], 0))}
${radial('earth', rim, W * 0.51, 28, S.earth.map((c, i) => stop([0, 0.1, 0.27, 0.52, 1][i], c)).join(''))}
<filter id="glow" x="-200%" y="-200%" width="500%" height="500%"><feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<filter id="soft" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="2.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<filter id="rim" x="-5%" y="-30%" width="110%" height="160%"><feGaussianBlur stdDeviation="4"/></filter>
</defs>
<rect width="${W}" height="${H}" fill="url(#night)"/><g opacity=".55">${stars}</g>
<rect width="${W}" height="${H}" fill="url(#sun)"/>
<ellipse cx="${half}" cy="${rim + 62}" rx="${W * 0.85}" ry="64" fill="${S.rim}" filter="url(#rim)" opacity=".9"/>
<ellipse cx="${half}" cy="${rim + 64}" rx="${W * 0.85}" ry="64" fill="url(#earth)" stroke="${C.ink}" stroke-width="1.2"/>
<rect x="40" y="28" width="28" height="28" rx="8" fill="${S.mark}" stroke="${S.mark_line}" stroke-width="1"/>
<circle cx="54" cy="42" r="7" fill="none" stroke="${S.mark_ink}" stroke-width="2.4" stroke-dasharray="33 11" stroke-linecap="round" transform="rotate(-60 54 42)"/>
<circle cx="54" cy="42" r="2" fill="${S.mark_ink}"/>
<text x="78" y="47.5" font-family="${SANS}" font-size="16" font-weight="700" fill="${C.ink}">${esc(F.name)}</text>
<text x="40" y="86" font-family="${MONO}" font-size="11" font-weight="600" letter-spacing="1.6" fill="${S.gold}">${esc(F.eyebrow)}</text>
${F.headline.map((line, i) => `<text x="40" y="${127 + i * 41}" font-family="${SANS}" font-size="38" font-weight="700" letter-spacing="-1.1" fill="${C.ink}">${spans(line, (s) => (s.accent ? ` fill="${S.gold}"` : ''))}</text>`).join('')}
${F.description.map((line, i) => `<text x="40" y="${200 + i * 21}" font-family="${SANS}" font-size="14.5" fill="${C.soft}">${spans(line, (s) => (s.em ? ` fill="${C.ink}" font-weight="700"` : ''))}</text>`).join('')}
<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${C.muted}" stroke-width="1.6" stroke-dasharray="1 7" stroke-linecap="round"/>
<path d="M${a0} A${r} ${r} 0 ${end + 90 > 180 ? 1 : 0} 1 ${a1}" fill="none" stroke="${S.gold}" stroke-width="3.4" stroke-linecap="round" filter="url(#soft)"/>
<circle cx="${a1[0]}" cy="${a1[1]}" r="5" fill="${S.sun[0]}" filter="url(#glow)"/>
${nodes}
<text x="${cx + 2}" y="${cy + 2}" text-anchor="middle" font-family="${SANS}" font-size="26" font-weight="700" letter-spacing="5" fill="${C.ink}">${esc(R.word)}</text>
${R.caption.map((line, i) => `<text x="${cx}" y="${cy + 21 + i * 13}" text-anchor="middle" font-family="${SANS}" font-size="10" fill="${C.soft}">${esc(line)}</text>`).join('')}
<text x="40" y="285" font-family="${MONO}" font-size="12.5" xml:space="preserve">${steps}</text>
${F.aside.split('\n').map((line, i) => `<text x="40" y="${307 + i * 16}" font-family="${MONO}" font-size="11.5" fill="${C.soft}">${esc(line)}</text>`).join('')}
</svg></div></body></html>`;
  return { HTML, DRAW: '0' };
};

// One small task: the banner's look on a narrow canvas, so the words stay readable on a phone. A dotted rail joins the
// numbered steps; the person's steps are gold. Each text carries the width it may use (data-w), and the page throws
// when a text is wider.
const stepsPicture = () => {
  const W = F.width, TOP = 150, ROW = 64, BOX = 54, H = TOP + F.steps.length * ROW + 34 + DAWN;
  const SANS = 'Arial,Helvetica Neue,Helvetica,sans-serif';
  const text = (x, y, size, fill, inner, w, extra = '') => `<text x="${x}" y="${y}" font-family="${SANS}" font-size="${size}" fill="${fill}" data-w="${w}"${extra}>${inner}</text>`;
  const step = (s, i) => {
    const y = TOP + i * ROW, mid = y + BOX / 2, edge = s.you ? SKY.gold : C.edge;
    return (i ? `<path d="M38 ${mid - ROW + 15} V${mid - 15}" stroke="${C.muted}" stroke-width="1.6" stroke-dasharray="1 7" stroke-linecap="round"/>` : '')
      + `<circle cx="38" cy="${mid}" r="13" fill="${SKY.node}" stroke="${s.you ? SKY.gold : C.muted}" stroke-width="${s.you ? 2.2 : 1.5}"/>`
      + `<text x="38" y="${mid + 4.5}" text-anchor="middle" font-family="${SANS}" font-size="13" font-weight="700" fill="${s.you ? SKY.gold : C.soft}">${i + 1}</text>`
      + `<rect x="64" y="${y}" width="${W - 88}" height="${BOX}" rx="12" fill="${C.fill[s.you ? 'you' : 'script']}" stroke="${edge}" stroke-width="1.5"/>`
      + text(78, y + 23, 17, s.you ? SKY.gold : C.ink, esc(s.t), W - 114, ' font-weight="700"')
      + text(78, y + 43, 14.5, C.soft, esc(s.line), W - 114);
  };
  const HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8"><style>body{margin:0;background:${SKY.top}}.figure{width:${W}px;height:${H}px}svg{display:block}</style></head><body><div class="figure">
<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${SKY.top}"/><stop offset=".55" stop-color="${SKY.middle}"/><stop offset="1" stop-color="${SKY.low}"/></linearGradient></defs>
<rect width="${W}" height="${H}" fill="url(#bg)"/>${starArt(W, TOP)}${dawnArt(W, H - DAWN)}
<rect x="24" y="22" width="28" height="28" rx="8" fill="${SKY.mark}" stroke="${SKY.mark_line}" stroke-width="1"/>
<circle cx="38" cy="36" r="7" fill="none" stroke="${SKY.mark_ink}" stroke-width="2.4" stroke-dasharray="33 11" stroke-linecap="round" transform="rotate(-60 38 36)"/>
<circle cx="38" cy="36" r="2" fill="${SKY.mark_ink}"/>
${text(62, 41.5, 16, C.ink, esc(F.name), W - 86, ' font-weight="700"')}
${F.headline.map((line, i) => text(24, 90 + i * 37, 32, C.ink, line.map((s) => `<tspan${s.accent ? ` fill="${SKY.gold}"` : ''}>${esc(s.t)}</tspan>`).join(''), W - 48, ' font-weight="700" letter-spacing="-.8"')).join('')}
${F.steps.map(step).join('')}
${text(24, TOP + F.steps.length * ROW + 16, 14.5, C.soft, esc(F.footer), W - 48)}
</svg></div></body></html>`;
  const CHECK = `(() => { const bad = [...document.querySelectorAll('text[data-w]')].filter((t) => t.getComputedTextLength() > +t.dataset.w + 0.5).map((t) => t.textContent + ' ' + Math.round(t.getComputedTextLength()) + '>' + t.dataset.w); if (bad.length) throw new Error('text wider than its box: ' + bad.join('; ')); })()`;
  return { HTML, DRAW: CHECK };
};

// The same steps for a wide screen, the size of the banner: two rows, read left to right. The words are those of the
// narrow picture (F.words); a line is wrapped here, and the page throws when a text is wider than its box.
const stepsWide = () => {
  const T = JSON.parse(readFileSync(path.join(HERE, `${F.words}.json`), 'utf8'));
  const W = F.width, H = F.height, N = F.columns, GAP = 22, LEFT = 24, BOXW = (W - 2 * LEFT - (N - 1) * GAP) / N, BOXH = 86;
  const SANS = 'Arial,Helvetica Neue,Helvetica,sans-serif';
  const text = (x, y, size, fill, inner, w, extra = '') => `<text x="${x}" y="${y}" font-family="${SANS}" font-size="${size}" fill="${fill}" data-w="${w}"${extra}>${inner}</text>`;
  const wrap = (line) => line.split(' ').reduce((rows, word) => {
    const last = rows[rows.length - 1];
    if (last && `${last} ${word}`.length <= 22) rows[rows.length - 1] = `${last} ${word}`;
    else rows.push(word);
    return rows;
  }, []);
  const step = (s, i) => {
    const x = LEFT + (i % N) * (BOXW + GAP), y = 108 + Math.floor(i / N) * (BOXH + 14), edge = s.you ? SKY.gold : C.edge;
    const arrow = i % N === N - 1 ? '' : `<path d="M${x + BOXW + 6} ${y + BOXH / 2 - 5} l7 5 l-7 5" fill="none" stroke="${C.muted}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>`;
    return `<rect x="${x}" y="${y}" width="${BOXW}" height="${BOXH}" rx="12" fill="${C.fill[s.you ? 'you' : 'script']}" stroke="${edge}" stroke-width="1.5"/>${arrow}`
      + `<circle cx="${x + 20}" cy="${y + 22}" r="11" fill="${SKY.node}" stroke="${s.you ? SKY.gold : C.muted}" stroke-width="${s.you ? 2 : 1.5}"/>`
      + `<text x="${x + 20}" y="${y + 26}" text-anchor="middle" font-family="${SANS}" font-size="12" font-weight="700" fill="${s.you ? SKY.gold : C.soft}">${i + 1}</text>`
      + text(x + 38, y + 28, 16, s.you ? SKY.gold : C.ink, esc(s.t), BOXW - 44, ' font-weight="700"')
      + wrap(s.line).map((row, at) => text(x + 12, y + 53 + at * 18, 14, C.soft, esc(row), BOXW - 20)).join('');
  };
  const headline = T.headline.flatMap((line, i) => (i ? [{ t: ' ' }, ...line] : line));
  const HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8"><style>body{margin:0;background:${SKY.top}}.figure{width:${W}px;height:${H}px}svg{display:block}</style></head><body><div class="figure">
<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${SKY.top}"/><stop offset=".55" stop-color="${SKY.middle}"/><stop offset="1" stop-color="${SKY.low}"/></linearGradient></defs>
<rect width="${W}" height="${H}" fill="url(#bg)"/>${starArt(W, 100)}${dawnArt(W, H - DAWN)}
<rect x="${LEFT}" y="14" width="28" height="28" rx="8" fill="${SKY.mark}" stroke="${SKY.mark_line}" stroke-width="1"/>
<circle cx="${LEFT + 14}" cy="28" r="7" fill="none" stroke="${SKY.mark_ink}" stroke-width="2.4" stroke-dasharray="33 11" stroke-linecap="round" transform="rotate(-60 ${LEFT + 14} 28)"/>
<circle cx="${LEFT + 14}" cy="28" r="2" fill="${SKY.mark_ink}"/>
${text(LEFT + 38, 33.5, 16, C.ink, esc(T.name), 400, ' font-weight="700"')}
${text(LEFT, 84, 32, C.ink, headline.map((s) => `<tspan${s.accent ? ` fill="${SKY.gold}"` : ''} xml:space="preserve">${esc(s.t)}</tspan>`).join(''), W - 2 * LEFT, ' font-weight="700" letter-spacing="-.8"')}
${T.steps.map(step).join('')}
${text(LEFT, 326, 14.5, C.soft, esc(T.footer), W - 2 * LEFT)}
</svg></div></body></html>`;
  const CHECK = `(() => { const bad = [...document.querySelectorAll('text[data-w]')].filter((t) => t.getComputedTextLength() > +t.dataset.w + 0.5).map((t) => t.textContent + ' ' + Math.round(t.getComputedTextLength()) + '>' + t.dataset.w); if (bad.length) throw new Error('text wider than its box: ' + bad.join('; ')); })()`;
  return { HTML, DRAW: CHECK };
};

// The skills-and-agents picture: one SVG from skills-and-agents.json, which tools/gen_skills_picture.py writes with
// every position. Each skill is a box, each agent a chip under the skill that starts it, coloured by its model group.
// Every text carries the width it may use (data-w); after drawing, the page throws when a text is wider.
const catalogPicture = () => {
  const W = F.width, H = F.height, G = F.groups;
  const mark = (x, y, g) => `<circle cx="${x}" cy="${y}" r="8.5" fill="${C[G[g]]}"/><text x="${x}" y="${y + 4.5}" text-anchor="middle" font-family="${SANS}" font-size="13" font-weight="800" fill="${C.on_accent}">${g[0].toUpperCase()}</text>`;
  const SANS = 'Inter,system-ui,-apple-system,Segoe UI,Helvetica,Arial,sans-serif', MONO = 'JetBrains Mono,ui-monospace,DejaVu Sans Mono,Menlo,Consolas,monospace';
  const text = (x, y, size, weight, fill, s, w, extra = '') => `<text x="${x}" y="${y}" font-family="${SANS}" font-size="${size}" font-weight="${weight}" fill="${fill}" data-w="${w}"${extra}>${esc(s)}</text>`;
  const skill = (b) => `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="12" fill="${C.fill[b.fill]}" stroke="${C.edge}" stroke-width="1.5"/>`
    + `<path d="M${b.x + 14} ${b.y + 1} H${b.x + b.w - 14}" stroke="${C[G.lead]}" stroke-width="3" stroke-linecap="round"/>`
    + `<circle cx="${b.x + 20}" cy="${b.y + 24}" r="11" fill="${C.paper}" stroke="${C[G.lead]}" stroke-width="1.8"/>`
    + `<text x="${b.x + 20}" y="${b.y + 28}" text-anchor="middle" font-family="${MONO}" font-size="11" font-weight="700" fill="${C.ink}">${b.n}</text>`
    + text(b.x + 38, b.y + 29, 14.5, 700, C.ink, b.name, b.w - 46)
    + b.lines.map((l, i) => text(b.x + 12, b.y + 52 + i * 17, 13, 500, C.soft, l, b.w - 18)).join('');
  const chip = (c) => {
    const k = C[G[c.group]], mid = c.y + c.h / 2;
    return `<path d="M${c.x - 6} ${c.y - 4} V${mid} H${c.x}" fill="none" stroke="${C.edge}" stroke-width="1.5"/>`
      + `<rect x="${c.x}" y="${c.y}" width="${c.w}" height="${c.h}" rx="${c.h / 2 > 13 ? 13 : c.h / 2}" fill="${C.deep}" stroke="${k}" stroke-width="1.6"/>`
      + mark(c.x + 13, mid, c.group)
      + c.lines.map((l, i) => text(c.x + 25, mid + 4.5 + (i - (c.lines.length - 1) / 2) * 15, 13, 600, C.ink, l, c.w - 28)).join('');
  };
  const spine = F.skills.map((b) => {
    const mine = F.agents.filter((c) => c.skill === b.name);
    return mine.length ? `<path d="M${mine[0].x - 6} ${b.y + b.h} V${mine[mine.length - 1].y + mine[mine.length - 1].h / 2}" fill="none" stroke="${C.edge}" stroke-width="1.5"/>` : '';
  }).join('');
  const K = F.key, groups = Object.keys(G).filter((g) => g !== 'lead');
  const key = `<rect x="${K.x}" y="${K.y}" width="${K.w}" height="${K.h}" rx="12" fill="none" stroke="${C.edge}" stroke-width="1.5" stroke-dasharray="5 4"/>`
    + `<text x="${K.x + 14}" y="${K.y + 22}" font-family="${MONO}" font-size="13" font-weight="700" letter-spacing="2" fill="${C.accent}" data-w="${K.w - 20}">KEY</text>`
    + text(K.x + 14, K.y + 42, 13, 600, C.soft, F.legend.agents, K.w - 20)
    + groups.map((g, i) => mark(K.x + 22, K.y + 62 + i * 20, g) + text(K.x + 36, K.y + 66 + i * 20, 13, 600, C.ink, g, K.w - 44)).join('')
    + `<path d="M${K.x + 14} ${K.y + 62 + groups.length * 20} h13" stroke="${C[G.lead]}" stroke-width="3" stroke-linecap="round"/>`
    + text(K.x + 36, K.y + 66 + groups.length * 20, 13, 600, C.ink, F.legend.lead, K.w - 44);
  const Q = F.guards;
  const guards = `<rect x="${Q.x}" y="${Q.y}" width="${Q.w}" height="${Q.h}" rx="${Q.h / 2}" fill="${C.deep}" stroke="${C.edge}" stroke-width="1.5"/>`
    + `<text x="${Q.x + Q.w / 2}" y="${Q.y + Q.h / 2 + 4.5}" text-anchor="middle" font-family="${SANS}" font-size="14" font-weight="600" fill="${C.soft}" data-w="${Q.w - 24}">${esc(Q.text)}</text>`;
  const HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8"><style>body{margin:0;background:${SKY.top}}.figure{width:${W}px;height:${H}px}svg{display:block}</style></head><body><div class="figure">
<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${SKY.top}"/><stop offset=".55" stop-color="${SKY.middle}"/><stop offset="1" stop-color="${SKY.low}"/></linearGradient></defs>
<rect width="${W}" height="${H}" fill="url(#bg)"/>${starArt(W, H - DAWN)}${dawnArt(W, H - DAWN)}
<circle cx="36" cy="38" r="9" fill="none" stroke="${C.accent}" stroke-width="3.2" stroke-dasharray="42 15" stroke-linecap="round" transform="rotate(-60 36 38)"/>
<circle cx="36" cy="38" r="2.6" fill="${C.accent}"/>
${text(56, 44, 20, 800, C.ink, F.title, 400)}
<text x="${W - 24}" y="43" text-anchor="end" font-family="${MONO}" font-size="14" font-weight="700" fill="${C.accent}" data-w="320">${F.counts.skills} SKILLS · ${F.counts.agents} AGENTS</text>
<path d="M24 64 H${W - 24}" stroke="${C.line}" stroke-width="1"/>
${F.sections.map((z) => `<text x="${z.x}" y="${z.y + 6}" font-family="${MONO}" font-size="13" font-weight="700" letter-spacing="2" fill="${C.accent}" data-w="300">${esc(z.label.toUpperCase())}</text>`).join('')}
${spine}${F.skills.map(skill).join('')}${F.agents.map(chip).join('')}
${key}${guards}
</svg></div></body></html>`;
  const CHECK = `(() => { const bad = [...document.querySelectorAll('text[data-w]')].filter((t) => t.getComputedTextLength() > +t.dataset.w + 0.5).map((t) => t.textContent + ' ' + Math.round(t.getComputedTextLength()) + '>' + t.dataset.w); if (bad.length) throw new Error('text wider than its box: ' + bad.join('; ')); })()`;
  return { HTML, DRAW: CHECK };
};

const { HTML, DRAW } = F.layout === 'steps-wide' ? stepsWide() : F.layout === 'steps' ? stepsPicture() : F.layout === 'catalog' ? catalogPicture() : F.layout === 'hero' ? heroBanner() : F.layout === 'board' ? boardFlow() : F.layout === 'project' ? projectFlow() : singleRun();

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ['--no-sandbox'] });
const page = await (await browser.newContext({ deviceScaleFactor: 2 })).newPage();
await page.setViewportSize({ width: 880, height: 800 });
await page.setContent(HTML, { waitUntil: 'networkidle' });
const fonts = ['16px "Instrument Sans"', '600 16px "Instrument Sans"', '14px "JetBrains Mono"'];
const loaded = await page.evaluate(async (list) => { await Promise.all(list.map((f) => document.fonts.load(f))); return list.map((f) => document.fonts.check(f)); }, fonts);
if (!['hero', 'catalog', 'steps', 'steps-wide'].includes(F.layout) && !loaded.every(Boolean)) throw new Error(`fonts missing (Instrument Sans / JetBrains Mono): ${loaded}`);
if (['project', 'board', undefined].includes(F.layout)) await page.evaluate(FITS);
await page.evaluate(DRAW);
const out = path.join(process.env.OUT_DIR || HERE, `${NAME}.png`);
await page.locator('.figure').screenshot({ path: out });
await browser.close();
console.log(out);
