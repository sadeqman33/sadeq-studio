"""Sadeq Studio v0.30.0 — Sub-50ms Pure-Stdlib Turbo Scene Compiler & 3 Motion Templates.

Compiles compact Arabic/bilingual JSON briefs into standalone 1080x1920 60fps HTML5/WebGL
scenes obeying Sadeq Studio craft rules (`ae_motion_kit.js` v2.2 Easy-In/Out + 3-phase
`elementLifecycle`, `studio_textures.js` tactile grounds, cursive-intact RTL Arabic with
`<bdi dir="ltr">` numerals & Iraqi `چ`/`گ`, and `window.__SADEQ_OVERRIDES` sync).
"""
from __future__ import annotations

import html, json, math, re, time
from pathlib import Path
from typing import Any

SUPPORTED_TURBO_TEMPLATES: tuple[str, ...] = ("infinite_spatial_3d", "editorial_bento_pip", "royal_travertine_sanctuary")

STYLE_TO_TURBO_TEMPLATE: dict[str, str] = {
    **dict.fromkeys(("custom-infinite-spatial-3d-canvas", "device-showcase", "custom-pin-driver-motion-reel", "custom-frameflow-ui-story"), "infinite_spatial_3d"),
    **dict.fromkeys(("custom-editorial-bento-pip", "glass-clarity", "editorial-spotlight", "hairline-editorial", "podcast-rhythm"), "editorial_bento_pip"),
    **dict.fromkeys(("custom-royal-travertine-sanctuary", "luxury-serif-authority", "walktalk-gold-depth", "lounge-prestige", "realestate-speedramp"), "royal_travertine_sanctuary"),
}
_DEFAULT_STYLE_PACK = {"infinite_spatial_3d": "custom-infinite-spatial-3d-canvas", "editorial_bento_pip": "custom-editorial-bento-pip", "royal_travertine_sanctuary": "custom-royal-travertine-sanctuary"}
DEFAULT_PALETTES: dict[str, dict[str, str]] = {
    "infinite_spatial_3d": {"bg": "#141210", "surface": "#1F1B17", "accent": "#F59E0B", "secondary": "#1CE880", "ink": "#FAF6EE"},
    "editorial_bento_pip": {"bg": "#46583F", "surface": "#F9F2CB", "accent": "#E69B74", "secondary": "#253120", "ink": "#FDF9D6"},
    "royal_travertine_sanctuary": {"bg": "#EDE3D2", "surface": "#382431", "accent": "#D4AF37", "secondary": "#6E4B5E", "ink": "#24191F"},
}
VALID_EXIT_MODES = ("whip_off", "mask_retract", "recede_blur", "contract_replace", "occlude_hold")
DEFAULT_BEAT_EXITS = ("whip_off", "mask_retract", "recede_blur", "occlude_hold")
DEFAULT_BEAT_GLBS = (
    "/3d-library/neural_core_star.glb", "/3d-library/chess_knight_amber.glb",
    "/3d-library/hourglass_emerald.glb", "/3d-library/mech_keycap_obsidian.glb",
)
DEFAULT_BEAT_MACROS = ("hook", "problem", "breakthrough", "cta")
_BEAT_WEIGHTS = (0.24, 0.25, 0.27, 0.24)
_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_SPLIT_RE = re.compile(r"[\n\r.؟!،؛—|]+")
_LTR_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/%°+×-]*")


def resolve_turbo_template(style_pack_id: str | None = None, template_id: str | None = None) -> str:
    """Resolve a template or style_pack ID cleanly, defaulting to `infinite_spatial_3d`."""
    for candidate in (template_id, style_pack_id):
        if isinstance(candidate, str):
            key = candidate.strip().lower()
            if key in SUPPORTED_TURBO_TEMPLATES:
                return key
            if key in STYLE_TO_TURBO_TEMPLATE:
                return STYLE_TO_TURBO_TEMPLATE[key]
    return "infinite_spatial_3d"


def _clean(value: Any, fallback: str = "") -> str:
    return (" ".join(str(value).strip().split()) or fallback) if value is not None else fallback


def _clamp_num(value: Any, default: float, lo: float, hi: float) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num)) if math.isfinite(num) else default


def _norm_glb(value: Any) -> str | None:
    raw = _clean(value)
    return None if not raw else (raw if raw.startswith(("/", "http://", "https://")) else f"/3d-library/{raw.lstrip('./')}")


def _pick_highlight(headline: str) -> str:
    words = [w for w in (t.strip(".,،؛:؟!()[]\"'«»") for t in headline.split()) if len(w) >= 2]
    if not words:
        return ""
    return next((w for w in words[1:] if any(ch.isdigit() for ch in w) or len(w) >= 4), max(words, key=len))


def _wrap_bdi_html(text: str) -> str:
    return _LTR_TOKEN_RE.sub(lambda m: f'<bdi dir="ltr">{m.group(0)}</bdi>', html.escape(text, quote=False))


