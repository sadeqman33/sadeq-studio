/**
 * Sadeq Studio — Editorial Bento, Graph-Grid & Head-Breakout PIP Kit (`editorial_bento_kit.js`).
 *
 * Implements the 10 single-camera editorial motion macros + 2 tactile surface helpers for
 * `custom-editorial-bento-pip`, built strictly on:
 *   - `ae_motion_kit.js` v2.2.0 (3-phase `elementLifecycle` / `staggerLifecycle` / Easy-In-Out S-curves)
 *   - `studio_textures.js` (`drawEditorialDotSurface` + `drawGraphPaperSurface` — zero flat RGB fills)
 *   - Cursive-intact whole-word Arabic RTL (`dir: 'rtl'`) and Editorial Serif LTR (`dir: 'ltr'`)
 *   - Zero circular `ctx.arc` head-halo wipes (use `AEMotion.curtainWipeTransition` / `softWashCurtain`)
 */
(function (global) {
  'use strict';

  function getAE() {
    if (global.AEMotion) return global.AEMotion;
    const clamp = (x, a, b) => (x < a ? a : (x > b ? b : x));
    const lerp = (a, b, u) => a + (b - a) * u;
    const smooth = (u) => {
      const c = clamp(u, 0, 1);
      return c * c * (3 - 2 * c);
    };
    const elementLifecycle = (t, tIn, tOut, opts = {}) => {
      const enterDur = opts.enterDur != null ? opts.enterDur : 0.32;
      const exitDur = opts.exitDur != null ? opts.exitDur : 0.20;
      if (t < tIn) {
        return { visible: false, phase: 'before', alpha: 0, dx: opts.enterX || 0, dy: opts.enterY || 0, scale: opts.scaleIn || 0.94, rotRad: 0, blurPx: 0, clipProgress: 0, enterProgress: 0, exitProgress: 0 };
      }
      if (tOut != null && t > tOut + exitDur) {
        return { visible: false, phase: 'after', alpha: 0, dx: opts.exitX || 0, dy: opts.exitY || 0, scale: 0.94, rotRad: 0, blurPx: 0, clipProgress: 0, enterProgress: 1, exitProgress: 1 };
      }
      const ep = smooth((t - tIn) / Math.max(0.01, enterDur));
      let xp = 0;
      let phase = ep < 1 ? 'enter' : 'hold';
      if (tOut != null && t >= tOut) {
        xp = smooth((t - tOut) / Math.max(0.01, exitDur));
        phase = 'exit';
      }
      const alpha = ep * (1 - xp);
      const dx = lerp(opts.enterX || 0, 0, ep) + lerp(0, opts.exitX || 0, xp);
      const dy = lerp(opts.enterY || 0, 0, ep) + lerp(0, opts.exitY || 0, xp);
      const scale = lerp(opts.scaleIn != null ? opts.scaleIn : 0.94, 1, ep) * lerp(1, 0.95, xp);
      const blurPx = lerp(opts.blurIn || 0, 0, ep) + lerp(0, opts.exitMode === 'recede_blur' ? 8 : 0, xp);
      const clipProgress = ep * (1 - xp);
      return { visible: alpha > 0.002, phase, alpha, dx, dy, scale, rotRad: 0, blurPx, clipProgress, enterProgress: ep, exitProgress: xp };
    };
    return {
      clamp,
      lerp,
      EASE: {
        aeSnappy: smooth,
        aeSilk: smooth,
        aeEasy: smooth,
        aeWhipIn: smooth,
        aeGentleExit: smooth,
        aeSubtlePop: smooth,
        linear: (u) => clamp(u, 0, 1),
      },
      elementLifecycle,
      staggerLifecycle: (t, idx, cnt, tIn, tOut, opts = {}) => {
        const stIn = opts.staggerIn != null ? opts.staggerIn : 0.05;
        const stOut = opts.staggerOut != null ? opts.staggerOut : 0.038;
        const outOrder = opts.exitOrder === 'reverse' ? (cnt - 1 - idx) : idx;
        return elementLifecycle(t, tIn + idx * stIn, tOut != null ? tOut + outOrder * stOut : null, opts);
      },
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

  function drawCover(ctx, img, x, y, w, h, focusY = 0.35) {
    if (!img || !img.width || !img.height) return;
    const ir = img.width / img.height;
    const br = w / h;
    let dw, dh, dx, dy;
    if (ir > br) {
      dh = h;
      dw = h * ir;
      dx = x - (dw - w) * 0.5;
      dy = y;
    } else {
      dw = w;
      dh = w / ir;
      dx = x;
      dy = y - (dh - h) * focusY;
    }
    ctx.drawImage(img, dx, dy, dw, dh);
  }

  function fontSpec(weight, size, family, italic = false) {
    const style = italic ? 'italic ' : '';
    return `${style}${weight} ${Math.round(size)}px "${family}", "Alexandria", "IBM Plex Sans Arabic", Georgia, serif`;
  }

  /**
   * 0A. Tactile Forest-Sage Micro-Dot Matrix Surface (`#46583F`).
   */
  function drawEditorialDotSurface(ctx, W, H, baseHex = '#46583F', t = 0, opts = {}) {
    if (global.StudioTextures && typeof global.StudioTextures.drawEditorialDotSurface === 'function') {
      return global.StudioTextures.drawEditorialDotSurface(ctx, W, H, baseHex, t, opts);
    }
    ctx.save();
    ctx.fillStyle = baseHex;
    ctx.fillRect(0, 0, W, H);
    const step = Math.max(12, opts.dotStep || 28);
    const rad = opts.dotRadius || 1.35;
    ctx.fillStyle = opts.dotColor || 'rgba(249, 242, 203, 0.17)';
    ctx.beginPath();
    for (let y = step * 0.5; y < H; y += step) {
      for (let x = step * 0.5; x < W; x += step) {
        ctx.moveTo(x + rad, y);
        ctx.arc(x, y, rad, 0, Math.PI * 2);
      }
    }
    ctx.fill();
    ctx.restore();
  }

  /**
   * 0B. Tactile Butter-Cream Engineering Graph-Paper Surface (`#F9F2CB`).
   */
  function drawGraphPaperSurface(ctx, W, H, baseHex = '#F9F2CB', t = 0, opts = {}) {
    if (global.StudioTextures && typeof global.StudioTextures.drawGraphPaperSurface === 'function') {
      return global.StudioTextures.drawGraphPaperSurface(ctx, W, H, baseHex, t, opts);
    }
    ctx.save();
    ctx.fillStyle = baseHex;
    ctx.fillRect(0, 0, W, H);
    const step = Math.max(14, opts.minorStep || 36);
    const maj = Math.max(2, opts.majorEvery || 4);
    ctx.strokeStyle = opts.lineColor || 'rgba(70, 88, 63, 0.11)';
    ctx.lineWidth = 0.85;
    ctx.beginPath();
    for (let x = 0; x < W; x += step) { ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, H); }
    for (let y = 0; y < H; y += step) { ctx.moveTo(0, y + 0.5); ctx.lineTo(W, y + 0.5); }
    ctx.stroke();
    ctx.strokeStyle = opts.majorColor || 'rgba(70, 88, 63, 0.21)';
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    for (let x = 0; x < W; x += step * maj) { ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, H); }
    for (let y = 0; y < H; y += step * maj) { ctx.moveTo(0, y + 0.5); ctx.lineTo(W, y + 0.5); }
    ctx.stroke();
    ctx.restore();
  }

  /**
   * 1. Head-Breakout Rounded Bottom PIP (`y ≈ 58%..100%`, frees upper 58% infographic canvas).
   * Clips the speaker's lower torso inside the rounded card while letting the head crown
   * break cleanly `breakoutPx` above the card's top border for unmistakable Z-depth.
   */
  function drawBreakoutBottomPip(ctx, rawBgImg, speakerCutoutImg, x, y, w, h, t, opts = {}) {
    const AE = getAE();
    const tIn = opts.tIn != null ? opts.tIn : 0;
    const tOut = opts.tOut != null ? opts.tOut : null;
    const lc = AE.elementLifecycle(t, tIn, tOut, {
      enterDur: 0.34,
      exitDur: 0.20,
      enterY: 72,
      exitY: 56,
      scaleIn: 0.96,
      exitMode: opts.exitMode || 'whip_off',
    });
    if (!lc.visible) return;

    const radius = opts.radius != null ? opts.radius : 34;
    const breakoutPx = opts.breakoutPx != null ? opts.breakoutPx : 68;
    const bgHex = opts.bgHex || '#B07E5D';
    const borderColor = opts.borderColor || 'rgba(255, 248, 232, 0.38)';
    const driftY = Math.sin(t * 1.4) * 2.5;
    const rx = x + lc.dx;
    const ry = y + lc.dy + driftY;

    ctx.save();
    ctx.globalAlpha = lc.alpha;

    // Soft architectural elevation shadow
    ctx.save();
    ctx.shadowColor = 'rgba(22, 28, 18, 0.26)';
    ctx.shadowBlur = 34;
    ctx.shadowOffsetY = 12;
    rr(ctx, rx, ry, w, h, radius);
    ctx.fillStyle = bgHex;
    ctx.fill();
    ctx.restore();

    // Clipped rounded PIP interior (warm room plate + lower torso)
    ctx.save();
    rr(ctx, rx, ry, w, h, radius);
    ctx.clip();
    if (rawBgImg && rawBgImg.width) {
      drawCover(ctx, rawBgImg, rx, ry, w, h, opts.focusY != null ? opts.focusY : 0.22);
    } else {
      const grad = ctx.createLinearGradient(rx, ry, rx, ry + h);
      grad.addColorStop(0, bgHex);
      grad.addColorStop(1, '#84593E');
      ctx.fillStyle = grad;
      ctx.fillRect(rx, ry, w, h);
    }
    if (speakerCutoutImg && speakerCutoutImg.width) {
      drawCover(ctx, speakerCutoutImg, rx, ry - breakoutPx, w, h + breakoutPx, 0.08);
    }
    ctx.restore();

    // Crisp card border hairline
    rr(ctx, rx + 1, ry + 1, w - 2, h - 2, radius);
    ctx.lineWidth = 2;
    ctx.strokeStyle = borderColor;
    ctx.stroke();

    // Head-Breakout pass: draw ONLY the top slice (above `ry + 4px`) unclipped over the card rim!
    if (speakerCutoutImg && speakerCutoutImg.width) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(rx - 40, ry - breakoutPx - 24, w + 80, breakoutPx + 30);
      ctx.clip();
      ctx.shadowColor = 'rgba(18, 22, 16, 0.18)';
      ctx.shadowBlur = 16;
      ctx.shadowOffsetY = 6;
      drawCover(ctx, speakerCutoutImg, rx, ry - breakoutPx, w, h + breakoutPx, 0.08);
      ctx.restore();
    }

    ctx.restore();
  }

  /**
   * 2. Radial Shoulder Card Fan Arc (`Z = 1` behind live talking speaker cutout).
   */
  function drawShoulderCardFan(ctx, cards, cx, shoulderY, t, opts = {}) {
    const AE = getAE();
    const items = Array.isArray(cards) && cards.length
      ? cards
      : Array.from({ length: 8 }, (_, i) => ({ tag: `0${i + 1}`, bg: i % 2 === 0 ? '#46583F' : '#F9F2CB' }));
    const count = items.length;
    const tIn = opts.tIn != null ? opts.tIn : 0;
    const tOut = opts.tOut != null ? opts.tOut : null;
    const fanRadius = opts.radius || 320;
    const cardW = opts.cardW || 168;
    const cardH = opts.cardH || 236;
    const spreadRad = opts.spreadRad || 1.72;
    const rtl = opts.dir === 'rtl';

    ctx.save();
    for (let i = 0; i < count; i++) {
      const idx = rtl ? (count - 1 - i) : i;
      const card = items[i];
      const lc = AE.staggerLifecycle(t, idx, count, tIn, tOut, {
        enterDur: 0.30,
        exitDur: 0.18,
        staggerIn: 0.042,
        staggerOut: 0.032,
        scaleIn: 0.72,
        enterY: 42,
        exitMode: 'recede_blur',
      });
      if (!lc.visible) continue;

      const frac = count === 1 ? 0 : (i / (count - 1)) * 2 - 1;
      const angle = frac * (spreadRad * 0.5);
      const px = cx + Math.sin(angle) * fanRadius + lc.dx;
      const py = shoulderY - Math.cos(angle) * (fanRadius * 0.56) + lc.dy + Math.sin(t * 2.1 + i * 0.7) * 4;

      ctx.save();
      ctx.globalAlpha = lc.alpha;
      ctx.translate(px, py);
      ctx.rotate(angle * 0.65);
      ctx.scale(lc.scale, lc.scale);

      ctx.shadowColor = 'rgba(20, 26, 16, 0.24)';
      ctx.shadowBlur = 22;
      ctx.shadowOffsetY = 10;
      rr(ctx, -cardW * 0.5, -cardH * 0.5, cardW, cardH, 16);
      ctx.fillStyle = card.bg || '#FAF5DF';
      ctx.fill();
      ctx.shadowColor = 'transparent';

      if (card.image && card.image.width) {
        ctx.save();
        rr(ctx, -cardW * 0.5 + 8, -cardH * 0.5 + 8, cardW - 16, cardH - 16, 11);
        ctx.clip();
        drawCover(ctx, card.image, -cardW * 0.5 + 8, -cardH * 0.5 + 8, cardW - 16, cardH - 16, 0.25);
        ctx.restore();
      } else {
        // Editorial mini-reel layout bars
        const isDarkCard = (card.bg || '').toLowerCase() === '#46583f';
        ctx.fillStyle = isDarkCard ? '#F9F2CB' : '#36492F';
        ctx.font = fontSpec(800, 24, opts.fontFamily || 'IBM Plex Sans Arabic');
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(card.tag || `0${i + 1}`, 0, -cardH * 0.26);
        ctx.fillStyle = isDarkCard ? 'rgba(249,242,203,0.30)' : 'rgba(54,73,47,0.22)';
        rr(ctx, -cardW * 0.34, -12, cardW * 0.68, 12, 6); ctx.fill();
        rr(ctx, -cardW * 0.26, 12, cardW * 0.52, 10, 5); ctx.fill();
      }

      rr(ctx, -cardW * 0.5, -cardH * 0.5, cardW, cardH, 16);
      ctx.lineWidth = 2;
      ctx.strokeStyle = 'rgba(255, 253, 244, 0.72)';
      ctx.stroke();
      ctx.restore();
    }
    ctx.restore();
  }

  /**
   * 3. 3D Solid Drop-Extruded Display Word -> Calligraphic Climax Word.
   * Preserves cursive Arabic ligatures 100% (whole-word rendering, never split per-letter).
   */
  function drawExtrudedEditorialWord(ctx, text, x, y, t, opts = {}) {
    if (!text) return;
    const AE = getAE();
    const tIn = opts.tIn != null ? opts.tIn : 0;
    const tOut = opts.tOut != null ? opts.tOut : null;
    const lc = AE.elementLifecycle(t, tIn, tOut, {
      enterDur: 0.28,
      exitDur: 0.17,
      enterY: opts.enterY != null ? opts.enterY : 26,
      scaleIn: 0.88,
      exitMode: opts.exitMode || 'mask_retract',
    });
    if (!lc.visible) return;

    const dir = opts.dir || 'rtl';
    const climaxBrush = Boolean(opts.climaxBrush);
    const size = opts.size || (climaxBrush ? 136 : 124);
    const family = climaxBrush
      ? (opts.scriptFamily || (dir === 'rtl' ? 'Amiri' : 'Gilda Display'))
      : (opts.fontFamily || (dir === 'rtl' ? 'IBM Plex Sans Arabic' : 'Georgia'));
    const weight = climaxBrush ? 700 : (opts.weight || 900);
    const faceColor = opts.color || '#FDF9D6';
    const extrudeColor = opts.extrudeColor || '#253120';
    const steps = climaxBrush ? 3 : (opts.extrudeSteps != null ? opts.extrudeSteps : 7);

    ctx.save();
    ctx.globalAlpha = lc.alpha;
    ctx.direction = dir;
    ctx.translate(x + lc.dx, y + lc.dy);
    ctx.scale(lc.scale, lc.scale);
    ctx.font = fontSpec(weight, size, family, climaxBrush && dir === 'ltr');
    ctx.textAlign = opts.align || 'center';
    ctx.textBaseline = 'middle';

    // Stepped solid 3D drop extrusion
    ctx.fillStyle = extrudeColor;
    for (let s = steps; s >= 1; s--) {
      ctx.fillText(text, s * 1.15, s * 1.45);
    }

    // Crisp luminous face fill
    ctx.fillStyle = faceColor;
    ctx.fillText(text, 0, 0);

    // Optional calligraphic brush underline sweep on climax word
    if (climaxBrush) {
      const m = ctx.measureText(text);
      const uw = Math.max(140, (m.width || 240) * 0.88) * lc.enterProgress;
      ctx.strokeStyle = opts.underlineColor || '#46583F';
      ctx.lineWidth = 6;
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(dir === 'rtl' ? uw * 0.5 : -uw * 0.5, size * 0.44);
      ctx.quadraticCurveTo(0, size * 0.52, dir === 'rtl' ? -uw * 0.5 : uw * 0.5, size * 0.42);
      ctx.stroke();
    }
    ctx.restore();
  }

  /**
   * 4. 16-Node Radial Team Ring Infographic (e.g. "team of editors" / "فريق مونتاج كامل").
   */
  function drawRadialTeamRing(ctx, centerLabel, nodeCount, cx, cy, radius, t, opts = {}) {
    const AE = getAE();
    const count = Math.max(4, Math.min(24, nodeCount || 16));
    const tIn = opts.tIn != null ? opts.tIn : 0;
    const tOut = opts.tOut != null ? opts.tOut : null;
    const baseLc = AE.elementLifecycle(t, tIn, tOut, {
      enterDur: 0.32,
      exitDur: 0.18,
      scaleIn: 0.84,
      exitMode: 'recede_blur',
    });
    if (!baseLc.visible) return;

    const ringColor = opts.ringColor || 'rgba(70, 88, 63, 0.36)';
    const badgeColor = opts.badgeColor || '#46583F';
    const textColor = opts.textColor || '#FDF9D6';
    const innerR = radius * 0.46;

    ctx.save();
    ctx.globalAlpha = baseLc.alpha;
    ctx.translate(cx, cy);
    ctx.scale(baseLc.scale, baseLc.scale);

    // Outer & inner concentric hairline orbits
    ctx.strokeStyle = ringColor;
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(0, 0, radius + 34, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.arc(0, 0, innerR + 18, 0, Math.PI * 2); ctx.stroke();

    // Central forest-sage emblem circle
    ctx.fillStyle = badgeColor;
    ctx.beginPath(); ctx.arc(0, 0, innerR, 0, Math.PI * 2); ctx.fill();

    ctx.direction = opts.dir || 'rtl';
    ctx.fillStyle = textColor;
    ctx.font = fontSpec(700, innerR * 0.46, opts.fontFamily || 'Amiri', opts.dir === 'ltr');
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(centerLabel || 'ريل', 0, 2);

    // Clockwise sequential person-silhouette nodes
    for (let i = 0; i < count; i++) {
      const nlc = AE.staggerLifecycle(t, i, count, tIn + 0.18, tOut, {
        enterDur: 0.22,
        exitDur: 0.14,
        staggerIn: 0.048,
        staggerOut: 0.02,
        scaleIn: 0.2,
        exitMode: 'contract_replace',
      });
      if (!nlc.visible) continue;
      const a = -Math.PI * 0.5 + (i / count) * Math.PI * 2;
      const nx = Math.cos(a) * radius;
      const ny = Math.sin(a) * radius;

      ctx.save();
      ctx.globalAlpha = baseLc.alpha * nlc.alpha;
      ctx.translate(nx, ny);
      ctx.scale(nlc.scale, nlc.scale);
      ctx.fillStyle = badgeColor;
      // Head circle
      ctx.beginPath(); ctx.arc(0, -8, 6.5, 0, Math.PI * 2); ctx.fill();
      // Shoulders arc
      ctx.beginPath(); ctx.arc(0, 12, 12.5, Math.PI, Math.PI * 2); ctx.fill();
      ctx.restore();
    }

    ctx.restore();
  }

  /**
   * 5. -18° Diagonal Kinetic Typography Wallpaper (`Z = 1` behind full speaker cutout).
   */
  function drawDiagonalKineticWallpaper(ctx, phrases, W, H, t, opts = {}) {
    const AE = getAE();
    const tIn = opts.tIn != null ? opts.tIn : 0;
    const tOut = opts.tOut != null ? opts.tOut : null;
    const lc = AE.elementLifecycle(t, tIn, tOut, {
      enterDur: 0.34,
      exitDur: 0.20,
      scaleIn: 1.04,
      exitMode: 'recede_blur',
    });
    if (!lc.visible) return;

    const lines = Array.isArray(phrases) && phrases.length
      ? phrases
      : ['نفس القالب · نفس الخط · نفس المونتاج', 'SAME CUT · SAME FONT · SAME EDIT'];
    const angleRad = ((opts.angleDeg != null ? opts.angleDeg : -18) * Math.PI) / 180;
    const fontSize = opts.fontSize || 88;
    const rowStep = opts.rowStep || 106;
    const speed = opts.speedPxPerSec || 52;
    const inkColor = opts.inkColor || '#2E3D28';

    ctx.save();
    ctx.globalAlpha = lc.alpha;
    ctx.translate(W * 0.5, H * 0.5);
    ctx.rotate(angleRad);
    ctx.direction = opts.dir || 'rtl';
    ctx.font = fontSpec(900, fontSize, opts.fontFamily || 'IBM Plex Sans Arabic');
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';

    const spanH = H * 1.45;
    let rowIdx = 0;
    for (let ry = -spanH * 0.5; ry <= spanH * 0.5; ry += rowStep) {
      const phrase = lines[rowIdx % lines.length];
      const dirSign = rowIdx % 2 === 0 ? 1 : -1;
      const drift = ((t * speed * dirSign) % 420);
      const rowAlpha = rowIdx % 3 === 0 ? 0.92 : (rowIdx % 3 === 1 ? 0.42 : 0.68);
      ctx.fillStyle = inkColor;
      ctx.globalAlpha = lc.alpha * rowAlpha;
      const tiled = `${phrase}   ${phrase}   ${phrase}`;
      ctx.fillText(tiled, drift, ry);
      rowIdx++;
    }
    ctx.restore();
  }

  /**
   * 6. Giant Watermark Numeral + Horizontal 3D Flip Pill Badge (`step 1` -> `Editing skill`).
   */
  function drawWatermarkStepFlipBadge(ctx, numeralStr, labelA, labelB, cx, cy, t, opts = {}) {
    const AE = getAE();
    const tIn = opts.tIn != null ? opts.tIn : 0;
    const tOut = opts.tOut != null ? opts.tOut : null;
    const flipAt = opts.flipAt != null ? opts.flipAt : (tIn + 0.65);
    const flipDur = opts.flipDur != null ? opts.flipDur : 0.36;
    const lc = AE.elementLifecycle(t, tIn, tOut, {
      enterDur: 0.30,
      exitDur: 0.18,
      enterY: 28,
      scaleIn: 0.90,
      exitMode: 'contract_replace',
    });
    if (!lc.visible) return;

    const uFlip = AE.clamp((t - flipAt) / Math.max(0.05, flipDur), 0, 1);
    const pFlip = AE.EASE.aeSilk(uFlip);
    const flipScaleY = Math.max(0.04, Math.abs(Math.cos(Math.PI * pFlip)));
    const showB = pFlip >= 0.5;

    ctx.save();
    ctx.globalAlpha = lc.alpha;
    ctx.translate(cx, cy + lc.dy);
    ctx.scale(lc.scale, lc.scale);

    // Giant low-opacity architectural numeral watermark
    ctx.fillStyle = opts.watermarkColor || 'rgba(70, 88, 63, 0.24)';
    ctx.font = fontSpec(900, opts.numeralSize || 340, opts.numeralFamily || 'Georgia');
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(String(numeralStr || '1'), 0, 10);

    // Horizontal 3D flipping pill badge bisecting the numeral
    const pw = opts.pillW || 440;
    const ph = opts.pillH || 94;
    ctx.save();
    ctx.scale(1, flipScaleY);
    rr(ctx, -pw * 0.5, -ph * 0.5, pw, ph, 16);
    ctx.fillStyle = opts.pillBg || '#46583F';
    ctx.fill();
    ctx.direction = opts.dir || 'rtl';
    ctx.fillStyle = opts.pillInk || '#FDF9D6';
    ctx.font = fontSpec(700, 44, opts.fontFamily || 'Alexandria');
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(showB ? (labelB || 'مهارة المونتاج') : (labelA || 'الخطوة ١'), 0, 2);
    ctx.restore();

    ctx.restore();
  }

  /**
   * 7. Simulated AI Interview Chat Card (Sparkle header + clip-mask prompt + staggered replies).
   */
  function drawSimulatedChatCard(ctx, headerTitle, messages, x, y, w, h, t, opts = {}) {
    const AE = getAE();
    const tIn = opts.tIn != null ? opts.tIn : 0;
    const tOut = opts.tOut != null ? opts.tOut : null;
    const lc = AE.elementLifecycle(t, tIn, tOut, {
      enterDur: 0.34,
      exitDur: 0.20,
      enterY: 36,
      scaleIn: 0.94,
      exitMode: 'recede_blur',
    });
    if (!lc.visible) return;

    const dir = opts.dir || 'rtl';
    const msgs = Array.isArray(messages) && messages.length
      ? messages
      : [
          { role: 'user', text: 'شنو تحتاج مني حتى تمنتج بذوقي؟', at: tIn + 0.22 },
          { role: 'ai', text: 'يا فيديوهات تحب ستايلها؟', at: tIn + 1.05 },
          { role: 'ai', text: 'وشنو الأشياء اللي مستحيل تسويها؟', at: tIn + 1.75 },
        ];
    const rx = x + lc.dx;
    const ry = y + lc.dy;

    ctx.save();
    ctx.globalAlpha = lc.alpha;

    // Card shell
    rr(ctx, rx, ry, w, h, 22);
    ctx.fillStyle = opts.cardBg || 'rgba(84, 104, 76, 0.86)';
    ctx.fill();
    ctx.lineWidth = 1.6;
    ctx.strokeStyle = opts.borderColor || 'rgba(249, 242, 203, 0.38)';
    ctx.stroke();

    // Header row with sparkle mark
    const hdrY = ry + 48;
    ctx.strokeStyle = 'rgba(249, 242, 203, 0.20)';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(rx + 24, ry + 84); ctx.lineTo(rx + w - 24, ry + 84); ctx.stroke();

    const badgeX = dir === 'rtl' ? rx + w - 46 : rx + 46;
    ctx.fillStyle = '#E69B74';
    ctx.beginPath(); ctx.arc(badgeX, hdrY, 12, 0, Math.PI * 2); ctx.fill();

    ctx.direction = dir;
    ctx.fillStyle = '#FDF9D6';
    ctx.font = fontSpec(700, 30, opts.fontFamily || 'Alexandria');
    ctx.textAlign = dir === 'rtl' ? 'right' : 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(headerTitle || 'Sadeq Studio AI', dir === 'rtl' ? badgeX - 24 : badgeX + 24, hdrY + 1);

    // Chat bubbles
    let curY = ry + 114;
    for (let i = 0; i < msgs.length; i++) {
      const m = msgs[i];
      const mlc = AE.elementLifecycle(t, m.at != null ? m.at : (tIn + 0.25 + i * 0.65), tOut, {
        enterDur: 0.30,
        exitDur: 0.16,
        enterY: 16,
        scaleIn: 0.96,
      });
      if (!mlc.visible) continue;
      const isUser = m.role === 'user';
      const bw = Math.min(w - 76, Math.max(260, (m.text.length * 16) + 72));
      const bh = 66;
      const bx = isUser
        ? (dir === 'rtl' ? rx + 30 : rx + w - 30 - bw)
        : (dir === 'rtl' ? rx + w - 30 - bw : rx + 30);
      const by = curY + mlc.dy;

      ctx.save();
      ctx.globalAlpha = lc.alpha * mlc.alpha;
      rr(ctx, bx, by, bw, bh, 14);
      ctx.fillStyle = isUser ? '#FDF9D6' : 'rgba(54, 71, 48, 0.92)';
      ctx.fill();

      // Cursive-safe clip-mask typing reveal on user bubble
      if (isUser) {
        ctx.beginPath();
        const revealW = bw * mlc.enterProgress;
        const clipX = dir === 'rtl' ? (bx + bw - revealW) : bx;
        ctx.rect(clipX, by, revealW, bh);
        ctx.clip();
      }
      ctx.direction = dir;
      ctx.fillStyle = isUser ? '#253120' : '#FDF9D6';
      ctx.font = fontSpec(600, 26, opts.fontFamily || 'Alexandria');
      ctx.textAlign = dir === 'rtl' ? 'right' : 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(m.text, dir === 'rtl' ? bx + bw - 22 : bx + 22, by + bh * 0.5 + 1);
      ctx.restore();

      curY += bh + 18;
    }

    ctx.restore();
  }

  /**
   * 8. 2x2 Dashed-to-Solid Brand Kit Bento Grid (`Aa` | Swatches | Waveform | `✓` Checklist).
   */
  function drawBentoBrandKit2x2(ctx, x, y, w, h, t, opts = {}) {
    const AE = getAE();
    const tIn = opts.tIn != null ? opts.tIn : 0;
    const tOut = opts.tOut != null ? opts.tOut : null;
    const baseLc = AE.elementLifecycle(t, tIn, tOut, {
      enterDur: 0.30,
      exitDur: 0.18,
      scaleIn: 0.95,
      exitMode: 'recede_blur',
    });
    if (!baseLc.visible) return;

    const dir = opts.dir || 'rtl';
    const gap = opts.gap != null ? opts.gap : 22;
    const cw = (w - gap) * 0.5;
    const ch = (h - gap) * 0.5;
    const cellTimes = opts.cellTimes || [tIn + 0.30, tIn + 0.85, tIn + 1.45, tIn + 2.05];
    const swatches = opts.swatches || ['#FDF9D6', '#46583F', '#2E3D28', '#B7C6AA'];
    const checks = opts.checks || (dir === 'rtl'
      ? ['✓ ستايلك الخاص', '✓ أصواتك وموسيقاك', '✓ بدون قالب جاهز']
      : ['✓ your style', '✓ your sounds', '✓ no template']);

    ctx.save();
    ctx.globalAlpha = baseLc.alpha;

    const positions = [
      [x, y],
      [x + cw + gap, y],
      [x, y + ch + gap],
      [x + cw + gap, y + ch + gap],
    ];

    for (let i = 0; i < 4; i++) {
      const [cx, cy] = positions[i];
      // Dashed placeholder slot
      ctx.save();
      ctx.setLineDash([8, 8]);
      rr(ctx, cx, cy, cw, ch, 20);
      ctx.strokeStyle = 'rgba(249, 242, 203, 0.42)';
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.restore();

      const clc = AE.elementLifecycle(t, cellTimes[i], tOut, {
        enterDur: 0.30,
        exitDur: 0.16,
        scaleIn: 0.88,
        enterY: 16,
        exitMode: 'contract_replace',
      });
      if (!clc.visible) continue;

      ctx.save();
      ctx.globalAlpha = baseLc.alpha * clc.alpha;
      ctx.translate(cx + cw * 0.5, cy + ch * 0.5 + clc.dy);
      ctx.scale(clc.scale, clc.scale);
      ctx.shadowColor = 'rgba(20, 26, 16, 0.22)';
      ctx.shadowBlur = 24;
      ctx.shadowOffsetY = 8;
      rr(ctx, -cw * 0.5, -ch * 0.5, cw, ch, 20);
      ctx.fillStyle = '#FDF9D6';
      ctx.fill();
      ctx.shadowColor = 'transparent';

      if (i === 0) {
        // Cell 0: Typography pair (bold + calligraphic)
        ctx.fillStyle = '#253120';
        ctx.font = fontSpec(900, 62, dir === 'rtl' ? 'IBM Plex Sans Arabic' : 'Georgia');
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(dir === 'rtl' ? 'أب' : 'Aa', -cw * 0.16, 4);
        ctx.fillStyle = '#46583F';
        ctx.font = fontSpec(700, 56, dir === 'rtl' ? 'Amiri' : 'Gilda Display', dir === 'ltr');
        ctx.fillText(dir === 'rtl' ? 'خطك' : 'Aa', cw * 0.18, 4);
      } else if (i === 1) {
        // Cell 1: 4 overlapping brand palette swatches
        const r = Math.min(cw, ch) * 0.24;
        const startX = -r * 1.95;
        for (let s = 0; s < Math.min(4, swatches.length); s++) {
          ctx.beginPath();
          ctx.arc(startX + s * (r * 1.3), 0, r, 0, Math.PI * 2);
          ctx.fillStyle = swatches[s];
          ctx.fill();
          ctx.lineWidth = 2.5;
          ctx.strokeStyle = '#253120';
          ctx.stroke();
        }
      } else if (i === 2) {
        // Cell 2: Animated 19-bar studio audio waveform
        const bars = 19;
        const span = cw * 0.76;
        const step = span / (bars - 1);
        ctx.strokeStyle = '#36492F';
        ctx.lineWidth = 4.5;
        ctx.lineCap = 'round';
        for (let b = 0; b < bars; b++) {
          const env = Math.sin((b / (bars - 1)) * Math.PI);
          const amp = (0.28 + 0.72 * Math.abs(Math.sin(t * 5.2 + b * 0.75))) * env;
          const bh = Math.max(10, ch * 0.56 * amp);
          const bx = -span * 0.5 + b * step;
          ctx.beginPath();
          ctx.moveTo(bx, -bh * 0.5);
          ctx.lineTo(bx, bh * 0.5);
          ctx.stroke();
        }
      } else {
        // Cell 3: 3-row custom checklist
        ctx.direction = dir;
        ctx.fillStyle = '#253120';
        ctx.font = fontSpec(700, 24, opts.fontFamily || 'Alexandria');
        ctx.textAlign = dir === 'rtl' ? 'right' : 'left';
        ctx.textBaseline = 'middle';
        const tx = dir === 'rtl' ? cw * 0.38 : -cw * 0.38;
        for (let r = 0; r < Math.min(3, checks.length); r++) {
          ctx.fillText(checks[r], tx, -34 + r * 34);
        }
      }
      ctx.restore();
    }

    // Center lightning / studio hub emblem while cells are populating
    const emblemAlpha = AE.clamp(1.2 - (t - cellTimes[0]) * 0.6, 0, 1);
    if (emblemAlpha > 0.02) {
      ctx.save();
      ctx.globalAlpha = baseLc.alpha * emblemAlpha;
      ctx.fillStyle = '#46583F';
      ctx.beginPath(); ctx.arc(x + w * 0.5, y + h * 0.5, 42, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#FDF9D6';
      ctx.font = '800 36px sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('⚡', x + w * 0.5, y + h * 0.5 + 2);
      ctx.restore();
    }

    ctx.restore();
  }

  /**
   * 9. Avatar-Cursor Animated Progress Checklist (`every video` / `لكل فيديو`).
   * A circular portrait-avatar cursor + pointer arrow smoothly glides row-to-row via `aeSilk`,
   * illuminating each row label and filling its cream horizontal progress bar.
   */
  function drawAvatarCursorChecklist(ctx, x, y, w, h, t, opts = {}) {
    const AE = getAE();
    const tIn = opts.tIn != null ? opts.tIn : 0;
    const tOut = opts.tOut != null ? opts.tOut : null;
    const lc = AE.elementLifecycle(t, tIn, tOut, {
      enterDur: 0.34,
      exitDur: 0.20,
      enterY: 36,
      scaleIn: 0.94,
      exitMode: 'whip_off',
    });
    if (!lc.visible) return;

    const dir = opts.dir || 'rtl';
    const rows = Array.isArray(opts.rows) && opts.rows.length
      ? opts.rows
      : (dir === 'rtl'
          ? ['السكريبت', 'الفكرة والكونسبت', 'فيديوهات الإلهام']
          : ['The script', 'The concept', 'Inspo videos']);
    const stepDur = opts.stepDur || 1.05;
    const elapsed = Math.max(0, t - (tIn + 0.32));
    const floatRow = AE.clamp(elapsed / stepDur, 0, rows.length - 0.001);
    const activeIdx = Math.floor(floatRow);
    const segFrac = AE.EASE.aeSilk(floatRow - activeIdx);

    const rx = x + lc.dx;
    const ry = y + lc.dy;

    ctx.save();
    ctx.globalAlpha = lc.alpha;

    // Translucent olive/glass panel
    rr(ctx, rx, ry, w, h, 26);
    ctx.fillStyle = opts.cardBg || 'rgba(84, 104, 76, 0.88)';
    ctx.fill();
    ctx.lineWidth = 1.6;
    ctx.strokeStyle = 'rgba(249, 242, 203, 0.36)';
    ctx.stroke();

    // Mixed headline (`every video` / `لكل فيديو`)
    ctx.direction = dir;
    ctx.fillStyle = '#FDF9D6';
    ctx.font = fontSpec(800, 44, opts.fontFamily || 'Alexandria');
    ctx.textAlign = dir === 'rtl' ? 'right' : 'left';
    ctx.textBaseline = 'middle';
    const headerX = dir === 'rtl' ? rx + w - 42 : rx + 42;
    ctx.fillText(opts.title || (dir === 'rtl' ? 'لكل فيديو جديد' : 'every video'), headerX, ry + 64);

    // Rows + animated cream progress bars
    const rowStartY = ry + 148;
    const rowPitch = Math.min(88, (h - 180) / Math.max(1, rows.length));
    const barW = w * 0.34;
    const barH = 10;

    for (let i = 0; i < rows.length; i++) {
      const rowY = rowStartY + i * rowPitch;
      const fillP = i < activeIdx ? 1 : (i === activeIdx ? segFrac : 0);
      const isLit = i <= activeIdx;

      ctx.fillStyle = isLit ? '#FDF9D6' : 'rgba(249, 242, 203, 0.45)';
      ctx.font = fontSpec(isLit ? 700 : 500, 32, opts.fontFamily || 'Alexandria');
      ctx.textAlign = dir === 'rtl' ? 'right' : 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(rows[i], dir === 'rtl' ? rx + w - 42 : rx + 42, rowY);

      const bx = dir === 'rtl' ? rx + 42 : rx + w - 42 - barW;
      rr(ctx, bx, rowY - barH * 0.5, barW, barH, 5);
      ctx.fillStyle = 'rgba(249, 242, 203, 0.20)';
      ctx.fill();
      if (fillP > 0.01) {
        const fw = barW * fillP;
        rr(ctx, dir === 'rtl' ? (bx + barW - fw) : bx, rowY - barH * 0.5, fw, barH, 5);
        ctx.fillStyle = '#FDF9D6';
        ctx.fill();
      }
    }

    // Gliding circular portrait-avatar cursor + small pointer triangle
    const cursorRow = activeIdx < rows.length - 1
      ? AE.lerp(activeIdx, activeIdx + 1, AE.clamp((segFrac - 0.72) / 0.28, 0, 1))
      : rows.length - 1;
    const curY = rowStartY + cursorRow * rowPitch;
    const curX = dir === 'rtl' ? (rx + w + 8) : (rx - 8);
    const avR = 26;

    ctx.save();
    ctx.translate(curX, curY);
    // Pointer chevron pointing toward active row
    ctx.fillStyle = '#FDF9D6';
    ctx.beginPath();
    if (dir === 'rtl') {
      ctx.moveTo(-avR - 14, 0);
      ctx.lineTo(-avR + 2, -10);
      ctx.lineTo(-avR + 2, 10);
    } else {
      ctx.moveTo(avR + 14, 0);
      ctx.lineTo(avR - 2, -10);
      ctx.lineTo(avR - 2, 10);
    }
    ctx.closePath();
    ctx.fill();

    // Circular avatar badge
    ctx.save();
    ctx.beginPath(); ctx.arc(0, 0, avR, 0, Math.PI * 2); ctx.clip();
    if (opts.avatarImg && opts.avatarImg.width) {
      drawCover(ctx, opts.avatarImg, -avR, -avR, avR * 2, avR * 2, 0.2);
    } else {
      ctx.fillStyle = '#B07E5D';
      ctx.fillRect(-avR, -avR, avR * 2, avR * 2);
      ctx.fillStyle = '#FDF9D6';
      ctx.beginPath(); ctx.arc(0, -5, 8, 0, Math.PI * 2); ctx.fill();
      ctx.beginPath(); ctx.arc(0, 17, 14, Math.PI, Math.PI * 2); ctx.fill();
    }
    ctx.restore();
    ctx.beginPath(); ctx.arc(0, 0, avR, 0, Math.PI * 2);
    ctx.lineWidth = 3;
    ctx.strokeStyle = '#FDF9D6';
    ctx.stroke();
    ctx.restore();

    ctx.restore();
  }

  /**
   * 10. 3-Stage Process CTA End-Card (`الخام | الجرافيك | النهائي` / `raw clip | graphics | finished`).
   */
  function drawThreeStageProcessEndCard(ctx, stages, x, y, w, h, t, opts = {}) {
    const AE = getAE();
    const dir = opts.dir || 'rtl';
    const items = Array.isArray(stages) && stages.length === 3
      ? stages
      : (dir === 'rtl'
          ? [{ label: 'الخام', bg: '#B07E5D' }, { label: 'الجرافيك', bg: '#F9F2CB' }, { label: 'النهائي', bg: '#46583F' }]
          : [{ label: 'raw clip', bg: '#B07E5D' }, { label: 'graphics', bg: '#F9F2CB' }, { label: 'finished', bg: '#46583F' }]);
    const tIn = opts.tIn != null ? opts.tIn : 0;
    const tOut = opts.tOut != null ? opts.tOut : null;
    const gap = opts.gap != null ? opts.gap : 22;
    const tileW = (w - gap * 2) / 3;
    const labelH = 52;
    const tileH = h - labelH;

    ctx.save();
    for (let i = 0; i < 3; i++) {
      const visualIdx = dir === 'rtl' ? (2 - i) : i;
      const st = items[i];
      const lc = AE.staggerLifecycle(t, i, 3, tIn, tOut, {
        enterDur: 0.30,
        exitDur: 0.18,
        staggerIn: 0.12,
        scaleIn: 0.86,
        enterY: 28,
        exitMode: 'recede_blur',
      });
      if (!lc.visible) continue;

      const tx = x + visualIdx * (tileW + gap) + lc.dx;
      const ty = y + lc.dy;

      ctx.save();
      ctx.globalAlpha = lc.alpha;

      // Stage label above tile
      ctx.direction = dir;
      ctx.fillStyle = opts.labelColor || '#FDF9D6';
      ctx.font = fontSpec(700, 32, opts.fontFamily || 'Alexandria');
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(st.label || '', tx + tileW * 0.5, ty + labelH * 0.45);

      // Rounded preview tile
      const boxY = ty + labelH;
      ctx.save();
      ctx.translate(tx + tileW * 0.5, boxY + tileH * 0.5);
      ctx.scale(lc.scale, lc.scale);
      ctx.shadowColor = 'rgba(18, 22, 16, 0.26)';
      ctx.shadowBlur = 22;
      ctx.shadowOffsetY = 8;
      rr(ctx, -tileW * 0.5, -tileH * 0.5, tileW, tileH, 20);
      ctx.fillStyle = st.bg || '#B07E5D';
      ctx.fill();
      ctx.shadowColor = 'transparent';

      if (st.image && st.image.width) {
        ctx.save();
        rr(ctx, -tileW * 0.5, -tileH * 0.5, tileW, tileH, 20);
        ctx.clip();
        drawCover(ctx, st.image, -tileW * 0.5, -tileH * 0.5, tileW, tileH, 0.25);
        ctx.restore();
      }
      rr(ctx, -tileW * 0.5, -tileH * 0.5, tileW, tileH, 20);
      ctx.lineWidth = 2.5;
      ctx.strokeStyle = 'rgba(249, 242, 203, 0.72)';
      ctx.stroke();
      ctx.restore();

      ctx.restore();
    }
    ctx.restore();
  }

  const EditorialBentoKit = {
    version: '1.0.0',
    drawEditorialDotSurface,
    drawGraphPaperSurface,
    drawBreakoutBottomPip,
    drawShoulderCardFan,
    drawExtrudedEditorialWord,
    drawRadialTeamRing,
    drawDiagonalKineticWallpaper,
    drawWatermarkStepFlipBadge,
    drawSimulatedChatCard,
    drawBentoBrandKit2x2,
    drawAvatarCursorChecklist,
    drawThreeStageProcessEndCard,
  };

  global.EditorialBentoKit = EditorialBentoKit;
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = EditorialBentoKit;
  }
})(typeof window !== 'undefined' ? window : globalThis);
