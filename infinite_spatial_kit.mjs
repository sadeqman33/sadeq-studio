/**
 * Sadeq Studio — 0-Cut Infinite Spatial 3D Artboard & PBR Metaphor Kit (`infinite_spatial_kit.mjs`).
 *
 * Powers `custom-infinite-spatial-3d-canvas` with:
 *   - Analytical pixel-locked 2D <-> Three.js 3D camera synchronization across 12,000px+ artboards
 *   - `aeHeroWhip` 0-cut spatial camera whip schedules + mid-whip optical zoom inertia + 14x shutter trigger
 *   - 8 reusable RoomEnvironment Three.js PBR 3D metaphor builders (Four-Wing Prism, Liquid-Chrome Cursor,
 *     Chess Knight & Pawn knockdown, authentic Arabic `؟` 3D, Glowing Obsidian Squircle, Liquid-Chrome "0",
 *     After Effects Bezier Keyframe Diamond, and Emerald Shutter Hourglass)
 *   - 2D precision Orbital Radar backdrop & After Effects Marquee selection HUD helpers
 */

function clamp(x, a, b) {
  return x < a ? a : (x > b ? b : x);
}

/**
 * Compute exact perspective camera Z distance so 1 Three.js world unit equals `pxPerUnit`
 * pixels on a `heightPx`-tall 2D canvas at world `z = 0`.
 */
export function computePixelLockedCameraZ(heightPx = 1920, pxPerUnit = 120.0, fovDeg = 36) {
  const halfHeightUnits = heightPx / (2 * pxPerUnit);
  const halfFovRad = (fovDeg * Math.PI) / 360;
  return halfHeightUnits / Math.tan(halfFovRad);
}

/**
 * Convert an infinite 2D artboard station `{ x, y }` plus pixel offset `(ox, oy)` into Three.js world coordinates.
 */
export function worldPosFromStation(THREE, station, ox = 0, oy = 0, oz = 0, pxPerUnit = 120.0) {
  const sx = (station && Number.isFinite(station.x)) ? station.x : 0;
  const sy = (station && Number.isFinite(station.y)) ? station.y : 0;
  return new THREE.Vector3((sx + ox) / pxPerUnit, -(sy + oy) / pxPerUnit, oz);
}

/**
 * Build a 0-cut infinite spatial camera schedule from an ordered array of stations:
 *   `[{ id, x, y, whipStart, whipDur? }, ...]`
 *
 * Returns `{ whips, camXKeys, camYKeys, isTransitionWindow(t), getCameraState(t, AEMotion) }`.
 * - Uses `aeHeroWhip` between stations + `aeEasy` settle holds.
 * - Adds gentle continuous orbital breathing drift (`frozen_frames == 0`) and a `-5.5%`
 *   mid-whip optical zoom pullback pulse for physical cinema-rig inertia.
 */