def _safe_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/").replace("<!--", "<\\!--").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _auto_beats(topic_ar: str, script_ar: str, cta_ar: str, duration_sec: float) -> list[dict[str, Any]]:
    clauses = [c.strip() for c in _SPLIT_RE.split(script_ar) if c.strip()] if script_ar else []
    if len(clauses) >= 4:
        heads = clauses[:4]
        subs = ["إيقاع بصري 60fps متدفق", "التفاصيل الجامدة تكسر الانتباه", "نقلة ثلاثية الأبعاد متصلة 180°", cta_ar if clauses[3] != cta_ar else topic_ar]
    elif clauses:
        words = " ".join(clauses).split()
        chunk = max(2, math.ceil(len(words) / 3))
        parts = [" ".join(words[i : i + chunk]) for i in range(0, len(words), chunk)][:3]
        while len(parts) < 3:
            parts.append(topic_ar if not parts else "تفاصيل بصرية متقنة بإيقاع سينمائي")
        heads, subs = [*parts, cta_ar], [topic_ar, "الانتباه ينكسر بدون إيقاع حي", "حركة 180° ناعمة ومتصلة", topic_ar]
    else:
        heads = [topic_ar, "ليش أغلب الفيديوهات تنگطع؟", "الفرق بالحركة المتصلة 180°", cta_ar]
        subs = ["سرعة 60fps وتفاصيل استوديو حقيقية", "التوقف الجامد يچتل الانتباه بأول 2 ثانية", "عمق 3D وإيقاع حي بدون إطار مجمّد", topic_ar]

    beats, cursor = [], 0.0
    for idx in range(4):
        end = duration_sec if idx == 3 else round(cursor + duration_sec * _BEAT_WEIGHTS[idx], 3)
        beats.append({
            "id": f"beat_{idx + 1}", "start": round(cursor, 3), "end": end, "headline_ar": heads[idx],
            "subline_ar": subs[idx], "highlight_word": _pick_highlight(heads[idx]),
            "glb_asset": DEFAULT_BEAT_GLBS[idx], "macro": DEFAULT_BEAT_MACROS[idx], "exit_mode": DEFAULT_BEAT_EXITS[idx],
        })
        cursor = end
    return beats


