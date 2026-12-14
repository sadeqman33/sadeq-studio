import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent

STYLE_PACKS = [
    ('studio-wall-depth', 'عمق الجدار'),
    ('editorial-spotlight', 'تغطية تحريرية'),
    ('podcast-rhythm', 'إيقاع البودكاست'),
    ('glass-clarity', 'بطاقات زجاجية'),
    ('lounge-prestige', 'فخامة داكنة'),
    ('tactile-story', 'قصة ورقية'),
    ('hairline-editorial', 'خط شعرة تحريري'),
    ('documentary-depth', 'وثائقي عميق'),
    ('device-showcase', 'عرض تطبيقات'),
    ('realestate-speedramp', 'تور عقاري سبيد-رامب'),
    ('walktalk-gold-depth', 'مشي وحوار عمق ذهبي'),
    ('luxury-serif-authority', 'سلطة تحريرية فاخرة'),
]

STRUCTURED_CARDS = [
    'calloutFrame',
    'glassStat',
    'rtlChecklist',
    'lowerThird',
    'stackTag',
    'progressBar',
    'depthTitle',
    'glassArch',
    'paperQuote',
    'hairlineFrame',
    'deviceMockup',
]

QA_CHECKS = [
    'stream_metadata',
    'black_frames',
    'frozen_frames',
    'audio_loudness',
    'color_fidelity',
]

CAPTION_THEMES = [
    'one_loud_word',
    'chest_whisper',
    'soft_glow',
    'frosted_pill',
    'two_tone_stack',
]


class FrontendPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / 'index.html').read_text(encoding='utf-8')
        cls.app_js = (ROOT / 'app.js').read_text(encoding='utf-8')
        cls.studio_ui_js = (ROOT / 'studio_ui.js').read_text(encoding='utf-8')
        cls.studio_ui_css = (ROOT / 'studio_ui.css').read_text(encoding='utf-8')

    def test_js_syntax_check(self):
        for filename in ('app.js', 'studio_ui.js', 'layers.js', 'layers_ui.js', 'timeline_ui.js', 'captions_ui.js', 'motion_bank_ui.js'):
            res = subprocess.run(
                ['node', '--check', str(ROOT / filename)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, f'node --check failed for {filename}: {res.stderr}')

    def test_existing_dom_ids_and_arabic_rtl_preserved(self):
        self.assertIn('<html lang="ar" dir="rtl">', self.html)
        ids = re.findall(r'\bid="([^"]+)"', self.html)
        self.assertEqual(len(ids), len(set(ids)), 'Duplicate DOM IDs found in index.html')

        required_legacy_ids = [
            'bootScreen', 'projects', 'projectName', 'ratio', 'exportResolution', 'exportFps', 'renderer',
            'focusEditor', 'undo', 'redo', 'save', 'export', 'createVideo', 'frame', 'video',
            'voicePreview', 'overlay', 'layerPreview', 'previewSelectionBox', 'emptyPreview',
            'play', 'previousClip', 'nextClip', 'clock', 'scrub', 'saveState', 'exports',
            'timelineBody', 'timelineCanvas', 'playhead', 'ruler', 'clips', 'textTrack', 'layerTracks',
            'audioTrack', 'voiceTrack', 'quickLayerBar', 'captionsPanel', 'inlineTextEditor',
            'creationDialog', 'creationForm', 'creationBrief', 'create_preset', 'creationSubmit',
            'motionBankDialog', 'memoryDialog', 'transcriptDialog', 'worksPanel', 'voicePanel',
        ]
        id_set = set(ids)
        for req_id in required_legacy_ids:
            self.assertIn(req_id, id_set, f'Required legacy DOM ID #{req_id} missing from index.html')

    def test_dual_video_proxy_polling_and_hybrid_renderer_contracts(self):
        # Dual <video> elements + dynamic fonts style + caption_track preview container
        self.assertIn('<video id="video"', self.html)
        self.assertIn('<video id="videoStandby"', self.html)
        self.assertIn('<style id="dynamic-fonts"></style>', self.html)
        self.assertIn('id="captionTrackPreview"', self.html)

        # Hybrid renderer option alongside Remotion, Hyperframes, and basic
        self.assertRegex(self.html, r'<option value="hybrid">[^<]*محرك سريع هجين')
        self.assertIn('<option value="remotion">', self.html)
        self.assertIn('<option value="hyperframes">', self.html)
        self.assertIn('<option value="basic">', self.html)

        # Lightweight polling hits /api/status/<pid> first with graceful /api/project/<pid> fallback
        self.assertIn("'/api/status/'", self.app_js)
        self.assertIn("'/api/project/'", self.app_js)
        self.assertIn('active_work_id', self.app_js)
        self.assertIn('updated_at', self.app_js)

        # Proxy preview preferred with seamless /media/ fallback
        self.assertIn('/api/proxy/', self.app_js)
        self.assertIn('proxyFailed', self.app_js)
        self.assertIn('swapPreviewVideos', self.app_js)
        self.assertIn('preloadNextClip', self.app_js)

        # Both (fw, fh) passed into StudioLayers.style()
        self.assertIn('StudioLayers.style(l,globalTime,fw,fh)', self.app_js)

        # Dynamic local fonts loaded from /api/fonts & /api/font-file
        self.assertIn("'/api/fonts'", self.app_js)
        self.assertIn('/api/font-file?name=', self.app_js)
        self.assertIn("'dynamic-fonts'", self.app_js)

    def test_nine_style_packs_review_extractor_qa_and_preflight_ui_contracts(self):
        # Active work Style Pack badge + Preflight Sheet + Review Page + Style Extractor + Export QA controls
        self.assertIn('id="activeStylePackBadge"', self.html)
        self.assertIn('id="preflightBtn"', self.html)
        self.assertIn('معاينة سريعة (Preflight Sheet)', self.html)
        self.assertIn('id="preflightDialog"', self.html)
        self.assertIn('id="preflightImage"', self.html)
        self.assertIn('id="create_style_pack"', self.html)
        self.assertIn('id="creationStylePacks"', self.html)

        # Task 1: Review Page launch button + open notes badge
        self.assertIn('id="openReviewPageBtn"', self.html)
        self.assertIn('صفحة المراجعة والتعديلات', self.html)
        self.assertIn('id="reviewNotesBadge"', self.html)
        self.assertIn('/review/', self.studio_ui_js)
        self.assertIn('/api/review/', self.studio_ui_js)

        # Task 2: All 12 built-in Style Packs + custom pack badge + Reference Style Extractor modal
        self.assertEqual(len(STYLE_PACKS), 12)
        for pack_id, name_ar in STYLE_PACKS:
            self.assertIn(f'data-style-pack="{pack_id}"', self.html)
            self.assertIn(name_ar, self.html)
            self.assertIn(pack_id, self.studio_ui_js)
            self.assertIn(name_ar, self.studio_ui_js)

        # Wave 4B: Fast Reference Link Reverse-Engineering Gateway UI contracts
        self.assertIn('id="refGatewayBtn"', self.html)
        self.assertIn('بوابة تقليد رابط', self.html)
        self.assertIn('id="refGatewayDialog"', self.html)
        self.assertIn('id="refGatewayForm"', self.html)
        self.assertIn('id="refGatewayUrl"', self.html)
        self.assertIn('id="refGatewayPath"', self.html)
        self.assertIn('id="refGatewayPickFile"', self.html)
        self.assertIn('id="refGatewayAsset"', self.html)
        self.assertIn('id="refGatewayName"', self.html)
        self.assertIn('id="refGatewayRunOcr"', self.html)
        self.assertIn('id="refGatewayRunAsr"', self.html)
        self.assertIn('id="refGatewaySavePack"', self.html)
        self.assertIn('id="runRefAnalyzeBtn"', self.html)
        self.assertIn('حلّل الرابط بالكامل', self.html)
        self.assertIn('id="refGatewayHookStrip"', self.html)
        self.assertIn('id="refGatewayContactSheet"', self.html)
        self.assertIn('id="refGatewayMetrics"', self.html)
        self.assertIn('id="refGatewaySwatches"', self.html)
        self.assertIn('id="refGatewayOcr"', self.html)
        self.assertIn('id="refGatewaySpeech"', self.html)
        self.assertIn('id="refGatewayAudioCues"', self.html)
        self.assertIn('id="refGatewaySummary"', self.html)
        self.assertIn('id="refGatewaySavedPack"', self.html)
        self.assertIn('id="refGatewayHistory"', self.html)
        self.assertIn('id="applyRefStyleBtn"', self.html)
        self.assertIn('طبّق نفس الستايل على مشروعي الحالي', self.html)
        self.assertIn('id="copyRefReportBtn"', self.html)
        self.assertIn('نسخ التقرير للذكاء الاصطناعي', self.html)
        self.assertIn("'/api/reference-gateway/analyze'", self.studio_ui_js)
        self.assertIn("'/api/reference-gateway/apply'", self.studio_ui_js)
        self.assertIn("'/api/reference-gateway/history'", self.studio_ui_js)
        self.assertIn('#refGatewayBtn', self.studio_ui_css)
        self.assertIn('#refGatewayDialog', self.studio_ui_css)
        self.assertIn('#applyRefStyleBtn', self.studio_ui_css)
        self.assertIn('data-style-pack="realestate-speedramp"', self.studio_ui_css)
        self.assertIn('data-style-pack="walktalk-gold-depth"', self.studio_ui_css)
        self.assertIn('data-style-pack="luxury-serif-authority"', self.studio_ui_css)
        self.assertIn('id="extractStyleBtn"', self.html)
        self.assertIn('استخراج ستايل من فيديو', self.html)
        self.assertIn('id="extractStyleDialog"', self.html)
        self.assertIn('id="extractStyleForm"', self.html)
        self.assertIn('id="extractStyleAsset"', self.html)
        self.assertIn('id="extractStylePath"', self.html)
        self.assertIn('id="extractStyleUrl"', self.html)
        self.assertIn('id="extractStyleName"', self.html)
        self.assertIn('id="extractStyleContactSheet"', self.html)
        self.assertIn("'/api/extract-style'", self.studio_ui_js)
        self.assertIn('مستخرج', self.studio_ui_js)
        self.assertIn('extracted_reference', self.studio_ui_js)

        # Task 3: Automated Export QA button & verdict modal + all 5 checks
        self.assertIn('id="exportQaBtn"', self.html)
        self.assertIn('فحص نهائي (QA)', self.html)
        self.assertIn('id="exportQaDialog"', self.html)
        self.assertIn('id="exportQaVerdict"', self.html)
        self.assertIn('id="exportQaChecks"', self.html)
        self.assertIn("'/api/export-qa'", self.studio_ui_js)
        for chk in QA_CHECKS:
            self.assertIn(chk, self.studio_ui_js)

        # Dynamic Style Packs fetch & Preflight Sheet POST in studio_ui.js
        self.assertIn('/api/style-packs?project=', self.studio_ui_js)
        self.assertIn("'/api/preflight-sheet'", self.studio_ui_js)
        self.assertIn('refreshStylePackBadge', self.studio_ui_js)

    def test_timeline_v2_preview_contracts_and_css(self):
        # Camera modes
        for mode in ('punchIn', 'pushIn', 'pullOut', 'handheld'):
            self.assertIn(f"'{mode}'", self.app_js)

        # All 5 caption themes + BiDi + isolation + chest safe zone
        for theme in CAPTION_THEMES:
            self.assertIn(theme, self.app_js)
        self.assertIn('<bdi dir="ltr" class="bdi-ltr">', self.app_js)
        self.assertIn("isolation='isolate'", self.app_js)
        self.assertIn('Math.max(56,Math.min(70', self.app_js)

        # All 11 structured cards (including hairlineFrame & deviceMockup)
        for card in STRUCTURED_CARDS:
            self.assertIn(f"'{card}'", self.app_js)

        # CSS parity checks
        self.assertIn('backdrop-filter:blur(14px)', self.studio_ui_css)
        self.assertIn('isolation:isolate', self.studio_ui_css)
        self.assertIn('font-variant-numeric:tabular-nums', self.studio_ui_css)
        self.assertIn('unicode-bidi:isolate', self.studio_ui_css)
        self.assertIn('.caption-track-preview', self.studio_ui_css)
        self.assertIn('.v2-glass-stat', self.studio_ui_css)
        self.assertIn('.v2-paper-quote', self.studio_ui_css)
        self.assertIn('.v2-glass-arch', self.studio_ui_css)
        self.assertIn('.v2-hairline-frame', self.studio_ui_css)
        self.assertIn('.v2-hairline-tick', self.studio_ui_css)
        self.assertIn('.v2-device-mockup', self.studio_ui_css)
        self.assertIn('.v2-device-phone', self.studio_ui_css)
        self.assertIn('.v2-device-laptop', self.studio_ui_css)
        self.assertIn('.v2-device-sheen', self.studio_ui_css)
        self.assertIn('#openReviewPageBtn', self.studio_ui_css)
        self.assertIn('.review-notes-badge', self.studio_ui_css)
        self.assertIn('#extractStyleDialog', self.studio_ui_css)
        self.assertIn('#exportQaDialog', self.studio_ui_css)
        self.assertIn('.sp-origin-badge', self.studio_ui_css)
        self.assertIn('#preflightDialog', self.studio_ui_css)
        self.assertIn('.style-pack-grid', self.studio_ui_css)

    def test_creation_wizard_explicit_submit_guard(self):
        # Static guard: openCreation never calls /api/create-video or startVideoJob
        open_fn = ''
        for line in self.studio_ui_js.splitlines():
            if line.startswith('function openCreation('):
                open_fn = line
                break
        self.assertTrue(open_fn, 'openCreation function must exist in studio_ui.js')
        self.assertNotIn('/api/create-video', open_fn)
        self.assertNotIn('/api/produce', open_fn)
        self.assertNotIn('startVideoJob', open_fn)
        self.assertIn('showModal()', open_fn)
        # All 12 style pack buttons + extractStyleBtn are explicit type="button" (never form submit)
        pack_buttons = re.findall(r'<button[^>]+data-style-pack="[^"]+"[^>]*>', self.html)
        self.assertEqual(len(pack_buttons), 12)
        for tag in pack_buttons:
            self.assertIn('type="button"', tag)
        extract_btn_match = re.search(r'<button[^>]+id="extractStyleBtn"[^>]*>', self.html)
        self.assertIsNotNone(extract_btn_match)
        self.assertIn('type="button"', extract_btn_match.group(0))
        # Final submit strictly requires creationStep === 2
        self.assertIn('if(creationStep!==2){creationGo(creationStep+1);return}', self.studio_ui_js)

    def test_reference_gateway_pure_dom_and_explicit_click_guard(self):
        # Verify openRefGatewayDialog never triggers analyze/apply/create automatically
        m_open = re.search(r'function openRefGatewayDialog\(\)\{[\s\S]*?\n\}', self.studio_ui_js)
        self.assertIsNotNone(m_open, 'openRefGatewayDialog function must exist in studio_ui.js')
        open_body = m_open.group(0)
        self.assertIn('showModal()', open_body)
        self.assertNotIn('/api/reference-gateway/analyze', open_body)
        self.assertNotIn('/api/reference-gateway/apply', open_body)
        self.assertNotIn('/api/create-video', open_body)
        self.assertNotIn('startVideoJob', open_body)

        # Verify ZERO innerHTML across the entire Reference Gateway block in studio_ui.js
        m_block = re.search(
            r'function getSelectedRefGatewayMode\(\)[\s\S]*?async function copyRefGatewayReport\(\)[\s\S]*?\n\}',
            self.studio_ui_js,
        )
        self.assertIsNotNone(m_block, 'Reference Gateway implementation block missing from studio_ui.js')
        self.assertNotIn('innerHTML', m_block.group(0), 'Reference Gateway UI must use 100% pure DOM creation (ZERO innerHTML)')
        self.assertNotIn('outerHTML', m_block.group(0))
        self.assertNotIn('insertAdjacentHTML', m_block.group(0))

        # Verify critical non-submit buttons carry explicit type="button"
        for btn_id in ('refGatewayBtn', 'applyRefStyleBtn', 'copyRefReportBtn', 'refGatewayPickFile', 'refGatewayRefreshHistory', 'refGatewayClose', 'refGatewayCancel'):
            m_btn = re.search(rf'<button[^>]+id="{btn_id}"[^>]*>', self.html)
            self.assertIsNotNone(m_btn, f'Missing button #{btn_id} in index.html')
            self.assertIn('type="button"', m_btn.group(0), f'Button #{btn_id} must explicitly set type="button"')

        # Verify #runRefAnalyzeBtn is the explicit analyze form submit button
        m_run = re.search(r'<button[^>]+id="runRefAnalyzeBtn"[^>]*>', self.html)
        self.assertIsNotNone(m_run)
        self.assertIn('type="submit"', m_run.group(0))

    def test_runtime_preview_behaviors_in_node(self):
        js = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const StudioMotion = require('./motion.js');
const StudioBank = require('./bank_motion.js');
const StudioLayers = require('./layers.js');

function escMock(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function serializeNode(node) {
  if (node && node.nodeType === 3) return escMock(node.nodeValue || '');
  if (!node || !node.tagName) return '';
  const tag = node.tagName.toLowerCase();
  const attrs = [];
  if (node.className) attrs.push(`class="${escMock(node.className)}"`);
  if (node.dir) attrs.push(`dir="${escMock(node.dir)}"`);
  if (node._src) attrs.push(`src="${escMock(node._src)}"`);
  if (node.href) attrs.push(`href="${escMock(node.href)}"`);
  for (const [k, v] of Object.entries(node.dataset || {})) {
    const attrName = 'data-' + k.replace(/[A-Z]/g, m => '-' + m.toLowerCase());
    attrs.push(`${attrName}="${escMock(v)}"`);
  }
  const styleParts = Object.entries(node.style || {})
    .filter(([k, v]) => typeof v === 'string' && v && k !== 'setProperty')
    .map(([k, v]) => `${k}:${v}`);
  if (styleParts.length) attrs.push(`style="${escMock(styleParts.join(';'))}"`);
  const open = attrs.length ? `<${tag} ${attrs.join(' ')}>` : `<${tag}>`;
  if (tag === 'img' || tag === 'br' || tag === 'input') return open;
  const inner = node._html
    ? node._html
    : (node.childNodes && node.childNodes.length ? node.childNodes.map(serializeNode).join('') : escMock(node._text || ''));
  return `${open}${inner}</${tag}>`;
}
function walkTree(root, pred, acc = []) {
  for (const c of root.children || []) {
    if (pred(c)) acc.push(c);
    walkTree(c, pred, acc);
  }
  return acc;
}
function matchSimpleSel(el, sel) {
  if (!el || !el.tagName) return false;
  const dm = sel.match(/^\[data-([a-z0-9-]+)="([^"]+)"\]$/i);
  if (dm) {
    const key = dm[1].replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
    return el.dataset?.[key] === dm[2];
  }
  if (sel.startsWith('.')) return el.classList.contains(sel.slice(1));
  return el.tagName.toLowerCase() === sel.toLowerCase();
}
function makeTextNode(val) {
  return { nodeType: 3, nodeValue: String(val ?? ''), textContent: String(val ?? '') };
}
function makeEl(tag, id = '') {
  const classes = new Set();
  const attrs = {};
  const listeners = {};
  const el = {
    nodeType: 1,
    tagName: tag.toUpperCase(),
    id,
    dir: '',
    href: '',
    style: {
      setProperty(k, v) { this[k] = String(v); },
    },
    dataset: {},
    children: [],
    childNodes: [],
    hidden: false,
    disabled: false,
    value: '',
    checked: false,
    type: '',
    open: false,
    clientWidth: 640,
    clientHeight: 360,
    readyState: 4,
    currentTime: 0,
    playbackRate: 1,
    muted: false,
    paused: true,
    volume: 1,
    options: [{ textContent: '1080p', value: '1080' }],
    selectedOptions: [{ textContent: '1080p', value: '1080' }],
    _html: '',
    _text: '',
    get innerHTML() {
      if (this._html) return this._html;
      if (this.childNodes.length) return this.childNodes.map(serializeNode).join('');
      return escMock(this._text);
    },
    set innerHTML(v) { this._html = String(v); this.children = []; this.childNodes = []; },
    get textContent() {
      if (this.childNodes.length) return this.childNodes.map(n => n.nodeType === 3 ? n.nodeValue : n.textContent).join('');
      return this._text;
    },
    set textContent(v) { this._text = String(v); this._html = ''; this.children = []; this.childNodes = []; },
    classList: {
      add(...xs) { xs.forEach(x => classes.add(x)); },
      remove(...xs) { xs.forEach(x => classes.delete(x)); },
      toggle(x, f) { const on = f === undefined ? !classes.has(x) : !!f; if (on) classes.add(x); else classes.delete(x); return on; },
      contains(x) { return classes.has(x); },
    },
    set className(v) { classes.clear(); String(v).split(/\s+/).filter(Boolean).forEach(x => classes.add(x)); },
    get className() { return [...classes].join(' '); },
    get firstElementChild() { return this.children[0] || null; },
    setAttribute(k, v) { attrs[k] = String(v); if (k === 'src') this._src = String(v); },
    getAttribute(k) { return k === 'src' ? (this._src ?? null) : (attrs[k] ?? null); },
    removeAttribute(k) { delete attrs[k]; if (k === 'src') delete this._src; },
    set src(v) { this._src = String(v); },
    get src() { return this._src || ''; },
    append(...nodes) {
      for (const n of nodes) {
        if (!n) continue;
        n.parentNode = this;
        this.childNodes.push(n);
        if (n.nodeType === 1) this.children.push(n);
      }
    },
    prepend(...nodes) {
      for (const n of nodes) {
        if (!n) continue;
        n.parentNode = this;
        this.childNodes.unshift(n);
        if (n.nodeType === 1) this.children.unshift(n);
      }
    },
    replaceChildren(...nodes) { this._html = ''; this._text = ''; this.children = []; this.childNodes = []; this.append(...nodes); },
    remove() {
      if (this.parentNode) {
        this.parentNode.children = this.parentNode.children.filter(c => c !== this);
        this.parentNode.childNodes = this.parentNode.childNodes.filter(c => c !== this);
      }
      this.parentNode = null;
    },
    querySelector(sel) {
      return walkTree(this, c => matchSimpleSel(c, sel))[0] || null;
    },
    querySelectorAll(sel) {
      return walkTree(this, c => matchSimpleSel(c, sel));
    },
    addEventListener(ev, fn) { (listeners[ev] ||= []).push(fn); },
    closest() { return null; },
    pause() { this.paused = true; },
    play() { this.paused = false; return Promise.resolve(); },
    load() {},
    showModal() { this.open = true; },
    close() { this.open = false; },
    focus() {},
    getBoundingClientRect() { return { left: 0, top: 0, right: this.clientWidth, bottom: this.clientHeight, width: this.clientWidth, height: this.clientHeight }; },
  };
  return el;
}

const byId = new Map();
function getEl(id) {
  if (!byId.has(id)) {
    const tag = id === 'video' || id === 'videoStandby' ? 'video' : id === 'dynamic-fonts' ? 'style' : 'div';
    byId.set(id, makeEl(tag, id));
  }
  return byId.get(id);
}

// Pre-seed key elements
const frame = getEl('frame'); frame.clientWidth = 640; frame.clientHeight = 360; // 16:9 landscape
const video = getEl('video');
const videoStandby = getEl('videoStandby');
const layerPreview = getEl('layerPreview');
const captionTrackPreview = getEl('captionTrackPreview');
const dynamicFonts = getEl('dynamic-fonts');
const overlay = getEl('overlay');
getEl('jobProgress').append(makeEl('span'));

const fetchLog = [];
let statusPayload = {
  project_id: 'aabbccddeeff',
  revision: 3,
  memory_revision: 3,
  active_work_id: 'w1',
  updated_at: 1000,
  work_count: 1,
  export_count: 0,
  job: { running: false },
  running: false,
};
let projectPayload = {
  project: {
    id: 'aabbccddeeff',
    name: 'مشروع اختبار',
    source: '/tmp/src',
    ratio: '16:9',
    renderer: 'hybrid',
    updated: 1000,
    active_work_id: 'w1',
    edit_fingerprint: 'fp1',
    project_memory: { revision: 3 },
    profile: { summary: '', colors: ['#111111', '#d4a359'] },
    assets: [{ id: 'a1', name: 'clip1.mp4', duration: 6 }, { id: 'a2', name: 'clip2.mp4', duration: 6 }],
    timeline: [
      { id: 'c1', asset: 'a1', start: 0, end: 3, text: '', mute: false, camera: { mode: 'punchIn', scale: 1.15, anchorX: 50, anchorY: 36 } },
      { id: 'c2', asset: 'a2', start: 0.5, end: 4, text: '', mute: false, camera: { mode: 'handheld', scale: 1.04, driftAmp: 0.35, driftHz: 0.3 } },
    ],
    layers: [],
    exports: [],
    work_list: [{ id: 'w1', title: 'فيديو 1', active: true, export_count: 0, style_pack: 'glass-clarity', open_review_notes: 3 }],
    voiceover: { text: '', dialect: '', voice: '', voiceProfile: 'default', direction: '', trimStart: 0, trimEnd: 0, offset: 0, gain: 1, originalGain: 1, enabled: false, asset: null },
    voiceover_assets: [],
    overlay_assets: [{ id: 'ov1', name: 'app-screen.png', path: '/tmp/app-screen.png', kind: 'image' }],
    reviews: [],
    results: [],
  },
  job: { running: false },
};

const openedUrls = [];
const clipboardWrites = [];
let mockCustomPacks = [
  { id: 'custom-fast-ad', name_ar: 'ستايل مرجعي سريع', name_en: 'Fast Ad Ref', summary_ar: 'ستايل مستخرج من فيديو مرجعي', caption_theme: 'frosted_pill', depth_behind_subject: false, custom: true, origin: 'extracted_reference', palette: { brand_primary: '#141820', primary_accent: '#ff6b4a' } },
];
let mockRefHistory = [
  {
    ref_id: 'prev-pin-001',
    title: 'جولة فيلا سابقة',
    name: 'جولة فيلا سابقة',
    platform: 'pinterest',
    archetype: 'walktalk-gold-depth',
    archetype_label_ar: 'مشي وحوار عمق ذهبي (عنوان خلف المتحدث)',
    style_pack_id: 'walktalk-gold-depth',
    duration: 22.5,
    aspect: '9:16',
    cuts_count: 8,
    asl_sec: 2.8,
    bpm: 114,
    hook_strip_url: '/ref-gateway/prev-pin-001/hook_strip.png',
    contact_sheet_url: '/ref-gateway/prev-pin-001/contact_sheet.png',
    summary_ar: 'ملخص تاريخي لرابط سابق.',
  },
];

const intervals = [];
const sandbox = {
  console,
  Math,
  Date,
  Set,
  Map,
  Number,
  String,
  Array,
  Object,
  JSON,
  Error,
  RegExp,
  encodeURIComponent,
  structuredClone,
  open: (url, target, features) => { openedUrls.push({ url, target, features }); return {}; },
  crypto: { randomUUID: () => '11223344-5566-7788-99aa-bbccddeeff00' },
  StudioMotion,
  StudioBank,
  StudioLayers,
  EditorHistory: { History: class { sync(){} record(){} accept(){} undo(){return null} redo(){return null} }, shortcut: () => null },
  LayerGeometry: { centre: () => ({x:50,y:50}), limits: () => ({min:.5,max:2}) },
  TimelineGeometry: { clamp: (v,a,b)=>Math.max(a,Math.min(b,v)), lanes: r=>[r], frame: v=>v },
  TimelineTools: { split: ()=>[], words: ()=>[] },
  TUI: { snap: true, follow: true, dragging: false },
  TL_LABEL: 110,
  layerSelection: new Set(),
  selectedLayer: null,
  groupScaleBase: null,
  syncTimelineView: () => {},
  positionPlayhead: () => {},
  renderLayersUI: () => {},
  scheduleTimelineMedia: () => {},
  updatePreviewSelection: () => {},
  syncQuickLayerBar: () => {},
  pumpTimelineMedia: () => {},
  bindLayerUI: () => {},
  bindCaptionUI: () => {},
  bindMotionBank: () => {},
  initTimelineUI: () => {},
  openInlineText: () => {},
  selectLayerFromClick: () => {},
  startPreviewMove: () => {},
  ResizeObserver: class { observe(){} },
  MutationObserver: class { observe(){} },
  localStorage: { _m: {}, getItem(k){return this._m[k]??null}, setItem(k,v){this._m[k]=String(v)} },
  history: { replaceState(){} },
  location: { search: '' },
  URLSearchParams,
  navigator: { clipboard: { writeText: async (txt)=>{ clipboardWrites.push(String(txt)); } } },
  setInterval: (fn, ms) => { intervals.push({ fn, ms }); return intervals.length; },
  setTimeout: () => 0,
  requestAnimationFrame: () => 1,
  cancelAnimationFrame: () => {},
  addEventListener: () => {},
  removeEventListener: () => {},
  Element: class {},
  Option: class { constructor(text, value) { this.textContent = text; this.value = value; } },
  document: {
    getElementById: (id) => getEl(id),
    createElement: (tag) => makeEl(tag),
    createTextNode: (txt) => makeTextNode(txt),
    querySelector: () => makeEl('div'),
    querySelectorAll: () => [],
    addEventListener: () => {},
    head: makeEl('head'),
    body: makeEl('body'),
    activeElement: null,
  },
  fetch: async (url, opts) => {
    fetchLog.push({ url, method: opts?.method || 'GET', body: opts?.body || null });
    if (url === '/api/health') return { ok: true, json: async () => ({ codex: true, ffmpeg: true, font: true, hybrid: true, remotion: true, hyperframes: true, cutout: true, transcription: true, style_packs: 12, builtin_style_packs: 12, reference_gateway: true, review_page: true, export_qa: true, style_extractor: true }) };
    if (url === '/api/projects') return { ok: true, json: async () => [{ id: 'aabbccddeeff', name: 'مشروع اختبار', analysis_at: 1 }] };
    if (url === '/api/fonts') return { ok: true, json: async () => ({ fonts: [{ family: 'Cairo', arabic: true, variable: false, weights: [400, 700] }, { family: 'Noto Kufi Arabic', arabic: true, variable: true, weight_range: [100, 900] }] }) };
    if (url.startsWith('/api/status/')) return { ok: true, json: async () => statusPayload };
    if (url.startsWith('/api/project/')) return { ok: true, json: async () => ({ ...projectPayload, edit_fingerprint: projectPayload.project.edit_fingerprint }) };
    if (url.startsWith('/api/video/')) {
      const aid = url.split('/').pop();
      return { ok: true, json: async () => ({ record: null, stale: false, source_fingerprint: 'fp_asset_' + aid }) };
    }
    if (url.startsWith('/api/review/')) return { ok: true, json: async () => ({ ok: true, review: { notes: [{ id: 'rn_1', status: 'open' }, { id: 'rn_2', status: 'open' }] }, agent_brief: { open_count: 2 } }) };
    if (url === '/api/reference-gateway/history') return { ok: true, json: async () => ({ ok: true, items: mockRefHistory }) };
    if (url.startsWith('/api/reference-gateway/history/')) {
      const rid = decodeURIComponent(url.split('/').pop());
      const found = mockRefHistory.find(x => x.ref_id === rid) || mockRefHistory[0];
      return { ok: true, json: async () => ({ ok: true, ...found, pacing: { cuts_count: found.cuts_count, asl_sec: found.asl_sec, hook_asl_sec: 1.8 }, audio: { bpm: found.bpm, beat_sync_ratio: 0.72, cut_sync_mode: 'beat_synced', integrated_lufs: -14.8, has_music_bed: true, music_energy_profile: 'speech_dominant_ducked', sfx_events: [{ preset: 'whoosh_soft', at: 1.2 }] } }) };
    }
    if (url === '/api/reference-gateway/analyze') {
      const body = JSON.parse(opts?.body || '{}');
      const createdPack = body.save_style_pack !== false ? {
        id: 'custom-ref-villa-88',
        origin: 'reference_gateway',
        name_ar: body.name || 'تور عقاري مرجعي',
        name_en: 'Reference Villa Style',
        summary_ar: 'ستايل مستخلص من بوابة الرابط',
        caption_theme: 'one_loud_word',
        depth_behind_subject: true,
        custom: true,
        extracted_palette: { brand_primary: '#0E141B', primary_accent: '#E8C47C' },
      } : null;
      if (createdPack && !mockCustomPacks.some(p => p.id === createdPack.id)) mockCustomPacks.push(createdPack);
      const report = {
        ok: true,
        ref_id: 'ref-pin-villa-88',
        title: body.name || 'Dubai Villa Speed-Ramp <img src=x onerror=alert(1)>',
        source_type: body.url ? 'pinterest' : 'local',
        hook_strip_url: '/ref-gateway/ref-pin-villa-88/hook_strip.png',
        contact_sheet_url: '/ref-gateway/ref-pin-villa-88/contact_sheet.png',
        video: { duration: 16.4, width: 1080, height: 1920, aspect: '9:16', fps: 24, fps_feel: '24fps cinematic' },
        pacing: { cuts_count: 9, cuts_per_10s: 5.5, asl_sec: 1.64, hook_asl_sec: 1.35, climax_min_shot_sec: 0.48, pacing_profile: 'high_energy', motion_profile: 'kinetic_snappy' },
        color: { mood: 'dark_luxury', color_temp: 'warm', p5_hex: '#0B0E14', dominant_surface_hex: '#141B24', accent_hex: '#E8C47C', p95_hex: '#F3EFE6', depth_canvas_suitable: true, headroom_calmness_score: 0.84 },
        ocr: {
          available: true,
          primary_script: 'mixed_bidi',
          dominant_caption_zone: 'upper_depth',
          has_hero_scale_contrast: true,
          text_density_ratio: 0.75,
          detected_texts: [
            { text: 'DUBAI VILLA <script>xss()</script>', zone: 'upper_depth', first_timestamp: 0.4, occurrences: 3 },
            { text: 'خصم 20% الآن', zone: 'chest_caption', first_timestamp: 2.1, occurrences: 2 },
          ],
        },
        audio: {
          has_audio: true,
          integrated_lufs: -14.2,
          true_peak_dbtp: -1.1,
          bpm: 124,
          bpm_confidence: 0.89,
          beat_sync_ratio: 0.88,
          cut_sync_mode: 'beat_synced',
          has_music_bed: true,
          music_energy_profile: 'music_driven_montage',
          bass_drops: [3.2, 8.4],
          sfx_events: [
            { preset: 'riser_soft', at: 0.45 },
            { preset: 'whoosh_soft', at: 1.90 },
            { preset: 'thump_soft', at: 3.20 },
          ],
          audio_summary_ar: 'صوت متوازن عند -14.2 LUFS مع إيقاع 124 BPM.',
        },
        speech: {
          available: body.run_asr !== false,
          has_speech: body.run_asr !== false,
          language: 'ar',
          word_count: 14,
          speaking_rate_wps: 2.6,
          hook_opening_line: 'شوف هذا التصميم الفريد <img src=x onerror=alert(2)>',
          full_text: 'شوف هذا التصميم الفريد اللي يجمع الفخامة والإضاءة الطبيعية.',
        },
        archetype: { archetype: 'realestate-speedramp', label_ar: 'تور عقاري سبيد-رامب (إيقاع سريع متزامن)', confidence: 0.91 },
        saved_pack: createdPack,
        clone_blueprint: {
          archetype: 'realestate-speedramp',
          style_pack: createdPack ? createdPack.id : 'realestate-speedramp',
          caption_theme: 'one_loud_word',
          camera_mode: 'pushIn',
          transition_mix: { primary: 'whipLeft', secondary: 'lightLeak' },
          target_asl_sec: 1.64,
          sfx_cadence: 'high_kinetic',
          depth_hook_enabled: true,
          filming_tips_ar: ['اترك أعلى 35% من الكادر فاضي لعنوان العمق.'],
        },
        summary_ar: 'تحليل مرجعي كامل\nإيقاع سريع متزامن مع الموسيقى <script>alert(3)</script>',
        elapsed_ms: 1480,
      };
      if (!mockRefHistory.some(x => x.ref_id === report.ref_id)) {
        mockRefHistory.unshift({
          ref_id: report.ref_id,
          title: report.title,
          platform: report.source_type,
          archetype: report.archetype.archetype,
          archetype_label_ar: report.archetype.label_ar,
          style_pack_id: report.saved_pack?.id || 'realestate-speedramp',
          cuts_count: report.pacing.cuts_count,
          asl_sec: report.pacing.asl_sec,
          bpm: report.audio.bpm,
          hook_strip_url: report.hook_strip_url,
          contact_sheet_url: report.contact_sheet_url,
          summary_ar: report.summary_ar,
        });
      }
      return { ok: true, json: async () => report };
    }
    if (url === '/api/reference-gateway/apply') {
      const body = JSON.parse(opts?.body || '{}');
      projectPayload.project.style_pack = body.style_pack || 'custom-ref-villa-88';
      projectPayload.project.edit_fingerprint = 'fp_after_apply_2';
      projectPayload.project.work_list[0].style_pack = projectPayload.project.style_pack;
      return {
        ok: true,
        json: async () => ({
          ok: true,
          work_id: 'w1',
          work: { id: 'w1', style_pack: projectPayload.project.style_pack, timeline: projectPayload.project.timeline, layers: [] },
          warnings: [],
          compiled_ms: 42.5,
          edit_fingerprint: 'fp_after_apply_2',
          base_fingerprint: 'fp_after_apply_2',
          style_pack: projectPayload.project.style_pack,
          review_url: '/review/aabbccddeeff/w1',
        }),
      };
    }
    if (url.startsWith('/api/style-packs')) {
      const builtins = [
        { id: 'studio-wall-depth', name_ar: 'عمق الجدار', name_en: 'Studio Wall Depth', summary_ar: 'عمق الجدار', caption_theme: 'one_loud_word', depth_behind_subject: true, custom: false, origin: 'builtin' },
        { id: 'editorial-spotlight', name_ar: 'تغطية تحريرية', name_en: 'Editorial Spotlight', summary_ar: 'تغطية تحريرية', caption_theme: 'chest_whisper', depth_behind_subject: true, custom: false, origin: 'builtin' },
        { id: 'podcast-rhythm', name_ar: 'إيقاع البودكاست', name_en: 'Podcast Rhythm', summary_ar: 'إيقاع البودكاست', caption_theme: 'two_tone_stack', depth_behind_subject: true, custom: false, origin: 'builtin' },
        { id: 'glass-clarity', name_ar: 'بطاقات زجاجية', name_en: 'Glass Clarity', summary_ar: 'بطاقات زجاجية', caption_theme: 'frosted_pill', depth_behind_subject: false, custom: false, origin: 'builtin', palette: { brand_primary: '#111111', primary_accent: '#d4a359' } },
        { id: 'lounge-prestige', name_ar: 'فخامة داكنة', name_en: 'Lounge Prestige', summary_ar: 'فخامة داكنة', caption_theme: 'soft_glow', depth_behind_subject: true, custom: false, origin: 'builtin' },
        { id: 'tactile-story', name_ar: 'قصة ورقية', name_en: 'Tactile Story', summary_ar: 'قصة ورقية', caption_theme: 'one_loud_word', depth_behind_subject: false, custom: false, origin: 'builtin' },
        { id: 'hairline-editorial', name_ar: 'خط شعرة تحريري', name_en: 'Hairline Editorial', summary_ar: 'إطار هندسي 1px', caption_theme: 'chest_whisper', depth_behind_subject: false, custom: false, origin: 'builtin' },
        { id: 'documentary-depth', name_ar: 'وثائقي عميق', name_en: 'Documentary Depth', summary_ar: 'عمق وثائقي', caption_theme: 'one_loud_word', depth_behind_subject: true, custom: false, origin: 'builtin' },
        { id: 'device-showcase', name_ar: 'عرض تطبيقات', name_en: 'Device Showcase', summary_ar: 'عرض تطبيقات 3D', caption_theme: 'frosted_pill', depth_behind_subject: false, custom: false, origin: 'builtin' },
        { id: 'realestate-speedramp', name_ar: 'تور عقاري سبيد-رامب', name_en: 'Real Estate Speed-Ramp Tour', summary_ar: 'تور عقاري سبيد-رامب', caption_theme: 'one_loud_word', depth_behind_subject: true, custom: false, origin: 'builtin', default_palette: { brand_primary: '#0E141B', primary_accent: '#E8C47C' } },
        { id: 'walktalk-gold-depth', name_ar: 'مشي وحوار عمق ذهبي', name_en: 'Walk-and-Talk Gold Depth', summary_ar: 'مشي وحوار عمق ذهبي', caption_theme: 'chest_whisper', depth_behind_subject: true, custom: false, origin: 'builtin', default_palette: { brand_primary: '#1C1915', primary_accent: '#F5E6B8' } },
        { id: 'luxury-serif-authority', name_ar: 'سلطة تحريرية فاخرة', name_en: 'Luxury Serif Authority', summary_ar: 'سلطة تحريرية فاخرة', caption_theme: 'chest_whisper', depth_behind_subject: true, custom: false, origin: 'builtin', default_palette: { brand_primary: '#141414', primary_accent: '#D4B475' } },
      ];
      return { ok: true, json: async () => ({ style_packs: [...builtins, ...mockCustomPacks] }) };
    }
    if (url === '/api/extract-style') {
      const body = JSON.parse(opts?.body || '{}');
      const created = {
        id: 'custom-extracted-demo',
        name_ar: body.name || 'ستايل مستخرج',
        name_en: 'Extracted Demo',
        summary_ar: 'ستايل مستخرج من فيديو مرجعي',
        caption_theme: 'one_loud_word',
        depth_behind_subject: true,
        custom: true,
        origin: 'extracted_reference',
        extracted_palette: { brand_primary: '#181A22', primary_accent: '#E2A857', p5_hex: '#0D0E12', p95_hex: '#ECEAE4' },
        extracted_metrics: {
          cuts_count: 6, cuts_per_10s: 3.0, median_shot_sec: 2.1, pacing_profile: 'editorial',
          p5_hex: '#0D0E12', dominant_surface_hex: '#181A22', accent_hex: '#E2A857', p95_hex: '#ECEAE4',
          mood: 'dark_luxury', color_temp: 'warm', motion_profile: 'punch_in', motion_energy: 0.048,
        },
      };
      if (!mockCustomPacks.some(p => p.id === created.id)) mockCustomPacks.push(created);
      return { ok: true, json: async () => ({ ok: true, pack: created, metrics: created.extracted_metrics, contact_sheet_url: '/style-extract/custom-extracted-demo/contact_sheet.png' }) };
    }
    if (url === '/api/export-qa') {
      return {
        ok: true,
        json: async () => ({
          ok: true,
          qa: {
            status: 'warn',
            passed: true,
            summary_ar: 'التصدير قابل للتسليم لكن بيه 1 ملاحظة تقنية يُفضّل تراجعها قبل النشر.',
            elapsed_ms: 840,
            checks: [
              { name: 'stream_metadata', status: 'pass', message_ar: 'فحص الحاوية وبيانات BT.709 سليم.', warnings: [], failures: [], details: { video: { width: 1080, height: 1920, fps: 30, codec_name: 'h264', pix_fmt: 'yuv420p', bt709_ok: true }, faststart: { ok: true } } },
              { name: 'black_frames', status: 'pass', message_ar: 'لا توجد فريمات سوداء.', warnings: [], failures: [], details: { segments: [] } },
              { name: 'frozen_frames', status: 'pass', message_ar: 'لا توجد لقطات متجمّدة غير مقصودة.', warnings: [], failures: [], details: { segments: [] } },
              { name: 'audio_loudness', status: 'warn', message_ar: 'مستوى الصوت منخفض قليلاً.', warnings: ['مستوى الصوت -24.5 LUFS أقل من المستهدف'], failures: [], details: { integrated_lufs: -24.5, true_peak_dbtp: -1.2 } },
              { name: 'color_fidelity', status: 'pass', message_ar: 'مطابقة الألوان ممتازة مع الأصل.', warnings: [], failures: [], details: { max_mean_abs_delta: 1.4, delta_mean_rgb: { r: 0.4, g: -0.6, b: 1.4 } } },
            ],
          },
        }),
      };
    }
    if (url === '/api/preflight-sheet') return { ok: true, json: async () => ({ ok: true, path: '/tmp/preflight.png', url: '/preflight/aabbccddeeff/w1/preflight.png', timestamps: [0.2, 1.5, 3.1], elapsed_ms: 1420 }) };
    return { ok: true, json: async () => ({ ok: true }) };
  },
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;

vm.createContext(sandbox);
vm.runInContext(fs.readFileSync('./app.js', 'utf8'), sandbox, { filename: 'app.js' });
vm.runInContext(fs.readFileSync('./studio_ui.js', 'utf8'), sandbox, { filename: 'studio_ui.js' });

(async () => {
  // Let bootStudio() finish
  await new Promise(r => setImmediate(r));
  await new Promise(r => setImmediate(r));

  // 1. Dynamic fonts injected into <style id="dynamic-fonts">
  assert.match(dynamicFonts.textContent, /font-family:'Cairo'/);
  assert.match(dynamicFonts.textContent, /\/api\/font-file\?name=Cairo&weight=700/);
  assert.match(dynamicFonts.textContent, /font-weight:100 900/);

  // 2. Active work Style Pack badge rendered
  const badge = getEl('activeStylePackBadge');
  assert.equal(badge.hidden, false);
  assert.match(badge.textContent, /بطاقات زجاجية/);

  // 3. Wrap BiDi RTL preserves Arabic, escapes HTML entities cleanly, & wraps numbers/Latin + digit-unit tokens in <bdi dir="ltr">
  const bidi = sandbox.wrapBidiRtlHtml('خصم 80% على Meta Ads بـ $120 فقط');
  assert.match(bidi, /<bdi dir="ltr" class="bdi-ltr">80%<\/bdi>/);
  assert.match(bidi, /<bdi dir="ltr" class="bdi-ltr">Meta Ads<\/bdi>/);
  assert.match(bidi, /<bdi dir="ltr" class="bdi-ltr">\$120<\/bdi>/);
  assert.ok(bidi.includes('خصم '));
  const unitsBidi = sandbox.wrapBidiRtlHtml('معاينة خلال 2s بدقة 4K و 60fps و 1080p وحتى <2s و 1080x1920.');
  assert.match(unitsBidi, /<bdi dir="ltr" class="bdi-ltr">2s<\/bdi>/);
  assert.match(unitsBidi, /<bdi dir="ltr" class="bdi-ltr">4K<\/bdi>/);
  assert.match(unitsBidi, /<bdi dir="ltr" class="bdi-ltr">60fps<\/bdi>/);
  assert.match(unitsBidi, /<bdi dir="ltr" class="bdi-ltr">1080p<\/bdi>/);
  assert.match(unitsBidi, /<bdi dir="ltr" class="bdi-ltr">&lt;2s<\/bdi>/);
  assert.match(unitsBidi, /<bdi dir="ltr" class="bdi-ltr">1080x1920<\/bdi>\./);
  const escapedBidi = sandbox.wrapBidiRtlHtml("سعر 'جديد' & <b>100%</b>");
  assert.ok(escapedBidi.includes('&#39;جديد&#39;'), 'Entities must not be mangled by BiDi regex');
  assert.ok(escapedBidi.includes('&amp;'), 'Ampersand entity must remain intact');
  assert.ok(!escapedBidi.includes('<b>'), 'Raw HTML tags must stay escaped');

  // 4. Camera transforms on clip c1 (punchIn) and c2 (handheld)
  sandbox.applyClipCamera(video, projectPayload.project.timeline[0], 0.5, 0);
  assert.match(video.style.transform, /scale\(1\.1500\)/);
  assert.equal(video.style.transformOrigin, '50.0% 36.0%');
  sandbox.applyClipCamera(video, projectPayload.project.timeline[1], 1.2, 1);
  assert.match(video.style.transform, /scale\(1\.0400\) translate\(/);

  // 5. Proxy preferred on seek + automatic seamless fallback to /media/ on error
  sandbox.seek(0.2);
  assert.equal(video.getAttribute('src'), '/api/proxy/aabbccddeeff/a1');
  assert.equal(videoStandby.getAttribute('src'), '/api/proxy/aabbccddeeff/a2');
  video.onerror(); // simulate proxy unavailable -> falls back to /media/ without breaking
  assert.equal(video.getAttribute('src'), '/media/aabbccddeeff/a1');
  assert.equal(sandbox.mediaUrlForAsset('aabbccddeeff', 'a1'), '/media/aabbccddeeff/a1');

  // 5b. Dual-video zero-flash swap on cut from c1 -> c2 (using preloaded videoStandby!)
  videoStandby.readyState = 4;
  sandbox.seek(3.1); // lands inside c2
  assert.equal(videoStandby.id, 'video', 'Preloaded standby video should swap to active #video');
  assert.equal(video.id, 'videoStandby', 'Previous active video should swap to #videoStandby');
  assert.equal(videoStandby.classList.contains('video-active'), true);
  assert.equal(video.classList.contains('video-standby'), true);

  // 6. Zero-waste renderLayerPreview: skips hidden layers AND passes (fw, fh) for 16:9 scaling!
  let styleCalls = [];
  const origStyle = StudioLayers.style;
  StudioLayers.style = (l, t, w, h) => {
    styleCalls.push({ id: l.id, w, h });
    return origStyle(l, t, w, h);
  };
  const testLayers = [
    { id: 'hidden1', type: 'text', text: 'مخفي', start: 5.0, end: 6.0, x: 50, y: 50, width: 60, fontSize: 64, color: '#ffffff', enabled: true },
    { id: 'vis_text', type: 'text', text: 'مرحبا AI 90%', start: 0.0, end: 2.0, x: 50, y: 40, width: 60, fontSize: 108, font: 'Cairo', color: '#ffffff', enabled: true },
    { id: 'c_stat', type: 'glassStat', value: '94%', label: 'نسبة الإنجاز', delta: '+12%', start: 0.0, end: 2.0, x: 30, y: 30, width: 45, enabled: true },
    { id: 'c_call', type: 'calloutFrame', kicker: 'مهم', title: 'إطار تحريري', bullets: ['أولاً', 'ثانياً'], frameStyle: 'corner_ticks', start: 0.0, end: 2.0, x: 50, y: 50, width: 65, enabled: true },
    { id: 'c_chk', type: 'rtlChecklist', title: 'خطوات', items: [{ text: 'خطوة 1', checked: true, revealAt: 0.1 }], start: 0.0, end: 2.0, x: 50, y: 50, width: 65, enabled: true },
    { id: 'c_lt', type: 'lowerThird', speakerName: 'صادق عمار', role: 'مؤسس', badge: 'verified', align: 'right', start: 0.0, end: 2.0, x: 50, y: 78, width: 65, enabled: true },
    { id: 'c_tag', type: 'stackTag', items: ['AI', 'مونتاج'], start: 0.0, end: 2.0, x: 50, y: 20, width: 65, enabled: true },
    { id: 'c_bar', type: 'progressBar', label: 'التقدم', fromValue: 0, toValue: 80, unit: '%', start: 0.0, end: 2.0, x: 50, y: 75, width: 65, enabled: true },
    { id: 'c_dep', type: 'depthTitle', text: 'عمق', kicker: '2026', accentDot: true, zPlane: 'behind_subject', start: 0.0, end: 2.0, x: 50, y: 35, width: 80, enabled: true },
    { id: 'c_arch', type: 'glassArch', headline: 'فخامة', kicker: 'حصري', badge: 'VIP', zPlane: 'behind_subject', start: 0.0, end: 2.0, x: 50, y: 45, width: 70, enabled: true },
    { id: 'c_pq', type: 'paperQuote', text: 'الجودة تفرق دائماً', attribution: 'صادق', start: 0.0, end: 2.0, x: 50, y: 50, width: 70, enabled: true },
    {
      id: 'c_hl', type: 'hairlineFrame', kicker: 'تحريري', headline: 'بساطة مقصودة <img src=x onerror=alert(1)>',
      subtitle: '1px خط شعرة تحريري', cornerTicks: true, lineWidth: 1.0,
      background: { color: 'rgba(20,19,18,0.46)', borderColor: 'rgba(245,243,238,0.34)', borderRadius: 6, borderWidth: 1.0 },
      start: 0.0, end: 2.0, x: 50, y: 32, width: 70, enabled: true,
    },
    {
      id: 'c_dm_phone', type: 'deviceMockup', device: 'phone', kicker: 'تحليل مباشر',
      title: 'تطبيق المتجر <script>evil()</script>', value: '+42%', delta: '+12%', label: 'نمو الطلبات',
      items: [{ label: 'التحويل', value: '8.4%' }], rotateY: -14, rotateX: 6, perspective: 1100, sheen: true,
      start: 0.0, end: 2.0, x: 50, y: 46, width: 46, enabled: true,
    },
    {
      id: 'c_dm_laptop', type: 'deviceMockup', device: 'laptop', title: 'لوحة التحكم',
      imagePath: 'javascript:alert(1)', value: '99.4%', rotateY: -10, rotateX: 6, sheen: true,
      start: 0.0, end: 2.0, x: 50, y: 48, width: 70, enabled: true,
    },
    {
      id: 'c_dm_img', type: 'deviceMockup', device: 'phone', asset: 'ov1', title: 'لقطة التطبيق',
      rotateY: -12, rotateX: 5, sheen: true,
      start: 0.0, end: 2.0, x: 50, y: 48, width: 44, enabled: true,
    },
  ];
  const testCaptionTrack = {
    enabled: true,
    theme: 'one_loud_word',
    font: 'Alexandria',
    emphasisFont: 'Noto Kufi Arabic',
    fontWeight: 400,
    emphasisWeight: 900,
    fontSize: 56,
    x: 46,
    y: 88, // intentionally out of chest safe zone -> must clamp to 70%!
    maxWidthPct: 76,
    color: '#F5F3EE',
    emphasisColor: '#FFD166',
    dir: 'rtl',
    lineHeight: 1.42,
    phrases: [{
      id: 'p1', start: 0.0, end: 1.5, text: 'أسرع 3x بالذكاء الاصطناعي',
      words: [
        { text: 'أسرع', start: 0.0, end: 0.4, emphasis: false },
        { text: '3x', start: 0.4, end: 0.9, emphasis: true },
        { text: 'بالذكاء', start: 0.9, end: 1.5, emphasis: false },
      ],
    }],
  };
  sandbox._testLayers = testLayers;
  sandbox._testCaptionTrack = testCaptionTrack;
  vm.runInContext('P.layers = _testLayers; P.caption_track = _testCaptionTrack; globalTime = 0.5; activeVideo.dataset.clip = "c1";', sandbox);
  sandbox.renderLayerPreview();

  // Inactive layer 'hidden1' must NEVER invoke StudioLayers.style()!
  assert.ok(!styleCalls.some(c => c.id === 'hidden1'), 'Hidden/inactive layer should be skipped cleanly');
  // 16:9 landscape passed BOTH (640, 360) so fontSize = 108 * (360/1080) = 36px (NOT 64px!)
  const visCall = styleCalls.find(c => c.id === 'vis_text');
  assert.deepEqual(visCall, { id: 'vis_text', w: 640, h: 360 });
  const visNode = layerPreview.querySelector('[data-layer-node="vis_text"]');
  assert.equal(visNode.style.fontSize, '36px');
  assert.equal(visNode.style.isolation, 'isolate');

  // All 11 structured cards (including hairlineFrame & deviceMockup) rendered cleanly
  for (const cid of ['c_stat', 'c_call', 'c_chk', 'c_lt', 'c_tag', 'c_bar', 'c_dep', 'c_arch', 'c_pq', 'c_hl', 'c_dm_phone', 'c_dm_laptop', 'c_dm_img']) {
    const nd = layerPreview.querySelector(`[data-layer-node="${cid}"]`);
    assert.ok(nd && nd.innerHTML.length > 20, `Card ${cid} did not render`);
  }
  assert.match(layerPreview.querySelector('[data-layer-node="c_stat"]').innerHTML, /v2-glass/);
  assert.match(layerPreview.querySelector('[data-layer-node="c_stat"]').innerHTML, /<bdi dir="ltr" class="bdi-ltr/);

  // hairlineFrame checks: 1px frame + 4 corner registration ticks + object background safety + zero XSS
  const hlNode = layerPreview.querySelector('[data-layer-node="c_hl"]');
  assert.ok(hlNode.querySelector('.v2-hairline-frame'), 'hairlineFrame root class missing');
  assert.equal(hlNode.querySelectorAll('.v2-hairline-tick').length, 4, 'hairlineFrame must render 4 corner registration ticks');
  assert.equal(hlNode.querySelectorAll('img').length, 0, 'XSS <img> tag inside hairlineFrame headline must NEVER parse as DOM <img>');
  assert.ok(!hlNode.innerHTML.includes('[object Object]'), 'hairlineFrame must handle object background cleanly');
  const hlBdis = hlNode.querySelectorAll('bdi');
  assert.ok(hlBdis.some(b => b.dir === 'ltr' && b.classList.contains('bdi-ltr') && b.textContent === '1px'), 'hairlineFrame must isolate 1px in <bdi dir="ltr" class="bdi-ltr">');

  // deviceMockup checks: phone 3D tilt + sheen + zero XSS + laptop base + javascript: URL rejection + safe overlay asset img
  const phoneNode = layerPreview.querySelector('[data-layer-node="c_dm_phone"]');
  assert.ok(phoneNode.querySelector('.v2-device-phone'), 'deviceMockup phone class missing');
  assert.ok(phoneNode.querySelector('.v2-phone-notch'), 'deviceMockup phone notch missing');
  assert.ok(phoneNode.querySelector('.v2-device-sheen'), 'deviceMockup specular sheen missing');
  assert.match(phoneNode.querySelector('.v2-device-stage').style.transform, /perspective\(1100px\)\s+rotateY\(-14deg\)\s+rotateX\(6deg\)/);
  assert.equal(phoneNode.querySelectorAll('script').length, 0, 'XSS <script> inside deviceMockup title must NEVER parse as DOM <script>');
  assert.match(phoneNode.innerHTML, /<bdi[^>]*class="bdi-ltr v2-device-val"[^>]*>\+42%<\/bdi>/);

  const laptopNode = layerPreview.querySelector('[data-layer-node="c_dm_laptop"]');
  assert.ok(laptopNode.querySelector('.v2-device-laptop'), 'deviceMockup laptop class missing');
  assert.ok(laptopNode.querySelector('.v2-laptop-base'), 'deviceMockup laptop base missing');
  assert.equal(laptopNode.querySelectorAll('img').length, 0, 'javascript: imagePath MUST be rejected and never rendered as <img>');

  const imgDevNode = layerPreview.querySelector('[data-layer-node="c_dm_img"]');
  const devImg = imgDevNode.querySelector('img');
  assert.ok(devImg, 'Overlay asset deviceMockup should render safe <img>');
  assert.equal(devImg.src, '/overlay-media/aabbccddeeff/ov1');

  // caption_track clamped cleanly to chest safe zone y = 70%, dir="rtl", <bdi dir="ltr">
  assert.equal(captionTrackPreview.hidden, false);
  assert.equal(captionTrackPreview.style.top, '70%');
  assert.equal(captionTrackPreview.dir, 'rtl');
  assert.match(captionTrackPreview.innerHTML, /cap-word-active/);
  assert.match(captionTrackPreview.innerHTML, /cap-word-emphasis/);
  assert.match(captionTrackPreview.innerHTML, /<bdi dir="ltr" class="bdi-ltr">3x<\/bdi>/);

  // 7. Lightweight polling: /api/status/<pid> unchanged -> ZERO /api/project/ fetch!
  const pollEntry = intervals.find(it => it.ms === 2500);
  assert.ok(pollEntry, '2.5s poll loop not registered');
  const beforeProjectCalls = fetchLog.filter(f => f.url.startsWith('/api/project/')).length;
  await pollEntry.fn();
  const afterUnchangedCalls = fetchLog.filter(f => f.url.startsWith('/api/project/')).length;
  assert.equal(afterUnchangedCalls, beforeProjectCalls, 'Unchanged /api/status should NOT refetch /api/project');

  // When revision changes in /api/status -> fetches /api/project once!
  statusPayload = { ...statusPayload, revision: 4, updated_at: 2000 };
  await pollEntry.fn();
  const afterChangedCalls = fetchLog.filter(f => f.url.startsWith('/api/project/')).length;
  assert.equal(afterChangedCalls, beforeProjectCalls + 1, 'Changed /api/status MUST refetch /api/project');

  // 8. Creation Wizard NEVER auto-submits on openCreation() or style pack selection!
  const createCallsBefore = fetchLog.filter(f => f.url === '/api/create-video').length;
  sandbox.openCreation('render');
  sandbox.selectCreationStylePack('editorial-spotlight');
  await new Promise(r => setImmediate(r));
  const createCallsAfter = fetchLog.filter(f => f.url === '/api/create-video').length;
  assert.equal(createCallsAfter, createCallsBefore, 'openCreation/stylePack pick MUST NEVER auto-submit /api/create-video');
  assert.equal(sandbox.creationOptions().style_pack, 'editorial-spotlight');

  // 9. Preflight Sheet modal calls POST /api/preflight-sheet and displays PNG + timestamps
  await sandbox.runPreflightSheet();
  assert.equal(getEl('preflightDialog').open, true);
  assert.match(getEl('preflightImage').src, /\/preflight\/aabbccddeeff\/w1\/preflight\.png\?t=\d+/);
  assert.equal(getEl('preflightImageWrap').hidden, false);
  assert.equal(getEl('preflightTimestamps').hidden, false);

  // 10. Review Page launch button & live open notes badge
  const reviewBtn = getEl('openReviewPageBtn');
  const notesBadge = getEl('reviewNotesBadge');
  assert.equal(reviewBtn.disabled, false);
  assert.equal(notesBadge.hidden, false);
  assert.equal(notesBadge.textContent, '3');
  const reviewUrl = sandbox.openReviewPage();
  assert.equal(reviewUrl, '/review/aabbccddeeff/w1');
  assert.equal(openedUrls.at(-1).url, '/review/aabbccddeeff/w1');
  assert.equal(openedUrls.at(-1).target, '_blank');
  // Disables gracefully when no active project/work
  sandbox.refreshReviewPageButton(null);
  assert.equal(reviewBtn.disabled, true);
  assert.equal(notesBadge.hidden, true);
  sandbox.refreshReviewPageButton(projectPayload.project);
  assert.equal(reviewBtn.disabled, false);

  // 11. All 12 built-in + custom extracted Style Packs & Reference Style Extractor modal
  await sandbox.loadStylePacksForProject('aabbccddeeff');
  const packGrid = getEl('creationStylePacks');
  assert.equal(packGrid.children.length, 13, 'Should render 12 built-in + 1 custom extracted style pack');
  for (const reqId of ['hairline-editorial', 'documentary-depth', 'device-showcase', 'realestate-speedramp', 'walktalk-gold-depth', 'luxury-serif-authority', 'custom-fast-ad']) {
    assert.ok(packGrid.children.some(c => c.dataset.stylePack === reqId), `Missing rendered pack ${reqId}`);
  }
  const customCard = packGrid.children.find(c => c.dataset.stylePack === 'custom-fast-ad');
  assert.equal(customCard.dataset.origin, 'extracted_reference');
  assert.ok(customCard.querySelector('.sp-origin-badge'), 'Custom pack must show subtle extracted badge');
  assert.equal(customCard.querySelector('.sp-origin-badge').textContent, 'مستخرج');

  // Opening extractor modal populates assets and NEVER auto-submits extraction or creation
  const extractCallsBefore = fetchLog.filter(f => f.url === '/api/extract-style').length;
  const createCallsBeforeExtract = fetchLog.filter(f => f.url === '/api/create-video').length;
  sandbox.openExtractStyleDialog();
  assert.equal(getEl('extractStyleDialog').open, true);
  assert.equal(getEl('extractStyleAsset').children.length, 2);
  assert.equal(fetchLog.filter(f => f.url === '/api/extract-style').length, extractCallsBefore);

  // Submitting extractor POSTs /api/extract-style, shows metrics + swatches + contact sheet, refreshes picker
  getEl('extractStyleName').value = 'ستايل اختبار مستخرج';
  getEl('extractStyleAsset').value = 'a1';
  getEl('extractStyleRespectBrand').checked = true;
  sandbox.syncExtractSourceMode('asset');
  const extractRes = await sandbox.runExtractStyle({ preventDefault() {} });
  assert.ok(extractRes && extractRes.ok);
  const lastExtractCall = fetchLog.filter(f => f.url === '/api/extract-style').at(-1);
  assert.deepEqual(JSON.parse(lastExtractCall.body), {
    name: 'ستايل اختبار مستخرج',
    respect_brand_memory: true,
    project_id: 'aabbccddeeff',
    asset_id: 'a1',
  });
  assert.equal(getEl('extractStyleResult').hidden, false);
  assert.ok(getEl('extractStyleMetrics').children.length >= 3, 'Extracted metrics should render');
  assert.ok(getEl('extractStyleSwatches').children.length >= 3, 'Extracted palette swatches should render');
  assert.match(getEl('extractStyleContactSheet').src, /\/style-extract\/custom-extracted-demo\/contact_sheet\.png\?t=\d+/);
  assert.ok(packGrid.children.some(c => c.dataset.stylePack === 'custom-extracted-demo'), 'Style pack picker must refresh with newly extracted pack');
  assert.equal(fetchLog.filter(f => f.url === '/api/create-video').length, createCallsBeforeExtract, 'Extracting style must NEVER trigger video creation');

  // Also verify local path & public URL source modes send exact expected payloads
  sandbox.syncExtractSourceMode('path');
  assert.equal(getEl('extractStylePathWrap').hidden, false);
  assert.equal(getEl('extractStyleAssetWrap').hidden, true);
  getEl('extractStylePath').value = '/tmp/ref-clip.mp4';
  await sandbox.runExtractStyle({ preventDefault() {} });
  assert.equal(JSON.parse(fetchLog.filter(f => f.url === '/api/extract-style').at(-1).body).video_path, '/tmp/ref-clip.mp4');

  sandbox.syncExtractSourceMode('url');
  assert.equal(getEl('extractStyleUrlWrap').hidden, false);
  getEl('extractStyleUrl').value = 'https://example.com/public-ref.mp4';
  await sandbox.runExtractStyle({ preventDefault() {} });
  assert.equal(JSON.parse(fetchLog.filter(f => f.url === '/api/extract-style').at(-1).body).url, 'https://example.com/public-ref.mp4');

  // 12. Automated Export QA modal calls POST /api/export-qa & renders all 5 checks + Arabic pass/warn/fail badges
  const qaCallsNoExport = fetchLog.filter(f => f.url === '/api/export-qa').length;
  const qaSkipped = await sandbox.runExportQa();
  assert.equal(qaSkipped, null, 'Export QA should gracefully skip when work has no export yet');
  assert.equal(fetchLog.filter(f => f.url === '/api/export-qa').length, qaCallsNoExport);

  vm.runInContext('P.exports = [{ version: "v_20261205", work_id: "w1", duration: 6.5, width: 1080, height: 1920 }];', sandbox);
  const qaRes = await sandbox.runExportQa();
  assert.ok(qaRes && qaRes.status === 'warn');
  assert.equal(getEl('exportQaDialog').open, true);
  assert.equal(getEl('exportQaVerdict').hidden, false);
  assert.equal(getEl('exportQaVerdict').dataset.qaStatus, 'warn');
  const qaCheckCards = getEl('exportQaChecks').children;
  assert.equal(qaCheckCards.length, 5, 'Export QA modal must render all 5 QA checks');
  for (const name of ['stream_metadata', 'black_frames', 'frozen_frames', 'audio_loudness', 'color_fidelity']) {
    const card = qaCheckCards.find(c => c.dataset.qaCheck === name);
    assert.ok(card, `QA check card ${name} missing`);
    assert.ok(card.querySelector('.qa-badge'), `QA status badge missing for ${name}`);
  }
  assert.equal(qaCheckCards.find(c => c.dataset.qaCheck === 'audio_loudness').dataset.qaStatus, 'warn');
  assert.equal(qaCheckCards.find(c => c.dataset.qaCheck === 'stream_metadata').dataset.qaStatus, 'pass');
  // Verify fail verdict badge rendering too
  sandbox.renderExportQaReport({
    status: 'fail', passed: false, summary_ar: 'فشل فحص الجودة', elapsed_ms: 510,
    checks: [{ name: 'black_frames', status: 'fail', message_ar: 'فريمات سوداء 2.4s', warnings: [], failures: ['فريمات سوداء طويلة'], details: { segments: [{ start: 0, end: 2.4 }] } }],
  }, 'v_fail');
  assert.equal(getEl('exportQaVerdict').dataset.qaStatus, 'fail');
  const failBlackCard = getEl('exportQaChecks').children.find(c => c.dataset.qaCheck === 'black_frames');
  assert.equal(failBlackCard.dataset.qaStatus, 'fail');
  assert.equal(failBlackCard.querySelector('.qa-badge').textContent, 'فشل ✕');

  // 13. Fast Reference Link Reverse-Engineering Gateway: open guard, URL/path/asset analyze, pure-DOM XSS & URL sanitization, history reload, copy AI report, and explicit Apply with all 4 conflict tokens!
  const refAnalyzeBefore = fetchLog.filter(f => f.url === '/api/reference-gateway/analyze').length;
  const refApplyBefore = fetchLog.filter(f => f.url === '/api/reference-gateway/apply').length;
  const createBeforeRef = fetchLog.filter(f => f.url === '/api/create-video').length;

  // Opening #refGatewayDialog MUST ONLY load history — NEVER auto-analyze or auto-apply!
  sandbox.openRefGatewayDialog();
  await new Promise(r => setImmediate(r));
  assert.equal(getEl('refGatewayDialog').open, true);
  assert.equal(getEl('refGatewayAsset').children.length, 2);
  assert.equal(fetchLog.filter(f => f.url === '/api/reference-gateway/analyze').length, refAnalyzeBefore, 'openRefGatewayDialog MUST NEVER auto-analyze');
  assert.equal(fetchLog.filter(f => f.url === '/api/reference-gateway/apply').length, refApplyBefore, 'openRefGatewayDialog MUST NEVER auto-apply');
  assert.equal(fetchLog.filter(f => f.url === '/api/create-video').length, createBeforeRef);
  assert.equal(getEl('refGatewayHistory').children.length, 1, 'History list must render previous analyzed link');

  // Clicking a history item reloads it cleanly WITHOUT calling analyze or apply!
  getEl('refGatewayHistory').children[0].onclick();
  await new Promise(r => setImmediate(r));
  assert.equal(getEl('refGatewayResult').hidden, false);
  assert.equal(getEl('refGatewayResultTitle').textContent, 'جولة فيلا سابقة');
  assert.match(getEl('refGatewayHookStrip').src, /\/ref-gateway\/prev-pin-001\/hook_strip\.png\?t=\d+/);
  assert.equal(fetchLog.filter(f => f.url === '/api/reference-gateway/analyze').length, refAnalyzeBefore);
  assert.equal(fetchLog.filter(f => f.url === '/api/reference-gateway/apply').length, refApplyBefore);

  // Strict URL sanitizer rejects javascript:, data:, external http(s):, and path traversal!
  assert.equal(sandbox.safeRefGatewayAssetUrl('javascript:alert(1)'), '');
  assert.equal(sandbox.safeRefGatewayAssetUrl('data:image/svg+xml,<svg onload=1>'), '');
  assert.equal(sandbox.safeRefGatewayAssetUrl('https://evil.example/hook_strip.png'), '');
  assert.equal(sandbox.safeRefGatewayAssetUrl('/ref-gateway/../../etc/passwd.png'), '');
  assert.equal(sandbox.safeRefGatewayAssetUrl('/ref-gateway/ref-pin-villa-88/hook_strip.png'), '/ref-gateway/ref-pin-villa-88/hook_strip.png');
  sandbox.renderRefGatewayResult({ ref_id: 'bad-url-test', title: 'Bad URL', hook_strip_url: 'javascript:alert(1)', contact_sheet_url: 'https://evil.test/x.png' });
  assert.equal(getEl('refGatewayHookStripWrap').hidden, true, 'Malicious hook_strip_url must stay hidden');
  assert.equal(getEl('refGatewayHookStrip').src, '', 'Malicious hook_strip_url must NOT be assigned to img.src');
  assert.equal(getEl('refGatewayContactSheetWrap').hidden, true, 'External contact_sheet_url must stay hidden');

  // Analyze public URL via #runRefAnalyzeBtn (POST /api/reference-gateway/analyze)
  sandbox.syncRefGatewaySourceMode('url');
  getEl('refGatewayUrl').value = 'https://pin.it/example123';
  getEl('refGatewayName').value = 'تور فيلا سريع';
  getEl('refGatewayRunOcr').checked = true;
  getEl('refGatewayRunAsr').checked = true;
  getEl('refGatewaySavePack').checked = true;
  getEl('refGatewayRespectBrand').checked = true;
  const refRes = await sandbox.runRefGatewayAnalyze({ preventDefault() {} });
  assert.ok(refRes && refRes.ok);
  const lastRefAnalyze = fetchLog.filter(f => f.url === '/api/reference-gateway/analyze').at(-1);
  assert.deepEqual(JSON.parse(lastRefAnalyze.body), {
    run_ocr: true,
    run_audio_dsp: true,
    run_asr: true,
    save_style_pack: true,
    respect_brand_memory: true,
    name: 'تور فيلا سريع',
    url: 'https://pin.it/example123',
  });
  // Still ZERO apply calls after analyze!
  assert.equal(fetchLog.filter(f => f.url === '/api/reference-gateway/apply').length, refApplyBefore, 'Analyze MUST NEVER auto-apply to project');

  // Dashboard populated cleanly via pure DOM with ZERO XSS DOM nodes!
  assert.match(getEl('refGatewayHookStrip').src, /\/ref-gateway\/ref-pin-villa-88\/hook_strip\.png\?t=\d+/);
  assert.match(getEl('refGatewayContactSheet').src, /\/ref-gateway\/ref-pin-villa-88\/contact_sheet\.png\?t=\d+/);
  assert.equal(getEl('refGatewayMetrics').children.length, 8, 'Forensic metrics bar must render all 8 KPI cards');
  assert.equal(getEl('refGatewaySwatches').children.length, 4, 'Color swatches must render P5, surface, accent, P95');
  assert.equal(getEl('refGatewaySavedPack').hidden, false);
  assert.match(getEl('refGatewaySavedPack').textContent, /custom-ref-villa-88/);
  assert.equal(getEl('refGatewayOcr').querySelectorAll('script').length, 0, 'XSS <script> in OCR text must NEVER become DOM <script>');
  assert.equal(getEl('refGatewaySpeech').querySelectorAll('img').length, 0, 'XSS <img> in spoken hook must NEVER become DOM <img>');
  assert.equal(getEl('refGatewaySummary').querySelectorAll('script').length, 0, 'XSS <script> in summary_ar must NEVER become DOM <script>');
  assert.ok(getEl('refGatewayOcr').textContent.includes('DUBAI VILLA'));
  assert.ok(getEl('refGatewaySpeech').textContent.includes('شوف هذا التصميم الفريد'));
  assert.ok(getEl('refGatewayAudioCues').textContent.includes('1.90s'));
  assert.ok(packGrid.children.some(c => c.dataset.stylePack === 'custom-ref-villa-88'), 'Saved gateway pack must appear in Style Pack picker');
  const gwPackCard = packGrid.children.find(c => c.dataset.stylePack === 'custom-ref-villa-88');
  assert.equal(gwPackCard.querySelector('.sp-origin-badge').textContent, 'من رابط');

  // Copy forensic report for AI writes structured text to clipboard
  const copiedText = await sandbox.copyRefGatewayReport();
  assert.ok(copiedText.includes('ref-pin-villa-88'));
  assert.ok(copiedText.includes('realestate-speedramp'));
  assert.ok(clipboardWrites.length >= 1 && clipboardWrites.at(-1).includes('Reference Link Forensic Report'));

  // Verify local file path and project asset source modes also send exact payloads & localize 'local' to Arabic
  sandbox.syncRefGatewaySourceMode('path');
  getEl('refGatewayPath').value = '/tmp/local-ref.mp4';
  await sandbox.runRefGatewayAnalyze({ preventDefault() {} });
  assert.equal(JSON.parse(fetchLog.filter(f => f.url === '/api/reference-gateway/analyze').at(-1).body).video_path, '/tmp/local-ref.mp4');
  assert.ok(getEl('refGatewayResultMeta').textContent.includes('ملف محلي'), 'source_type="local" must localize to Arabic ملف محلي');
  assert.ok(!/\blocal\b/i.test(getEl('refGatewayResultMeta').textContent), 'Result meta must not leak literal English "local"');

  sandbox.syncRefGatewaySourceMode('asset');
  getEl('refGatewayAsset').value = 'a2';
  await sandbox.runRefGatewayAnalyze({ preventDefault() {} });
  const assetAnalyzeBody = JSON.parse(fetchLog.filter(f => f.url === '/api/reference-gateway/analyze').at(-1).body);
  assert.equal(assetAnalyzeBody.project_id, 'aabbccddeeff');
  assert.equal(assetAnalyzeBody.asset_id, 'a2');

  // Explicit click on #applyRefStyleBtn fetches fresh conflict tokens & calls POST /api/reference-gateway/apply (omitting redundant style_pack when ref_id is present) + reloads timeline!
  vm.runInContext('chosen.clear(); chosen.add("a1"); chosen.add("a2");', sandbox);
  getEl('refGatewayApplyHeadline').value = 'عنوان مشروعي الحقيقي';
  getEl('refGatewayApplyKicker').value = '2026';
  const applyRes = await sandbox.applyRefGatewayStyle({ preventDefault() {} });
  assert.ok(applyRes && applyRes.ok);
  const lastApply = fetchLog.filter(f => f.url === '/api/reference-gateway/apply').at(-1);
  assert.deepEqual(JSON.parse(lastApply.body), {
    project_id: 'aabbccddeeff',
    ref_id: 'ref-pin-villa-88',
    asset_ids: ['a1', 'a2'],
    work_id: 'w1',
    memory_revision: 3,
    base_fingerprint: 'fp1',
    asset_fingerprints: { a1: 'fp_asset_a1', a2: 'fp_asset_a2' },
    aspect: '16:9',
    custom_headline: 'عنوان مشروعي الحقيقي',
    custom_kicker: '2026',
  });
  assert.equal(getEl('refGatewayDialog').open, false, 'Dialog should close after successful apply');
  assert.match(getEl('toast').textContent, /تم تطبيق الستايل/);
  assert.equal(getEl('activeStylePackBadge').dataset.stylePack, 'custom-ref-villa-88');

  console.log('ALL_NODE_PREVIEW_TESTS_OK');
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""
        res = subprocess.run(
            ['node', '-e', js],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, f'Node preview runtime test failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}')
        self.assertIn('ALL_NODE_PREVIEW_TESTS_OK', res.stdout)


if __name__ == '__main__':
    unittest.main()