export function buildSpatialCameraSchedule(stationsList, opts = {}) {
  const stations = Array.isArray(stationsList) && stationsList.length
    ? stationsList
    : [{ id: 'S1', x: 0, y: 0 }];
  const defaultWhipDur = opts.whipDur != null ? opts.whipDur : 0.38;
  const duration = opts.duration != null ? opts.duration : 24.0;
  const zoomDipAmp = opts.zoomDipAmp != null ? opts.zoomDipAmp : 0.055;
  const driftAmpX = opts.driftAmpX != null ? opts.driftAmpX : 6.5;
  const driftAmpY = opts.driftAmpY != null ? opts.driftAmpY : 5.5;

  const whips = [];
  const camXKeys = [{ t: 0.0, v: stations[0].x, ease: 'aeHeroWhip' }];
  const camYKeys = [{ t: 0.0, v: stations[0].y, ease: 'aeHeroWhip' }];

  for (let i = 1; i < stations.length; i++) {
    const prev = stations[i - 1];
    const curr = stations[i];
    const start = Number.isFinite(curr.whipStart) ? curr.whipStart : (i * 2.4);
    const dur = Number.isFinite(curr.whipDur) ? curr.whipDur : defaultWhipDur;
    whips.push({ start, dur, from: prev.id || `S${i}`, to: curr.id || `S${i + 1}` });

    camXKeys.push({ t: start, v: prev.x, ease: 'aeEasy' });
    camXKeys.push({ t: start + dur, v: curr.x, ease: 'aeHeroWhip' });
    camYKeys.push({ t: start, v: prev.y, ease: 'aeEasy' });
    camYKeys.push({ t: start + dur, v: curr.y, ease: 'aeHeroWhip' });
  }

  const last = stations[stations.length - 1];
  const endT = Math.max(duration, (whips.length ? whips[whips.length - 1].start + whips[whips.length - 1].dur : 0) + 1.0);
  camXKeys.push({ t: endT, v: last.x, ease: 'aeEasy' });
  camYKeys.push({ t: endT, v: last.y, ease: 'aeEasy' });

  function fallbackKf(t, keys) {
    if (t <= keys[0].t) return keys[0].v;
    for (let i = 1; i < keys.length; i++) {
      if (t <= keys[i].t) {
        const k0 = keys[i - 1];
        const k1 = keys[i];
        const u = clamp((t - k0.t) / Math.max(0.0001, k1.t - k0.t), 0, 1);
        const s = u * u * (3 - 2 * u);
        return k0.v + (k1.v - k0.v) * s;
      }
    }
    return keys[keys.length - 1].v;
  }

  function isTransitionWindow(t) {
    for (let i = 0; i < whips.length; i++) {
      const w = whips[i];
      if (t >= w.start - 0.025 && t <= w.start + w.dur + 0.04) return true;
    }
    return false;
  }

  function getCameraState(t, AEMotion = null) {
    const ae = AEMotion || (typeof globalThis !== 'undefined' ? globalThis.AEMotion : null);
    const baseX = (ae && typeof ae.kf === 'function') ? ae.kf(t, camXKeys) : fallbackKf(t, camXKeys);
    const baseY = (ae && typeof ae.kf === 'function') ? ae.kf(t, camYKeys) : fallbackKf(t, camYKeys);

    const driftX = Math.sin(t * 0.95) * driftAmpX;
    const driftY = Math.cos(t * 0.78) * driftAmpY;

    let whipZoomDip = 0;
    for (let i = 0; i < whips.length; i++) {
      const w = whips[i];
      if (t >= w.start && t <= w.start + w.dur) {
        const u = (t - w.start) / Math.max(0.001, w.dur);
        whipZoomDip = Math.max(whipZoomDip, Math.sin(u * Math.PI) * zoomDipAmp);
      }
    }

    const finaleStart = whips.length ? (whips[whips.length - 1].start + whips[whips.length - 1].dur) : 0;
    const endPush = t > finaleStart
      ? clamp((t - finaleStart) / Math.max(0.5, endT - finaleStart), 0, 1) * 0.042
      : 0;

    return {
      x: baseX + driftX,
      y: baseY + driftY,
      zoom: 1.0 - whipZoomDip + endPush,
      whipActive: isTransitionWindow(t),
    };
  }

  return { whips, camXKeys, camYKeys, isTransitionWindow, getCameraState };
}

/**
 * Shared RoomEnvironment PBR material suite for dark obsidian spatial motion films.
 */
