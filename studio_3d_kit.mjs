/**
 * Sadeq Studio — Real 3D Hardware & Authentic iOS UI Kit (`studio_3d_kit.mjs`)
 *
 * Built from Sadeq Ammar's permanent craft directive:
 *   - NEVER ship flat 2D rounded-rectangle "fake phones" or flat swatch decks.
 *   - Use real Three.js PBR Brushed-Titanium 3D hardware (bevelled chassis, physical
 *     side buttons, antenna seams, glossy glass bezel, clearcoat specular sheen,
 *     contact shadow, and Retina 1024x2224 CanvasTexture screens).
 *   - Pair with `ae_motion_kit.js` (Graph-Editor Easy-In/Easy-Out keyframes) and
 *     `render_shutter_3d.mjs` (180-degree optical shutter motion blur).
 */

export function makeCanvas(w, h) {
  const cv = document.createElement('canvas');
  cv.width = w;
  cv.height = h;
  return [cv, cv.getContext('2d')];
}

export function rr(c, x, y, w, h, r) {
  const rad = Math.min(r, Math.abs(w) * 0.5, Math.abs(h) * 0.5);
  c.beginPath();
  c.moveTo(x + rad, y);
  c.lineTo(x + w - rad, y);
  c.quadraticCurveTo(x + w, y, x + w, y + rad);
  c.lineTo(x + w, y + h - rad);
  c.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  c.lineTo(x + rad, y + h);
  c.quadraticCurveTo(x, y + h, x, y + h - rad);
  c.lineTo(x, y + rad);
  c.quadraticCurveTo(x, y, x + rad, y);
  c.closePath();
}

export function drawCover(c, img, x, y, w, h, focusY = 0.5) {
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
  c.drawImage(img, dx, dy, dw, dh);
}

export function drawArabicText(
  c,
  str,
  x,
  y,
  { size = 64, w = 800, family = 'Alexandria', color = '#FFFFFF', align = 'center', dir = 'rtl', alpha = 1 } = {}
) {
  if (!str || alpha <= 0.002) return;
  c.save();
  c.direction = dir;
  c.globalAlpha = Math.max(0, Math.min(1, alpha));
  c.font = `${w} ${size}px "${family}", -apple-system, sans-serif`;
  c.textAlign = align;
  c.textBaseline = 'middle';
  c.fillStyle = color;
  c.fillText(str, x, y);
  c.restore();
}

export function drawConcentricArcs(
  c,
  cx,
  cy,
  startR,
  count,
  step,
  strokeStyle,
  lw = 4,
  alpha = 1,
  startA = 0,
  endA = Math.PI * 2
) {
  c.save();
  c.strokeStyle = strokeStyle;
  c.lineWidth = lw;
  c.globalAlpha = alpha;
  for (let i = 0; i < count; i++) {
    c.beginPath();
    c.arc(cx, cy, startR + i * step, startA, endA);
    c.stroke();
  }
  c.restore();
}

export function drawIOSStatusBar(c, cw, darkText = true, includeIsland = true, timeStr = '9:41') {
  const col = darkText ? '#0A0D14' : '#FFFFFF';
  c.save();
  c.fillStyle = col;
  c.font = '700 40px -apple-system, "SF Pro Text", sans-serif';
  c.textAlign = 'center';
  c.textBaseline = 'middle';
  c.fillText(timeStr, cw * 0.165, 80);

  // Signal bars
  const sx = cw * 0.725;
  const sy = 92;
  for (let i = 0; i < 4; i++) {
    const bh = 11 + i * 6;
    rr(c, sx + i * 11, sy - bh, 7, bh, 2);
    c.fill();
  }
  // Wi-Fi arcs
  c.strokeStyle = col;
  c.lineWidth = 4.5;
  c.lineCap = 'round';
  const wx = cw * 0.805;
  const wy = 90;
  [18, 12, 6].forEach((r) => {
    c.beginPath();
    c.arc(wx, wy, r, -Math.PI * 0.78, -Math.PI * 0.22);
    c.stroke();
  });
  c.beginPath();
  c.arc(wx, wy - 1, 3, 0, Math.PI * 2);
  c.fill();

  // Battery glyph
  const bx = cw * 0.848;
  const by = 66;
  c.lineWidth = 3.2;
  rr(c, bx, by, 58, 28, 7);
  c.stroke();
  rr(c, bx + 5, by + 5, 42, 18, 4);
  c.fill();
  rr(c, bx + 61, by + 8, 4, 12, 2);
  c.fill();

  if (includeIsland) {
    rr(c, cw * 0.5 - 142, 46, 284, 76, 38);
    c.fillStyle = '#040608';
    c.fill();
    const lg = c.createRadialGradient(cw * 0.5 + 88, 82, 2, cw * 0.5 + 88, 84, 15);
    lg.addColorStop(0, '#3D5AFE');
    lg.addColorStop(0.45, '#121832');
    lg.addColorStop(1, '#05070B');
    c.fillStyle = lg;
    c.beginPath();
    c.arc(cw * 0.5 + 88, 84, 14, 0, Math.PI * 2);
    c.fill();
  }
  c.restore();
}

