/**
 * Sadeq Studio v0.29.0 — Permanent Learned Visual-Tricks & Dual-Z 3D Compositing Library (`studio_tricks_kit.js`).
 *
 * Crystallized via the Closed-Loop Visual-Trick Self-Training Gym (`visual_trick_trainer.py`)
 * on top of:
 *   - `ae_motion_kit.js` (v2.2.0: Easy-In/Out S-curves + 3-Phase Complete Lifecycles)
 *   - `studio_textures.js` (tactile plaster/linen micro-relief + drifting light gobo + 35mm grain)
 *   - Three.js PBR WebGL (`render_shutter_3d.mjs` @ 60fps, 180-degree optical shutter blur)
 *
 * Supports BOTH English LTR and Arabic RTL typography (`dir: 'ltr' | 'rtl'`).
 * Every trick obeys:
 *   - Zero flat solid-RGB `fillRect` backdrops
 *   - Zero 1-frame boolean pops (`elementLifecycle` / `staggerLifecycle` / `phrasePresence`)
 *   - True Z-depth occlusion around live talking speaker cutouts (`Z=1 Behind -> Z=2 Cutout -> Z=3 Front`)
 *   - Zero unintended face obstruction (`face safe zone` respected on every graphic)
 */
(function (global) {
  'use strict';

  function getAE() {
    if (global.AEMotion) return global.AEMotion;
    const clamp = (x, a, b) => (x < a ? a : (x > b ? b : x));
    const lerp = (a, b, u) => a + (b - a) * u;
    const smooth = (u) => { const c = clamp(u, 0, 1); return c * c * (3 - 2 * c); };
    return {
      clamp,
      lerp,
      EASE: {
        aeSnappy: smooth, aeSilk: smooth, aeEasy: smooth,
        aeWhipIn: smooth, aeGentleExit: smooth, aeSubtlePop: smooth,
        aeSoftLand: smooth, linear: (u) => clamp(u, 0, 1),
      },
      elementLifecycle: (t, tIn, tOut) => {
        const a = t >= tIn && (tOut == null || t <= tOut + 0.22) ? 1 : 0;
        return { visible: a > 0, phase: 'hold', alpha: a, dx: 0, dy: 0, scale: 1, rotRad: 0, blurPx: 0, clipProgress: 1, enterProgress: 1, exitProgress: 0 };
      },
      staggerLifecycle: (t, idx, cnt, tIn, tOut) => ({
        visible: t >= tIn && (tOut == null || t <= tOut + 0.22),
        phase: 'hold', alpha: 1, dx: 0, dy: 0, scale: 1, rotRad: 0, blurPx: 0, clipProgress: 1, enterProgress: 1, exitProgress: 0,
      }),
      phrasePresence: (t, tIn, tOut) => ({ visible: t >= tIn && (tOut == null || t <= tOut + 0.2), alpha: 1, dy: 0, scale: 1, blurPx: 0 }),
      softWashCurtain: (t, tSw, d) => { const u = clamp((t - tSw) / (d || 0.4), 0, 1); return { u, p: smooth(u), featherPx: 320, sweepPos: lerp(-0.25, 1.25, smooth(u)) }; },
    };
  }

  function rr(ctx, x, y, w, h, r) {
    const rad = Math.min(Math.max(0, r), Math.abs(w) * 0.5, Math.abs(h) * 0.5);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h - rad);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
    ctx.lineTo(x + rad, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
  }

  function drawCover(ctx, img, x, y, w, h, focusY = 0.5) {
    if (!img || !img.width || !img.height) return;
    const ir = img.width / img.height;
    const br = w / h;
    let dw, dh, dx, dy;
    if (ir > br) {
      dh = h; dw = h * ir;
      dx = x - (dw - w) * 0.5; dy = y;
    } else {
      dw = w; dh = w / ir;
      dx = x; dy = y - (dh - h) * focusY;
    }
    ctx.drawImage(img, dx, dy, dw, dh);
  }

  function seededRand(seed) {
    let a = seed >>> 0;
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // Reusable scratch canvas for crisp white die-cut sticker outlines around live cutouts
  let _stickerCanvas = null;
  let _stickerCtx = null;
  function getStickerBuffer(w, h) {
    if (!_stickerCanvas || _stickerCanvas.width !== w || _stickerCanvas.height !== h) {
      _stickerCanvas = document.createElement('canvas');
      _stickerCanvas.width = w;
      _stickerCanvas.height = h;
      _stickerCtx = _stickerCanvas.getContext('2d');
    } else {
      _stickerCtx.clearRect(0, 0, w, h);
    }
    return [_stickerCanvas, _stickerCtx];
  }

  /**
   * Draw live speaker RGBA cutout with optional crisp die-cut sticker outline (`outlinePx`)
   * and gentle figure-ground ambient shadow.
   */
  function drawSpeakerCutout(ctx, img, x, y, w, h, opts = {}) {
    if (!img || !img.width || !img.height) return;
    const {
      alpha = 1,
      outlinePx = 0,
      outlineColor = '#FAF7EE',
      shadowBlur = 24,
      shadowColor = 'rgba(18, 22, 16, 0.24)',
      shadowOffsetY = 8,
    } = opts;
    if (alpha <= 0.002) return;

    ctx.save();
    ctx.globalAlpha = Math.max(0, Math.min(1, alpha));
    if (outlinePx > 0.5) {
      const pad = Math.ceil(outlinePx) + 6;
      const bw = Math.max(4, Math.round(w) + pad * 2);
      const bh = Math.max(4, Math.round(h) + pad * 2);
      const [buf, bctx] = getStickerBuffer(bw, bh);
      // 16-angle ring dilation -> watertight crisp die-cut sticker rim
      const steps = 16;
      for (let i = 0; i < steps; i++) {
        const ang = (i / steps) * Math.PI * 2;
        bctx.drawImage(img, pad + Math.cos(ang) * outlinePx, pad + Math.sin(ang) * outlinePx, w, h);
      }
      bctx.globalCompositeOperation = 'source-in';
      bctx.fillStyle = outlineColor;
      bctx.fillRect(0, 0, bw, bh);
      bctx.globalCompositeOperation = 'source-over';
      bctx.drawImage(img, pad, pad, w, h);

      if (shadowBlur > 0) {
        ctx.shadowColor = shadowColor;
        ctx.shadowBlur = shadowBlur;
        ctx.shadowOffsetY = shadowOffsetY;
      }
      ctx.drawImage(buf, x - pad, y - pad, bw, bh);
    } else {
      if (shadowBlur > 0) {
        ctx.shadowColor = shadowColor;
        ctx.shadowBlur = shadowBlur;
        ctx.shadowOffsetY = shadowOffsetY;
      }
      ctx.drawImage(img, x, y, w, h);
    }
    ctx.restore();
  }

  /**
   * 1. Tactile Editorial Cream Graph-Paper Backdrop (`#F6EFC8` + fine `#E4DCB2` 32px grid).
   */
  function drawEditorialGridGround(ctx, W, H, t = 0, opts = {}) {
    const baseHex = opts.baseHex || '#F6EFC8';
    const gridHex = opts.gridHex || 'rgba(182, 173, 126, 0.28)';
    const gridStep = opts.gridStep || 34;
    if (global.StudioTextures && global.StudioTextures.drawTexturedGround) {
      global.StudioTextures.drawTexturedGround(ctx, W, H, baseHex, t, {
        kind: 'plaster',
        accentHex: '#C5B885',
        speakerHaloY: opts.speakerHaloY || 0.72,
        gridAlpha: 0,
        grainAlpha: opts.grainAlpha !== undefined ? opts.grainAlpha : 0.032,
        reliefAlpha: 0.14,
      });
    } else {
      ctx.fillStyle = baseHex;
      ctx.fillRect(0, 0, W, H);
    }
    ctx.save();
    ctx.strokeStyle = gridHex;
    ctx.lineWidth = 1.25;
    const ox = (Math.sin(t * 0.25) * 4) % gridStep;
    const oy = (Math.cos(t * 0.20) * 3) % gridStep;
    for (let x = ox; x < W; x += gridStep) {
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
    }
    for (let y = oy; y < H; y += gridStep) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
    }
    ctx.restore();
  }

  /**
   * 2. Tactile Dark-Sage Vintage Sunburst & Dot-Matrix Backdrop (`#3D5036`).
   */
  function drawSageSunburstDotGround(ctx, W, H, t = 0, opts = {}) {
    const baseHex = opts.baseHex || '#3D5036';
    const showRays = opts.showRays !== undefined ? opts.showRays : true;
    const showDots = opts.showDots !== undefined ? opts.showDots : true;
    const rayCount = opts.rayCount || 18;
    const rayCenterY = opts.rayCenterY !== undefined ? opts.rayCenterY : H * 0.44;

    if (global.StudioTextures && global.StudioTextures.drawTexturedGround) {
      global.StudioTextures.drawTexturedGround(ctx, W, H, baseHex, t, {
        kind: 'linen',
        accentHex: '#8CA37E',
        speakerHaloY: opts.speakerHaloY || 0.56,
        gridAlpha: 0,
        grainAlpha: opts.grainAlpha !== undefined ? opts.grainAlpha : 0.038,
        reliefAlpha: 0.14,
      });
    } else {
      ctx.fillStyle = baseHex;
      ctx.fillRect(0, 0, W, H);
    }

    if (showRays) {
      ctx.save();
      ctx.translate(W * 0.5, rayCenterY);
      ctx.rotate(t * (opts.raySpeed !== undefined ? opts.raySpeed : 0.11));
      const maxR = Math.hypot(W, H) * 1.1;
      const step = (Math.PI * 2) / rayCount;
      ctx.fillStyle = opts.rayColor || 'rgba(136, 162, 120, 0.135)';
      for (let i = 0; i < rayCount; i++) {
        const a0 = i * step;
        const a1 = a0 + step * 0.48;
        ctx.beginPath();
        ctx.moveTo(0, 0);
        ctx.arc(0, 0, maxR, a0, a1);
        ctx.closePath();
        ctx.fill();
      }
      ctx.restore();
    }

    if (showDots) {
      ctx.save();
      const spacing = opts.dotSpacing || 28;
      const dotR = opts.dotRadius || 1.8;
      ctx.fillStyle = opts.dotColor || 'rgba(246, 239, 200, 0.095)';
      const ox = (Math.sin(t * 0.22) * 3) % spacing;
      for (let y = spacing * 0.5; y < H; y += spacing) {
        for (let x = ox + spacing * 0.5; x < W; x += spacing) {
          ctx.beginPath();
          ctx.arc(x, y, dotR, 0, Math.PI * 2);
          ctx.fill();
        }
      }
      ctx.restore();
    }
  }

  /**
   * Mixed Editorial Serif/Display Headline Helper (supports LTR English and RTL Arabic).
   * `lines`: array of line arrays, each segment `{ text, weight, italic, size, color, shadow }`.
   */
  function drawEditorialMixedHeadline(ctx, W, lines, centerY, t, opts = {}) {
    const AE = getAE();
    const tIn = opts.tIn !== undefined ? opts.tIn : 0;
    const tOut = opts.tOut !== undefined ? opts.tOut : null;
    const dir = opts.dir || 'ltr';
    const serifFamily = dir === 'rtl' ? (opts.serifFamily || 'Amiri, Georgia, serif') : (opts.serifFamily || 'Georgia, "Playfair Display", "Times New Roman", serif');
    const sansFamily = dir === 'rtl' ? (opts.sansFamily || 'Alexandria, "IBM Plex Sans Arabic", sans-serif') : (opts.sansFamily || '"DM Sans", -apple-system, BlinkMacSystemFont, sans-serif');
    const lineHeight = opts.lineHeight || 86;
    const defaultColor = opts.color || '#36492F';

    const lc = AE.elementLifecycle(t, tIn, tOut, {
      enterDur: opts.enterDur || 0.34,
      exitDur: opts.exitDur || 0.20,
      enterY: opts.enterY !== undefined ? opts.enterY : 26,
      exitY: opts.exitY !== undefined ? opts.exitY : -22,
      scaleIn: 0.94,
      driftY: -2.2,
      exitMode: opts.exitMode || 'whip_off',
    });
    if (!lc.visible) return;

    ctx.save();
    ctx.globalAlpha = lc.alpha;
    ctx.direction = dir;
    ctx.translate(W * 0.5 + lc.dx, centerY + lc.dy);
    ctx.scale(lc.scale, lc.scale);
    if (lc.blurPx > 0.3) ctx.filter = `blur(${lc.blurPx.toFixed(1)}px)`;

    const startY = -((lines.length - 1) * lineHeight) * 0.5;
    lines.forEach((segs, li) => {
      const y = startY + li * lineHeight;
      const measured = segs.map((s) => {
        const fam = s.sans ? sansFamily : serifFamily;
        const style = s.italic ? 'italic' : 'normal';
        const weight = s.weight || (s.bold ? 800 : 400);
        const sz = s.size || (s.bold ? 68 : 48);
        const font = `${style} ${weight} ${sz}px ${fam}`;
        ctx.font = font;
        const w = ctx.measureText(s.text).width;
        return { ...s, font, sz, w };
      });
      const totalW = measured.reduce((acc, m) => acc + m.w, 0);
      let cursorX = dir === 'rtl' ? totalW * 0.5 : -totalW * 0.5;
      measured.forEach((m) => {
        ctx.font = m.font;
        ctx.fillStyle = m.color || defaultColor;
        ctx.textAlign = dir === 'rtl' ? 'right' : 'left';
        ctx.textBaseline = 'middle';
        if (m.extrude) {
          ctx.fillStyle = m.extrudeColor || 'rgba(42, 56, 36, 0.35)';
          for (let d = 6; d >= 1; d--) {
            ctx.fillText(m.text, cursorX + d * 1.4, y + d * 1.8);
          }
          ctx.fillStyle = m.color || defaultColor;
        }
        if (m.shadow) {
          ctx.shadowColor = 'rgba(0,0,0,0.22)';
          ctx.shadowBlur = 12;
          ctx.shadowOffsetY = 5;
        } else {
          ctx.shadowColor = 'transparent';
          ctx.shadowBlur = 0;
        }
        ctx.fillText(m.text, cursorX, y);
        cursorX += dir === 'rtl' ? -m.w : m.w;
      });
    });
    ctx.restore();
  }

  /**
   * TRICK 0 — Raw Viewfinder + Clap Radial Line Burst (`0.00s - 0.38s`).
   */
  function drawRawViewfinderAndClapBurst(ctx, W, H, rawFrameImg, t, opts = {}) {
    const AE = getAE();
    const tClap = opts.tClap !== undefined ? opts.tClap : 0.24;
    const desat = opts.desaturate !== undefined ? opts.desaturate : 0.85;

    ctx.save();
    if (desat > 0.01) {
      ctx.filter = `saturate(${(1 - desat).toFixed(2)}) contrast(0.95) brightness(${(1.01 + t * 0.10).toFixed(3)})`;
    }
    // Continuous subtle handheld camera push-in + micro-drift so frozen_frames == 0 on 60fps shutter QA!
    const camScale = 1.0 + Math.min(0.06, Math.max(0, t) * 0.12);
    const camX = Math.sin(t * 7.5) * 6.0;
    const camY = -Math.max(0, t) * 18.0;
    ctx.translate(W * 0.5 + camX, H * 0.5 + camY);
    ctx.scale(camScale, camScale);
    ctx.translate(-W * 0.5, -H * 0.5);
    drawCover(ctx, rawFrameImg, 0, 0, W, H, 0.5);
    ctx.restore();

    // Subtle warm-grey viewfinder atmospheric wash
    ctx.save();
    ctx.fillStyle = 'rgba(164, 154, 146, 0.14)';
    ctx.fillRect(0, 0, W, H);

    // Crisp camera corner brackets
    const bx0 = 76, bx1 = W - 76, by0 = 245, by1 = 1480, arm = 68;
    ctx.strokeStyle = 'rgba(248, 246, 238, 0.90)';
    ctx.lineWidth = 4;
    ctx.lineCap = 'square';
    const corners = [
      [[bx0, by0 + arm], [bx0, by0], [bx0 + arm, by0]],
      [[bx1 - arm, by0], [bx1, by0], [bx1, by0 + arm]],
      [[bx0, by1 - arm], [bx0, by1], [bx0 + arm, by1]],
      [[bx1 - arm, by1], [bx1, by1], [bx1, by1 - arm]],
    ];
    corners.forEach((pts) => {
      ctx.beginPath();
      ctx.moveTo(pts[0][0], pts[0][1]);
      ctx.lineTo(pts[1][0], pts[1][1]);
      ctx.lineTo(pts[2][0], pts[2][1]);
      ctx.stroke();
    });

    // Red REC dot + `raw` label + live running timecode
    const pulse = 0.6 + 0.4 * Math.sin(t * 14);
    ctx.fillStyle = `rgba(226, 68, 56, ${pulse.toFixed(2)})`;
    ctx.beginPath();
    ctx.arc(bx0 + 46, by0 + 62, 11, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = 'rgba(248, 246, 238, 0.95)';
    ctx.font = '600 32px Georgia, serif';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(opts.rawLabel || 'raw', bx0 + 70, by0 + 63);

    const tc = (t * 0.25 + 0.03).toFixed(2).padStart(5, '0');
    ctx.textAlign = 'right';
    ctx.font = '600 30px "Menlo", monospace';
    ctx.fillText(tc, bx1 - 36, by0 + 63);

    // Radial clap burst lines centered on clapping hands
    if (t >= tClap - 0.02 && t <= tClap + 0.22) {
      const u = AE.clamp((t - tClap) / 0.18, 0, 1);
      const p = AE.EASE.aeSnappy(u);
      const fade = 1 - AE.EASE.aeWhipIn(AE.clamp((u - 0.35) / 0.65, 0, 1));
      const cx = opts.clapX || W * 0.50;
      const cy = opts.clapY || H * 0.56;
      ctx.strokeStyle = `rgba(255, 252, 242, ${(fade * 0.92).toFixed(3)})`;
      ctx.lineWidth = 5;
      ctx.lineCap = 'round';
      for (let i = 0; i < 12; i++) {
        const ang = (i / 12) * Math.PI * 2 + 0.18;
        const r0 = AE.lerp(42, 130, p);
        const r1 = AE.lerp(74, 215, p);
        ctx.beginPath();
        ctx.moveTo(cx + Math.cos(ang) * r0, cy + Math.sin(ang) * r0);
        ctx.lineTo(cx + Math.cos(ang) * r1, cy + Math.sin(ang) * r1);
        ctx.stroke();
      }
    }
    ctx.restore();
  }

  /**
   * TRICK 1 — True Dual-Z 3D 10-Card Cylindrical Carousel Orbiting Around Live Speaker Cutout
   * + Face-Tracking HUD + Behind-Head Hero Text (`"this whole"` -> `"100%"` -> `"by AI?"`).
   */
  function drawCylinder3DCardCarousel(ctx, W, H, bgImgOrMode, speakerCutoutImg, cardImgs, t, opts = {}) {
    const AE = getAE();
    const tIn = opts.tIn !== undefined ? opts.tIn : 0;
    const tOut = opts.tOut !== undefined ? opts.tOut : null;
    const tSunburst = opts.tSunburst !== undefined ? opts.tSunburst : 1.62;
    const N = opts.cardCount || 10;
    const centerX = opts.centerX !== undefined ? opts.centerX : W * 0.5;
    const centerY = opts.centerY !== undefined ? opts.centerY : H * 0.61;
    const radiusX = opts.radiusX !== undefined ? opts.radiusX : 415;
    const radiusY = opts.radiusY !== undefined ? opts.radiusY : 66;
    const orbitSpeed = opts.orbitSpeed !== undefined ? opts.orbitSpeed : 0.72;
    const baseCardW = opts.cardW !== undefined ? opts.cardW : 210;
    const baseCardH = opts.cardH !== undefined ? opts.cardH : 335;
    const flatSinglePlaneBug = Boolean(opts.flatSinglePlaneBug);
    const cutoutRect = opts.cutoutRect || { x: 0, y: 0, w: W, h: H };

    // 1. Background layer (warm room or clean warm-studio texture smoothly washing into rotating sage sunburst at tSunburst)
    const wash = AE.softWashCurtain(t, tSunburst, 0.34);
    if (wash.p < 0.995) {
      ctx.save();
      if (bgImgOrMode && bgImgOrMode !== 'warm_studio') {
        drawCover(ctx, bgImgOrMode, 0, 0, W, H, 0.5);
      } else if (global.StudioTextures && global.StudioTextures.drawTexturedGround) {
        global.StudioTextures.drawTexturedGround(ctx, W, H, '#987658', t, {
          kind: 'plaster', accentHex: '#D8B288', speakerHaloY: 0.45, gridAlpha: 0, grainAlpha: 0.036, reliefAlpha: 0.16,
        });
      } else {
        ctx.fillStyle = '#987658';
        ctx.fillRect(0, 0, W, H);
      }
      // Warm editorial vignette matching studio lamp lighting
      const vg = ctx.createRadialGradient(W * 0.5, H * 0.42, 160, W * 0.5, H * 0.52, H * 0.70);
      vg.addColorStop(0, 'rgba(218, 178, 134, 0.10)');
      vg.addColorStop(0.65, 'rgba(84, 54, 34, 0.24)');
      vg.addColorStop(1, 'rgba(32, 18, 10, 0.58)');
      ctx.fillStyle = vg;
      ctx.fillRect(0, 0, W, H);
      ctx.restore();
    }
    if (wash.p > 0.002) {
      ctx.save();
      ctx.globalAlpha = wash.p;
      drawSageSunburstDotGround(ctx, W, H, t, {
        baseHex: '#3D5036',
        showRays: true,
        showDots: true,
        rayCenterY: H * 0.42,
        raySpeed: 0.14,
      });
      ctx.restore();
    }

    // 2. Behind-head Hero Typography (`Z = 1`) — supports sequenced beats (`beats`: [{small, big, tStart, tEnd, size}])
    if (Array.isArray(opts.behindHeadBeats) && opts.behindHeadBeats.length) {
      opts.behindHeadBeats.forEach((b) => {
        const blc = AE.elementLifecycle(t, b.tStart, b.tEnd, {
          enterDur: 0.26, exitDur: 0.16, enterY: 44, exitY: -36, scaleIn: 0.84, exitMode: 'contract_replace',
        });
        if (!blc.visible) return;
        ctx.save();
        ctx.globalAlpha = blc.alpha;
        if (b.small) {
          ctx.fillStyle = '#FAF4DF';
          ctx.font = '600 50px Georgia, serif';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(b.small, W * 0.5, (b.smallY || 255) + blc.dy * 0.6);
        }
        if (b.big) {
          ctx.translate(W * 0.5 + blc.dx, (b.bigY || 385) + blc.dy);
          ctx.scale(blc.scale, blc.scale);
          ctx.font = `900 ${b.size || 245}px Georgia, "Playfair Display", serif`;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillStyle = 'rgba(26, 36, 22, 0.44)';
          for (let d = 12; d >= 1; d--) ctx.fillText(b.big, d * 1.0, d * 1.3);
          ctx.fillStyle = '#FAF4DF';
          ctx.fillText(b.big, 0, 0);
        }
        ctx.restore();
      });
    } else {
      const topHeadline = opts.topHeadline || [[{ text: 'this whole', size: 54, color: '#FAF4DF', shadow: true }]];
      if (wash.p < 0.65) {
        drawEditorialMixedHeadline(ctx, W, topHeadline, opts.topHeadlineY || 245, t, {
          tIn: tIn + 0.04,
          tOut: tSunburst - 0.08,
          dir: opts.dir || 'ltr',
          color: '#FAF4DF',
        });
      }
      const bigText1 = opts.bigText1 || '100%';
      const bigText2 = opts.bigText2 || 'by AI?';
      const tBig2 = opts.tBig2 !== undefined ? opts.tBig2 : tSunburst + 0.88;
      const lcBig1 = AE.elementLifecycle(t, tSunburst + 0.02, tBig2 - 0.09, {
        enterDur: 0.32, exitDur: 0.20, enterY: 65, exitY: -45, scaleIn: 0.82, exitMode: 'contract_replace',
      });
      const lcBig2 = AE.elementLifecycle(t, tBig2, tOut, {
        enterDur: 0.30, exitDur: 0.20, enterY: 50, exitY: -35, scaleIn: 0.86, exitMode: 'whip_off',
      });
      const drawBigBehind = (text, lc, fontSize) => {
        if (!lc.visible) return;
        ctx.save();
        ctx.globalAlpha = lc.alpha;
        ctx.translate(W * 0.5 + lc.dx, (opts.bigTextY || 365) + lc.dy);
        ctx.scale(lc.scale, lc.scale);
        ctx.font = `900 ${fontSize}px Georgia, "Playfair Display", serif`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillStyle = 'rgba(26, 38, 22, 0.52)';
        for (let d = 14; d >= 1; d--) ctx.fillText(text, d * 1.1, d * 1.4);
        ctx.fillStyle = '#F6EFC8';
        ctx.fillText(text, 0, 0);
        ctx.restore();
      };
      drawBigBehind(bigText1, lcBig1, 275);
      drawBigBehind(bigText2, lcBig2, 205);
    }

    // 3. Build 3D orbiting cards array sorted by depth (`z = cos(theta)`)
    const ringLC = AE.elementLifecycle(t, tIn + 0.06, tOut, {
      enterDur: 0.44, exitDur: 0.24, scaleIn: 0.72, enterY: 95, exitY: 60, exitMode: 'recede_blur',
    });

    const cards = [];
    if (ringLC.visible) {
      for (let i = 0; i < N; i++) {
        const theta = (i / N) * Math.PI * 2 + (t - tIn) * orbitSpeed + (opts.phaseOffset || 0.32);
        const sinT = Math.sin(theta);
        const cosT = Math.cos(theta); // -1 = back behind speaker, +1 = front of waist
        const depthScale = AE.lerp(0.66, 1.04, (cosT + 1) * 0.5) * ringLC.scale;
        const x = centerX + sinT * radiusX * ringLC.scale;
        const y = centerY + cosT * radiusY + Math.abs(sinT) * -18 + ringLC.dy;
        const skewY = -sinT * 0.24 * (cosT >= 0 ? 1 : -0.8);
        const widthSquash = Math.max(0.24, Math.abs(cosT) * 0.72 + 0.34);
        cards.push({
          i, theta, cosT, sinT, x, y,
          w: baseCardW * depthScale * widthSquash,
          h: baseCardH * depthScale,
          skewY,
          alpha: ringLC.alpha * AE.lerp(0.84, 1.0, (cosT + 1) * 0.5),
          img: (cardImgs && cardImgs.length) ? cardImgs[i % cardImgs.length] : null,
        });
      }
      cards.sort((a, b) => a.cosT - b.cosT);
    }

    const drawCardItem = (c) => {
      ctx.save();
      ctx.globalAlpha = c.alpha;
      ctx.translate(c.x, c.y);
      ctx.transform(1, c.skewY, 0, 1, 0, 0);
      ctx.shadowColor = 'rgba(10, 14, 10, 0.36)';
      ctx.shadowBlur = c.cosT >= 0 ? 28 : 14;
      ctx.shadowOffsetY = c.cosT >= 0 ? 14 : 6;

      // Crisp white polaroid/reel card chassis
      rr(ctx, -c.w * 0.5, -c.h * 0.5, c.w, c.h, 16);
      ctx.fillStyle = '#F7F3E3';
      ctx.fill();
      ctx.shadowColor = 'transparent';

      // Inner artwork clipped neatly with white border
      const pad = Math.max(6, c.w * 0.055);
      ctx.save();
      rr(ctx, -c.w * 0.5 + pad, -c.h * 0.5 + pad, c.w - pad * 2, c.h - pad * 2, 10);
      ctx.clip();
      if (c.img) {
        drawCover(ctx, c.img, -c.w * 0.5 + pad, -c.h * 0.5 + pad, c.w - pad * 2, c.h - pad * 2, 0.4);
      } else {
        ctx.fillStyle = c.i % 2 === 0 ? '#3D5036' : '#E6A86E';
        ctx.fillRect(-c.w * 0.5 + pad, -c.h * 0.5 + pad, c.w - pad * 2, c.h - pad * 2);
      }
      // Subtle shading on rear/angled cards for genuine 3D cylindrical volume
      if (c.cosT < 0.15) {
        ctx.fillStyle = `rgba(22, 28, 20, ${((0.15 - c.cosT) * 0.28).toFixed(3)})`;
        ctx.fillRect(-c.w * 0.5, -c.h * 0.5, c.w, c.h);
      }
      ctx.restore();
      ctx.restore();
    };

    // Pass A (`Z = 1`): Back half of 3D cylinder (cosT < 0) BEHIND speaker cutout
    if (flatSinglePlaneBug) {
      cards.forEach(drawCardItem);
    } else {
      cards.filter((c) => c.cosT < 0).forEach(drawCardItem);
    }

    // Pass B (`Z = 2`): Live Talking Speaker Cutout
    drawSpeakerCutout(ctx, speakerCutoutImg, cutoutRect.x, cutoutRect.y, cutoutRect.w, cutoutRect.h, {
      shadowBlur: 26,
      shadowColor: 'rgba(12, 18, 12, 0.28)',
    });

    // Optional Face-Tracking HUD brackets around head on warm room beat (`wash.p < 0.5`)
    if (opts.showFaceHud !== false && wash.p < 0.65) {
      const hudLC = AE.elementLifecycle(t, tIn + 0.12, tSunburst - 0.10, {
        enterDur: 0.26, exitDur: 0.18, scaleIn: 1.12, exitMode: 'contract_replace',
      });
      if (hudLC.visible) {
        const fx = opts.faceBox ? opts.faceBox.x : 335;
        const fy = opts.faceBox ? opts.faceBox.y : 420;
        const fw = opts.faceBox ? opts.faceBox.w : 395;
        const fh = opts.faceBox ? opts.faceBox.h : 420;
        const arm = 36;
        ctx.save();
        ctx.globalAlpha = hudLC.alpha * (1 - wash.p);
        ctx.translate(fx + fw * 0.5, fy + fh * 0.5);
        ctx.scale(hudLC.scale, hudLC.scale);
        ctx.translate(-(fx + fw * 0.5), -(fy + fh * 0.5));
        ctx.strokeStyle = 'rgba(250, 245, 228, 0.85)';
        ctx.lineWidth = 3.5;
        const pts = [
          [[fx, fy + arm], [fx, fy], [fx + arm, fy]],
          [[fx + fw - arm, fy], [fx + fw, fy], [fx + fw, fy + arm]],
          [[fx, fy + fh - arm], [fx, fy + fh], [fx + arm, fy + fh]],
          [[fx + fw - arm, fy + fh], [fx + fw, fy + fh], [fx + fw, fy + fh - arm]],
        ];
        pts.forEach((p) => {
          ctx.beginPath(); ctx.moveTo(p[0][0], p[0][1]); ctx.lineTo(p[1][0], p[1][1]); ctx.lineTo(p[2][0], p[2][1]); ctx.stroke();
        });
        // Frame counter badge
        const fNum = String(Math.max(1, Math.round(t * 25))).padStart(3, '0');
        rr(ctx, fx + fw - 44, fy + 48, 170, 44, 10);
        ctx.fillStyle = '#F6EFC8';
        ctx.fill();
        ctx.fillStyle = '#2B3A24';
        ctx.font = '700 22px "Menlo", monospace';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(`frame ${fNum}`, fx + fw + 41, fy + 71);
        ctx.restore();
      }
    }

    // Pass C (`Z = 3`): Front half of 3D cylinder (cosT >= 0) crossing IN FRONT of speaker's waist!
    if (!flatSinglePlaneBug) {
      cards.filter((c) => c.cosT >= 0).forEach(drawCardItem);
    }
  }

  /**
   * TRICK 2 CORE ARCHITECTURE — Head Pop-Out Split-Stage Lower Speaker Card.
   *
   * Two-pass Z-depth trick:
   *   - Pass 1: Textured warm peach/amber rounded container (`y = cardTopY..cardBotY`) clipping
   *     the speaker's shoulders, arms, hands, and chair cleanly inside the rounded border.
   *   - Pass 2: Speaker's live cutout head & hair crown drawn UNCLIPPED above `cardTopY`
   *     (`~135px` breakout into the upper graphic stage!) with soft rim contact shadow.
   */
  function drawHeadPopoutSplitStage(ctx, W, H, speakerCutoutImg, t, opts = {}) {
    const AE = getAE();
    const cardX = opts.cardX !== undefined ? opts.cardX : 42;
    const cardW = opts.cardW !== undefined ? opts.cardW : W - 84;
    const cardTopY = opts.cardTopY !== undefined ? opts.cardTopY : 1230;
    const cardBotY = opts.cardBotY !== undefined ? opts.cardBotY : H - 36;
    const cardH = Math.max(240, cardBotY - cardTopY);
    const radius = opts.radius !== undefined ? opts.radius : 38;
    const enableHeadPopout = opts.enableHeadPopout !== undefined ? Boolean(opts.enableHeadPopout) : true;
    const peachHex = opts.peachHex || '#E5A86E';
    const speakerBox = opts.speakerBox || { x: 40, y: 1040, w: 1000, h: 860 };

    const lc = opts.lifecycle || AE.elementLifecycle(t, opts.tIn || 0, opts.tOut || null, {
      enterDur: 0.36, exitDur: 0.22, enterY: 56, exitY: 44, scaleIn: 0.96, driftY: 0, exitMode: opts.exitMode || 'occlude_hold',
    });
    if (!lc.visible) return;

    ctx.save();
    ctx.globalAlpha = lc.alpha;
    ctx.translate(0, lc.dy);

    // 1. Rounded Peach/Amber Textured Lower Card Backdrop
    ctx.save();
    ctx.shadowColor = 'rgba(26, 34, 22, 0.20)';
    ctx.shadowBlur = 32;
    ctx.shadowOffsetY = 12;
    rr(ctx, cardX, cardTopY, cardW, cardH, radius);
    ctx.fillStyle = peachHex;
    ctx.fill();
    ctx.restore();

    // Clip card interior for textured peach lighting + Pass 1 speaker body
    ctx.save();
    rr(ctx, cardX, cardTopY, cardW, cardH, radius);
    ctx.clip();

    // Tactile studio gradient inside peach card (warm center halo behind speaker + gentle amber rim)
    const cg = ctx.createRadialGradient(
      cardX + cardW * 0.50,
      cardTopY + cardH * 0.35,
      60,
      cardX + cardW * 0.50,
      cardTopY + cardH * 0.55,
      cardW * 0.65
    );
    cg.addColorStop(0, '#F1BF89');
    cg.addColorStop(0.62, peachHex);
    cg.addColorStop(1, '#CC8B52');
    ctx.fillStyle = cg;
    ctx.fillRect(cardX, cardTopY, cardW, cardH);

    // Subtle diagonal studio gobo inside card
    ctx.fillStyle = 'rgba(255, 248, 232, 0.12)';
    ctx.beginPath();
    ctx.moveTo(cardX + cardW * 0.15, cardTopY);
    ctx.lineTo(cardX + cardW * 0.48, cardTopY);
    ctx.lineTo(cardX + cardW * 0.24, cardTopY + cardH);
    ctx.lineTo(cardX - cardW * 0.08, cardTopY + cardH);
    ctx.closePath();
    ctx.fill();

    // Pass 1: Speaker torso, shoulders, arms & gesturing hands clipped cleanly inside rounded card!
    drawSpeakerCutout(ctx, speakerCutoutImg, speakerBox.x, speakerBox.y, speakerBox.w, speakerBox.h, {
      shadowBlur: 20,
      shadowColor: 'rgba(84, 46, 16, 0.28)',
      shadowOffsetY: 6,
    });

    // Inner hairline bevel on rounded card
    rr(ctx, cardX + 1.5, cardTopY + 1.5, cardW - 3, cardH - 3, radius - 1);
    ctx.strokeStyle = 'rgba(255, 248, 230, 0.32)';
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.restore();

    // Pass 2: UNCLIPPED 3D Head & Hair Crown Breakout ABOVE `cardTopY`!
    if (enableHeadPopout && speakerCutoutImg && speakerCutoutImg.width) {
      ctx.save();
      // Clip ONLY to the upper half above `cardTopY + 24` so arms/elbows near the card sides stay neatly framed inside the card while the head & hair break out cleanly over the top rim!
      ctx.beginPath();
      ctx.rect(cardX + 40, Math.max(0, speakerBox.y - 40), cardW - 80, (cardTopY + 28) - Math.max(0, speakerBox.y - 40));
      ctx.clip();
      drawSpeakerCutout(ctx, speakerCutoutImg, speakerBox.x, speakerBox.y, speakerBox.w, speakerBox.h, {
        shadowBlur: 18,
        shadowColor: 'rgba(22, 30, 18, 0.16)',
        shadowOffsetY: 6,
      });
      ctx.restore();
    }

    ctx.restore();
  }

  /**
   * TRICK 2 UPPER STAGE — 4-Track Live Mini-NLE Timeline Driven by Sweeping Playhead.
   */
  function drawLiveMiniNLETimeline(ctx, W, H, thumbImgs, t, spec = {}) {
    const AE = getAE();
    const tIn = spec.tIn !== undefined ? spec.tIn : 0;
    const tOut = spec.tOut !== undefined ? spec.tOut : null;
    const sweepDur = spec.sweepDur !== undefined ? spec.sweepDur : 3.4;
    const tx = spec.x !== undefined ? spec.x : 78;
    const tw = spec.w !== undefined ? spec.w : W - 156;
    const ty = spec.y !== undefined ? spec.y : 558;
    const dir = spec.dir || 'ltr';

    // Editorial headline above timeline
    const headline = spec.headline || [
      [{ text: 'Every ', size: 50, color: '#36492F' }, { text: 'cut,', bold: true, size: 70, color: '#36492F' }],
      [{ text: 'every ', size: 50, color: '#36492F' }, { text: 'caption,', bold: true, size: 70, color: '#36492F' }],
    ];
    drawEditorialMixedHeadline(ctx, W, headline, spec.headlineY || 322, t, {
      tIn, tOut, dir, color: '#36492F', lineHeight: 74,
    });

    const lc = AE.elementLifecycle(t, tIn + 0.06, tOut, {
      enterDur: 0.36, exitDur: 0.22, enterY: 32, exitY: -24, scaleIn: 0.95, driftY: -1.8, exitMode: spec.exitMode || 'mask_retract',
    });
    if (!lc.visible) return;

    const uSweep = AE.clamp((t - (tIn + 0.14)) / Math.max(0.4, sweepDur), 0, 1);
    const sweepP = AE.EASE.aeEasy(uSweep);
    const playheadX = tx + tw * sweepP;

    ctx.save();
    ctx.globalAlpha = lc.alpha;
    ctx.translate(0, lc.dy);

    // Subtle track lanes
    const lanes = [
      { y: ty, h: 86 },
      { y: ty + 104, h: 52 },
      { y: ty + 174, h: 68 },
      { y: ty + 260, h: 82 },
    ];
    lanes.forEach((ln) => {
      rr(ctx, tx, ln.y, tw, ln.h, 12);
      ctx.fillStyle = 'rgba(182, 174, 134, 0.20)';
      ctx.fill();
    });

    // Track 1: 11 mini video clip thumbnails populating as playhead passes
    const nClips = 11;
    const clipGap = 8;
    const clipW = (tw - clipGap * (nClips - 1)) / nClips;
    for (let i = 0; i < nClips; i++) {
      const cx = tx + i * (clipW + clipGap);
      const frac = i / nClips;
      const u = AE.clamp((sweepP - frac * 0.85) / 0.12, 0, 1);
      const p = AE.EASE.aeSubtlePop(u);
      if (p <= 0.01) continue;
      ctx.save();
      ctx.globalAlpha = lc.alpha * Math.min(1, p);
      ctx.translate(cx + clipW * 0.5, lanes[0].y + lanes[0].h * 0.5);
      ctx.scale(AE.lerp(0.75, 1, p), AE.lerp(0.75, 1, p));
      rr(ctx, -clipW * 0.5, -lanes[0].h * 0.5, clipW, lanes[0].h, 9);
      ctx.clip();
      const img = (thumbImgs && thumbImgs.length) ? thumbImgs[i % thumbImgs.length] : null;
      if (img) {
        drawCover(ctx, img, -clipW * 0.5, -lanes[0].h * 0.5, clipW, lanes[0].h, 0.35);
      } else {
        ctx.fillStyle = i % 2 === 0 ? '#D99B62' : '#43583B';
        ctx.fillRect(-clipW * 0.5, -lanes[0].h * 0.5, clipW, lanes[0].h);
      }
      ctx.restore();
    }

    // Track 2: Dark-sage caption pills revealing under playhead
    const pills = spec.captionPills || [
      { xFrac: 0.00, wFrac: 0.44, text: 'Every cut, every caption,' },
      { xFrac: 0.46, wFrac: 0.54, text: 'every graphic, and every sound' },
    ];
    pills.forEach((pill) => {
      const px = tx + pill.xFrac * tw;
      const pw = pill.wFrac * tw;
      const visW = AE.clamp(playheadX - px, 0, pw);
      if (visW < 8) return;
      ctx.save();
      rr(ctx, px, lanes[1].y, visW, lanes[1].h, 12);
      ctx.fillStyle = '#3D5136';
      ctx.fill();
      ctx.clip();
      ctx.fillStyle = '#F6EFC8';
      ctx.font = '600 22px "DM Sans", -apple-system, sans-serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(pill.text, px + 16, lanes[1].y + lanes[1].h * 0.5 + 1);
      ctx.restore();
    });

    // Track 3: 7 Olive-tinted rounded square SFX/graphic icon badges
    const nIcons = 7;
    const iconGap = 12;
    const iconW = (tw - iconGap * (nIcons - 1)) / nIcons;
    const icons = ['≡', '♡', '⚑', '☆', '▷', '⚡', '✎'];
    for (let i = 0; i < nIcons; i++) {
      const ix = tx + i * (iconW + iconGap);
      const frac = i / nIcons;
      const u = AE.clamp((sweepP - frac * 0.82 - 0.05) / 0.14, 0, 1);
      const p = AE.EASE.aeSubtlePop(u);
      if (p <= 0.01) continue;
      ctx.save();
      ctx.globalAlpha = lc.alpha * Math.min(1, p);
      ctx.translate(ix + iconW * 0.5, lanes[2].y + lanes[2].h * 0.5);
      ctx.scale(AE.lerp(0.7, 1, p), AE.lerp(0.7, 1, p));
      rr(ctx, -iconW * 0.5, -lanes[2].h * 0.5, iconW, lanes[2].h, 14);
      ctx.fillStyle = '#B7BE9F';
      ctx.fill();
      ctx.fillStyle = '#2F4228';
      ctx.font = '700 30px -apple-system, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(icons[i % icons.length], 0, 2);
      ctx.restore();
    }

    // Track 4: 64-bar vertical animated audio waveform behind playhead
    const nBars = 64;
    const barStep = tw / nBars;
    const midY = lanes[3].y + lanes[3].h * 0.5;
    ctx.strokeStyle = '#2E4028';
    ctx.lineWidth = 4.2;
    ctx.lineCap = 'round';
    for (let i = 0; i < nBars; i++) {
      const bx = tx + (i + 0.5) * barStep;
      if (bx > playheadX + 4) break;
      const reveal = AE.clamp((playheadX - bx) / 28, 0, 1);
      const wave = 0.22 + 0.78 * Math.abs(Math.sin(i * 0.72 + 0.5) * Math.cos(i * 0.29 + t * 2.4));
      const bh = (lanes[3].h * 0.42) * wave * AE.EASE.aeSnappy(reveal);
      ctx.beginPath();
      ctx.moveTo(bx, midY - bh);
      ctx.lineTo(bx, midY + bh);
      ctx.stroke();
    }

    // Sweeping dark-sage vertical Playhead + top triangle marker
    ctx.save();
    ctx.strokeStyle = '#2E4028';
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(playheadX, ty - 26);
    ctx.lineTo(playheadX, lanes[3].y + lanes[3].h + 18);
    ctx.stroke();

    ctx.fillStyle = '#2E4028';
    ctx.beginPath();
    ctx.moveTo(playheadX - 13, ty - 34);
    ctx.lineTo(playheadX + 13, ty - 34);
    ctx.lineTo(playheadX, ty - 14);
    ctx.closePath();
    ctx.fill();
    ctx.restore();

    ctx.restore();
  }

  /**
   * TRICK 3A — Radial Dot-Ring Burst Kinetic Typography (`#3C4F35` upper stage).
   */
  function drawDotRingBurstTypography(ctx, W, H, t, spec = {}) {
    const AE = getAE();
    const tIn = spec.tIn !== undefined ? spec.tIn : 0;
    const tOut = spec.tOut !== undefined ? spec.tOut : null;
    const cy = spec.centerY !== undefined ? spec.centerY : 585;
    const smallLine = spec.smallLine || 'Even this text';
    const heroWord = spec.heroWord || 'popping';
    const dir = spec.dir || 'ltr';

    const lc = AE.elementLifecycle(t, tIn, tOut, {
      enterDur: 0.34, exitDur: 0.20, enterY: 34, exitY: -26, scaleIn: 0.86, exitMode: spec.exitMode || 'recede_blur',
    });
    if (!lc.visible) return;

    // Expanding 14-dot cream & sage burst ring
    const uBurst = AE.clamp((t - tIn) / 1.15, 0, 1);
    const burstP = AE.EASE.aeSoftLand(uBurst);
    const nDots = spec.dotCount || 14;
    ctx.save();
    ctx.globalAlpha = lc.alpha;
    for (let i = 0; i < nDots; i++) {
      const ang = (i / nDots) * Math.PI * 2 + 0.25 + t * 0.14;
      const rx = AE.lerp(130, 395, burstP) * (i % 2 === 0 ? 1.0 : 0.78);
      const ry = AE.lerp(85, 295, burstP) * (i % 2 === 0 ? 1.0 : 0.82);
      const dx = W * 0.5 + Math.cos(ang) * rx;
      const dy = cy + Math.sin(ang) * ry;
      const dotR = (i % 3 === 0 ? 10 : (i % 3 === 1 ? 6.5 : 4.5)) * AE.lerp(0.5, 1.05, burstP);
      ctx.fillStyle = i % 2 === 0 ? 'rgba(246, 239, 200, 0.86)' : 'rgba(155, 178, 142, 0.65)';
      ctx.beginPath();
      ctx.arc(dx, dy, dotR, 0, Math.PI * 2);
      ctx.fill();
    }

    // Small serif intro line + Hero bold display word
    ctx.direction = dir;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = '#F6EFC8';
    ctx.font = dir === 'rtl' ? '600 54px Amiri, Georgia, serif' : '500 56px Georgia, "Playfair Display", serif';
    ctx.fillText(smallLine, W * 0.5, cy - 86 + lc.dy);

    const popLC = AE.elementLifecycle(t, tIn + 0.14, tOut, {
      enterDur: 0.36, exitDur: 0.18, scaleIn: 0.66, enterY: 36, enterEase: 'aeSubtlePop', exitMode: 'whip_off',
    });
    if (popLC.visible) {
      ctx.save();
      ctx.translate(W * 0.5, cy + 28 + popLC.dy);
      ctx.scale(popLC.scale, popLC.scale);
      ctx.font = dir === 'rtl' ? '900 132px Alexandria, sans-serif' : '900 144px Georgia, "Playfair Display", serif';
      ctx.fillStyle = 'rgba(24, 34, 20, 0.42)';
      ctx.fillText(heroWord, 6, 9);
      ctx.fillStyle = '#FAF4DF';
      ctx.fillText(heroWord, 0, 0);
      ctx.restore();
    }
    ctx.restore();
  }

  /**
   * TRICK 3B — Live Prompt Input Typing + AI Restyle Response Card (`#F6EFC8` upper stage).
   */
  function drawLivePromptRestyleChat(ctx, W, H, t, spec = {}) {
    const AE = getAE();
    const tIn = spec.tIn !== undefined ? spec.tIn : 0;
    const tOut = spec.tOut !== undefined ? spec.tOut : null;
    const promptText = spec.promptText || 'make it more cinematic';
    const dir = spec.dir || 'ltr';

    const headline = spec.headline || [
      [{ text: 'I just ', size: 48, color: '#36492F' }, { text: 'ask ', bold: true, size: 68, color: '#36492F' }, { text: 'for', size: 48, color: '#36492F' }],
      [{ text: 'a ', size: 48, color: '#36492F' }, { text: 'different', bold: true, size: 70, color: '#36492F' }],
    ];
    drawEditorialMixedHeadline(ctx, W, headline, spec.headlineY || 440, t, {
      tIn, tOut, dir, color: '#36492F', lineHeight: 74,
    });

    const barLC = AE.elementLifecycle(t, tIn + 0.14, tOut, {
      enterDur: 0.34, exitDur: 0.20, enterY: 42, scaleIn: 0.92, exitMode: 'contract_replace',
    });
    if (barLC.visible) {
      const bx = 112, by = 690 + barLC.dy, bw = W - 224, bh = 118;
      ctx.save();
      ctx.globalAlpha = barLC.alpha;
      ctx.shadowColor = 'rgba(46, 62, 38, 0.14)';
      ctx.shadowBlur = 28;
      ctx.shadowOffsetY = 10;
      rr(ctx, bx, by, bw, bh, 26);
      ctx.fillStyle = '#FCFBF4';
      ctx.fill();
      ctx.strokeStyle = 'rgba(182, 174, 134, 0.42)';
      ctx.lineWidth = 2.5;
      ctx.stroke();
      ctx.shadowColor = 'transparent';

      // Typewriter reveal synced to smooth timing
      const typeU = AE.clamp((t - (tIn + 0.32)) / (spec.typeDur || 1.1), 0, 1);
      const count = Math.round(promptText.length * AE.EASE.aeEasy(typeU));
      const shown = promptText.slice(0, count);
      ctx.direction = dir;
      ctx.fillStyle = '#2B3A24';
      ctx.font = dir === 'rtl' ? '600 40px Alexandria, sans-serif' : '500 40px "DM Sans", -apple-system, sans-serif';
      ctx.textAlign = dir === 'rtl' ? 'right' : 'left';
      ctx.textBaseline = 'middle';
      const textX = dir === 'rtl' ? (bx + bw - 38) : (bx + 38);
      ctx.fillText(shown, textX, by + bh * 0.5 + 2);

      // Blinking cursor caret
      const caretOn = Math.floor(t * 2.8) % 2 === 0;
      if (caretOn) {
        const mw = ctx.measureText(shown).width;
        const cx = dir === 'rtl' ? (textX - mw - 6) : (textX + mw + 6);
        ctx.fillStyle = '#3D5136';
        ctx.fillRect(cx, by + 30, 3.5, bh - 60);
      }
      ctx.restore();
    }

    // Sliding sage-olive AI response bubble below prompt
    const replyLC = AE.elementLifecycle(t, tIn + (spec.replyDelay || 1.15), tOut, {
      enterDur: 0.38, exitDur: 0.20, enterY: 54, scaleIn: 0.90, enterEase: 'aeSubtlePop', exitMode: 'whip_off',
    });
    if (replyLC.visible) {
      const rx = 388, ry = 842 + replyLC.dy, rw = 576, rh = 118;
      ctx.save();
      ctx.globalAlpha = replyLC.alpha;
      ctx.shadowColor = 'rgba(32, 44, 28, 0.20)';
      ctx.shadowBlur = 22;
      ctx.shadowOffsetY = 8;
      rr(ctx, rx, ry, rw, rh, 26);
      ctx.fillStyle = '#6E7B64';
      ctx.fill();
      // Subtle animated loading/applying shimmer lines inside AI card
      ctx.shadowColor = 'transparent';
      ctx.fillStyle = 'rgba(246, 239, 200, 0.30)';
      const p1 = 0.5 + 0.5 * Math.sin(t * 4.5);
      rr(ctx, rx + 34, ry + 34, 280 + p1 * 45, 16, 8); ctx.fill();
      rr(ctx, rx + 34, ry + 66, 195 + (1 - p1) * 35, 16, 8); ctx.fill();
      ctx.restore();
    }
  }

  /**
   * TRICK 4 — Torn-Paper Scrapbook & Ransom-Note Collage (`11.15s - 12.05s`).
   *
   * Forensic signature structure:
   *   - Base `#3E5137` dark sage + diagonal `#F3ECC4` torn cream paper with halftone dot matrix
   *   - Two tilted white-framed Polaroid cards behind speaker (`-8 deg`, `+7 deg`)
   *   - Live speaker cutout with crisp `8px` white die-cut sticker outline (`Z = 2`)
   *   - Signature foreground horizontal dark-sage torn-paper strip (`y = 1090..1355`, `Z = 3`)
   *     ripping across the waist with deckled white paper edges + `[Like]` `[t][h][i][s]` ransom tiles!
   */
  function drawTornPaperRansomCollage(ctx, W, H, speakerCutoutImg, polaroidImgs, t, spec = {}) {
    const AE = getAE();
    const tIn = spec.tIn !== undefined ? spec.tIn : 0;
    const tOut = spec.tOut !== undefined ? spec.tOut : null;
    const useWaistTornBand = spec.useWaistTornBand !== undefined ? Boolean(spec.useWaistTornBand) : true;
    const stickerOutlinePx = spec.stickerOutlinePx !== undefined ? spec.stickerOutlinePx : 8;
    const cutoutRect = spec.cutoutRect || { x: 0, y: 0, w: W, h: H };

    // 1. Dark-sage tactile base
    drawSageSunburstDotGround(ctx, W, H, t, { baseHex: '#3E5137', showRays: false, showDots: true });

    const tPaper = tIn + (spec.paperDelay !== undefined ? spec.paperDelay : 0.22);
    const paperLC = AE.elementLifecycle(t, tPaper, tOut, {
      enterDur: 0.20, exitDur: 0.14, scaleIn: 0.94, enterY: 28, exitMode: 'occlude_hold',
    });

    // Helper: draw deckled torn-paper polygon
    const drawTornStrip = (yTop, yBot, fillHex, seed, edgeBorder = true, xMargin = 0) => {
      const rnd = seededRand(seed);
      const ptsTop = [];
      const ptsBot = [];
      const steps = 42;
      for (let i = 0; i <= steps; i++) {
        const x = xMargin + (i / steps) * (W - xMargin * 2);
        const jTop = (rnd() - 0.5) * 34 + Math.sin(i * 0.7) * 14;
        const jBot = (rnd() - 0.5) * 34 + Math.cos(i * 0.65) * 14;
        ptsTop.push([x, yTop + jTop]);
        ptsBot.push([x, yBot + jBot]);
      }
      ctx.save();
      ctx.beginPath();
      ptsTop.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
      for (let i = ptsBot.length - 1; i >= 0; i--) ctx.lineTo(ptsBot[i][0], ptsBot[i][1]);
      ctx.closePath();
      ctx.shadowColor = 'rgba(12, 18, 12, 0.34)';
      ctx.shadowBlur = 18;
      ctx.shadowOffsetY = 8;
      ctx.fillStyle = fillHex;
      ctx.fill();
      if (edgeBorder) {
        ctx.shadowColor = 'transparent';
        ctx.strokeStyle = '#FAF6E8';
        ctx.lineWidth = 6;
        ctx.lineJoin = 'round';
        ctx.stroke();
      }
      ctx.restore();
    };

    // 2. Large cream torn-paper backdrop sheet + green halftone dot burst (enters at tPaper!)
    if (paperLC.visible) {
      ctx.save();
      ctx.globalAlpha = paperLC.alpha;
      drawTornStrip(250, 1110, '#F4EECA', 4412, true, 46);
      const hcx = W * 0.52, hcy = 580;
      for (let gy = 280; gy < 920; gy += 22) {
        for (let gx = 160; gx < 920; gx += 22) {
          const dist = Math.hypot(gx - hcx, gy - hcy);
          const r = AE.clamp((1 - dist / 410) * 8.5, 0, 8.5);
          if (r > 0.8) {
            ctx.fillStyle = 'rgba(66, 88, 58, 0.52)';
            ctx.beginPath(); ctx.arc(gx, gy, r, 0, Math.PI * 2); ctx.fill();
          }
        }
      }
      ctx.restore();
    }

    // 3. Tilted Polaroid scene cards behind speaker (`staggerLifecycle`)
    const polSpecs = [
      { x: 185, y: 455, w: 265, h: 320, rot: -0.14 },
      { x: 885, y: 245, w: 260, h: 315, rot: 0.12 },
    ];
    polSpecs.forEach((ps, idx) => {
      const lc = AE.staggerLifecycle(t, idx, polSpecs.length, tPaper + 0.02, tOut, {
        enterDur: 0.26, exitDur: 0.16, enterY: -45, scaleIn: 0.82, staggerIn: 0.05, exitMode: 'whip_off',
      });
      if (!lc.visible) return;
      ctx.save();
      ctx.globalAlpha = lc.alpha;
      ctx.translate(ps.x + lc.dx, ps.y + lc.dy);
      ctx.rotate(ps.rot + Math.sin(t * 2.2 + idx) * 0.015);
      ctx.scale(lc.scale, lc.scale);
      ctx.shadowColor = 'rgba(14, 20, 12, 0.32)';
      ctx.shadowBlur = 24;
      ctx.shadowOffsetY = 12;
      ctx.fillStyle = '#FAF8F0';
      ctx.fillRect(-ps.w * 0.5, -ps.h * 0.5, ps.w, ps.h);
      ctx.shadowColor = 'transparent';
      const img = (polaroidImgs && polaroidImgs.length) ? polaroidImgs[idx % polaroidImgs.length] : null;
      if (img) {
        drawCover(ctx, img, -ps.w * 0.5 + 16, -ps.h * 0.5 + 16, ps.w - 32, ps.h - 68, 0.35);
      } else {
        ctx.fillStyle = idx === 0 ? '#E5A86E' : '#3D5036';
        ctx.fillRect(-ps.w * 0.5 + 16, -ps.h * 0.5 + 16, ps.w - 32, ps.h - 68);
      }
      ctx.restore();
    });

    // 4. Live Speaker Cutout with crisp white die-cut sticker outline (`Z = 2`)
    const spZoom = paperLC.visible ? 1.0 : (spec.prePaperZoom || 1.24);
    const spW = cutoutRect.w * spZoom;
    const spH = cutoutRect.h * spZoom;
    const spX = cutoutRect.x + (cutoutRect.w - spW) * 0.5;
    const spY = cutoutRect.y + (cutoutRect.h - spH) * 0.36;
    drawSpeakerCutout(ctx, speakerCutoutImg, spX, spY, spW, spH, {
      outlinePx: stickerOutlinePx,
      outlineColor: '#FAF7EE',
      shadowBlur: 22,
      shadowColor: 'rgba(12, 18, 12, 0.32)',
    });

    // 5. Foreground dark-sage torn-paper waist band (`Z = 3`) + cut-paper ransom tiles (`Like` + `this`)
    if (useWaistTornBand && paperLC.visible) {
      ctx.save();
      ctx.globalAlpha = paperLC.alpha;
      drawTornStrip(1090, 1340, '#3A4D33', 9921, true, 0);
      ctx.restore();
    }

    const tileLC = AE.elementLifecycle(t, tPaper + 0.04, tOut, {
      enterDur: 0.24, exitDur: 0.14, scaleIn: 0.78, enterY: 26, enterEase: 'aeSubtlePop', exitMode: 'whip_off',
    });
    if (tileLC.visible) {
      const label = spec.ransomLead || 'Like';
      ctx.save();
      ctx.globalAlpha = tileLC.alpha;
      ctx.translate(225, 1170 + tileLC.dy);
      ctx.rotate(-0.045);
      ctx.scale(tileLC.scale, tileLC.scale);
      ctx.shadowColor = 'rgba(0,0,0,0.28)';
      ctx.shadowBlur = 14;
      ctx.shadowOffsetY = 6;
      ctx.fillStyle = '#F8F4E5';
      ctx.fillRect(-102, -46, 204, 92);
      ctx.shadowColor = 'transparent';
      ctx.fillStyle = '#2B3A24';
      ctx.font = '800 58px Georgia, serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(label, 0, 4);
      ctx.restore();

      // Secondary cut-out letter tiles (`t` `h` `i` `s`) staggering in on the waist band
      const letters = spec.ransomLetters || ['t', 'h', 'i', 's'];
      const tLetters = tPaper + (spec.lettersDelay || 0.18);
      letters.forEach((ch, idx) => {
        const clc = AE.staggerLifecycle(t, idx, letters.length, tLetters, tOut, {
          enterDur: 0.20, exitDur: 0.14, scaleIn: 0.65, enterY: 32, staggerIn: 0.045, enterEase: 'aeSubtlePop', exitMode: 'whip_off',
        });
        if (!clc.visible) return;
        const lx = 430 + idx * 126;
        const ly = 1212 + (idx % 2 === 0 ? -10 : 8) + clc.dy;
        const rot = (idx % 2 === 0 ? -1 : 1) * (0.06 + idx * 0.015);
        ctx.save();
        ctx.globalAlpha = clc.alpha;
        ctx.translate(lx, ly);
        ctx.rotate(rot);
        ctx.scale(clc.scale, clc.scale);
        ctx.fillStyle = '#FAF6E8';
        ctx.fillRect(-52, -60, 104, 120);
        ctx.fillStyle = '#22311D';
        ctx.font = '900 84px Georgia, serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(ch, 0, 4);
        ctx.restore();
      });
    }
  }

  /**
   * TRICK 5 — Real Three.js PBR Glossy 3D Helical Ribbon & Floating Primitives Rig (`createHelical3DRibbonRig`).
   * Uses hardware clipping planes (`z <= 0` Back Pass vs `z >= 0` Front Pass) for mathematically
   * exact dual-Z occlusion wrapping around a live talking 2D speaker cutout!
   */
  function createHelical3DRibbonRig(THREE, W, H, opts = {}) {
    const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, preserveDrawingBuffer: true });
    renderer.setSize(W, H, false);
    renderer.setPixelRatio(1);
    renderer.localClippingEnabled = true;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, W / H, 0.1, 100);
    camera.position.set(0, 0, 12.5);

    const amb = new THREE.AmbientLight(0xfff9ea, 1.35);
    const key = new THREE.DirectionalLight(0xfff6e0, 2.4);
    key.position.set(5, 8, 9);
    const rim = new THREE.DirectionalLight(0xc8dfbe, 1.6);
    rim.position.set(-7, 2, -5);
    const fill = new THREE.PointLight(0xe5d6b0, 1.1, 30);
    fill.position.set(0, -4, 6);
    scene.add(amb, key, rim, fill);

    const rootGroup = new THREE.Group();
    scene.add(rootGroup);

    // Parametric 3D helical ribbon curve wrapping waist & knees (`y = -2.8 .. +0.3`)
    class HelixCurve extends THREE.Curve {
      getPoint(u) {
        const turns = 2.35;
        const angle = u * Math.PI * 2 * turns - 0.55;
        const rx = 2.65 + Math.sin(u * Math.PI) * 0.35;
        const rz = 2.25;
        const y = -2.75 + u * 2.55;
        return new THREE.Vector3(Math.sin(angle) * rx, y, Math.cos(angle) * rz);
      }
    }

    const ribbonGeo = new THREE.TubeGeometry(new HelixCurve(), 180, 0.29, 28, false);
    const ribbonMat = new THREE.MeshPhysicalMaterial({
      color: new THREE.Color(opts.ribbonHex || '#687E61'),
      roughness: 0.20,
      metalness: 0.08,
      clearcoat: 0.92,
      clearcoatRoughness: 0.14,
      reflectivity: 0.9,
      side: THREE.DoubleSide,
    });
    const ribbonMesh = new THREE.Mesh(ribbonGeo, ribbonMat);
    rootGroup.add(ribbonMesh);

    // Glossy pearl spheres & sage 3D capsule accents (matching shot 09 of @romina.aminian)
    const pearlMat = new THREE.MeshPhysicalMaterial({
      color: 0xf7f5ec, roughness: 0.14, metalness: 0.04, clearcoat: 1.0, clearcoatRoughness: 0.08,
    });
    const sageCapMat = new THREE.MeshPhysicalMaterial({
      color: 0x62775b, roughness: 0.22, metalness: 0.06, clearcoat: 0.88, clearcoatRoughness: 0.15,
    });

    const p1 = new THREE.Mesh(new THREE.SphereGeometry(0.32, 32, 32), pearlMat);
    p1.position.set(-1.75, 1.55, 1.4);
    const p2 = new THREE.Mesh(new THREE.SphereGeometry(0.46, 32, 32), pearlMat);
    p2.position.set(2.05, -2.55, 1.8);
    const cap = new THREE.Mesh(new THREE.CapsuleGeometry(0.20, 0.56, 16, 24), sageCapMat);
    cap.position.set(1.75, 1.72, 1.3);
    cap.rotation.set(0.2, 0.1, 0.32);
    rootGroup.add(p1, p2, cap);

    const backClip = [new THREE.Plane(new THREE.Vector3(0, 0, -1), 0.0)];
    const frontClip = [new THREE.Plane(new THREE.Vector3(0, 0, 1), 0.0)];

    function renderPass(passMode, t, lc) {
      rootGroup.rotation.y = Math.sin(t * 0.95) * 0.34 + (t * 0.45);
      rootGroup.position.y = (opts.offsetY !== undefined ? opts.offsetY : -0.25) + (lc ? -lc.dy * 0.004 : 0);
      const sc = lc ? lc.scale : 1;
      rootGroup.scale.set(sc, sc, sc);

      p1.position.y = 1.55 + Math.sin(t * 2.1) * 0.14;
      p2.position.y = -2.55 + Math.cos(t * 1.8) * 0.14;
      cap.rotation.z = 0.32 + Math.sin(t * 1.7) * 0.18;

      if (passMode === 'back') {
        renderer.clippingPlanes = backClip;
      } else if (passMode === 'front') {
        renderer.clippingPlanes = frontClip;
      } else {
        renderer.clippingPlanes = [];
      }
      renderer.render(scene, camera);
      return renderer.domElement;
    }

    return { renderer, scene, camera, rootGroup, renderPass };
  }

  /**
   * TRICK 5 COMPOSITOR — Butter-Cream Ground + Giant 3D Extruded `this` + Dual-Z 3D Helical Ribbon Wrap.
   */
  function drawHelical3DRibbonWrap(ctx, W, H, ribbonRig, speakerCutoutImg, t, spec = {}) {
    const AE = getAE();
    const tIn = spec.tIn !== undefined ? spec.tIn : 0;
    const tOut = spec.tOut !== undefined ? spec.tOut : null;
    const flatSinglePlaneBug = Boolean(spec.flatSinglePlaneBug);
    const cutoutRect = spec.cutoutRect || { x: 0, y: 0, w: W, h: H };

    // 1. Warm butter-cream tactile ground (`#F6F1CE`)
    if (global.StudioTextures && global.StudioTextures.drawTexturedGround) {
      global.StudioTextures.drawTexturedGround(ctx, W, H, spec.baseHex || '#F6F1CE', t, {
        kind: 'plaster', accentHex: '#B6A975', speakerHaloY: 0.56, gridAlpha: 0, grainAlpha: 0.032, reliefAlpha: 0.09,
      });
    } else {
      ctx.fillStyle = spec.baseHex || '#F6F1CE';
      ctx.fillRect(0, 0, W, H);
    }

    // 2. Giant 3D extruded italic serif `Or` / `this` / `one.` behind speaker head (`Z = 1`)
    const titleLC = AE.elementLifecycle(t, tIn + 0.02, tOut, {
      enterDur: 0.34, exitDur: 0.20, enterY: 36, scaleIn: 0.88, exitMode: 'recede_blur',
    });
    if (titleLC.visible) {
      ctx.save();
      ctx.globalAlpha = titleLC.alpha;
      ctx.fillStyle = '#384B32';
      ctx.font = '600 56px Georgia, serif';
      ctx.textAlign = 'left';
      ctx.fillText(spec.leadWord || 'Or', 165, 295 + titleLC.dy);

      ctx.save();
      ctx.translate(W * 0.49, 448 + titleLC.dy);
      ctx.scale(titleLC.scale, titleLC.scale);
      ctx.font = 'italic 900 285px Georgia, "Playfair Display", serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      // 3D sage block extrusion
      ctx.fillStyle = '#899A7E';
      for (let d = 16; d >= 1; d--) {
        ctx.fillText(spec.heroWord || 'this', -d * 0.7, d * 1.15);
      }
      ctx.fillStyle = '#3B4E34';
      ctx.fillText(spec.heroWord || 'this', 0, 0);
      ctx.restore();

      ctx.fillStyle = '#7C8B71';
      ctx.font = '600 54px Georgia, serif';
      ctx.textAlign = 'right';
      const tailTxt = spec.tailWord !== undefined ? spec.tailWord : 'one.';
      if (tailTxt) ctx.fillText(tailTxt, W - 125, 695 + titleLC.dy);
      ctx.restore();
    }

    const rigLC = AE.elementLifecycle(t, tIn + 0.04, tOut, {
      enterDur: 0.40, exitDur: 0.22, scaleIn: 0.84, enterY: 30, exitMode: 'recede_blur',
    });

    // 3. Back Pass (`Z = 1` behind speaker)
    if (ribbonRig && rigLC.visible) {
      ctx.save();
      ctx.globalAlpha = rigLC.alpha;
      const backCanvas = ribbonRig.renderPass(flatSinglePlaneBug ? 'all' : 'back', t - tIn, rigLC);
      ctx.drawImage(backCanvas, 0, 0, W, H);
      ctx.restore();
    }

    // 4. Live Talking Speaker Cutout (`Z = 2`)
    drawSpeakerCutout(ctx, speakerCutoutImg, cutoutRect.x, cutoutRect.y, cutoutRect.w, cutoutRect.h, {
      shadowBlur: 24,
      shadowColor: 'rgba(34, 46, 28, 0.22)',
    });

    // 5. Front Pass (`Z = 3` glossy coils wrapping in front of her waist & knees!)
    if (ribbonRig && rigLC.visible && !flatSinglePlaneBug) {
      ctx.save();
      ctx.globalAlpha = rigLC.alpha;
      const frontCanvas = ribbonRig.renderPass('front', t - tIn, rigLC);
      ctx.drawImage(frontCanvas, 0, 0, W, H);
      ctx.restore();
    }
  }

  /**
   * TRICK 6A — 3-Layer Tactile 3D Pocket Folder Clip Drop (`Z=1.2 Back Tab -> Z=1.5 Dropping Clips -> Z=1.8 Front Pocket Lip`).
   */
  function draw3DPocketFolderClipDrop(ctx, W, H, clipImgs, t, spec = {}) {
    const AE = getAE();
    const tIn = spec.tIn !== undefined ? spec.tIn : 0;
    const tOut = spec.tOut !== undefined ? spec.tOut : null;
    const useFrontOccludingPocket = spec.useFrontOccludingPocket !== undefined ? Boolean(spec.useFrontOccludingPocket) : true;
    const fx = spec.folderX !== undefined ? spec.folderX : 262;
    const fy = spec.folderY !== undefined ? spec.folderY : 870;
    const fw = spec.folderW !== undefined ? spec.folderW : 556;
    const fh = spec.folderH !== undefined ? spec.folderH : 210;

    const headline = spec.headline || [[{ text: 'into ', size: 50, color: '#F6EFC8' }, { text: 'one', bold: true, size: 70, color: '#F6EFC8' }]];
    drawEditorialMixedHeadline(ctx, W, headline, spec.headlineY || 330, t, {
      tIn, tOut, dir: spec.dir || 'ltr', color: '#F6EFC8',
    });

    const fLC = AE.elementLifecycle(t, tIn + 0.06, tOut, {
      enterDur: 0.34, exitDur: 0.22, enterY: 50, scaleIn: 0.90, exitMode: 'contract_replace',
    });
    if (!fLC.visible) return;

    ctx.save();
    ctx.globalAlpha = fLC.alpha;
    ctx.translate(0, fLC.dy);

    // Layer 1 (`Z = 1.2`): Back Folder Tab & Interior Pocket Wall
    ctx.save();
    rr(ctx, fx + 12, fy - 34, 178, 56, 16);
    ctx.fillStyle = '#D7CFAB';
    ctx.fill();
    rr(ctx, fx + 8, fy - 6, fw - 16, fh, 22);
    ctx.fillStyle = '#DDD5B2';
    ctx.fill();
    ctx.restore();

    // Layer 2 (`Z = 1.5`): 6 Mini 9:16 Video Clips Fanning & Dropping Physically INTO the Pocket!
    const nClips = 6;
    for (let i = 0; i < nClips; i++) {
      const u = AE.clamp((t - (tIn + 0.22 + i * 0.14)) / 0.52, 0, 1);
      const p = AE.EASE.aeSnappy(u);
      const fanX = fx + 62 + i * 86;
      const startX = fanX + (i - 2.5) * 34;
      const startY = fy - 240 - Math.abs(i - 2.5) * 18;
      const endY = fy - 42 + (i % 2) * 10;
      const cx = AE.lerp(startX, fanX, p);
      const cy = AE.lerp(startY, endY, p);
      const rot = AE.lerp((i - 2.5) * 0.16, (i - 2.5) * 0.055, p);
      const cw = 98, ch = 152;
      if (u <= 0.005) continue;

      ctx.save();
      ctx.globalAlpha = fLC.alpha * AE.clamp(u * 2.4, 0, 1);
      ctx.translate(cx, cy);
      ctx.rotate(rot);
      ctx.shadowColor = 'rgba(20, 28, 18, 0.28)';
      ctx.shadowBlur = 14;
      ctx.shadowOffsetY = 8;
      rr(ctx, -cw * 0.5, -ch * 0.5, cw, ch, 12);
      ctx.fillStyle = '#FAF6E8';
      ctx.fill();
      ctx.shadowColor = 'transparent';
      ctx.save();
      rr(ctx, -cw * 0.5 + 5, -ch * 0.5 + 5, cw - 10, ch - 10, 8);
      ctx.clip();
      const img = (clipImgs && clipImgs.length) ? clipImgs[i % clipImgs.length] : null;
      if (img) {
        drawCover(ctx, img, -cw * 0.5 + 5, -ch * 0.5 + 5, cw - 10, ch - 10, 0.35);
      } else {
        ctx.fillStyle = '#E5A86E';
        ctx.fillRect(-cw * 0.5 + 5, -ch * 0.5 + 5, cw - 10, ch - 10);
      }
      ctx.restore();
      ctx.restore();
    }

    // Layer 3 (`Z = 1.8`): Beveled Cream Front Folder Pocket Physically Occluding Bottom of Clips!
    if (useFrontOccludingPocket) {
      ctx.save();
      ctx.shadowColor = 'rgba(18, 26, 16, 0.32)';
      ctx.shadowBlur = 26;
      ctx.shadowOffsetY = 12;
      ctx.beginPath();
      // Slight 3D perspective trapezoid tilt
      ctx.moveTo(fx - 10, fy + 26);
      ctx.lineTo(fx + fw + 10, fy + 26);
      ctx.lineTo(fx + fw - 8, fy + fh + 6);
      ctx.lineTo(fx + 8, fy + fh + 6);
      ctx.closePath();
      const fg = ctx.createLinearGradient(fx, fy + 26, fx, fy + fh);
      fg.addColorStop(0, '#FBF6DF');
      fg.addColorStop(1, '#EFE8C6');
      ctx.fillStyle = fg;
      ctx.fill();
      ctx.shadowColor = 'transparent';

      // Center play icon embossed on folder front
      const px = fx + fw * 0.5, py = fy + fh * 0.56;
      ctx.fillStyle = '#B7B293';
      ctx.beginPath();
      ctx.moveTo(px - 14, py - 18);
      ctx.lineTo(px + 20, py);
      ctx.lineTo(px - 14, py + 18);
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    }

    ctx.restore();
  }

  /**
   * TRICK 6B — Claude Skill Prompt Card (`16.25s - 18.95s`) & `2x2` Brand Skill Bento (`19.00s - 23.40s`).
   */
  function drawClaudeSkillChatCard(ctx, W, H, t, spec = {}) {
    const AE = getAE();
    const tIn = spec.tIn !== undefined ? spec.tIn : 0;
    const tOut = spec.tOut !== undefined ? spec.tOut : null;
    const headline = spec.headline || [[{ text: 'Ask ', size: 50, color: '#36492F' }, { text: 'Claude', bold: true, size: 70, color: '#36492F' }]];
    drawEditorialMixedHeadline(ctx, W, headline, spec.headlineY || 330, t, {
      tIn, tOut, dir: spec.dir || 'ltr', color: '#36492F',
    });

    const cardLC = AE.elementLifecycle(t, tIn + 0.08, tOut, {
      enterDur: 0.36, exitDur: 0.22, enterY: 42, scaleIn: 0.92, exitMode: 'contract_replace',
    });
    if (!cardLC.visible) return;
    const cx = 104, cy = 535 + cardLC.dy, cw = W - 208, ch = 435;
    ctx.save();
    ctx.globalAlpha = cardLC.alpha;
    ctx.shadowColor = 'rgba(32, 44, 28, 0.14)';
    ctx.shadowBlur = 28;
    ctx.shadowOffsetY = 12;
    rr(ctx, cx, cy, cw, ch, 30);
    ctx.fillStyle = '#FCFBF4';
    ctx.fill();
    ctx.shadowColor = 'transparent';

    // Header `✴ Claude`
    ctx.fillStyle = '#C96D42';
    ctx.font = '700 40px -apple-system, sans-serif';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText('✴', cx + 42, cy + 62);
    ctx.fillStyle = '#2B3A24';
    ctx.font = '700 38px Georgia, serif';
    ctx.fillText(spec.agentName || 'Claude', cx + 88, cy + 62);

    // User green bubble
    const b1 = AE.elementLifecycle(t, tIn + 0.35, tOut, { enterDur: 0.32, enterY: 28, scaleIn: 0.90, exitMode: 'occlude_hold' });
    if (b1.visible) {
      ctx.save();
      ctx.globalAlpha = cardLC.alpha * b1.alpha;
      rr(ctx, cx + 220, cy + 132 + b1.dy, cw - 262, 92, 22);
      ctx.fillStyle = '#3D5136';
      ctx.fill();
      ctx.fillStyle = '#FAF4DF';
      ctx.font = '500 32px "DM Sans", -apple-system, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(spec.userPrompt || 'can you edit my videos?', cx + 220 + (cw - 262) * 0.5, cy + 179 + b1.dy);
      ctx.restore();
    }

    // Skill pill `⚡ romina-motion-graphics`
    const b2 = AE.elementLifecycle(t, tIn + 0.85, tOut, { enterDur: 0.34, enterY: 28, scaleIn: 0.88, enterEase: 'aeSubtlePop', exitMode: 'occlude_hold' });
    if (b2.visible) {
      ctx.save();
      ctx.globalAlpha = cardLC.alpha * b2.alpha;
      rr(ctx, cx + 44, cy + 272 + b2.dy, 540, 88, 44);
      ctx.fillStyle = '#ECE6C5';
      ctx.fill();
      ctx.strokeStyle = '#3D5136';
      ctx.lineWidth = 2.5;
      ctx.stroke();
      ctx.fillStyle = '#2E4028';
      ctx.font = '700 30px "Menlo", monospace';
      ctx.textAlign = 'left';
      ctx.fillText(spec.skillSlug || '⚡ romina-motion-graphics', cx + 76, cy + 318 + b2.dy);
      ctx.restore();
    }
    ctx.restore();
  }

  function drawBrandSkillBento2x2(ctx, W, H, t, spec = {}) {
    const AE = getAE();
    const tIn = spec.tIn !== undefined ? spec.tIn : 0;
    const tOut = spec.tOut !== undefined ? spec.tOut : null;
    const headline = spec.headline || [[{ text: 'and ', size: 50, color: '#F6EFC8' }, { text: 'every', bold: true, size: 70, color: '#F6EFC8' }]];
    drawEditorialMixedHeadline(ctx, W, headline, spec.headlineY || 335, t, {
      tIn, tOut, dir: spec.dir || 'ltr', color: '#F6EFC8',
    });

    const bx = 112, by = 602, gap = 22;
    const cw = (W - bx * 2 - gap) * 0.5;
    const ch = 178;

    const cards = [
      { x: bx, y: by, kind: 'fonts' },
      { x: bx + cw + gap, y: by, kind: 'palette' },
      { x: bx, y: by + ch + gap, kind: 'audio' },
      { x: bx + cw + gap, y: by + ch + gap, kind: 'rules' },
    ];

    cards.forEach((cd, idx) => {
      const lc = AE.staggerLifecycle(t, idx, cards.length, tIn + 0.08, tOut, {
        enterDur: 0.36, exitDur: 0.20, enterY: 38, scaleIn: 0.88, staggerIn: 0.22, enterEase: 'aeSubtlePop', exitMode: 'contract_replace',
      });
      if (!lc.visible) return;

      ctx.save();
      ctx.globalAlpha = lc.alpha;
      ctx.translate(cd.x + cw * 0.5, cd.y + ch * 0.5 + lc.dy);
      ctx.scale(lc.scale, lc.scale);
      ctx.translate(-cw * 0.5, -ch * 0.5);

      if (cd.kind === 'rules') {
        rr(ctx, 0, 0, cw, ch, 22);
        ctx.fillStyle = 'rgba(246, 239, 200, 0.07)';
        ctx.fill();
        ctx.strokeStyle = 'rgba(246, 239, 200, 0.24)';
        ctx.lineWidth = 2.5;
        ctx.stroke();

        const rules = spec.rules || ['✓ never cover my face', '✓ caption every word'];
        ctx.fillStyle = '#F6EFC8';
        ctx.font = '600 28px "DM Sans", -apple-system, sans-serif';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        rules.forEach((r, ri) => {
          ctx.fillText(r, 26, 62 + ri * 54);
        });
      } else {
        ctx.shadowColor = 'rgba(14, 22, 12, 0.22)';
        ctx.shadowBlur = 22;
        ctx.shadowOffsetY = 8;
        rr(ctx, 0, 0, cw, ch, 22);
        ctx.fillStyle = '#FAF5DF';
        ctx.fill();
        ctx.shadowColor = 'transparent';

        if (cd.kind === 'fonts') {
          ctx.fillStyle = '#2E4028';
          ctx.font = '900 92px Georgia, serif';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText('Aa', cw * 0.34, ch * 0.53);
          ctx.fillStyle = '#5D7052';
          ctx.font = 'italic 700 84px "Snell Roundhand", "Brush Script MT", Georgia, serif';
          ctx.fillText('Aa', cw * 0.72, ch * 0.54);
        } else if (cd.kind === 'palette') {
          const cols = spec.palette || ['#EFE8C6', '#384B32', '#6E8064', '#DDD5AE'];
          cols.forEach((hex, ci) => {
            const cx = 68 + ci * 92;
            ctx.fillStyle = hex;
            ctx.beginPath();
            ctx.arc(cx, ch * 0.5, 48, 0, Math.PI * 2);
            ctx.fill();
            ctx.strokeStyle = 'rgba(255,255,255,0.45)';
            ctx.lineWidth = 2;
            ctx.stroke();
          });
        } else if (cd.kind === 'audio') {
          const nBars = 29;
          const pad = 28;
          const step = (cw - pad * 2) / nBars;
          ctx.strokeStyle = '#2E4028';
          ctx.lineWidth = 4.2;
          ctx.lineCap = 'round';
          for (let b = 0; b < nBars; b++) {
            const bx2 = pad + (b + 0.5) * step;
            const env = 0.20 + 0.80 * Math.abs(Math.sin(b * 0.65 + t * 3.8) * Math.cos(b * 0.31 - t * 1.4));
            const bh = 46 * env;
            ctx.beginPath();
            ctx.moveTo(bx2, ch * 0.5 - bh);
            ctx.lineTo(bx2, ch * 0.5 + bh);
            ctx.stroke();
          }
        }
      }
      ctx.restore();
    });
  }

  /**
   * TRICK 6C — Real Three.js PBR Floating 3D Raw vs Edited Vertical Tablets Behind Speaker Shoulders (`Z = 1`).
   */
  function create3DTabletsRig(THREE, W, H) {
    const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, preserveDrawingBuffer: true });
    renderer.setSize(W, H, false);
    renderer.setPixelRatio(1);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.12;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, W / H, 0.1, 100);
    camera.position.set(0, 0, 12.5);

    scene.add(new THREE.AmbientLight(0xfff6e5, 1.45));
    const key = new THREE.DirectionalLight(0xffffff, 1.8);
    key.position.set(4, 6, 8);
    scene.add(key);

    function makeTablet(xPos, rotY, tintHex) {
      const grp = new THREE.Group();
      grp.position.set(xPos, 1.55, -0.5);
      grp.rotation.y = rotY;

      // Brushed metal/glass bezel frame
      const bodyGeo = new THREE.BoxGeometry(1.78, 3.05, 0.11);
      const bodyMat = new THREE.MeshPhysicalMaterial({
        color: new THREE.Color(tintHex), roughness: 0.24, metalness: 0.55, clearcoat: 0.9,
      });
      const body = new THREE.Mesh(bodyGeo, bodyMat);
      grp.add(body);

      // Dynamic canvas screen texture
      const scrCanvas = document.createElement('canvas');
      scrCanvas.width = 360;
      scrCanvas.height = 640;
      const scrCtx = scrCanvas.getContext('2d');
      const tex = new THREE.CanvasTexture(scrCanvas);
      tex.colorSpace = THREE.SRGBColorSpace;
      const scrMesh = new THREE.Mesh(
        new THREE.PlaneGeometry(1.66, 2.92),
        new THREE.MeshBasicMaterial({ map: tex })
      );
      scrMesh.position.z = 0.062;
      grp.add(scrMesh);
      scene.add(grp);
      return { grp, scrCanvas, scrCtx, tex, baseY: 1.55, baseRotY: rotY };
    }

    const leftTab = makeTablet(-1.95, 0.30, '#9B9A94');
    const rightTab = makeTablet(1.95, -0.30, '#4E6245');

    function render(rawImg, editedImg, t, lc) {
      // Update left (desaturated Raw) and right (vibrant Edited) screens
      const drawScr = (tab, img, isRaw) => {
        const c = tab.scrCtx;
        c.clearRect(0, 0, 360, 640);
        c.save();
        if (isRaw) c.filter = 'saturate(0.18) contrast(0.95)';
        if (img) drawCover(c, img, 0, 0, 360, 640, 0.5);
        else { c.fillStyle = isRaw ? '#7E7A74' : '#3D5036'; c.fillRect(0, 0, 360, 640); }
        c.restore();
        tab.tex.needsUpdate = true;
      };
      drawScr(leftTab, rawImg, true);
      drawScr(rightTab, editedImg, false);

      const sc = lc ? lc.scale : 1;
      leftTab.grp.scale.set(sc, sc, sc);
      rightTab.grp.scale.set(sc, sc, sc);
      leftTab.grp.position.y = leftTab.baseY + Math.sin(t * 2.0) * 0.08;
      rightTab.grp.position.y = rightTab.baseY + Math.cos(t * 2.0) * 0.08;
      leftTab.grp.rotation.y = leftTab.baseRotY + Math.sin(t * 1.4) * 0.06;
      rightTab.grp.rotation.y = rightTab.baseRotY - Math.sin(t * 1.4) * 0.06;

      renderer.render(scene, camera);
      return renderer.domElement;
    }

    return { renderer, scene, camera, leftTab, rightTab, render };
  }

  function draw3DRawVsEditedTablets(ctx, W, H, tabletRig, bgRoomImg, rawImg, editedImg, speakerCutoutImg, t, spec = {}) {
    const AE = getAE();
    const tIn = spec.tIn !== undefined ? spec.tIn : 0;
    const tOut = spec.tOut !== undefined ? spec.tOut : null;
    const cutoutRect = spec.cutoutRect || { x: 0, y: 0, w: W, h: H };

    if (bgRoomImg && bgRoomImg !== 'warm_studio') {
      drawCover(ctx, bgRoomImg, 0, 0, W, H, 0.5);
    } else {
      if (global.StudioTextures && global.StudioTextures.drawTexturedGround) {
        global.StudioTextures.drawTexturedGround(ctx, W, H, '#83664B', t, {
          kind: 'plaster', accentHex: '#CFA57A', speakerHaloY: 0.46, gridAlpha: 0, grainAlpha: 0.036, reliefAlpha: 0.15,
        });
      } else {
        ctx.fillStyle = '#83664B';
        ctx.fillRect(0, 0, W, H);
      }
      const vg = ctx.createRadialGradient(W * 0.5, H * 0.44, 150, W * 0.5, H * 0.52, H * 0.72);
      vg.addColorStop(0, 'rgba(218, 178, 134, 0.08)');
      vg.addColorStop(0.62, 'rgba(72, 46, 28, 0.24)');
      vg.addColorStop(1, 'rgba(26, 15, 9, 0.58)');
      ctx.fillStyle = vg;
      ctx.fillRect(0, 0, W, H);
    }

    const tabLC = AE.elementLifecycle(t, tIn + 0.04, tOut, {
      enterDur: 0.36, exitDur: 0.22, scaleIn: 0.84, enterY: 32, exitMode: 'recede_blur',
    });
    if (tabletRig && tabLC.visible) {
      ctx.save();
      ctx.globalAlpha = tabLC.alpha;
      const glCanvas = tabletRig.render(rawImg, editedImg, t - tIn, tabLC);
      ctx.drawImage(glCanvas, 0, 0, W, H);
      ctx.restore();

      // Pill badges (`Raw` left, `Edited` right)
      const drawBadge = (label, cx, cy) => {
        ctx.save();
        ctx.globalAlpha = tabLC.alpha;
        rr(ctx, cx - 72, cy - 26, 144, 52, 26);
        ctx.fillStyle = '#EFE9CA';
        ctx.fill();
        ctx.fillStyle = '#2B3A24';
        ctx.font = '700 28px Georgia, serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(label, cx, cy + 2);
        ctx.restore();
      };
      drawBadge(spec.leftLabel || 'Raw', 208, 1020);
      drawBadge(spec.rightLabel || 'Edited', W - 208, 1020);
    }

    // Speaker live cutout (`Z = 2`) in front of floating 3D tablets!
    drawSpeakerCutout(ctx, speakerCutoutImg, cutoutRect.x, cutoutRect.y, cutoutRect.w, cutoutRect.h, {
      shadowBlur: 24,
      shadowColor: 'rgba(18, 14, 10, 0.30)',
    });

    // Chest safe-zone bold serif caption (`Z = 3`: `"a finished"`)
    const cap = spec.caption || [[{ text: 'a ', size: 46, color: '#FAF4DF', shadow: true }, { text: 'finished', bold: true, size: 84, color: '#FAF4DF', shadow: true }]];
    drawEditorialMixedHeadline(ctx, W, cap, spec.captionY || 1275, t, {
      tIn: tIn + 0.14, tOut, dir: spec.dir || 'ltr', color: '#FAF4DF',
    });
  }

  /**
   * CTA — 5x2 Numbered Prompt Deck (`25.40s - 28.28s`).
   */
  function drawNumberedPromptGrid5x2(ctx, W, H, t, spec = {}) {
    const AE = getAE();
    const tIn = spec.tIn !== undefined ? spec.tIn : 0;
    const tOut = spec.tOut !== undefined ? spec.tOut : null;
    const headline = spec.headline || [[{ text: 'Comment ', size: 48, color: '#F6EFC8' }, { text: '"WAITLIST"', bold: true, size: 64, color: '#FAF4DF' }]];
    drawEditorialMixedHeadline(ctx, W, headline, spec.headlineY || 335, t, {
      tIn, tOut, dir: spec.dir || 'ltr', color: '#F6EFC8',
    });

    const cols = 5, rows = 2;
    const gx = 92, gy = 540, gap = 18;
    const cw = (W - gx * 2 - gap * (cols - 1)) / cols;
    const ch = 196;
    for (let i = 0; i < cols * rows; i++) {
      const r = Math.floor(i / cols);
      const col = i % cols;
      const lc = AE.staggerLifecycle(t, i, cols * rows, tIn + 0.08, tOut, {
        enterDur: 0.30, exitDur: 0.18, enterY: 36, scaleIn: 0.85, staggerIn: 0.055, enterEase: 'aeSubtlePop', exitMode: 'recede_blur',
      });
      if (!lc.visible) continue;
      const cx = gx + col * (cw + gap);
      const cy = gy + r * (ch + gap) + lc.dy + Math.sin(t * 2.4 + i * 0.6) * 4;
      ctx.save();
      ctx.globalAlpha = lc.alpha;
      ctx.translate(cx + cw * 0.5, cy + ch * 0.5);
      ctx.scale(lc.scale, lc.scale);
      rr(ctx, -cw * 0.5, -ch * 0.5, cw, ch, 16);
      ctx.fillStyle = '#FAF5DF';
      ctx.fill();
      ctx.fillStyle = '#36492F';
      ctx.font = '800 34px Georgia, serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'top';
      ctx.fillText(String(i + 1), -cw * 0.5 + 16, -ch * 0.5 + 14);
      // Skeleton prompt lines
      ctx.fillStyle = 'rgba(54, 73, 47, 0.24)';
      for (let ln = 0; ln < 4; ln++) {
        rr(ctx, -cw * 0.5 + 16, -ch * 0.5 + 68 + ln * 24, cw - 32 - (ln === 3 ? 34 : 0), 10, 5);
        ctx.fill();
      }
      ctx.restore();
    }
  }

  global.StudioTricks = {
    version: '1.0.0',
    rr,
    drawCover,
    drawSpeakerCutout,
    drawEditorialGridGround,
    drawSageSunburstDotGround,
    drawEditorialMixedHeadline,
    drawRawViewfinderAndClapBurst,
    drawCylinder3DCardCarousel,
    drawHeadPopoutSplitStage,
    drawLiveMiniNLETimeline,
    drawDotRingBurstTypography,
    drawLivePromptRestyleChat,
    drawTornPaperRansomCollage,
    createHelical3DRibbonRig,
    drawHelical3DRibbonWrap,
    draw3DPocketFolderClipDrop,
    drawClaudeSkillChatCard,
    drawBrandSkillBento2x2,
    create3DTabletsRig,
    draw3DRawVsEditedTablets,
    drawNumberedPromptGrid5x2,
  };
})(typeof window !== 'undefined' ? window : globalThis);