export function createSpatialPBRMaterials(THREE, opts = {}) {
  const accentHex = opts.accentHex || '#34B8FF';
  const rimHex = opts.rimHex || '#52C7FF';
  const emeraldHex = opts.emeraldHex || '#1CE880';

  return {
    liquidChrome: new THREE.MeshPhysicalMaterial({
      color: '#EEF5FF',
      metalness: 1.0,
      roughness: 0.055,
      clearcoat: 1.0,
      clearcoatRoughness: 0.04,
      envMapIntensity: 2.25,
    }),
    glossyCyan: new THREE.MeshPhysicalMaterial({
      color: accentHex,
      emissive: '#08325C',
      emissiveIntensity: 0.65,
      metalness: 0.18,
      roughness: 0.09,
      clearcoat: 1.0,
      clearcoatRoughness: 0.04,
      reflectivity: 1.0,
      envMapIntensity: 1.85,
    }),
    glossyIndigo: new THREE.MeshPhysicalMaterial({
      color: '#4B9CFF',
      emissive: '#171C68',
      emissiveIntensity: 0.72,
      metalness: 0.28,
      roughness: 0.08,
      clearcoat: 1.0,
      clearcoatRoughness: 0.03,
      envMapIntensity: 1.95,
    }),
    pureWhiteGloss: new THREE.MeshPhysicalMaterial({
      color: '#F8FBFF',
      emissive: '#222A38',
      emissiveIntensity: 0.32,
      metalness: 0.06,
      roughness: 0.11,
      clearcoat: 1.0,
      clearcoatRoughness: 0.05,
      envMapIntensity: 1.45,
    }),
    obsidianPiano: new THREE.MeshPhysicalMaterial({
      color: '#0E121B',
      metalness: 0.24,
      roughness: 0.08,
      clearcoat: 1.0,
      clearcoatRoughness: 0.04,
      envMapIntensity: 1.75,
    }),
    glowingCyanRim: new THREE.MeshPhysicalMaterial({
      color: rimHex,
      emissive: '#2DAEFF',
      emissiveIntensity: 1.35,
      metalness: 0.35,
      roughness: 0.12,
      clearcoat: 1.0,
    }),
    emeraldGlass: new THREE.MeshPhysicalMaterial({
      color: emeraldHex,
      emissive: '#074D28',
      emissiveIntensity: 0.85,
      metalness: 0.16,
      roughness: 0.07,
      clearcoat: 1.0,
      clearcoatRoughness: 0.03,
      envMapIntensity: 2.0,
    }),
  };
}

function makeCurvedFourWingShape(THREE, outerR = 1.42, innerR = 0.34) {
  const s = new THREE.Shape();
  for (let i = 0; i < 4; i++) {
    const a0 = (i * Math.PI) / 2;
    const aMid = a0 + Math.PI / 4;
    const a1 = ((i + 1) * Math.PI) / 2;
    const x0 = Math.cos(a0) * outerR;
    const y0 = Math.sin(a0) * outerR;
    const xm = Math.cos(aMid) * innerR;
    const ym = Math.sin(aMid) * innerR;
    const x1 = Math.cos(a1) * outerR;
    const y1 = Math.sin(a1) * outerR;
    if (i === 0) s.moveTo(x0, y0);
    s.quadraticCurveTo(xm * 1.06, ym * 1.06, x1, y1);
  }
  s.closePath();
  return s;
}

/**
 * 1. Sculpted 4-Wing Curved Prism Emblem (morphs smoothly from matte 2D white -> 3D cyan/chrome).
 */
export function buildFourWingPrismEmblem3D(THREE, opts = {}) {
  const mats = opts.materials || createSpatialPBRMaterials(THREE, opts);
  const petalMat = opts.petalMat || mats.pureWhiteGloss;
  const ringMat = opts.ringMat || mats.liquidChrome;
  const coreMat = opts.coreMat || mats.glowingCyanRim;
  const scale = opts.scale != null ? opts.scale : 1.0;

  const g = new THREE.Group();
  const starGeo = new THREE.ExtrudeGeometry(makeCurvedFourWingShape(THREE, 1.42, 0.34), {
    depth: 0.34,
    bevelEnabled: true,
    bevelThickness: 0.14,
    bevelSize: 0.11,
    bevelSegments: 8,
    curveSegments: 28,
  });
  if (typeof starGeo.center === 'function') starGeo.center();
  const starMesh = new THREE.Mesh(starGeo, petalMat);
  g.add(starMesh);

  const subGeo = new THREE.ExtrudeGeometry(makeCurvedFourWingShape(THREE, 0.92, 0.24), {
    depth: 0.20,
    bevelEnabled: true,
    bevelThickness: 0.08,
    bevelSize: 0.07,
    bevelSegments: 6,
    curveSegments: 20,
  });
  if (typeof subGeo.center === 'function') subGeo.center();
  const subMesh = new THREE.Mesh(subGeo, ringMat);
  subMesh.rotation.z = Math.PI / 4;
  subMesh.position.z = -0.04;
  g.add(subMesh);

  const ring = new THREE.Mesh(new THREE.TorusGeometry(0.46, 0.065, 24, 64), ringMat);
  ring.position.z = 0.20;
  g.add(ring);

  const core = new THREE.Mesh(new THREE.SphereGeometry(0.20, 28, 28), coreMat);
  core.position.z = 0.22;
  g.add(core);

  if (g.scale && typeof g.scale.setScalar === 'function') g.scale.setScalar(scale);
  return { group: g, starMesh, subMesh, ring, core };
}