export function drawHomeIndicator(c, cw, ch, dark = true) {
  c.save();
  rr(c, cw * 0.5 - 175, ch - 36, 350, 12, 6);
  c.fillStyle = dark ? 'rgba(10,14,22,0.85)' : 'rgba(255,255,255,0.88)';
  c.fill();
  c.restore();
}

export function drawFlashlightGlyph(c, cx, cy, r, lightBg = true, accentBg = '#DBF050') {
  c.save();
  c.beginPath();
  c.arc(cx, cy, r, 0, Math.PI * 2);
  c.fillStyle = lightBg ? 'rgba(15,20,25,0.22)' : 'rgba(255,255,255,0.16)';
  c.fill();
  c.fillStyle = lightBg ? '#0B0F14' : '#FFFFFF';
  rr(c, cx - 10, cy - 28, 20, 11, 3);
  c.fill();
  c.beginPath();
  c.moveTo(cx - 10, cy - 16);
  c.lineTo(cx + 10, cy - 16);
  c.lineTo(cx + 6, cy - 5);
  c.lineTo(cx - 6, cy - 5);
  c.closePath();
  c.fill();
  rr(c, cx - 6, cy - 5, 12, 34, 4);
  c.fill();
  c.fillStyle = lightBg ? accentBg : '#0B0F14';
  c.beginPath();
  c.arc(cx, cy + 7, 2.8, 0, Math.PI * 2);
  c.fill();
  c.restore();
}

export function drawCameraGlyph(c, cx, cy, r, lightBg = true, accentBg = '#DBF050') {
  c.save();
  c.beginPath();
  c.arc(cx, cy, r, 0, Math.PI * 2);
  c.fillStyle = lightBg ? 'rgba(15,20,25,0.22)' : 'rgba(255,255,255,0.16)';
  c.fill();
  c.fillStyle = lightBg ? '#0B0F14' : '#FFFFFF';
  rr(c, cx - 26, cy - 16, 52, 36, 8);
  c.fill();
  rr(c, cx - 12, cy - 23, 24, 10, 4);
  c.fill();
  c.fillStyle = lightBg ? accentBg : '#0B0F14';
  c.beginPath();
  c.arc(cx, cy + 2, 11, 0, Math.PI * 2);
  c.fill();
  c.fillStyle = lightBg ? '#0B0F14' : '#FFFFFF';
  c.beginPath();
  c.arc(cx, cy + 2, 6.5, 0, Math.PI * 2);
  c.fill();
  c.restore();
}

