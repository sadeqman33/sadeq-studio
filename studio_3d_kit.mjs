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
