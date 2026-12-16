#!/usr/bin/env node
/**
 * Persistent headless Chromium Arabic RTL & Glass-Mask Sprite Baker for Sadeq Studio.
 *
 * Launches ONE warm headless Chromium instance (`--headless=new --use-angle=metal`,
 * `omitBackground: true`) per batch manifest, renders all Arabic/English captions,
 * karaoke word states, structured editorial/glass cards, and legacy overlays via
 * native Blink + HarfBuzz + ICU shaping, and writes tightly-cropped transparent PNGs
 * plus pixel-aligned 1-channel glass masks for FFmpeg frosted-glass compositing.
 *
 * Strictly local & offline: blocks external network requests and never mutates source media.
 *
 * Usage:
 *   node sprite_baker.cjs <manifest.json> <output_dir>
 */
'use strict';

const fs = require('fs');
const path = require('path');
const os = require('os');
const { fileURLToPath } = require('url');

// ---------------------------------------------------------------------------
// Browser Launcher: Playwright (via browser_runtime.cjs / playwright) with
// seamless fallback to bundled puppeteer-core + local Chrome/Chromium.
// ---------------------------------------------------------------------------
const CHROMIUM_ARGS = [
  '--headless=new',
  '--use-angle=metal',
  '--no-sandbox',
  '--disable-setuid-sandbox',
  '--disable-dev-shm-usage',
  '--font-render-hinting=none',
  '--disable-gpu-sandbox',
  '--hide-scrollbars',
];

function findChromeExecutable() {
  const candidates = [
    process.env.SADEQ_CHROME,
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser',
  ].filter(Boolean);
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  return undefined;
}

async function launchBrowser() {
  // 1. Try local browser_runtime.cjs (Playwright) first when playwright is installed
  try {
    const rt = require('./browser_runtime.cjs');
    if (rt && rt.chromium) {
      const baseOpts = typeof rt.launchOptions === 'function' ? rt.launchOptions() : { headless: true };
      const mergedArgs = Array.from(new Set([...(baseOpts.args || []), ...CHROMIUM_ARGS]));
      const browser = await rt.chromium.launch({ ...baseOpts, headless: true, args: mergedArgs });
      return { engine: 'playwright', browser };
    }
  } catch (_) {
    // Playwright not installed in local node_modules; try fallback below.
  }

  // 2. Try direct playwright if resolvable via SADEQ_PLAYWRIGHT
  if (process.env.SADEQ_PLAYWRIGHT) {
    try {
      const pw = require(process.env.SADEQ_PLAYWRIGHT);
      if (pw && pw.chromium) {
        const execPath = findChromeExecutable();
        const browser = await pw.chromium.launch({
          headless: true,
          ...(execPath ? { executablePath: execPath } : {}),
          args: CHROMIUM_ARGS,
        });
        return { engine: 'playwright', browser };
      }
    } catch (_) {
      // Fall through to puppeteer-core
    }
  }

  // 3. Fallback to bundled puppeteer-core (shipped in node_modules)
  const puppeteer = require('puppeteer-core');
  const execPath = findChromeExecutable();
  if (!execPath) {
    throw new Error(
      'No Chrome/Chromium binary found. Install Google Chrome or set SADEQ_CHROME.'
    );
  }
  const browser = await puppeteer.launch({
    executablePath: execPath,
    headless: true,
    args: CHROMIUM_ARGS,
  });
  return { engine: 'puppeteer', browser };
}

async function createIsolatedPage(engine, browser, width, height, dpr) {
  if (engine === 'playwright') {
    const context = await browser.newContext({
      viewport: { width, height },
      deviceScaleFactor: dpr,
    });
    const page = await context.newPage();
    await page.route('**/*', (route) => {
      const url = route.request().url();
      if (url.startsWith('data:') || url.startsWith('about:') || url.startsWith('blob:')) {
        return route.continue();
      }
      return route.abort();
    });
    return {
      page,
      close: async () => context.close(),
      screenshotClip: async (clip, omitBackground, outPath) => {
        await page.screenshot({ path: outPath, clip, omitBackground });
      },
    };
  }

  // Puppeteer
  const page = await browser.newPage();
  await page.setViewport({ width, height, deviceScaleFactor: dpr });
  await page.setRequestInterception(true);
  page.on('request', (req) => {
    const url = req.url();
    if (url.startsWith('data:') || url.startsWith('about:') || url.startsWith('blob:')) {
      req.continue();
    } else {
      req.abort();
    }
  });
  return {
    page,
    close: async () => page.close(),
    screenshotClip: async (clip, omitBackground, outPath) => {
      await page.screenshot({ path: outPath, clip, omitBackground });
    },
  };
}

// ---------------------------------------------------------------------------
// Local Font Inlining (converts file:// or local paths to cached data: URIs)
// ---------------------------------------------------------------------------
const _fontDataCache = new Map();

function fontMime(filePath) {
  const ext = path.extname(filePath).toLowerCase();
  if (ext === '.otf') return 'font/otf';
  if (ext === '.woff2') return 'font/woff2';
  if (ext === '.woff') return 'font/woff';
  return 'font/ttf';
}

function fileToDataUri(localPath, mimeOverride) {
  const resolved = path.resolve(localPath);
  if (_fontDataCache.has(resolved)) return _fontDataCache.get(resolved);
  if (!fs.existsSync(resolved)) return null;
  const mime = mimeOverride || fontMime(resolved);
  const b64 = fs.readFileSync(resolved).toString('base64');
  const uri = `data:${mime};base64,${b64}`;
  _fontDataCache.set(resolved, uri);
  return uri;
}