export function drawIOSNotifBanner(
  c,
  x,
  y,
  w,
  h,
  { badge = 'sadeq', title = '', body = '', timeStr = 'الآن', accent = '#DBF050', ink = '#030810' } = {}
) {
  c.save();
  c.shadowColor = 'rgba(0,0,0,0.34)';
  c.shadowBlur = 32;
  c.shadowOffsetY = 14;
  rr(c, x, y, w, h, 38);
  c.fillStyle = '#070B12';
  c.fill();
  c.shadowColor = 'transparent';
  c.strokeStyle = 'rgba(255,255,255,0.12)';
  c.lineWidth = 2;
  c.stroke();

  const isz = 92;
  const ix = x + 28;
  const iy = y + (h - isz) * 0.5;
  rr(c, ix, iy, isz, isz, 22);
  c.fillStyle = accent;
  c.fill();
  drawArabicText(c, badge, ix + isz * 0.5, iy + isz * 0.5 + 2, { size: 22, w: 900, color: ink, dir: 'ltr' });

  drawArabicText(c, timeStr, x + w - 34, y + 48, { size: 24, w: 500, color: 'rgba(255,255,255,0.52)', align: 'right' });
  drawArabicText(c, title, x + w - 34, y + 92, { size: 32, w: 800, color: '#FFFFFF', align: 'right' });
  drawArabicText(c, body, x + w - 34, y + 138, { size: 25, w: 400, color: 'rgba(240,244,248,0.78)', align: 'right' });
  c.restore();
}

export function makeRoundedPlaneGeo(THREE, w, h, r, curveSegments = 18) {
  const s = new THREE.Shape();
  const x = -w / 2;
  const y = -h / 2;
  s.moveTo(x + r, y);
  s.lineTo(x + w - r, y);
  s.quadraticCurveTo(x + w, y, x + w, y + r);
  s.lineTo(x + w, y + h - r);
  s.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  s.lineTo(x + r, y + h);
  s.quadraticCurveTo(x, y + h, x, y + h - r);
  s.lineTo(x, y + r);
  s.quadraticCurveTo(x, y, x + r, y);
  const g = new THREE.ShapeGeometry(s, curveSegments);
  g.computeBoundingBox();
  const bb = g.boundingBox;
  const p = g.attributes.position;
  const uv = g.attributes.uv;
  for (let i = 0; i < uv.count; i++) {
    uv.setXY(i, (p.getX(i) - bb.min.x) / (bb.max.x - bb.min.x), (p.getY(i) - bb.min.y) / (bb.max.y - bb.min.y));
  }
  return g;
}

export function makeSoftShadowTex(THREE) {
  const [cv, c] = makeCanvas(256, 256);
  const g = c.createRadialGradient(128, 128, 12, 128, 128, 124);
  g.addColorStop(0, 'rgba(3,8,16,0.44)');
  g.addColorStop(0.55, 'rgba(3,8,16,0.16)');
  g.addColorStop(1, 'rgba(3,8,16,0)');
  c.fillStyle = g;
  c.fillRect(0, 0, 256, 256);
  const t = new THREE.CanvasTexture(cv);
  t.needsUpdate = true;
  return t;
}

/**
 * Build a photorealistic 3D Brushed-Titanium iPhone 16 Pro in Three.js.
 * Requires `RoundedBoxGeometry` passed in so the kit stays independent of vendor paths.
 */
