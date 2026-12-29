#!/usr/bin/env python3
"""Permanent Sadeq Ammar Taste, Craft Rules & Feedback Memory Ledger for Sadeq Studio.

Persists learned director verdicts, rejected patterns, approved styles, and
reusable engineering upgrades under `<SADEQ_DATA_DIR>/studio-memory/` (kept
strictly outside Git, alongside `style-packs/` and `sfx-library/`), while
shipping curated core craft baselines directly in code so even a fresh install
honors Sadeq's standards.

Usage:
  python3 studio_taste_memory.py show
  python3 studio_taste_memory.py add --kind rejected|approved --category motion|3d|sfx|typography|source_fidelity --quote "..." --rule "..." [--example "..."]
  python3 studio_taste_memory.py sync-md
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_RUNTIME_JSON = Path.home() / '.config' / 'sadeq-studio' / 'runtime.json'

CORE_TASTE_ENTRIES: list[dict[str, Any]] = [
    {
        'id': 'core-source-first-forensic',
        'date': '2026-12-26',
        'kind': 'rejected',
        'category': 'source_fidelity',
        'quote_ar': 'ما راضي على هذا الفيديو. تعيد لي إياه، وشوف الفيديو المصدري شلون مشتغلي. شوف الفيديو المصدري وبعدين اشتغل هذا.',
        'what_failed': 'Designed a remake solely from extracted palette/FPS JSON without watching the actual source video frames and audio.',
        'permanent_rule_ar': 'قبل أي ريبليكيت أو تطبيق ستايل مرجعي: اسحب الفيديو المصدري بـ keep_video=true وشاهده فعلياً فريم-بفريم مع الصوت، ثم طابق الإيقاع والتكوين وأثبت النتيجة عبر verify_reference_parity (>= 76% PASS).',
        'permanent_rule_en': 'Before replicating any reference style, cache source_ref.mp4 (keep_video=True), watch actual frames & audio, match shot choreography faithfully on original content, and prove parity with verify_reference_parity (>= 76% PASS).',
        'enforced_by': ['analyze_reference_link(keep_video=True)', 'verify_reference_parity'],
    },
    {
        'id': 'core-real-3d-hardware-no-fake-2d',
        'date': '2026-12-26',
        'kind': 'rejected',
        'category': '3d_hardware',
        'quote_ar': 'حتى التليفون حقيقي، هذا مو تليفون حقيقي على بالك، ما أدري شلون جايبه.',
        'what_failed': 'Drew a flat 2D Canvas rounded rectangle with a black border as a "phone" instead of real 3D metallic PBR hardware.',
        'permanent_rule_ar': 'ممنوع رسم تليفون أو جهاز كمربع 2D مسطح! استخدم studio_3d_kit.mjs (Three.js PBR آيفون 16 برو بإطار تيتانيوم حقيقي وأزرار جانبية وانعكاس زجاج وظل) + موك-أب بيئي حقيقي وصور استوديو واقعية.',
        'permanent_rule_en': 'NEVER draw a flat 2D rounded rectangle as a phone or device. Use studio_3d_kit.mjs (Three.js PBR Titanium iPhone 16 Pro with beveled rails, physical buttons, Dynamic Island, specular glass sheen, shadows) + real studio photography & environmental mockups.',
        'enforced_by': ['studio_3d_kit.mjs', 'render_shutter_3d.mjs'],
    },
    {
        'id': 'core-true-ae-easy-in-shutter',
        'date': '2026-12-26',
        'kind': 'rejected',
        'category': 'motion',
        'quote_ar': 'وحدك فاشل جداً بالـ easy in. الحركة مالتك مو ناعمة، كلش مبينة إنها فيك. ماكو easy in، وماكو keyframes حلوة.',
        'what_failed': 'Used instant-start 1-(1-t)^n power curves (zero Easy-In), fake cosine rubber bounce, and hard if/else teleports without motion blur.',
        'permanent_rule_ar': 'كل حركة وكاميرا وانتقال لازم تشتغل بـ ae_motion_kit.js (منحنيات Speed-Graph حقيقية aeSnappy / aeHeroWhip / aeSilk تبدأ من سرعة 0 وتستقر لـ 0، مع Anticipation و Follow-Through بدون فريمات ثابتة) + رندر render_shutter_3d.mjs بموشن بلور بصري 180 درجة.',
        'permanent_rule_en': 'Drive every move with ae_motion_kit.js Cubic-Bezier keyframes (v=0 start/stop, aeSnappy/aeHeroWhip/aeSilk, anticipation, child follow-through, zero dead frames > 3f) and render with 180-degree optical shutter blur via render_shutter_3d.mjs.',
        'enforced_by': ['ae_motion_kit.js', 'render_shutter_3d.mjs', 'export_qa.py(frozen_frames)'],
    },
    {
        'id': 'core-complete-motion-lifecycle-no-abrupt-vanish',
        'date': '2026-12-28',
        'kind': 'rejected',
        'category': 'motion',
        'quote_ar': 'يتعلم الـ easy in easy out، وأن الحركة ما تختفي فجأة، لازم يكون لها نهاية معينة بالحركة.',
        'what_failed': 'Elements (cards, text, 3D objects, badges) disappeared abruptly via 1-frame boolean cutoffs (`if (t < end)`), stationary fade-outs, or simultaneous single-frame group deletion without exit choreography.',
        'permanent_rule_ar': 'ممنوع اختفاء أي عنصر فجأة أو تجميده ثم حذفه (`if (t < tEnd)`)! كل عنصر متحرك (نص، بطاقة، تليفون 3D، شارة، خط) لازم يمر بدورة حياة كاملة من 3 مراحل عبر `AEMotion.elementLifecycle` / `staggerLifecycle`: (1) دخول Easy-In/Easy-Out يبدأ من سرعة 0 ويستقر بنعومة (`aeSnappy`)، (2) بقاء حي بحركة تنفس خفيفة (`frozen_frames == 0`)، (3) نهاية حركية مقصودة (`Intentional Exit` أسرع ~40% بمنحنى تسارع `aeWhipIn` أو سحب داخل قناع `mask_retract` أو تراجع عمق وبؤرة `recede_blur` أو تغطية فيزيائية كاملة تحت انتقال `occlude_hold` + `curtainWipeTransition`) مع تتابع فرعي (`staggerOut 35-60ms`) وتداخل انتقال `80-110ms`.',
        'permanent_rule_en': 'NEVER let any element vanish abruptly via `if (t < tEnd)` or fade out while dead-still. Every visual element MUST execute an authored 3-phase lifecycle via `AEMotion.elementLifecycle` / `staggerLifecycle`: (1) Easy-In/Easy-Out entrance from v=0 (`aeSnappy`), (2) living micro-drift hold (`frozen_frames == 0`), and (3) intentional exit choreography (~40% faster via `aeWhipIn` off-frame, `mask_retract` clip wipe, `recede_blur` depth recession, `contract_replace`, or `occlude_hold` under an incoming `curtainWipeTransition`) with 35-60ms child exit stagger and 80-110ms handoff overlap.',
        'enforced_by': ['ae_motion_kit.js(elementLifecycle, staggerLifecycle, handoffOverlap)', 'render_shutter_3d.mjs', 'export_qa.py'],
    },
    {
        'id': 'core-organic-diverse-sfx-no-whoosh-spam',
        'date': '2026-12-25',
        'kind': 'rejected',
        'category': 'sfx',
        'quote_ar': 'ماكو تنوع بالساوند إفيكت، نفس الصوت، يعني ما حلو... إذا رايتر مو تحط له وش، ودائماً نسق صوت المؤثر مو كلش قوي.',
        'what_failed': 'Repeated generic loud whooshes across unrelated edits and paired whoosh SFX with typewriter text.',
        'permanent_rule_ar': 'ممنوع تكرار نفس المؤثر الصوتي أو رفع صوت الـ SFX فوق الكلام/الموسيقى! طابق كل حركة كتابة مع صوتها الفيزيائي الحقيقي من مكتبة studio-v4-editorial + wyzowl (كتابة رايتر = طقطقة مفتاح، قلم = حبر/ورق) بدرجة هادئة (-14..-22 dB) وافحصها بـ audit_sfx_mix_plan و Earshot.',
        'permanent_rule_en': 'Never repeat consecutive SFX or overpower voice/music. Match each visual/text physics 1:1 from studio-v4-editorial + wyzowl (typewriter -> key taps, never whoosh), sit subtle (-14..-22 dB), master to -14 LUFS / <= -1.0 dBTP, and verify via audit_sfx_mix_plan + Earshot.',
        'enforced_by': ['sound_design_engine.py', 'TEXT_ANIMATION_SFX_RULES', 'audit_sfx_mix_plan', 'audit_audio_with_ears'],
    },
    {
        'id': 'core-arabic-text-animation-variety',
        'date': '2026-12-25',
        'kind': 'rejected',
        'category': 'typography',
        'quote_ar': 'طريقة الكتابة أيضاً، طريقة التيكستس، أنواع، التيكست أنيميشن تنوع به.',
        'what_failed': 'Used only one repetitive fade/slide text animation across an entire video.',
        'permanent_rule_ar': 'نوّع بين 7 أنماط أنيميشن عربية تحافظ على اتصال الحروف 100% (rtl_clip_typewriter، masked_baseline_rise، ink_pen_sweep_reveal، split_line_editorial_reveal، soft_aperture_blur_focus، emphasis_word_weight_pop، editorial_scale_settle) مع عزل الأرقام بـ <bdi dir="ltr"> ومسافة أمان لذيل الحروف (ي، آ).',
        'permanent_rule_en': 'Rotate across all 7 cursive-safe Arabic text animations (never split Arabic letters into spans), isolate numerals/Latin with <bdi dir="ltr">, and keep clean descender clearance for Kufam/Alexandria.',
        'enforced_by': ['craft-playbook.md', 'arabic-product-video'],
    },
    {
        'id': 'core-driver-3d-benchmark-approved',
        'date': '2026-12-26',
        'kind': 'approved',
        'category': 'benchmark',
        'quote_ar': 'كلش ممتاز، أنا راضي عليك. كل اللي تعلمته لازم تخطه عندك بالذاكرة، القواعد تستغلها وتتعلمها، وتعرف الستايلات وتستغلها.',
        'what_worked': '15.6s Three.js PBR Titanium iPhone 16 Pro remake of DRIVER style for Sadeq Studio: real 3D metallic phone with side buttons & floating 3D pop-off cards, sunlit Metro lightbox billboard with live-app homography, real studio photography, 3D floating 8-card brand universe, 180-degree shutter blur, 93 BPM beat + 24 unique real Foley SFX (Parity PASS 77.1%, Rhythm 81.1%, Lag -0.7ms, Tone Arc 94.9%, Export QA PASS 0 warnings).',
        'permanent_rule_ar': 'هذا المستوى هو المعيار المعتمد في Sadeq Studio لكل فيديو ستايل/موشن مستقبلي: مرجع مدروس فريم-بفريم + 3D حقيقي + صور وموك-أب بيئي + Easy-In/Out مع موشن بلور 180° + فولي حقيقي متنوع + إثبات رقمي وبصري قبل التسليم.',
        'permanent_rule_en': 'Gold benchmark standard for Sadeq Studio motion films: frame-studied reference + real 3D PBR hardware + studio photography/environmental mockups + AE Easy-In/Out with 180-degree shutter blur + diverse organic Foley + verified Parity & Export QA.',
        'enforced_by': ['studio_3d_kit.mjs', 'ae_motion_kit.js', 'render_shutter_3d.mjs', 'sound_design_engine.py', 'verify_reference_parity', 'export_qa.py'],
    },
]

CORE_ENGINE_REGISTRY: dict[str, str] = {
    'ae_motion_kit.js': 'v2.2.0 Solved After Effects Cubic-Bezier Graph-Editor keyframe & Complete 3-Phase Lifecycle engine (aeSnappy, aeSilk, aeEasy, aeWhipIn, aeGentleExit, aeCrashOut, elementLifecycle with 5 intentional exit modes [whip_off, mask_retract, recede_blur, contract_replace, occlude_hold], staggerLifecycle, handoffOverlap, phrasePresence, softWashCurtain, overscan edge-to-edge curtainWipeTransition & depthZoomTransition with ZERO abrupt disappearances, ZERO side bars, and ZERO 50/50 ghost faces).',
    'studio_textures.js': 'Permanent tactile surface engine (drawTexturedGround, drawEditorialDotSurface, drawGraphPaperSurface): organic cotton-linen/plaster relief, Forest-Sage micro-dot matrix, Butter-Cream dual-scale engineering graph grid, drifting studio window light gobo, hairline micro-grid, speaker backlight halo, and 35mm optical grain — bans flat solid RGB colored backgrounds.',
    'editorial_bento_kit.js': 'Standalone 10-macro single-camera Editorial Bento & Head-Breakout PIP kit (drawBreakoutBottomPip, drawShoulderCardFan, drawExtrudedEditorialWord, drawRadialTeamRing, drawDiagonalKineticWallpaper, drawWatermarkStepFlipBadge, drawSimulatedChatCard, drawBentoBrandKit2x2, drawAvatarCursorChecklist, drawThreeStageProcessEndCard) built on ae_motion_kit.js v2.2 with RTL Arabic + LTR English parity.',
    'style_interview.py': '4-Question Quick Style Interview compiler pinning creator references, hard bans, custom fonts/music/SFX assets, and framing cadence straight into per-project STYLE.md & LEARNINGS.md.',
    'pro_matting_engine.py': 'v3.0 SOTA VFX Video Matting engine: Closed-Loop Frame-0 Self-Correcting SAM 2.1 Video (facebook/sam2.1-hiera-large) object tracking + MatAnyone (CVPR 2025) Consistent Memory Video Matting + ViTMatte (hustvl/vitmatte-base-composition-1k) Narrow-Trimap Hero Refiner + 6-Level Pyramid Border-Only Foreground Color Propagation (strictly bans legacy RVM and manual OpenCV color/luma clothing filters).',
    'voice_purifier.py': '6-stage Broadcast Studio Voice Purifier: adaptive 2048-pt STFT Wiener denoiser (3x3 smoothed) + 85Hz HPF + 315Hz dynamic de-boxiness + Arabic condenser EQ + 6.4kHz de-esser + opto leveller + downward expander + two-pass -16 LUFS stem.',
    'music_intelligence.py': 'v0.27.0 Music Selection, 10-Archetype Cultural/Persona Scoring Matrix, 6-Axis Dialogue-Pocket STFT Evaluator (penalizes clashing mid-range plucks, busy arpeggios & mid-clip dropouts), multi-candidate ElevenLabs 3-act auditioner, and frequency-selective vocal-pocket broadcast mixer (-14 LUFS).',
    'motion_smoothness_trainer.py': '40-iteration quantitative Motion Smoothness Self-Trainer optimizing optical shutter continuity (<=1.5px subframe gap), C2 jerk smoothness, zero boolean pops, phrase overlap rhythm, and 3D spring settling.',
    'studio_3d_kit.mjs': 'Real Three.js PBR Brushed-Titanium iPhone 16 Pro, 3D floating card universe, authentic iOS 18 Retina UI canvas helpers, sweeping concentric brand arcs, plus Luxury Sanctuary 3D PBR props (buildLuxuryPedestalStool3D, buildPearlCamellia3D, buildGoldQuestionMark3D, buildFacetedDiamondStar3D) and true optical backdrop-blurred Liquid-Glass cards (drawLiquidGlassCard2D).',
    'infinite_spatial_kit.mjs': '0-Cut Infinite Spatial 3D Artboard engine (computePixelLockedCameraZ, buildSpatialCameraSchedule with aeHeroWhip + -5.5% zoom inertia + 14x shutter trigger, 8 RoomEnvironment Three.js PBR metaphor builders including authentic Arabic ؟ 3D & Liquid-Chrome Cursor, plus Orbital Radar & AE Marquee 2D HUD helpers).',
    'render_shutter_3d.mjs': 'Apple Metal GPU WebGL + 2D 60fps cinema renderer with async Live Cutout support, /studio/studio_textures.js mount, true 180-degree optical shutter blur with adaptive 5x base / 14x transition subframes, 16-shot preflight sheet, and BT.709 faststart output.',
    'sound_design_engine.py': '362 verified 48kHz/24-bit WAV Foley cues (24 studio-v4-editorial + 320 wyzowl + 18 studio-v3), TEXT_ANIMATION_SFX_RULES, anti-repetition audit_sfx_mix_plan, and Earshot realness audit.',
    'pinterest_daily_learner.py': 'Automated daily 5-style Pinterest RSS learner (scheduled daily 9:00 AM Asia/Baghdad via sadeq-daily-pinterest-styles) expanding <SADEQ_DATA_DIR>/style-packs/.',
}


def resolve_data_dir(explicit: str | Path | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_dir = (os.environ.get('SADEQ_DATA_DIR') or '').strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if DEFAULT_RUNTIME_JSON.is_file():
        try:
            loaded = json.loads(DEFAULT_RUNTIME_JSON.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                dd = str(loaded.get('data_dir') or '').strip()
                if dd:
                    return Path(dd).expanduser().resolve()
                rr = str(loaded.get('runtime_root') or '').strip()
                if rr:
                    return (Path(rr).expanduser().resolve() / 'data')
        except Exception:
            pass
    return (ROOT / 'data').resolve()


def memory_dir(data_dir: str | Path | None = None) -> Path:
    d = resolve_data_dir(data_dir) / 'studio-memory'
    d.mkdir(parents=True, exist_ok=True)
    return d


def memory_json_path(data_dir: str | Path | None = None) -> Path:
    return memory_dir(data_dir) / 'sadeq_taste_memory.json'


def memory_md_path(data_dir: str | Path | None = None) -> Path:
    return memory_dir(data_dir) / 'SADEQ_TASTE_RULES.md'


def load_taste_memory(data_dir: str | Path | None = None, *, ensure_disk: bool = True) -> dict[str, Any]:
    """Load merged permanent taste ledger (core baselines + live user-recorded entries)."""
    p = memory_json_path(data_dir) if ensure_disk else (resolve_data_dir(data_dir) / 'studio-memory' / 'sadeq_taste_memory.json')
    existing_entries: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                existing_entries = [e for e in raw.get('entries', []) if isinstance(e, dict)]
                meta = {k: v for k, v in raw.items() if k != 'entries'}
        except Exception:
            existing_entries = []

    by_id: dict[str, dict[str, Any]] = {}
    ordered: list[dict[str, Any]] = []
    for base in CORE_TASTE_ENTRIES:
        cp = dict(base)
        by_id[cp['id']] = cp
        ordered.append(cp)
    for item in existing_entries:
        eid = str(item.get('id') or '').strip()
        if eid and eid in by_id:
            by_id[eid].update(item)
        else:
            cp = dict(item)
            if not eid:
                cp['id'] = f"user-{uuid.uuid4().hex[:8]}"
            by_id[cp['id']] = cp
            ordered.append(cp)

    doc: dict[str, Any] = {
        'schema_version': 'sadeq.taste_memory.v1',
        'owner': 'Sadeq Ammar',
        'updated_at': meta.get('updated_at') or datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'engines': CORE_ENGINE_REGISTRY,
        'entries_count': len(ordered),
        'rejected_count': sum(1 for e in ordered if e.get('kind') == 'rejected'),
        'approved_count': sum(1 for e in ordered if e.get('kind') == 'approved'),
        'entries': ordered,
    }
    if ensure_disk:
        _write_memory_files(doc, data_dir=data_dir)
    return doc


def render_taste_markdown(doc: dict[str, Any]) -> str:
    lines = [
        '# Sadeq Studio — Permanent Taste, Rules & Feedback Memory',
        '',
        f"- **Owner:** {doc.get('owner', 'Sadeq Ammar')}",
        f"- **Updated:** {doc.get('updated_at', '')}",
        f"- **Entries:** {doc.get('entries_count', 0)} ({doc.get('rejected_count', 0)} rejected lessons / {doc.get('approved_count', 0)} approved benchmarks)",
        '',
        '## Active Reusable Studio Engines',
    ]
    for name, desc in (doc.get('engines') or {}).items():
        lines.append(f'- `{name}`: {desc}')
    lines.extend(['', '## Learned Rules From Sadeq\'s Feedback (ALWAYS ENFORCE)', ''])
    for e in doc.get('entries', []):
        badge = 'REJECTED -> HARD RULE' if e.get('kind') == 'rejected' else 'APPROVED BENCHMARK'
        lines.append(f"### [{badge}] {e.get('category', 'general')} ({e.get('date', '')}) — `{e.get('id', '')}`")
        if e.get('quote_ar'):
            lines.append(f"> **ملاحظة صادق:** «{e['quote_ar']}»")
        if e.get('what_failed'):
            lines.append(f"- **سبب الرفض:** {e['what_failed']}")
        if e.get('what_worked'):
            lines.append(f"- **سبب النجاح:** {e['what_worked']}")
        if e.get('permanent_rule_ar'):
            lines.append(f"- **القاعدة الدائمة (AR):** {e['permanent_rule_ar']}")
        if e.get('permanent_rule_en'):
            lines.append(f"- **Permanent Rule (EN):** {e['permanent_rule_en']}")
        if e.get('enforced_by'):
            lines.append(f"- **Enforced By:** {', '.join(f'`{x}`' for x in e['enforced_by'])}")
        lines.append('')
    return '\n'.join(lines).rstrip() + '\n'


def _write_memory_files(doc: dict[str, Any], *, data_dir: str | Path | None = None) -> None:
    jp = memory_json_path(data_dir)
    mp = memory_md_path(data_dir)
    tmp_j = jp.with_suffix('.json.tmp')
    tmp_j.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp_j, jp)
    tmp_m = mp.with_suffix('.md.tmp')
    tmp_m.write_text(render_taste_markdown(doc), encoding='utf-8')
    os.replace(tmp_m, mp)


def record_feedback(
    *,
    kind: str,
    category: str,
    quote_ar: str,
    rule_ar: str,
    rule_en: str = '',
    detail: str = '',
    enforced_by: list[str] | None = None,
    data_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Append a new Sadeq critique or approval into persistent studio memory."""
    k = str(kind or 'rejected').strip().lower()
    if k not in ('rejected', 'approved', 'preference'):
        raise ValueError(f'Unsupported kind: {kind!r} (expected rejected|approved|preference)')
    cat = str(category or 'general').strip().lower()
    if not str(quote_ar or '').strip() and not str(rule_ar or '').strip():
        raise ValueError('At least quote_ar or rule_ar is required')

    doc = load_taste_memory(data_dir=data_dir, ensure_disk=True)
    now = datetime.now(timezone.utc)
    entry: dict[str, Any] = {
        'id': f"sadeq-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6]}",
        'date': now.strftime('%Y-%m-%d'),
        'kind': k,
        'category': cat,
        'quote_ar': str(quote_ar or '').strip(),
        'permanent_rule_ar': str(rule_ar or '').strip(),
        'permanent_rule_en': str(rule_en or '').strip(),
        'enforced_by': list(enforced_by or []),
    }
    if detail:
        entry['what_worked' if k == 'approved' else 'what_failed'] = str(detail).strip()

    doc['entries'].append(entry)
    doc['updated_at'] = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    doc['entries_count'] = len(doc['entries'])
    doc['rejected_count'] = sum(1 for e in doc['entries'] if e.get('kind') == 'rejected')
    doc['approved_count'] = sum(1 for e in doc['entries'] if e.get('kind') == 'approved')
    _write_memory_files(doc, data_dir=data_dir)
    return {
        'ok': True,
        'entry': entry,
        'json_path': str(memory_json_path(data_dir)),
        'md_path': str(memory_md_path(data_dir)),
        'entries_count': doc['entries_count'],
    }


