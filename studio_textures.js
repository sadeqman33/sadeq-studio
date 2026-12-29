/**
 * Sadeq Studio v0.26.0 — Permanent Tactile Background Surface & Studio Texture Engine.
 *
 * Enforces Sadeq's mandatory craft rule: NEVER place a speaker cutout or hero graphic on
 * a flat solid-color RGB `fillRect`! Every colored ground (light parchment, warm amber,
 * deep espresso, midnight sapphire, crimson studio) receives 4 layered physical textures:
 *   1. Cold-pressed cotton rag / architectural lime-plaster micro-relief grain (tile-free, pre-baked)
 *   2. Soft drifting diagonal studio window / architectural light gobo
 *   3. Restrained editorial micro-grid / subtle figure-ground separation rim halo
 *   4. Fine 35mm optical cinema film grain that unifies speaker cutouts, 3D renders, and type
 */
(function (global) {
  'use strict';

  function parseHex(hex) {
    const h = String(hex || '#141414').replace('#', '').trim();
    const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
    const n = parseInt(full, 16);
    return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
  }

  function luminance(hex) {
    const { r, g, b } = parseHex(hex);
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0;
  }

  // Deterministic PRNG (Mulberry32) so multi-subframe shutter rendering is 100% deterministic!
  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  const cache = new Map();

  // Pre-bake high-craft 540x960 organic plaster/linen micro-relief canvas (upscaled smoothly)
  function getReliefCanvas(kind, seed = 4219) {
    const key = `${kind}_${seed}`;
    if (cache.has(key)) return cache.get(key);
    const cw = 540, ch = 960;
    const el = document.createElement('canvas');
    el.width = cw; el.height = ch;
    const c = el.getContext('2d');
    const img = c.createImageData(cw, ch);
    const d = img.data;
    const rnd = mulberry32(seed);

    // Layer 1: Smooth multi-scale organic mineral/plaster noise + subtle linen weave
    const coarseW = 36, coarseH = 64;
    const coarse = new Float32Array(coarseW * coarseH);
    for (let i = 0; i < coarse.length; i++) coarse[i] = rnd();

    for (let y = 0; y < ch; y++) {
      const fy = (y / ch) * (coarseH - 1);
      const y0 = Math.floor(fy), y1 = Math.min(coarseH - 1, y0 + 1), ty = fy - y0;
      for (let x = 0; x < cw; x++) {
        const fx = (x / cw) * (coarseW - 1);
        const x0 = Math.floor(fx), x1 = Math.min(coarseW - 1, x0 + 1), tx = fx - x0;
        const c00 = coarse[y0 * coarseW + x0], c10 = coarse[y0 * coarseW + x1];
        const c01 = coarse[y1 * coarseW + x0], c11 = coarse[y1 * coarseW + x1];
        const lowFreq = (c00 * (1 - tx) + c10 * tx) * (1 - ty) + (c01 * (1 - tx) + c11 * tx) * ty;

        // Fine paper tooth / plaster pores
        const fine = rnd();
        // Subtle woven linen thread texture (horizontal + vertical micro-fibers)
        const weave = kind === 'linen'
          ? 0.5 + 0.25 * Math.sin(x * 1.15) + 0.25 * Math.sin(y * 1.15)
          : 0.5 + 0.12 * Math.sin((x + y * 0.4) * 0.35);

        const val = 0.42 * lowFreq + 0.40 * fine + 0.18 * weave;
        const v8 = Math.max(0, Math.min(255, Math.round(val * 255)));
        const idx = (y * cw + x) * 4;
        d[idx] = v8; d[idx + 1] = v8; d[idx + 2] = v8; d[idx + 3] = 255;
      }
    }
    c.putImageData(img, 0, 0);

    // Layer 2: Delicate organic paper fibers / plaster hairline strokes
    c.strokeStyle = 'rgba(255,255,255,0.16)';
    c.lineWidth = 0.7;
    for (let i = 0; i < 420; i++) {
      const x = rnd() * cw, y = rnd() * ch;
      const len = 8 + rnd() * 26, ang = rnd() * Math.PI * 2;
      c.beginPath();
      c.moveTo(x, y);
      c.quadraticCurveTo(x + Math.cos(ang + 0.3) * len * 0.5, y + Math.sin(ang + 0.3) * len * 0.5, x + Math.cos(ang) * len, y + Math.sin(ang) * len);
      c.stroke();
    }
    c.strokeStyle = 'rgba(0,0,0,0.12)';
    for (let i = 0; i < 320; i++) {
      const x = rnd() * cw, y = rnd() * ch;
      const len = 6 + rnd() * 20, ang = rnd() * Math.PI * 2;
      c.beginPath();
      c.moveTo(x, y);
      c.lineTo(x + Math.cos(ang) * len, y + Math.sin(ang) * len);
      c.stroke();
    }

    cache.set(key, el);
    return el;
  }

  // Pre-baked fine 35mm optical film grain tile (shifted deterministically per frame)
  function getFilmGrainCanvas() {
    if (cache.has('grain')) return cache.get('grain');
    const s = 360;
    const el = document.createElement('canvas');
    el.width = s; el.height = s;
    const c = el.getContext('2d');
    const img = c.createImageData(s, s);
    const d = img.data;
    const rnd = mulberry32(99017);
    for (let i = 0; i < d.length; i += 4) {
      const v = Math.round(128 + (rnd() - 0.5) * 90);
      d[i] = v; d[i + 1] = v; d[i + 2] = v; d[i + 3] = 255;
    }
    c.putImageData(img, 0, 0);
    cache.set('grain', el);
    return el;
  }

  /**
   * Paint a rich, tactile studio surface onto `ctx` (NEVER a flat solid color swatch!).
   * @param {CanvasRenderingContext2D} ctx
   * @param {number} W
   * @param {number} H
   * @param {string} baseHex - Primary studio ground color (e.g. '#F4ECE1', '#15100D', '#09111B', '#E3AE57')
   * @param {number} t - Time in seconds (drives subtle drifting light gobo + organic parallax)
   * @param {object} opts - { kind: 'plaster'|'linen', accentHex, speakerHaloY, goboAngle, gridAlpha, grainAlpha }
   */
  function drawTexturedGround(ctx, W, H, baseHex, t = 0, opts = {}) {
    const {
      kind = 'plaster',
      accentHex = null,
      speakerHaloY = 0.64,
      gridAlpha = 0.045,
      grainAlpha = 0.042,
      reliefAlpha = null,
      parallaxX = 0,
      parallaxY = 0,
    } = opts;

    const lum = luminance(baseHex);
    const isDark = lum < 0.36;
    const rgb = parseHex(baseHex);
    const acc = accentHex ? parseHex(accentHex) : (isDark ? { r: 224, g: 176, b: 96 } : { r: 160, g: 120, b: 68 });

    // 1. Subtle tonal base gradient (warmer/brighter center -> richer architectural edges)
    const gBase = ctx.createRadialGradient(
      W * 0.50 + Math.sin(t * 0.55) * 28,
      H * speakerHaloY + Math.cos(t * 0.45) * 18,
      W * 0.08,
      W * 0.50,
      H * 0.50,
      H * 0.72
    );
    if (isDark) {
      gBase.addColorStop(0.0, `rgb(${Math.min(255, rgb.r + 22)},${Math.min(255, rgb.g + 18)},${Math.min(255, rgb.b + 16)})`);
      gBase.addColorStop(0.55, baseHex);
      gBase.addColorStop(1.0, `rgb(${Math.max(0, rgb.r - 8)},${Math.max(0, rgb.g - 8)},${Math.max(0, rgb.b - 8)})`);
    } else {
      gBase.addColorStop(0.0, `rgb(${Math.min(255, rgb.r + 12)},${Math.min(255, rgb.g + 10)},${Math.min(255, rgb.b + 8)})`);
      gBase.addColorStop(0.62, baseHex);
      gBase.addColorStop(1.0, `rgb(${Math.max(0, rgb.r - 24)},${Math.max(0, rgb.g - 22)},${Math.max(0, rgb.b - 20)})`);
    }
    ctx.fillStyle = gBase;
    ctx.fillRect(0, 0, W, H);

    // 2. Pre-baked organic plaster/linen micro-relief surface (drifts subtly with parallax)
    const relief = getReliefCanvas(kind);
    const rAlpha = reliefAlpha !== null ? reliefAlpha : (isDark ? 0.14 : 0.18);
    ctx.save();
    ctx.globalCompositeOperation = isDark ? 'soft-light' : 'multiply';
    ctx.globalAlpha = rAlpha;
    const dx = ((parallaxX - t * 6) % 48);
    const dy = ((parallaxY - t * 3) % 48);
    ctx.drawImage(relief, dx - 32, dy - 32, W + 64, H + 64);
    ctx.restore();

    // Extra subtle mineral tooth pass on dark surfaces so slate/espresso velvet grain is unmistakably tactile!
    if (isDark) {
      ctx.save();
      ctx.globalCompositeOperation = 'screen';
      ctx.globalAlpha = 0.055;
      ctx.drawImage(relief, -dx * 0.5 - 24, -dy * 0.5 - 24, W + 48, H + 48);
      ctx.restore();
    }

    // 3. Soft diagonal studio window / architectural light gobo sweep
    ctx.save();
    const goboShift = Math.sin(t * 0.42) * 42;
    ctx.translate(W * 0.5 + goboShift, H * 0.42);
    ctx.rotate(-0.52);
    const gobo = ctx.createLinearGradient(-W * 0.65, 0, W * 0.65, 0);
    if (isDark) {
      gobo.addColorStop(0.00, 'rgba(0,0,0,0)');
      gobo.addColorStop(0.32, `rgba(${acc.r},${acc.g},${acc.b},0.085)`);
      gobo.addColorStop(0.46, 'rgba(0,0,0,0.02)');
      gobo.addColorStop(0.64, `rgba(${acc.r},${acc.g},${acc.b},0.060)`);
      gobo.addColorStop(1.00, 'rgba(0,0,0,0)');
    } else {
      gobo.addColorStop(0.00, 'rgba(255,252,245,0)');
      gobo.addColorStop(0.28, 'rgba(255,253,248,0.22)');
      gobo.addColorStop(0.45, 'rgba(85,62,38,0.065)');
      gobo.addColorStop(0.62, 'rgba(255,253,248,0.16)');
      gobo.addColorStop(0.78, 'rgba(85,62,38,0.055)');
      gobo.addColorStop(1.00, 'rgba(255,252,245,0)');
    }
    ctx.fillStyle = gobo;
    ctx.fillRect(-W, -H, W * 2, H * 2);
    ctx.restore();

    // 4. Subtle editorial architectural dot/hairline micro-grid (3–4.5% craft surface depth)
    if (gridAlpha > 0.003) {
      ctx.save();
      ctx.strokeStyle = isDark
        ? `rgba(${acc.r},${acc.g},${acc.b},${gridAlpha.toFixed(3)})`
        : `rgba(45,32,20,${(gridAlpha * 0.85).toFixed(3)})`;
      ctx.lineWidth = 1;
      const step = 90;
      const ox = (parallaxX * 0.3) % step;
      for (let x = ox; x < W; x += step) {
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
      }
      for (let y = 0; y < H; y += step) {
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
      }
      ctx.restore();
    }

    // 5. Figure-ground studio backlight halo behind the speaker's shoulders
    const halo = ctx.createRadialGradient(W * 0.5, H * speakerHaloY, 40, W * 0.5, H * speakerHaloY, W * 0.62);
    if (isDark) {
      halo.addColorStop(0, `rgba(${acc.r},${acc.g},${acc.b},0.22)`);
      halo.addColorStop(0.55, `rgba(${acc.r},${acc.g},${acc.b},0.06)`);
      halo.addColorStop(1, 'rgba(0,0,0,0)');
    } else {
      halo.addColorStop(0, 'rgba(255,254,250,0.34)');
      halo.addColorStop(1, 'rgba(255,254,250,0)');
    }
    ctx.fillStyle = halo;
    ctx.fillRect(0, 0, W, H);

    // 6. Subtle 35mm optical cinema film grain
    if (grainAlpha > 0.002) {
      const grain = getFilmGrainCanvas();
      const fIdx = Math.floor(t * 24);
      const gx = (fIdx * 73) % 180;
      const gy = (fIdx * 131) % 180;
      ctx.save();
      ctx.globalCompositeOperation = 'overlay';
      ctx.globalAlpha = grainAlpha;
      for (let y = -gy; y < H; y += 360) {
        for (let x = -gx; x < W; x += 360) {
          ctx.drawImage(grain, x, y);
        }
      }
      ctx.restore();
    }
  }

  /**
   * Paint a tactile Forest-Sage / Editorial Micro-Dot Matrix surface (NEVER flat RGB).
   * Layers woven linen relief, drifting studio gobo light, 35mm grain, and a crisp
   * deterministic `dotStep`-spaced micro-dot matrix (`#46583F` default).
   */
  function drawEditorialDotSurface(ctx, W, H, baseHex = '#46583F', t = 0, opts = {}) {
    const {
      dotStep = 28,
      dotRadius = 1.35,
      dotAlpha = 0.17,
      dotColor = null,
      parallaxX = 0,
      parallaxY = 0,
    } = opts;

    drawTexturedGround(ctx, W, H, baseHex, t, {
      kind: 'linen',
      gridAlpha: 0,
      ...opts,
    });

    const isDark = luminance(baseHex) < 0.42;
    const fill = dotColor || (isDark
      ? `rgba(249, 242, 203, ${dotAlpha.toFixed(3)})`
      : `rgba(52, 68, 46, ${dotAlpha.toFixed(3)})`);

    const step = Math.max(12, dotStep);
    const ox = ((parallaxX * 0.35 - t * 2.5) % step + step) % step;
    const oy = ((parallaxY * 0.35 - t * 1.2) % step + step) % step;

    ctx.save();
    ctx.fillStyle = fill;
    ctx.beginPath();
    for (let y = oy; y < H + step; y += step) {
      for (let x = ox; x < W + step; x += step) {
        ctx.moveTo(x + dotRadius, y);
        ctx.arc(x, y, dotRadius, 0, Math.PI * 2);
      }
    }
    ctx.fill();
    ctx.restore();
  }

  /**
   * Paint a tactile Warm Butter-Cream Engineering Graph-Paper surface (`#F9F2CB` default).
   * Layers warm vellum cotton-rag relief, soft studio window light, 35mm optical grain,
   * and a dual-scale architectural drafting grid (`minorStep = 36px`, `majorEvery = 4` -> `144px`).
   */
  function drawGraphPaperSurface(ctx, W, H, baseHex = '#F9F2CB', t = 0, opts = {}) {
    const {
      minorStep = 36,
      majorEvery = 4,
      lineColor = 'rgba(70, 88, 63, 0.11)',
      majorColor = 'rgba(70, 88, 63, 0.21)',
      parallaxX = 0,
      parallaxY = 0,
    } = opts;

    drawTexturedGround(ctx, W, H, baseHex, t, {
      kind: 'plaster',
      gridAlpha: 0,
      ...opts,
    });

    const step = Math.max(14, minorStep);
    const maj = Math.max(2, Math.round(majorEvery));
    const majorStep = step * maj;
    const ox = ((parallaxX * 0.25) % majorStep + majorStep) % majorStep;
    const oy = ((parallaxY * 0.25) % majorStep + majorStep) % majorStep;

    ctx.save();
    // Minor engineering grid hairlines
    ctx.strokeStyle = lineColor;
    ctx.lineWidth = 0.85;
    ctx.beginPath();
    for (let x = (ox % step) - step; x < W + step; x += step) {
      const px = Math.round(x) + 0.5;
      ctx.moveTo(px, 0);
      ctx.lineTo(px, H);
    }
    for (let y = (oy % step) - step; y < H + step; y += step) {
      const py = Math.round(y) + 0.5;
      ctx.moveTo(0, py);
      ctx.lineTo(W, py);
    }
    ctx.stroke();

    // Major architectural subdivision hairlines
    ctx.strokeStyle = majorColor;
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    for (let x = ox - majorStep; x < W + majorStep; x += majorStep) {
      const px = Math.round(x) + 0.5;
      ctx.moveTo(px, 0);
      ctx.lineTo(px, H);
    }
    for (let y = oy - majorStep; y < H + majorStep; y += majorStep) {
      const py = Math.round(y) + 0.5;
      ctx.moveTo(0, py);
      ctx.lineTo(W, py);
    }
    ctx.stroke();
    ctx.restore();
  }

  global.StudioTextures = {
    drawTexturedGround,
    drawEditorialDotSurface,
    drawGraphPaperSurface,
    luminance,
    parseHex,
  };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = global.StudioTextures;
  }
})(typeof window !== 'undefined' ? window : globalThis);