export function buildRealIPhone16Pro(THREE, RoundedBoxGeometry, {
  width = 2.02,
  height = 4.36,
  depth = 0.20,
  radius = 0.30,
  titaniumColor = '#CFD4DC',
  initialScreenTexture = null,
  shadowTexture = null,
} = {}) {
  const phoneGroup = new THREE.Group();
  const shadowTex = shadowTexture || makeSoftShadowTex(THREE);

  const titaniumMat = new THREE.MeshPhysicalMaterial({
    color: titaniumColor,
    metalness: 0.94,
    roughness: 0.20,
    clearcoat: 0.55,
    clearcoatRoughness: 0.14,
    envMapIntensity: 1.55,
  });

  // Extruded flat-face titanium chassis with chamfered bevels (authentic iPhone 16 Pro silhouette)
  const outerShape = new THREE.Shape();
  {
    const x = -width / 2;
    const y = -height / 2;
    const r = radius;
    outerShape.moveTo(x + r, y);
    outerShape.lineTo(x + width - r, y);
    outerShape.quadraticCurveTo(x + width, y, x + width, y + r);
    outerShape.lineTo(x + width, y + height - r);
    outerShape.quadraticCurveTo(x + width, y + height, x + width - r, y + height);
    outerShape.lineTo(x + r, y + height);
    outerShape.quadraticCurveTo(x, y + height, x, y + height - r);
    outerShape.lineTo(x, y + r);
    outerShape.quadraticCurveTo(x, y, x + r, y);
  }
  const chassisGeo = new THREE.ExtrudeGeometry(outerShape, {
    depth: depth - 0.044,
    bevelEnabled: true,
    bevelThickness: 0.022,
    bevelSize: 0.022,
    bevelSegments: 7,
    curveSegments: 24,
  });
  chassisGeo.translate(0, 0, -(depth - 0.044) * 0.5);
  phoneGroup.add(new THREE.Mesh(chassisGeo, titaniumMat));

  // Matte titanium rear glass
  const backMat = new THREE.MeshPhysicalMaterial({ color: '#1F242D', metalness: 0.25, roughness: 0.32, clearcoat: 0.5 });
  const backMesh = new THREE.Mesh(makeRoundedPlaneGeo(THREE, width * 0.955, height * 0.975, radius * 0.86), backMat);
  backMesh.position.z = -depth * 0.5 - 0.002;
  backMesh.rotation.y = Math.PI;
  phoneGroup.add(backMesh);

  // Physical metallic side hardware buttons (Action, Vol+, Vol-, Power)
  const btnMat = new THREE.MeshPhysicalMaterial({ color: '#DCE1E9', metalness: 0.96, roughness: 0.16, envMapIntensity: 1.7 });
  const addBtn = (x, y, bh) => {
    const m = new THREE.Mesh(new RoundedBoxGeometry(0.055, bh, 0.068, 4, 0.02), btnMat);
    m.position.set(x, y, 0);
    phoneGroup.add(m);
  };
  addBtn(-width * 0.5 - 0.022, +1.08, 0.18);
  addBtn(-width * 0.5 - 0.022, +0.66, 0.34);
  addBtn(-width * 0.5 - 0.022, +0.22, 0.34);
  addBtn(+width * 0.5 + 0.022, +0.58, 0.48);

  // 5G antenna seam bands on rails
  const antMat = new THREE.MeshStandardMaterial({ color: '#5A616E', metalness: 0.2, roughness: 0.5 });
  [-1.56, +1.56].forEach((ay) => {
    [-1, 1].forEach((side) => {
      const band = new THREE.Mesh(new THREE.BoxGeometry(0.026, 0.032, depth * 0.72), antMat);
      band.position.set(side * (width * 0.5 + 0.011), ay, 0);
      phoneGroup.add(band);
    });
  });

  // Glossy black glass bezel
  const bezelMat = new THREE.MeshPhysicalMaterial({
    color: '#050608',
    roughness: 0.04,
    metalness: 0.05,
    clearcoat: 1.0,
    clearcoatRoughness: 0.02,
  });
  const bezelMesh = new THREE.Mesh(makeRoundedPlaneGeo(THREE, width * 0.975, height * 0.985, radius * 0.92), bezelMat);
  bezelMesh.position.z = depth * 0.5 + 0.002;
  phoneGroup.add(bezelMesh);

  // Vivid color-accurate OLED screen plane (`toneMapped: false` preserves exact brand hexes)
  const screenMat = new THREE.MeshBasicMaterial({ map: initialScreenTexture, toneMapped: false });
  const screenMesh = new THREE.Mesh(makeRoundedPlaneGeo(THREE, width * 0.916, height * 0.958, radius * 0.78), screenMat);
  screenMesh.position.z = depth * 0.5 + 0.0055;
  phoneGroup.add(screenMesh);

  // Clearcoat optical glass sheen catching moving softbox reflections
  const glassSheenMat = new THREE.MeshPhysicalMaterial({
    color: '#ffffff',
    transparent: true,
    opacity: 0.09,
    roughness: 0.03,
    metalness: 0.1,
    clearcoat: 1.0,
    clearcoatRoughness: 0.02,
    depthWrite: false,
  });
  const glassMesh = new THREE.Mesh(makeRoundedPlaneGeo(THREE, width * 0.972, height * 0.982, radius * 0.90), glassSheenMat);
  glassMesh.position.z = depth * 0.5 + 0.009;
  phoneGroup.add(glassMesh);

  // Studio elevation shadow behind phone
  const shadowMat = new THREE.MeshBasicMaterial({ map: shadowTex, transparent: true, opacity: 0.42, depthWrite: false });
  const shadowMesh = new THREE.Mesh(new THREE.PlaneGeometry(width * 1.48, height * 1.24), shadowMat);
  shadowMesh.position.set(0.14, -0.18, -0.45);
  phoneGroup.add(shadowMesh);

  return { group: phoneGroup, screenMat, shadowMat, titaniumMat, glassSheenMat };
}

