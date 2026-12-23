// Draws a figure, <name>.svg, from <name>.json: real text at real size, one SVG that loads no font and nothing else
// from outside. Every word comes from the JSON. The boards are laid out by the browser and written as SVG (to-svg.mjs):
// engineering-loop.json is the single-run figure; "layout": "project" is a vertical flow of cards in two columns
// (overview, guardrails and the three parts of the project figure) whose arrows the JSON lists. hero, small-task and
// bigger-work are the README's cover and steps ("cover", "cards" and their "-narrow" forms for phones), drawn by
// mould.mjs; skills-and-agents.json ("layout": "catalog") is written by tools/gen_skills_picture.py.
// Usage: node docs/assets/engineering-loop.mjs [name]   (default engineering-loop; needs `playwright`;
// CHROMIUM=/path uses a preinstalled Chromium)
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { cards, cardsNarrow, CHECK, cover, coverNarrow, ground, mark, MONO, SANS, spans, STARFREE } from './mould.mjs';
import { LABELS, TO_SVG } from './to-svg.mjs';

// require, not import: it also finds a Playwright installed globally (NODE_PATH).
const { chromium } = createRequire(import.meta.url)('playwright');
const HERE = path.dirname(fileURLToPath(import.meta.url));
const NAME = process.argv[2] || 'engineering-loop';
if (!/^[\w-]+$/.test(NAME)) throw new Error(`not a figure name: ${NAME}`);
const figure = (name) => JSON.parse(readFileSync(path.join(HERE, `${name}.json`), 'utf8'));
const F = figure(NAME);
// Every colour comes from palette.json, the one palette of all the figures.
const C = figure('palette');
const M = C.mould;
const SKY = C.sky;
// The boards' cards are the mould's white cards; a card only the person acts in is gold.
const CARD_TINT = { human: M.you_fill, you: M.you_fill, specs: C.card_specs, production: C.card_production };
const P = { ink: C.ink, soft: M.lede, line: C.arrow, flow: C.flow, band: C.band, fill: Object.fromEntries(Object.keys(C.fill).map((k) => [k, CARD_TINT[k] || M.card])) };
const person = (fill) => (fill === 'human' || fill === 'you' ? ' person' : '');
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');

// The strip under all words where the mould's sunrise is.
const DAWN = 84;

// The mould's heading, at this picture's width: the mark, one small gold line, a headline with its last part in gold.
const heading = (H, intro) => `<div class="heading"><div class="brow"><svg width="28" height="28" viewBox="0 0 38 38">${mark(C, 0, 0)}</svg><span class="mono">${esc(H.eyebrow)}</span></div>`
  + `<h1>${H.headline.map((s) => `<span${s.accent ? ' class="accent"' : ''}>${esc(s.t)}</span>`).join('')}</h1>${intro ? `<div class="intro">${esc(intro)}</div>` : ''}</div>`;

// GitHub's column shows a picture 838 px wide: there a label is at least 13 px and every other word at least 15 px.
const COLUMN = 838, LEAST = 15, LEAST_LABEL = 13;

// Runs in the page before the arrows are drawn: throws when a line lies outside its box or a word is too small.
const FITS = `(() => {
  const bad = [], rect = (e) => e.getBoundingClientRect(), name = (e) => e.id || e.textContent.slice(0, 30);
  const wide = document.querySelector('.figure').getBoundingClientRect().width;
  document.querySelectorAll('.figure *').forEach((e) => {
    if (e instanceof SVGElement || ![...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) return;
    const least = e.closest('${LABELS}') ? ${LEAST_LABEL} : ${LEAST};
    if (parseFloat(getComputedStyle(e).fontSize) * ${COLUMN} / wide < least) bad.push('text under ' + least + ' px at 838: ' + e.textContent.slice(0, 30));
  });
  document.querySelectorAll('h1').forEach((e) => { if (e.scrollWidth > e.clientWidth + 1) bad.push('headline too wide: ' + e.textContent); });
  document.querySelectorAll('.card').forEach((card) => {
    const c = rect(card);
    card.querySelectorAll('.name,.line,.badge,.cycle,.where,.chips,.agent,.caption').forEach((e) => {
      const r = rect(e);
      if (r.bottom > c.bottom - 4 || r.right > c.right - 4 || e.scrollWidth > e.clientWidth + 1) bad.push('outside its box: ' + name(card) + ' / ' + e.textContent.slice(0, 30));
    });
  });
  const placed = [...document.querySelectorAll('.card,.actors')];
  placed.forEach((a, i) => placed.slice(i + 1).forEach((b) => {
    if (a.contains(b) || b.contains(a)) return;
    const p = rect(a), q = rect(b);
    if (p.left < q.right && q.left < p.right && p.top < q.bottom && q.top < p.bottom) bad.push('overlap: ' + name(a) + ' / ' + name(b));
  }));
  if (bad.length) throw new Error(bad.join('; '));
})()`;

// Every shadow goes under every card and arrow, so that no shadow falls on a neighbour (as in mould.mjs).
const SHADES = `(() => {
  const box = document.querySelector('.grid'), at = box.getBoundingClientRect();
  box.prepend(...[...box.querySelectorAll('.card')].map((card) => {
    const r = card.getBoundingClientRect(), shade = document.createElement('div');
    shade.className = 'shade';
    shade.dataset.fill = getComputedStyle(card).backgroundColor;
    shade.style.cssText = 'left:' + (r.left - at.left) + 'px;top:' + (r.top - at.top) + 'px;width:' + r.width + 'px;height:' + r.height + 'px';
    return shade;
  }));
})()`;

