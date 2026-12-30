#!/usr/bin/env node
/**
 * Sadeq Studio — Production 3D WebGL + 2D Cinema Renderer with 180-Degree Optical Shutter Motion Blur.
 *
 * Features:
 *   - Built-in ephemeral loopback HTTP server serving project files PLUS virtual mounts:
 *       /studio/ae_motion_kit.js        -> <repo>/ae_motion_kit.js
 *       /studio/studio_textures.js      -> <repo>/studio_textures.js
 *       /studio/studio_tricks_kit.js    -> <repo>/studio_tricks_kit.js
 *       /studio/editorial_bento_kit.js  -> <repo>/editorial_bento_kit.js
 *       /studio/studio_3d_kit.mjs       -> <repo>/studio_3d_kit.mjs
 *       /studio/infinite_spatial_kit.mjs -> <repo>/infinite_spatial_kit.mjs
 *       /studio/three/*                 -> local Three.js r186 vendor directory
 *   - Apple Metal GPU hardware acceleration (`--use-gl=angle --use-angle=metal`).
 *   - True 180-degree optical shutter accumulation (`--shutter 180 --subframes 5 --transition-subframes 14`)
 *     with automatic adaptive 14x transition subframes whenever `window.__isTransitionWindow?.(t)` is true,
 *     and async `await window.__setTime(t)` support for 60fps Live Talking Video Cutouts.
 *   - Fast `--sheet-only` 16-shot preflight verification BEFORE full render.
 *   - Broadcast BT.709 `yuv420p` +faststart H.264 + 48kHz AAC muxing.
 *
 * Usage:
 *   node render_shutter_3d.mjs --root <dir> --entry scene.html --out final.mp4 \
 *     --audio mix.wav --sheet sheet.png --fps 60 --frames 936 --shutter 180 --subframes 5
 */
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const require = createRequire(path.join(__dirname, 'package.json'));
const { chromium } = require('playwright');
const sharp = require('sharp');

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.ttf': 'font/ttf',
  '.otf': 'font/otf',
  '.woff2': 'font/woff2',
  '.svg': 'image/svg+xml',
  '.webm': 'video/webm',
  '.mp4': 'video/mp4',
  '.glb': 'model/gltf-binary',
  '.gltf': 'model/gltf+json',
};

function findDefaultDataDir() {
  if (process.env.SADEQ_DATA_DIR) return process.env.SADEQ_DATA_DIR;
  try {
    const cfgPath = path.join(os.homedir(), '.config', 'sadeq-studio', 'runtime.json');
    if (fs.existsSync(cfgPath)) {
      const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf-8'));
      if (cfg && typeof cfg.data_dir === 'string' && cfg.data_dir.trim()) return cfg.data_dir.trim();
    }
  } catch {}
  return path.join(__dirname, 'data');
}

function findDefaultThreeDir() {
  const candidates = [
    path.join(__dirname, 'third-party', 'three'),
    path.join(os.homedir(), '.gemini', 'config', 'skills', 'motionmaxxing', 'runtime', 'hero3d', 'vendor'),
  ];
  for (const c of candidates) {
    if (fs.existsSync(path.join(c, 'three.module.js'))) return c;
  }
  return '';
}

const args = {
  root: process.cwd(),
  entry: 'index.html',
  out: '',
  sheet: '',
  audio: '',
  threeDir: findDefaultThreeDir(),
  glbDir: path.join(findDefaultDataDir(), '3d-library'),
  fps: 60,
  frames: 720,
  width: 1080,
  height: 1920,
  workers: 4,
  crf: 15,
  preset: 'medium',
  preview: false,
  shutter: 180,
  subframes: 5,
  transitionSubframes: 14,
  sheetOnly: false,
  sheetTimes: null,
  chrome: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
};