/**
 * 2. Sculpted 3D Liquid-Chrome Pointer Cursor (for dragging live After Effects marquees).
 */
export function buildLiquidChromeCursor3D(THREE, opts = {}) {
  const mats = opts.materials || createSpatialPBRMaterials(THREE, opts);
  const g = new THREE.Group();
  const s = new THREE.Shape();
  s.moveTo(0.0, 0.0);
  s.lineTo(0.0, -1.16);
  s.lineTo(0.29, -0.88);
  s.lineTo(0.49, -1.30);
  s.lineTo(0.69, -1.21);
  s.lineTo(0.48, -0.78);
  s.lineTo(0.86, -0.77);
  s.closePath();

  const geo = new THREE.ExtrudeGeometry(s, {
    depth: 0.16,
    bevelEnabled: true,
    bevelThickness: 0.065,
    bevelSize: 0.045,
    bevelSegments: 6,
  });
  if (typeof geo.translate === 'function') geo.translate(0, 0, -0.08);
  const chromeMesh = new THREE.Mesh(geo, opts.material || mats.liquidChrome);
  const rimMesh = new THREE.Mesh(geo, opts.rimMaterial || mats.glowingCyanRim);
  if (rimMesh.scale && typeof rimMesh.scale.set === 'function') rimMesh.scale.set(1.055, 1.055, 0.45);
  rimMesh.position.z = -0.09;
  g.add(chromeMesh, rimMesh);
  if (g.scale && typeof g.scale.setScalar === 'function') g.scale.setScalar(opts.scale != null ? opts.scale : 1.26);
  return g;
}

/**
 * 3. Glossy 3D Chess Knight & Porcelain-White Chess Pawn knockdown pair.
 */