// Runs after the arrows are drawn: throws when a label lies on a card, a sign or another label, or when something
// lies on an arrow's head.
const CLEAR = `(() => {
  const bad = [], from = document.querySelector('.grid').getBoundingClientRect();
  const at = (e) => { const r = e.getBoundingClientRect(); return [r.left - from.left, r.top - from.top, r.right - from.left, r.bottom - from.top].map(Math.round).join(','); };
  const name = (e) => (e.id || e.textContent.slice(0, 30)) + ' [' + at(e) + ']';
  const meet =(p, q) => p.left < q.right - .5 && q.left < p.right - .5 && p.top < q.bottom - .5 && q.top < p.bottom - .5;
  const labels = [...document.querySelectorAll('.label')], things = [...document.querySelectorAll('.card,.actors,.tag')];
  labels.forEach((label, i) => things.concat(labels.slice(i + 1)).forEach((e) => {
    if (meet(label.getBoundingClientRect(), e.getBoundingClientRect())) bad.push('label on something: ' + name(label) + ' / ' + name(e));
  }));
  // a band's tag stands clear of every sign, card and line of the heading
  document.querySelectorAll('.tag').forEach((tag) => document.querySelectorAll('.card,.actors,.intro').forEach((e) => {
    if (meet(tag.getBoundingClientRect(), e.getBoundingClientRect())) bad.push('tag on something: ' + name(tag) + ' / ' + name(e));
  }));
  document.querySelectorAll('.grid > svg > path').forEach((path) => {
    const at = path.ownerSVGElement.getBoundingClientRect(), long = path.getTotalLength();
    const end = path.getPointAtLength(long), back = path.getPointAtLength(long - 9);
    // the tip touches its own target's edge: the box stops a pixel short of it and takes the head's width across
    const along = Math.abs(end.x - back.x) > Math.abs(end.y - back.y), x = end.x - (end.x - back.x) / 9, y = end.y - (end.y - back.y) / 9;
    const wide = along ? 0 : 4, tall = along ? 4 : 0;
    const head = { left: at.left + Math.min(x, back.x) - wide, right: at.left + Math.max(x, back.x) + wide,
      top: at.top + Math.min(y, back.y) - tall, bottom: at.top + Math.max(y, back.y) + tall };
    labels.concat(things).forEach((e) => { if (meet(head, e.getBoundingClientRect())) bad.push('arrow head under: ' + name(e)); });
  });
  // no label and no loop's tag lies on a frame's dashed side
  document.querySelectorAll('.frame').forEach((frame) => {
    const f = frame.getBoundingClientRect();
    document.querySelectorAll('.label,.tag.outer').forEach((e) => [f.left, f.right - 2].forEach((x) => {
      if (meet({ left: x, right: x + 2, top: f.top, bottom: f.bottom }, e.getBoundingClientRect())) bad.push('on a dashed line: ' + name(e));
    }));
  });
  if (bad.length) throw new Error(bad.join('; '));
})()`;

