// Records docs/videos/<name>.mp4 and writes the moving pictures that pages show for it, <name>.svg and <name>-narrow.svg
// (tools/make_video_svg.mjs), from docs/videos/src/<name>.json, and the source hashes to docs/videos/hashes.json. Terminal text is the real output of the real command, captured in a sandbox here: a line
// with `gate` runs the gate hook on that command; a line with `capture` ("doctor", "status" or "run") takes that output of onboard.py from
// tools/capture_onboard.py; both texts are kept in docs/videos/captured.json, which the source hash covers.
// Usage: node tools/make_videos.mjs [--kept] [--pictures] [name ...]   (default: every name in docs/videos/src; needs
// `playwright` and ffmpeg; CHROMIUM=/path uses a preinstalled Chromium). --kept draws with the captures already in
// captured.json, for a change of look only: nothing is captured again. --pictures writes the .svg pictures and leaves
// each .mp4 as it is: for a change that does not touch what a video shows.
import { readFileSync, writeFileSync, readdirSync, mkdtempSync, mkdirSync, rmSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { tmpdir, userInfo } from 'node:os';
import path from 'node:path';
import { movingSvg } from './make_video_svg.mjs';
import { buildHtml } from './make_video_templates.mjs';
import { CHECK } from '../docs/assets/mould.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const VIDEOS = path.join(ROOT, 'docs', 'videos');
const C = JSON.parse(readFileSync(path.join(ROOT, 'docs', 'assets', 'palette.json'), 'utf8'));
const KIT = ['tools/make_videos.mjs', 'tools/make_video_templates.mjs', 'tools/make_video_svg.mjs', 'docs/assets/mould.mjs',
  'docs/assets/palette.json'];
const FORBIDDEN = /\/home|\/tmp|opus|sonnet|haiku|fable|session_|claude-/i;
// A person's name is never written here: refuse whatever this machine's git user and login name are, when set (not the product name Claude, which the cards show).
const escRe = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const gitName = spawnSync('git', ['config', 'user.name'], { encoding: 'utf8' }).stdout.trim();
const NAMES = [gitName, userInfo().username].filter((n) => n && n.length > 2 && n.toLowerCase() !== 'claude').map(escRe);
const NAME_RE = NAMES.length ? new RegExp(NAMES.join('|'), 'i') : null;
const W = 1280, H = 541, LEAD = 0.6;  // LEAD: seconds of blank page at the start of a recording, cut off

const KEPT = process.argv.includes('--kept');
const PICTURES = process.argv.includes('--pictures');
const CAPTURED = path.join(VIDEOS, 'captured.json');
const sha = (...files) => createHash('sha256').update(files.map((f) => readFileSync(path.join(ROOT, f))).join('\0')).digest('hex');

// The real output for the `capture` and `gate` lines of these scenes, kept in docs/videos/captured.json (a gate line
// under the key "gate: <command>"). tools/capture_onboard.py makes it.
const gateKey = (l) => `gate: ${l.gate}`;
const keysOf = (scenes) => [...new Set(scenes.flatMap((s) => (s.lines || []).map((l) => l.capture || (l.gate && gateKey(l))))
  .filter(Boolean))].sort();
const py = (...args) => execFileSync('python3', [path.join(ROOT, 'tools', 'capture_onboard.py'), ...args], { encoding: 'utf8' });

function captured(scenes) {
  const keys = keysOf(scenes);
  const kept = existsSync(CAPTURED) ? JSON.parse(readFileSync(CAPTURED, 'utf8')) : {};
  if (!keys.length) return { keys, kept };
  if (KEPT) {
    const gone = keys.filter((k) => !(k in kept));
    if (gone.length) throw new Error(`no kept capture: ${gone.join(', ')}`);
    return { keys, kept };
  }
  const made = keys.some((k) => !k.startsWith('gate: ')) ? JSON.parse(py()) : {};
  for (const k of keys) {
    if (k.startsWith('gate: ')) made[k] = py('gate', k.slice(6));
    if (!(k in made)) throw new Error(`not a capture: ${k}`);
    if (NAME_RE && NAME_RE.test(made[k])) throw new Error(`${k}: a personal name is in the captured text`);
    if (FORBIDDEN.test(made[k])) throw new Error(`${k}: a forbidden word is in the captured text: ${made[k].match(FORBIDDEN)[0]}`);
    kept[k] = made[k];
  }
  writeFileSync(CAPTURED, JSON.stringify(kept, null, 1) + '\n');
  return { keys, kept };
}

function capture(scenes, kept) {
  for (const s of scenes) {
    for (const l of s.lines || []) {
      if (!(l.capture || l.gate)) continue;
      // `omit`: line prefixes left out of the frame (the plugin version goes stale there on every release)
      l.out = kept[l.capture || gateKey(l)].split('\n').filter((row) => !(l.omit || []).some((o) => row.startsWith(o))).join('\n');
    }
  }
}

// Records the scenes into `dir` and returns the recording's path.
async function record(browser, name, scenes, dir) {
  const context = await browser.newContext({ viewport: { width: W, height: H }, recordVideo: { dir, size: { width: W, height: H } } });
  const page = await context.newPage();
  await page.setContent(buildHtml(scenes, C));
  const cramped = await page.evaluate(() => window.fits());
  if (cramped.length) throw new Error(`${name}: words reach the sunrise or leave the frame: ${cramped.join('; ')}`);
  await page.waitForTimeout(LEAD * 1000);
  for (const [i, s] of scenes.entries()) {
    await page.evaluate((k) => window.show(k), i);
    await page.waitForTimeout(s.seconds * 1000);
  }
  const video = page.video();
  await context.close();
  return video.path();
}

// The moving pictures a page shows in place of the video: each form is checked in a page of its own, every scene
// drawn (so before its styles are put in), then written without the check's widths.
async function pictures(browser, name, scenes) {
  for (const narrow of [false, true]) {
    const { svg, style } = movingSvg(scenes, C, narrow);
    const form = await browser.newPage();
    await form.setContent(`<!doctype html><html><head><meta charset="utf-8"></head><body>${svg}</body></html>`);
    await form.evaluate(CHECK);
    const drawn = await form.evaluate(() => {
      const copy = document.querySelector('svg').cloneNode(true);
      copy.querySelectorAll('[data-w]').forEach((e) => e.removeAttribute('data-w'));
      return `${new XMLSerializer().serializeToString(copy)}\n`;
    });
    writeFileSync(path.join(VIDEOS, `${name}${narrow ? '-narrow' : ''}.svg`), drawn.replace('>', `>${style}`));
  }
}

// Playwright's recording has a few bright columns at its right edge, so every output drops the right 8 px (and the odd row).
const CROP = 'crop=1272:540:0:0';
function ffmpeg(...args) { execFileSync('ffmpeg', ['-y', '-loglevel', 'error', ...args]); }

async function make(name) {
  const src = path.join('docs', 'videos', 'src', `${name}.json`);
  const scenes = JSON.parse(readFileSync(path.join(ROOT, src), 'utf8')).scenes;
  const { keys, kept } = captured(scenes);
  capture(scenes, kept);
  const text = JSON.stringify(scenes);
  if (NAME_RE && NAME_RE.test(text)) throw new Error(`${name}: a personal name is on screen`);
  if (FORBIDDEN.test(text)) throw new Error(`${name}: a forbidden word is on screen: ${text.match(FORBIDDEN)[0]}`);
  const dir = mkdtempSync(path.join(tmpdir(), 'rec-'));
  const browser = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
  try {
    if (!PICTURES) {
      const webm = await record(browser, name, scenes, dir);
      const out = path.join(VIDEOS, `${name}.mp4`);
      ffmpeg('-ss', String(LEAD), '-i', webm, '-vf', CROP, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '23', '-an',
        '-movflags', '+faststart', out);
    }
    await pictures(browser, name, scenes);
  } finally {
    await browser.close();
    rmSync(dir, { recursive: true, force: true });
  }
  const base = sha(src, ...KIT);
  return { source: keys.length ? createHash('sha256').update([base, ...keys.map((k) => kept[k])].join('\0')).digest('hex') : base };
}

const file = path.join(VIDEOS, 'hashes.json');
const asked = process.argv.slice(2).filter((a) => !['--kept', '--pictures'].includes(a));
const names = asked.length ? asked
  : readdirSync(path.join(VIDEOS, 'src')).filter((f) => f.endsWith('.json')).map((f) => f.slice(0, -5));
mkdirSync(VIDEOS, { recursive: true });
const hashes = existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : {};
for (const name of names) {
  if (!/^[\w-]+$/.test(name)) throw new Error(`not a video name: ${name}`);
  hashes[name] = await make(name);
}
writeFileSync(file, JSON.stringify(hashes, null, 1) + '\n');