const _explicitFlags = new Set();
for (let i = 2; i < process.argv.length; i++) {
  const k = process.argv[i];
  if (k === '--sheet-only') { args.sheetOnly = true; continue; }
  if (k === '--preview') { args.preview = true; continue; }
  if (k === '--help' || k === '-h') {
    console.log('Usage: node render_shutter_3d.mjs --root <dir> --entry <file.html> --out <out.mp4> [--audio <wav>] [--sheet <png>] [--sheet-only] [--preview] [--fps 60] [--frames 720] [--shutter 180] [--subframes 5] [--transition-subframes 14]');
    process.exit(0);
  }
  const v = process.argv[++i];
  _explicitFlags.add(k);
  if (k === '--root') args.root = v;
  else if (k === '--entry') args.entry = v;
  else if (k === '--out') args.out = v;
  else if (k === '--sheet') args.sheet = v;
  else if (k === '--audio') args.audio = v;
  else if (k === '--three-dir') args.threeDir = v;
  else if (k === '--glb-dir') args.glbDir = v;
  else if (k === '--frames') args.frames = Number(v);
  else if (k === '--fps') args.fps = Number(v);
  else if (k === '--width') args.width = Number(v);
  else if (k === '--height') args.height = Number(v);
  else if (k === '--workers') args.workers = Math.max(1, Number(v));
  else if (k === '--crf') args.crf = Number(v);
  else if (k === '--preset') args.preset = v;
  else if (k === '--shutter') args.shutter = Number(v);
  else if (k === '--subframes') args.subframes = Math.max(1, Number(v));
  else if (k === '--transition-subframes') args.transitionSubframes = Math.max(1, Number(v));
  else if (k === '--sheet-times') args.sheetTimes = v.split(',').map(Number).filter(Number.isFinite);
}
if (args.preview) {
  const durSec = args.frames / Math.max(1, args.fps);
  if (!_explicitFlags.has('--fps')) args.fps = 30;
  if (!_explicitFlags.has('--frames')) args.frames = Math.max(1, Math.round(durSec * args.fps));
  if (!_explicitFlags.has('--subframes')) args.subframes = 1;
  if (!_explicitFlags.has('--transition-subframes')) args.transitionSubframes = 2;
  if (!_explicitFlags.has('--crf')) args.crf = 23;
  if (!_explicitFlags.has('--preset')) args.preset = 'ultrafast';
}

function startStaticServer(rootDir, threeDir, glbDir = '') {
  const resolvedRoot = path.resolve(rootDir);
  const resolvedThree = threeDir ? path.resolve(threeDir) : '';
  const resolvedGlb = glbDir ? path.resolve(glbDir) : '';
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const rel = decodeURIComponent((req.url || '/').split('?')[0]).replace(/^\/+/, '');
      let full = '';
      if (rel === 'studio/ae_motion_kit.js') {
        full = path.join(__dirname, 'ae_motion_kit.js');
      } else if (rel === 'studio/studio_textures.js') {
        full = path.join(__dirname, 'studio_textures.js');
      } else if (rel === 'studio/studio_tricks_kit.js') {
        full = path.join(__dirname, 'studio_tricks_kit.js');
      } else if (rel === 'studio/editorial_bento_kit.js') {
        full = path.join(__dirname, 'editorial_bento_kit.js');
      } else if (rel === 'studio/studio_3d_kit.mjs') {
        full = path.join(__dirname, 'studio_3d_kit.mjs');
      } else if (rel === 'studio/infinite_spatial_kit.mjs') {
        full = path.join(__dirname, 'infinite_spatial_kit.mjs');
      } else if (rel === 'studio/studio_glb_loader.mjs') {
        full = path.join(__dirname, 'studio_glb_loader.mjs');
      } else if (rel.startsWith('3d-library/') && resolvedGlb) {
        const sub = rel.slice('3d-library/'.length);
        const cand = path.resolve(resolvedGlb, sub);
        if (cand.startsWith(resolvedGlb)) full = cand;
      } else if (rel.startsWith('studio/three/') && resolvedThree) {
        const sub = rel.slice('studio/three/'.length);
        const cand = path.resolve(resolvedThree, sub);
        if (cand.startsWith(resolvedThree)) full = cand;
      } else {
        const cand = path.resolve(resolvedRoot, rel);
        if (cand.startsWith(resolvedRoot)) full = cand;
      }
      if (!full || !fs.existsSync(full) || fs.statSync(full).isDirectory()) {
        res.writeHead(404);
        res.end('Not found');
        return;
      }
      const ext = path.extname(full).toLowerCase();
      res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
      fs.createReadStream(full).pipe(res);
    });
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      resolve({ server, baseUrl: `http://127.0.0.1:${port}` });
    });
  });
}