const CSS = `
*{box-sizing:border-box}
body{margin:0;background:${SKY.top};color:${P.ink};font-family:${SANS}}
.mono{font-family:${MONO}}
.figure{position:relative;width:838px;padding:28px 20px ${DAWN}px;background:${SKY.top}}
.figure>.ground{position:absolute;left:0;top:0;z-index:0}
.figure>:not(svg){position:relative;z-index:1}
.heading{margin:0 8px 44px}
.intro+*{margin:0}.heading:has(.intro){margin-bottom:76px}
.brow{display:flex;align-items:center;gap:9px;font-size:15px;line-height:19px;color:${C.accent}}
h1{margin:12px 0 0;font-size:30px;line-height:36px;font-weight:700;letter-spacing:-.8px;white-space:nowrap}
h1 .accent{color:${C.accent}}
.intro{font-size:15px;line-height:20px;color:${P.soft};margin-top:10px}
.grid{position:relative;display:grid;grid-template-columns:10px 262px 60px 236px 70px 8px 8px 144px 0;row-gap:60px;align-items:start}
.frame{border:2px dashed ${P.line};border-radius:18px;align-self:stretch;position:relative;margin:-30px 0 -18px}
.frame b{position:absolute;left:16px;top:-12px;padding:0 8px;border-radius:6px;background:${SKY.top};color:${P.soft};font-size:15px;font-weight:700;line-height:19px;white-space:nowrap}
.frame.repo b{left:6px;padding:0 5px}
.band{align-self:stretch;margin:-22px -8px -12px;border:1.5px dashed ${P.line};border-radius:16px;background:${P.band};position:relative}
.tag{display:inline-flex;align-items:center;gap:6px;padding:2px 9px;border-radius:999px;font-size:14px;line-height:18px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;white-space:nowrap;background:${SKY.top};color:${P.ink};border:1.5px solid ${P.line}}
.tag .mono{font-size:14px;color:${P.soft};font-weight:400;letter-spacing:0;text-transform:none}
.band .tag{position:absolute;left:14px;top:-11px}
.band.person .tag{color:${C.accent};border-color:${C.accent}}
.tag.outer{border-color:${P.flow};position:absolute;z-index:3}
.cycle{display:flex;align-items:flex-start;gap:6px;margin-top:8px;font-size:15px;line-height:19px;font-weight:700;color:${M.title}}
.cycle i{flex:none;font-style:normal;font-size:15px;line-height:18px}
.swatch.loop{border-style:dashed;border-color:${P.line};background:${P.band}}
.glyph{flex:none;width:14px;text-align:center;font-size:15px;line-height:16px}
.stroke{flex:none;width:14px;height:0;border-top:3px solid ${P.flow}}
.card{position:relative;z-index:2;border:2px solid ${M.card};border-radius:13px;padding:10px 12px 9px;color:${M.text}}
.shade{position:absolute;z-index:1;border-radius:13px;box-shadow:0 7px 20px ${M.shade}73}
.card.person{border-color:${C.accent}}
.card.agentbox{border-color:${C.agent_sign}}
.card .name{font-size:16px;font-weight:700;line-height:20px;color:${M.title}}
.card .line{font-size:15px;line-height:19px;margin-top:5px}
.where{font-size:14px;line-height:18px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:${M.quiet};margin-top:6px}
.swatch{flex:none;width:12px;height:12px;border-radius:4px;border:1.5px solid ${P.line}}
.badge{display:flex;align-items:flex-start;gap:7px;margin-top:5px;padding:3px 9px;border-radius:11px;background:${M.quiet_fill};font-size:15px;line-height:19px;font-weight:700;color:${M.title}}
.card.person .badge{background:${M.card}}
.diamond{flex:none;width:9px;height:9px;margin:5px 1px 0;transform:rotate(45deg);border:2px solid ${M.quiet}}
.badge .glyph{margin-top:1px}
.badge.script{color:${M.quiet}}
.badge.gate,.card.person .badge.gate{color:${C.gate_ink};background:${C.gate_fill}}
.badge.gate .diamond{border-color:${C.gate_ink};background:${C.gate_ink}}
.chips{display:flex;flex-wrap:wrap;gap:5px;margin-top:6px}
.chips .badge{margin-top:0}
.caption{font-size:14px;line-height:18px;font-weight:700;color:${M.quiet};margin-top:8px}
.caption:first-child{margin-top:0}
.agent{display:inline-flex;align-items:center;gap:6px;padding:3px 9px;border-radius:999px;background:${M.quiet_fill};color:${M.title};font-size:14px;line-height:19px;font-weight:700;white-space:nowrap}
.dot{flex:none;width:8px;height:8px;border-radius:50%;background:${C.agent_ink}}
.badge.client .dot{background:${M.title};margin-top:6px}
.grid svg{position:absolute;left:0;top:0;z-index:1;overflow:visible}
.label{position:absolute;z-index:3;font-size:14px;line-height:18px;font-weight:700;color:${P.soft};white-space:nowrap;background:${SKY.middle};border-radius:4px;padding:0 3px}
.actors{position:absolute;right:8px;top:-20px;display:flex;gap:4px;z-index:4}
.ico{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;border-radius:50%;background:var(--c);--bg:var(--c);color:${C.on_accent};flex:none}
.ico svg{position:static;overflow:hidden}.ico.human{--c:${C.accent}}.ico.agent{--c:${C.agent_sign}}.ico.script{--c:${C.ok}}
.actor{padding:2px 8px;border-radius:999px;font-size:14px;line-height:18px;font-weight:700;letter-spacing:.02em;white-space:nowrap;border:1.5px dashed ${P.line};background:${SKY.top};color:${P.ink}}
.below{margin-top:40px;padding:0 8px}
.keys.wrap{display:flex;flex-wrap:wrap;gap:0 22px}
.key{display:flex;align-items:center;gap:12px;font-size:15px;line-height:20px;color:${P.soft};margin-top:10px}
.key .diamond{width:11px;height:11px;margin:0;border-color:${P.soft}}.key .diamond.gate{border-color:${C.gate_sign};background:${C.gate_sign}}
.key .dot{width:10px;height:10px;background:${C.agent_sign}}.key .dot.client{background:${P.ink}}.key .glyph{color:${P.ink}}
.eyebrow{font-family:${MONO};font-size:15px;letter-spacing:.06em;text-transform:uppercase;color:${P.soft};margin-top:26px}
.rules{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:12px}
.rule{padding:5px 11px;border-radius:999px;background:${M.tag};color:${P.ink};font-size:15px;line-height:19px;font-weight:700;white-space:nowrap}
.own{display:inline-flex;gap:8px;padding:4px 11px;border:1.5px dashed ${P.line};border-radius:999px;color:${P.ink};font-size:15px;line-height:19px;font-weight:700;white-space:nowrap}
.own span{font-weight:400;color:${P.soft}}
.footer{font-size:17px;line-height:23px;color:${P.ink};margin-top:22px}
.note{font-size:15px;line-height:20px;color:${P.ink};margin-top:14px;padding:9px 13px;border:1.5px dashed ${P.line};border-radius:12px}
`;

const markers = `<defs>
<marker id="end" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto"><path d="M1 1 L9 5 L1 9" fill="none" stroke="${P.line}" stroke-width="1.7"/></marker>
<marker id="outer-end" markerWidth="8" markerHeight="8" refX="6.4" refY="4" orient="auto"><path d="M1 1 L7 4 L1 7" fill="none" stroke="${P.flow}" stroke-width="1.4"/></marker>
</defs>`;