export function buildChessKnightAndPawn3D(THREE, opts = {}) {
  const mats = opts.materials || createSpatialPBRMaterials(THREE, opts);
  const root = new THREE.Group();

  const pawnPivot = new THREE.Group();
  const pPts = [
    new THREE.Vector2(0.00, 0.00),
    new THREE.Vector2(0.56, 0.00),
    new THREE.Vector2(0.56, 0.14),
    new THREE.Vector2(0.46, 0.24),
    new THREE.Vector2(0.36, 0.36),
    new THREE.Vector2(0.24, 0.72),
    new THREE.Vector2(0.20, 1.12),
    new THREE.Vector2(0.33, 1.18),
    new THREE.Vector2(0.33, 1.26),
    new THREE.Vector2(0.18, 1.32),
    new THREE.Vector2(0.00, 1.34),
  ];
  const pawnBody = new THREE.Mesh(new THREE.LatheGeometry(pPts, 48), opts.pawnMaterial || mats.pureWhiteGloss);
  const pawnHead = new THREE.Mesh(new THREE.SphereGeometry(0.33, 36, 36), opts.pawnMaterial || mats.pureWhiteGloss);
  pawnHead.position.y = 1.60;
  pawnPivot.add(pawnBody, pawnHead);
  if (pawnPivot.scale && typeof pawnPivot.scale.setScalar === 'function') pawnPivot.scale.setScalar(1.08);

  const knightGroup = new THREE.Group();
  const kBase = [
    new THREE.Vector2(0.00, 0.00),
    new THREE.Vector2(0.66, 0.00),
    new THREE.Vector2(0.66, 0.16),
    new THREE.Vector2(0.55, 0.28),
    new THREE.Vector2(0.48, 0.44),
    new THREE.Vector2(0.42, 0.56),
    new THREE.Vector2(0.00, 0.58),
  ];
  const pedestal = new THREE.Mesh(new THREE.LatheGeometry(kBase, 48), opts.knightMaterial || mats.glossyCyan);
  const ks = new THREE.Shape();
  ks.moveTo(0.40, 0.50);
  ks.bezierCurveTo(0.58, 0.92, 0.56, 1.66, 0.16, 2.02);
  ks.lineTo(0.05, 2.34);
  ks.lineTo(-0.14, 2.04);
  ks.bezierCurveTo(-0.42, 1.88, -0.68, 1.56, -0.76, 1.36);
  ks.bezierCurveTo(-0.80, 1.24, -0.66, 1.12, -0.46, 1.16);
  ks.bezierCurveTo(-0.28, 1.20, -0.14, 1.28, -0.10, 1.18);
  ks.bezierCurveTo(-0.18, 0.96, -0.34, 0.74, -0.38, 0.50);
  ks.closePath();

  const kHeadGeo = new THREE.ExtrudeGeometry(ks, {
    depth: 0.44,
    bevelEnabled: true,
    bevelThickness: 0.14,
    bevelSize: 0.11,
    bevelSegments: 8,
    curveSegments: 24,
  });
  if (typeof kHeadGeo.translate === 'function') kHeadGeo.translate(0, 0, -0.22);
  const kHead = new THREE.Mesh(kHeadGeo, opts.knightMaterial || mats.glossyCyan);
  const kCollar = new THREE.Mesh(new THREE.TorusGeometry(0.45, 0.055, 20, 48), mats.liquidChrome);
  kCollar.rotation.x = Math.PI / 2;
  kCollar.position.y = 0.52;
  knightGroup.add(pedestal, kHead, kCollar);
  if (knightGroup.scale && typeof knightGroup.scale.setScalar === 'function') knightGroup.scale.setScalar(1.20);

  root.add(pawnPivot, knightGroup);
  return { group: root, pawnPivot, knightGroup };
}

/**
 * 4. Authentic Right-Opening Arabic Question Mark (`؟`) 3D PBR Tube + Rounded Caps & Dot.
 */
export function buildArabicQuestionMark3D(THREE, opts = {}) {
  const mats = opts.materials || createSpatialPBRMaterials(THREE, opts);
  const mat = opts.material || mats.glossyCyan;
  const g = new THREE.Group();
  const qCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3( 0.42,  0.46,  0.00),
    new THREE.Vector3( 0.34,  0.84,  0.06),
    new THREE.Vector3(-0.04,  0.96,  0.04),
    new THREE.Vector3(-0.42,  0.76, -0.02),
    new THREE.Vector3(-0.44,  0.34, -0.04),
    new THREE.Vector3(-0.08,  0.04,  0.02),
    new THREE.Vector3( 0.04, -0.30,  0.04),
  ]);
  g.add(new THREE.Mesh(new THREE.TubeGeometry(qCurve, 64, 0.215, 24, false), mat));
  const capStart = new THREE.Mesh(new THREE.SphereGeometry(0.215, 24, 24), mat);
  capStart.position.set(0.42, 0.46, 0.0);
  const capEnd = new THREE.Mesh(new THREE.SphereGeometry(0.215, 24, 24), mat);
  capEnd.position.set(0.04, -0.30, 0.04);
  const dot = new THREE.Mesh(new THREE.SphereGeometry(0.24, 32, 32), mat);
  dot.position.set(0.04, -0.88, 0.04);
  g.add(capStart, capEnd, dot);
  if (g.scale && typeof g.scale.setScalar === 'function') g.scale.setScalar(opts.scale != null ? opts.scale : 1.08);
  return g;
}

/**
 * 5. Puffy Rim-Lit Obsidian Piano-Gloss 3D App Squircle with Glowing Perimeter Bevel.
 */