/**
 * Create a floating 3D brand card with soft contact shadow for 3D poster fans & universes.
 */
export function makeCard3D(THREE, w, h, r, texture, shadowTex, shadowOp = 0.26) {
  const g = new THREE.Group();
  const st = shadowTex || makeSoftShadowTex(THREE);
  const sh = new THREE.Mesh(
    new THREE.PlaneGeometry(w * 1.24, h * 1.22),
    new THREE.MeshBasicMaterial({ map: st, transparent: true, opacity: shadowOp, depthWrite: false })
  );
  sh.position.set(0.05, -0.09, -0.05);
  const face = new THREE.Mesh(
    makeRoundedPlaneGeo(THREE, w, h, r),
    new THREE.MeshBasicMaterial({ map: texture, toneMapped: false })
  );
  g.add(sh, face);
  return g;
}

/**
 * Build a Three.js PBR Ivory-Boucle & Brushed-24K-Gold hydraulic pedestal stool.
 * Local coordinates: seat plane at y = 0, sculpted trumpet floor base at y = -1.0
 * (total pedestal height = 1.0 unit), designed to lock 1:1 beneath a seated
 * talking-head cutout at `subject_track[f].hip_y + 4` once raw office chairs are removed.
 */
export function buildLuxuryPedestalStool3D(
  THREE,
  {
    goldColor = 0xe6c185,
    brightGoldColor = 0xf7e1b5,
    upholsteryColor = 0xf4ebe1,
    tiltX = 0.12,
  } = {}
) {
  const brushedGoldMat = new THREE.MeshStandardMaterial({
    color: goldColor,
    metalness: 0.92,
    roughness: 0.22,
    envMapIntensity: 1.5,
  });
  const brightGoldMat = new THREE.MeshStandardMaterial({
    color: brightGoldColor,
    metalness: 0.96,
    roughness: 0.14,
    envMapIntensity: 1.75,
  });
  const upholsteryMat = new THREE.MeshStandardMaterial({
    color: upholsteryColor,
    metalness: 0.04,
    roughness: 0.84,
    envMapIntensity: 0.65,
  });

  const stoolGroup = new THREE.Group();

  // Sculpted brushed-gold trumpet floor base
  const basePts = [
    new THREE.Vector2(0.01, -1.0),
    new THREE.Vector2(0.28, -1.0),
    new THREE.Vector2(0.275, -0.97),
    new THREE.Vector2(0.2, -0.935),
    new THREE.Vector2(0.08, -0.89),
    new THREE.Vector2(0.052, -0.82),
    new THREE.Vector2(0.046, -0.14),
    new THREE.Vector2(0.11, -0.09),
  ];
  stoolGroup.add(new THREE.Mesh(new THREE.LatheGeometry(basePts, 48), brushedGoldMat));

  // Polished gold collar & hydraulic lever
  const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.058, 0.058, 0.06, 32), brightGoldMat);
  collar.position.y = -0.3;
  stoolGroup.add(collar);

  const lever = new THREE.Mesh(new THREE.CapsuleGeometry(0.012, 0.13, 6, 12), brightGoldMat);
  lever.rotation.z = Math.PI * 0.44;
  lever.position.set(0.11, -0.12, 0.04);
  stoolGroup.add(lever);

  // Circular brushed-gold footrest ring + 3 radial struts
  const footRing = new THREE.Mesh(new THREE.TorusGeometry(0.21, 0.014, 16, 48), brightGoldMat);
  footRing.rotation.x = Math.PI * 0.5;
  footRing.position.y = -0.6;
  stoolGroup.add(footRing);

  for (let i = 0; i < 3; i++) {
    const ang = (i * Math.PI * 2) / 3 + 0.4;
    const strut = new THREE.Mesh(new THREE.CylinderGeometry(0.011, 0.011, 0.21, 12), brushedGoldMat);
    strut.rotation.z = Math.PI * 0.5;
    strut.rotation.y = ang;
    strut.position.set(Math.cos(ang) * 0.105, -0.6, -Math.sin(ang) * 0.105);
    stoolGroup.add(strut);
  }

  // Cushioned Ivory-Boucle seat shell + golden trim rim
  const seatPts = [
    new THREE.Vector2(0.01, -0.08),
    new THREE.Vector2(0.25, -0.075),
    new THREE.Vector2(0.32, -0.03),
    new THREE.Vector2(0.33, 0.045),
    new THREE.Vector2(0.29, 0.095),
    new THREE.Vector2(0.16, 0.11),
    new THREE.Vector2(0.01, 0.115),
  ];
  stoolGroup.add(new THREE.Mesh(new THREE.LatheGeometry(seatPts, 48), upholsteryMat));

  const goldTrim = new THREE.Mesh(new THREE.TorusGeometry(0.312, 0.013, 14, 48), brightGoldMat);
  goldTrim.rotation.x = Math.PI * 0.5;
  goldTrim.position.y = -0.038;
  stoolGroup.add(goldTrim);

  // Curved low Ivory-Boucle waist backrest + gold rim arch
  const backGeo = new THREE.CylinderGeometry(0.32, 0.31, 0.24, 36, 1, false, Math.PI * 0.62, Math.PI * 0.76);
  const backMesh = new THREE.Mesh(backGeo, upholsteryMat);
  backMesh.position.set(0, 0.17, -0.02);
  stoolGroup.add(backMesh);

  const backRim = new THREE.Mesh(new THREE.TorusGeometry(0.315, 0.011, 12, 36, Math.PI * 0.76), brightGoldMat);
  backRim.rotation.x = Math.PI * 0.5;
  backRim.rotation.z = Math.PI * 0.12;
  backRim.position.set(0, 0.285, -0.02);
  stoolGroup.add(backRim);

  stoolGroup.rotation.x = tiltX;
  return stoolGroup;
}