const singleRun = () => {
  const lands = (id, r, row) => card(id, r.where === 'specs repo' ? P.fill.specs : P.fill.production, r.name, r.line, row, 8, `<div class="where">${esc(r.where)}</div>`);
  const card = (id, fill, name, line, row, col, inner = '') =>
    `<div class="card${id === 'you' ? ' person' : ''}" id="${id}" style="grid-row:${row};grid-column:${col};background:${fill}"><div class="name">${esc(name)}</div><div class="line">${esc(line)}</div>${inner}</div>`;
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
    const line = (d, outer) => { const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', d.replace(/[0-9]+[.][0-9]+/g, (v) => Math.round(v))); p.setAttribute('fill', 'none'); p.setAttribute('stroke', outer ? '${P.flow}' : '${P.line}'); p.setAttribute('stroke-width', outer ? '2.6' : '1.8'); p.setAttribute('marker-end', outer ? 'url(#outer-end)' : 'url(#end)'); svg.appendChild(p); };
    const label = (text, x, y, anchor) => { const e = document.createElement('div'); e.className = 'label'; e.textContent = text; grid.appendChild(e); const w = e.getBoundingClientRect().width; e.style.left = (anchor === 'center' ? x - w / 2 : anchor === 'right' ? x - w : x) + 'px'; e.style.top = (y - 9) + 'px'; };
    const you = box('you'), orch = box('orchestrator'), first = box('stage-' + F.ids[0]);
    line('M' + you.r + ' ' + (you.y + 28) + ' H' + orch.x); label(F.arrows.ask, (you.r + orch.x) / 2, you.y + 14, 'center');
    line('M' + (orch.x + 24) + ' ' + orch.b + ' V' + first.y, true);
    const outer = document.getElementById('outer'); outer.style.left = (orch.x + 12 - outer.offsetWidth) + 'px'; outer.style.top = (orch.b + 4) + 'px';
    label(F.arrows.run, orch.x + 38, orch.b + 38, 'left');
    const branch = box('branch'); line('M' + orch.r + ' ' + (orch.y + 28) + ' H' + branch.x); label(F.arrows.branch, orch.r + 34, orch.y + 14, 'center');
    F.ids.forEach((id, i) => {
      const s = box('stage-' + id), a = box('agents-' + id), r = box('repo-' + id), y = s.y + 30;
      line('M' + s.x + ' ' + (s.y + 22) + ' H' + a.r); label(F.arrows.start, (s.x + a.r) / 2, s.y + 9, 'center');
      line('M' + a.r + ' ' + (s.y + 40) + ' H' + s.x); label(F.arrows.back_files, (s.x + a.r) / 2, s.y + 54, 'center');
      line('M' + s.r + ' ' + y + ' H' + r.x); label(i === F.ids.length - 1 ? F.arrows.open : F.arrows.commit, s.r + 34, y - 16, 'center');
      if (i === 0) return;
      const up = box('stage-' + F.ids[i - 1]);
      line('M' + (s.x + 24) + ' ' + up.b + ' V' + s.y, true);
      if (id === 'verify') { line('M' + (s.r - 30) + ' ' + s.y + ' V' + up.b, true); label(F.arrows.back, s.r - 42, up.b + 13, 'right'); }
    });
  })()`;

  const HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8">
  <style>${CSS}</style></head><body><div class="figure">
  ${heading(F)}
  <div class="grid">
  <svg xmlns="http://www.w3.org/2000/svg">${markers}</svg>
  <div class="frame" style="grid-row:1/${last + 1};grid-column:1/6"><b>${esc(F.frame)}</b></div>
  <div class="frame repo" style="grid-row:1/${last + 1};grid-column:7/10"><b>${esc(F.repo_frame)}</b></div>
  ${card('you', P.fill.you, F.you.name, F.you.line, 1, 2)}${lands('branch', F.branch, 1)}${card('orchestrator', P.fill.orchestrator, F.orchestrator.name, F.orchestrator.line, 1, 4)}
  <span id="outer" class="tag outer">${esc(F.outer.tag)}<span class="mono">${esc(F.outer.skill)}</span></span>
  ${rows}
  </div>
  <div class="below">
  <div class="key"><span class="diamond gate"></span>${esc(F.key.gate)}</div>
  <div class="key"><span class="diamond"></span>${esc(F.key.script)}</div>
  <div class="key"><span class="stroke"></span>${esc(F.key.outer)}</div>
  <div class="key"><span class="swatch loop"></span>${esc(F.key.inner)}</div>
  <div class="key"><span class="dot"></span>${esc(F.key.agent)}</div>
  <div class="key"><span class="swatch" style="background:${P.fill.production}"></span>${esc(F.key.production)}</div>
  <div class="key"><span class="swatch" style="background:${P.fill.specs}"></span>${esc(F.key.specs)}</div>
  <div class="eyebrow">${esc(F.rules_title)}</div>
  <div class="rules">${F.rules.map((r) => `<span class="rule">${esc(r)}</span>`).join('')}<span class="own">${esc(F.optional.label)}<span>${esc(F.optional.line)}</span></span></div>
  <div class="footer">${esc(F.footer)}</div>
  ${F.project_note ? `<div class="note">${esc(F.project_note)}</div>` : ''}
  </div></div></body></html>`;
  return { HTML, DRAW };
};

