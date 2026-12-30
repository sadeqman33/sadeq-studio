/* Sadeq Studio v0.29.0 — Visual Styles Preview & Approval Gallery Controller
 * XSS-safe DOM construction, Easy-In/Easy-Out Cubic-Bezier live 9:16 HTML5 Canvas previews,
 * IntersectionObserver + throttled RAF for 60fps smooth interaction across 58+ style cards.
 */
(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);

  const els = {
    search: $('stylesSearch'),
    refreshBtn: $('stylesRefreshBtn'),
    metrics: $('summaryMetrics'),
    mTotalItems: $('mTotalItems'),
    mPulledPending: $('mPulledPending'),
    mApproved: $('mApproved'),
    mReadyEngines: $('mReadyEngines'),
    mVisualTricks: $('mVisualTricks'),
    mRejected: $('mRejected'),
    queueBar: $('codegenQueueBar'),
    queueToggleBtn: $('queueToggleBtn'),
    queueCountBadge: $('queueCountBadge'),
    queueHintText: $('queueHintText'),
    queueBody: $('codegenQueueBody'),
    queueList: $('codegenQueueList'),
    copyBriefBtn: $('copyBriefBtn'),
    filterTabs: $('filterTabs'),
    cntAll: $('cntAll'),
    cntPulledPending: $('cntPulledPending'),
    cntApproved: $('cntApproved'),
    cntReadyEngines: $('cntReadyEngines'),
    cntVisualTricks: $('cntVisualTricks'),
    cntRejected: $('cntRejected'),
    tabTricksLabel: $('tabTricksLabel'),
    familyFilter: $('familyFilter'),
    sortSelect: $('sortSelect'),
    errorBox: $('galleryError'),
    grid: $('stylesGrid'),
    emptyBox: $('galleryEmpty'),
    emptyTitle: $('galleryEmptyTitle'),
    emptyDesc: $('galleryEmptyDesc'),
    resetFiltersBtn: $('resetFiltersBtn'),
    toast: $('galleryToast'),
    modal: $('inspectModal'),
    modalBackdrop: $('modalBackdrop'),
    modalCloseBtn: $('modalCloseBtn'),
    modalCanvas: $('modalCanvas'),
    modalBadges: $('modalBadges'),
    modalTitle: $('modalTitle'),
    modalSubtitle: $('modalSubtitle'),
    modalSummary: $('modalSummary'),
    modalPalette: $('modalPalette'),
    modalSpecs: $('modalSpecs'),
    modalMacros: $('modalMacros'),
    modalSourceRow: $('modalSourceRow'),
    modalSourceLink: $('modalSourceLink'),
    modalNoteInput: $('modalNoteInput'),
    modalApproveBtn: $('modalApproveBtn'),
    modalRejectBtn: $('modalRejectBtn'),
    modalResetBtn: $('modalResetBtn'),
  };

  const FAMILY_LABELS = {
    bento_ui: 'بينتو و PIP',
    spatial_3d: 'كانفاس مكاني 3D',
    luxury: 'فخامة ومعمار',
    podcast: 'بودكاست ومقابلات',
    kinetic_typo: 'تايبوغرافي حركي',
    documentary: 'وثائقي وكولاج',
    tech_3d: 'تقنية و 3D',
    commercial: 'تجاري وإعلاني',
    editorial: 'تحريري راقي',
    visual_trick: 'خدعة بصرية 60fps',
  };

  const TIER_META = {
    pulled_lora_pending_code: { label: 'LoRA / مرجع مسحوب', cls: 'tier-pulled' },
    executable_custom_kit: { label: 'محرك كود مخصص', cls: 'tier-exec' },
    builtin_kit: { label: 'باك مدمج جاهز', cls: 'tier-builtin' },
    visual_trick: { label: 'خدعة بصرية 60fps', cls: 'tier-trick' },
  };

  const STATUS_META = {
    pending_review: { label: 'بانتظار موافقتك', cls: 'st-pending' },
    approved_for_codegen: { label: 'موافق لبناء الكود ✓', cls: 'st-approved' },
    rejected: { label: 'مرفوض', cls: 'st-rejected' },
    ready: { label: 'جاهز للاستخدام', cls: 'st-ready' },
  };

  const state = {
    catalog: null,
    filter: 'pulled_pending',
    family: 'all',
    sort: 'priority',
    query: '',
    queueExpanded: false,
    toastTimer: null,
    busyIds: new Set(),
    hoveredId: null,
    modalItemId: null,
    canvases: new Map(), // id -> { canvas, ctx, item, phase, lastDraw }
    visibleIds: new Set(),
    observer: null,
    rafId: 0,
    grainPattern: null,
    reducedMotion: window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  };

  /* ---------------- AE Cubic-Bezier Motion Curves (Zero Linear Ramps) ---------------- */
  function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
  function lerp(a, b, u) { return a + (b - a) * u; }

  function makeBezier(x1, y1, x2, y2) {
    const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
    const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
    const sx = (s) => ((ax * s + bx) * s + cx) * s;
    const sy = (s) => ((ay * s + by) * s + cy) * s;
    const dx = (s) => (3 * ax * s + 2 * bx) * s + cx;
    return function (u) {
      if (u <= 0) return 0;
      if (u >= 1) return 1;
      let s = u;
      for (let i = 0; i < 6; i++) {
        const err = sx(s) - u;
        if (Math.abs(err) < 1e-5) return sy(s);
        const d = dx(s);
        if (Math.abs(d) < 1e-6) break;
        s -= err / d;
        if (s < 0 || s > 1) break;
      }
      let lo = 0, hi = 1;
      s = clamp(u, 0, 1);
      for (let i = 0; i < 10; i++) {
        const x = sx(s);
        if (Math.abs(x - u) < 1e-5) break;
        if (x < u) lo = s; else hi = s;
        s = 0.5 * (lo + hi);
      }
      return sy(s);
    };
  }

  const EASE = {
    aeSnappy: makeBezier(0.22, 0.0, 0.14, 1.0),
    aeSilk: makeBezier(0.76, 0.0, 0.24, 1.0),
    aeWhipIn: makeBezier(0.68, 0.0, 0.84, 0.0),
  };

  // Complete 3-Phase Lifecycle: Enter (aeSnappy) -> Living Hold (micro-drift) -> Intentional Exit (aeWhipIn)
  function phraseCycle(t, period, enterDur, exitDur) {
    const local = ((t % period) + period) % period;
    const tOut = period - exitDur;
    let alpha = 1, dy = 0, scale = 1;
    if (local < enterDur) {
      const e = EASE.aeSnappy(local / enterDur);
      alpha = e;
      dy = lerp(18, 0, e);
      scale = lerp(0.94, 1.0, e);
    } else if (local > tOut) {
      const e = EASE.aeWhipIn((local - tOut) / exitDur);
      alpha = 1 - e;
      dy = lerp(0, -16, e);
      scale = lerp(1.0, 0.96, e);
    }
    const holdDrift = Math.sin(t * 1.45) * 1.8;
    return { alpha: clamp(alpha, 0, 1), dy: dy + holdDrift, scale, beatIndex: Math.floor(t / period) };
  }

  /* ---------------- Color & Tactile Grain Helpers ---------------- */
  function hexToRgba(hex, a) {
    const h = String(hex || '#14161C').replace('#', '');
    if (h.length !== 6) return `rgba(20,22,28,${a})`;
    const r = parseInt(h.slice(0, 2), 16);
    const g = parseInt(h.slice(2, 4), 16);
    const b = parseInt(h.slice(4, 6), 16);
    return `rgba(${r},${g},${b},${a})`;
  }

  function ensureGrainCanvas() {
    if (state.grainPattern) return state.grainPattern;
    const g = document.createElement('canvas');
    g.width = 64;
    g.height = 64;
    const gctx = g.getContext('2d');
    const img = gctx.createImageData(64, 64);
    let seed = 1337;
    for (let i = 0; i < img.data.length; i += 4) {
      seed = (seed * 16807) % 2147483647;
      const v = (seed & 255);
      img.data[i] = v;
      img.data[i + 1] = v;
      img.data[i + 2] = v;
      img.data[i + 3] = 16;
    }
    gctx.putImageData(img, 0, 0);
    state.grainPattern = g;
    return g;
  }

  function roundRectPath(ctx, x, y, w, h, r) {
    const rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  }

  function truncate(str, maxLen) {
    const s = String(str || '').trim();
    return s.length > maxLen ? s.slice(0, maxLen - 1) + '…' : s;
  }

  function hashPhase(id) {
    let h = 0;
    const s = String(id || '');
    for (let i = 0; i < s.length; i++) h = ((h << 5) - h + s.charCodeAt(i)) | 0;
    return (Math.abs(h) % 97) * 0.13;
  }

  /* ---------------- Family & Trick Procedural Stage Artwork ---------------- */
  function drawFamilyMotif(ctx, item, t, w, h, pal) {
    const fam = item.family || 'editorial';
    const drift = Math.sin(t * 0.85) * 6;
    const silkPulse = EASE.aeSilk(0.5 + 0.5 * Math.sin(t * 1.1));

    ctx.save();
    if (fam === 'bento_ui') {
      // Micro-dot editorial ground + 2x2 Bento + Bottom Head-Breakout PIP
      ctx.fillStyle = hexToRgba(pal.accent, 0.16);
      for (let y = 42; y < h - 76; y += 16) {
        for (let x = 16; x < w - 12; x += 16) {
          ctx.fillRect(x, y, 1.5, 1.5);
        }
      }
      const bx = 20, by = 58, bw = (w - 48) / 2, bh = 42;
      for (let i = 0; i < 4; i++) {
        const col = i % 2, row = Math.floor(i / 2);
        const dy = Math.sin(t * 1.4 + i * 0.8) * 2.5;
        roundRectPath(ctx, bx + col * (bw + 8), by + row * (bh + 8) + dy, bw, bh, 9);
        ctx.fillStyle = i === 0 ? hexToRgba(pal.accent, 0.22) : hexToRgba(pal.surface, 0.72);
        ctx.fill();
        ctx.strokeStyle = hexToRgba(pal.accent, 0.36);
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      // Circular PIP + head-breakout ring
      const cx = w * 0.5, cy = h * 0.67;
      ctx.beginPath();
      ctx.arc(cx, cy, 34, 0, Math.PI * 2);
      ctx.fillStyle = hexToRgba(pal.surface, 0.88);
      ctx.fill();
      ctx.strokeStyle = pal.accent;
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(cx, cy - 22 + Math.sin(t * 1.3) * 2, 13, 0, Math.PI * 2);
      ctx.fillStyle = hexToRgba(pal.secondary, 0.85);
      ctx.fill();
    } else if (fam === 'spatial_3d' || fam === 'tech_3d') {
      // Orbital radar + perspective grid + sweeping 3D prism node
      const cx = w * 0.5, cy = h * 0.44;
      ctx.strokeStyle = hexToRgba(pal.accent, 0.2);
      ctx.lineWidth = 1;
      for (let r = 28; r <= 96; r += 24) {
        ctx.beginPath();
        ctx.arc(cx, cy, r, 0, Math.PI * 2);
        ctx.stroke();
      }
      for (let i = 0; i < 6; i++) {
        const y = h * 0.62 + i * 16;
        ctx.beginPath();
        ctx.moveTo(14, y);
        ctx.lineTo(w - 14, y);
        ctx.strokeStyle = hexToRgba(pal.secondary, 0.08 + i * 0.015);
        ctx.stroke();
      }
      const ang = t * 0.9;
      const px = cx + Math.cos(ang) * 44;
      const py = cy + Math.sin(ang) * 26;
      ctx.save();
      ctx.translate(px, py);
      ctx.rotate(t * 0.7);
      roundRectPath(ctx, -15, -22, 30, 44, 7);
      ctx.fillStyle = hexToRgba(pal.accent, 0.25);
      ctx.fill();
      ctx.strokeStyle = pal.accent;
      ctx.lineWidth = 1.6;
      ctx.stroke();
      ctx.restore();
    } else if (fam === 'luxury') {
      // Architectural travertine arch + 24K hairline ticks + liquid-glass sheen
      const ax = 26, ay = 50, aw = w - 52, ah = h - 145;
      ctx.beginPath();
      ctx.moveTo(ax, ay + ah);
      ctx.lineTo(ax, ay + aw * 0.48);
      ctx.arc(w * 0.5, ay + aw * 0.48, aw * 0.5, Math.PI, 0, false);
      ctx.lineTo(ax + aw, ay + ah);
      ctx.closePath();
      ctx.fillStyle = hexToRgba(pal.surface, 0.52);
      ctx.fill();
      ctx.strokeStyle = hexToRgba(pal.accent, 0.58);
      ctx.lineWidth = 1.2;
      ctx.stroke();
      // Glass card shimmer
      const sheenX = lerp(ax, ax + aw, silkPulse);
      roundRectPath(ctx, 28, h * 0.56 + drift * 0.35, w - 56, 52, 12);
      ctx.fillStyle = hexToRgba(pal.secondary, 0.12);
      ctx.fill();
      ctx.strokeStyle = hexToRgba(pal.accent, 0.5);
      ctx.stroke();
      ctx.fillStyle = hexToRgba('#FFFFFF', 0.18);
      ctx.fillRect(sheenX - 8, h * 0.56 + drift * 0.35, 14, 52);
    } else if (fam === 'podcast') {
      // Depth studio halo + animated audio waveform + RTL lower third
      const cx = w * 0.5, cy = h * 0.37;
      ctx.beginPath();
      ctx.arc(cx, cy, 42 + silkPulse * 4, 0, Math.PI * 2);
      ctx.fillStyle = hexToRgba(pal.accent, 0.14);
      ctx.fill();
      ctx.strokeStyle = hexToRgba(pal.accent, 0.55);
      ctx.lineWidth = 1.4;
      ctx.stroke();
      const bars = 15, bw = 4, gap = 5, totalW = bars * (bw + gap);
      const startX = (w - totalW) / 2;
      for (let i = 0; i < bars; i++) {
        const bh = 10 + Math.abs(Math.sin(t * 2.8 + i * 0.55)) * 28;
        roundRectPath(ctx, startX + i * (bw + gap), h * 0.62 - bh / 2, bw, bh, 2);
        ctx.fillStyle = i % 3 === 0 ? pal.accent : hexToRgba(pal.secondary, 0.52);
        ctx.fill();
      }
    } else if (fam === 'kinetic_typo' || fam === 'commercial') {
      // Kinetic diagonal typography stripes + punchy accent bar
      ctx.save();
      ctx.translate(w * 0.5, h * 0.44);
      ctx.rotate(-0.14);
      ctx.fillStyle = hexToRgba(pal.accent, 0.18);
      ctx.fillRect(-w, -34 + drift * 0.5, w * 2, 24);
      ctx.fillStyle = hexToRgba(pal.secondary, 0.1);
      ctx.fillRect(-w, 6 - drift * 0.5, w * 2, 16);
      ctx.restore();
      roundRectPath(ctx, 24, h * 0.55, (w - 48) * (0.45 + 0.55 * silkPulse), 6, 3);
      ctx.fillStyle = pal.accent;
      ctx.fill();
    } else if (fam === 'visual_trick') {
      // Trick-specific animated visual signature
      const tid = item.id || '';
      const cx = w * 0.5, cy = h * 0.43;
      if (tid.includes('cylinder')) {
        for (let i = 0; i < 6; i++) {
          const a = t * 1.1 + (i * Math.PI * 2) / 6;
          const x = cx + Math.cos(a) * 62;
          const z = Math.sin(a);
          const cw = 24 + z * 8, ch = 34 + z * 10;
          roundRectPath(ctx, x - cw / 2, cy - ch / 2 + z * 12, cw, ch, 5);
          ctx.fillStyle = hexToRgba(z > 0 ? pal.accent : pal.surface, 0.35 + (z + 1) * 0.3);
          ctx.fill();
          ctx.strokeStyle = hexToRgba(pal.ink, 0.45);
          ctx.stroke();
        }
      } else if (tid.includes('nle')) {
        roundRectPath(ctx, 20, h * 0.52, w - 40, 62, 10);
        ctx.fillStyle = hexToRgba(pal.surface, 0.85);
        ctx.fill();
        for (let tr = 0; tr < 3; tr++) {
          roundRectPath(ctx, 28 + tr * 10, h * 0.55 + tr * 16, w - 82 - tr * 6, 10, 4);
          ctx.fillStyle = tr === 0 ? pal.accent : hexToRgba(pal.secondary, 0.55);
          ctx.fill();
        }
        const playX = lerp(30, w - 30, silkPulse);
        ctx.fillStyle = '#FF5C5C';
        ctx.fillRect(playX, h * 0.52, 2, 62);
      } else if (tid.includes('ribbon')) {
        ctx.beginPath();
        for (let i = 0; i <= 40; i++) {
          const u = i / 40;
          const x = cx + Math.sin(u * Math.PI * 3 + t * 2.2) * 58;
          const y = 64 + u * (h - 170);
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = pal.accent;
        ctx.lineWidth = 5;
        ctx.stroke();
      } else {
        for (let i = 0; i < 10; i++) {
          const a = (i / 10) * Math.PI * 2 + t * 0.8;
          const rad = 22 + silkPulse * 38;
          ctx.beginPath();
          ctx.arc(cx + Math.cos(a) * rad, cy + Math.sin(a) * rad, 4, 0, Math.PI * 2);
          ctx.fillStyle = i % 2 === 0 ? pal.accent : pal.secondary;
          ctx.fill();
        }
      }
    } else {
      // Documentary / Editorial: Swiss hairline grid + corner crop marks + editorial quote plate
      ctx.strokeStyle = hexToRgba(pal.ink, 0.12);
      ctx.lineWidth = 1;
      ctx.strokeRect(18, 48, w - 36, h - 134);
      ctx.strokeStyle = pal.accent;
      ctx.lineWidth = 1.8;
      const m = 12;
      // Corner crop marks
      [[18, 48, 1, 1], [w - 18, 48, -1, 1], [18, h - 86, 1, -1], [w - 18, h - 86, -1, -1]].forEach(([x, y, dx, dy]) => {
        ctx.beginPath();
        ctx.moveTo(x, y + dy * m);
        ctx.lineTo(x, y);
        ctx.lineTo(x + dx * m, y);
        ctx.stroke();
      });
      roundRectPath(ctx, 28, h * 0.56 + drift * 0.4, w - 56, 48, 8);
      ctx.fillStyle = hexToRgba(pal.surface, 0.78);
      ctx.fill();
      ctx.fillStyle = pal.accent;
      ctx.fillRect(w - 34, h * 0.56 + drift * 0.4 + 8, 3, 32);
    }
    ctx.restore();
  }

  /* ---------------- Main 9:16 Stage Renderer ---------------- */
  function drawStylePreviewCanvas(ctx, item, t, w, h) {
    const pal = item.palette || { bg: '#13151B', surface: '#202430', accent: '#BDA7FF', secondary: '#E5E7EB', ink: '#F6F3EC' };
    const asl = Number(item.target_asl_sec) || 2.8;
    const beatCycle = clamp(asl, 0.85, 5.5);

    ctx.save();
    // 1. Tactile studio gradient ground (never flat RGB fillRect!)
    const grad = ctx.createLinearGradient(0, 0, w * 0.85, h);
    grad.addColorStop(0, pal.bg);
    grad.addColorStop(0.55, pal.surface);
    grad.addColorStop(1, pal.bg);
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);

    // 2. Drifting diagonal studio window light gobo
    const goboX = w * (0.2 + 0.6 * EASE.aeSilk(0.5 + 0.5 * Math.sin(t * 0.55)));
    const gobo = ctx.createRadialGradient(goboX, h * 0.24, 6, goboX, h * 0.24, w * 0.85);
    gobo.addColorStop(0, hexToRgba(pal.accent, 0.24));
    gobo.addColorStop(0.55, hexToRgba(pal.secondary, 0.08));
    gobo.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = gobo;
    ctx.fillRect(0, 0, w, h);

    // 3. Family-specific motion artwork
    drawFamilyMotif(ctx, item, t, w, h, pal);

    // 4. Pre-baked 35mm optical film grain overlay
    const pat = ctx.createPattern(ensureGrainCanvas(), 'repeat');
    if (pat) {
      ctx.fillStyle = pat;
      ctx.fillRect(0, 0, w, h);
    }

    // 5. Persistent Top Stage HUD (Beat pulse + ASL + Transition)
    const beatPhase = ((t % beatCycle) + beatCycle) % beatCycle / beatCycle;
    const beatPulse = 1 - EASE.aeSnappy(Math.min(1, beatPhase * 3.5));

    roundRectPath(ctx, 10, 10, w - 20, 24, 8);
    ctx.fillStyle = 'rgba(10,12,17,0.58)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,0.12)';
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(w - 22, 22, 3.6 + beatPulse * 2.2, 0, Math.PI * 2);
    ctx.fillStyle = pal.accent;
    ctx.fill();

    ctx.direction = 'ltr';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillStyle = 'rgba(244,246,252,0.88)';
    const hudText = `ASL ${asl.toFixed(1)}s · ${truncate(item.transition || 'cut', 10)}`;
    ctx.fillText(hudText, 17, 22);

    // 6. Animated Arabic Headline + English Tag (3-Phase Easy-In/Easy-Out Lifecycle)
    const cycle = phraseCycle(t, 3.4, 0.42, 0.28);
    const titleLines = [
      truncate(item.name_ar || item.id, 22),
      truncate(FAMILY_LABELS[item.family] || item.family || 'ستايل استوديو', 20),
    ];
    const activeLine = titleLines[Math.abs(cycle.beatIndex) % titleLines.length];

    ctx.save();
    ctx.globalAlpha = cycle.alpha;
    ctx.translate(w * 0.5, h * 0.35 + cycle.dy);
    ctx.scale(cycle.scale, cycle.scale);

    ctx.direction = 'rtl';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = `800 ${Math.round(w * 0.078)}px StudioUI, Alexandria, sans-serif`;
    ctx.shadowColor = 'rgba(0,0,0,0.52)';
    ctx.shadowBlur = 12;
    ctx.fillStyle = pal.ink;
    ctx.fillText(activeLine, 0, 0, w - 30);

    // Accent underline sweep
    ctx.shadowBlur = 0;
    const lineW = (w * 0.34) * EASE.aeSnappy(cycle.alpha);
    roundRectPath(ctx, -lineW / 2, 18, lineW, 3, 2);
    ctx.fillStyle = pal.accent;
    ctx.fill();

    // English Tag
    ctx.direction = 'ltr';
    ctx.font = `700 ${Math.round(w * 0.044)}px ui-monospace, Menlo, sans-serif`;
    ctx.fillStyle = hexToRgba(pal.ink, 0.78);
    ctx.fillText(truncate(item.name_en || item.id, 26), 0, 34, w - 28);
    ctx.restore();

    // 7. Bottom Footer Panel: Color Swatches Bar + Live ASL Beat Progress + Macro Chips
    roundRectPath(ctx, 10, h - 72, w - 20, 62, 10);
    ctx.fillStyle = 'rgba(10,12,17,0.72)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,0.12)';
    ctx.lineWidth = 1;
    ctx.stroke();

    // 5 Color Swatches
    const swatches = [pal.bg, pal.surface, pal.accent, pal.secondary, pal.ink];
    const swW = (w - 44) / 5;
    swatches.forEach((hex, idx) => {
      const sx = 18 + idx * swW;
      roundRectPath(ctx, sx, h - 63, swW - 4, 11, 4);
      ctx.fillStyle = hex;
      ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,0.22)';
      ctx.lineWidth = 0.8;
      ctx.stroke();
    });

    // Live ASL Beat Pacing Bar
    const barX = 18, barY = h - 45, barW = w - 36;
    roundRectPath(ctx, barX, barY, barW, 4, 2);
    ctx.fillStyle = 'rgba(255,255,255,0.12)';
    ctx.fill();
    roundRectPath(ctx, barX, barY, Math.max(8, barW * EASE.aeSilk(beatPhase)), 4, 2);
    ctx.fillStyle = pal.accent;
    ctx.fill();

    // Signature Macro Chips (up to 2 compact pills)
    const macros = (item.signature_macros || []).slice(0, 2);
    ctx.direction = 'ltr';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = '600 8.8px ui-monospace, Menlo, monospace';
    const chipCount = Math.max(1, macros.length);
    const chipW = (w - 36 - (chipCount - 1) * 5) / chipCount;
    (macros.length ? macros : [item.family || 'style']).forEach((m, i) => {
      const cx = 18 + i * (chipW + 5);
      roundRectPath(ctx, cx, h - 34, chipW, 18, 5);
      ctx.fillStyle = hexToRgba(pal.accent, 0.16);
      ctx.fill();
      ctx.strokeStyle = hexToRgba(pal.accent, 0.34);
      ctx.lineWidth = 0.8;
      ctx.stroke();
      ctx.fillStyle = 'rgba(245,247,252,0.92)';
      ctx.fillText(truncate(m, 15), cx + chipW / 2, h - 25, chipW - 8);
    });

    ctx.restore();
  }

  function setupHiDPICanvas(canvas, cssW, cssH) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(cssW * dpr);
    canvas.height = Math.round(cssH * dpr);
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return ctx;
  }

  /* ---------------- Shared Single Throttled Animation Loop ---------------- */
  function startAnimationLoop() {
    if (state.rafId) return;
    function tick(nowMs) {
      state.rafId = requestAnimationFrame(tick);
      if (document.hidden) return;
      const tSec = nowMs * 0.001;

      // Animate modal canvas at silky 60fps when open
      if (state.modalItemId && !els.modal.hidden && state.catalog) {
        const modalItem = state.catalog.items.find((x) => x.id === state.modalItemId);
        if (modalItem && els.modalCanvas) {
          const rectW = els.modalCanvas.clientWidth || 330;
          const rectH = els.modalCanvas.clientHeight || 510;
          const mctx = els.modalCanvas._ctx || (els.modalCanvas._ctx = setupHiDPICanvas(els.modalCanvas, rectW, rectH));
          drawStylePreviewCanvas(mctx, modalItem, tSec + hashPhase(modalItem.id), rectW, rectH);
        }
      }

      // Animate visible cards (60fps when hovered, ~24fps ambient for visible cards, 0% CPU offscreen)
      state.visibleIds.forEach((id) => {
        const entry = state.canvases.get(id);
        if (!entry) return;
        const isHovered = state.hoveredId === id;
        if (state.reducedMotion && !isHovered) return;
        const minInterval = isHovered ? 15 : 42;
        if (nowMs - entry.lastDraw < minInterval) return;
        entry.lastDraw = nowMs;
        drawStylePreviewCanvas(entry.ctx, entry.item, tSec + entry.phase, 220, 340);
      });
    }
    state.rafId = requestAnimationFrame(tick);
  }

  function ensureObserver() {
    if (state.observer) return state.observer;
    if (typeof IntersectionObserver === 'undefined') return null;
    state.observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((ent) => {
          const id = ent.target.dataset.styleId;
          if (!id) return;
          if (ent.isIntersecting) {
            state.visibleIds.add(id);
          } else {
            state.visibleIds.delete(id);
          }
        });
      },
      { rootMargin: '80px 0px' }
    );
    return state.observer;
  }

  /* ---------------- Toast & API Helpers ---------------- */
  function showToast(msg, tone) {
    if (!els.toast) return;
    els.toast.textContent = String(msg || '');
    els.toast.classList.remove('is-success', 'is-error');
    if (tone === 'success') els.toast.classList.add('is-success');
    if (tone === 'error') els.toast.classList.add('is-error');
    els.toast.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => { els.toast.hidden = true; }, tone === 'error' ? 4200 : 2900);
  }

  async function fetchCatalog(refresh) {
    const q = refresh ? '?refresh=1' : '';
    let res = await fetch('/api/styles/curation' + q, { cache: 'no-store' });
    if (res.status === 404) {
      res = await fetch('/api/styles/catalog' + q, { cache: 'no-store' });
    }
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}: فشل تحميل كتالوج الستايلات`);
    }
    return res.json();
  }

  async function postDecision(styleId, decision, note) {
    const res = await fetch('/api/styles/curation', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ style_id: styleId, decision, note: String(note || '').trim() }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `HTTP ${res.status}: فشل حفظ القرار`);
    }
    return data;
  }

  /* ---------------- Filtering & Sorting ---------------- */
  function getFilteredItems() {
    if (!state.catalog || !Array.isArray(state.catalog.items)) return [];
    const q = state.query.trim().toLowerCase();
    const list = state.catalog.items.filter((it) => {
      if (state.filter === 'pulled_pending') {
        if (!(it.engine_tier === 'pulled_lora_pending_code' && it.curation_status === 'pending_review')) return false;
      } else if (state.filter === 'approved') {
        if (it.curation_status !== 'approved_for_codegen') return false;
      } else if (state.filter === 'ready_engines') {
        if (!(it.engine_tier === 'builtin_kit' || it.engine_tier === 'executable_custom_kit')) return false;
      } else if (state.filter === 'visual_tricks') {
        if (it.engine_tier !== 'visual_trick') return false;
      } else if (state.filter === 'rejected') {
        if (it.curation_status !== 'rejected') return false;
      }

      if (state.family !== 'all' && it.family !== state.family) return false;
      if (q) {
        const hay = [
          it.id, it.name_ar, it.name_en, it.summary_ar, it.family, it.origin,
          it.curation_note, ...(it.signature_macros || []), ...(it.best_for || []),
        ].join(' ').toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const tierRank = (it) => {
      if (it.engine_tier === 'pulled_lora_pending_code' && it.curation_status === 'pending_review') return 0;
      if (it.curation_status === 'approved_for_codegen') return 1;
      if (it.engine_tier === 'executable_custom_kit') return 2;
      if (it.engine_tier === 'builtin_kit') return 3;
      if (it.engine_tier === 'visual_trick') return 4;
      return 5;
    };

    list.sort((a, b) => {
      if (state.sort === 'asl_fast') {
        return (a.target_asl_sec || 99) - (b.target_asl_sec || 99);
      }
      if (state.sort === 'name') {
        return String(a.name_ar || '').localeCompare(String(b.name_ar || ''), 'ar');
      }
      return tierRank(a) - tierRank(b) || String(a.id).localeCompare(String(b.id));
    });
    return list;
  }

  /* ---------------- Render Summary, Queue & Controls ---------------- */
  function renderHeaderStats() {
    const cat = state.catalog;
    if (!cat) return;
    const s = cat.summary || {};
    const readyEngines = (s.builtin_count || 0) + (s.executable_custom_count || 0);
    const pendingPulled = cat.items.filter(
      (it) => it.engine_tier === 'pulled_lora_pending_code' && it.curation_status === 'pending_review'
    ).length;

    els.mTotalItems.textContent = String(s.total_items || 0);
    els.mPulledPending.textContent = String(pendingPulled);
    els.mApproved.textContent = String(s.approved_for_codegen_count || 0);
    els.mReadyEngines.textContent = String(readyEngines);
    els.mVisualTricks.textContent = String(s.visual_tricks_count || 0);
    els.mRejected.textContent = String(s.rejected_count || 0);

    els.cntAll.textContent = String(s.total_items || 0);
    els.cntPulledPending.textContent = String(pendingPulled);
    els.cntApproved.textContent = String(s.approved_for_codegen_count || 0);
    els.cntReadyEngines.textContent = String(readyEngines);
    els.cntVisualTricks.textContent = String(s.visual_tricks_count || 0);
    els.cntRejected.textContent = String(s.rejected_count || 0);
    els.tabTricksLabel.textContent = `الخدع البصرية (${s.visual_tricks_count || 0})`;

    // Populate family dropdown dynamically once
    const families = Array.from(new Set(cat.items.map((it) => it.family).filter(Boolean))).sort();
    const curFam = state.family;
    els.familyFilter.textContent = '';
    const optAll = document.createElement('option');
    optAll.value = 'all';
    optAll.textContent = 'كل العائلات';
    els.familyFilter.appendChild(optAll);
    families.forEach((fam) => {
      const opt = document.createElement('option');
      opt.value = fam;
      opt.textContent = FAMILY_LABELS[fam] || fam;
      els.familyFilter.appendChild(opt);
    });
    els.familyFilter.value = families.includes(curFam) ? curFam : 'all';

    renderCodegenQueueBar();
  }

  function renderCodegenQueueBar() {
    const queue = (state.catalog && state.catalog.codegen_queue) || [];
    const hasItems = queue.length > 0;
    els.queueBar.dataset.hasItems = hasItems ? 'true' : 'false';
    els.queueCountBadge.textContent = String(queue.length);
    els.copyBriefBtn.disabled = !hasItems;
    els.queueHintText.textContent = hasItems
      ? `جاهزة للبناء: ${queue.length} ستايل — افتح القائمة للمراجعة أو انسخ الأمر مباشرة`
      : 'اختار الستايلات اللي تعجبك من المعرض، وبعدين انسخ القائمة وگول «يلا ابنِ هذني»';

    els.queueToggleBtn.setAttribute('aria-expanded', state.queueExpanded ? 'true' : 'false');
    els.queueBody.hidden = !state.queueExpanded;

    els.queueList.textContent = '';
    if (!hasItems) {
      const empty = document.createElement('span');
      empty.className = 'sg-queue-hint';
      empty.textContent = 'ماكو ستايلات موافق عليها بعد. اضغط «✓ موافق — ابنِ له كود» على أي بطاقة.';
      els.queueList.appendChild(empty);
      return;
    }

    queue.forEach((it, idx) => {
      const chip = document.createElement('div');
      chip.className = 'sg-queue-chip';

      const num = document.createElement('span');
      num.className = 'sg-queue-idx';
      num.textContent = String(idx + 1);

      const sw = document.createElement('span');
      sw.className = 'sg-queue-swatch';
      sw.style.background = (it.palette && it.palette.accent) || '#34d399';

      const name = document.createElement('strong');
      name.textContent = it.name_ar || it.id;

      chip.append(num, sw, name);

      if (it.curation_note) {
        const nt = document.createElement('span');
        nt.className = 'sg-queue-note';
        nt.textContent = `«${it.curation_note}»`;
        nt.title = it.curation_note;
        chip.appendChild(nt);
      }

      const rm = document.createElement('button');
      rm.type = 'button';
      rm.className = 'sg-queue-remove';
      rm.title = 'إرجاع إلى الانتظار';
      rm.textContent = '✕';
      rm.addEventListener('click', () => handleDecision(it.id, 'pending_review', it.curation_note || ''));
      chip.appendChild(rm);

      els.queueList.appendChild(chip);
    });
  }

  /* ---------------- Render Cards Grid ---------------- */
  function createBadge(text, cls) {
    const b = document.createElement('span');
    b.className = 'sg-badge ' + (cls || '');
    b.textContent = text;
    return b;
  }

  function renderGrid() {
    const obs = ensureObserver();
    if (obs) obs.disconnect();
    state.canvases.clear();
    state.visibleIds.clear();
    els.grid.textContent = '';

    const items = getFilteredItems();
    if (!items.length) {
      els.emptyBox.hidden = false;
      els.emptyTitle.textContent = state.filter === 'pulled_pending'
        ? 'خلصت مراجعة كل الستايلات المسحوبة!'
        : 'ماكو ستايلات مطابقة حالياً';
      els.emptyDesc.textContent = state.filter === 'pulled_pending'
        ? 'تقدر تراجع اختياراتك في تبويب «موافق عليها لبناء الكود» أو تضغط «نسخ أمر البناء».'
        : 'جرّب تغيّر الفلتر أو البحث لعرض باقي الستايلات.';
      return;
    }
    els.emptyBox.hidden = true;

    const frag = document.createDocumentFragment();
    items.forEach((it) => {
      const card = document.createElement('article');
      card.className = 'sg-card';
      card.dataset.styleId = it.id;
      card.dataset.status = it.curation_status;

      // Header Badges
      const top = document.createElement('div');
      top.className = 'sg-card-top';
      const bRow = document.createElement('div');
      bRow.className = 'sg-badge-row';
      const tMeta = TIER_META[it.engine_tier] || { label: it.engine_tier, cls: '' };
      const sMeta = STATUS_META[it.curation_status] || { label: it.curation_status, cls: '' };
      bRow.appendChild(createBadge(tMeta.label, tMeta.cls));
      bRow.appendChild(createBadge(sMeta.label, sMeta.cls));
      top.appendChild(bRow);
      if (it.score) {
        top.appendChild(createBadge(`${it.score}% PASS`, 'st-approved'));
      } else if (it.fps) {
        top.appendChild(createBadge(`${it.fps}fps`, ''));
      }
      card.appendChild(top);

      // 220x340 Live Animated Canvas Stage
      const stageWrap = document.createElement('div');
      stageWrap.className = 'sg-stage-wrap';
      stageWrap.title = 'انقر للتكبير وفحص تفاصيل الستايل';
      const canvas = document.createElement('canvas');
      canvas.className = 'sg-canvas';
      canvas.setAttribute('aria-label', `معاينة حية لستايل ${it.name_ar}`);
      const ctx = setupHiDPICanvas(canvas, 220, 340);
      const phase = hashPhase(it.id);
      drawStylePreviewCanvas(ctx, it, 1.35 + phase, 220, 340);

      const zoomHint = document.createElement('span');
      zoomHint.className = 'sg-zoom-hint';
      zoomHint.textContent = 'تكبير وفحص ↗';
      stageWrap.append(canvas, zoomHint);
      stageWrap.addEventListener('click', () => openInspectModal(it.id));
      stageWrap.addEventListener('mouseenter', () => { state.hoveredId = it.id; });
      stageWrap.addEventListener('mouseleave', () => { if (state.hoveredId === it.id) state.hoveredId = null; });
      card.appendChild(stageWrap);

      state.canvases.set(it.id, { canvas, ctx, item: it, phase, lastDraw: 0 });
      if (obs) obs.observe(card); else state.visibleIds.add(it.id);

      // Body Metadata
      const body = document.createElement('div');
      body.className = 'sg-card-body';

      const title = document.createElement('h3');
      title.className = 'sg-card-title';
      title.textContent = it.name_ar || it.id;

      const en = document.createElement('p');
      en.className = 'sg-card-en';
      en.dir = 'ltr';
      en.textContent = `${it.name_en} · ${it.id}`;

      const sum = document.createElement('p');
      sum.className = 'sg-card-summary';
      sum.textContent = it.summary_ar || 'ستايل مرجعي جاهز للمعاينة والتقييم.';

      const metaStrip = document.createElement('div');
      metaStrip.className = 'sg-meta-strip';
      const addChip = (txt) => {
        const c = document.createElement('span');
        c.className = 'sg-meta-chip';
        c.textContent = txt;
        metaStrip.appendChild(c);
      };
      addChip(FAMILY_LABELS[it.family] || it.family);
      if (it.fonts && it.fonts.display) addChip(`خط: ${it.fonts.display}`);
      if (it.target_asl_sec) addChip(`ASL ${it.target_asl_sec}s`);
      if (it.origin && it.origin !== 'builtin') addChip(it.origin);
      if (it.source_url) {
        const a = document.createElement('a');
        a.className = 'sg-source-link';
        a.href = it.source_url;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.textContent = 'المرجع ↗';
        metaStrip.appendChild(a);
      }

      body.append(title, en, sum, metaStrip);
      card.appendChild(body);

      // 1-Click Curation Controls + Quick Note
      const curBox = document.createElement('div');
      curBox.className = 'sg-curation-box';

      const noteInput = document.createElement('input');
      noteInput.type = 'text';
      noteInput.className = 'sg-note-input';
      noteInput.placeholder = 'ملاحظة سريعة لصادق استوديو...';
      noteInput.value = it.curation_note || '';
      noteInput.setAttribute('aria-label', `ملاحظة لستايل ${it.name_ar}`);
      noteInput.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') {
          ev.preventDefault();
          const dec = ['approved_for_codegen', 'rejected', 'pending_review'].includes(it.curation_status)
            ? it.curation_status
            : 'pending_review';
          handleDecision(it.id, dec, noteInput.value);
        }
      });

      const actions = document.createElement('div');
      actions.className = 'sg-card-actions';
      const isBusy = state.busyIds.has(it.id);

      const btnApprove = document.createElement('button');
      btnApprove.type = 'button';
      btnApprove.className = 'sg-act-btn is-approve' + (it.curation_status === 'approved_for_codegen' ? ' is-active' : '');
      btnApprove.textContent = '✓ موافق — ابنِ له كود';
      btnApprove.disabled = isBusy;
      btnApprove.addEventListener('click', () => handleDecision(it.id, 'approved_for_codegen', noteInput.value));

      const btnReject = document.createElement('button');
      btnReject.type = 'button';
      btnReject.className = 'sg-act-btn is-reject' + (it.curation_status === 'rejected' ? ' is-active' : '');
      btnReject.textContent = '✕ رفض';
      btnReject.disabled = isBusy;
      btnReject.addEventListener('click', () => handleDecision(it.id, 'rejected', noteInput.value));

      const btnReset = document.createElement('button');
      btnReset.type = 'button';
      btnReset.className = 'sg-act-btn is-reset' + (it.curation_status === 'pending_review' ? ' is-active' : '');
      btnReset.textContent = '↺ انتظار';
      btnReset.title = 'إرجاع لقائمة الانتظار';
      btnReset.disabled = isBusy;
      btnReset.addEventListener('click', () => handleDecision(it.id, 'pending_review', noteInput.value));

      actions.append(btnApprove, btnReject, btnReset);
      curBox.append(noteInput, actions);
      card.appendChild(curBox);

      frag.appendChild(card);
    });

    els.grid.appendChild(frag);
    startAnimationLoop();
  }

  /* ---------------- Decision Mutation ---------------- */
  async function handleDecision(styleId, decision, note) {
    if (state.busyIds.has(styleId)) return;
    state.busyIds.add(styleId);
    try {
      const resp = await postDecision(styleId, decision, note);
      if (state.catalog && resp.item && resp.summary) {
        const idx = state.catalog.items.findIndex((x) => x.id === styleId);
        if (idx >= 0) state.catalog.items[idx] = resp.item;
        state.catalog.summary = resp.summary;
        state.catalog.codegen_queue = resp.codegen_queue || [];
      } else {
        state.catalog = await fetchCatalog(true);
      }

      if (decision === 'approved_for_codegen') {
        showToast('تمت الموافقة وإضافته لقائمة بناء الكود ✓', 'success');
      } else if (decision === 'rejected') {
        showToast('تم نقل الستايل إلى المرفوضة', 'info');
      } else {
        showToast('تم تحديث الحالة إلى الانتظار ↺', 'info');
      }

      renderHeaderStats();
      renderGrid();
      if (state.modalItemId === styleId && !els.modal.hidden) {
        populateInspectModal(styleId);
      }
    } catch (err) {
      showToast(err && err.message ? err.message : 'فشل حفظ القرار', 'error');
    } finally {
      state.busyIds.delete(styleId);
    }
  }

  /* ---------------- Inspect Modal ---------------- */
  function populateInspectModal(styleId) {
    if (!state.catalog) return;
    const it = state.catalog.items.find((x) => x.id === styleId);
    if (!it) return;
    state.modalItemId = styleId;

    els.modalBadges.textContent = '';
    const tMeta = TIER_META[it.engine_tier] || { label: it.engine_tier, cls: '' };
    const sMeta = STATUS_META[it.curation_status] || { label: it.curation_status, cls: '' };
    els.modalBadges.append(createBadge(tMeta.label, tMeta.cls), createBadge(sMeta.label, sMeta.cls));
    if (it.fps) els.modalBadges.appendChild(createBadge(`${it.fps}fps`, ''));

    els.modalTitle.textContent = it.name_ar || it.id;
    els.modalSubtitle.textContent = `${it.name_en}  ·  ${it.id}`;
    els.modalSummary.textContent = it.summary_ar || 'بدون وصف إضافي.';

    els.modalPalette.textContent = '';
    const pal = it.palette || {};
    [['bg', 'خلفية'], ['surface', 'سطح'], ['accent', 'تمييز'], ['secondary', 'ثانوي'], ['ink', 'نص']].forEach(([k, ar]) => {
      if (!pal[k]) return;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'sg-pal-chip';
      const dot = document.createElement('span');
      dot.className = 'sg-pal-dot';
      dot.style.background = pal[k];
      const lbl = document.createElement('span');
      lbl.textContent = `${ar} ${pal[k]}`;
      btn.append(dot, lbl);
      btn.addEventListener('click', () => copyText(pal[k], `تم نسخ اللون ${pal[k]}`));
      els.modalPalette.appendChild(btn);
    });

    els.modalSpecs.textContent = '';
    const specs = [
      `العائلة: ${FAMILY_LABELS[it.family] || it.family}`,
      `العناوين: ${(it.fonts && it.fonts.display) || 'Alexandria'}`,
      `الكابشن: ${(it.fonts && it.fonts.caption) || 'Alexandria'}`,
      it.target_asl_sec ? `إيقاع ASL: ${it.target_asl_sec}s` : null,
      `الانتقال: ${it.transition || 'cut'}`,
      it.kit_module ? `المحرك: ${it.kit_module}` : null,
    ].filter(Boolean);
    specs.forEach((s) => {
      const sp = document.createElement('span');
      sp.className = 'sg-meta-chip';
      sp.textContent = s;
      els.modalSpecs.appendChild(sp);
    });

    els.modalMacros.textContent = '';
    (it.signature_macros || []).forEach((m) => {
      const sp = document.createElement('span');
      sp.className = 'sg-meta-chip';
      sp.dir = 'ltr';
      sp.textContent = m;
      els.modalMacros.appendChild(sp);
    });

    if (it.source_url) {
      els.modalSourceRow.hidden = false;
      els.modalSourceLink.href = it.source_url;
    } else {
      els.modalSourceRow.hidden = true;
    }

    els.modalNoteInput.value = it.curation_note || '';
    els.modalApproveBtn.classList.toggle('is-active', it.curation_status === 'approved_for_codegen');
    els.modalRejectBtn.classList.toggle('is-active', it.curation_status === 'rejected');
    els.modalResetBtn.classList.toggle('is-active', it.curation_status === 'pending_review');
  }

  function openInspectModal(styleId) {
    populateInspectModal(styleId);
    els.modal.hidden = false;
    document.body.style.overflow = 'hidden';
  }

  function closeInspectModal() {
    els.modal.hidden = true;
    state.modalItemId = null;
    document.body.style.overflow = '';
  }

  /* ---------------- Copy Codegen Brief ---------------- */
  async function copyText(text, okMsg) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        ta.remove();
      }
      showToast(okMsg || 'تم النسخ ✓', 'success');
    } catch (_) {
      showToast('تعذر النسخ التلقائي — حاول مرة ثانية', 'error');
    }
  }

  function copyApprovedBrief() {
    const queue = (state.catalog && state.catalog.codegen_queue) || [];
    if (!queue.length) return;
    const lines = [
      `يلا ابنِ كود هذني الستايلات الموافق عليها داخل Sadeq Studio (${queue.length} ستايل):`,
      '',
    ];
    queue.forEach((it, idx) => {
      const pal = it.palette || {};
      const notePart = it.curation_note ? ` | ملاحظة صادق: ${it.curation_note}` : '';
      lines.push(
        `${idx + 1}. \`${it.id}\` — ${it.name_ar} (${it.name_en}) [العائلة: ${it.family} | ألوان: ${pal.bg}/${pal.accent} | ASL: ${it.target_asl_sec || '-'}s]${notePart}`
      );
    });
    lines.push('', 'التزم بقواعد ae_motion_kit.js v2.2 + studio_textures.js + 60fps 180-degree shutter.');
    copyText(lines.join('\n'), `تم نسخ أمر بناء ${queue.length} ستايل — الصقه بالمحادثة وگول يلا!`);
  }

  /* ---------------- Tab Selection & Bootstrap ---------------- */
  function selectFilter(nextFilter) {
    state.filter = nextFilter;
    els.filterTabs.querySelectorAll('.sg-tab').forEach((btn) => {
      const active = btn.dataset.filter === nextFilter;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    renderGrid();
  }

  async function loadAll(refresh) {
    els.errorBox.hidden = true;
    els.refreshBtn.disabled = true;
    try {
      state.catalog = await fetchCatalog(refresh);
      // If user has 0 pending pulled styles left on initial load, default gracefully to 'all'
      if (!refresh && state.filter === 'pulled_pending') {
        const pendingN = state.catalog.items.filter(
          (it) => it.engine_tier === 'pulled_lora_pending_code' && it.curation_status === 'pending_review'
        ).length;
        if (pendingN === 0) selectFilter('all');
      }
      renderHeaderStats();
      renderGrid();
      if (refresh) showToast('تم تحديث المعرض بنجاح ✓', 'success');
    } catch (err) {
      els.errorBox.textContent = (err && err.message) || 'تعذر تحميل كتالوج الستايلات.';
      els.errorBox.hidden = false;
    } finally {
      els.refreshBtn.disabled = false;
    }
  }

  function bindEvents() {
    els.search.addEventListener('input', () => {
      state.query = els.search.value;
      renderGrid();
    });
    els.refreshBtn.addEventListener('click', () => loadAll(true));
    els.familyFilter.addEventListener('change', () => {
      state.family = els.familyFilter.value;
      renderGrid();
    });
    els.sortSelect.addEventListener('change', () => {
      state.sort = els.sortSelect.value;
      renderGrid();
    });
    els.filterTabs.addEventListener('click', (ev) => {
      const btn = ev.target.closest('.sg-tab');
      if (btn && btn.dataset.filter) selectFilter(btn.dataset.filter);
    });
    els.metrics.addEventListener('click', (ev) => {
      const pill = ev.target.closest('[data-jump-filter]');
      if (pill && pill.dataset.jumpFilter) selectFilter(pill.dataset.jumpFilter);
    });
    els.queueToggleBtn.addEventListener('click', () => {
      state.queueExpanded = !state.queueExpanded;
      renderCodegenQueueBar();
    });
    els.copyBriefBtn.addEventListener('click', copyApprovedBrief);
    els.resetFiltersBtn.addEventListener('click', () => {
      state.query = '';
      state.family = 'all';
      els.search.value = '';
      els.familyFilter.value = 'all';
      selectFilter('all');
    });

    // Modal controls
    els.modalCloseBtn.addEventListener('click', closeInspectModal);
    els.modalBackdrop.addEventListener('click', closeInspectModal);
    els.modalApproveBtn.addEventListener('click', () => state.modalItemId && handleDecision(state.modalItemId, 'approved_for_codegen', els.modalNoteInput.value));
    els.modalRejectBtn.addEventListener('click', () => state.modalItemId && handleDecision(state.modalItemId, 'rejected', els.modalNoteInput.value));
    els.modalResetBtn.addEventListener('click', () => state.modalItemId && handleDecision(state.modalItemId, 'pending_review', els.modalNoteInput.value));
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && !els.modal.hidden) closeInspectModal();
    });

    // Re-draw static canvas frames cleanly once Alexandria StudioUI font finishes loading
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(() => {
        state.canvases.forEach((entry) => {
          drawStylePreviewCanvas(entry.ctx, entry.item, 1.35 + entry.phase, 220, 340);
        });
      });
    }
  }

  bindEvents();
  loadAll(false);
})();