/**
 * Build a Three.js PBR Frosted-Pearl & Rose-Glass 18-petal botanical camellia with 24K gold core.
 */
export function buildPearlCamellia3D(
  THREE,
  {
    pearlColor = 0xf8e7ea,
    roseColor = 0xf6c5d4,
    coreGoldColor = 0xf7e1b5,
  } = {}
) {
  const pearlPetalMat = new THREE.MeshPhysicalMaterial({
    color: pearlColor,
    metalness: 0.08,
    roughness: 0.24,
    transmission: 0.18,
    thickness: 0.35,
    clearcoat: 0.7,
    clearcoatRoughness: 0.18,
  });
  const roseGlassMat = new THREE.MeshPhysicalMaterial({
    color: roseColor,
    metalness: 0.15,
    roughness: 0.18,
    clearcoat: 0.9,
    clearcoatRoughness: 0.12,
    emissive: 0x5c2036,
    emissiveIntensity: 0.16,
  });
  const coreMat = new THREE.MeshStandardMaterial({
    color: coreGoldColor,
    metalness: 0.96,
    roughness: 0.14,
    envMapIntensity: 1.75,
  });

  const flowerGroup = new THREE.Group();
  const petalShape = new THREE.Shape();
  petalShape.moveTo(0, 0);
  petalShape.bezierCurveTo(0.22, 0.18, 0.24, 0.62, 0, 0.85);
  petalShape.bezierCurveTo(-0.24, 0.62, -0.22, 0.18, 0, 0);

  const petalGeo = new THREE.ExtrudeGeometry(petalShape, {
    depth: 0.06,
    bevelEnabled: true,
    bevelThickness: 0.035,
    bevelSize: 0.03,
    bevelSegments: 5,
  });
  petalGeo.translate(0, 0.08, -0.03);

  // Outer ring (10 frosted-pearl petals)
  for (let i = 0; i < 10; i++) {
    const a = (i / 10) * Math.PI * 2;
    const p = new THREE.Mesh(petalGeo, pearlPetalMat);
    p.rotation.z = a;
    p.rotation.x = 0.22;
    flowerGroup.add(p);
  }
  // Inner ring (8 rose-glass petals)
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2 + 0.22;
    const p = new THREE.Mesh(petalGeo, roseGlassMat);
    p.scale.set(0.62, 0.62, 0.8);
    p.rotation.z = a;
    p.rotation.x = 0.34;
    p.position.z = 0.08;
    flowerGroup.add(p);
  }
  const core = new THREE.Mesh(new THREE.SphereGeometry(0.16, 28, 24), coreMat);
  core.position.z = 0.12;
  flowerGroup.add(core);
  return flowerGroup;
}