// Who does a step: a simple vector icon drawn here, one per actor; a word pill where no icon says it.
const ICONS = {
  HUMAN: '<circle cx="12" cy="8" r="4" fill="currentColor"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7z" fill="currentColor"/>',
  AGENT: '<path d="M12 7V3.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="2.8" r="1.8" fill="currentColor"/><rect x="3.5" y="7" width="17" height="14" rx="4" fill="currentColor"/><rect x="1" y="11.5" width="2.5" height="5" rx="1.2" fill="currentColor"/><rect x="20.5" y="11.5" width="2.5" height="5" rx="1.2" fill="currentColor"/><circle cx="8.8" cy="13.4" r="2.1" style="fill:var(--bg)"/><circle cx="15.2" cy="13.4" r="2.1" style="fill:var(--bg)"/><rect x="8.5" y="17.2" width="7" height="1.8" rx=".9" style="fill:var(--bg)"/>',
  SCRIPT: '<rect x="1.5" y="3.5" width="21" height="17" rx="3.5" fill="currentColor"/><path d="M6.5 9l4 3.2-4 3.2" fill="none" style="stroke:var(--bg)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M12.8 16h5" style="stroke:var(--bg)" stroke-width="2.2" stroke-linecap="round"/>',
};
const actor = (a) => (ICONS[a]
  ? `<span class="ico ${a.toLowerCase()}"><svg viewBox="0 0 24 24" width="20" height="20">${ICONS[a]}</svg></span>`
  : `<span class="actor">${esc(a)}</span>`);

const KEYMARK = {
  client: '<span class="dot client"></span>', gate: '<span class="diamond gate"></span>', script: '<span class="diamond"></span>',
  stroke: '<span class="stroke"></span>', loop: '<span class="swatch loop"></span>', loopglyph: '<span class="glyph">↻</span>',
};
// The marks of a part's named keys.
const SIGNS = {
  gate: KEYMARK.gate, script: KEYMARK.script, flow: KEYMARK.stroke, item: KEYMARK.loop, intake: KEYMARK.loop,
  you: `<span class="swatch" style="background:${P.fill.you};border-color:${C.accent}"></span>`,
  agent: '<span class="dot"></span>',
  production: `<span class="swatch" style="background:${P.fill.production}"></span>`,
  specs: `<span class="swatch" style="background:${P.fill.specs}"></span>`,
};

const badgeOf = (k) => (k.kind === 'loop' ? `<div class="cycle"><i>↻</i><span>${esc(k.label)}</span></div>`
  : `<div class="badge ${k.kind}">${k.kind === 'client' ? '<span class="dot"></span>' : '<span class="diamond"></span>'}${esc(k.label)}</div>`);

const ROW = 28; // the gap between two rows: a short arrow and its label