async function installShutterHelper(page, width, height) {
  await page.evaluate(({ W, H }) => {
    const src = document.getElementById('c');
    const acc = document.createElement('canvas');
    acc.width = W;
    acc.height = H;
    const actx = acc.getContext('2d', { alpha: false });
    window.__renderShutter = async (t, dtShutter, nSub, nTransSub = 14) => {
      const isTrans = typeof window.__isTransitionWindow === 'function' && Boolean(window.__isTransitionWindow(t));
      const effectiveSub = isTrans ? Math.max(nSub, nTransSub) : nSub;
      if (effectiveSub <= 1 || dtShutter <= 0) {
        await window.__setTime(t);
        return;
      }
      actx.globalAlpha = 1.0;
      actx.fillStyle = '#000';
      actx.fillRect(0, 0, W, H);
      for (let i = 0; i < effectiveSub; i++) {
        const subT = Math.max(0, t - dtShutter * (1 - (i + 0.5) / effectiveSub));
        await window.__setTime(subT);
        actx.globalAlpha = 1.0 / (i + 1);
        actx.drawImage(src, 0, 0);
      }
      const sctx = src.getContext('2d', { alpha: false });
      sctx.save();
      sctx.setTransform(1, 0, 0, 1, 0, 0);
      sctx.globalAlpha = 1.0;
      sctx.globalCompositeOperation = 'source-over';
      sctx.drawImage(acc, 0, 0);
      sctx.restore();
    };
  }, { W: width, H: height });
}