/**
 * Build a sculpted Three.js PBR 3D Question Mark (`?`) for dual-plane parallax hooks.
 * Supports `variant: 'gold' | 'rose_glass'`.
 */
export function buildGoldQuestionMark3D(
  THREE,
  {
    variant = 'gold',
    goldColor = 0xe6c185,
    brightGoldColor = 0xf7e1b5,
    roseColor = 0xf6c5d4,
  } = {}
) {
  const mat =
    variant === 'rose_glass'
      ? new THREE.MeshPhysicalMaterial({
          color: roseColor,
          metalness: 0.15,
          roughness: 0.18,
          clearcoat: 0.9,
          clearcoatRoughness: 0.12,
          emissive: 0x5c2036,
          emissiveIntensity: 0.16,
        })
      : new THREE.MeshStandardMaterial({
          color: goldColor,
          metalness: 0.92,
          roughness: 0.22,
          envMapIntensity: 1.5,
        });
  const dotMat = new THREE.MeshStandardMaterial({
    color: brightGoldColor,
    metalness: 0.96,
    roughness: 0.14,
    envMapIntensity: 1.75,
  });

  const g = new THREE.Group();
  const curve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-0.28, 0.44, 0),
    new THREE.Vector3(-0.16, 0.72, 0.05),
    new THREE.Vector3(0.22, 0.72, 0.08),
    new THREE.Vector3(0.32, 0.42, 0.04),
    new THREE.Vector3(0.06, 0.14, 0),
    new THREE.Vector3(0.0, -0.14, 0),
  ]);
  g.add(new THREE.Mesh(new THREE.TubeGeometry(curve, 44, 0.125, 20, false), mat));

  const capA = new THREE.Mesh(new THREE.SphereGeometry(0.125, 18, 16), mat);
  capA.position.set(-0.28, 0.44, 0);
  g.add(capA);

  const capB = new THREE.Mesh(new THREE.SphereGeometry(0.125, 18, 16), mat);
  capB.position.set(0.0, -0.14, 0);
  g.add(capB);

  const dot = new THREE.Mesh(new THREE.SphereGeometry(0.138, 24, 20), dotMat);
  dot.position.set(0.0, -0.52, 0.02);
  g.add(dot);
  return g;
}

/**
 * Build a beveled Three.js PBR 4-point champagne-diamond star centered at the origin.
 */
export function buildFacetedDiamondStar3D(
  THREE,
  {
    color = 0xf7e1b5,
    outerRadius = 0.72,
    innerRadius = 0.18,
  } = {}
) {
  const mat = new THREE.MeshStandardMaterial({
    color,
    metalness: 0.96,
    roughness: 0.14,
    envMapIntensity: 1.75,
  });
  const s = new THREE.Shape();
  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2;
    const rad = i % 2 === 0 ? outerRadius : innerRadius;
    const px = Math.cos(a) * rad;
    const py = Math.sin(a) * rad;
    if (i === 0) s.moveTo(px, py);
    else s.lineTo(px, py);
  }
  s.closePath();
  const geo = new THREE.ExtrudeGeometry(s, {
    depth: 0.12,
    bevelEnabled: true,
    bevelThickness: 0.09,
    bevelSize: 0.06,
    bevelSegments: 4,
  });
  geo.center();
  return new THREE.Mesh(geo, mat);
}