// A flow: cards in two columns (col 1 is the path, col 2 what stands beside it; "both" spans them), bands round
// groups of rows, and the arrows the JSON lists, each drawn between the cards the browser has laid out. The project
// figure is drawn in parts: its words are one file's, and each part's "part" lists the cards it shows.
const flow = () => {
  const W = F.words ? figure(F.words) : F, part = F.part;
  const ids = part ? part.cards : W.cards.map((c) => c.id);
  const own = W.cards.filter((c) => ids.includes(c.id)), top = Math.min(...own.map((c) => c.row));
  const shown = own.map((c) => ({ ...c, row: c.row - top + 1 })), arrows = W.arrows.filter((a) => ids.includes(a.from) && ids.includes(a.to));
  const column = { 1: '2', 2: '4', both: '2/5' };
  const chips = (c) => {
    const list = [...(c.checks || []).map((k) => ({ kind: k.gate ? 'gate' : 'script', label: k.label })), ...(c.chips || [])];
    return list.length ? `<div class="chips">${list.map(badgeOf).join('')}</div>` : '';
  };
  const at = (id) => shown.find((c) => c.id === id);
  const bands = [W.intake_band, W.band, ...(W.bands || [])].filter((b) => b && ids.includes(b.from));
  // Every row that opens a band leaves room for the band's tag. In a wide band, a card of the path with nothing
  // beside it is the band's "wide" px: the band reaches past it, and still stops short of the cards beside the path.
  // A "lift" card stands beside two rows, up from its own, so that its own row is no taller than the path's card.
  // A band that names a skill has a tag of two lines, so its row leaves more.
  const opens = new Map([...bands].sort((a, b) => !!a.skill - !!b.skill).map((b) => [at(b.from).row, b.skill ? 'opens named' : 'opens']));
  const alone = (c) => c.col === 1 && !shown.some((other) => other !== c && (other.row === c.row || (other.lift && other.row - 1 === c.row)));
  const wider = (c) => (alone(c) && bands.find((b) => b.wide && c.row >= at(b.from).row && c.row <= at(b.to).row)?.wide) || 0;
  const rowOf = (c) => (c.lift ? `${c.row - 1}/${c.row + 1};align-self:end` : `${c.row}${c.rows ? `/${c.row + c.rows}` : ''}`);
  // A figure may set its rows closer ("row"): a card that a labelled arrow comes down to still keeps ROW above it.
  const row = W.row || ROW, fed = new Set(arrows.filter((a) => a.dir === 'down' && a.label).map((a) => a.to));
  const open = 22 + ROW - row; // what a row that opens a band leaves above itself, for the band's tag
  const tracks = (W.columns || '30px 428px 90px 250px').split(' ').map((v) => parseInt(v, 10));
  const block = (c) => `<div class="card${c.col === 2 ? ' side' : ''}${person(c.fill)}${(c.actor || []).join() === 'AGENT' ? ' agentbox' : ''}${opens.has(c.row) ? ` ${opens.get(c.row)}` : fed.has(c.id) ? ' fed' : ''}" id="${c.id}" style="grid-row:${rowOf(c)};grid-column:${wider(c) ? '2/5' : column[c.col]};${wider(c) ? `width:${wider(c)}px;` : ''}background:${P.fill[c.fill]}">`
    + (c.actor ? `<div class="actors">${c.actor.map(actor).join('')}</div>` : '')
    + `<div class="name">${esc(c.name)}</div><div class="line">${esc(c.line)}</div>`
    + (c.cycle ? `<div class="cycle"><i>↻</i><span>${esc(c.cycle)}</span></div>` : '')
    + (c.agents ? `<div class="chips">${c.agents.map((a) => `<span class="agent"><span class="dot"></span>${esc(a.label)}</span>`).join('')}</div>` : '')
    + chips(c)
    + (c.where ? `<div class="where">${esc(c.where)}</div>` : '') + '</div>';
  const bandOf = (b) => `<div class="band${b.you ? ' person' : ''}${b.skill ? ' named' : ''}" style="grid-row:${at(b.from).row}/${at(b.to).row + 1};grid-column:${{ 2: '4/5', both: '1/5' }[b.col] || '1/3'}${b.wide ? `;margin-right:${tracks[1] - b.wide - 8}px` : ''}"><span class="tag">${esc(b.tag)}${b.skill ? `<span class="mono">${esc(b.skill)}</span>` : ''}</span></div>`;
  const band = bands.map(bandOf).join('');
  const DRAW = `(() => {
  const F = ${JSON.stringify({ arrows })};
  const grid = document.querySelector('.grid'), svg = grid.querySelector('svg'), g0 = grid.getBoundingClientRect();
  const box = (id) => { const r = document.getElementById(id).getBoundingClientRect(); return { x: r.left - g0.left, y: r.top - g0.top, w: r.width, h: r.height, r: r.right - g0.left, b: r.bottom - g0.top }; };
  svg.setAttribute('width', g0.width); svg.setAttribute('height', g0.height);
  const line = (d, strong) => { const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', d.replace(/[0-9]+[.][0-9]+/g, (v) => Math.round(v))); p.setAttribute('fill', 'none'); p.setAttribute('stroke', strong ? '${P.flow}' : '${P.line}'); p.setAttribute('stroke-width', strong ? '2.6' : '1.8'); p.setAttribute('marker-end', strong ? 'url(#outer-end)' : 'url(#end)'); svg.appendChild(p); };
  const label = (text, x, y, anchor, turned) => { if (!text) return; const e = document.createElement('div'); e.className = 'label'; e.textContent = text; if (turned) e.style.cssText = 'writing-mode:vertical-rl;transform:rotate(180deg)'; grid.appendChild(e); const r = e.getBoundingClientRect(); e.style.left = (turned || anchor === 'center' ? x - r.width / 2 : x) + 'px'; e.style.top = (turned ? y - r.height / 2 : y - 9) + 'px'; };
  F.arrows.forEach((a) => {
    const s = box(a.from), t = box(a.to), strong = !!a.strong;
    if (a.dir === 'down') { line('M' + (s.x + 24) + ' ' + s.b + ' V' + t.y, strong); label(a.label, s.x + 36, (s.b + t.y) / 2, 'left'); }
    else if (a.dir === 'right') { const y = Math.min(Math.max(s.y + 30, t.y + 20), t.b - 14, s.b - 14); line('M' + s.r + ' ' + y + ' H' + t.x, strong); label(a.label, (s.r + t.x) / 2, y - 13, 'center'); }
    else if (a.dir === 'both') { line('M' + s.r + ' ' + (s.y + 24) + ' H' + t.x); label(a.label, (s.r + t.x) / 2, s.y + 11, 'center'); line('M' + t.x + ' ' + (s.y + 42) + ' H' + s.r); label(a.label2, (s.r + t.x) / 2, s.y + 55, 'center'); }
    else if (a.dir === 'back') { const x = s.x - (a.out || 17); line('M' + s.x + ' ' + (s.y + Math.min(s.h / 2, 60)) + ' H' + x + ' V' + (t.y + t.h / 2) + ' H' + t.x, true); label(a.label, x, (s.y + Math.min(s.h / 2, 60) + t.y + t.h / 2) / 2, 'center', true); }
  });
})()`;
  const key = (name) => (part.keys.includes(name) ? `<div class="key">${SIGNS[name]}${esc(W.key[name])}</div>` : '');
  const keys = part ? part.keys.map(key).join('') : '';
  const legend = F.legend ? `<div class="keys wrap">${F.legend.map((k) => `<div class="key">${k.tag ? actor(k.tag) : KEYMARK[k.kind]}${esc(k.text)}</div>`).join('')}</div>` : '';
  const pills = F.pills ? `<div class="eyebrow">${esc(F.pills_title)}</div><div class="rules">${F.pills.map((r) => `<span class="rule">${esc(r)}</span>`).join('')}${F.own ? `<span class="own">${esc(F.own.label)}<span>${esc(F.own.line)}</span></span>` : ''}</div>` : '';
  const HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<style>${CSS}.grid.flow{grid-template-columns:${W.columns || '30px 428px 90px 250px'};row-gap:${row}px}.grid.flow .card.fed{margin-top:${ROW - row}px}.grid.flow .card.opens{margin-top:${open}px}.grid.flow .band{margin-top:-${36 - open}px}.grid.flow .card.named{margin-top:${open + 18}px}.grid.flow .band.named{margin-top:-${38 - open}px}.grid.flow .band .tag{left:auto;right:14px}.grid.flow .band.named .tag{flex-direction:column;align-items:flex-end;gap:0;border-radius:12px}.grid.flow .chips .cycle{margin-top:0}.grid.flow .card{display:flex;flex-wrap:wrap;align-items:baseline;align-content:flex-start;gap:4px 10px}.grid.flow .card>.line,.grid.flow .card>.chips,.grid.flow .card>.where,.grid.flow .card>.cycle{margin-top:0}.grid.flow .card{padding:8px 12px 7px}.grid.flow .card .line{line-height:18px}.grid.flow .card.side{display:block}.grid.flow .card.side>.name{margin-bottom:2px}.grid.flow .card.side>.line{display:inline;margin-right:6px}.grid.flow .card.side>.chips{display:inline-flex;vertical-align:top}.heading:has(.intro){margin-bottom:36px}.grid.flow~.below{margin-top:12px}.grid.flow~.below .key{margin-top:5px}.grid.flow~.below .eyebrow{margin-top:10px}.grid.flow~.below .rules{margin-top:8px}.grid.flow~.below .footer{margin-top:8px}</style></head><body><div class="figure">
${heading(part || F, F.intro)}
<div class="grid flow">
<svg xmlns="http://www.w3.org/2000/svg">${markers}</svg>
${band}${shown.map(block).join('')}
</div>
<div class="below">
${keys}${legend}${pills}
<div class="footer">${esc((part || F).footer)}</div>
</div></div></body></html>`;
  return { HTML, DRAW };
};

// The README's cover and step pictures are drawn by mould.mjs. A figure with "words" takes its text from that file.
const mould = (draw) => () => draw(C, F, F.words ? figure(F.words) : F);
const MOULD = { cover: mould(cover), 'cover-narrow': mould(coverNarrow), cards: mould(cards), 'cards-narrow': mould(cardsNarrow) };

// The skills-and-agents picture: one SVG from skills-and-agents.json, which tools/gen_skills_picture.py writes with
// every position. Each skill is a box, each agent a chip under the skill that starts it, coloured by its model group.
// It is held to the same check as the mould's pictures.
const catalogPicture = () => {
  const W = F.width, H = F.height, G = F.groups, mono = ` style="font-family:${MONO}"`, small = ' class="label"';
  const text = (x, y, size, weight, fill, s, w, extra = '') => `<text x="${Math.round(x)}" y="${Math.round(y)}" font-family="${SANS}" font-size="${size}" font-weight="${weight}" fill="${fill}" data-w="${w}"${extra}>${esc(s)}</text>`;
  const sign = (x, y, g) => `<circle cx="${x}" cy="${y}" r="10" fill="${C[G[g]]}"/>`
    + text(x, y + 5, 14, 700, C.on_accent, g[0].toUpperCase(), 18, ` text-anchor="middle"${small}`);
  // A skill is a white card; the lead's colour tops it.
  const skill = (b) => `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="13" fill="${M.card}"/>`
    + `<path d="M${b.x + 14} ${b.y + 3} H${b.x + b.w - 14}" stroke="${C[G.lead]}" stroke-width="3" stroke-linecap="round"/>`
    + `<circle cx="${b.x + 20}" cy="${b.y + 25}" r="12" fill="${M.quiet_fill}"/>`
    + text(b.x + 20, b.y + 30, 14, 700, M.quiet, String(b.n), 20, ` text-anchor="middle"${small}`)
    + text(b.x + 36, b.y + 31, 16, 700, M.title, b.name, b.w - 38)
    + b.lines.map((l, i) => text(b.x + 10, b.y + 57 + i * 19, 15, 400, M.text, l, b.w - 14)).join('');
  const chip = (c) => {
    const k = C[G[c.group]], mid = c.y + c.h / 2;
    return `<path d="M${c.x - 6} ${c.y - 4} V${mid} H${c.x}" fill="none" stroke="${C.arrow}" stroke-width="1.5"/>`
      + `<rect x="${c.x}" y="${c.y}" width="${c.w}" height="${c.h}" rx="${Math.min(c.h / 2, 14)}" fill="${M.tag}" stroke="${k}" stroke-width="1.6"/>`
      + sign(c.x + 14, mid, c.group)
      + c.lines.map((l, i) => text(c.x + 28, mid + 5 + (i - (c.lines.length - 1) / 2) * 17, 14, 700, C.ink, l, c.w - 30, small)).join('');
  };
  const spine = F.skills.map((b) => {
    const mine = F.agents.filter((c) => c.skill === b.name);
    return mine.length ? `<path d="M${mine[0].x - 6} ${b.y + b.h} V${mine[mine.length - 1].y + mine[mine.length - 1].h / 2}" fill="none" stroke="${C.arrow}" stroke-width="1.5"/>` : '';
  }).join('');
  const K = F.key, groups = Object.keys(G).filter((g) => g !== 'lead');
  const key = `<rect x="${K.x}" y="${K.y}" width="${K.w}" height="${K.h}" rx="13" fill="${M.card}"/>`
    + text(K.x + 12, K.y + 24, 15, 700, M.quiet, 'KEY', K.w - 20, ' letter-spacing="2"')
    + text(K.x + 12, K.y + 46, 15, 400, M.text, F.legend.agents, K.w - 16)
    + groups.map((g, i) => sign(K.x + 22, K.y + 68 + i * 24, g) + text(K.x + 38, K.y + 73 + i * 24, 15, 700, M.title, g, K.w - 44)).join('')
    + `<path d="M${K.x + 14} ${K.y + 68 + groups.length * 24} h14" stroke="${C[G.lead]}" stroke-width="3" stroke-linecap="round"/>`
    + text(K.x + 34, K.y + 73 + groups.length * 24, 15, 700, M.title, F.legend.lead, K.w - 34);
  const Q = F.guards;
  const guards = `<rect x="${Q.x}" y="${Q.y}" width="${Q.w}" height="${Q.h}" rx="${Q.h / 2}" fill="${M.tag}"/>`
    + text(Q.x + Q.w / 2, Q.y + Q.h / 2 + 5, 15, 700, C.soft, Q.text, Q.w - 24, ' text-anchor="middle"');
  const top = `<g transform="translate(14 22) scale(.74)">${mark(C, 0, 0)}</g>`
    + text(52, 41, 15, 400, C.accent, F.eyebrow, 400, `${small}${mono}`)
    + `<text x="14" y="88" font-family="${SANS}" font-size="30" font-weight="700" letter-spacing="-.8" fill="${C.ink}" data-w="${W - 28}">${spans(C, F.headline)}</text>`;
  const HTML = `<!doctype html><html lang="en"><head><meta charset="utf-8"><style>body{margin:0;background:${SKY.top}}.figure{width:${W}px;height:${H}px}svg{display:block}</style></head><body><div class="figure">
<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${ground(C, W, H)}${top}
${F.sections.map((z) => text(z.x, z.y + 4, 15, 700, C.soft, z.label.toUpperCase(), 300, ` letter-spacing="2"${small}`)).join('')}
${[...F.skills, K].map((b) => `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="13" fill="${M.card}" filter="url(#shade)"/>`).join('')}
${spine}${F.skills.map(skill).join('')}${F.agents.map(chip).join('')}
${key}${guards}
</svg></div></body></html>`;
  return { HTML, DRAW: CHECK.replace("? 14 : 17", `? ${LEAST_LABEL} : ${LEAST}`) };
};

const LAYOUTS = { ...MOULD, catalog: catalogPicture, project: flow };
const { HTML, DRAW } = (LAYOUTS[F.layout] || singleRun)();
const board = !MOULD[F.layout] && F.layout !== 'catalog';

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined, args: ['--no-sandbox'] });
const page = await (await browser.newContext()).newPage();
await page.setViewportSize({ width: 838, height: 800 });
await page.setContent(HTML, { waitUntil: 'networkidle' });
if (board) {
  // A board is as tall as its words: the mould's sky and sunrise are drawn behind it once the browser has laid it out.
  const tall = await page.evaluate(() => Math.ceil(document.querySelector('.figure').getBoundingClientRect().height));
  await page.evaluate((svg) => document.querySelector('.figure').insertAdjacentHTML('afterbegin', svg),
    `<svg class="ground" width="838" height="${tall}" viewBox="0 0 838 ${tall}">${ground(C, 838, tall)}</svg>`);
  await page.evaluate(FITS);
  await page.evaluate(SHADES);
  await page.evaluate(DRAW);
  await page.evaluate(CLEAR);
  // What the browser laid out is now written as one SVG, and no star is left beside a letter of it.
  const written = await page.evaluate(TO_SVG);
  await page.setContent(`<!doctype html><body style="margin:0">${written}`);
  await page.evaluate(STARFREE);
  await page.evaluate(() => {
    const off = [...document.querySelectorAll('rect,text')].filter((e) => e.closest('svg') === document.querySelector('svg')).flatMap((e) => ['x', 'y', 'width', 'height', 'font-size']
      .filter((name) => e.hasAttribute(name) && !Number.isInteger(+e.getAttribute(name))).map((name) => `${name} ${e.getAttribute(name)}`));
    if (off.length) throw new Error(`off the pixel grid: ${off.slice(0, 8).join(', ')}`);
  });
} else await page.evaluate(DRAW);
// Written as it stands, without the widths the check read.
const out = path.join(process.env.OUT_DIR || HERE, `${NAME}.svg`);
writeFileSync(out, await page.evaluate(() => {
  const svg = document.querySelector('svg').cloneNode(true);
  svg.querySelectorAll('[data-w]').forEach((e) => e.removeAttribute('data-w'));
  return `${new XMLSerializer().serializeToString(svg)}\n`;
}));
await browser.close();
// The record that this picture is the drawing of its words and of this renderer, for tests/test_figure.py. The skills
// picture has its own (tools/gen_skills_picture.py --record); a drawing put elsewhere (OUT_DIR) records nothing.
if (F.layout !== 'catalog' && !process.env.OUT_DIR) {
  const sources = [NAME, ...(F.words ? [F.words] : [])].map((n) => `${n}.json`).concat('engineering-loop.mjs', 'mould.mjs', 'to-svg.mjs', 'palette.json');
  const sha = (data) => createHash('sha256').update(data).digest('hex');
  const record = path.join(HERE, 'hashes.json');
  const all = existsSync(record) ? JSON.parse(readFileSync(record, 'utf8')) : {};
  all[NAME] = { source: sha(sources.map((f) => readFileSync(path.join(HERE, f), 'utf8')).join('\0')), picture: sha(readFileSync(out)) };
  writeFileSync(record, JSON.stringify(Object.fromEntries(Object.entries(all).sort()), null, 1) + '\n');
}
console.log(out);