export function buildGlowingSquircleIcon3D(THREE, RoundedBoxGeometry, opts = {}) {
  const mats = opts.materials || createSpatialPBRMaterials(THREE, opts);
  const g = new THREE.Group();
  const bodyGeo = RoundedBoxGeometry
    ? new RoundedBoxGeometry(2.75, 2.75, 0.88, 12, 0.62)
    : new THREE.BoxGeometry(2.75, 2.75, 0.88);
  g.add(new THREE.Mesh(bodyGeo, opts.bodyMaterial || mats.obsidianPiano));

  const rimShape = new THREE.Shape();
  const rw = 1.38;
  const rr = 0.56;
  rimShape.moveTo(-rw + rr, -rw);
  rimShape.lineTo(rw - rr, -rw);
  rimShape.quadraticCurveTo(rw, -rw, rw, -rw + rr);
  rimShape.lineTo(rw, rw - rr);
  rimShape.quadraticCurveTo(rw, rw, rw - rr, rw);
  rimShape.lineTo(-rw + rr, rw);
  rimShape.quadraticCurveTo(-rw, rw, -rw, rw - rr);
  rimShape.lineTo(-rw, -rw + rr);
  rimShape.quadraticCurveTo(-rw, -rw, -rw + rr, -rw);

  const rimPts = (typeof rimShape.getPoints === 'function' ? rimShape.getPoints(64) : []).map(
    (p) => new THREE.Vector3(p.x, p.y, 0.14)
  );
  if (rimPts.length >= 3) {
    const rimCurve = new THREE.CatmullRomCurve3(rimPts, true);
    g.add(new THREE.Mesh(new THREE.TubeGeometry(rimCurve, 96, 0.055, 16, true), opts.rimMaterial || mats.glowingCyanRim));
  }

  const inner = buildFourWingPrismEmblem3D(THREE, { materials: mats, scale: 0.62 });
  inner.group.position.z = 0.42;
  g.add(inner.group);
  return g;
}

/**
 * 6. Liquid-Chrome 3D Stadium-Squircle "0" Ring (for "من الصفر" / "from zero" radar station).
 */
export function buildLiquidChromeZero3D(THREE, opts = {}) {
  const mats = opts.materials || createSpatialPBRMaterials(THREE, opts);
  const g = new THREE.Group();
  const pts = [];
  const N = 72;
  for (let i = 0; i < N; i++) {
    const a = (i / N) * Math.PI * 2;
    const x = Math.cos(a) * 0.72;
    const y = Math.sin(a) * 1.18;
    const sx = Math.sign(x) * Math.pow(Math.abs(x / 0.72), 0.86) * 0.72;
    const sy = Math.sign(y) * Math.pow(Math.abs(y / 1.18), 0.86) * 1.18;
    pts.push(new THREE.Vector3(sx, sy, 0));
  }
  const zeroCurve = new THREE.CatmullRomCurve3(pts, true);
  g.add(new THREE.Mesh(new THREE.TubeGeometry(zeroCurve, 128, 0.30, 32, true), opts.material || mats.liquidChrome));
  if (g.scale && typeof g.scale.setScalar === 'function') g.scale.setScalar(opts.scale != null ? opts.scale : 1.06);
  return g;
}

/**
 * 7. Glossy Puffy After Effects Bezier Keyframe Diamond + Tilted Chrome Orbital Ring.
 */