async function main() {
  const t0 = Date.now();
  const { server, baseUrl } = await startStaticServer(args.root, args.threeDir, args.glbDir);
  const url = `${baseUrl}/${args.entry}`;
  const dtShutter = (args.shutter / 360.0) / args.fps;
  const outW = args.preview ? Math.max(2, Math.round(args.width * 0.5 / 2) * 2) : args.width;
  const outH = args.preview ? Math.max(2, Math.round(args.height * 0.5 / 2) * 2) : args.height;

  const browser = await chromium.launch({
    headless: true,
    executablePath: fs.existsSync(args.chrome) ? args.chrome : undefined,
    args: [
      '--no-sandbox', '--disable-dev-shm-usage',
      '--ignore-gpu-blocklist', '--enable-gpu-rasterization',
      '--use-gl=angle', '--use-angle=metal', '--force-color-profile=srgb',
    ],
  });

  const makePage = async () => {
    const pg = await browser.newPage({ viewport: { width: args.width, height: args.height }, deviceScaleFactor: 1 });
    pg.on('pageerror', (e) => console.error('[PAGE ERROR]', e.message));
    await pg.goto(url, { waitUntil: 'load' });
    await pg.evaluate(() => window.__ready);
    await installShutterHelper(pg, args.width, args.height);
    return pg;
  };

  const p0 = await makePage();
  if (args.sheet) {
    const dur = args.frames / args.fps;
    const times = args.sheetTimes && args.sheetTimes.length
      ? args.sheetTimes
      : Array.from({ length: 16 }, (_, i) => Number(((i + 0.5) * dur / 16).toFixed(2)));
    const tiles = [];
    const tw = Math.round(args.width * 0.25);
    const th = Math.round(args.height * 0.25);
    for (const st of times) {
      await p0.evaluate(({ ts, dt, n, nt }) => window.__renderShutter(ts, dt, n, nt), { ts: st, dt: dtShutter, n: args.subframes, nt: args.transitionSubframes });
      const jpg = await p0.screenshot({ type: 'jpeg', quality: 94 });
      tiles.push(await sharp(jpg).resize(tw, th).png().toBuffer());
    }
    const cols = 4;
    const rows = Math.ceil(tiles.length / cols);
    fs.mkdirSync(path.dirname(path.resolve(args.sheet)), { recursive: true });
    await sharp({ create: { width: cols * tw, height: rows * th, channels: 4, background: { r: 8, g: 10, b: 14, alpha: 1 } } })
      .composite(tiles.map((buf, i) => ({ input: buf, left: (i % cols) * tw, top: Math.floor(i / cols) * th })))
      .png()
      .toFile(args.sheet);
    console.log(`Inspection sheet saved: ${args.sheet}`);
  }

  if (args.sheetOnly || !args.out) {
    await browser.close();
    server.close();
    return;
  }

  fs.mkdirSync(path.dirname(path.resolve(args.out)), { recursive: true });
  const ffArgs = [
    '-y', '-v', 'error',
    '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', `${outW}x${outH}`, '-r', String(args.fps),
    '-i', 'pipe:0',
  ];
  if (args.audio) ffArgs.push('-i', args.audio);
  ffArgs.push(
    '-map', '0:v:0',
    ...(args.audio ? ['-map', '1:a:0', '-c:a', 'aac', '-b:a', args.preview ? '128k' : '256k', '-shortest'] : []),
    '-c:v', 'libx264', '-preset', args.preset || 'medium', '-crf', String(args.crf),
    '-pix_fmt', 'yuv420p',
    '-x264-params', 'colorprim=bt709:transfer=bt709:colormatrix=bt709:fullrange=off',
    '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
    '-movflags', '+faststart',
    args.out,
  );
  const ff = spawn('ffmpeg', ffArgs, { stdio: ['pipe', 'inherit', 'inherit'] });

  const pages = [p0];
  for (let w = 1; w < args.workers; w++) pages.push(await makePage());

  let nextFrame = 0, writeFrame = 0, flushing = false, flushResolve = null;
  const ready = new Map();
  async function flush() {
    if (flushing) return;
    flushing = true;
    while (ready.has(writeFrame)) {
      const buf = ready.get(writeFrame);
      ready.delete(writeFrame);
      writeFrame++;
      if (!ff.stdin.write(buf)) await new Promise((r) => ff.stdin.once('drain', r));
    }
    flushing = false;
    if (writeFrame === args.frames && flushResolve) flushResolve();
  }
  const doneP = new Promise((r) => { flushResolve = r; });

  await Promise.all(pages.map(async (pg) => {
    while (true) {
      const f = nextFrame++;
      if (f >= args.frames) break;
      while (ready.size > args.workers * 3) await new Promise((r) => setTimeout(r, 10));
      await pg.evaluate(({ ts, dt, n, nt }) => window.__renderShutter(ts, dt, n, nt), { ts: f / args.fps, dt: dtShutter, n: args.subframes, nt: args.transitionSubframes });
      const jpgBuf = await pg.screenshot({ type: 'jpeg', quality: args.preview ? 86 : 96 });
      let pipe = sharp(jpgBuf).removeAlpha();
      if (outW !== args.width || outH !== args.height) pipe = pipe.resize(outW, outH);
      const { data } = await pipe.raw().toBuffer({ resolveWithObject: true });
      ready.set(f, data);
      flush();
    }
  }));

  await doneP;
  ff.stdin.end();
  await new Promise((res, rej) => ff.on('close', (c) => (c === 0 ? res() : rej(new Error(`ffmpeg ${c}`)))));
  await browser.close();
  server.close();
  console.log(`3D SHUTTER RENDERED ${path.basename(args.out)} (${args.frames}f @ ${args.fps}fps, ${args.shutter}deg/${args.subframes}x-base/${args.transitionSubframes}x-trans) in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
}

main().catch((e) => { console.error(e); process.exit(1); });
