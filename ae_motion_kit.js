/**
 * Sadeq Studio v0.28.0 — After Effects Graph-Editor Keyframe, Complete Lifecycle & Cubic-Bezier Motion Engine (v2.2).
 *
 * Strictly bans instant-start power-out ramps, jittery cosine springs, abrupt `if (t < tEnd)`
 * element disappearances, stationary fade-outs, simultaneous single-frame group deletion,
 * violent 5-copy ghosting full-screen slams, uncovered dark side bars during transitions,
 * 50/50 ghost face dissolves, circular head-halo color pops, and 1-frame boolean text/background snaps.
 *
 * Includes 40-iteration Smoothness-Trained choreography & Complete 3-Phase Lifecycle helpers:
 *   - `kf(t, keys)` supporting BOTH `{ t, v, ease }` objects AND `[t, v, ease]` tuples
 *   - `elementLifecycle(t, tIn, tOut, opts)` enforcing Enter -> Living Hold -> [Anticipation] -> Intentional Exit
 *     across 5 authored exit modes (`whip_off`, `mask_retract`, `recede_blur`, `contract_replace`, `occlude_hold`)
 *   - `staggerLifecycle(t, index, count, tIn, tOut, opts)` for organic staggered entrances & cascading exits
 *   - `handoffOverlap(tBeatEnd, opts)` for pro 80-110ms overlapping exit/entrance handoffs
 *   - `phrasePresence(t, tIn, tOut, opts)` for overlapping silky Arabic phrase entrances/exits
 *   - `colorCurtain(t, tSwitch, dur)` & `softWashCurtain(t, tSwitch, dur)` for full-width diagonal silk washes
 *   - `curtainWipeTransition(t, tStart, dur)` for 100% edge-to-edge overscanned RTL architectural wipes (ZERO side bars / ZERO ghost faces!)
 *   - `depthZoomTransition(t, tStart, dur)` for overscanned camera push-through transitions
 *   - `parallaxTransition(t, tStart, dur)` (overscan-safe compatibility helper)
 */
