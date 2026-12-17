// Records docs/videos/<name>.mp4, .gif and .png from docs/videos/src/<name>.json and writes the source hashes to
// docs/videos/hashes.json. Terminal text is the real output of the real command, captured in a sandbox here: a line
// with `gate` runs the gate; a line with `capture` ("doctor", "status" or "run") takes that output of onboard.py from
// tools/capture_onboard.py, and the text is kept in docs/videos/captured.json, which the source hash covers.
// Usage: node tools/make_videos.mjs [name ...]   (default: every name in docs/videos/src; needs `playwright` and ffmpeg;
// CHROMIUM=/path uses a preinstalled Chromium)
import { readFileSync, writeFileSync, readdirSync, mkdtempSync, mkdirSync, rmSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { tmpdir, userInfo } from 'node:os';
import path from 'node:path';
import { buildHtml } from './make_video_templates.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const VIDEOS = path.join(ROOT, 'docs', 'videos');
const GATE = path.join(ROOT, 'plugins', 'engineering-loop', 'scripts', 'loop_gate.py');
const C = JSON.parse(readFileSync(path.join(ROOT, 'docs', 'assets', 'palette.json'), 'utf8'));
const KIT = ['tools/make_videos.mjs', 'tools/make_video_templates.mjs', 'docs/assets/palette.json'];
const FORBIDDEN = /\/home|\/tmp|opus|sonnet|haiku|fable|session_|claude-/i;
// A person's name is never written here: refuse whatever this machine's git user and login name are, when set (not the product name Claude, which the cards show).
const escRe = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const gitName = spawnSync('git', ['config', 'user.name'], { encoding: 'utf8' }).stdout.trim();
const NAMES = [gitName, userInfo().username].filter((n) => n && n.length > 2 && n.toLowerCase() !== 'claude').map(escRe);
const NAME_RE = NAMES.length ? new RegExp(NAMES.join('|'), 'i') : null;
const W = 1280, H = 541, LEAD = 0.6;  // LEAD: seconds of blank page at the start of a recording, cut off

const CAPTURED = path.join(VIDEOS, 'captured.json');
const sha = (...files) => createHash('sha256').update(files.map((f) => readFileSync(path.join(ROOT, f))).join('\0')).digest('hex');

// The real refusal of the gate for one command, run in an empty sandbox repo.
function gateRefusal(command, sandbox) {
  const event = JSON.stringify({ tool_name: 'Bash', tool_input: { command }, cwd: sandbox });
  const run = spawnSync('python3', [GATE, 'hook'], { input: event, encoding: 'utf8', cwd: sandbox });
  const reason = JSON.parse(run.stdout.trim().split('\n')[0]).hookSpecificOutput.permissionDecisionReason;
  return reason.split(sandbox).join('project');
}

// The real output of onboard.py for the `capture` lines of these scenes, kept in docs/videos/captured.json.
function captured(scenes) {
  const keys = [...new Set(scenes.flatMap((s) => (s.lines || []).map((l) => l.capture).filter(Boolean)))].sort();
  const kept = existsSync(CAPTURED) ? JSON.parse(readFileSync(CAPTURED, 'utf8')) : {};
  if (!keys.length) return { keys, kept };
  const made = JSON.parse(execFileSync('python3', [path.join(ROOT, 'tools', 'capture_onboard.py')], { encoding: 'utf8' }));
  for (const k of keys) {
    if (!(k in made)) throw new Error(`not a capture: ${k}`);
    kept[k] = made[k];
  }
  writeFileSync(CAPTURED, JSON.stringify(kept, null, 1) + '\n');
  return { keys, kept };
}

function capture(scenes, kept) {
  for (const s of scenes) for (const l of s.lines || []) if (l.capture) l.out = kept[l.capture];
  const sandbox = mkdtempSync(path.join(tmpdir(), 'video-'));
  try {
    execFileSync('git', ['init', '-q', '-b', 'main', sandbox]);
    for (const s of scenes) for (const l of s.lines || []) if (l.gate) l.out = gateRefusal(l.gate, sandbox);
  } finally { rmSync(sandbox, { recursive: true, force: true }); }
}

async function record(name, scenes, dir) {
  const browser = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
  const context = await browser.newContext({ viewport: { width: W, height: H }, recordVideo: { dir, size: { width: W, height: H } } });
  const page = await context.newPage();
  await page.setContent(buildHtml(scenes, C));
  await page.waitForTimeout(LEAD * 1000);
  for (const [i, s] of scenes.entries()) {
    await page.evaluate((k) => window.show(k), i);
    await page.waitForTimeout(s.seconds * 1000);
    if (i === 0) await page.screenshot({ path: path.join(VIDEOS, `${name}.png`) });
  }
  const video = page.video();
  await context.close();
  await browser.close();
  return video.path();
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
  try {
    const webm = await record(name, scenes, dir);
    const out = (ext) => path.join(VIDEOS, `${name}.${ext}`);
    ffmpeg('-ss', String(LEAD), '-i', webm, '-vf', CROP, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '23', '-an', '-movflags', '+faststart', out('mp4'));
    const palette = path.join(dir, 'p.png');
    const filters = `${CROP},fps=8,scale=960:406:flags=lanczos`;
    ffmpeg('-ss', String(LEAD), '-i', webm, '-vf', `${filters},palettegen=max_colors=48:stats_mode=diff`, palette);
    ffmpeg('-ss', String(LEAD), '-i', webm, '-i', palette, '-lavfi', `${filters}[x];[x][1:v]paletteuse=dither=none:diff_mode=rectangle`, out('gif'));
  } finally { rmSync(dir, { recursive: true, force: true }); }
  const base = sha(src, ...KIT);
  return { source: keys.length ? createHash('sha256').update([base, ...keys.map((k) => kept[k])].join('\0')).digest('hex') : base };
}

const file = path.join(VIDEOS, 'hashes.json');
const names = process.argv.slice(2).length ? process.argv.slice(2)
  : readdirSync(path.join(VIDEOS, 'src')).filter((f) => f.endsWith('.json')).map((f) => f.slice(0, -5));
mkdirSync(VIDEOS, { recursive: true });
const hashes = existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : {};
for (const name of names) {
  if (!/^[\w-]+$/.test(name)) throw new Error(`not a video name: ${name}`);
  hashes[name] = await make(name);
}
writeFileSync(file, JSON.stringify(hashes, null, 1) + '\n');