def compact_prompt_summary(data_dir: str | Path | None = None) -> dict[str, Any]:
    """Return a concise machine-readable digest safe to inject into MCP/API context responses."""
    doc = load_taste_memory(data_dir=data_dir, ensure_disk=True)
    return {
        'entries_count': doc['entries_count'],
        'updated_at': doc['updated_at'],
        'memory_file': str(memory_md_path(data_dir)),
        'engines': list((doc.get('engines') or {}).keys()),
        'active_rules_ar': [
            f"[{e.get('category')}] {e.get('permanent_rule_ar')}"
            for e in doc.get('entries', [])
            if e.get('permanent_rule_ar')
        ],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='Sadeq Studio Permanent Taste & Feedback Memory')
    ap.add_argument('--data-dir', default=None)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('show', help='Print full taste memory JSON')
    sub.add_parser('summary', help='Print compact active rules digest')
    sub.add_parser('sync-md', help='Ensure JSON + SADEQ_TASTE_RULES.md are synced on disk')
    addp = sub.add_parser('add', help='Record a new Sadeq critique or approval permanently')
    addp.add_argument('--kind', choices=['rejected', 'approved', 'preference'], required=True)
    addp.add_argument('--category', required=True)
    addp.add_argument('--quote', required=True)
    addp.add_argument('--rule', required=True)
    addp.add_argument('--rule-en', default='')
    addp.add_argument('--detail', default='')
    addp.add_argument('--enforced-by', action='append', default=[])
    args = ap.parse_args(argv)

    if args.cmd == 'show':
        print(json.dumps(load_taste_memory(args.data_dir), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == 'summary':
        print(json.dumps(compact_prompt_summary(args.data_dir), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == 'sync-md':
        doc = load_taste_memory(args.data_dir, ensure_disk=True)
        print(json.dumps({
            'ok': True,
            'entries_count': doc['entries_count'],
            'json_path': str(memory_json_path(args.data_dir)),
            'md_path': str(memory_md_path(args.data_dir)),
        }, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == 'add':
        res = record_feedback(
            kind=args.kind,
            category=args.category,
            quote_ar=args.quote,
            rule_ar=args.rule,
            rule_en=args.rule_en,
            detail=args.detail,
            enforced_by=args.enforced_by,
            data_dir=args.data_dir,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