export function buildBezierKeyframeDiamond3D(THREE, opts = {}) {
  const mats = opts.materials || createSpatialPBRMaterials(THREE, opts);
  const g = new THREE.Group();
  const dShape = new THREE.Shape();
  dShape.moveTo(0, 1.48);
  dShape.quadraticCurveTo(0.28, 0.38, 1.18, 0);
  dShape.quadraticCurveTo(0.28, -0.38, 0, -1.48);
  dShape.quadraticCurveTo(-0.28, -0.38, -1.18, 0);
  dShape.quadraticCurveTo(-0.28, 0.38, 0, 1.48);

  const dGeo = new THREE.ExtrudeGeometry(dShape, {
    depth: 0.48,
    bevelEnabled: true,
    bevelThickness: 0.22,
    bevelSize: 0.16,
    bevelSegments: 10,
    curveSegments: 24,
  });
  if (typeof dGeo.center === 'function') dGeo.center();
  const diamond = new THREE.Mesh(dGeo, opts.material || mats.glossyIndigo);
  const orbit = new THREE.Mesh(new THREE.TorusGeometry(0.96, 0.055, 20, 64), mats.liquidChrome);
  if (orbit.rotation && typeof orbit.rotation.set === 'function') orbit.rotation.set(0.65, 0.35, 0);
  g.add(diamond, orbit);
  if (g.scale && typeof g.scale.setScalar === 'function') g.scale.setScalar(opts.scale != null ? opts.scale : 0.95);
  return g;
}

/**
 * 8. Emerald-Glass & Liquid-Chrome 3D Shutter Hourglass (for climax speed/60fps beats).
 */
export function buildShutterHourglass3D(THREE, opts = {}) {
  const mats = opts.materials || createSpatialPBRMaterials(THREE, opts);
  const g = new THREE.Group();
  const hgPts = [
    new THREE.Vector2(0.00, -0.82),
    new THREE.Vector2(0.46, -0.82),
    new THREE.Vector2(0.46, -0.66),
    new THREE.Vector2(0.36, -0.36),
    new THREE.Vector2(0.11,  0.00),
    new THREE.Vector2(0.36,  0.36),
    new THREE.Vector2(0.46,  0.66),
    new THREE.Vector2(0.46,  0.82),
    new THREE.Vector2(0.00,  0.82),
  ];
  const glass = new THREE.Mesh(new THREE.LatheGeometry(hgPts, 48), opts.glassMaterial || mats.emeraldGlass);
  const topCap = new THREE.Mesh(new THREE.CylinderGeometry(0.52, 0.52, 0.12, 40), mats.liquidChrome);
  topCap.position.y = 0.85;
  const botCap = new THREE.Mesh(new THREE.CylinderGeometry(0.52, 0.52, 0.12, 40), mats.liquidChrome);
  botCap.position.y = -0.85;
  g.add(glass, topCap, botCap);
  if (g.scale && typeof g.scale.setScalar === 'function') g.scale.setScalar(opts.scale != null ? opts.scale : 1.04);
  return g;
}

/**
 * 2D Precision Orbital Radar Backdrop (glow halo + dashed concentric rings + rotating calibration ticks + sparkles).
 */