(function (global) {
  'use strict';

  function clamp(x, a, b) {
    return x < a ? a : (x > b ? b : x);
  }

  function lerp(a, b, u) {
    return a + (b - a) * u;
  }

  // Exact guarded Newton-Raphson + bisection 1D cubic-bezier solver (matches CSS/AE)
  function makeBezier(x1, y1, x2, y2) {
    const cx = 3 * x1;
    const bx = 3 * (x2 - x1) - cx;
    const ax = 1 - cx - bx;
    const cy = 3 * y1;
    const by = 3 * (y2 - y1) - cy;
    const ay = 1 - cy - by;

    function sampleX(s) { return ((ax * s + bx) * s + cx) * s; }
    function sampleY(s) { return ((ay * s + by) * s + cy) * s; }
    function sampleDX(s) { return (3 * ax * s + 2 * bx) * s + cx; }

    return function evalBezier(u) {
      if (u <= 0) return 0;
      if (u >= 1) return 1;
      let s = u;
      for (let i = 0; i < 8; i++) {
        const err = sampleX(s) - u;
        if (Math.abs(err) < 1e-6) return sampleY(s);
        const dx = sampleDX(s);
        if (Math.abs(dx) < 1e-6) break;
        s -= err / dx;
        if (s < 0 || s > 1) break;
      }
      let lo = 0, hi = 1;
      s = clamp(u, 0, 1);
      for (let i = 0; i < 14; i++) {
        const x = sampleX(s);
        if (Math.abs(x - u) < 1e-6) break;
        if (x < u) lo = s; else hi = s;
        s = 0.5 * (lo + hi);
      }
      return sampleY(s);
    };
  }

  // Curated After Effects Speed-Graph Curves (v=0 smooth starts & stops!)
  const EASE = {
    aeSnappy: makeBezier(0.22, 0.0, 0.14, 1.0),    // 18% Easy-In launch + 85% magnetic settle
    aeSilk: makeBezier(0.76, 0.0, 0.24, 1.0),      // Deep liquid S-curve (InOutQuart) for transitions
    aeHeroWhip: makeBezier(0.85, 0.0, 0.15, 1.0),  // Dramatic 85%-85% Speed Graph spike
    aeEasy: makeBezier(0.45, 0.0, 0.55, 1.0),      // Symmetrical editorial glide
    aeWhipIn: makeBezier(0.68, 0.0, 0.84, 0.0),    // Accelerating smooth exit (v=0 -> fast out)
    aeGentleExit: makeBezier(0.52, 0.0, 0.84, 0.16), // Smooth zero-velocity launch into graceful depth/soft exit
    aeCrashOut: makeBezier(0.84, 0.0, 0.96, 0.0),  // Heavy gravity drop / dive
    aeWhipOut: makeBezier(0.16, 1.0, 0.30, 1.0),   // Catching residual momentum after cut
    aeSoftLand: makeBezier(0.22, 1.0, 0.36, 1.0),  // Gentle organic deceleration
    aeSubtlePop: makeBezier(0.24, 0.0, 0.20, 1.05),// +5% gentle magnetic settle (zero rubbery jitter)
    linear: function (u) { return clamp(u, 0, 1); },
  };

  function resolveEase(e) {
    if (typeof e === 'function') return e;
    if (typeof e === 'string' && EASE[e]) return EASE[e];
    return EASE.aeSnappy;
  }

  /**
   * Evaluate multi-keyframe property track at exact timestamp `t` (seconds).
   * Accepts BOTH `{ t, v, ease }` objects AND compact `[t, v, ease]` tuples!
   */
  function kf(t, rawKeys) {
    if (!rawKeys || !rawKeys.length) return 0;
    const keys = Array.isArray(rawKeys[0])
      ? rawKeys.map((item, i) => ({
          t: item[0],
          v: item[1],
          ease: i > 0 ? (rawKeys[i - 1][2] || item[2] || EASE.aeSnappy) : EASE.aeSnappy,
        }))
      : rawKeys;

    if (t <= keys[0].t) return keys[0].v;
    const last = keys[keys.length - 1];
    if (t >= last.t) return last.v;
    for (let i = 0; i < keys.length - 1; i++) {
      const a = keys[i], b = keys[i + 1];
      if (t >= a.t && t <= b.t) {
        const span = b.t - a.t;
        if (span <= 1e-9) return b.v;
        const u = clamp((t - a.t) / span, 0, 1);
        const fn = resolveEase(b.ease || a.ease);
        return lerp(a.v, b.v, fn(u));
      }
    }
    return last.v;
  }

  /**
   * Overlapping silky Arabic phrase choreography (BANS 1-frame boolean `if (t < X)` pops!).
   * Returns `{ visible, alpha, dy, scale, blurPx }` so every phrase enters smoothly with aeSnappy,
   * drifts alive gently while held, and exits 42% faster with aeWhipIn before/overlapping the next phrase.
   */
  function phrasePresence(t, tIn, tOut, opts) {
    const o = opts || {};
    const enterDur = o.enterDur !== undefined ? o.enterDur : 0.34;
    const exitDur  = o.exitDur  !== undefined ? o.exitDur  : 0.20;
    const risePx   = o.risePx   !== undefined ? o.risePx   : 34;
    const exitPx   = o.exitPx   !== undefined ? o.exitPx   : -26;
    const driftPxS = o.driftPxS !== undefined ? o.driftPxS : -5.5;
    const maxBlur  = o.maxBlur  !== undefined ? o.maxBlur  : 8.0;
    const scaleIn  = o.scaleIn  !== undefined ? o.scaleIn  : 0.93;

    if (t < tIn - 0.001 || (tOut !== null && tOut !== undefined && t > tOut + exitDur + 0.001)) {
      return { visible: false, alpha: 0, dy: risePx, scale: scaleIn, blurPx: maxBlur };
    }

    // Entrance phase
    const uIn = clamp((t - tIn) / Math.max(0.05, enterDur), 0, 1);
    const eIn = EASE.aeSnappy(uIn);
    let alpha = eIn;
    let dy = lerp(risePx, 0, eIn) + (t - tIn) * driftPxS;
    let scale = lerp(scaleIn, 1.0, eIn) + Math.min(0.03, (t - tIn) * 0.008);
    let blurPx = lerp(maxBlur, 0, eIn);

    // Smooth accelerating exit phase (overlapping cleanly with next phrase!)
    if (tOut !== null && tOut !== undefined && t > tOut) {
      const uOut = clamp((t - tOut) / Math.max(0.05, exitDur), 0, 1);
      const eOut = EASE.aeWhipIn(uOut);
      alpha *= (1.0 - eOut);
      dy += lerp(0, exitPx, eOut);
      scale *= lerp(1.0, 0.96, eOut);
      blurPx += lerp(0, 6.0, eOut);
    }
    return { visible: alpha > 0.005, alpha: clamp(alpha, 0, 1), dy, scale, blurPx };
  }

  /**
   * Silky intra-scene color/curtain flood transition (BANS 1-frame `isWhy ? A : B` background flashes!).
   */
  function colorCurtain(t, tSwitch, dur) {
    const d = dur !== undefined ? dur : 0.38;
    return EASE.aeSilk(clamp((t - tSwitch) / Math.max(0.05, d), 0, 1));
  }

  /**
   * Soft full-width diagonal sunlit silk wash progress (BANS circular `ctx.arc` head-halo pops!).
   */
  function softWashCurtain(t, tSwitch, dur) {
    const d = dur !== undefined ? dur : 0.40;
    const u = clamp((t - tSwitch) / Math.max(0.06, d), 0, 1);
    const p = EASE.aeSilk(u);
    return { u, p, featherPx: 340, sweepPos: lerp(-0.25, 1.25, p) };
  }

  /**
   * 100% Edge-to-Edge Overscanned RTL Architectural Curtain Wipe (`0.36s aeSilk`).
   * Guarantees ZERO uncovered dark vertical bars and ZERO 50/50 ghost face double-exposures!
   * Outgoing frame pushes subtly left at `1.06x` overscan; incoming frame wipes right-to-left
   * inside a clipped viewport with soft shadow bevel and subtle `1.05 -> 1.00` settle.
   */
  function curtainWipeTransition(t, tStart, dur) {
    const d = dur !== undefined ? dur : 0.36;
    const u = clamp((t - tStart) / Math.max(0.08, d), 0, 1);
    const p = EASE.aeSilk(u);
    return {
      u,
      p,
      // Outgoing stays >= 1.06x scaled while shifting only -32px max -> 100% edge-to-edge coverage!
      outScale: lerp(1.0, 1.06, p),
      outX: -lerp(0, 30, p),
      outDim: lerp(0.0, 0.24, p),
      // Incoming wipes cleanly right-to-left (Arabic RTL natural flow) with subtle overscan settle
      wipeX: lerp(1.0, 0.0, p),
      inScale: lerp(1.055, 1.0, p),
      inX: lerp(28, 0, p),
      edgeShadowPx: 54,
    };
  }

  /**
   * Overscanned Cinema Camera Depth Push Transition (`0.34s aeSilk`).
   * Both layers remain scale >= 1.00 so ZERO empty edge bar can ever appear; crossfade is
   * tightly focused in the fast optical-blur middle inflection (`u = 0.30..0.70`).
   */
  function depthZoomTransition(t, tStart, dur) {
    const d = dur !== undefined ? dur : 0.34;
    const u = clamp((t - tStart) / Math.max(0.08, d), 0, 1);
    const p = EASE.aeSilk(u);
    const cross = EASE.aeSilk(clamp((u - 0.30) / 0.40, 0, 1));
    const blurPeak = Math.sin(u * Math.PI) * 4.5;
    return {
      u,
      p,
      outScale: lerp(1.0, 1.15, p),
      outAlpha: 1.0 - cross,
      inScale: lerp(1.08, 1.0, p),
      inAlpha: cross,
      blurPx: blurPeak,
    };
  }

  /**
   * 40x Smoothness-Trained Overlapping Depth/Parallax Scene Transition (overscan-safe).
   */
  function parallaxTransition(t, tStart, dur) {
    const d = dur !== undefined ? dur : 0.42;
    const u = clamp((t - tStart) / Math.max(0.08, d), 0, 1);
    const p = EASE.aeSilk(u);
    const eps = 0.01;
    const vel = (EASE.aeSilk(clamp(u + eps, 0, 1)) - EASE.aeSilk(clamp(u - eps, 0, 1))) / (2 * eps);
    return {
      u,
      p,
      outX: -lerp(0, 260, p),
      outScale: lerp(1.0, 0.94, p),
      outAlpha: clamp(1.0 - p * 1.15, 0, 1),
      inX: lerp(220, 0, p),
      inScale: lerp(1.045, 1.0, p),
      inAlpha: clamp(EASE.aeSnappy(clamp((u - 0.08) / 0.84, 0, 1)), 0, 1),
      velocityNorm: clamp(vel / 2.2, 0, 1),
    };
  }

  /**
   * Universal 3-Phase Element Lifecycle (`Enter -> Living Hold -> [Anticipation] -> Intentional Exit`).
   * BANS abrupt `if (t < tEnd)` 1-frame disappearances and dead-still fade-outs for cards, badges,
   * 3D hardware, lower-thirds, split-lines, callouts, and imagery.
   *
   * Supported `exitMode` values (default `'whip_off'`):
   *   - `'whip_off'`: Accelerates cleanly from v=0 (`aeWhipIn`) along exit vector + scale taper + optical blur
   *   - `'mask_retract'`: Retracts behind clip mask (`clipProgress 1 -> 0` via `aeSilk`) + follow-through travel
   *   - `'recede_blur'`: Smooth depth recession (`scale -> 0.91`, `blurPx -> 8.5`, `aeGentleExit`)
   *   - `'contract_replace'`: Container contraction (`scale -> 0.92`, `clip -> 0.08`, `aeWhipIn`) for card swaps
   *   - `'occlude_hold'`: Keeps element alive & drifting while an incoming `curtainWipeTransition` covers it
   */
  function elementLifecycle(t, tIn, tOut, opts) {
    const o = opts || {};
    const exitMode   = o.exitMode || 'whip_off';
    const enterDur   = o.enterDur   !== undefined ? Math.max(0.05, o.enterDur)   : 0.36;
    const exitDur    = o.exitDur    !== undefined ? Math.max(0.05, o.exitDur)    : 0.22;
    const occludeDur = o.occludeDur !== undefined ? Math.max(0.05, o.occludeDur) : 0.38;
    const enterX     = o.enterX     !== undefined ? o.enterX     : 0;
    const enterY     = o.enterY     !== undefined ? o.enterY     : 32;
    const scaleIn    = o.scaleIn    !== undefined ? o.scaleIn    : 0.94;
    const blurIn     = o.blurIn     !== undefined ? o.blurIn     : 7.0;
    const rotInDeg   = o.rotInDeg   !== undefined ? o.rotInDeg   : 0;
    const driftX     = o.driftX     !== undefined ? o.driftX     : 0;
    const driftY     = o.driftY     !== undefined ? o.driftY     : -4.0;
    const scaleCreep = o.scaleCreep !== undefined ? o.scaleCreep : 0.006;
    const anticipation = Boolean(o.anticipation);
    const anticDur   = o.anticDur   !== undefined ? Math.max(0.02, o.anticDur) : 0.075;
    const anticScale = o.anticScale !== undefined ? o.anticScale : -0.018;
    const anticPull  = o.anticPull  !== undefined ? o.anticPull  : -0.16;
    const exitX      = o.exitX      !== undefined ? o.exitX      : 0;
    const exitY      = o.exitY      !== undefined
      ? o.exitY
      : (exitMode === 'mask_retract' ? -16 : (exitMode === 'recede_blur' ? -14 : -36));
    const rotOutDeg  = o.rotOutDeg  !== undefined ? o.rotOutDeg  : 0;
    const enterEase  = resolveEase(o.enterEase || 'aeSnappy');

    const hasOut = (tOut !== null && tOut !== undefined && Number.isFinite(tOut));
    const endLimit = !hasOut
      ? Infinity
      : (exitMode === 'occlude_hold' ? tOut + occludeDur : tOut + exitDur);

    if (t < tIn - 1e-4) {
      return {
        visible: false,
        phase: 'hidden',
        alpha: 0,
        dx: enterX,
        dy: enterY,
        scale: scaleIn,
        rotRad: (rotInDeg * Math.PI) / 180,
        blurPx: blurIn,
        clipProgress: 0,
        enterProgress: 0,
        exitProgress: 0,
      };
    }

    if (t > endLimit + 1e-4) {
      const endScale = exitMode === 'recede_blur'
        ? 0.91
        : (exitMode === 'contract_replace' ? 0.92 : (exitMode === 'occlude_hold' ? 1.0 : 0.96));
      return {
        visible: false,
        phase: 'hidden',
        alpha: 0,
        dx: exitX,
        dy: exitY,
        scale: endScale,
        rotRad: (rotOutDeg * Math.PI) / 180,
        blurPx: exitMode === 'recede_blur' ? 8.5 : (exitMode === 'occlude_hold' ? 0 : 5.5),
        clipProgress: 0,
        enterProgress: 1,
        exitProgress: 1,
      };
    }

    // Phase 1: Entrance + Continuous Living Drift (C1-smooth across Enter -> Hold)
    const age = Math.max(0, t - tIn);
    const uIn = clamp(age / enterDur, 0, 1);
    const eIn = enterEase(uIn);
    const creep = scaleCreep === 0 ? 0 : clamp(age * scaleCreep, -0.028, 0.028);

    let alpha = eIn;
    let dx = lerp(enterX, 0, eIn) + age * driftX;
    let dy = lerp(enterY, 0, eIn) + age * driftY;
    let scale = lerp(scaleIn, 1.0, eIn) + creep;
    let rotDeg = lerp(rotInDeg, 0, eIn);
    let blurPx = lerp(blurIn, 0, eIn);
    let clipProgress = eIn;
    let phase = uIn < 1 ? 'enter' : 'hold';
    let exitProgress = 0;

    // Optional Pre-Exit Anticipation (additive C1-continuous pull peaking smoothly at t = tOut)
    if (anticipation && hasOut && exitMode !== 'occlude_hold') {
      const anticStart = Math.max(tIn + enterDur, tOut - anticDur);
      const effAnticDur = Math.max(0, tOut - anticStart);
      if (effAnticDur > 0.005 && t > anticStart) {
        const uAnt = clamp((t - anticStart) / effAnticDur, 0, 1);
        const eAnt = EASE.aeEasy(uAnt);
        dx += exitX * anticPull * eAnt;
        dy += exitY * anticPull * eAnt;
        scale += anticScale * eAnt;
        if (t < tOut) {
          phase = 'anticipation';
        }
      }
    }

    // Phase 3: Intentional Exit Choreography
    if (hasOut && t >= tOut) {
      phase = 'exit';
      if (exitMode === 'occlude_hold') {
        exitProgress = clamp((t - tOut) / occludeDur, 0, 1);
      } else {
        const uOut = clamp((t - tOut) / exitDur, 0, 1);
        exitProgress = uOut;
        if (exitMode === 'mask_retract') {
          const eOut = EASE.aeSilk(uOut);
          clipProgress *= (1.0 - eOut);
          dx += lerp(0, exitX, eOut);
          dy += lerp(0, exitY, eOut);
          rotDeg += lerp(0, rotOutDeg, eOut);
          const tailFade = uOut > 0.75 ? EASE.aeSilk(clamp((uOut - 0.75) / 0.25, 0, 1)) : 0;
          alpha *= (1.0 - tailFade);
        } else if (exitMode === 'recede_blur') {
          const eOut = EASE.aeGentleExit(uOut);
          scale *= lerp(1.0, 0.91, eOut);
          blurPx += lerp(0, 8.5, eOut);
          dx += lerp(0, exitX, eOut);
          dy += lerp(0, exitY, eOut);
          rotDeg += lerp(0, rotOutDeg, eOut);
          alpha *= (1.0 - eOut);
        } else if (exitMode === 'contract_replace') {
          const eOut = EASE.aeWhipIn(uOut);
          scale *= lerp(1.0, 0.92, eOut);
          clipProgress *= lerp(1.0, 0.08, eOut);
          dx += lerp(0, exitX, eOut);
          dy += lerp(0, exitY, eOut);
          rotDeg += lerp(0, rotOutDeg, eOut);
          alpha *= (1.0 - eOut);
        } else {
          // Default `'whip_off'`: accelerating Easy-In departure along exit vector
          const eOut = EASE.aeWhipIn(uOut);
          dx += lerp(0, exitX, eOut);
          dy += lerp(0, exitY, eOut);
          scale *= lerp(1.0, 0.96, eOut);
          blurPx += lerp(0, 5.5, eOut);
          rotDeg += lerp(0, rotOutDeg, eOut);
          alpha *= (1.0 - eOut);
        }
      }
    }

    alpha = clamp(alpha, 0, 1);
    clipProgress = clamp(clipProgress, 0, 1);
    const visible = (exitMode === 'occlude_hold')
      ? (t >= tIn - 1e-4 && t <= endLimit + 1e-4 && alpha > 0.004)
      : (alpha > 0.004 && clipProgress > 0.002);

    return {
      visible,
      phase,
      alpha,
      dx,
      dy,
      scale,
      rotRad: (rotDeg * Math.PI) / 180,
      blurPx,
      clipProgress,
      enterProgress: uIn,
      exitProgress,
    };
  }

  /**
   * Staggered group lifecycle for multi-part cards, checklists, stats, and 3D card grids.
   * Ensures organic entrance stagger (`40-70ms`) AND cascading exit stagger (`35-60ms`)
   * so child layers NEVER vanish simultaneously on the exact same millisecond.
   */
  function staggerLifecycle(t, index, count, tIn, tOut, opts) {
    const o = opts || {};
    const safeCount = Math.max(1, count | 0);
    const safeIdx = clamp(index | 0, 0, safeCount - 1);
    const staggerIn  = o.staggerIn  !== undefined ? Math.max(0, o.staggerIn)  : 0.055;
    const staggerOut = o.staggerOut !== undefined ? Math.max(0, o.staggerOut) : 0.042;
    const exitOrder  = o.exitOrder  || 'first_out'; // 'first_out' | 'reverse'

    const denom = Math.max(1, safeCount - 1);
    const childTIn = tIn + safeIdx * staggerIn * (1.0 - 0.06 * (safeIdx / denom));
    let childTOut = tOut;
    if (tOut !== null && tOut !== undefined && Number.isFinite(tOut)) {
      const orderIdx = exitOrder === 'reverse' ? (safeCount - 1 - safeIdx) : safeIdx;
      childTOut = tOut + orderIdx * staggerOut;
    }
    return elementLifecycle(t, childTIn, childTOut, o);
  }

  /**
   * Pro motion handoff overlap calculator (`80-110ms` default `0.09s` overlap).
   * Returns `{ exitStart, nextEnterStart, overlapSec }` so outgoing exits and incoming
   * entrances cross cleanly in mid-air instead of leaving dead pauses or hard pop cuts.
   */
  function handoffOverlap(tBeatEnd, opts) {
    const o = opts || {};
    const overlapSec = o.overlapSec !== undefined ? Math.max(0, o.overlapSec) : 0.09;
    const breathSec  = o.breathSec  !== undefined ? Math.max(0, o.breathSec)  : 0;
    return {
      exitStart: tBeatEnd - overlapSec,
      nextEnterStart: tBeatEnd + breathSec,
      overlapSec,
    };
  }

  global.AEMotion = {
    clamp,
    lerp,
    makeBezier,
    EASE,
    kf,
    elementLifecycle,
    staggerLifecycle,
    handoffOverlap,
    phrasePresence,
    colorCurtain,
    softWashCurtain,
    curtainWipeTransition,
    depthZoomTransition,
    parallaxTransition,
    version: '2.2.0',
  };
})(typeof window !== 'undefined' ? window : globalThis);