function inlineFileUrlsInCss(cssText) {
  if (!cssText) return '';
  return cssText.replace(/url\(\s*(['"]?)(file:\/\/[^)'"]+)\1\s*\)/gi, (match, _q, fileUrl) => {
    try {
      const localPath = fileURLToPath(fileUrl);
      const uri = fileToDataUri(localPath);
      if (uri) return `url("${uri}")`;
    } catch (_) {
      // Ignore unparseable URL
    }
    return match;
  });
}

function buildAutoFontCss(manifest) {
  const blocks = [];
  if (manifest.fontCss) {
    blocks.push(inlineFileUrlsInCss(String(manifest.fontCss)));
  }
  if (Array.isArray(manifest.fonts)) {
    for (const f of manifest.fonts) {
      if (!f || !f.family || !f.path) continue;
      const uri = fileToDataUri(f.path);
      if (!uri) continue;
      const weight = f.weight || '100 900';
      const style = f.style || 'normal';
      blocks.push(
        `@font-face { font-family: ${JSON.stringify(f.family)}; src: url("${uri}"); font-weight: ${weight}; font-style: ${style}; font-display: block; }`
      );
    }
  }

  // Always wire reliable local fallback fonts from SADEQ_FONT_DIR / ~/Library/Fonts
  // Only base64-inline fonts referenced in the manifest plus 2 core Arabic/Latin fallbacks.
  const referenced = new Set(['Alexandria', 'Noto Sans Arabic']);
  for (const s of (manifest.sprites || [])) {
    if (s.font) referenced.add(s.font);
    if (s.emphasisFont) referenced.add(s.emphasisFont);
    if (s.bodyFont) referenced.add(s.bodyFont);
  }
  const fontDir = process.env.SADEQ_FONT_DIR || path.join(os.homedir(), 'Library', 'Fonts');
  const defaults = [
    { family: 'Alexandria', file: 'Alexandria-VariableFont_wght.ttf', weight: '100 900' },
    { family: 'Noto Sans Arabic', file: 'NotoSansArabic-VariableFont_wdth,wght.ttf', weight: '100 900' },
    { family: 'Hacen Beirut', file: 'Hacen Beirut.ttf', weight: '400 800' },
    { family: 'Noto Kufi Arabic', file: 'NotoKufiArabic-Bold.ttf', weight: '700' },
    { family: 'Noto Kufi Arabic', file: 'NotoKufiArabic-Black.ttf', weight: '900' },
    { family: 'Noto Kufi Arabic', file: 'NotoKufiArabic-Regular.ttf', weight: '400' },
    { family: 'Almarai', file: 'Almarai-Regular.ttf', weight: '400' },
    { family: 'Almarai', file: 'Almarai-Bold.ttf', weight: '700' },
    { family: 'Almarai', file: 'Almarai-ExtraBold.ttf', weight: '800' },
    { family: 'Montserrat', file: 'Montserrat-VariableFont_wght.ttf', weight: '100 900' },
  ];
  const existingCss = blocks.join('\n');
  for (const d of defaults) {
    if (!referenced.has(d.family)) continue;
    if (existingCss.includes(`"${d.family}"`) || existingCss.includes(`'${d.family}'`)) continue;
    const fp = path.join(fontDir, d.file);
    const uri = fileToDataUri(fp);
    if (uri) {
      blocks.push(
        `@font-face { font-family: ${JSON.stringify(d.family)}; src: url("${uri}"); font-weight: ${d.weight}; font-style: normal; font-display: block; }`
      );
    }
  }
  return blocks.join('\n');
}

// ---------------------------------------------------------------------------
// Arabic RTL & BiDi HTML Helpers (safe escaping + <bdi dir="ltr"> isolation)
// ---------------------------------------------------------------------------
const ARABIC_RE = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]/;
// Matches embedded LTR runs: prices ($120), percents (+80%, 45%), ratios (9/10),
// digit+Latin unit tokens (2s, 4K, 60fps, 1080p, 120Hz), and Latin phrases (Meta Ads 2026, iOS 26, GPT-5).
const LTR_ATOM =
  '(?:[+\\-$€£¥]?\\d+(?:[.,:/-]\\d+)*(?:%|[$€£¥×°]|[A-Za-z][A-Za-z0-9]{0,11})?|[A-Za-z][A-Za-z0-9]*(?:[._/\'’+-][A-Za-z0-9]+)*\\+*)';
const LTR_TOKEN_RE = new RegExp(
  `(?<![A-Za-z0-9])(${LTR_ATOM}(?:(?:\\s+|(?:\\s*[→←\\-–—/×]\\s*))${LTR_ATOM})*)(?![A-Za-z0-9])`,
  'g'
);

function escapeHtml(str) {
  return String(str == null ? '' : str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function hasArabic(text) {
  return ARABIC_RE.test(String(text || ''));
}

// ---------------------------------------------------------------------------
// Smart Arabic Kashida Head-Gap (U+0640) for behind_subject depthTitle
// ---------------------------------------------------------------------------
const ARABIC_DIACRITIC_RE = /^[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]$/;
const ARABIC_NON_LEFT_JOINING = new Set([
  'ا', 'أ', 'إ', 'آ', 'ٱ',
  'د', 'ذ', 'ر', 'ز', 'ژ',
  'و', 'ؤ', 'ة', 'ى', 'ء',
  '\u0640',
]);
const ARABIC_DUAL_JOINING = new Set([
  'ب', 'ت', 'ث', 'ج', 'ح', 'خ',
  'س', 'ش', 'ص', 'ض', 'ط', 'ظ',
  'ع', 'غ', 'ف', 'ق', 'ك', 'ل',
  'م', 'ن', 'ه', 'ي', 'ئ',
  'پ', 'چ', 'گ', 'ک', 'ی', 'ہ',
]);
const ARABIC_ALEFS = new Set(['ا', 'أ', 'إ', 'آ', 'ٱ']);
const ARABIC_ACCEPTS_RIGHT_JOIN = new Set([
  ...ARABIC_DUAL_JOINING,
  'ا', 'أ', 'إ', 'آ', 'ٱ',
  'د', 'ذ', 'ر', 'ز', 'ژ',
  'و', 'ؤ', 'ة', 'ى',
]);

function segmentArabicClusters(word) {
  const clusters = [];
  for (const ch of Array.from(String(word || ''))) {
    if (ARABIC_DIACRITIC_RE.test(ch) && clusters.length > 0) {
      const prev = clusters[clusters.length - 1];
      prev.marks += ch;
      prev.raw += ch;
    } else {
      clusters.push({ base: ch, marks: '', raw: ch });
    }
  }
  return clusters;
}

function findValidKashidaSites(clusters) {
  const sites = [];
  for (let i = 0; i < clusters.length - 1; i++) {
    const curr = clusters[i].base;
    const next = clusters[i + 1].base;
    if (!ARABIC_DUAL_JOINING.has(curr)) continue;
    if (ARABIC_NON_LEFT_JOINING.has(curr)) continue;
    if (!ARABIC_ACCEPTS_RIGHT_JOIN.has(next)) continue;
    // Never break the mandatory Lam-Alef ligature (لا / لأ / لإ / لآ / لٱ)
    if (curr === 'ل' && ARABIC_ALEFS.has(next)) continue;
    sites.push(i);
  }
  return sites;
}

function normalizeUnitCoord(val, fallback) {
  const n = Number(val);
  if (!Number.isFinite(n)) return fallback;
  return n > 1.5 ? n / 100.0 : n;
}

function applyArabicHeadGap(text, headBox, layerBox) {
  const raw = String(text == null ? '' : text);
  const trimmed = raw.trim();
  const passthrough = {
    text: raw,
    html: wrapBidiPlain(raw),
    mode: 'none',
    kashidaCount: 0,
    wordGapPx: 0,
    headSpanNorm: 0,
    applied: false,
  };
  if (!trimmed || !hasArabic(trimmed)) {
    return passthrough;
  }

  const lb = (layerBox && typeof layerBox === 'object') ? layerBox : {};
  let hb = (headBox && typeof headBox === 'object') ? headBox : null;
  if (hb && hb.detected === false) {
    return passthrough;
  }
  if (!hb) {
    if (lb.headGap === true) {
      hb = {
        detected: true,
        cx: 0.5,
        cy: 0.30,
        width: 0.24,
        height: 0.28,
        left_x: 0.38,
        right_x: 0.62,
        top_y: 0.16,
        bottom_y: 0.44,
      };
    } else {
      return passthrough;
    }
  }

  const hW = normalizeUnitCoord(hb.width != null ? hb.width : hb.w, 0.22);
  const hCx = normalizeUnitCoord(
    hb.cx != null ? hb.cx : (hb.left_x != null && hb.right_x != null ? (Number(hb.left_x) + Number(hb.right_x)) * 0.5 : (hb.x != null ? Number(hb.x) + hW * 0.5 : 0.5)),
    0.5
  );
  const hLeft = Math.max(0, Math.min(1, normalizeUnitCoord(hb.left_x != null ? hb.left_x : (hCx - hW * 0.5), hCx - hW * 0.5)));
  const hRight = Math.max(hLeft, Math.min(1, normalizeUnitCoord(hb.right_x != null ? hb.right_x : (hCx + hW * 0.5), hCx + hW * 0.5)));

  const lCx = normalizeUnitCoord(lb.x != null ? lb.x : lb.cx, 0.5);
  const lW = Math.max(0.1, normalizeUnitCoord(lb.width != null ? lb.width : lb.w, 0.92));
  const lLeft = Math.max(0, lCx - lW * 0.5);
  const lRight = Math.min(1, lCx + lW * 0.5);

  // Check vertical proximity when both boxes provide vertical coordinates
  if (lb.y != null && (hb.top_y != null || hb.bottom_y != null)) {
    const lY = normalizeUnitCoord(lb.y, 0.24);
    const hTop = normalizeUnitCoord(hb.top_y, 0.16);
    const hBot = normalizeUnitCoord(hb.bottom_y, 0.46);
    if (lY < hTop - 0.24 || lY > hBot + 0.22) {
      return passthrough;
    }
  }

  const ovLeft = Math.max(lLeft, hLeft);
  const ovRight = Math.min(lRight, hRight);
  const occNorm = Math.max(0, ovRight - ovLeft);
  if (occNorm < 0.04) {
    return passthrough;
  }

  const canvasW = num(lb.canvasW, 1080);
  const fontSize = num(lb.fontSize, 132);
  // In RTL reading order, 0.0 is the right edge (start of word) and 1.0 is the left edge (end)
  const rtlPos = Math.max(0.15, Math.min(0.85, (lRight - hCx) / Math.max(0.05, lRight - lLeft)));

  // Handle multi-line titles by applying head-gap to the primary Arabic line
  if (trimmed.includes('\n')) {
    const lines = raw.split('\n');
    let targetLineIdx = Math.floor(lines.length / 2);
    if (!hasArabic(lines[targetLineIdx])) {
      targetLineIdx = lines.findIndex((ln) => hasArabic(ln));
    }
    if (targetLineIdx < 0) return passthrough;
    const sub = applyArabicHeadGap(lines[targetLineIdx], hb, lb);
    if (!sub.applied) return passthrough;
    const outLinesText = lines.map((ln, idx) => (idx === targetLineIdx ? sub.text : ln));
    const outLinesHtml = lines.map((ln, idx) => (idx === targetLineIdx ? sub.html : wrapBidiPlain(ln)));
    return {
      ...sub,
      text: outLinesText.join('\n'),
      html: outLinesHtml.join('<br>'),
    };
  }

  const words = trimmed.split(/\s+/).filter(Boolean);

  // Multi-word Arabic title: balanced horizontal word-gap around the speaker's head
  if (words.length >= 2) {
    const splitIdx = Math.max(1, Math.min(words.length - 1, Math.round(rtlPos * words.length)));
    const rightWords = words.slice(0, splitIdx).join(' ');
    const leftWords = words.slice(splitIdx).join(' ');
    const wordGapPx = Math.round(
      Math.max(fontSize * 0.65, Math.min(canvasW * 0.40, occNorm * canvasW * 0.92))
    );
    const html =
      `<span class="head-gap-side">${wrapBidiPlain(rightWords)}</span>` +
      `<span class="head-gap-spacer" style="display:inline-block;width:${wordGapPx}px;" aria-hidden="true"></span>` +
      `<span class="head-gap-side">${wrapBidiPlain(leftWords)}</span>`;
    return {
      text: `${rightWords} ${leftWords}`,
      html,
      mode: 'word_gap',
      kashidaCount: 0,
      wordGapPx,
      splitIndex: splitIdx,
      headSpanNorm: Number(occNorm.toFixed(4)),
      applied: true,
    };
  }

  // Single-word Arabic title: insert Kashida (U+0640) strictly after a valid dual-joining cluster
  const clusters = segmentArabicClusters(words[0]);
  const validSites = findValidKashidaSites(clusters);
  if (validSites.length === 0) {
    return {
      ...passthrough,
      headSpanNorm: Number(occNorm.toFixed(4)),
    };
  }

  const targetIdx = rtlPos * Math.max(1, clusters.length - 1);
  let bestSite = validSites[0];
  let bestDist = Math.abs(bestSite - targetIdx);
  for (const s of validSites) {
    const d = Math.abs(s - targetIdx);
    if (d < bestDist) {
      bestDist = d;
      bestSite = s;
    }
  }

  const occPx = occNorm * canvasW * 0.85;
  const kashidaCount = Math.max(2, Math.min(8, Math.round(occPx / Math.max(16, fontSize * 0.38))));
  const kashidaRun = '\u0640'.repeat(kashidaCount);
  const stretched = clusters
    .map((cl, idx) => (idx === bestSite ? cl.raw + kashidaRun : cl.raw))
    .join('');

  return {
    text: stretched,
    html: wrapBidiPlain(stretched),
    mode: 'kashida',
    kashidaCount,
    wordGapPx: 0,
    insertIndex: bestSite,
    headSpanNorm: Number(occNorm.toFixed(4)),
    applied: true,
  };
}

function wrapBidiPlain(raw) {
  const str = String(raw == null ? '' : raw);
  if (!hasArabic(str)) {
    return escapeHtml(str).replace(/\n/g, '<br>');
  }
  // Preserve pre-wrapped <bdi dir="ltr">...</bdi> markers safely without double-wrapping,
  // and match LTR tokens on raw text before HTML-escaping so entities (&amp;) are never split.
  const parts = str.split(/(<bdi\b[^>]*>.*?<\/bdi>)/gi);
  return parts
    .map((part) => {
      const m = part.match(/^<bdi\b[^>]*>(.*?)<\/bdi>$/i);
      if (m) {
        return `<bdi dir="ltr" class="bdi-ltr">${escapeHtml(m[1])}</bdi>`;
      }
      let out = '';
      let last = 0;
      LTR_TOKEN_RE.lastIndex = 0;
      let match;
      while ((match = LTR_TOKEN_RE.exec(part)) !== null) {
        out += escapeHtml(part.slice(last, match.index));
        out += `<bdi dir="ltr" class="bdi-ltr">${escapeHtml(match[0])}</bdi>`;
        last = match.index + match[0].length;
      }
      out += escapeHtml(part.slice(last));
      return out.replace(/\n/g, '<br>');
    })
    .join('');
}

function fontStack(fontName, fallback) {
  const quote = (n) => `'${String(n).replace(/['"\\]/g, '')}'`;
  const parts = [];
  if (fontName) parts.push(quote(fontName));
  if (fallback) parts.push(quote(fallback));
  parts.push("'Alexandria'", "'Noto Sans Arabic'", "'Hacen Beirut'", "'Almarai'", '-apple-system', 'sans-serif');
  return parts.join(', ');
}

function num(val, fallback) {
  const n = Number(val);
  return Number.isFinite(n) ? n : fallback;
}

function imgPathToDataUri(filePath) {
  if (!filePath || !fs.existsSync(filePath)) return null;
  const ext = path.extname(filePath).toLowerCase();
  const mime =
    ext === '.png' ? 'image/png' :
    ext === '.webp' ? 'image/webp' :
    ext === '.svg' ? 'image/svg+xml' :
    'image/jpeg';
  return `data:${mime};base64,${fs.readFileSync(filePath).toString('base64')}`;
}

function resolveBackgroundColor(bg, fallback) {
  if (typeof bg === 'string' && bg.trim()) return bg.trim();
  if (bg && typeof bg === 'object' && typeof bg.color === 'string' && bg.color.trim()) {
    return bg.color.trim();
  }
  return fallback;
}

function resolveSurfaceTheme(spec, lightTheme) {
  const white = (lightTheme && lightTheme.white) || '#F5F2EC';
  const black = (lightTheme && lightTheme.black) || '#141312';
  const accent = spec.accentColor || spec.highlightColor || spec.accent || '#E2A857';
  const textColor = spec.color || white;
  const surfaceBg = resolveBackgroundColor(spec.surfaceBg || spec.background, 'rgba(18, 17, 16, 0.44)');
  const borderColor = spec.borderColor || (spec.background && typeof spec.background === 'object' && spec.background.borderColor) || 'rgba(255, 255, 255, 0.18)';
  return { white, black, accent, textColor, surfaceBg, borderColor };
}

function buildTextStrokeShadowCss(spec, scale) {
  const stroke = spec.stroke;
  let strokeCss = '';
  if (stroke && typeof stroke === 'object' && num(stroke.width, 0) > 0) {
    const sw = Math.max(0.5, num(stroke.width, 0) * scale);
    strokeCss = `-webkit-text-stroke: ${sw.toFixed(2)}px ${stroke.color || 'rgba(18,17,16,0.85)'}; paint-order: stroke fill;`;
  } else if (typeof stroke === 'number' && stroke > 0) {
    const sw = Math.max(0.5, stroke * scale);
    strokeCss = `-webkit-text-stroke: ${sw.toFixed(2)}px rgba(18,17,16,0.85); paint-order: stroke fill;`;
  }
  let shadowCss = `text-shadow: 0 ${(2 * scale).toFixed(1)}px ${(8 * scale).toFixed(1)}px rgba(0,0,0,0.52), 0 ${(10 * scale).toFixed(1)}px ${(28 * scale).toFixed(1)}px rgba(0,0,0,0.28);`;
  if (spec.shadow === false || spec.shadow === 'none') {
    shadowCss = 'text-shadow: none;';
  } else if (typeof spec.shadow === 'string' && spec.shadow.trim()) {
    shadowCss = `text-shadow: ${spec.shadow};`;
  }
  return `${strokeCss} ${shadowCss}`;
}

// ---------------------------------------------------------------------------
// Sprite HTML Builders
// ---------------------------------------------------------------------------
function renderCaptionPhraseHtml(spec, activeWordIndex, scale, canvasW, lightTheme) {
  const theme = spec.theme || 'clean_word_highlight';
  const palette = resolveSurfaceTheme(spec, lightTheme);
  const words = Array.isArray(spec.words) && spec.words.length
    ? spec.words
    : String(spec.text || '').split(/\s+/).filter(Boolean).map((w) => ({ text: w }));
  const fullText = words.map((w) => w.text).join(' ');
  const isRtl = hasArabic(fullText);
  const maxWidthPx = Math.round((num(spec.maxWidthPct, 78) / 100) * canvasW);
  const baseFontSize = Math.round(num(spec.fontSize, 56) * scale * (isRtl ? 1.06 : 1.0));
  const baseFont = fontStack(spec.font || 'Alexandria');
  const emphFont = fontStack(spec.emphasisFont || spec.font || 'Alexandria');
  const baseWeight = num(spec.fontWeight, theme === 'one_loud_word' ? 500 : 700);
  const emphWeight = num(spec.emphasisWeight, 900);
  const lineHeight = num(spec.lineHeight, 1.42);
  const emphasisColor = spec.emphasisColor || spec.highlightColor || palette.accent;
  const accentBg = spec.accentBg || 'rgba(226, 168, 87, 0.24)';
  const textFx = buildTextStrokeShadowCss(spec, scale);

  const isFrosted = theme === 'frosted_pill' || Boolean(spec.glass);

  const spans = words.map((w, idx) => {
    const active = idx === activeWordIndex;
    const isEmphasis = Boolean(w.emphasis || w.accent);
    const wordHtml = wrapBidiPlain(w.text);
    const styles = [
      'display:inline-block',
      'isolation:isolate',
      'white-space:pre',
      `padding:0 ${(4 * scale).toFixed(1)}px`,
      `border-radius:${(10 * scale).toFixed(1)}px`,
    ];

    if (theme === 'one_loud_word') {
      if (isEmphasis) {
        styles.push(`font-family:${emphFont}`);
        styles.push(`font-weight:${emphWeight}`);
        styles.push(`font-size:${Math.round(baseFontSize * 1.18)}px`);
        styles.push(`color:${emphasisColor}`);
      } else {
        styles.push(`color:${active ? palette.white : 'rgba(245,242,236,0.92)'}`);
      }
      if (active) {
        styles.push('transform:scale(1.04)');
        styles.push(`text-shadow:0 0 ${(18 * scale).toFixed(1)}px rgba(255,255,255,0.28), 0 ${(3 * scale).toFixed(1)}px ${(10 * scale).toFixed(1)}px rgba(0,0,0,0.6)`);
      }
    } else if (theme === 'soft_glow') {
      if (active) {
        styles.push(`color:${palette.white}`);
        styles.push(`background:${accentBg}`);
        styles.push(`box-shadow:0 0 ${(22 * scale).toFixed(1)}px ${accentBg}`);
        styles.push(`padding:${(2 * scale).toFixed(1)}px ${(10 * scale).toFixed(1)}px`);
      } else if (isEmphasis) {
        styles.push(`color:${emphasisColor}`);
        styles.push(`font-weight:${emphWeight}`);
      }
    } else if (theme === 'frosted_pill') {
      if (active) {
        styles.push(`color:${emphasisColor}`);
        styles.push(`font-weight:${Math.max(baseWeight, 800)}`);
        styles.push('transform:scale(1.03)');
      } else if (isEmphasis) {
        styles.push(`color:${emphasisColor}`);
      }
    } else if (theme === 'two_tone_stack') {
      const secondHalf = idx >= Math.ceil(words.length / 2);
      if (secondHalf || isEmphasis) {
        styles.push(`color:${emphasisColor}`);
        styles.push(`font-weight:${emphWeight}`);
      }
      if (active) {
        styles.push('transform:scale(1.04)');
      }
    } else if (theme === 'chest_whisper') {
      if (active) {
        styles.push(`color:${emphasisColor}`);
        styles.push('transform:scale(1.03)');
      } else {
        styles.push(`color:${palette.textColor}`);
      }
    } else {
      // clean_word_highlight (default)
      if (active) {
        styles.push(`color:${emphasisColor}`);
        styles.push('transform:scale(1.04)');
      } else if (isEmphasis) {
        styles.push(`color:${emphasisColor}`);
        styles.push(`font-weight:${emphWeight}`);
      }
    }
    return `<span class="cap-word" style="${styles.join(';')}">${wordHtml}</span>`;
  });

  const padY = Math.round((isFrosted ? 16 : 8) * scale);
  const padX = Math.round((isFrosted ? 26 : 12) * scale);
  const boxClass = isFrosted ? 'sprite-box glass-surface frosted-caption-pill' : 'sprite-box caption-box';
  const boxStyle = [
    `max-width:${maxWidthPx}px`,
    `font-family:${baseFont}`,
    `font-size:${baseFontSize}px`,
    `font-weight:${baseWeight}`,
    `line-height:${lineHeight}`,
    `color:${palette.textColor}`,
    `text-align:${spec.textAlign || 'center'}`,
    `padding:${padY}px ${padX}px`,
    'text-wrap:balance',
    'isolation:isolate',
    textFx,
  ];
  if (isFrosted) {
    boxStyle.push(`background:${spec.surfaceBg || 'rgba(18, 17, 16, 0.50)'}`);
    boxStyle.push(`border:${(1.2 * scale).toFixed(1)}px solid ${palette.borderColor}`);
    boxStyle.push(`border-radius:${Math.round(num(spec.borderRadius, 22) * scale)}px`);
    boxStyle.push(`box-shadow:0 ${(12 * scale).toFixed(1)}px ${(34 * scale).toFixed(1)}px rgba(0,0,0,0.34), inset 0 1px 0 rgba(255,255,255,0.16)`);
  }

  return {
    html: `<div class="${boxClass}" dir="${isRtl ? 'rtl' : 'ltr'}" lang="${isRtl ? 'ar' : 'en'}" style="${boxStyle.join(';')}">${spans.join(' ')}</div>`,
    hasGlass: isFrosted,
    padPx: Math.round(30 * scale),
  };
}

function renderCardHtml(spec, scale, canvasW, lightTheme) {
  const type = spec.type;
  const palette = resolveSurfaceTheme(spec, lightTheme);
  const widthPx = Math.round((num(spec.width, 72) / 100) * canvasW);
  const titleFont = fontStack(spec.font || 'Alexandria');
  const bodyFont = fontStack(spec.bodyFont || spec.font || 'Noto Sans Arabic');
  const metricTexts = Array.isArray(spec.metrics)
    ? spec.metrics.map((m) => (typeof m === 'string' ? m : (m && (m.label || m.text)) || ''))
    : [];
  const allText = [spec.title, spec.headline, spec.label, spec.text, spec.subtitle, spec.kicker, spec.name, spec.role, ...(spec.items || spec.bullets || []), ...metricTexts]
    .filter(Boolean)
    .join(' ');
  const isRtl = spec.dir ? spec.dir === 'rtl' : hasArabic(allText);
  const dirAttr = `dir="${isRtl ? 'rtl' : 'ltr'}" lang="${isRtl ? 'ar' : 'en'}"`;
  const padPx = Math.round(34 * scale);

  if (type === 'glassStat') {
    const val = spec.value != null ? String(spec.value) : String(spec.text || '0%');
    const label = spec.label || spec.title || '';
    const delta = spec.delta || spec.sublabel || spec.subtitle || '';
    const rad = Math.round(num(spec.borderRadius, 26) * scale);
    const valSize = Math.round(num(spec.valueFontSize, 84) * scale);
    const lblSize = Math.round(num(spec.fontSize, 32) * scale);
    const cardW = Math.round((num(spec.width, 54) / 100) * canvasW);
    const html = `
      <div class="sprite-box glass-surface card-glass-stat" ${dirAttr} style="
        width:${cardW}px;
        border-radius:${rad}px;
        padding:${Math.round(28 * scale)}px ${Math.round(32 * scale)}px;
        background:linear-gradient(150deg, rgba(255,255,255,0.14) 0%, ${palette.surfaceBg} 42%, rgba(12,12,12,0.56) 100%);
        border:${(1.5 * scale).toFixed(1)}px solid ${palette.borderColor};
        box-shadow:0 ${(18 * scale).toFixed(1)}px ${(44 * scale).toFixed(1)}px rgba(0,0,0,0.38), inset 0 1px 0 rgba(255,255,255,0.28);
        color:${palette.white};
        font-family:${titleFont};
        isolation:isolate;
      ">
        <div class="stat-top" style="display:flex;align-items:baseline;justify-content:space-between;gap:${Math.round(14 * scale)}px;">
          <bdi dir="ltr" class="bdi-ltr" style="font-size:${valSize}px;font-weight:900;line-height:1.05;letter-spacing:-0.02em;color:${palette.white};text-shadow:0 ${(4 * scale).toFixed(1)}px ${(16 * scale).toFixed(1)}px rgba(0,0,0,0.32);">${escapeHtml(val)}</bdi>
          ${delta ? `<span style="font-size:${Math.round(22 * scale)}px;font-weight:700;color:${palette.accent};background:rgba(255,255,255,0.09);border:1px solid rgba(255,255,255,0.14);border-radius:999px;padding:${Math.round(5 * scale)}px ${Math.round(14 * scale)}px;">${wrapBidiPlain(delta)}</span>` : ''}
        </div>
        ${label ? `<div style="margin-top:${Math.round(10 * scale)}px;font-family:${bodyFont};font-size:${lblSize}px;font-weight:600;line-height:1.42;color:rgba(245,242,236,0.88);">${wrapBidiPlain(label)}</div>` : ''}
        <div style="margin-top:${Math.round(14 * scale)}px;height:${Math.max(3, Math.round(4 * scale))}px;width:${Math.round(64 * scale)}px;border-radius:999px;background:${palette.accent};opacity:0.9;"></div>
      </div>`;
    return { html, hasGlass: spec.glass !== false, padPx };
  }

  if (type === 'calloutFrame') {
    const kicker = spec.kicker || spec.tag || '';
    const title = spec.title || spec.headline || spec.text || '';
    const subtitle = spec.subtitle || spec.body || '';
    const bullets = Array.isArray(spec.bullets) ? spec.bullets : [];
    const useGlass = spec.glass !== false;
    const rad = Math.round(num(spec.borderRadius, 18) * scale);
    const corner = Math.round(16 * scale);
    const html = `
      <div class="sprite-box ${useGlass ? 'glass-surface' : ''} card-callout" ${dirAttr} style="
        position:relative;
        width:${widthPx}px;
        border-radius:${rad}px;
        padding:${Math.round(26 * scale)}px ${Math.round(30 * scale)}px;
        background:${useGlass ? palette.surfaceBg : 'rgba(16,15,14,0.74)'};
        border:${(1.5 * scale).toFixed(1)}px solid ${palette.borderColor};
        box-shadow:0 ${(14 * scale).toFixed(1)}px ${(38 * scale).toFixed(1)}px rgba(0,0,0,0.36);
        color:${palette.white};
        font-family:${titleFont};
        isolation:isolate;
      ">
        <span class="callout-corner" style="position:absolute;top:-1px;${isRtl ? 'right' : 'left'}:-1px;width:${corner}px;height:${corner}px;border-top:${(3 * scale).toFixed(1)}px solid ${palette.accent};border-${isRtl ? 'right' : 'left'}:${(3 * scale).toFixed(1)}px solid ${palette.accent};border-radius:${isRtl ? `0 ${rad}px 0 0` : `${rad}px 0 0 0`};"></span>
        <span class="callout-corner" style="position:absolute;bottom:-1px;${isRtl ? 'left' : 'right'}:-1px;width:${corner}px;height:${corner}px;border-bottom:${(3 * scale).toFixed(1)}px solid ${palette.accent};border-${isRtl ? 'left' : 'right'}:${(3 * scale).toFixed(1)}px solid ${palette.accent};border-radius:${isRtl ? `0 0 0 ${rad}px` : `0 0 ${rad}px 0`};"></span>
        ${kicker ? `<div style="display:inline-block;font-size:${Math.round(22 * scale)}px;font-weight:700;letter-spacing:0.02em;color:${palette.accent};margin-bottom:${Math.round(8 * scale)}px;">${wrapBidiPlain(kicker)}</div>` : ''}
        ${title ? `<div style="font-size:${Math.round(num(spec.fontSize, 42) * scale)}px;font-weight:${num(spec.fontWeight, 800)};line-height:1.36;color:${palette.white};">${wrapBidiPlain(title)}</div>` : ''}
        ${subtitle ? `<div style="margin-top:${Math.round(8 * scale)}px;font-family:${bodyFont};font-size:${Math.round(28 * scale)}px;font-weight:500;line-height:1.45;color:rgba(245,242,236,0.82);">${wrapBidiPlain(subtitle)}</div>` : ''}
        ${bullets.length ? `<ul style="margin:${Math.round(14 * scale)}px 0 0;padding:0;list-style:none;display:flex;flex-direction:column;gap:${Math.round(8 * scale)}px;">
          ${bullets.map((b) => `<li style="display:flex;align-items:center;gap:${Math.round(10 * scale)}px;font-family:${bodyFont};font-size:${Math.round(27 * scale)}px;font-weight:500;line-height:1.42;color:rgba(245,242,236,0.92);"><span style="width:${Math.round(8 * scale)}px;height:${Math.round(8 * scale)}px;border-radius:999px;background:${palette.accent};flex:none;"></span><span>${wrapBidiPlain(b)}</span></li>`).join('')}
        </ul>` : ''}
      </div>`;
    return { html, hasGlass: useGlass, padPx };
  }

  if (type === 'rtlChecklist') {
    const title = spec.title || '';
    const items = Array.isArray(spec.items) ? spec.items : (Array.isArray(spec.bullets) ? spec.bullets : []);
    const useGlass = spec.glass !== false;
    const rad = Math.round(num(spec.borderRadius, 24) * scale);
    const iconSz = Math.round(28 * scale);
    const checkSvg = `<svg width="${iconSz}" height="${iconSz}" viewBox="0 0 24 24" fill="none" style="flex:none;"><circle cx="12" cy="12" r="11" fill="${palette.accent}" fill-opacity="0.22" stroke="${palette.accent}" stroke-width="1.8"/><path d="M7.5 12.4L10.6 15.3L16.8 9" stroke="${palette.white}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    const html = `
      <div class="sprite-box ${useGlass ? 'glass-surface' : ''} card-checklist" ${dirAttr} style="
        width:${widthPx}px;
        border-radius:${rad}px;
        padding:${Math.round(24 * scale)}px ${Math.round(28 * scale)}px;
        background:${palette.surfaceBg};
        border:${(1.4 * scale).toFixed(1)}px solid ${palette.borderColor};
        box-shadow:0 ${(16 * scale).toFixed(1)}px ${(40 * scale).toFixed(1)}px rgba(0,0,0,0.36), inset 0 1px 0 rgba(255,255,255,0.20);
        color:${palette.white};
        font-family:${titleFont};
        isolation:isolate;
      ">
        ${title ? `<div style="font-size:${Math.round(num(spec.fontSize, 36) * scale)}px;font-weight:800;line-height:1.35;margin-bottom:${Math.round(14 * scale)}px;color:${palette.white};">${wrapBidiPlain(title)}</div>` : ''}
        <div style="display:flex;flex-direction:column;gap:${Math.round(12 * scale)}px;">
          ${items.map((item) => {
            const txt = typeof item === 'string' ? item : (item.text || item.label || '');
            return `<div style="display:flex;align-items:center;gap:${Math.round(12 * scale)}px;font-family:${bodyFont};font-size:${Math.round(29 * scale)}px;font-weight:600;line-height:1.42;color:rgba(245,242,236,0.95);">${checkSvg}<span>${wrapBidiPlain(txt)}</span></div>`;
          }).join('')}
        </div>
      </div>`;
    return { html, hasGlass: useGlass, padPx };
  }

  if (type === 'lowerThird') {
    const name = spec.speakerName || spec.title || spec.text || spec.name || '';
    const role = spec.role || spec.subtitle || spec.label || '';
    const useGlass = spec.glass !== false;
    const rad = Math.round(num(spec.borderRadius, 18) * scale);
    const barSide = isRtl ? 'border-right' : 'border-left';
    const html = `
      <div class="sprite-box ${useGlass ? 'glass-surface' : ''} card-lower-third" ${dirAttr} style="
        max-width:${widthPx}px;
        min-width:${Math.round(340 * scale)}px;
        border-radius:${rad}px;
        padding:${Math.round(18 * scale)}px ${Math.round(26 * scale)}px;
        background:${palette.surfaceBg};
        border:${(1.2 * scale).toFixed(1)}px solid ${palette.borderColor};
        ${barSide}:${Math.round(6 * scale)}px solid ${palette.accent};
        box-shadow:0 ${(12 * scale).toFixed(1)}px ${(32 * scale).toFixed(1)}px rgba(0,0,0,0.34), inset 0 1px 0 rgba(255,255,255,0.18);
        color:${palette.white};
        font-family:${titleFont};
        isolation:isolate;
      ">
        <div style="font-size:${Math.round(num(spec.fontSize, 36) * scale)}px;font-weight:800;line-height:1.32;">${wrapBidiPlain(name)}</div>
        ${role ? `<div style="margin-top:${Math.round(4 * scale)}px;font-family:${bodyFont};font-size:${Math.round(24 * scale)}px;font-weight:500;line-height:1.4;color:rgba(245,242,236,0.78);">${wrapBidiPlain(role)}</div>` : ''}
      </div>`;
    return { html, hasGlass: useGlass, padPx };
  }

  if (type === 'stackTag') {
    const rawTags = Array.isArray(spec.tags) && spec.tags.length
      ? spec.tags
      : (Array.isArray(spec.items) && spec.items.length ? spec.items : []);
    const tags = rawTags.length
      ? rawTags.map((t) => (typeof t === 'string' ? t : (t && (t.text || t.label)) || '')).filter(Boolean)
      : [spec.text || spec.label || spec.title || ''].filter(Boolean);
    const useGlass = spec.glass !== false;
    const rad = Math.round(num(spec.borderRadius, 999) * scale);
    const html = `
      <div class="sprite-box card-stack-tags" ${dirAttr} style="display:flex;flex-wrap:wrap;justify-content:center;gap:${Math.round(10 * scale)}px;max-width:${widthPx}px;isolation:isolate;">
        ${tags.map((tg) => `<div class="${useGlass ? 'glass-surface' : ''}" style="
          display:inline-flex;align-items:center;gap:${Math.round(8 * scale)}px;
          padding:${Math.round(10 * scale)}px ${Math.round(22 * scale)}px;
          border-radius:${rad}px;
          background:${palette.surfaceBg};
          border:${(1.2 * scale).toFixed(1)}px solid ${palette.borderColor};
          box-shadow:0 ${(8 * scale).toFixed(1)}px ${(24 * scale).toFixed(1)}px rgba(0,0,0,0.3);
          font-family:${titleFont};font-size:${Math.round(num(spec.fontSize, 26) * scale)}px;font-weight:700;line-height:1.38;color:${palette.white};
        "><span style="width:${Math.round(8 * scale)}px;height:${Math.round(8 * scale)}px;border-radius:999px;background:${palette.accent};"></span><span>${wrapBidiPlain(tg)}</span></div>`).join('')}
      </div>`;
    return { html, hasGlass: useGlass, padPx };
  }

  if (type === 'progressBar') {
    const label = spec.label || spec.title || spec.text || '';
    const pct = Math.max(0, Math.min(100, num(spec.progress != null ? spec.progress : spec.value, 65)));
    const useGlass = spec.glass !== false;
    const rad = Math.round(num(spec.borderRadius, 20) * scale);
    const html = `
      <div class="sprite-box ${useGlass ? 'glass-surface' : ''} card-progress" ${dirAttr} style="
        width:${widthPx}px;
        border-radius:${rad}px;
        padding:${Math.round(18 * scale)}px ${Math.round(24 * scale)}px;
        background:${palette.surfaceBg};
        border:${(1.2 * scale).toFixed(1)}px solid ${palette.borderColor};
        box-shadow:0 ${(10 * scale).toFixed(1)}px ${(28 * scale).toFixed(1)}px rgba(0,0,0,0.32);
        font-family:${titleFont};color:${palette.white};isolation:isolate;
      ">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:${Math.round(10 * scale)}px;">
          <span style="font-size:${Math.round(num(spec.fontSize, 26) * scale)}px;font-weight:700;line-height:1.35;">${wrapBidiPlain(label)}</span>
          <bdi dir="ltr" class="bdi-ltr" style="font-size:${Math.round(26 * scale)}px;font-weight:800;color:${palette.accent};">${Math.round(pct)}%</bdi>
        </div>
        <div style="width:100%;height:${Math.round(10 * scale)}px;border-radius:999px;background:rgba(255,255,255,0.14);overflow:hidden;">
          <div style="width:${pct}%;height:100%;border-radius:999px;background:linear-gradient(90deg, ${palette.accent}, ${palette.white});"></div>
        </div>
      </div>`;
    return { html, hasGlass: useGlass, padPx };
  }

  if (type === 'depthTitle') {
    const kicker = spec.kicker || '';
    const headline = spec.headline || spec.title || spec.text || '';
    const fontSize = Math.round(num(spec.fontSize, 132) * scale);
    const wantHeadGap =
      (spec.zPlane === 'behind_subject' && spec.headGap !== false && (Boolean(spec.headBox) || spec.headGap === true)) ||
      spec.headGap === true;
    const gapRes = wantHeadGap
      ? applyArabicHeadGap(headline, spec.headBox || null, {
          x: num(spec.x, 50),
          y: num(spec.y, 24),
          width: num(spec.width, 92),
          canvasW,
          fontSize,
          headGap: Boolean(spec.headGap),
        })
      : { text: headline, html: wrapBidiPlain(headline), mode: 'none', applied: false };
    const headlineStyle = [
      `font-size:${fontSize}px`,
      `font-weight:${num(spec.fontWeight, 900)}`,
      `line-height:${num(spec.lineHeight, 1.12)}`,
      'letter-spacing:-0.015em',
      `text-shadow:0 ${(10 * scale).toFixed(1)}px ${(36 * scale).toFixed(1)}px rgba(0,0,0,0.45)`,
      gapRes.mode === 'word_gap' ? 'white-space:nowrap' : 'text-wrap:balance',
    ].join(';');
    const html = `
      <div class="sprite-box card-depth-title" ${dirAttr} data-head-gap="${gapRes.mode}" style="
        max-width:${Math.round((num(spec.width, 92) / 100) * canvasW)}px;
        text-align:${spec.textAlign || 'center'};
        font-family:${fontStack(spec.font || 'Noto Kufi Arabic', 'Alexandria')};
        color:${palette.textColor};
        isolation:isolate;
      ">
        ${kicker ? `<div style="display:inline-block;margin-bottom:${Math.round(14 * scale)}px;padding:${Math.round(6 * scale)}px ${Math.round(20 * scale)}px;border-radius:999px;background:rgba(18,17,16,0.58);border:1px solid ${palette.borderColor};color:${palette.accent};font-size:${Math.round(28 * scale)}px;font-weight:700;line-height:1.35;">${wrapBidiPlain(kicker)}</div>` : ''}
        <div style="${headlineStyle}">${gapRes.html}</div>
      </div>`;
    return { html, hasGlass: false, padPx: Math.round(42 * scale), headGap: gapRes };
  }

  if (type === 'hairlineFrame') {
    const kicker = spec.kicker || spec.tag || '';
    const headline = spec.headline || spec.title || spec.text || '';
    const subtitle = spec.subtitle || spec.body || '';
    const indexLabel = spec.indexLabel || spec.badge || '';
    const useGlass = Boolean(spec.glass);
    const showTicks = spec.cornerTicks !== false;
    const frameW = Math.round((num(spec.width, 76) / 100) * canvasW);
    const hairlineColor = spec.borderColor || (spec.background && typeof spec.background === 'object' && spec.background.borderColor) || 'rgba(245, 242, 236, 0.34)';
    const tickLen = Math.max(10, Math.round(14 * scale));
    const baseLineW = num(spec.lineWidth != null ? spec.lineWidth : (spec.background && typeof spec.background === 'object' ? spec.background.borderWidth : 1.0), 1.0);
    const tickStroke = Math.max(1, Number((Math.max(1.5, baseLineW * 1.5) * scale).toFixed(1)));
    const borderPx = Math.max(1, Number((baseLineW * scale).toFixed(1)));
    const bgRad = spec.borderRadius != null ? spec.borderRadius : (spec.background && typeof spec.background === 'object' && spec.background.borderRadius != null ? spec.background.borderRadius : 2);
    const bgFill = useGlass
      ? resolveBackgroundColor(spec.surfaceBg || spec.background, 'rgba(16, 15, 14, 0.42)')
      : resolveBackgroundColor(spec.surfaceBg || spec.background, 'rgba(14, 13, 12, 0.48)');
    const tickCss = (vSide, hSide) =>
      `position:absolute;${vSide}:-${borderPx}px;${hSide}:-${borderPx}px;width:${tickLen}px;height:${tickLen}px;` +
      `border-${vSide}:${tickStroke}px solid ${palette.accent};border-${hSide}:${tickStroke}px solid ${palette.accent};pointer-events:none;`;
    const html = `
      <div class="sprite-box ${useGlass ? 'glass-surface' : ''} card-hairline-frame" ${dirAttr} style="
        position:relative;
        width:${frameW}px;
        padding:${Math.round(24 * scale)}px ${Math.round(28 * scale)}px;
        background:${bgFill};
        border:${borderPx}px solid ${hairlineColor};
        border-radius:${Math.round(num(bgRad, 2) * scale)}px;
        box-shadow:0 ${(14 * scale).toFixed(1)}px ${(36 * scale).toFixed(1)}px rgba(0,0,0,0.30);
        color:${palette.white};
        font-family:${titleFont};
        isolation:isolate;
      ">
        ${showTicks ? `
          <span class="callout-corner hairline-tick-tl" style="${tickCss('top', 'left')}"></span>
          <span class="callout-corner hairline-tick-tr" style="${tickCss('top', 'right')}"></span>
          <span class="callout-corner hairline-tick-bl" style="${tickCss('bottom', 'left')}"></span>
          <span class="callout-corner hairline-tick-br" style="${tickCss('bottom', 'right')}"></span>` : ''}
        ${(kicker || indexLabel) ? `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:${Math.round(12 * scale)}px;padding-bottom:${Math.round(12 * scale)}px;margin-bottom:${Math.round(14 * scale)}px;border-bottom:${borderPx}px solid rgba(245,242,236,0.18);">
            ${kicker ? `<div style="display:inline-flex;align-items:center;gap:${Math.round(8 * scale)}px;font-size:${Math.round(21 * scale)}px;font-weight:700;letter-spacing:${isRtl ? '0' : '0.10em'};${isRtl ? '' : 'text-transform:uppercase;'}color:${palette.accent};"><span style="width:${Math.max(5, Math.round(6 * scale))}px;height:${Math.max(5, Math.round(6 * scale))}px;background:${palette.accent};display:inline-block;"></span><span>${wrapBidiPlain(kicker)}</span></div>` : '<span></span>'}
            ${indexLabel ? `<span style="font-size:${Math.round(19 * scale)}px;font-weight:600;color:rgba(245,242,236,0.62);font-variant-numeric:tabular-nums;">${wrapBidiPlain(indexLabel)}</span>` : ''}
          </div>` : ''}
        ${headline ? `<div style="font-size:${Math.round(num(spec.fontSize, 44) * scale)}px;font-weight:${num(spec.fontWeight, 800)};line-height:1.36;color:${palette.white};text-wrap:balance;">${wrapBidiPlain(headline)}</div>` : ''}
        ${subtitle ? `<div style="margin-top:${Math.round(10 * scale)}px;font-family:${bodyFont};font-size:${Math.round(27 * scale)}px;font-weight:500;line-height:1.45;color:rgba(245,242,236,0.80);">${wrapBidiPlain(subtitle)}</div>` : ''}
      </div>`;
    return { html, hasGlass: useGlass, padPx };
  }

  if (type === 'deviceMockup') {
    const device = String(spec.device || spec.variant || 'phone').toLowerCase() === 'laptop' ? 'laptop' : 'phone';
    const isLaptop = device === 'laptop';
    const imgUri = imgPathToDataUri(spec.imagePath || spec.srcPath || spec.path);
    const persp = Math.round(num(spec.perspective, 1100));
    const rotY = num(spec.rotateY, isLaptop ? -10 : -14);
    const rotX = num(spec.rotateX, isLaptop ? 6 : 7);
    const rotZ = num(spec.rotateZ, isLaptop ? 0 : -1.5);
    const kicker = spec.kicker || (isLaptop ? 'لوحة الأداء' : 'تحليل مباشر');
    const title = spec.title || spec.headline || '';
    const rawVal = spec.value != null ? String(spec.value).trim() : '';
    const value = rawVal !== '' ? rawVal : (title ? '' : '+42%');
    const delta = spec.delta || '';
    const label = spec.label || spec.subtitle || '';
    const metrics = Array.isArray(spec.metrics) ? spec.metrics : (Array.isArray(spec.items) ? spec.items : []);
    const showSheen = spec.sheen !== false;

    const screenContentHtml = imgUri
      ? `
        <img src="${imgUri}" style="display:block;width:100%;height:100%;object-fit:cover;"/>
        ${(title || label) ? `
          <div style="position:absolute;left:0;right:0;bottom:0;padding:${Math.round(16 * scale)}px ${Math.round(18 * scale)}px;background:linear-gradient(180deg, rgba(12,12,14,0) 0%, rgba(12,12,14,0.84) 100%);color:${palette.white};">
            ${title ? `<div style="font-size:${Math.round(24 * scale)}px;font-weight:800;line-height:1.3;">${wrapBidiPlain(title)}</div>` : ''}
            ${label ? `<div style="margin-top:${Math.round(3 * scale)}px;font-family:${bodyFont};font-size:${Math.round(18 * scale)}px;color:rgba(245,242,236,0.82);">${wrapBidiPlain(label)}</div>` : ''}
          </div>` : ''}`
      : `
        <div style="width:100%;height:100%;padding:${Math.round((isLaptop ? 22 : 26) * scale)}px ${Math.round(20 * scale)}px;display:flex;flex-direction:column;justify-content:space-between;background:radial-gradient(circle at 20% 0%, rgba(226,168,87,0.16) 0%, rgba(18,19,24,0.96) 58%, #0E0F13 100%);color:${palette.white};font-family:${titleFont};">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span style="font-size:${Math.round(17 * scale)}px;font-weight:700;color:${palette.accent};">${wrapBidiPlain(kicker)}</span>
            <span style="width:${Math.round(8 * scale)}px;height:${Math.round(8 * scale)}px;border-radius:999px;background:${palette.accent};box-shadow:0 0 10px ${palette.accent};"></span>
          </div>
          <div style="margin:${Math.round(10 * scale)}px 0;">
            ${title ? `<div style="font-size:${Math.round((value ? 22 : 30) * scale)}px;font-weight:${value ? 700 : 800};line-height:1.35;color:rgba(245,242,236,0.94);margin-bottom:${Math.round(6 * scale)}px;">${wrapBidiPlain(title)}</div>` : ''}
            ${value ? `
            <div style="display:flex;align-items:baseline;gap:${Math.round(10 * scale)}px;">
              <bdi dir="ltr" class="bdi-ltr" style="font-size:${Math.round((isLaptop ? 54 : 58) * scale)}px;font-weight:900;line-height:1.05;color:${palette.white};">${escapeHtml(value)}</bdi>
              ${delta ? `<span style="font-size:${Math.round(18 * scale)}px;font-weight:700;color:${palette.accent};background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.14);border-radius:999px;padding:${Math.round(3 * scale)}px ${Math.round(10 * scale)}px;">${wrapBidiPlain(delta)}</span>` : ''}
            </div>` : ''}
            ${label ? `<div style="margin-top:${Math.round(6 * scale)}px;font-family:${bodyFont};font-size:${Math.round(19 * scale)}px;line-height:1.4;color:rgba(245,242,236,0.74);">${wrapBidiPlain(label)}</div>` : ''}
          </div>
          <svg viewBox="0 0 220 56" width="100%" height="${Math.round(52 * scale)}" style="display:block;overflow:visible;">
            <defs>
              <linearGradient id="dmFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="${palette.accent}" stop-opacity="0.34"/>
                <stop offset="100%" stop-color="${palette.accent}" stop-opacity="0"/>
              </linearGradient>
            </defs>
            <path d="M2 46 C38 42, 62 28, 96 30 C130 32, 162 14, 218 6 L218 54 L2 54 Z" fill="url(#dmFill)"/>
            <path d="M2 46 C38 42, 62 28, 96 30 C130 32, 162 14, 218 6" fill="none" stroke="${palette.accent}" stroke-width="2.6" stroke-linecap="round"/>
            <circle cx="218" cy="6" r="4" fill="${palette.white}" stroke="${palette.accent}" stroke-width="2"/>
          </svg>
          ${metrics.length ? `
            <div style="display:flex;flex-direction:column;gap:${Math.round(6 * scale)}px;border-top:1px solid rgba(255,255,255,0.12);padding-top:${Math.round(10 * scale)}px;">
              ${metrics.slice(0, 3).map((m) => {
                const mTxt = typeof m === 'string' ? m : (m.label || m.text || '');
                const mVal = typeof m === 'object' && m && m.value != null ? String(m.value) : '';
                return `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;font-family:${bodyFont};font-size:${Math.round(17 * scale)}px;color:rgba(245,242,236,0.86);"><span>${wrapBidiPlain(mTxt)}</span>${mVal ? `<bdi dir="ltr" class="bdi-ltr" style="font-weight:700;color:${palette.accent};">${escapeHtml(mVal)}</bdi>` : ''}</div>`;
              }).join('')}
            </div>` : ''}
        </div>`;

    const sheenOverlay = showSheen
      ? `<div style="position:absolute;inset:0;pointer-events:none;background:linear-gradient(125deg, rgba(255,255,255,0.18) 0%, rgba(255,255,255,0.04) 32%, rgba(255,255,255,0) 56%);border-radius:inherit;"></div>`
      : '';

    if (isLaptop) {
      const lapW = Math.round((num(spec.width, 72) / 100) * canvasW);
      const screenH = Math.round(lapW * 0.62);
      const bezel = Math.round(10 * scale);
      const lidRad = Math.round(18 * scale);
      const html = `
        <div class="sprite-box card-device-mockup card-device-laptop" ${dirAttr} style="
          padding:${Math.round(20 * scale)}px ${Math.round(28 * scale)}px;
          isolation:isolate;
        ">
          <div style="
            transform:perspective(${persp}px) rotateY(${rotY}deg) rotateX(${rotX}deg) rotateZ(${rotZ}deg);
            transform-style:preserve-3d;
            width:${lapW}px;
          ">
            <div style="
              position:relative;
              width:${lapW}px;
              height:${screenH}px;
              padding:${bezel}px;
              border-radius:${lidRad}px ${lidRad}px ${Math.round(6 * scale)}px ${Math.round(6 * scale)}px;
              background:linear-gradient(160deg, #323338 0%, #17181C 52%, #0E0F12 100%);
              border:${(1.4 * scale).toFixed(1)}px solid rgba(255,255,255,0.22);
              box-shadow:0 ${(26 * scale).toFixed(1)}px ${(56 * scale).toFixed(1)}px rgba(0,0,0,0.48), inset 0 1px 0 rgba(255,255,255,0.24);
            ">
              <div style="position:relative;width:100%;height:100%;border-radius:${Math.max(4, lidRad - bezel)}px;overflow:hidden;background:#0F1014;">
                ${screenContentHtml}
                ${sheenOverlay}
              </div>
            </div>
            <div style="
              width:${Math.round(lapW * 1.08)}px;
              margin-left:-${Math.round(lapW * 0.04)}px;
              height:${Math.round(14 * scale)}px;
              border-radius:2px 2px ${Math.round(12 * scale)}px ${Math.round(12 * scale)}px;
              background:linear-gradient(180deg, #4A4C54 0%, #24252A 65%, #16171B 100%);
              border-top:1px solid rgba(255,255,255,0.28);
              box-shadow:0 ${(14 * scale).toFixed(1)}px ${(30 * scale).toFixed(1)}px rgba(0,0,0,0.44);
              display:flex;justify-content:center;align-items:flex-start;
            ">
              <div style="width:${Math.round(lapW * 0.16)}px;height:${Math.round(4 * scale)}px;border-radius:0 0 6px 6px;background:rgba(12,12,14,0.55);"></div>
            </div>
          </div>
        </div>`;
      return { html, hasGlass: Boolean(spec.glass), padPx: Math.round(58 * scale) };
    }

    // Modern 3D tilted phone frame
    const phoneW = Math.round((num(spec.width, 40) / 100) * canvasW);
    const phoneH = Math.round(num(spec.heightPx, phoneW * 1.92));
    const bezel = Math.round(10 * scale);
    const outerRad = Math.round(42 * scale);
    const innerRad = Math.max(12, outerRad - bezel);
    const html = `
      <div class="sprite-box card-device-mockup card-device-phone" ${dirAttr} style="
        padding:${Math.round(24 * scale)}px ${Math.round(32 * scale)}px;
        isolation:isolate;
      ">
        <div style="
          position:relative;
          width:${phoneW}px;
          height:${phoneH}px;
          padding:${bezel}px;
          border-radius:${outerRad}px;
          background:linear-gradient(155deg, #3A3B42 0%, #1B1C20 46%, #101114 100%);
          border:${(1.5 * scale).toFixed(1)}px solid rgba(255,255,255,0.24);
          box-shadow:
            ${rotY < 0 ? '-' : ''}${Math.round(18 * scale)}px ${(28 * scale).toFixed(1)}px ${(56 * scale).toFixed(1)}px rgba(0,0,0,0.52),
            inset 0 1px 0 rgba(255,255,255,0.28);
          transform:perspective(${persp}px) rotateY(${rotY}deg) rotateX(${rotX}deg) rotateZ(${rotZ}deg);
          transform-style:preserve-3d;
        ">
          <div style="position:relative;width:100%;height:100%;border-radius:${innerRad}px;overflow:hidden;background:#0E0F13;">
            ${screenContentHtml}
            <div style="position:absolute;top:${Math.round(10 * scale)}px;left:50%;transform:translateX(-50%);width:${Math.round(phoneW * 0.24)}px;height:${Math.round(7 * scale)}px;border-radius:999px;background:rgba(10,10,12,0.72);border:1px solid rgba(255,255,255,0.10);pointer-events:none;"></div>
            ${sheenOverlay}
          </div>
        </div>
      </div>`;
    return { html, hasGlass: Boolean(spec.glass), padPx: Math.round(62 * scale) };
  }

  if (type === 'glassArch') {
    const archW = Math.round((num(spec.width, 76) / 100) * canvasW);
    const archH = Math.round(num(spec.heightPx, archW * 1.18));
    const title = spec.title || spec.headline || spec.text || '';
    const topRad = Math.round(archW / 2);
    const botRad = Math.round(24 * scale);
    const html = `
      <div class="sprite-box glass-surface card-glass-arch" ${dirAttr} style="
        width:${archW}px;height:${archH}px;
        border-radius:${topRad}px ${topRad}px ${botRad}px ${botRad}px;
        background:linear-gradient(180deg, rgba(255,255,255,0.12) 0%, rgba(18,17,16,0.30) 65%, rgba(18,17,16,0.44) 100%);
        border:${(1.8 * scale).toFixed(1)}px solid ${palette.borderColor};
        box-shadow:0 ${(20 * scale).toFixed(1)}px ${(54 * scale).toFixed(1)}px rgba(0,0,0,0.34), inset 0 1px 0 rgba(255,255,255,0.28);
        display:flex;align-items:flex-start;justify-content:center;
        padding-top:${Math.round(archH * 0.14)}px;
        padding-left:${Math.round(32 * scale)}px;padding-right:${Math.round(32 * scale)}px;
        color:${palette.white};font-family:${titleFont};text-align:center;isolation:isolate;
      ">
        ${title ? `<div style="font-size:${Math.round(num(spec.fontSize, 52) * scale)}px;font-weight:800;line-height:1.32;text-shadow:0 4px 18px rgba(0,0,0,0.38);">${wrapBidiPlain(title)}</div>` : ''}
      </div>`;
    return { html, hasGlass: true, padPx: Math.round(42 * scale) };
  }

  if (type === 'paperQuote') {
    const quote = spec.quote || spec.text || spec.title || '';
    const author = spec.author || spec.attribution || spec.subtitle || '';
    const bg = (typeof spec.paperTone === 'string' && spec.paperTone.trim())
      ? spec.paperTone.trim()
      : (typeof spec.background === 'string' && spec.background.trim()
        ? spec.background.trim()
        : (spec.background && typeof spec.background === 'object' && typeof spec.background.color === 'string' && spec.background.color.trim()
          ? spec.background.color.trim()
          : '#F4EFE6'));
    const fg = spec.color || '#1D1A17';
    const rad = Math.round(num(spec.borderRadius, 20) * scale);
    const html = `
      <div class="sprite-box card-paper-quote" ${dirAttr} style="
        width:${widthPx}px;
        border-radius:${rad}px;
        padding:${Math.round(30 * scale)}px ${Math.round(34 * scale)}px;
        background:linear-gradient(160deg, ${bg} 0%, #EAE2D5 100%);
        border:${(1.5 * scale).toFixed(1)}px solid rgba(29,26,23,0.12);
        box-shadow:0 ${(18 * scale).toFixed(1)}px ${(42 * scale).toFixed(1)}px rgba(0,0,0,0.32), 0 ${(3 * scale).toFixed(1)}px ${(10 * scale).toFixed(1)}px rgba(0,0,0,0.18);
        color:${fg};
        font-family:${titleFont};
        isolation:isolate;
      ">
        <div style="font-size:${Math.round(54 * scale)}px;line-height:0.65;color:${palette.accent};font-weight:900;margin-bottom:${Math.round(12 * scale)}px;">“</div>
        <div style="font-size:${Math.round(num(spec.fontSize, 38) * scale)}px;font-weight:${num(spec.fontWeight, 700)};line-height:1.48;text-wrap:balance;">${wrapBidiPlain(quote)}</div>
        ${author ? `<div style="margin-top:${Math.round(16 * scale)}px;font-family:${bodyFont};font-size:${Math.round(24 * scale)}px;font-weight:600;color:rgba(29,26,23,0.68);">— ${wrapBidiPlain(author)}</div>` : ''}
      </div>`;
    return { html, hasGlass: false, padPx };
  }

  if (type === 'chatMessage') {
    const msgs = Array.isArray(spec.messages) ? spec.messages.slice(0, 4) : [];
    const header = spec.header || spec.title || '';
    const subtitle = spec.subtitle || '';
    const isLight = String(spec.theme || 'dark').toLowerCase() === 'light';
    const cardBg = isLight
      ? 'linear-gradient(160deg, rgba(247,244,238,0.96) 0%, rgba(238,233,224,0.96) 100%)'
      : 'linear-gradient(160deg, rgba(19,21,27,0.92) 0%, rgba(13,14,19,0.95) 100%)';
    const borderCol = isLight ? 'rgba(29,26,23,0.12)' : palette.borderColor;
    const inkPrimary = isLight ? '#1B1917' : palette.white;
    const inkMuted = isLight ? 'rgba(27,25,23,0.62)' : 'rgba(245,242,236,0.62)';
    const themBg = isLight ? '#FFFFFF' : 'rgba(255,255,255,0.09)';
    const themBorder = isLight ? 'rgba(29,26,23,0.08)' : 'rgba(255,255,255,0.12)';
    const rad = Math.round(num(spec.borderRadius, 24) * scale);
    const msgFontSize = Math.round(num(spec.fontSize, 27) * scale);

    const bubblesHtml = msgs.map((m) => {
      const sender = (typeof m === 'object' && m && m.sender === 'me') ? 'me' : 'them';
      const txt = typeof m === 'string' ? m : (m.text || '');
      const tLabel = (typeof m === 'object' && m && m.time) ? String(m.time) : '';
      const status = (typeof m === 'object' && m && m.status) ? String(m.status) : (sender === 'me' ? 'read' : 'none');
      const isMe = sender === 'me';
      const align = isMe ? 'flex-start' : 'flex-end'; // In RTL: flex-start = right side (sender/me), flex-end = left side (them)
      const bubbleBg = isMe ? palette.accent : themBg;
      const bubbleInk = isMe ? '#141311' : inkPrimary;
      const bubbleMetaInk = isMe ? 'rgba(20,19,17,0.68)' : inkMuted;
      const tailRad = isMe
        ? `${Math.round(20 * scale)}px ${Math.round(6 * scale)}px ${Math.round(20 * scale)}px ${Math.round(20 * scale)}px`
        : `${Math.round(6 * scale)}px ${Math.round(20 * scale)}px ${Math.round(20 * scale)}px ${Math.round(20 * scale)}px`;
      const checkSvg = (isMe && status !== 'none')
        ? `<svg viewBox="0 0 18 12" width="${Math.round(16 * scale)}" height="${Math.round(11 * scale)}" style="display:inline-block;vertical-align:middle;"><path d="M1.5 6.5 L5.2 10 L11.5 2.2" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>${status === 'read' ? '<path d="M6.2 6.5 L9.8 10 L16.2 2.2" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>' : ''}</svg>`
        : '';
      return `
        <div style="display:flex;justify-content:${align};width:100%;">
          <div style="
            max-width:86%;
            padding:${Math.round(14 * scale)}px ${Math.round(18 * scale)}px;
            border-radius:${tailRad};
            background:${bubbleBg};
            ${isMe ? '' : `border:${(1.1 * scale).toFixed(1)}px solid ${themBorder};`}
            color:${bubbleInk};
            font-family:${bodyFont};
            font-size:${msgFontSize}px;
            font-weight:${isMe ? 700 : 500};
            line-height:1.42;
            box-shadow:0 ${(6 * scale).toFixed(1)}px ${(18 * scale).toFixed(1)}px rgba(0,0,0,0.18);
          ">
            <div>${wrapBidiPlain(txt)}</div>
            ${(tLabel || checkSvg) ? `
              <div style="margin-top:${Math.round(5 * scale)}px;display:flex;align-items:center;justify-content:flex-end;gap:${Math.round(6 * scale)}px;font-size:${Math.round(16 * scale)}px;color:${bubbleMetaInk};font-variant-numeric:tabular-nums;">
                ${tLabel ? `<bdi dir="ltr" class="bdi-ltr">${escapeHtml(tLabel)}</bdi>` : ''}
                ${checkSvg}
              </div>` : ''}
          </div>
        </div>`;
    }).join('');

    const html = `
      <div class="sprite-box ${isLight ? '' : 'glass-surface'} card-chat-message" ${dirAttr} style="
        width:${widthPx}px;
        border-radius:${rad}px;
        padding:${Math.round(22 * scale)}px ${Math.round(24 * scale)}px;
        background:${cardBg};
        border:${(1.4 * scale).toFixed(1)}px solid ${borderCol};
        box-shadow:0 ${(20 * scale).toFixed(1)}px ${(48 * scale).toFixed(1)}px rgba(0,0,0,0.40), inset 0 1px 0 rgba(255,255,255,${isLight ? '0.6' : '0.16'});
        isolation:isolate;
      ">
        ${header ? `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:${Math.round(10 * scale)}px;padding-bottom:${Math.round(14 * scale)}px;margin-bottom:${Math.round(16 * scale)}px;border-bottom:1px solid ${isLight ? 'rgba(27,25,23,0.10)' : 'rgba(255,255,255,0.12)'};">
            <div style="display:flex;align-items:center;gap:${Math.round(10 * scale)}px;">
              <span style="width:${Math.round(10 * scale)}px;height:${Math.round(10 * scale)}px;border-radius:999px;background:#22C55E;box-shadow:0 0 8px rgba(34,197,94,0.55);display:inline-block;"></span>
              <span style="font-family:${titleFont};font-size:${Math.round(24 * scale)}px;font-weight:800;color:${inkPrimary};">${wrapBidiPlain(header)}</span>
            </div>
            ${subtitle ? `<span style="font-family:${bodyFont};font-size:${Math.round(18 * scale)}px;font-weight:600;color:${inkMuted};">${wrapBidiPlain(subtitle)}</span>` : ''}
          </div>` : ''}
        <div style="display:flex;flex-direction:column;gap:${Math.round(12 * scale)}px;">
          ${bubblesHtml}
        </div>
      </div>`;
    return { html, hasGlass: !isLight, padPx };
  }

  if (type === 'dataChart') {
    const bars = Array.isArray(spec.bars) ? spec.bars.slice(0, 5) : [];
    const kicker = spec.kicker || '';
    const title = spec.title || spec.headline || '';
    const footnote = spec.footnote || spec.subtitle || '';
    const rad = Math.round(num(spec.borderRadius, 22) * scale);
    const peakVal = Math.max(...bars.map((b) => Math.abs(num(b.value, 0))), 1);
    const allPct = bars.length > 0 && bars.every((b) => String(b.unit || '').trim() === '%') && peakVal <= 100;
    const maxVal = Math.max(0.001, num(spec.maxValue, allPct ? 100 : peakVal));
    const trackH = Math.round(14 * scale);

    const rowsHtml = bars.map((b) => {
      const lbl = b.label || '';
      const val = num(b.value, 0);
      const disp = b.displayValue || `${val}${b.unit || ''}`;
      const isHi = Boolean(b.highlight);
      const pct = Math.max(6, Math.min(100, Math.round((Math.abs(val) / maxVal) * 100)));
      const fillBg = isHi
        ? `linear-gradient(270deg, ${palette.accent} 0%, ${palette.accent}CC 100%)`
        : 'rgba(245,242,236,0.34)';
      return `
        <div style="display:flex;flex-direction:column;gap:${Math.round(7 * scale)}px;">
          <div style="display:flex;align-items:baseline;justify-content:space-between;gap:${Math.round(12 * scale)}px;">
            <span style="font-family:${bodyFont};font-size:${Math.round(23 * scale)}px;font-weight:${isHi ? 800 : 600};color:${isHi ? palette.white : 'rgba(245,242,236,0.82)'};">${wrapBidiPlain(lbl)}</span>
            <bdi dir="ltr" class="bdi-ltr" style="font-family:${titleFont};font-size:${Math.round(24 * scale)}px;font-weight:800;font-variant-numeric:tabular-nums;color:${isHi ? palette.accent : 'rgba(245,242,236,0.78)'};">${escapeHtml(disp)}</bdi>
          </div>
          <div style="width:100%;height:${trackH}px;border-radius:999px;background:rgba(255,255,255,0.09);overflow:hidden;display:flex;justify-content:flex-start;">
            <div style="width:${pct}%;height:100%;border-radius:999px;background:${fillBg};${isHi ? `box-shadow:0 0 ${Math.round(12 * scale)}px ${palette.accent}55;` : ''}"></div>
          </div>
        </div>`;
    }).join('');

    const html = `
      <div class="sprite-box glass-surface card-data-chart" ${dirAttr} style="
        width:${widthPx}px;
        border-radius:${rad}px;
        padding:${Math.round(24 * scale)}px ${Math.round(28 * scale)}px;
        background:linear-gradient(160deg, rgba(19,20,26,0.92) 0%, rgba(12,13,18,0.95) 100%);
        border:${(1.4 * scale).toFixed(1)}px solid ${palette.borderColor};
        box-shadow:0 ${(20 * scale).toFixed(1)}px ${(48 * scale).toFixed(1)}px rgba(0,0,0,0.40), inset 0 1px 0 rgba(255,255,255,0.16);
        color:${palette.white};
        font-family:${titleFont};
        isolation:isolate;
      ">
        ${kicker ? `<div style="font-size:${Math.round(19 * scale)}px;font-weight:700;color:${palette.accent};margin-bottom:${Math.round(6 * scale)}px;">${wrapBidiPlain(kicker)}</div>` : ''}
        ${title ? `<div style="font-size:${Math.round(num(spec.fontSize, 32) * scale)}px;font-weight:800;line-height:1.32;color:${palette.white};margin-bottom:${Math.round(18 * scale)}px;">${wrapBidiPlain(title)}</div>` : ''}
        <div style="display:flex;flex-direction:column;gap:${Math.round(14 * scale)}px;">
          ${rowsHtml}
        </div>
        ${footnote ? `<div style="margin-top:${Math.round(16 * scale)}px;padding-top:${Math.round(10 * scale)}px;border-top:1px solid rgba(255,255,255,0.10);font-family:${bodyFont};font-size:${Math.round(18 * scale)}px;color:rgba(245,242,236,0.62);">${wrapBidiPlain(footnote)}</div>` : ''}
      </div>`;
    return { html, hasGlass: true, padPx };
  }

  if (type === 'image' || type === 'icon') {
    const uri = imgPathToDataUri(spec.srcPath || spec.path);
    const sidePx = Math.round((num(spec.width, 28) / 100) * canvasW);
    const rad = Math.round(num(spec.borderRadius, type === 'image' ? 18 : 0) * scale);
    const useGlass = Boolean(spec.glass);
    const html = `
      <div class="sprite-box ${useGlass ? 'glass-surface' : ''}" style="
        width:${sidePx}px;
        border-radius:${rad}px;
        overflow:hidden;
        ${useGlass ? `padding:${Math.round(10 * scale)}px;background:${palette.surfaceBg};border:${(1.2 * scale).toFixed(1)}px solid ${palette.borderColor};` : ''}
        ${spec.shadow !== false && type === 'image' ? `box-shadow:0 ${(14 * scale).toFixed(1)}px ${(36 * scale).toFixed(1)}px rgba(0,0,0,0.36);` : ''}
      ">${uri ? `<img src="${uri}" style="display:block;width:100%;height:auto;border-radius:${Math.max(0, rad - 4)}px;"/>` : ''}</div>`;
    return { html, hasGlass: useGlass, padPx };
  }

  // Default: legacy/rich 'text' layer (including optional karaoke states handled in caller)
  const text = spec.text || '';
  const fontSize = Math.round(num(spec.fontSize, 64) * scale);
  const weight = num(spec.fontWeight, 700);
  const lineHeight = num(spec.lineHeight, 1.42);
  const maxWidthPx = Math.round((num(spec.width, 74) / 100) * canvasW);
  const useGlass = Boolean(spec.glass);
  const hasBg = Boolean(spec.background || useGlass);
  const padY = Math.round(num(spec.paddingY, hasBg ? 14 : 6) * scale);
  const padX = Math.round(num(spec.paddingX, hasBg ? 24 : 10) * scale);
  const rad = Math.round(num(spec.borderRadius, hasBg ? 18 : 0) * scale);
  const textFx = buildTextStrokeShadowCss(spec, scale);
  const styleArr = [
    `max-width:${maxWidthPx}px`,
    `font-family:${fontStack(spec.font || 'Alexandria')}`,
    `font-size:${fontSize}px`,
    `font-weight:${weight}`,
    `line-height:${lineHeight}`,
    `color:${palette.textColor}`,
    `text-align:${spec.textAlign || 'center'}`,
    `padding:${padY}px ${padX}px`,
    'text-wrap:balance',
    'isolation:isolate',
    textFx,
  ];
  if (hasBg) {
    styleArr.push(`background:${spec.background || palette.surfaceBg}`);
    styleArr.push(`border-radius:${rad}px`);
    if (useGlass) {
      styleArr.push(`border:${(1.2 * scale).toFixed(1)}px solid ${palette.borderColor}`);
      styleArr.push(`box-shadow:0 ${(12 * scale).toFixed(1)}px ${(32 * scale).toFixed(1)}px rgba(0,0,0,0.34)`);
    }
  }
  return {
    html: `<div class="sprite-box ${useGlass ? 'glass-surface' : ''}" ${dirAttr} style="${styleArr.join(';')}">${wrapBidiPlain(text)}</div>`,
    hasGlass: useGlass,
    padPx,
  };
}

// ---------------------------------------------------------------------------
// Main Batch Baker
// ---------------------------------------------------------------------------
async function main() {
  const manifestPath = process.argv[2];
  const outputDir = process.argv[3];
  if (!manifestPath || !outputDir) {
    console.error('Usage: node sprite_baker.cjs <manifest.json> <output_dir>');
    process.exit(2);
  }

  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
  fs.mkdirSync(outputDir, { recursive: true });

  const canvasW = num(manifest.width, 1080);
  const canvasH = num(manifest.height, 1920);
  const dpr = num(manifest.deviceScaleFactor, 1);
  const scale = Math.min(canvasW, canvasH) / 1080;
  const lightTheme = manifest.lightTheme || null;
  const sprites = Array.isArray(manifest.sprites) ? manifest.sprites : [];

  if (sprites.length === 0) {
    const emptyOut = { engine: 'none', sprites: {}, elapsedMs: 0 };
    fs.writeFileSync(path.join(outputDir, 'baked.json'), JSON.stringify(emptyOut, null, 2));
    return;
  }

  const t0 = Date.now();
  const fontCss = buildAutoFontCss(manifest);

  // Viewport spacious enough to bake any full-width sprite plus generous shadow padding
  const vpW = Math.max(canvasW + 160, 1280);
  const vpH = Math.max(canvasH + 160, 1920);

  const { engine, browser } = await launchBrowser();
  const baked = {};

  try {
    const handle = await createIsolatedPage(engine, browser, vpW, vpH, dpr);
    const { page, screenshotClip, close } = handle;
    try {
      const baseHtml = `<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
${fontCss}
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  width: ${vpW}px;
  height: ${vpH}px;
  background: transparent;
  overflow: hidden;
  -webkit-font-smoothing: antialiased;
  text-rendering: geometricPrecision;
}
#stage {
  position: relative;
  width: ${vpW}px;
  height: ${vpH}px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: transparent;
}
#slot {
  display: inline-block;
  position: relative;
  isolation: isolate;
}
.bdi-ltr {
  unicode-bidi: isolate;
  font-variant-numeric: tabular-nums;
  direction: ltr;
  display: inline-block;
}
/* Pixel-exact 1-channel glass mask pass */
body.mask-pass,
body.mask-pass #stage {
  background: #000000 !important;
}
body.mask-pass #slot * {
  color: transparent !important;
  text-shadow: none !important;
  -webkit-text-stroke: 0 transparent !important;
  box-shadow: none !important;
  border-color: transparent !important;
}
body.mask-pass #slot svg,
body.mask-pass #slot img,
body.mask-pass #slot .callout-corner {
  visibility: hidden !important;
}
body.mask-pass #slot .glass-surface {
  background: #ffffff !important;
  opacity: 1 !important;
  border-color: transparent !important;
  box-shadow: none !important;
}
body.mask-pass #slot .glass-surface * {
  visibility: hidden !important;
}
</style>
</head>
<body>
  <div id="stage"><div id="slot"></div></div>
</body>
</html>`;

      await page.setContent(baseHtml, { waitUntil: 'load' });
      await page.evaluate(() => document.fonts.ready);

      async function captureCurrentSlot(outPngPath, padPx, wantMask, outMaskPath, lockedClip) {
        let clip = lockedClip;
        let anchorX, anchorY;
        if (!clip) {
          const rect = await page.evaluate(() => {
            const slot = document.getElementById('slot');
            const r = slot.getBoundingClientRect();
            return { x: r.x, y: r.y, width: r.width, height: r.height };
          });

          const pad = Math.max(8, Math.round(padPx));
          const clipX = Math.max(0, Math.floor(rect.x - pad));
          const clipY = Math.max(0, Math.floor(rect.y - pad));
          const clipRight = Math.min(vpW, Math.ceil(rect.x + rect.width + pad));
          const clipBottom = Math.min(vpH, Math.ceil(rect.y + rect.height + pad));
          const clipW = Math.max(2, clipRight - clipX);
          const clipH = Math.max(2, clipBottom - clipY);
          clip = { x: clipX, y: clipY, width: clipW, height: clipH };
          anchorX = (rect.x + rect.width / 2 - clipX) * dpr;
          anchorY = (rect.y + rect.height / 2 - clipY) * dpr;
        } else {
          anchorX = (clip.width / 2) * dpr;
          anchorY = (clip.height / 2) * dpr;
        }

        await screenshotClip(clip, true, outPngPath);

        let maskResult = null;
        if (wantMask && outMaskPath) {
          await page.evaluate(() => document.body.classList.add('mask-pass'));
          await screenshotClip(clip, false, outMaskPath);
          await page.evaluate(() => document.body.classList.remove('mask-pass'));
          maskResult = outMaskPath;
        }

        return {
          path: outPngPath,
          maskPath: maskResult,
          clip,
          width: Math.round(clip.width * dpr),
          height: Math.round(clip.height * dpr),
          anchorX,
          anchorY,
        };
      }

      for (const spec of sprites) {
        const id = String(spec.id || '').replace(/[^a-zA-Z0-9_-]/g, '_');
        if (!id) continue;

        const isStatefulCaption =
          spec.type === 'caption_phrase' ||
          (spec.type === 'text' && Array.isArray(spec.karaoke) && spec.karaoke.length > 0);

        if (isStatefulCaption) {
          const words =
            spec.type === 'caption_phrase'
              ? (Array.isArray(spec.words) ? spec.words : [])
              : spec.karaoke;
          const captionSpec =
            spec.type === 'caption_phrase'
              ? spec
              : {
                  ...spec,
                  type: 'caption_phrase',
                  theme: spec.theme || 'clean_word_highlight',
                  words: words.map((w) => ({ text: w.text, start: w.start, end: w.end })),
                  emphasisColor: spec.highlightColor || spec.emphasisColor || '#B8EBFF',
                };

          const stateIndices = words.length > 0 ? [-1, ...words.map((_, i) => i)] : [-1];
          const states = [];
          let sharedMask = null;
          let sharedMeta = null;

          // First render inactive state to lock bounding box across all word highlights
          for (let si = 0; si < stateIndices.length; si++) {
            const activeWord = stateIndices[si];
            const built = renderCaptionPhraseHtml(captionSpec, activeWord, scale, canvasW, lightTheme);
            await page.evaluate((markup) => {
              document.getElementById('slot').innerHTML = markup;
            }, built.html);
            await page.evaluate(() => document.fonts.ready);

            const pngPath = path.join(outputDir, `${id}_s${si}.png`);
            const maskPath = si === 0 && built.hasGlass ? path.join(outputDir, `${id}_mask.png`) : null;
            const cap = await captureCurrentSlot(
              pngPath,
              built.padPx,
              si === 0 && built.hasGlass,
              maskPath,
              sharedMeta ? sharedMeta.clip : null
            );
            states.push(cap.path);
            if (si === 0) {
              sharedMask = cap.maskPath;
              sharedMeta = cap;
            }
          }

          baked[spec.id] = {
            id: spec.id,
            type: spec.type,
            path: states[0],
            states,
            maskPath: sharedMask,
            width: sharedMeta.width,
            height: sharedMeta.height,
            anchorX: sharedMeta.anchorX,
            anchorY: sharedMeta.anchorY,
          };
        } else {
          const built = renderCardHtml(spec, scale, canvasW, lightTheme);
          await page.evaluate((markup) => {
            document.getElementById('slot').innerHTML = markup;
          }, built.html);
          await page.evaluate(() => document.fonts.ready);

          const pngPath = path.join(outputDir, `${id}.png`);
          const maskPath = built.hasGlass ? path.join(outputDir, `${id}_mask.png`) : null;
          const cap = await captureCurrentSlot(pngPath, built.padPx, built.hasGlass, maskPath);

          baked[spec.id] = {
            id: spec.id,
            type: spec.type,
            path: cap.path,
            states: null,
            maskPath: cap.maskPath,
            width: cap.width,
            height: cap.height,
            anchorX: cap.anchorX,
            anchorY: cap.anchorY,
            ...(built.headGap ? { headGap: built.headGap } : {}),
          };
        }
      }
    } finally {
      await close();
    }
  } finally {
    await browser.close();
  }

  const out = {
    engine,
    width: canvasW,
    height: canvasH,
    deviceScaleFactor: dpr,
    elapsedMs: Date.now() - t0,
    spriteCount: Object.keys(baked).length,
    sprites: baked,
  };
  fs.writeFileSync(path.join(outputDir, 'baked.json'), JSON.stringify(out, null, 2));
}

if (require.main === module) {
  main().catch((err) => {
    console.error(err && err.stack ? err.stack : String(err));
    process.exit(1);
  });
} else {
  module.exports = {
    applyArabicHeadGap,
    segmentArabicClusters,
    findValidKashidaSites,
    renderCardHtml,
    renderCaptionPhraseHtml,
    wrapBidiPlain,
    hasArabic,
    ARABIC_NON_LEFT_JOINING,
    ARABIC_DUAL_JOINING,
  };
}