def normalize_turbo_brief(brief: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize a compact Turbo/Hero JSON brief with validated palette, timing, and RTL beats."""
    raw = brief if isinstance(brief, dict) else {}
    template_id = resolve_turbo_template(raw.get("style_pack"), raw.get("template_id"))
    style_pack = _clean(raw.get("style_pack"), _DEFAULT_STYLE_PACK[template_id])
    mode = "hero" if _clean(raw.get("mode"), "turbo").lower() == "hero" else "turbo"
    duration_sec = round(_clamp_num(raw.get("duration_sec"), 12.0, 3.0, 90.0), 3)
    fps = int(round(_clamp_num(raw.get("fps"), 60.0, 24.0, 120.0)))

    topic_ar = _clean(raw.get("topic_ar")) or _clean(raw.get("title")) or "إبداع صادق ستوديو السينمائي"
    title = _clean(raw.get("title")) or topic_ar
    script_ar = _clean(raw.get("script_ar"))
    cta_ar = _clean(raw.get("cta_ar"), "ابدأ مشروعك ويا صادق ستوديو")
    custom_html_path = _clean(raw.get("custom_html_path")) or None

    palette = dict(DEFAULT_PALETTES[template_id])
    if isinstance(raw.get("palette"), dict):
        for k in ("bg", "surface", "accent", "secondary", "ink"):
            v = _clean(raw["palette"].get(k))
            if v and _HEX_RE.fullmatch(v):
                palette[k] = v

    raw_beats = [b for b in raw["beats"] if isinstance(b, dict)] if isinstance(raw.get("beats"), list) else []
    if not raw_beats:
        beats = _auto_beats(topic_ar, script_ar, cta_ar, duration_sec)
    else:
        step, beats = duration_sec / len(raw_beats), []
        for idx, item in enumerate(raw_beats):
            ds, de = round(idx * step, 3), (duration_sec if idx == len(raw_beats) - 1 else round((idx + 1) * step, 3))
            start = round(_clamp_num(item.get("start"), ds, 0.0, max(0.0, duration_sec - 0.2)), 3)
            end = round(_clamp_num(item.get("end"), de, min(duration_sec, start + 0.2), duration_sec), 3)
            end = min(duration_sec, round(start + 0.25, 3)) if end <= start else end
            head = _clean(item.get("headline_ar"), topic_ar)
            ex = _clean(item.get("exit_mode"), DEFAULT_BEAT_EXITS[idx % 4])
            ex = ex if ex in VALID_EXIT_MODES else DEFAULT_BEAT_EXITS[idx % 4]
            bid = re.sub(r"[^a-zA-Z0-9_-]+", "_", _clean(item.get("id"), f"beat_{idx + 1}"))[:48] or f"beat_{idx + 1}"
            beats.append({
                "id": bid, "start": start, "end": end, "headline_ar": head,
                "subline_ar": _clean(item.get("subline_ar")),
                "highlight_word": _clean(item.get("highlight_word")) or _pick_highlight(head),
                "glb_asset": _norm_glb(item.get("glb_asset")),
                "macro": _clean(item.get("macro"), DEFAULT_BEAT_MACROS[idx % 4]), "exit_mode": ex,
            })

    return {
        "title": title, "topic_ar": topic_ar, "script_ar": script_ar, "style_pack": style_pack,
        "template_id": template_id, "mode": mode, "duration_sec": duration_sec, "fps": fps,
        "palette": palette, "beats": beats, "cta_ar": cta_ar, "custom_html_path": custom_html_path,
    }


_JS_SHARED_HELPERS = r"""
const _sm = (u) => { const c = u < 0 ? 0 : (u > 1 ? 1 : u); return c * c * (3 - 2 * c); };
const AE = window.AEMotion || {
  clamp: (x, a, b) => (x < a ? a : (x > b ? b : x)), EASE: { aeSilk: _sm, aeSnappy: _sm, aeEasy: _sm },
  elementLifecycle: (t, ti, to, o = {}) => {
    const ed = o.enterDur || 0.34, xd = o.exitDur || 0.22;
    if (t < ti || (to != null && t > to + xd)) return { visible: false, alpha: 0, dx: 0, dy: 28, scale: 0.94, rotRad: 0, blurPx: 6, clipProgress: 0, enterProgress: 0, exitProgress: 1 };
    const ei = _sm((t - ti) / ed), eo = to != null && t > to ? _sm((t - to) / xd) : 0, a = ei * (1 - eo);
    return { visible: a > 0.005, alpha: a, dx: 0, dy: (1 - ei) * 28 - eo * 24, scale: 0.94 + 0.06 * ei - 0.04 * eo, rotRad: 0, blurPx: (1 - ei) * 5 + eo * 5, clipProgress: a, enterProgress: ei, exitProgress: eo };
  },
  staggerLifecycle: (t, i, c, ti, to, o = {}) => AE.elementLifecycle(t, ti + i * 0.05, to != null ? to + i * 0.04 : null, o),
  handoffOverlap: (te, o = {}) => ({ exitStart: te - (o.overlapSec || 0.09), nextEnterStart: te, overlapSec: o.overlapSec || 0.09 }),
  curtainWipeTransition: (t, ts, d = 0.38) => { const p = _sm((t - ts) / d); return { u: p, p, outScale: 1 + 0.06 * p, outX: -30 * p, outDim: 0.22 * p, wipeX: 1 - p, inScale: 1.05 - 0.05 * p, inX: 26 * (1 - p), edgeShadowPx: 54 }; },
  colorCurtain: (t, ts, d = 0.38) => _sm((t - ts) / d),
};
const { clamp, EASE, elementLifecycle, staggerLifecycle, handoffOverlap } = AE;
const TEX = window.StudioTextures || { drawTexturedGround: (c, w, h, bg) => { c.fillStyle = bg; c.fillRect(0, 0, w, h); } };
const isoLtr = (s) => String(s || '').replace(/[A-Za-z0-9][A-Za-z0-9._:/%°+×-]*/g, (m) => '\u2066' + m + '\u2069');
const getOv = () => (window.__SADEQ_OVERRIDES && typeof window.__SADEQ_OVERRIDES === 'object') ? window.__SADEQ_OVERRIDES : {};
const getNodeOv = (id) => { const n = getOv().nodes; return (n && n[id] && typeof n[id] === 'object') ? n[id] : null; };
function rr(c, x, y, w, h, r) {
  const rad = Math.min(Math.max(0, r), Math.abs(w) * 0.5, Math.abs(h) * 0.5);
  c.beginPath(); c.moveTo(x + rad, y); c.lineTo(x + w - rad, y); c.quadraticCurveTo(x + w, y, x + w, y + rad); c.lineTo(x + w, y + h - rad); c.quadraticCurveTo(x + w, y + h, x + w - rad, y + h); c.lineTo(x + rad, y + h); c.quadraticCurveTo(x, y + h, x, y + h - rad); c.lineTo(x, y + rad); c.quadraticCurveTo(x, y, x + rad, y); c.closePath();
}
function wrapRtl(c, text, maxW) {
  const words = isoLtr(text).split(/\s+/).filter(Boolean), lines = []; let cur = '';
  for (const w of words) { const t = cur ? (cur + ' ' + w) : w; if (cur && c.measureText(t).width > maxW) { lines.push(cur); cur = w; } else cur = t; }
  if (cur) lines.push(cur); return lines.length ? lines : [''];
}
function drawRtlHeadline(c, text, hlWord, cx, cy, maxW, size, ink, hiColor, glow, fontFam) {
  c.save(); c.direction = 'rtl'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.font = `900 ${size}px ${fontFam}`;
  const lines = wrapRtl(c, text, maxW), lh = size * 1.24, y0 = cy - ((lines.length - 1) * lh) * 0.5, tgt = hlWord ? isoLtr(hlWord) : '';
  lines.forEach((ln, i) => { const hi = Boolean(tgt && ln.includes(tgt)); c.shadowColor = hi ? glow : 'rgba(0,0,0,0.42)'; c.shadowBlur = hi ? 32 : 16; c.shadowOffsetY = 6; c.fillStyle = hi ? hiColor : ink; c.fillText(ln, cx, y0 + i * lh); });
  c.restore();
}
function withNodeTransform(c, lc, ov, exitMode, px, py, clipBox, drawFn) {
  if (!lc.visible || (ov && ov.visible === false)) return;
  const ox = ov ? (+ov.dx || 0) : 0, oy = ov ? (+ov.dy || 0) : 0, osc = ov ? (+ov.scale || 1) : 1, orot = ov ? ((+ov.rotDeg || 0) * Math.PI / 180) : 0;
  c.save(); c.globalAlpha = lc.alpha; c.translate(px + lc.dx + ox, py + lc.dy + oy); c.rotate(lc.rotRad + orot); c.scale(lc.scale * osc, lc.scale * osc); c.translate(-px, -py);
  if ((exitMode === 'mask_retract' || exitMode === 'contract_replace') && lc.clipProgress < 0.995) { const [bx, by, bw, bh] = clipBox, ch = Math.max(2, bh * lc.clipProgress); c.beginPath(); c.rect(bx, by + (bh - ch) * 0.5, bw, ch); c.clip(); }
  if (exitMode === 'recede_blur' && lc.blurPx > 0.25 && 'filter' in c) c.filter = `blur(${lc.blurPx.toFixed(1)}px)`;
  drawFn(); c.restore();
}
const GLB = { ready: false, canvas: null, renderer: null, scene: null, camera: null, orbitFn: null, models: new Map() };
async function initGLBAssets() {
  const urls = [...new Set(BRIEF.beats.map((b) => b.glb_asset).filter(Boolean))]; if (!urls.length) return;
  try {
    const [THREE, envMod, glbMod] = await Promise.all([import('three'), import('three/addons/environments/RoomEnvironment.js'), import('/studio/studio_glb_loader.mjs')]);
    const c3 = document.createElement('canvas'); c3.width = 560; c3.height = 560;
    const r = new THREE.WebGLRenderer({ canvas: c3, alpha: true, antialias: true, preserveDrawingBuffer: true }); r.setSize(560, 560, false); r.toneMapping = THREE.ACESFilmicToneMapping; r.toneMappingExposure = 1.2;
    const sc = new THREE.Scene(), pmrem = new THREE.PMREMGenerator(r); sc.environment = pmrem.fromScene(new envMod.RoomEnvironment(), 0.04).texture;
    const cam = new THREE.PerspectiveCamera(34, 1, 0.1, 50); cam.position.set(0, 0.25, 4.4);
    const key = new THREE.DirectionalLight('#FFF5E0', 2.4); key.position.set(3, 4, 5); sc.add(key);
    const rim = new THREE.DirectionalLight(PAL.accent, 1.8); rim.position.set(-4, 2, -3); sc.add(rim);
    Object.assign(GLB, { canvas: c3, renderer: r, scene: sc, camera: cam, orbitFn: glbMod.orbitStudioGLB });
    await Promise.all(urls.map(async (u) => { try { const m = await glbMod.loadStudioGLB(u, { size: 1.95, envMapIntensity: 1.7 }); m.visible = false; sc.add(m); GLB.models.set(u, m); } catch (_) {} }));
    GLB.ready = GLB.models.size > 0;
  } catch (_) { GLB.ready = false; }
}
function drawPropOrFallback(c, url, cx, cy, size, t, accent, secondary) {
  const m = url ? GLB.models.get(url) : null;
  if (GLB.ready && m && GLB.renderer) {
    GLB.models.forEach((o) => { o.visible = false; }); m.visible = true; GLB.orbitFn(m, t, { speed: 0.78, bobAmp: 0.08, tiltX: 0.09, tiltZ: 0.06 });
    GLB.renderer.render(GLB.scene, GLB.camera); c.drawImage(GLB.canvas, cx - size * 0.5, cy - size * 0.5, size, size); return;
  }
  c.save(); c.translate(cx, cy + Math.sin(t * 1.9) * 9); c.rotate(Math.sin(t * 0.7) * 0.14);
  const rad = size * 0.34, g = c.createRadialGradient(-rad * 0.3, -rad * 0.3, rad * 0.1, 0, 0, rad * 1.2);
  g.addColorStop(0, '#FFFFFF'); g.addColorStop(0.32, accent); g.addColorStop(1, secondary);
  c.shadowColor = accent; c.shadowBlur = 32; c.fillStyle = g; c.beginPath(); c.arc(0, 0, rad, 0, Math.PI * 2); c.fill();
  c.shadowBlur = 0; c.strokeStyle = 'rgba(255,255,255,0.45)'; c.lineWidth = 2.2; c.beginPath(); c.ellipse(0, 0, rad * 1.38, rad * 0.46, t * 0.65, 0, Math.PI * 2); c.stroke(); c.restore();
}
function applyStandaloneCamOverride(c) {
  if (window.__SADEQ_BRIDGE_INSTALLED) return;
  const cam = getOv().camera; if (!cam) return;
  const px = +cam.panX || 0, py = +cam.panY || 0, zm = 1 + (+cam.zoomOffset || 0), rl = (+cam.rollDeg || 0) * Math.PI / 180;
  if (px || py || zm !== 1 || rl) { c.translate(W * 0.5 + px, H * 0.5 + py); c.rotate(rl); c.scale(zm, zm); c.translate(-W * 0.5, -H * 0.5); }
}
"""

_JS_INFINITE_SPATIAL = r"""
const STATIONS = BRIEF.beats.map((b, i) => ({ beat: b, x: (i % 2 === 0 ? -1 : 1) * (280 + (i % 3) * 110), y: i * 820, bow: i % 2 === 0 ? -125 : 125, driftX: i % 2 === 0 ? -20 : 22, driftY: 26 }));
function evalSpatialCam(t) {
  let x = STATIONS[0].x, y = STATIONS[0].y, rollDeg = 0, zoom = 1.0;
  for (let i = 0; i < STATIONS.length; i++) {
    const s = STATIONS[i], next = STATIONS[i + 1], dur = Math.max(0.2, s.beat.end - s.beat.start), gDur = Math.min(0.46, dur * 0.34), gStart = s.beat.end - gDur * 0.55;
    if (next && t >= gStart && t <= gStart + gDur) {
      const u = clamp((t - gStart) / gDur, 0, 1), p = EASE.aeSilk(u), q = 1 - p, f0 = clamp((gStart - s.beat.start) / dur, 0, 1);
      const f2 = clamp((gStart + gDur - next.beat.start) / Math.max(0.2, next.beat.end - next.beat.start), 0, 1);
      const p0x = s.x + s.driftX * f0, p0y = s.y + s.driftY * f0, p2x = next.x + next.driftX * f2, p2y = next.y + next.driftY * f2;
      const dx = p2x - p0x, dy = p2y - p0y, len = Math.hypot(dx, dy) || 1, cx = (p0x + p2x) * 0.5 - (dy / len) * s.bow, cy = (p0y + p2y) * 0.5 + (dx / len) * s.bow;
      x = q * q * p0x + 2 * q * p * cx + p * p * p2x; y = q * q * p0y + 2 * q * p * cy + p * p * p2y;
      return { x: x + Math.sin(t * 0.9) * 5, y: y + Math.cos(t * 0.75) * 4, rollDeg: Math.sin(u * Math.PI) * Math.sign(dx || 1) * 1.35, zoom: 1.0 - Math.sin(u * Math.PI) * 0.055 };
    }
    if (t >= s.beat.start && t <= s.beat.end) { const f = clamp((t - s.beat.start) / dur, 0, 1); x = s.x + s.driftX * f; y = s.y + s.driftY * f; rollDeg = Math.sin(t * 0.6 + i) * 0.35; zoom = 1.0 + f * 0.032; break; }
    if (i === STATIONS.length - 1) { x = s.x + s.driftX; y = s.y + s.driftY; }
  }
  return { x: x + Math.sin(t * 0.9) * 5, y: y + Math.cos(t * 0.75) * 4, rollDeg, zoom };
}
function renderTemplate(t) {
  const cam = evalSpatialCam(t), bt = BRIEF.beats.find((b, i) => b.macro === 'breakthrough' || i === 2);
  const emMix = bt ? AE.colorCurtain(t, bt.start - 0.12, 0.42) * (1 - AE.colorCurtain(t, bt.end - 0.08, 0.38)) : 0;
  TEX.drawTexturedGround(ctx, W, H, PAL.bg, t, { kind: 'plaster', accentHex: emMix > 0.5 ? PAL.secondary : PAL.accent, speakerHaloY: 0.46, parallaxX: -cam.x * 0.18, parallaxY: -cam.y * 0.18, gridAlpha: 0.04, grainAlpha: 0.045 });
  if (emMix > 0.01) { const eg = ctx.createRadialGradient(W * 0.5, H * 0.46, 40, W * 0.5, H * 0.46, W * 0.72); eg.addColorStop(0, `rgba(28,232,128,${(0.24 * emMix).toFixed(3)})`); eg.addColorStop(1, 'rgba(0,0,0,0)'); ctx.fillStyle = eg; ctx.fillRect(0, 0, W, H); }
  ctx.save(); applyStandaloneCamOverride(ctx); ctx.translate(W * 0.5, H * 0.5); ctx.rotate(cam.rollDeg * Math.PI / 180); ctx.scale(cam.zoom, cam.zoom); ctx.translate(-cam.x, -cam.y);
  STATIONS.forEach((st, i) => {
    const b = st.beat, ov = getNodeOv(b.id), isEm = b.macro === 'breakthrough' || i === 2, accent = (ov && ov.color) ? ov.color : (isEm ? PAL.secondary : PAL.accent);
    ctx.save(); ctx.translate(st.x, st.y); ctx.strokeStyle = isEm ? 'rgba(28,232,128,0.18)' : 'rgba(245,158,11,0.16)'; ctx.lineWidth = 1.6;
    ctx.beginPath(); ctx.arc(0, 0, 440 + i * 28, t * 0.22 + i, t * 0.22 + i + Math.PI * 1.45); ctx.stroke();
    ctx.setLineDash([7, 11]); ctx.beginPath(); ctx.arc(0, 0, 310, -t * 0.18, -t * 0.18 + Math.PI * 1.7); ctx.stroke(); ctx.setLineDash([]);
    const tOut = i < STATIONS.length - 1 ? handoffOverlap(b.end, { overlapSec: 0.09 }).exitStart : null;
    const lc = elementLifecycle(t, b.start - 0.10, tOut, { enterDur: 0.36, exitDur: 0.22, enterY: 42, scaleIn: 0.92, exitMode: b.exit_mode });
    withNodeTransform(ctx, lc, ov, b.exit_mode, 0, 0, [-480, -480, 960, 960], () => {
      drawPropOrFallback(ctx, b.glb_asset, 0, -255, 360, t + i * 0.9, accent, PAL.surface);
      const pillLc = staggerLifecycle(t, 0, 3, b.start - 0.08, tOut, { enterY: 22, exitMode: b.exit_mode });
      ctx.save(); ctx.globalAlpha = lc.alpha * pillLc.alpha; rr(ctx, -120, -48 + pillLc.dy, 240, 48, 24); ctx.fillStyle = isEm ? 'rgba(28,232,128,0.16)' : 'rgba(245,158,11,0.16)'; ctx.fill(); ctx.strokeStyle = accent; ctx.lineWidth = 1.6; ctx.stroke();
      ctx.fillStyle = accent; ctx.font = `700 24px ${FONT_BODY}`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(isoLtr(`0${i + 1} · ${b.macro.toUpperCase()}`), 0, -24 + pillLc.dy); ctx.restore();
      drawRtlHeadline(ctx, (ov && ov.text != null) ? ov.text : b.headline_ar, b.highlight_word, 0, 125, 860, 78, PAL.ink, accent, isEm ? 'rgba(28,232,128,0.68)' : 'rgba(245,158,11,0.72)', FONT_DISPLAY);
      const subLc = staggerLifecycle(t, 2, 3, b.start, tOut, { enterY: 24, exitMode: b.exit_mode });
      if (b.subline_ar && subLc.visible) { ctx.save(); ctx.globalAlpha = lc.alpha * subLc.alpha * 0.86; ctx.direction = 'rtl'; ctx.textAlign = 'center'; ctx.font = `500 34px ${FONT_BODY}`; ctx.fillStyle = PAL.ink; ctx.fillText(isoLtr(b.subline_ar), 0, 290 + subLc.dy); ctx.restore(); }
    });
    ctx.restore();
  });
  ctx.restore();
}
"""

_JS_EDITORIAL_BENTO = r"""
function drawBentoBeat(c, b, idx, t, tOut) {
  const isSage = idx % 2 === 0, ov = getNodeOv(b.id), kit = window.EditorialBentoKit || TEX;
  if (isSage && kit.drawEditorialDotSurface) kit.drawEditorialDotSurface(c, W, H, PAL.bg, t, { dotStep: 28, parallaxX: Math.sin(t * 0.8) * 16 });
  else if (!isSage && kit.drawGraphPaperSurface) kit.drawGraphPaperSurface(c, W, H, PAL.surface, t, { minorStep: 36, parallaxY: Math.cos(t * 0.7) * 14 });
  else TEX.drawTexturedGround(c, W, H, isSage ? PAL.bg : PAL.surface, t, { kind: isSage ? 'linen' : 'plaster' });
  const ink = isSage ? PAL.ink : PAL.secondary, accent = (ov && ov.color) ? ov.color : (isSage ? PAL.accent : PAL.bg);
  const lc = elementLifecycle(t, b.start - 0.14, tOut, { enterDur: 0.34, exitDur: 0.22, enterY: 36, scaleIn: 0.94, exitMode: b.exit_mode });
  withNodeTransform(c, lc, ov, b.exit_mode, W * 0.5, H * 0.5, [48, 170, W - 96, H - 240], () => {
    rr(c, 84, 210, W - 168, 520, 34); c.fillStyle = isSage ? 'rgba(249,242,203,0.12)' : 'rgba(70,88,63,0.10)'; c.fill(); c.lineWidth = 2; c.strokeStyle = isSage ? 'rgba(249,242,203,0.34)' : 'rgba(70,88,63,0.28)'; c.stroke();
    drawRtlHeadline(c, (ov && ov.text != null) ? ov.text : b.headline_ar, b.highlight_word, W * 0.5, 430, 820, 74, ink, accent, 'rgba(0,0,0,0.22)', FONT_DISPLAY);
    if (b.subline_ar) { c.save(); c.direction = 'rtl'; c.textAlign = 'center'; c.font = `600 32px ${FONT_BODY}`; c.fillStyle = ink; c.globalAlpha = 0.85; c.fillText(isoLtr(b.subline_ar), W * 0.5, 635); c.restore(); }
    [{ k: `0${idx + 1}`, v: b.macro.toUpperCase() }, { k: `${FPS}fps`, v: 'إيقاع سينمائي' }, { k: '180°', v: 'غالق بصري' }].forEach((m, mi) => {
      const mlc = staggerLifecycle(t, mi, 3, b.start - 0.04, tOut, { enterY: 30, exitMode: b.exit_mode }); if (!mlc.visible) return;
      const cw = 282, cx = 84 + mi * (cw + 33), cy = 780 + mlc.dy + Math.sin(t * 1.5 + mi) * 3;
      c.save(); c.globalAlpha = lc.alpha * mlc.alpha; rr(c, cx, cy, cw, 196, 26); c.fillStyle = isSage ? '#FDF9D6' : '#46583F'; c.fill(); c.fillStyle = isSage ? '#253120' : '#FDF9D6';
      c.textAlign = 'center'; c.textBaseline = 'middle'; c.font = `900 44px ${FONT_DISPLAY}`; c.fillText(isoLtr(m.k), cx + cw * 0.5, cy + 78); c.font = `600 24px ${FONT_BODY}`; c.fillText(isoLtr(m.v), cx + cw * 0.5, cy + 138); c.restore();
    });
    const pipLc = staggerLifecycle(t, 2, 3, b.start, tOut, { enterY: 48, exitMode: b.exit_mode });
    if (pipLc.visible) {
      c.save(); c.globalAlpha = lc.alpha * pipLc.alpha; rr(c, 84, 1025 + pipLc.dy, W - 168, 720, 38); c.fillStyle = isSage ? 'rgba(37,49,32,0.72)' : 'rgba(70,88,63,0.14)'; c.fill();
      c.lineWidth = 2.2; c.strokeStyle = isSage ? 'rgba(253,249,214,0.42)' : 'rgba(70,88,63,0.38)'; c.stroke(); drawPropOrFallback(c, b.glb_asset, W * 0.5, 1385 + pipLc.dy, 420, t + idx, accent, isSage ? PAL.surface : PAL.secondary); c.restore();
    }
  });
}
function renderTemplate(t) {
  const wipeDur = 0.38; ctx.save(); applyStandaloneCamOverride(ctx);
  for (let i = 0; i < BRIEF.beats.length - 1; i++) {
    const cur = BRIEF.beats[i], next = BRIEF.beats[i + 1], ws = cur.end - 0.14;
    if (t >= ws && t <= ws + wipeDur) {
      const w = AE.curtainWipeTransition(t, ws, wipeDur), edgeX = Math.round(W * w.wipeX);
      ctx.save(); ctx.translate(W * 0.5 + w.outX, H * 0.5); ctx.scale(w.outScale, w.outScale); ctx.translate(-W * 0.5, -H * 0.5); drawBentoBeat(ctx, cur, i, t, cur.end + wipeDur);
      if (w.outDim > 0.01) { ctx.fillStyle = `rgba(18,22,16,${w.outDim.toFixed(3)})`; ctx.fillRect(0, 0, W, H); } ctx.restore();
      ctx.save(); ctx.beginPath(); ctx.rect(edgeX, 0, W - edgeX + 4, H); ctx.clip(); ctx.translate(W * 0.5 + w.inX, H * 0.5); ctx.scale(w.inScale, w.inScale); ctx.translate(-W * 0.5, -H * 0.5); drawBentoBeat(ctx, next, i + 1, t, null); ctx.restore();
      const sh = ctx.createLinearGradient(edgeX - w.edgeShadowPx, 0, edgeX, 0); sh.addColorStop(0, 'rgba(0,0,0,0)'); sh.addColorStop(1, 'rgba(0,0,0,0.34)'); ctx.fillStyle = sh; ctx.fillRect(edgeX - w.edgeShadowPx, 0, w.edgeShadowPx, H); ctx.restore(); return;
    }
  }
  let idx = BRIEF.beats.findIndex((b) => t >= b.start && t < b.end); if (idx < 0) idx = BRIEF.beats.length - 1;
  const cur = BRIEF.beats[idx], tOut = idx < BRIEF.beats.length - 1 ? handoffOverlap(cur.end, { overlapSec: 0.09 }).exitStart : null;
  drawBentoBeat(ctx, cur, idx, t, tOut); ctx.restore();
}
"""

_JS_ROYAL_TRAVERTINE = r"""
function drawVenetianArch(c, x, y, w, h, t) {
  c.beginPath(); c.moveTo(x, y + h); c.lineTo(x, y + w * 0.5); c.arc(x + w * 0.5, y + w * 0.5, w * 0.5, Math.PI, 0, false); c.lineTo(x + w, y + h); c.closePath();
  const gold = c.createLinearGradient(x, y, x + w, y + h); gold.addColorStop(0, '#A88228'); gold.addColorStop(clamp(0.5 + 0.35 * Math.sin(t * 0.9), 0.15, 0.85), '#F7DF8E'); gold.addColorStop(1, '#B3892B'); return gold;
}
function renderTemplate(t) {
  const breath = 1.0 + Math.sin(t * 0.65) * 0.012; ctx.save(); applyStandaloneCamOverride(ctx);
  TEX.drawTexturedGround(ctx, W, H, PAL.bg, t, { kind: 'plaster', accentHex: PAL.accent, speakerHaloY: 0.44, parallaxX: Math.sin(t * 0.45) * 18, parallaxY: Math.cos(t * 0.38) * 12, gridAlpha: 0.024, grainAlpha: 0.042 });
  ctx.save(); ctx.translate(W * 0.5, H * 0.5); ctx.scale(breath, breath); ctx.translate(-W * 0.5, -H * 0.5);
  const archGold = drawVenetianArch(ctx, 88, 178, W - 176, H - 300, t); ctx.fillStyle = PAL.surface; ctx.fill();
  ctx.save(); ctx.clip(); TEX.drawTexturedGround(ctx, W, H, PAL.surface, t, { kind: 'linen', accentHex: PAL.accent, speakerHaloY: 0.42, gridAlpha: 0.018, grainAlpha: 0.04 });
  const rim = ctx.createRadialGradient(W * 0.5, H * 0.38, 40, W * 0.5, H * 0.38, 520); rim.addColorStop(0, 'rgba(247,223,142,0.30)'); rim.addColorStop(0.6, 'rgba(212,175,55,0.08)'); rim.addColorStop(1, 'rgba(0,0,0,0)'); ctx.fillStyle = rim; ctx.fillRect(0, 0, W, H); ctx.restore();
  drawVenetianArch(ctx, 88, 178, W - 176, H - 300, t); ctx.lineWidth = 4; ctx.strokeStyle = archGold; ctx.stroke();
  drawVenetianArch(ctx, 112, 202, W - 224, H - 348, t); ctx.lineWidth = 1.4; ctx.strokeStyle = 'rgba(247,223,142,0.55)'; ctx.stroke();
  BRIEF.beats.forEach((b, idx) => {
    const ov = getNodeOv(b.id), tOut = idx < BRIEF.beats.length - 1 ? handoffOverlap(b.end, { overlapSec: 0.09 }).exitStart : null;
    const lc = elementLifecycle(t, b.start - 0.09, tOut, { enterDur: 0.36, exitDur: 0.22, enterY: 36, scaleIn: 0.94, exitMode: b.exit_mode });
    withNodeTransform(ctx, lc, ov, b.exit_mode, W * 0.5, H * 0.5, [112, 220, W - 224, H - 360], () => {
      drawPropOrFallback(ctx, b.glb_asset, W * 0.5, 580, 390, t + idx * 0.7, PAL.accent, PAL.secondary);
      const goldInk = ctx.createLinearGradient(220, 840, 860, 1080); goldInk.addColorStop(0, '#DFBE62'); goldInk.addColorStop(0.5, '#FFF2BE'); goldInk.addColorStop(1, '#C59A34');
      drawRtlHeadline(ctx, (ov && ov.text != null) ? ov.text : b.headline_ar, b.highlight_word, W * 0.5, 960, 760, 76, '#FAF3E4', (ov && ov.color) ? ov.color : goldInk, 'rgba(212,175,55,0.52)', FONT_ROYAL);
      const cardLc = staggerLifecycle(t, 1, 2, b.start + 0.04, tOut, { enterY: 32, exitMode: b.exit_mode });
      if (cardLc.visible) {
        const cy = 1190 + cardLc.dy; ctx.save(); ctx.globalAlpha = lc.alpha * cardLc.alpha; ctx.shadowColor = 'rgba(18,10,15,0.42)'; ctx.shadowBlur = 34; ctx.shadowOffsetY = 14; rr(ctx, 152, cy, W - 304, 340, 32);
        const glass = ctx.createLinearGradient(152, cy, W - 152, cy + 340); glass.addColorStop(0, 'rgba(255,248,234,0.22)'); glass.addColorStop(0.5, 'rgba(237,227,210,0.11)'); glass.addColorStop(1, 'rgba(212,175,55,0.14)');
        ctx.fillStyle = glass; ctx.fill(); ctx.shadowColor = 'transparent'; ctx.lineWidth = 1.8; ctx.strokeStyle = 'rgba(247,223,142,0.52)'; ctx.stroke();
        ctx.direction = 'rtl'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillStyle = '#F7DF8E'; ctx.font = `700 26px ${FONT_BODY}`; ctx.fillText(isoLtr(`0${idx + 1} · 24K SANCTUARY`), W * 0.5, cy + 72);
        ctx.fillStyle = '#FDF8EE'; ctx.font = `600 36px ${FONT_BODY}`; wrapRtl(ctx, b.subline_ar || BRIEF.cta_ar, W - 380).slice(0, 2).forEach((ln, li) => ctx.fillText(ln, W * 0.5, cy + 166 + li * 54)); ctx.restore();
      }
    });
  });
  ctx.restore(); ctx.restore();
}
"""

_TEMPLATE_RENDERERS = {"infinite_spatial_3d": _JS_INFINITE_SPATIAL, "editorial_bento_pip": _JS_EDITORIAL_BENTO, "royal_travertine_sanctuary": _JS_ROYAL_TRAVERTINE}


def _build_scene_html(nb: dict[str, Any]) -> str:
    tid = nb["template_id"]
    bento_tag = '<script src="/studio/editorial_bento_kit.js"></script>\n' if tid == "editorial_bento_pip" else ""
    importmap_tag = (
        '<script type="importmap">{"imports":{"three":"/studio/three/three.module.js","three/addons/":"/studio/three/addons/"}}</script>\n'
        if any(bool(b.get("glb_asset")) for b in nb["beats"]) else ""
    )
    proxies = "\n".join(
        f'  <div class="node-proxy" data-node-id="{html.escape(b["id"], quote=True)}" dir="rtl">{_wrap_bdi_html(b["headline_ar"])}</div>'
        for b in nb["beats"]
    )
    hud_meta = f'<bdi dir="ltr">{nb["fps"]}fps · {nb["duration_sec"]:.1f}s</bdi>'
    return (
        f'<!DOCTYPE html>\n<html lang="ar" dir="rtl">\n<head>\n<meta charset="utf-8" />\n'
        f'<meta name="viewport" content="width=1080, height=1920, initial-scale=1.0" />\n'
        f'<title>{html.escape(nb["title"])} — Sadeq Studio Turbo ({tid})</title>\n<style>\n'
        f'html,body{{margin:0;padding:0;width:1080px;height:1920px;overflow:hidden;background:{nb["palette"]["bg"]};font-family:"29LT Bukra","Bukra","Alexandria","IBM Plex Sans Arabic","Cairo",sans-serif;}}\n'
        f'#stage{{position:relative;width:1080px;height:1920px;overflow:hidden;}}#c{{display:block;width:1080px;height:1920px;}}\n'
        f'#studio-hud{{position:absolute;top:52px;left:56px;right:56px;display:flex;justify-content:space-between;align-items:center;padding:14px 28px;border-radius:999px;background:rgba(16,14,14,0.42);border:1px solid rgba(255,255,255,0.16);color:#FAF6EE;font-size:24px;font-weight:700;pointer-events:none;z-index:5;}}\n'
        f'.node-proxy{{position:absolute;left:120px;top:760px;width:840px;min-height:180px;opacity:0;pointer-events:none;font-size:64px;text-align:center;}}\n'
        f'</style>\n<script src="/studio/ae_motion_kit.js"></script>\n<script src="/studio/studio_textures.js"></script>\n{bento_tag}{importmap_tag}</head>\n'
        f'<body>\n<div id="stage" data-width="1080" data-height="1920" data-duration="{nb["duration_sec"]}" data-fps="{nb["fps"]}" data-template="{tid}">\n'
        f'  <canvas id="c" width="1080" height="1920"></canvas>\n'
        f'  <header id="studio-hud" dir="rtl"><span>{_wrap_bdi_html(nb["title"])}</span><span>{hud_meta}</span></header>\n{proxies}\n</div>\n'
        f'<script>\n(function () {{\n"use strict";\n'
        f'const W = 1080, H = 1920, DURATION = {nb["duration_sec"]}, FPS = {nb["fps"]};\n'
        f'const BRIEF = {_safe_json(nb)};\nconst PAL = BRIEF.palette;\n'
        f'const FONT_DISPLAY = \'"29LT Bukra", "Bukra", "Alexandria", "IBM Plex Sans Arabic", "Cairo", sans-serif\';\n'
        f'const FONT_BODY = \'"Alexandria", "IBM Plex Sans Arabic", "Cairo", sans-serif\';\n'
        f'const FONT_ROYAL = \'"Amiri", "29LT Bukra", "Alexandria", Georgia, serif\';\n'
        f'const canvas = document.getElementById("c"), ctx = canvas.getContext("2d", {{ alpha: false }});\n'
        f'{_JS_SHARED_HELPERS}\n{_TEMPLATE_RENDERERS[tid]}\n'
        f'window.__isTransitionWindow = (t) => {{ for (let i = 0; i < BRIEF.beats.length - 1; i++) {{ const e = BRIEF.beats[i].end; if (t >= e - 0.26 && t <= e + 0.34) return true; }} return false; }};\n'
        f'window.__setTime = (t) => {{ const safeT = clamp(Number.isFinite(+t) ? +t : 0, 0, DURATION); renderTemplate(safeT); return safeT; }};\n'
        f'const withTimeout = (p, ms) => new Promise((res) => {{ const id = setTimeout(() => res(null), ms); Promise.resolve(p).then((v) => {{ clearTimeout(id); res(v); }}, () => {{ clearTimeout(id); res(null); }}); }});\n'
        f'window.__ready = (async () => {{ if (document.fonts && document.fonts.ready) await withTimeout(document.fonts.ready, 1200); await withTimeout(initGLBAssets(), 2200); window.__setTime(0); return true; }})();\n'
        f'}})();\n</script>\n</body>\n</html>\n'
    )


def compile_turbo_scene_html(brief: dict[str, Any], out_dir: Path | str) -> dict[str, Any]:
    """Compile a Turbo/Hero JSON brief into `scene_turbo_60fps.html` + `turbo_brief.json` (< 50ms)."""
    t0 = time.perf_counter()
    normalized = normalize_turbo_brief(brief)
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    html_path, brief_path = out_path / "scene_turbo_60fps.html", out_path / "turbo_brief.json"
    html_path.write_text(_build_scene_html(normalized), encoding="utf-8")
    brief_path.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "ok": True, "template_id": normalized["template_id"], "mode": normalized["mode"],
        "html_path": str(html_path), "brief_path": str(brief_path),
        "duration_sec": normalized["duration_sec"], "fps": normalized["fps"],
        "beat_count": len(normalized["beats"]), "compile_ms": round((time.perf_counter() - t0) * 1000.0, 3),
    }