export function drawOrbitalRadarBackdrop2D(
  ctx,
  cx,
  cy,
  t = 0,
  {
    radii = [235, 325, 420],
    color = '255,255,255',
    accentColor = '82,199,255',
    tickRadius = 290,
    tickCount = 48,
    alpha = 1.0,
  } = {}
) {
  if (alpha <= 0.01) return;
  ctx.save();
  ctx.translate(cx, cy);
  ctx.globalAlpha = clamp(alpha, 0, 1);

  const outerR = radii[radii.length - 1] * 1.15;
  const glow = ctx.createRadialGradient(0, 0, 20, 0, 0, outerR);
  glow.addColorStop(0.0, `rgba(${accentColor},0.16)`);
  glow.addColorStop(0.45, `rgba(${accentColor},0.05)`);
  glow.addColorStop(1.0, `rgba(${accentColor},0)`);
  ctx.fillStyle = glow;
  ctx.beginPath();
  ctx.arc(0, 0, outerR, 0, Math.PI * 2);
  ctx.fill();

  radii.forEach((r, idx) => {
    ctx.beginPath();
    ctx.strokeStyle = `rgba(${color},${(0.11 - idx * 0.024).toFixed(3)})`;
    ctx.lineWidth = idx === 0 ? 1.5 : 1.1;
    if (idx === 1) ctx.setLineDash([4, 9]);
    else ctx.setLineDash([]);
    ctx.arc(0, 0, r, 0, Math.PI * 2);
    ctx.stroke();
  });
  ctx.setLineDash([]);

  ctx.save();
  ctx.rotate(t * 0.14);
  for (let i = 0; i < tickCount; i++) {
    const a = (i / tickCount) * Math.PI * 2;
    const isMajor = i % 6 === 0;
    const len = isMajor ? 14 : 6;
    ctx.strokeStyle = isMajor ? `rgba(${accentColor},0.34)` : `rgba(${color},0.14)`;
    ctx.lineWidth = isMajor ? 1.8 : 1.0;
    ctx.beginPath();
    ctx.moveTo(Math.cos(a) * tickRadius, Math.sin(a) * tickRadius);
    ctx.lineTo(Math.cos(a) * (tickRadius + len), Math.sin(a) * (tickRadius + len));
    ctx.stroke();
  }
  ctx.restore();

  const stars = [
    { a: -0.55, d: radii[0] * 1.08, s: 13, ph: 0.4 },
    { a:  2.42, d: radii[1] * 1.02, s: 10, ph: 1.9 },
    { a:  0.85, d: radii[1] * 1.12, s:  8, ph: 3.1 },
    { a: -2.25, d: radii[0] * 0.96, s:  9, ph: 4.5 },
  ];
  stars.forEach((st) => {
    const tw = 0.42 + 0.58 * (0.5 + 0.5 * Math.sin(t * 3.1 + st.ph));
    const sx = Math.cos(st.a) * st.d;
    const sy = Math.sin(st.a) * st.d;
    ctx.save();
    ctx.translate(sx, sy);
    ctx.globalAlpha = clamp(alpha * tw, 0, 1);
    ctx.fillStyle = '#FFFFFF';
    ctx.beginPath();
    const inner = st.s * 0.22;
    for (let k = 0; k < 8; k++) {
      const ka = (k * Math.PI) / 4;
      const rad = k % 2 === 0 ? st.s : inner;
      const px = Math.cos(ka) * rad;
      const py = Math.sin(ka) * rad;
      if (k === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  });

  ctx.restore();
}

/**
 * 2D After Effects Dashed Selection Marquee with Corner Handles & Dimension Pill Badge (`1080×1920 · 60fps`).
 */
export function drawAEMarqueeSelection2D(
  ctx,
  x,
  y,
  w,
  h,
  badgeText = '1080×1920 · 60fps',
  {
    strokeColor = '#52C7FF',
    fillColor = 'rgba(52, 184, 255, 0.08)',
    alpha = 1.0,
    dashOffset = 0,
  } = {}
) {
  if (alpha <= 0.01 || w <= 4 || h <= 4) return;
  ctx.save();
  ctx.globalAlpha = clamp(alpha, 0, 1);

  ctx.fillStyle = fillColor;
  ctx.fillRect(x, y, w, h);

  ctx.strokeStyle = strokeColor;
  ctx.lineWidth = 2.2;
  ctx.setLineDash([10, 8]);
  ctx.lineDashOffset = dashOffset;
  ctx.strokeRect(x, y, w, h);
  ctx.setLineDash([]);

  // 4 corner anchor handles
  const hs = 9;
  const corners = [
    [x, y],
    [x + w, y],
    [x, y + h],
    [x + w, y + h],
  ];
  ctx.fillStyle = '#FFFFFF';
  ctx.strokeStyle = strokeColor;
  ctx.lineWidth = 2;
  corners.forEach(([cx, cy]) => {
    ctx.fillRect(cx - hs * 0.5, cy - hs * 0.5, hs, hs);
    ctx.strokeRect(cx - hs * 0.5, cy - hs * 0.5, hs, hs);
  });

  // Top-left technical spec pill badge
  if (badgeText) {
    ctx.font = '700 18px "SF Mono", "Montserrat", monospace';
    const tw = (ctx.measureText(badgeText).width || 160) + 22;
    ctx.fillStyle = strokeColor;
    ctx.fillRect(x, y - 30, tw, 24);
    ctx.fillStyle = '#08101A';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(badgeText, x + 11, y - 18);
  }
  ctx.restore();
}