/**
 * Draw a true optical backdrop-blurred Liquid-Glass card on a 2D composite canvas.
 * Samples the live `sourceCanvas` behind `(x, y, w, h)` through `glassBufCanvas`
 * with optical blur + saturation lift, then layers translucent pearl/plum tint,
 * diagonal specular highlight, and a crisp 24K gold hairline bevel.
 */
export function drawLiquidGlassCard2D(
  ctx,
  glassBufCanvas,
  sourceCanvas,
  x,
  y,
  w,
  h,
  {
    radius = 26,
    blurPx = 18,
    saturatePct = 135,
    tint = 'rgba(255, 248, 242, 0.22)',
    tintBottom = 'rgba(42, 23, 35, 0.34)',
    borderTop = 'rgba(255, 252, 245, 0.68)',
    borderBottom = 'rgba(230, 193, 133, 0.44)',
    shadowColor = 'rgba(20, 10, 16, 0.32)',
    shadowBlur = 32,
    alpha = 1,
  } = {}
) {
  if (alpha <= 0.002 || w <= 2 || h <= 2) return;

  // 1. Capture & optically blur the exact region behind the card
  const pad = Math.ceil(blurPx * 1.5);
  const bw = Math.ceil(w + pad * 2);
  const bh = Math.ceil(h + pad * 2);
  if (glassBufCanvas && sourceCanvas) {
    if (glassBufCanvas.width < bw) glassBufCanvas.width = bw;
    if (glassBufCanvas.height < bh) glassBufCanvas.height = bh;
    const gx = glassBufCanvas.getContext('2d');
    gx.save();
    gx.clearRect(0, 0, bw, bh);
    gx.filter = `blur(${blurPx}px) saturate(${saturatePct}%)`;
    gx.drawImage(sourceCanvas, x - pad, y - pad, bw, bh, 0, 0, bw, bh);
    gx.restore();
  }

  ctx.save();
  ctx.globalAlpha = Math.max(0, Math.min(1, alpha));

  // 2. Soft elevation shadow
  ctx.save();
  ctx.shadowColor = shadowColor;
  ctx.shadowBlur = shadowBlur;
  ctx.shadowOffsetY = 14;
  rr(ctx, x, y, w, h, radius);
  ctx.fillStyle = 'rgba(25, 14, 21, 0.16)';
  ctx.fill();
  ctx.restore();

  // 3. Clipped refracted backdrop + pearl-to-plum glass gradient + diagonal specular sheen
  ctx.save();
  rr(ctx, x, y, w, h, radius);
  ctx.clip();
  if (glassBufCanvas && sourceCanvas) {
    ctx.drawImage(glassBufCanvas, pad, pad, w, h, x, y, w, h);
  }
  const fillGrad = ctx.createLinearGradient(x, y, x + w * 0.35, y + h);
  fillGrad.addColorStop(0, tint);
  fillGrad.addColorStop(1, tintBottom);
  ctx.fillStyle = fillGrad;
  ctx.fillRect(x, y, w, h);

  const sheen = ctx.createLinearGradient(x, y, x + w * 0.72, y + h * 0.55);
  sheen.addColorStop(0, 'rgba(255, 255, 255, 0.24)');
  sheen.addColorStop(0.45, 'rgba(255, 255, 255, 0.04)');
  sheen.addColorStop(1, 'rgba(255, 255, 255, 0)');
  ctx.fillStyle = sheen;
  ctx.fillRect(x, y, w, h);
  ctx.restore();

  // 4. Crisp 1.6px specular + 24K champagne-gold rim bevel
  const borderGrad = ctx.createLinearGradient(x, y, x + w, y + h);
  borderGrad.addColorStop(0, borderTop);
  borderGrad.addColorStop(0.5, 'rgba(247, 225, 181, 0.52)');
  borderGrad.addColorStop(1, borderBottom);
  rr(ctx, x + 0.8, y + 0.8, w - 1.6, h - 1.6, radius);
  ctx.lineWidth = 1.6;
  ctx.strokeStyle = borderGrad;
  ctx.stroke();

  ctx.restore();
}
