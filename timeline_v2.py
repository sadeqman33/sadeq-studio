"""Backward-compatible Editable Timeline Schema v2 for Sadeq Studio.

Pure Python validation and normalization with pinpointed errors
({field, item_id, index, message}), decoupled caption_track, clip-level
camera/transitions/speed/color/J-L cuts, V2 B-roll/PiP track, original
structured Sadeq Studio card layer types, multi-track audio bus, film
finish, and Arabic/Latin BiDi isolation.
"""
from __future__ import annotations

import copy
import math
import re
import uuid
from typing import Any

import typography

SCHEMA_VERSION = 'sadeq.timeline.v2'

CHEST_SAFE_Y_MIN = 56.0
CHEST_SAFE_Y_MAX = 70.0
CHEST_SAFE_Y_DEFAULT = 63.0
SAFE_X_MAX_PCT = 85.0
CAPTION_DEFAULT_X = 46.0
CAPTION_DEFAULT_MAX_WIDTH = 78.0
MAX_VISUAL_LAYERS = 100
MAX_CAPTION_PHRASES = 2000
MAX_CLIPS = 200
MAX_V2_CLIPS = 100
MAX_SFX_ITEMS = 200

CAPTION_THEMES = (
    'chest_whisper',
    'one_loud_word',
    'soft_glow',
    'frosted_pill',
    'two_tone_stack',
)

CAMERA_MODES = (
    'static',
    'punchIn',
    'pushIn',
    'pullOut',
    'handheld',
)

TRANSITION_TYPES = (
    'cut',
    'dissolve',
    'whipLeft',
    'whipRight',
    'lightLeak',
    'rackFocus',
    'halftone',
    'matte',
)

COLOR_PRESETS = (
    'natural',
    'warm_editorial',
    'clean_commercial',
    'crisp_tech',
    'moody_lounge',
    'selective_mono',
    'tactile_warm',
    'podcast_amber',
)

LEGACY_LAYER_TYPES = ('text', 'image', 'icon')

STRUCTURED_LAYER_TYPES = (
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
    'chatMessage',
    'dataChart',
)

ALL_LAYER_TYPES = LEGACY_LAYER_TYPES + STRUCTURED_LAYER_TYPES

LAYER_MOTIONS = ('plain', 'kinetic', 'paper', 'fade', 'pop', 'blur')
EXIT_MOTIONS = LAYER_MOTIONS + ('none',)
SPRING_PRESETS = ('editorial_settle', 'snappy_card', 'kinetic_pop', 'none')
Z_PLANES = ('foreground', 'behind_subject', 'background')
TEXT_ALIGNS = ('right', 'center', 'left')
V2_MODES = ('cutaway', 'pip')
CALLOUT_STYLES = ('hairline', 'corner_ticks', 'dashed_editorial')
LOWER_THIRD_BADGES = ('none', 'verified', 'dot', 'accent_bar')
SFX_PRESETS = (
    'whoosh_soft',
    'tick_muted',
    'pop_subtle',
    'riser_soft',
    'thump_soft',
    'paper_flick',
    'camera_shutter',
    'none',
)

CONFLICT_TOKEN_KEYS = (
    'work_id',
    'memory_revision',
    'base_fingerprint',
    'asset_fingerprints',
)

_HEX_COLOR_RE = re.compile(r'^#(?:[a-fA-F0-9]{6}|[a-fA-F0-9]{8}|[a-fA-F0-9]{3})$')
_RGBA_COLOR_RE = re.compile(
    r'^rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+|1\.0+))?\s*\)$'
)
_SAFE_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')

# --- Arabic/Latin BiDi Isolation ---
_EXISTING_BDI_SPLIT_RE = re.compile(r'(<bdi\b[^>]*>.*?</bdi>)', re.IGNORECASE | re.DOTALL)
# Matches a single LTR token: currency/sign + number (with decimals/thousands/ratios/units/%/$/2s/4K/60fps/1080p)
# OR Latin word/identifier (with internal dots/slashes/hyphens/apostrophes/pluses).
_LTR_ATOM = (
    r'(?:'
    r'[+\-$€£¥]?\d+(?:[.,:/-]\d+)*(?:%|[$€£¥×°]|[A-Za-z][A-Za-z0-9]{0,11})?'
    r'|'
    r'[A-Za-z][A-Za-z0-9]*(?:[._/\'’+-][A-Za-z0-9]+)*\+*'
    r')'
)
# Multi-token LTR phrase (e.g. "Meta Ads", "iOS 26", "-14 dBFS", "$120", "13% → 0%")
_LTR_RUN_RE = re.compile(
    rf'(?<![A-Za-z0-9])({_LTR_ATOM}(?:(?:\s+|(?:\s*[→←\-–—/×]\s*)){_LTR_ATOM})*)(?![A-Za-z0-9])'
)


def wrap_bidi_rtl(text: str) -> str:
    """Isolate Latin runs, prices, percentages, and ratios in <bdi dir="ltr">.

    Arabic words and Arabic punctuation remain completely untouched.
    Idempotent: existing <bdi> blocks are preserved without double-wrapping.
    """
    if not isinstance(text, str) or not text:
        return '' if text is None else str(text)

    parts = _EXISTING_BDI_SPLIT_RE.split(text)
    out: list[str] = []
    for part in parts:
        if not part:
            continue
        if _EXISTING_BDI_SPLIT_RE.fullmatch(part):
            out.append(part)
        else:
            out.append(_LTR_RUN_RE.sub(r'<bdi dir="ltr">\1</bdi>', part))
    return ''.join(out)


class ValidationError(ValueError):
    """Pinpointed validation error carrying {field, item_id, index, message}."""

    def __init__(
        self,
        message: str,
        *,
        field: str = '',
        item_id: str | None = None,
        index: int | None = None,
        errors: list[dict[str, Any]] | None = None,
    ) -> None:
        if errors:
            self.errors = [
                {
                    'field': str(e.get('field', '')),
                    'item_id': e.get('item_id'),
                    'index': e.get('index'),
                    'message': str(e.get('message', '')),
                }
                for e in errors
            ]
            first = self.errors[0]
            self.field = first['field']
            self.item_id = first['item_id']
            self.index = first['index']
            self.message = first['message']
        else:
            self.field = str(field)
            self.item_id = item_id
            self.index = index
            self.message = str(message)
            self.errors = [{
                'field': self.field,
                'item_id': self.item_id,
                'index': self.index,
                'message': self.message,
            }]
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        loc = self.field or 'timeline'
        if self.item_id is not None:
            loc = f'{loc} (id={self.item_id})'
        elif self.index is not None:
            loc = f'{loc}[{self.index}]'
        if len(self.errors) == 1:
            return f'{loc}: {self.message}'
        return f'{loc}: {self.message} (+{len(self.errors) - 1} more errors)'

    def to_dict(self) -> dict[str, Any]:
        return {
            'error': str(self),
            'field': self.field,
            'item_id': self.item_id,
            'index': self.index,
            'message': self.message,
            'errors': copy.deepcopy(self.errors),
        }


class _Collector:
    """Internal error & warning collector for single-pass pinpointed validation."""

    def __init__(self) -> None:
        self.errors: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []

    def err(self, field: str, message: str, item_id: str | None = None, index: int | None = None) -> None:
        self.errors.append({
            'field': field,
            'item_id': item_id,
            'index': index,
            'message': message,
        })

    def warn(self, field: str, message: str, item_id: str | None = None, index: int | None = None) -> None:
        self.warnings.append({
            'field': field,
            'item_id': item_id,
            'index': index,
            'message': message,
        })

    def raise_if_errors(self) -> None:
        if self.errors:
            raise ValidationError(self.errors[0]['message'], errors=self.errors)


def _is_color(value: Any, allow_transparent: bool = True) -> bool:
    if not isinstance(value, str):
        return False
    s = value.strip()
    if allow_transparent and s.lower() in ('transparent', 'none'):
        return True
    return bool(_HEX_COLOR_RE.fullmatch(s) or _RGBA_COLOR_RE.fullmatch(s))


def _check_num(
    col: _Collector,
    value: Any,
    low: float,
    high: float,
    field: str,
    item_id: str | None = None,
    index: int | None = None,
    default: float | None = None,
) -> float:
    if value is None and default is not None:
        return float(default)
    if isinstance(value, bool):
        col.err(field, f'Expected number in [{low}, {high}], got bool', item_id=item_id, index=index)
        return float(default if default is not None else low)
    try:
        n = float(value)
    except (TypeError, ValueError):
        col.err(field, f'Expected finite number in [{low}, {high}]', item_id=item_id, index=index)
        return float(default if default is not None else low)
    if not math.isfinite(n) or not (low <= n <= high):
        col.err(field, f'Value {n} out of range [{low}, {high}]', item_id=item_id, index=index)
        return float(default if default is not None else max(low, min(high, 0.0)))
    return n


def _check_bool(
    col: _Collector,
    value: Any,
    field: str,
    default: bool,
    item_id: str | None = None,
    index: int | None = None,
) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        col.err(field, 'Expected boolean', item_id=item_id, index=index)
        return default
    return value


def _check_color(
    col: _Collector,
    value: Any,
    field: str,
    default: str,
    allow_transparent: bool = False,
    item_id: str | None = None,
    index: int | None = None,
) -> str:
    if value is None:
        return default
    if not _is_color(value, allow_transparent=allow_transparent):
        col.err(field, f'Invalid CSS color: {value!r}', item_id=item_id, index=index)
        return default
    return value.strip()


def _check_font(
    col: _Collector,
    font_name: Any,
    field: str,
    default: str,
    item_id: str | None = None,
    index: int | None = None,
) -> str:
    if font_name is None:
        return default
    if not isinstance(font_name, str) or not font_name.strip() or len(font_name) > 100:
        col.err(field, 'Invalid font name', item_id=item_id, index=index)
        return default
    name = font_name.strip()
    try:
        resolved = typography.resolve_font(name)
        return resolved['family']
    except ValueError:
        # Allow graceful warning when font isn't installed locally (style packs provide fallbacks),
        # while still validating non-empty string syntax.
        col.warn(field, f'Font "{name}" not found locally; renderer will use fallback', item_id=item_id, index=index)
        return name


def _validate_transition(
    col: _Collector,
    raw: Any,
    field: str,
    item_id: str | None = None,
    index: int | None = None,
) -> dict[str, Any]:
    if raw is None:
        return {'type': 'cut', 'duration': 0.0}
    if isinstance(raw, str):
        raw = {'type': raw}
    if not isinstance(raw, dict):
        col.err(field, 'Transition must be an object or preset name', item_id=item_id, index=index)
        return {'type': 'cut', 'duration': 0.0}
    t_type = raw.get('type', raw.get('preset', 'cut'))
    if t_type not in TRANSITION_TYPES:
        col.err(field + '.type', f'Unsupported transition type {t_type!r}', item_id=item_id, index=index)
        t_type = 'cut'
    default_dur = 0.0 if t_type == 'cut' else 0.30
    duration = _check_num(col, raw.get('duration'), 0.0, 2.0, field + '.duration', item_id=item_id, index=index, default=default_dur)
    out: dict[str, Any] = {'type': t_type, 'duration': round(duration, 4)}
    if 'sfx' in raw and raw['sfx'] is not None:
        sfx = str(raw['sfx']).strip()
        if len(sfx) > 80:
            col.err(field + '.sfx', 'Transition SFX name too long', item_id=item_id, index=index)
        else:
            out['sfx'] = sfx
    if 'matte' in raw and raw['matte'] is not None:
        out['matte'] = str(raw['matte']).strip()[:80]
    return out


def _validate_camera(
    col: _Collector,
    raw: Any,
    field: str,
    item_id: str | None = None,
    index: int | None = None,
) -> dict[str, Any]:
    if raw is None:
        return {'mode': 'static', 'scale': 1.0, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.0, 'driftHz': 0.30}
    if isinstance(raw, str):
        raw = {'mode': raw}
    if not isinstance(raw, dict):
        col.err(field, 'Camera must be an object', item_id=item_id, index=index)
        return {'mode': 'static', 'scale': 1.0, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.0, 'driftHz': 0.30}
    mode = raw.get('mode', 'static')
    if mode not in CAMERA_MODES:
        col.err(field + '.mode', f'Unsupported camera mode {mode!r}', item_id=item_id, index=index)
        mode = 'static'
    scale_defaults = {'static': 1.0, 'punchIn': 1.12, 'pushIn': 1.06, 'pullOut': 1.08, 'handheld': 1.03}
    drift_default = 0.40 if mode == 'handheld' else 0.0
    out: dict[str, Any] = {
        'mode': mode,
        'scale': round(_check_num(col, raw.get('scale'), 1.0, 2.0, field + '.scale', item_id=item_id, index=index, default=scale_defaults[mode]), 4),
        'anchorX': round(_check_num(col, raw.get('anchorX'), 0.0, 100.0, field + '.anchorX', item_id=item_id, index=index, default=50.0), 3),
        'anchorY': round(_check_num(col, raw.get('anchorY'), 0.0, 100.0, field + '.anchorY', item_id=item_id, index=index, default=38.0), 3),
        'driftAmp': round(_check_num(col, raw.get('driftAmp'), 0.0, 3.0, field + '.driftAmp', item_id=item_id, index=index, default=drift_default), 4),
        'driftHz': round(_check_num(col, raw.get('driftHz'), 0.05, 2.0, field + '.driftHz', item_id=item_id, index=index, default=0.30), 4),
    }
    if 'at' in raw and raw['at'] is not None:
        out['at'] = round(_check_num(col, raw['at'], 0.0, 86400.0, field + '.at', item_id=item_id, index=index), 4)
    if 'hold' in raw and raw['hold'] is not None:
        out['hold'] = round(_check_num(col, raw['hold'], 0.1, 3600.0, field + '.hold', item_id=item_id, index=index), 4)
    if 'easing' in raw and raw['easing'] is not None:
        out['easing'] = str(raw['easing']).strip()[:40]
    if 'sourceMacroId' in raw and raw['sourceMacroId'] is not None:
        out['sourceMacroId'] = str(raw['sourceMacroId']).strip()[:64]
    return out


def _validate_color(
    col: _Collector,
    raw: Any,
    field: str,
    item_id: str | None = None,
    index: int | None = None,
) -> dict[str, Any]:
    if raw is None:
        return {
            'preset': 'natural',
            'exposure': 0.0,
            'contrast': 1.0,
            'saturation': 1.0,
            'grain': 0.0,
            'halation': 0.0,
            'vignette': 0.0,
            'matchWhiteBalance': True,
        }
    if not isinstance(raw, dict):
        col.err(field, 'Color config must be an object', item_id=item_id, index=index)
        return {'preset': 'natural'}
    preset = raw.get('preset', 'natural')
    if not isinstance(preset, str) or preset not in COLOR_PRESETS:
        col.err(field + '.preset', f'Unsupported color preset {preset!r}', item_id=item_id, index=index)
        preset = 'natural'
    return {
        'preset': preset,
        'exposure': round(_check_num(col, raw.get('exposure'), -2.0, 2.0, field + '.exposure', item_id=item_id, index=index, default=0.0), 4),
        'contrast': round(_check_num(col, raw.get('contrast'), 0.5, 2.0, field + '.contrast', item_id=item_id, index=index, default=1.0), 4),
        'saturation': round(_check_num(col, raw.get('saturation'), 0.0, 2.0, field + '.saturation', item_id=item_id, index=index, default=1.0), 4),
        'grain': round(_check_num(col, raw.get('grain'), 0.0, 1.0, field + '.grain', item_id=item_id, index=index, default=0.0), 4),
        'halation': round(_check_num(col, raw.get('halation'), 0.0, 1.0, field + '.halation', item_id=item_id, index=index, default=0.0), 4),
        'vignette': round(_check_num(col, raw.get('vignette'), 0.0, 1.0, field + '.vignette', item_id=item_id, index=index, default=0.0), 4),
        'matchWhiteBalance': _check_bool(col, raw.get('matchWhiteBalance'), field + '.matchWhiteBalance', True, item_id=item_id, index=index),
    }


def _validate_caption_track(
    col: _Collector,
    raw: Any,
    *,
    clamp_safe_zone: bool = True,
) -> dict[str, Any]:
    if raw is None:
        return {
            'enabled': False,
            'theme': 'one_loud_word',
            'font': 'Alexandria',
            'emphasisFont': 'Alexandria',
            'fontWeight': 400,
            'emphasisWeight': 800,
            'fontSize': 56.0,
            'x': CAPTION_DEFAULT_X,
            'y': CHEST_SAFE_Y_DEFAULT,
            'maxWidthPct': CAPTION_DEFAULT_MAX_WIDTH,
            'color': '#F5F3EE',
            'emphasisColor': '#FFFFFF',
            'accentBg': 'rgba(18,18,20,0.58)',
            'dir': 'rtl',
            'lineHeight': 1.42,
            'isolation': True,
            'phrases': [],
        }
    if not isinstance(raw, dict):
        col.err('caption_track', 'caption_track must be an object')
        return {'enabled': False, 'phrases': []}

    enabled = _check_bool(col, raw.get('enabled'), 'caption_track.enabled', True)
    theme = raw.get('theme', 'one_loud_word')
    if theme not in CAPTION_THEMES:
        col.err('caption_track.theme', f'Unsupported caption theme {theme!r}; expected one of {CAPTION_THEMES}')
        theme = 'one_loud_word'

    font = _check_font(col, raw.get('font'), 'caption_track.font', 'Alexandria')
    emphasis_font = _check_font(col, raw.get('emphasisFont'), 'caption_track.emphasisFont', font)
    font_weight = int(round(_check_num(col, raw.get('fontWeight'), 100, 900, 'caption_track.fontWeight', default=400)))
    emphasis_weight = int(round(_check_num(col, raw.get('emphasisWeight'), 100, 900, 'caption_track.emphasisWeight', default=800)))
    font_size = round(_check_num(col, raw.get('fontSize'), 16, 240, 'caption_track.fontSize', default=56.0), 2)

    raw_y = _check_num(col, raw.get('y'), 0.0, 100.0, 'caption_track.y', default=CHEST_SAFE_Y_DEFAULT)
    y = raw_y
    if not (CHEST_SAFE_Y_MIN <= raw_y <= CHEST_SAFE_Y_MAX):
        clamped_y = max(CHEST_SAFE_Y_MIN, min(CHEST_SAFE_Y_MAX, raw_y))
        col.warn(
            'caption_track.y',
            f'Caption y={raw_y}% is outside chest safe zone [{CHEST_SAFE_Y_MIN}..{CHEST_SAFE_Y_MAX}%]'
            + (f'; clamped to {clamped_y}%' if clamp_safe_zone else ''),
        )
        if clamp_safe_zone:
            y = clamped_y

    max_width_pct = round(_check_num(col, raw.get('maxWidthPct'), 20.0, 95.0, 'caption_track.maxWidthPct', default=CAPTION_DEFAULT_MAX_WIDTH), 2)
    x = round(_check_num(col, raw.get('x'), 5.0, 95.0, 'caption_track.x', default=CAPTION_DEFAULT_X), 2)
    right_edge = x + max_width_pct / 2.0
    if x >= SAFE_X_MAX_PCT or right_edge > SAFE_X_MAX_PCT + 0.5:
        col.warn(
            'caption_track.x',
            f'Caption right edge ({right_edge:.1f}%) approaches/exceeds right-action safe clearance (<{SAFE_X_MAX_PCT}%)',
        )

    color = _check_color(col, raw.get('color'), 'caption_track.color', '#F5F3EE')
    emphasis_color = _check_color(col, raw.get('emphasisColor'), 'caption_track.emphasisColor', '#FFFFFF')
    accent_bg = _check_color(col, raw.get('accentBg'), 'caption_track.accentBg', 'rgba(18,18,20,0.58)', allow_transparent=True)

    direction = raw.get('dir', 'rtl')
    if direction not in ('rtl', 'ltr', 'auto'):
        col.err('caption_track.dir', f'Invalid text direction {direction!r}')
        direction = 'rtl'
    line_height = round(_check_num(col, raw.get('lineHeight'), 1.1, 2.0, 'caption_track.lineHeight', default=1.42), 3)
    isolation = _check_bool(col, raw.get('isolation'), 'caption_track.isolation', True)

    raw_phrases = raw.get('phrases', [])
    if not isinstance(raw_phrases, list):
        col.err('caption_track.phrases', 'phrases must be a list')
        raw_phrases = []
    elif len(raw_phrases) > MAX_CAPTION_PHRASES:
        col.err('caption_track.phrases', f'Caption track exceeds max {MAX_CAPTION_PHRASES} phrases')

    seen_ids: set[str] = set()
    phrases: list[dict[str, Any]] = []
    for idx, p in enumerate(raw_phrases):
        if not isinstance(p, dict):
            col.err('caption_track.phrases', 'Caption phrase must be an object', index=idx)
            continue
        pid = p.get('id') or f'cap_{idx + 1:04d}'
        if not isinstance(pid, str) or not _SAFE_ID_RE.fullmatch(pid):
            col.err('caption_track.phrases.id', f'Invalid caption phrase id {pid!r}', item_id=str(pid), index=idx)
            continue
        if pid in seen_ids:
            col.err('caption_track.phrases.id', f'Duplicate caption phrase id {pid!r}', item_id=pid, index=idx)
            continue
        seen_ids.add(pid)

        start = _check_num(col, p.get('start'), 0.0, 86400.0, 'caption_track.phrases.start', item_id=pid, index=idx)
        end = _check_num(col, p.get('end'), 0.0, 86400.0, 'caption_track.phrases.end', item_id=pid, index=idx)
        if end <= start:
            col.err('caption_track.phrases.end', 'Phrase end must be strictly greater than start', item_id=pid, index=idx)

        text = p.get('text', '')
        if not isinstance(text, str) or not text.strip() or len(text) > 240:
            col.err('caption_track.phrases.text', 'Phrase text must be a non-empty string (<=240 chars)', item_id=pid, index=idx)
            text = str(text or '').strip()[:240]
        else:
            text = text.strip()

        raw_words = p.get('words', [])
        if not isinstance(raw_words, list):
            col.err('caption_track.phrases.words', 'Phrase words must be a list', item_id=pid, index=idx)
            raw_words = []

        words: list[dict[str, Any]] = []
        prev_end = start
        for w_idx, w in enumerate(raw_words):
            if not isinstance(w, dict):
                col.err('caption_track.phrases.words', 'Word entry must be an object', item_id=pid, index=w_idx)
                continue
            w_text = str(w.get('text', '')).strip()
            if not w_text or len(w_text) > 80:
                col.err('caption_track.phrases.words.text', 'Word text must be non-empty (<=80 chars)', item_id=pid, index=w_idx)
                continue
            ws = _check_num(col, w.get('start'), 0.0, 86400.0, 'caption_track.phrases.words.start', item_id=pid, index=w_idx)
            we = _check_num(col, w.get('end'), 0.0, 86400.0, 'caption_track.phrases.words.end', item_id=pid, index=w_idx)
            if we <= ws:
                col.err('caption_track.phrases.words.end', 'Word end must be greater than start', item_id=pid, index=w_idx)
            elif ws < prev_end - 0.05:
                col.err('caption_track.phrases.words.start', 'Word timings must be non-decreasing within phrase', item_id=pid, index=w_idx)
            prev_end = max(prev_end, we)
            w_row: dict[str, Any] = {
                'text': w_text,
                'bidiText': wrap_bidi_rtl(w_text),
                'start': round(ws, 4),
                'end': round(we, 4),
                'emphasis': _check_bool(col, w.get('emphasis'), 'caption_track.phrases.words.emphasis', False, item_id=pid, index=w_idx),
                'accent': _check_bool(col, w.get('accent'), 'caption_track.phrases.words.accent', False, item_id=pid, index=w_idx),
            }
            if 'confidence' in w and w['confidence'] is not None:
                w_row['confidence'] = round(_check_num(col, w['confidence'], 0.0, 1.0, 'caption_track.phrases.words.confidence', item_id=pid, index=w_idx), 4)
            if 'needs_review' in w:
                w_row['needs_review'] = _check_bool(col, w.get('needs_review'), 'caption_track.phrases.words.needs_review', False, item_id=pid, index=w_idx)
            words.append(w_row)

        phrase_row: dict[str, Any] = {
            'id': pid,
            'start': round(start, 4),
            'end': round(end, 4),
            'text': text,
            'bidiText': p.get('bidiText') if isinstance(p.get('bidiText'), str) and p['bidiText'] else wrap_bidi_rtl(text),
            'words': words,
        }
        if 'subline' in p and p['subline'] is not None:
            sub = str(p['subline']).strip()[:120]
            phrase_row['subline'] = sub
            phrase_row['bidiSubline'] = wrap_bidi_rtl(sub)
        if 'locked' in p:
            phrase_row['locked'] = _check_bool(col, p.get('locked'), 'caption_track.phrases.locked', False, item_id=pid, index=idx)
        phrases.append(phrase_row)

    return {
        'enabled': enabled,
        'theme': theme,
        'font': font,
        'emphasisFont': emphasis_font,
        'fontWeight': font_weight,
        'emphasisWeight': emphasis_weight,
        'fontSize': font_size,
        'x': x,
        'y': round(y, 2),
        'maxWidthPct': max_width_pct,
        'color': color,
        'emphasisColor': emphasis_color,
        'accentBg': accent_bg,
        'dir': direction,
        'lineHeight': line_height,
        'isolation': isolation,
        'phrases': phrases,
    }


def _validate_timeline(
    col: _Collector,
    raw_tl: Any,
    project: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    if raw_tl is None:
        return []
    if not isinstance(raw_tl, list):
        col.err('timeline', 'timeline must be a list')
        return []
    if len(raw_tl) > MAX_CLIPS:
        col.err('timeline', f'timeline exceeds maximum {MAX_CLIPS} clips')

    known_assets = {a['id']: a for a in project.get('assets', [])} if isinstance(project, dict) else None
    seen_ids: set[str] = set()
    out: list[dict[str, Any]] = []

    allowed_clip_keys = {
        # Legacy v1 clip keys
        'id', 'asset', 'start', 'end', 'text', 'motion', 'textY', 'textStart', 'textEnd', 'mute',
        # v2 clip keys
        'camera', 'transitionOut', 'transitionIn', 'speed', 'color',
        'audioGain', 'audioLeadMs', 'audioLagMs', 'role', 'sourceMacroId', 'label',
    }

    for idx, c in enumerate(raw_tl):
        if not isinstance(c, dict):
            col.err('timeline', 'Clip entry must be an object', index=idx)
            continue
        cid = str(c.get('id') or f'clip_{idx + 1:03d}')
        if not _SAFE_ID_RE.fullmatch(cid):
            col.err('timeline.id', f'Invalid clip id {cid!r}', item_id=cid, index=idx)
        elif cid in seen_ids:
            col.err('timeline.id', f'Duplicate clip id {cid!r}', item_id=cid, index=idx)
        seen_ids.add(cid)

        unknown = set(c) - allowed_clip_keys
        if unknown:
            col.err('timeline', f'Unsupported clip fields: {sorted(unknown)}', item_id=cid, index=idx)

        asset = c.get('asset')
        if not isinstance(asset, str) or not asset.strip():
            col.err('timeline.asset', 'Clip asset id is required', item_id=cid, index=idx)
        elif known_assets is not None and asset not in known_assets:
            col.err('timeline.asset', f'Unknown asset {asset!r} not in project', item_id=cid, index=idx)

        start = _check_num(col, c.get('start', 0.0), 0.0, 86400.0, 'timeline.start', item_id=cid, index=idx)
        end = _check_num(col, c.get('end'), 0.0, 86400.0, 'timeline.end', item_id=cid, index=idx)
        if end <= start:
            col.err('timeline.end', 'Clip end must be strictly greater than start', item_id=cid, index=idx)

        if known_assets and asset in known_assets and known_assets[asset].get('duration'):
            dur = float(known_assets[asset]['duration'])
            if end > dur + 0.05:
                col.err('timeline.end', f'Clip end {end}s exceeds source duration {dur}s', item_id=cid, index=idx)

        motion = c.get('motion', 'inherit')
        if motion not in ('inherit',) + LAYER_MOTIONS:
            col.err('timeline.motion', f'Unsupported clip motion {motion!r}', item_id=cid, index=idx)
            motion = 'inherit'

        row: dict[str, Any] = {
            'id': cid,
            'asset': asset,
            'start': round(start, 4),
            'end': round(end, 4),
            'text': str(c.get('text', ''))[:90],
            'motion': motion,
            'textY': round(_check_num(col, c.get('textY', 63.0), 15.0, 85.0, 'timeline.textY', item_id=cid, index=idx, default=63.0), 2),
            'mute': _check_bool(col, c.get('mute'), 'timeline.mute', False, item_id=cid, index=idx),
        }
        clip_dur = max(0.0, end - start)
        if 'textStart' in c or 'textEnd' in c:
            ts = _check_num(col, c.get('textStart', 0.0), 0.0, clip_dur + 0.001, 'timeline.textStart', item_id=cid, index=idx)
            te = _check_num(col, c.get('textEnd', clip_dur), 0.0, clip_dur + 0.001, 'timeline.textEnd', item_id=cid, index=idx)
            if te <= ts:
                col.err('timeline.textEnd', 'Clip textEnd must be greater than textStart', item_id=cid, index=idx)
            row['textStart'] = round(ts, 4)
            row['textEnd'] = round(min(te, clip_dur), 4)

        # Optional v2 clip extensions (only attached if present, keeping v1 clips lean if desired,
        # or normalized cleanly when provided)
        if 'camera' in c:
            row['camera'] = _validate_camera(col, c['camera'], 'timeline.camera', item_id=cid, index=idx)
        if 'transitionOut' in c:
            row['transitionOut'] = _validate_transition(col, c['transitionOut'], 'timeline.transitionOut', item_id=cid, index=idx)
        if 'transitionIn' in c:
            row['transitionIn'] = _validate_transition(col, c['transitionIn'], 'timeline.transitionIn', item_id=cid, index=idx)
        if 'speed' in c:
            row['speed'] = round(_check_num(col, c['speed'], 0.25, 4.0, 'timeline.speed', item_id=cid, index=idx, default=1.0), 4)
        if 'color' in c:
            row['color'] = _validate_color(col, c['color'], 'timeline.color', item_id=cid, index=idx)
        if 'audioGain' in c:
            row['audioGain'] = round(_check_num(col, c['audioGain'], -48.0, 24.0, 'timeline.audioGain', item_id=cid, index=idx, default=0.0), 2)
        if 'audioLeadMs' in c:
            row['audioLeadMs'] = round(_check_num(col, c['audioLeadMs'], 0.0, 2000.0, 'timeline.audioLeadMs', item_id=cid, index=idx, default=0.0), 1)
        if 'audioLagMs' in c:
            row['audioLagMs'] = round(_check_num(col, c['audioLagMs'], 0.0, 2000.0, 'timeline.audioLagMs', item_id=cid, index=idx, default=0.0), 1)
        if 'role' in c and c['role'] is not None:
            role = str(c['role'])
            if role not in ('a_roll', 'b_roll'):
                col.err('timeline.role', f'Unsupported clip role {role!r}', item_id=cid, index=idx)
            else:
                row['role'] = role
        if 'sourceMacroId' in c and c['sourceMacroId'] is not None:
            row['sourceMacroId'] = str(c['sourceMacroId'])[:64]
        if 'label' in c and c['label'] is not None:
            row['label'] = str(c['label'])[:100]

        out.append(row)
    return out


def _validate_v2_clips(
    col: _Collector,
    raw_v2: Any,
    project: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    if raw_v2 is None:
        return []
    if not isinstance(raw_v2, list):
        col.err('v2_clips', 'v2_clips must be a list')
        return []
    if len(raw_v2) > MAX_V2_CLIPS:
        col.err('v2_clips', f'v2_clips exceeds maximum {MAX_V2_CLIPS}')

    known_assets = {a['id']: a for a in project.get('assets', [])} if isinstance(project, dict) else None
    seen_ids: set[str] = set()
    out: list[dict[str, Any]] = []

    for idx, c in enumerate(raw_v2):
        if not isinstance(c, dict):
            col.err('v2_clips', 'v2 clip must be an object', index=idx)
            continue
        cid = str(c.get('id') or f'v2_{idx + 1:03d}')
        if not _SAFE_ID_RE.fullmatch(cid) or cid in seen_ids:
            col.err('v2_clips.id', f'Invalid or duplicate v2 clip id {cid!r}', item_id=cid, index=idx)
            continue
        seen_ids.add(cid)

        asset = c.get('asset')
        if not isinstance(asset, str) or not asset.strip():
            col.err('v2_clips.asset', 'v2 clip asset id is required', item_id=cid, index=idx)
        elif known_assets is not None and asset not in known_assets:
            col.err('v2_clips.asset', f'Unknown v2 clip asset {asset!r}', item_id=cid, index=idx)

        start = _check_num(col, c.get('start', 0.0), 0.0, 86400.0, 'v2_clips.start', item_id=cid, index=idx)
        end = _check_num(col, c.get('end'), 0.0, 86400.0, 'v2_clips.end', item_id=cid, index=idx)
        if end <= start:
            col.err('v2_clips.end', 'v2 clip end must be strictly greater than start', item_id=cid, index=idx)

        at = _check_num(col, c.get('at', 0.0), 0.0, 86400.0, 'v2_clips.at', item_id=cid, index=idx)
        default_dur = max(0.05, end - start)
        duration = _check_num(col, c.get('duration', default_dur), 0.05, 86400.0, 'v2_clips.duration', item_id=cid, index=idx, default=default_dur)

        mode = c.get('mode', 'cutaway')
        if mode not in V2_MODES:
            col.err('v2_clips.mode', f'Unsupported v2_clips mode {mode!r}; expected {V2_MODES}', item_id=cid, index=idx)
            mode = 'cutaway'

        j_cut_ms = _check_num(col, c.get('jCutMs', 0.0), 0.0, 1500.0, 'v2_clips.jCutMs', item_id=cid, index=idx, default=0.0)
        l_cut_ms = _check_num(col, c.get('lCutMs', 0.0), 0.0, 1500.0, 'v2_clips.lCutMs', item_id=cid, index=idx, default=0.0)
        mute = _check_bool(col, c.get('mute'), 'v2_clips.mute', True, item_id=cid, index=idx)

        row: dict[str, Any] = {
            'id': cid,
            'asset': asset,
            'start': round(start, 4),
            'end': round(end, 4),
            'at': round(at, 4),
            'duration': round(duration, 4),
            'mode': mode,
            'jCutMs': round(j_cut_ms, 1),
            'lCutMs': round(l_cut_ms, 1),
            'mute': mute,
            'audioGain': round(_check_num(col, c.get('audioGain', 0.0), -48.0, 24.0, 'v2_clips.audioGain', item_id=cid, index=idx, default=0.0), 2),
        }

        if mode == 'pip' or 'pipRect' in c:
            raw_rect = c.get('pipRect') or {'x': 46.0, 'y': 24.0, 'width': 44.0, 'height': 32.0, 'borderRadius': 24.0}
            if not isinstance(raw_rect, dict):
                col.err('v2_clips.pipRect', 'pipRect must be an object', item_id=cid, index=idx)
            else:
                rx = _check_num(col, raw_rect.get('x', 46.0), 0.0, 100.0, 'v2_clips.pipRect.x', item_id=cid, index=idx, default=46.0)
                ry = _check_num(col, raw_rect.get('y', 24.0), 0.0, 100.0, 'v2_clips.pipRect.y', item_id=cid, index=idx, default=24.0)
                rw = _check_num(col, raw_rect.get('width', 44.0), 10.0, 95.0, 'v2_clips.pipRect.width', item_id=cid, index=idx, default=44.0)
                rh = _check_num(col, raw_rect.get('height', 32.0), 10.0, 95.0, 'v2_clips.pipRect.height', item_id=cid, index=idx, default=32.0)
                rr = _check_num(col, raw_rect.get('borderRadius', 24.0), 0.0, 120.0, 'v2_clips.pipRect.borderRadius', item_id=cid, index=idx, default=24.0)
                if rx + rw / 2.0 > SAFE_X_MAX_PCT + 0.5:
                    col.warn('v2_clips.pipRect.x', f'PiP right edge ({rx + rw/2.0:.1f}%) enters right UI action zone (>{SAFE_X_MAX_PCT}%)', item_id=cid, index=idx)
                row['pipRect'] = {'x': round(rx, 2), 'y': round(ry, 2), 'width': round(rw, 2), 'height': round(rh, 2), 'borderRadius': round(rr, 1)}

        if 'transitionIn' in c:
            row['transitionIn'] = _validate_transition(col, c['transitionIn'], 'v2_clips.transitionIn', item_id=cid, index=idx)
        if 'transitionOut' in c:
            row['transitionOut'] = _validate_transition(col, c['transitionOut'], 'v2_clips.transitionOut', item_id=cid, index=idx)
        if 'sourceMacroId' in c and c['sourceMacroId'] is not None:
            row['sourceMacroId'] = str(c['sourceMacroId'])[:64]
        out.append(row)
    return out


def _validate_padding(col: _Collector, raw: Any, field: str, item_id: str, index: int) -> dict[str, float]:
    if raw is None:
        return {'top': 18.0, 'right': 24.0, 'bottom': 18.0, 'left': 24.0}
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        v = _check_num(col, raw, 0.0, 200.0, field, item_id=item_id, index=index)
        return {'top': v, 'right': v, 'bottom': v, 'left': v}
    if isinstance(raw, list) and len(raw) == 2:
        v = _check_num(col, raw[0], 0.0, 200.0, field + '[0]', item_id=item_id, index=index)
        h = _check_num(col, raw[1], 0.0, 200.0, field + '[1]', item_id=item_id, index=index)
        return {'top': v, 'right': h, 'bottom': v, 'left': h}
    if isinstance(raw, dict):
        return {
            side: _check_num(col, raw.get(side, 18.0), 0.0, 200.0, f'{field}.{side}', item_id=item_id, index=index, default=18.0)
            for side in ('top', 'right', 'bottom', 'left')
        }
    col.err(field, 'padding must be a number, [v, h], or {top, right, bottom, left}', item_id=item_id, index=index)
    return {'top': 18.0, 'right': 24.0, 'bottom': 18.0, 'left': 24.0}


def _validate_layers(
    col: _Collector,
    raw_layers: Any,
    project: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    if raw_layers is None:
        return []
    if not isinstance(raw_layers, list):
        col.err('layers', 'layers must be a list')
        return []
    if len(raw_layers) > MAX_VISUAL_LAYERS:
        col.err('layers', f'Visual layers exceed maximum {MAX_VISUAL_LAYERS} (put captions in caption_track instead)')

    known_overlay_assets = {a['id']: a for a in project.get('overlay_assets', [])} if isinstance(project, dict) else None
    seen_ids: set[str] = set()
    out: list[dict[str, Any]] = []

    allowed_common = {
        # Legacy v1 layer keys
        'id', 'type', 'name', 'text', 'asset', 'start', 'end', 'x', 'y', 'width', 'fontSize', 'font',
        'color', 'opacity', 'rotation', 'motion', 'enabled', 'enterDuration', 'exitDuration',
        'exitMotion', 'locked', 'track', 'bankMotion', 'karaoke', 'highlightColor',
        # v2 rich styling & metadata keys
        'height', 'fontWeight', 'stroke', 'shadow', 'glass', 'background', 'borderRadius', 'padding',
        'lineHeight', 'textAlign', 'spring', 'directionalBlur', 'zPlane', 'isolation',
        'sourceMacroId', 'accentColor', 'bidiText', 'dir',
        # Structured card specific keys (including auto-computed bidi* fields for idempotent re-validation)
        'title', 'bidiTitle', 'subtitle', 'bidiSubtitle', 'kicker', 'bidiKicker', 'headline', 'bidiHeadline',
        'bullets', 'bidiBullets', 'frameStyle', 'accentDot',
        'value', 'bidiValue', 'label', 'bidiLabel', 'delta', 'fromValue', 'toValue', 'unit', 'tabularNums',
        'items', 'bidiItems', 'speakerName', 'bidiSpeakerName', 'role', 'bidiRole', 'badge', 'align', 'stackIndex',
        'archRadius', 'edgeGlow', 'borderColor', 'attribution', 'bidiAttribution', 'paperTone',
        # Depth head-gap Kashida + Hairline Frame + 3D Device Mockup keys
        'headGap', 'headBox',
        'cornerTicks', 'lineWidth', 'borderWidth',
        'device', 'deviceType', 'imagePath', 'tiltX', 'tiltY', 'rotateX', 'rotateY',
        'perspective', 'theme', 'sheen', 'glare', 'metric',
        # v0.23.0 chatMessage & dataChart keys
        'header', 'bidiHeader', 'messages', 'bars', 'maxValue', 'footnote', 'bidiFootnote',
    }

    for idx, l in enumerate(raw_layers):
        if not isinstance(l, dict):
            col.err('layers', 'Layer must be an object', index=idx)
            continue
        lid = l.get('id')
        if not isinstance(lid, str) or not _SAFE_ID_RE.fullmatch(lid):
            col.err('layers.id', f'Invalid layer id {lid!r}', item_id=str(lid), index=idx)
            continue
        if lid in seen_ids:
            col.err('layers.id', f'Duplicate layer id {lid!r}', item_id=lid, index=idx)
            continue
        seen_ids.add(lid)

        unknown = set(l) - allowed_common
        if unknown:
            col.err('layers', f'Unsupported layer fields: {sorted(unknown)}', item_id=lid, index=idx)

        kind = l.get('type')
        if kind not in ALL_LAYER_TYPES:
            col.err('layers.type', f'Unsupported layer type {kind!r}', item_id=lid, index=idx)
            continue

        start = _check_num(col, l.get('start', 0.0), 0.0, 86400.0, 'layers.start', item_id=lid, index=idx)
        end = _check_num(col, l.get('end'), 0.0, 86400.0, 'layers.end', item_id=lid, index=idx)
        if end <= start:
            col.err('layers.end', 'Layer end must be strictly greater than start', item_id=lid, index=idx)

        default_width = 70.0 if kind in ('text', 'depthTitle', 'paperQuote', 'calloutFrame', 'hairlineFrame') else (
            30.0 if kind in ('image', 'icon') else (58.0 if kind == 'deviceMockup' else 68.0)
        )
        motion = l.get('motion', 'plain')
        if motion not in LAYER_MOTIONS:
            col.err('layers.motion', f'Unsupported motion {motion!r}', item_id=lid, index=idx)
            motion = 'plain'

        row: dict[str, Any] = {
            'id': lid,
            'type': kind,
            'name': str(l.get('name') or kind)[:100],
            'start': round(start, 4),
            'end': round(end, 4),
            'x': round(_check_num(col, l.get('x', 50.0), 0.0, 100.0, 'layers.x', item_id=lid, index=idx, default=50.0), 2),
            'y': round(_check_num(col, l.get('y', 50.0), 0.0, 100.0, 'layers.y', item_id=lid, index=idx, default=50.0), 2),
            'width': round(_check_num(col, l.get('width', default_width), 1.0, 100.0, 'layers.width', item_id=lid, index=idx, default=default_width), 2),
            'opacity': round(_check_num(col, l.get('opacity', 1.0), 0.0, 1.0, 'layers.opacity', item_id=lid, index=idx, default=1.0), 3),
            'rotation': round(_check_num(col, l.get('rotation', 0.0), -180.0, 180.0, 'layers.rotation', item_id=lid, index=idx, default=0.0), 2),
            'motion': motion,
            'enabled': _check_bool(col, l.get('enabled'), 'layers.enabled', True, item_id=lid, index=idx),
        }

        if 'height' in l and l['height'] is not None:
            row['height'] = round(_check_num(col, l['height'], 1.0, 100.0, 'layers.height', item_id=lid, index=idx), 2)
        if 'locked' in l:
            row['locked'] = _check_bool(col, l['locked'], 'layers.locked', False, item_id=lid, index=idx)
        if 'track' in l and l['track'] is not None:
            if l['track'] not in ('caption', 'title', 'card', 'depth'):
                col.err('layers.track', f'Unsupported track {l["track"]!r}', item_id=lid, index=idx)
            else:
                row['track'] = l['track']
        if 'bankMotion' in l and l['bankMotion'] is not None:
            row['bankMotion'] = str(l['bankMotion'])[:40]
        for dur_field in ('enterDuration', 'exitDuration'):
            if dur_field in l and l[dur_field] is not None:
                row[dur_field] = round(_check_num(col, l[dur_field], 0.0, 5.0, f'layers.{dur_field}', item_id=lid, index=idx), 4)
        if 'exitMotion' in l and l['exitMotion'] is not None:
            if l['exitMotion'] not in EXIT_MOTIONS:
                col.err('layers.exitMotion', f'Unsupported exitMotion {l["exitMotion"]!r}', item_id=lid, index=idx)
            else:
                row['exitMotion'] = l['exitMotion']
        if 'sourceMacroId' in l and l['sourceMacroId'] is not None:
            row['sourceMacroId'] = str(l['sourceMacroId'])[:64]

        # Rich styling fields (shared across text + structured cards)
        if 'font' in l or kind in ('text',) + STRUCTURED_LAYER_TYPES:
            default_font = (project or {}).get('typography', {}).get('font', 'Alexandria') if isinstance(project, dict) else 'Alexandria'
            if 'font' in l or kind == 'text':
                row['font'] = _check_font(col, l.get('font'), 'layers.font', default_font, item_id=lid, index=idx)
        if 'fontSize' in l or kind == 'text':
            row['fontSize'] = round(_check_num(col, l.get('fontSize', 64.0), 12.0, 320.0, 'layers.fontSize', item_id=lid, index=idx, default=64.0), 2)
        if 'fontWeight' in l and l['fontWeight'] is not None:
            row['fontWeight'] = int(round(_check_num(col, l['fontWeight'], 100, 900, 'layers.fontWeight', item_id=lid, index=idx)))
        if 'color' in l or kind == 'text':
            row['color'] = _check_color(col, l.get('color'), 'layers.color', '#F5F3EE', item_id=lid, index=idx)
        if 'accentColor' in l and l['accentColor'] is not None:
            row['accentColor'] = _check_color(col, l['accentColor'], 'layers.accentColor', '#D4A359', item_id=lid, index=idx)
        if 'lineHeight' in l and l['lineHeight'] is not None:
            row['lineHeight'] = round(_check_num(col, l['lineHeight'], 1.0, 2.2, 'layers.lineHeight', item_id=lid, index=idx), 3)
        elif kind in ('text',) + STRUCTURED_LAYER_TYPES:
            row['lineHeight'] = 1.42
        if 'textAlign' in l and l['textAlign'] is not None:
            if l['textAlign'] not in TEXT_ALIGNS:
                col.err('layers.textAlign', f'Unsupported textAlign {l["textAlign"]!r}', item_id=lid, index=idx)
            else:
                row['textAlign'] = l['textAlign']
        if 'dir' in l and l['dir'] is not None:
            if l['dir'] not in ('rtl', 'ltr', 'auto'):
                col.err('layers.dir', f'Invalid dir {l["dir"]!r}', item_id=lid, index=idx)
            else:
                row['dir'] = l['dir']
        if 'isolation' in l:
            row['isolation'] = _check_bool(col, l['isolation'], 'layers.isolation', True, item_id=lid, index=idx)
        elif kind in ('text',) + STRUCTURED_LAYER_TYPES:
            row['isolation'] = True

        if 'stroke' in l and l['stroke'] is not None:
            st = l['stroke']
            if not isinstance(st, dict):
                col.err('layers.stroke', 'stroke must be {color, width}', item_id=lid, index=idx)
            else:
                row['stroke'] = {
                    'color': _check_color(col, st.get('color'), 'layers.stroke.color', 'rgba(0,0,0,0.45)', item_id=lid, index=idx),
                    'width': round(_check_num(col, st.get('width', 1.0), 0.0, 24.0, 'layers.stroke.width', item_id=lid, index=idx, default=1.0), 2),
                }
        if 'shadow' in l and l['shadow'] is not None:
            sh = l['shadow']
            if isinstance(sh, str):
                if sh not in ('soft_ambient', 'physical_paper', 'none'):
                    col.err('layers.shadow', f'Unknown shadow preset {sh!r}', item_id=lid, index=idx)
                else:
                    row['shadow'] = sh
            elif isinstance(sh, dict):
                row['shadow'] = {
                    'color': _check_color(col, sh.get('color'), 'layers.shadow.color', 'rgba(0,0,0,0.35)', item_id=lid, index=idx),
                    'blur': round(_check_num(col, sh.get('blur', 16.0), 0.0, 120.0, 'layers.shadow.blur', item_id=lid, index=idx, default=16.0), 2),
                    'offsetX': round(_check_num(col, sh.get('offsetX', 0.0), -60.0, 60.0, 'layers.shadow.offsetX', item_id=lid, index=idx, default=0.0), 2),
                    'offsetY': round(_check_num(col, sh.get('offsetY', 8.0), -60.0, 60.0, 'layers.shadow.offsetY', item_id=lid, index=idx, default=8.0), 2),
                }
            else:
                col.err('layers.shadow', 'shadow must be a preset string or object', item_id=lid, index=idx)

        if 'glass' in l and l['glass'] is not None:
            gl = l['glass']
            if isinstance(gl, bool):
                row['glass'] = {'enabled': gl, 'blurPx': 18.0, 'tint': 'rgba(18,18,22,0.58)', 'borderColor': 'rgba(255,255,255,0.18)', 'borderWidth': 1.0, 'borderRadius': 20.0}
            elif isinstance(gl, dict):
                row['glass'] = {
                    'enabled': _check_bool(col, gl.get('enabled'), 'layers.glass.enabled', True, item_id=lid, index=idx),
                    'blurPx': round(_check_num(col, gl.get('blurPx', 18.0), 0.0, 64.0, 'layers.glass.blurPx', item_id=lid, index=idx, default=18.0), 1),
                    'tint': _check_color(col, gl.get('tint'), 'layers.glass.tint', 'rgba(18,18,22,0.58)', allow_transparent=True, item_id=lid, index=idx),
                    'borderColor': _check_color(col, gl.get('borderColor'), 'layers.glass.borderColor', 'rgba(255,255,255,0.18)', allow_transparent=True, item_id=lid, index=idx),
                    'borderWidth': round(_check_num(col, gl.get('borderWidth', 1.0), 0.0, 8.0, 'layers.glass.borderWidth', item_id=lid, index=idx, default=1.0), 2),
                    'borderRadius': round(_check_num(col, gl.get('borderRadius', 20.0), 0.0, 200.0, 'layers.glass.borderRadius', item_id=lid, index=idx, default=20.0), 1),
                }
            else:
                col.err('layers.glass', 'glass must be boolean or object', item_id=lid, index=idx)

        if 'background' in l and l['background'] is not None:
            bg = l['background']
            if isinstance(bg, str):
                row['background'] = _check_color(col, bg, 'layers.background', 'rgba(18,18,20,0.65)', allow_transparent=True, item_id=lid, index=idx)
            elif isinstance(bg, dict):
                row['background'] = {
                    'color': _check_color(col, bg.get('color'), 'layers.background.color', 'rgba(18,18,20,0.65)', allow_transparent=True, item_id=lid, index=idx),
                    'borderRadius': round(_check_num(col, bg.get('borderRadius', 16.0), 0.0, 200.0, 'layers.background.borderRadius', item_id=lid, index=idx, default=16.0), 1),
                    'borderColor': _check_color(col, bg.get('borderColor'), 'layers.background.borderColor', 'rgba(255,255,255,0.14)', allow_transparent=True, item_id=lid, index=idx),
                    'borderWidth': round(_check_num(col, bg.get('borderWidth', 1.0), 0.0, 8.0, 'layers.background.borderWidth', item_id=lid, index=idx, default=1.0), 2),
                }
            else:
                col.err('layers.background', 'background must be color string or object', item_id=lid, index=idx)

        if 'borderRadius' in l and l['borderRadius'] is not None:
            row['borderRadius'] = round(_check_num(col, l['borderRadius'], 0.0, 200.0, 'layers.borderRadius', item_id=lid, index=idx), 1)
        if 'padding' in l and l['padding'] is not None:
            row['padding'] = _validate_padding(col, l['padding'], 'layers.padding', lid, idx)
        if 'spring' in l and l['spring'] is not None:
            sp = l['spring']
            if isinstance(sp, str):
                if sp not in SPRING_PRESETS:
                    col.err('layers.spring', f'Unsupported spring preset {sp!r}', item_id=lid, index=idx)
                else:
                    row['spring'] = sp
            elif isinstance(sp, dict):
                row['spring'] = {
                    'omega': round(_check_num(col, sp.get('omega', 18.0), 4.0, 60.0, 'layers.spring.omega', item_id=lid, index=idx, default=18.0), 2),
                    'zeta': round(_check_num(col, sp.get('zeta', 0.85), 0.2, 2.0, 'layers.spring.zeta', item_id=lid, index=idx, default=0.85), 3),
                }
            else:
                col.err('layers.spring', 'spring must be preset string or {omega, zeta}', item_id=lid, index=idx)

        if 'directionalBlur' in l and l['directionalBlur'] is not None:
            db = l['directionalBlur']
            if isinstance(db, bool):
                row['directionalBlur'] = db
            else:
                row['directionalBlur'] = round(_check_num(col, db, 0.0, 1.0, 'layers.directionalBlur', item_id=lid, index=idx), 3)

        default_z = 'behind_subject' if kind in ('depthTitle', 'glassArch') else 'foreground'
        z_plane = l.get('zPlane', default_z)
        if z_plane not in Z_PLANES:
            col.err('layers.zPlane', f'Unsupported zPlane {z_plane!r}; expected {Z_PLANES}', item_id=lid, index=idx)
            z_plane = default_z
        if 'zPlane' in l or kind in ('depthTitle', 'glassArch'):
            row['zPlane'] = z_plane

        # Type-specific validation
        if kind == 'text':
            text = l.get('text', '')
            if not isinstance(text, str) or len(text) > 500:
                col.err('layers.text', 'Text layer content must be string (<=500 chars)', item_id=lid, index=idx)
                text = ''
            row['text'] = text
            row['bidiText'] = wrap_bidi_rtl(text)
            if 'karaoke' in l and l['karaoke'] is not None:
                tokens = l['karaoke']
                hl = _check_color(col, l.get('highlightColor', '#B8EBFF'), 'layers.highlightColor', '#B8EBFF', item_id=lid, index=idx)
                if not isinstance(tokens, list) or not (1 <= len(tokens) <= 6):
                    col.err('layers.karaoke', 'karaoke must contain 1..6 timed words', item_id=lid, index=idx)
                else:
                    norm_k = []
                    prev_t = start
                    for ki, tk in enumerate(tokens):
                        if not isinstance(tk, dict) or not {'text', 'start', 'end'}.issubset(tk):
                            col.err('layers.karaoke', 'Invalid karaoke token', item_id=lid, index=ki)
                            continue
                        w = str(tk['text']).strip()
                        a = _check_num(col, tk['start'], start - 0.01, end + 0.01, 'layers.karaoke.start', item_id=lid, index=ki)
                        b = _check_num(col, tk['end'], start - 0.01, end + 0.01, 'layers.karaoke.end', item_id=lid, index=ki)
                        if b <= a or a < prev_t - 0.02:
                            col.err('layers.karaoke', 'Karaoke tokens must be monotonically ordered', item_id=lid, index=ki)
                        prev_t = max(prev_t, b)
                        norm_k.append({'text': w, 'start': round(a, 4), 'end': round(b, 4)})
                    row['karaoke'] = norm_k
                    row['highlightColor'] = hl

        elif kind in ('image', 'icon'):
            asset = l.get('asset')
            if not isinstance(asset, str) or not asset.strip():
                col.err('layers.asset', f'{kind} layer requires asset id', item_id=lid, index=idx)
            elif known_overlay_assets is not None and asset not in known_overlay_assets:
                col.err('layers.asset', f'Overlay asset {asset!r} not linked to project', item_id=lid, index=idx)
            else:
                row['asset'] = asset

        elif kind == 'calloutFrame':
            kicker = str(l.get('kicker', '')).strip()[:80]
            title = str(l.get('title', '')).strip()[:160]
            subtitle = str(l.get('subtitle', '')).strip()[:200]
            text = str(l.get('text', '')).strip()[:300]
            bullets = l.get('bullets', [])
            if not isinstance(bullets, list):
                col.err('layers.bullets', 'calloutFrame.bullets must be a list of strings', item_id=lid, index=idx)
                bullets = []
            else:
                bullets = [str(b).strip()[:140] for b in bullets if str(b).strip()][:8]
            if not (title or text or bullets):
                col.err('layers.title', 'calloutFrame requires title, text, or bullets', item_id=lid, index=idx)
            frame_style = l.get('frameStyle', 'hairline')
            if frame_style not in CALLOUT_STYLES:
                col.err('layers.frameStyle', f'Unsupported calloutFrame.frameStyle {frame_style!r}', item_id=lid, index=idx)
                frame_style = 'hairline'
            row.update({
                'kicker': kicker,
                'bidiKicker': wrap_bidi_rtl(kicker),
                'title': title,
                'bidiTitle': wrap_bidi_rtl(title),
                'subtitle': subtitle,
                'text': text,
                'bidiText': wrap_bidi_rtl(text),
                'bullets': bullets,
                'bidiBullets': [wrap_bidi_rtl(b) for b in bullets],
                'frameStyle': frame_style,
            })

        elif kind == 'glassStat':
            val = l.get('value')
            to_val = l.get('toValue')
            if val is None and to_val is None:
                col.err('layers.value', 'glassStat requires value or toValue', item_id=lid, index=idx)
            label = str(l.get('label', '')).strip()[:140]
            val_str = str(val if val is not None else to_val).strip()[:40]
            row.update({
                'value': val_str,
                'bidiValue': wrap_bidi_rtl(val_str),
                'label': label,
                'bidiLabel': wrap_bidi_rtl(label),
                'tabularNums': _check_bool(col, l.get('tabularNums'), 'layers.tabularNums', True, item_id=lid, index=idx),
            })
            if 'delta' in l and l['delta'] is not None:
                row['delta'] = str(l['delta']).strip()[:32]
            if 'fromValue' in l and l['fromValue'] is not None:
                row['fromValue'] = _check_num(col, l['fromValue'], -1e9, 1e9, 'layers.fromValue', item_id=lid, index=idx)
            if to_val is not None:
                row['toValue'] = _check_num(col, to_val, -1e9, 1e9, 'layers.toValue', item_id=lid, index=idx)
            if 'unit' in l and l['unit'] is not None:
                row['unit'] = str(l['unit']).strip()[:16]

        elif kind == 'rtlChecklist':
            raw_items = l.get('items')
            if not isinstance(raw_items, list) or not raw_items:
                col.err('layers.items', 'rtlChecklist requires a non-empty items list', item_id=lid, index=idx)
                norm_items = []
            else:
                norm_items = []
                for ii, item in enumerate(raw_items[:8]):
                    if isinstance(item, str):
                        it_text = item.strip()[:140]
                        norm_items.append({'text': it_text, 'bidiText': wrap_bidi_rtl(it_text), 'checked': True})
                    elif isinstance(item, dict):
                        it_text = str(item.get('text', '')).strip()[:140]
                        if not it_text:
                            col.err('layers.items.text', 'Checklist item text cannot be empty', item_id=lid, index=ii)
                            continue
                        it_row: dict[str, Any] = {
                            'text': it_text,
                            'bidiText': wrap_bidi_rtl(it_text),
                            'checked': _check_bool(col, item.get('checked'), 'layers.items.checked', True, item_id=lid, index=ii),
                        }
                        if 'revealAt' in item and item['revealAt'] is not None:
                            it_row['revealAt'] = round(_check_num(col, item['revealAt'], 0.0, end - start + 0.05, 'layers.items.revealAt', item_id=lid, index=ii), 4)
                        norm_items.append(it_row)
                    else:
                        col.err('layers.items', 'Checklist item must be string or object', item_id=lid, index=ii)
            title = str(l.get('title', '')).strip()[:120]
            row.update({'title': title, 'bidiTitle': wrap_bidi_rtl(title), 'items': norm_items})

        elif kind == 'lowerThird':
            speaker = str(l.get('speakerName', l.get('text', ''))).strip()[:100]
            if not speaker:
                col.err('layers.speakerName', 'lowerThird requires speakerName', item_id=lid, index=idx)
            role = str(l.get('role', l.get('subtitle', ''))).strip()[:120]
            badge = l.get('badge', 'accent_bar')
            if badge not in LOWER_THIRD_BADGES:
                col.err('layers.badge', f'Unsupported lowerThird.badge {badge!r}', item_id=lid, index=idx)
                badge = 'accent_bar'
            align = l.get('align', 'right')
            if align not in ('right', 'left'):
                col.err('layers.align', f'Unsupported lowerThird.align {align!r}', item_id=lid, index=idx)
                align = 'right'
            row.update({
                'speakerName': speaker,
                'bidiSpeakerName': wrap_bidi_rtl(speaker),
                'role': role,
                'bidiRole': wrap_bidi_rtl(role),
                'badge': badge,
                'align': align,
            })

        elif kind == 'stackTag':
            raw_items = l.get('items')
            text = str(l.get('text', '')).strip()[:140]
            if raw_items is not None:
                if not isinstance(raw_items, list) or not raw_items:
                    col.err('layers.items', 'stackTag.items must be a non-empty list', item_id=lid, index=idx)
                    items = []
                else:
                    items = [str(x).strip()[:120] for x in raw_items if str(x).strip()][:8]
                row['items'] = items
                row['bidiItems'] = [wrap_bidi_rtl(x) for x in items]
            elif not text:
                col.err('layers.text', 'stackTag requires text or items[]', item_id=lid, index=idx)
            row['text'] = text
            row['bidiText'] = wrap_bidi_rtl(text)
            row['stackIndex'] = int(round(_check_num(col, l.get('stackIndex', 0), 0, 12, 'layers.stackIndex', item_id=lid, index=idx, default=0)))

        elif kind == 'progressBar':
            label = str(l.get('label', l.get('title', ''))).strip()[:120]
            val = _check_num(col, l.get('value', l.get('toValue', 100.0)), 0.0, 100.0, 'layers.value', item_id=lid, index=idx, default=100.0)
            from_v = _check_num(col, l.get('fromValue', 0.0), 0.0, 100.0, 'layers.fromValue', item_id=lid, index=idx, default=0.0)
            row.update({
                'label': label,
                'bidiLabel': wrap_bidi_rtl(label),
                'value': round(val, 2),
                'fromValue': round(from_v, 2),
                'toValue': round(_check_num(col, l.get('toValue', val), 0.0, 100.0, 'layers.toValue', item_id=lid, index=idx, default=val), 2),
                'unit': str(l.get('unit', '%')).strip()[:12],
                'tabularNums': True,
            })

        elif kind == 'depthTitle':
            text = str(l.get('text', l.get('headline', ''))).strip()[:120]
            if not text:
                col.err('layers.text', 'depthTitle requires text or headline', item_id=lid, index=idx)
            kicker = str(l.get('kicker', '')).strip()[:80]
            row.update({
                'text': text,
                'bidiText': wrap_bidi_rtl(text),
                'kicker': kicker,
                'bidiKicker': wrap_bidi_rtl(kicker),
                'accentDot': _check_bool(col, l.get('accentDot'), 'layers.accentDot', False, item_id=lid, index=idx),
                'zPlane': row.get('zPlane', 'behind_subject'),
            })
            if 'headGap' in l and l['headGap'] is not None:
                row['headGap'] = _check_bool(col, l.get('headGap'), 'layers.headGap', False, item_id=lid, index=idx)
            if 'headBox' in l and l['headBox'] is not None:
                hb = l['headBox']
                if not isinstance(hb, dict):
                    col.err('layers.headBox', 'depthTitle.headBox must be an object', item_id=lid, index=idx)
                else:
                    clean_hb: dict[str, Any] = {}
                    if 'detected' in hb:
                        clean_hb['detected'] = _check_bool(col, hb.get('detected'), 'layers.headBox.detected', True, item_id=lid, index=idx)
                    for k in ('cx', 'cy', 'width', 'height', 'w', 'h', 'left_x', 'right_x', 'top_y', 'bottom_y'):
                        if k in hb and hb[k] is not None:
                            clean_hb[k] = round(_check_num(col, hb[k], 0.0, 100.0, f'layers.headBox.{k}', item_id=lid, index=idx), 4)
                    if 'sample_count' in hb and hb['sample_count'] is not None:
                        clean_hb['sample_count'] = int(round(_check_num(col, hb['sample_count'], 0.0, 100000.0, 'layers.headBox.sample_count', item_id=lid, index=idx)))
                    row['headBox'] = clean_hb

        elif kind == 'hairlineFrame':
            kicker = str(l.get('kicker', '')).strip()[:80]
            headline = str(l.get('headline', l.get('title', l.get('text', '')))).strip()[:160]
            title = str(l.get('title', headline)).strip()[:160]
            subtitle = str(l.get('subtitle', '')).strip()[:200]
            text = str(l.get('text', '')).strip()[:300]
            if not (headline or title or text):
                col.err('layers.headline', 'hairlineFrame requires headline, title, or text', item_id=lid, index=idx)
            frame_style = l.get('frameStyle', 'hairline')
            if frame_style not in CALLOUT_STYLES:
                col.err('layers.frameStyle', f'Unsupported hairlineFrame.frameStyle {frame_style!r}', item_id=lid, index=idx)
                frame_style = 'hairline'
            line_w = _check_num(col, l.get('lineWidth', l.get('borderWidth', 1.0)), 0.5, 6.0, 'layers.lineWidth', item_id=lid, index=idx, default=1.0)
            row.update({
                'kicker': kicker,
                'bidiKicker': wrap_bidi_rtl(kicker),
                'headline': headline,
                'bidiHeadline': wrap_bidi_rtl(headline),
                'title': title,
                'bidiTitle': wrap_bidi_rtl(title),
                'subtitle': subtitle,
                'bidiSubtitle': wrap_bidi_rtl(subtitle),
                'text': text,
                'bidiText': wrap_bidi_rtl(text),
                'frameStyle': frame_style,
                'cornerTicks': _check_bool(col, l.get('cornerTicks'), 'layers.cornerTicks', True, item_id=lid, index=idx),
                'lineWidth': round(line_w, 2),
                'borderColor': _check_color(col, l.get('borderColor'), 'layers.borderColor', 'rgba(245,243,238,0.34)', allow_transparent=True, item_id=lid, index=idx),
            })

        elif kind == 'deviceMockup':
            device = str(l.get('device', l.get('deviceType', 'phone'))).strip().lower()
            if device not in ('phone', 'laptop'):
                col.err('layers.device', f'Unsupported deviceMockup.device {device!r}; expected "phone" or "laptop"', item_id=lid, index=idx)
                device = 'phone'
            image_path = l.get('imagePath')
            if image_path is not None:
                if not isinstance(image_path, str) or len(image_path) > 500:
                    col.err('layers.imagePath', 'deviceMockup.imagePath must be a string (<=500 chars)', item_id=lid, index=idx)
                    image_path = None
                else:
                    image_path = image_path.strip() or None
            asset_id = l.get('asset')
            if asset_id is not None:
                if not isinstance(asset_id, str) or not asset_id.strip():
                    col.err('layers.asset', 'Invalid deviceMockup.asset', item_id=lid, index=idx)
                    asset_id = None
                elif known_overlay_assets is not None and asset_id not in known_overlay_assets:
                    col.err('layers.asset', f'Overlay asset {asset_id!r} not linked to project', item_id=lid, index=idx)
            kicker = str(l.get('kicker', '')).strip()[:80]
            headline = str(l.get('headline', l.get('title', ''))).strip()[:140]
            title = str(l.get('title', headline)).strip()[:140]
            subtitle = str(l.get('subtitle', '')).strip()[:180]
            val = l.get('value', l.get('metric'))
            val_str = str(val).strip()[:40] if val is not None else ''
            label = str(l.get('label', '')).strip()[:140]
            if not (image_path or asset_id or title or headline or val_str or label):
                col.err('layers.title', 'deviceMockup requires imagePath, asset, title/headline, or value/label', item_id=lid, index=idx)
            theme = str(l.get('theme', 'auto')).strip().lower()
            if theme not in ('dark', 'light', 'auto'):
                col.err('layers.theme', f'Unsupported deviceMockup.theme {theme!r}', item_id=lid, index=idx)
                theme = 'auto'
            rot_y = _check_num(col, l.get('rotateY', l.get('tiltY', -14.0)), -45.0, 45.0, 'layers.rotateY', item_id=lid, index=idx, default=-14.0)
            rot_x = _check_num(col, l.get('rotateX', l.get('tiltX', 6.0)), -45.0, 45.0, 'layers.rotateX', item_id=lid, index=idx, default=6.0)
            persp = _check_num(col, l.get('perspective', 1100.0), 400.0, 2400.0, 'layers.perspective', item_id=lid, index=idx, default=1100.0)
            sheen_val = l.get('sheen') if 'sheen' in l else l.get('glare')
            row.update({
                'device': device,
                'kicker': kicker,
                'bidiKicker': wrap_bidi_rtl(kicker),
                'headline': headline,
                'bidiHeadline': wrap_bidi_rtl(headline),
                'title': title,
                'bidiTitle': wrap_bidi_rtl(title),
                'subtitle': subtitle,
                'bidiSubtitle': wrap_bidi_rtl(subtitle),
                'value': val_str,
                'bidiValue': wrap_bidi_rtl(val_str),
                'label': label,
                'bidiLabel': wrap_bidi_rtl(label),
                'rotateY': round(rot_y, 2),
                'rotateX': round(rot_x, 2),
                'perspective': round(persp, 1),
                'theme': theme,
                'sheen': _check_bool(col, sheen_val, 'layers.sheen', True, item_id=lid, index=idx),
            })
            if image_path:
                row['imagePath'] = image_path
            if asset_id:
                row['asset'] = asset_id
            if 'delta' in l and l['delta'] is not None:
                row['delta'] = str(l['delta']).strip()[:32]
            if 'unit' in l and l['unit'] is not None:
                row['unit'] = str(l['unit']).strip()[:16]
            if isinstance(l.get('items'), list):
                dm_items = [str(x).strip()[:120] for x in l['items'] if str(x).strip()][:6]
                row['items'] = dm_items
                row['bidiItems'] = [wrap_bidi_rtl(x) for x in dm_items]

        elif kind == 'glassArch':
            headline = str(l.get('headline', l.get('text', ''))).strip()[:120]
            kicker = str(l.get('kicker', '')).strip()[:80]
            row.update({
                'headline': headline,
                'bidiHeadline': wrap_bidi_rtl(headline),
                'kicker': kicker,
                'bidiKicker': wrap_bidi_rtl(kicker),
                'badge': str(l.get('badge', '')).strip()[:40],
                'archRadius': round(_check_num(col, l.get('archRadius', 48.0), 8.0, 200.0, 'layers.archRadius', item_id=lid, index=idx, default=48.0), 1),
                'edgeGlow': _check_bool(col, l.get('edgeGlow'), 'layers.edgeGlow', True, item_id=lid, index=idx),
                'borderColor': _check_color(col, l.get('borderColor'), 'layers.borderColor', 'rgba(255,255,255,0.22)', allow_transparent=True, item_id=lid, index=idx),
                'zPlane': row.get('zPlane', 'behind_subject'),
            })

        elif kind == 'paperQuote':
            text = str(l.get('text', '')).strip()[:320]
            if not text:
                col.err('layers.text', 'paperQuote requires non-empty text', item_id=lid, index=idx)
            attribution = str(l.get('attribution', '')).strip()[:100]
            kicker = str(l.get('kicker', '')).strip()[:80]
            row.update({
                'text': text,
                'bidiText': wrap_bidi_rtl(text),
                'attribution': attribution,
                'bidiAttribution': wrap_bidi_rtl(attribution),
                'kicker': kicker,
                'bidiKicker': wrap_bidi_rtl(kicker),
                'paperTone': _check_color(col, l.get('paperTone'), 'layers.paperTone', '#F4EFE6', item_id=lid, index=idx),
            })

        elif kind == 'chatMessage':
            raw_msgs = l.get('messages')
            if not isinstance(raw_msgs, list) or not raw_msgs:
                col.err('layers.messages', 'chatMessage requires non-empty messages list (1..4)', item_id=lid, index=idx)
                norm_msgs = []
            else:
                norm_msgs = []
                for mi, m in enumerate(raw_msgs[:4]):
                    if isinstance(m, str):
                        txt = m.strip()[:220]
                        if txt:
                            norm_msgs.append({'sender': 'them' if mi % 2 == 0 else 'me', 'text': txt, 'bidiText': wrap_bidi_rtl(txt), 'time': '', 'status': 'read' if mi % 2 else 'none'})
                    elif isinstance(m, dict):
                        txt = str(m.get('text', '')).strip()[:220]
                        if not txt:
                            col.err('layers.messages', 'chatMessage item requires non-empty text', item_id=lid, index=mi)
                            continue
                        sender = str(m.get('sender', 'them')).strip().lower()
                        if sender not in ('them', 'me'):
                            sender = 'them'
                        status = str(m.get('status', 'read' if sender == 'me' else 'none')).strip().lower()
                        if status not in ('read', 'sent', 'none'):
                            status = 'none'
                        norm_msgs.append({
                            'sender': sender,
                            'text': txt,
                            'bidiText': wrap_bidi_rtl(txt),
                            'time': str(m.get('time', '')).strip()[:20],
                            'status': status,
                        })
                    else:
                        col.err('layers.messages', 'chatMessage item must be object or string', item_id=lid, index=mi)
            header = str(l.get('header', l.get('title', ''))).strip()[:60]
            subtitle = str(l.get('subtitle', '')).strip()[:60]
            theme = str(l.get('theme', 'dark')).strip().lower()
            if theme not in ('dark', 'light'):
                theme = 'dark'
            row.update({
                'header': header,
                'bidiHeader': wrap_bidi_rtl(header),
                'subtitle': subtitle,
                'bidiSubtitle': wrap_bidi_rtl(subtitle),
                'theme': theme,
                'messages': norm_msgs,
            })

        elif kind == 'dataChart':
            raw_bars = l.get('bars') if 'bars' in l else l.get('items')
            if not isinstance(raw_bars, list) or len(raw_bars) < 2:
                col.err('layers.bars', 'dataChart requires bars list with 2..5 items', item_id=lid, index=idx)
                norm_bars = []
            else:
                norm_bars = []
                for bi, b in enumerate(raw_bars[:5]):
                    if not isinstance(b, dict):
                        col.err('layers.bars', 'dataChart bar must be an object with label and value', item_id=lid, index=bi)
                        continue
                    lbl = str(b.get('label', b.get('text', ''))).strip()[:60]
                    val = _check_num(col, b.get('value', 0.0), -1e9, 1e9, 'layers.bars.value', item_id=lid, index=bi, default=0.0)
                    unit = str(b.get('unit', '')).strip()[:16]
                    disp = str(b.get('displayValue', '')).strip()[:32]
                    if not disp:
                        disp = f'{val:g}{unit}'
                    norm_bars.append({
                        'label': lbl,
                        'bidiLabel': wrap_bidi_rtl(lbl),
                        'value': round(float(val), 4),
                        'unit': unit,
                        'displayValue': disp,
                        'highlight': bool(b.get('highlight', False)),
                    })
                if norm_bars and not any(b['highlight'] for b in norm_bars):
                    peak_idx = max(range(len(norm_bars)), key=lambda i: abs(norm_bars[i]['value']))
                    norm_bars[peak_idx]['highlight'] = True
            kicker = str(l.get('kicker', '')).strip()[:60]
            title = str(l.get('title', l.get('headline', ''))).strip()[:120]
            footnote = str(l.get('footnote', l.get('subtitle', ''))).strip()[:120]
            max_val = l.get('maxValue')
            if max_val is not None:
                max_val = round(_check_num(col, max_val, 0.001, 1e9, 'layers.maxValue', item_id=lid, index=idx, default=100.0), 4)
            else:
                peak_v = max([abs(b['value']) for b in norm_bars] or [1.0])
                all_pct = bool(norm_bars) and all(b['unit'] == '%' for b in norm_bars) and peak_v <= 100.0
                max_val = 100.0 if all_pct else round(peak_v, 4)
            row.update({
                'kicker': kicker,
                'bidiKicker': wrap_bidi_rtl(kicker),
                'title': title,
                'bidiTitle': wrap_bidi_rtl(title),
                'footnote': footnote,
                'bidiFootnote': wrap_bidi_rtl(footnote),
                'maxValue': max_val,
                'bars': norm_bars,
            })

        out.append(row)
    return out


def _validate_audio_tracks(col: _Collector, raw: Any) -> dict[str, Any]:
    if raw is None:
        return {'voiceover': None, 'music': None, 'sfx': [], 'targetLufs': -14.0}
    if not isinstance(raw, dict):
        col.err('audio_tracks', 'audio_tracks must be an object')
        return {'voiceover': None, 'music': None, 'sfx': [], 'targetLufs': -14.0}

    out: dict[str, Any] = {
        'voiceover': None,
        'music': None,
        'sfx': [],
        'targetLufs': round(_check_num(col, raw.get('targetLufs', -14.0), -24.0, -8.0, 'audio_tracks.targetLufs', default=-14.0), 1),
    }

    vo = raw.get('voiceover')
    if vo is not None:
        if not isinstance(vo, dict):
            col.err('audio_tracks.voiceover', 'voiceover must be an object')
        else:
            vo_row = copy.deepcopy(vo)
            vo_row['enabled'] = _check_bool(col, vo.get('enabled'), 'audio_tracks.voiceover.enabled', True)
            if 'volumeDb' in vo and vo['volumeDb'] is not None:
                vo_row['volumeDb'] = round(_check_num(col, vo['volumeDb'], -48.0, 12.0, 'audio_tracks.voiceover.volumeDb'), 2)
            if 'gain' in vo and vo['gain'] is not None:
                vo_row['gain'] = round(_check_num(col, vo['gain'], 0.0, 2.0, 'audio_tracks.voiceover.gain'), 3)
            if 'offset' in vo and vo['offset'] is not None:
                vo_row['offset'] = round(_check_num(col, vo['offset'], 0.0, 86400.0, 'audio_tracks.voiceover.offset'), 4)
            out['voiceover'] = vo_row

    music = raw.get('music')
    if music is not None:
        if not isinstance(music, dict):
            col.err('audio_tracks.music', 'music must be an object')
        else:
            m_row: dict[str, Any] = {
                'enabled': _check_bool(col, music.get('enabled'), 'audio_tracks.music.enabled', True),
                'path': str(music.get('path', '')).strip() or None,
                'asset': str(music.get('asset', '')).strip() or None,
                'volumeDb': round(_check_num(col, music.get('volumeDb', -14.0), -48.0, 6.0, 'audio_tracks.music.volumeDb', default=-14.0), 2),
                'duckDb': round(_check_num(col, music.get('duckDb', -16.0), -36.0, 0.0, 'audio_tracks.music.duckDb', default=-16.0), 2),
                'fadeIn': round(_check_num(col, music.get('fadeIn', 0.6), 0.0, 10.0, 'audio_tracks.music.fadeIn', default=0.6), 3),
                'fadeOut': round(_check_num(col, music.get('fadeOut', 1.2), 0.0, 10.0, 'audio_tracks.music.fadeOut', default=1.2), 3),
                'startOffset': round(_check_num(col, music.get('startOffset', 0.0), 0.0, 3600.0, 'audio_tracks.music.startOffset', default=0.0), 3),
            }
            if 'sourceMacroId' in music and music['sourceMacroId'] is not None:
                m_row['sourceMacroId'] = str(music['sourceMacroId'])[:64]
            out['music'] = m_row

    raw_sfx = raw.get('sfx', [])
    if not isinstance(raw_sfx, list):
        col.err('audio_tracks.sfx', 'sfx must be a list')
        raw_sfx = []
    elif len(raw_sfx) > MAX_SFX_ITEMS:
        col.err('audio_tracks.sfx', f'sfx exceeds maximum {MAX_SFX_ITEMS} events')

    seen_sfx: set[str] = set()
    for idx, s in enumerate(raw_sfx):
        if not isinstance(s, dict):
            col.err('audio_tracks.sfx', 'SFX entry must be an object', index=idx)
            continue
        sid = str(s.get('id') or f'sfx_{idx + 1:03d}')
        if not _SAFE_ID_RE.fullmatch(sid) or sid in seen_sfx:
            col.err('audio_tracks.sfx.id', f'Invalid or duplicate SFX id {sid!r}', item_id=sid, index=idx)
            continue
        seen_sfx.add(sid)

        preset = s.get('preset')
        path = s.get('path')
        if not preset and not path:
            col.err('audio_tracks.sfx.preset', 'SFX requires preset or path', item_id=sid, index=idx)
            continue
        if preset is not None and (not isinstance(preset, str) or len(preset) > 80):
            col.err('audio_tracks.sfx.preset', 'Invalid SFX preset name', item_id=sid, index=idx)

        at = _check_num(col, s.get('at', 0.0), 0.0, 86400.0, 'audio_tracks.sfx.at', item_id=sid, index=idx)
        vol = _check_num(col, s.get('volumeDb', -20.0), -40.0, 0.0, 'audio_tracks.sfx.volumeDb', item_id=sid, index=idx, default=-20.0)
        if vol > -18.0:
            col.warn('audio_tracks.sfx.volumeDb', f'SFX volumeDb={vol} exceeds restrained range [-24..-18 dBFS]', item_id=sid, index=idx)
        jitter = _check_num(col, s.get('pitchJitter', 0.04), 0.0, 0.15, 'audio_tracks.sfx.pitchJitter', item_id=sid, index=idx, default=0.04)

        s_row: dict[str, Any] = {
            'id': sid,
            'preset': str(preset).strip() if preset else None,
            'path': str(path).strip() if path else None,
            'at': round(at, 4),
            'volumeDb': round(vol, 2),
            'pitchJitter': round(jitter, 4),
        }
        if 'sourceMacroId' in s and s['sourceMacroId'] is not None:
            s_row['sourceMacroId'] = str(s['sourceMacroId'])[:64]
        out['sfx'].append(s_row)

    if 'autoVelocitySfx' in raw and raw['autoVelocitySfx'] is not None:
        out['autoVelocitySfx'] = _check_bool(col, raw.get('autoVelocitySfx'), 'audio_tracks.autoVelocitySfx', False)

    return out


def _validate_film_finish(col: _Collector, raw: Any) -> dict[str, Any]:
    if raw is None:
        return {
            'grainOpacity': 0.0,
            'halationOpacity': 0.0,
            'vignetteStrength': 0.0,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.35,
        }
    if not isinstance(raw, dict):
        col.err('film_finish', 'film_finish must be an object')
        return {'grainOpacity': 0.0, 'halationOpacity': 0.0, 'vignetteStrength': 0.0, 'matchWhiteBalance': True, 'matchBlackFloor': True, 'lutPath': None, 'lutStrength': 0.35}
    lut_path = raw.get('lutPath')
    if lut_path is not None and (not isinstance(lut_path, str) or len(lut_path) > 400):
        col.err('film_finish.lutPath', 'Invalid lutPath')
        lut_path = None
    return {
        'grainOpacity': round(_check_num(col, raw.get('grainOpacity', 0.16), 0.0, 0.6, 'film_finish.grainOpacity', default=0.16), 3),
        'halationOpacity': round(_check_num(col, raw.get('halationOpacity', 0.14), 0.0, 0.6, 'film_finish.halationOpacity', default=0.14), 3),
        'vignetteStrength': round(_check_num(col, raw.get('vignetteStrength', 0.20), 0.0, 0.8, 'film_finish.vignetteStrength', default=0.20), 3),
        'matchWhiteBalance': _check_bool(col, raw.get('matchWhiteBalance'), 'film_finish.matchWhiteBalance', True),
        'matchBlackFloor': _check_bool(col, raw.get('matchBlackFloor'), 'film_finish.matchBlackFloor', True),
        'lutPath': lut_path.strip() if isinstance(lut_path, str) and lut_path.strip() else None,
        'lutStrength': round(_check_num(col, raw.get('lutStrength', 0.35), 0.0, 1.0, 'film_finish.lutStrength', default=0.35), 3),
    }


def check_work_v2(
    work: dict[str, Any],
    project: dict[str, Any] | None = None,
    *,
    clamp_safe_zone: bool = True,
) -> dict[str, Any]:
    """Dry-run validate & normalize a v1 or v2 work dict without raising."""
    col = _Collector()
    if not isinstance(work, dict):
        col.err('', 'Work payload must be an object')
        return {'ok': False, 'errors': col.errors, 'warnings': col.warnings, 'normalized': None}

    normalized = copy.deepcopy(work)
    normalized['schema_version'] = work.get('schema_version') or SCHEMA_VERSION

    ratio = work.get('ratio', '9:16')
    if ratio not in ('9:16', '16:9'):
        col.err('ratio', f'Unsupported aspect ratio {ratio!r}; expected "9:16" or "16:9"')
    else:
        normalized['ratio'] = ratio

    if 'renderer' in work and work['renderer'] is not None:
        if work['renderer'] not in ('basic', 'hyperframes', 'remotion', 'hybrid'):
            col.err('renderer', f'Unsupported renderer {work["renderer"]!r}')

    normalized['timeline'] = _validate_timeline(col, work.get('timeline', []), project=project)
    normalized['layers'] = _validate_layers(col, work.get('layers', []), project=project)

    if 'v2_clips' in work:
        normalized['v2_clips'] = _validate_v2_clips(col, work.get('v2_clips'), project=project)
    if 'caption_track' in work:
        normalized['caption_track'] = _validate_caption_track(col, work.get('caption_track'), clamp_safe_zone=clamp_safe_zone)
    if 'audio_tracks' in work:
        normalized['audio_tracks'] = _validate_audio_tracks(col, work.get('audio_tracks'))
    if 'film_finish' in work:
        normalized['film_finish'] = _validate_film_finish(col, work.get('film_finish'))
    if 'autoVelocitySfx' in work and work['autoVelocitySfx'] is not None:
        normalized['autoVelocitySfx'] = _check_bool(col, work.get('autoVelocitySfx'), 'autoVelocitySfx', False)

    # Preserve all 4 optimistic conflict tokens verbatim whenever present
    for token_key in CONFLICT_TOKEN_KEYS:
        if token_key in work:
            normalized[token_key] = copy.deepcopy(work[token_key])

    return {
        'ok': not col.errors,
        'errors': col.errors,
        'warnings': col.warnings,
        'normalized': normalized if not col.errors else None,
    }


def validate_work_v2(
    work: dict[str, Any],
    project: dict[str, Any] | None = None,
    *,
    clamp_safe_zone: bool = True,
) -> dict[str, Any]:
    """Validate and normalize a v1 or v2 work dict; raises ValidationError on error."""
    result = check_work_v2(work, project=project, clamp_safe_zone=clamp_safe_zone)
    if not result['ok']:
        raise ValidationError(result['errors'][0]['message'], errors=result['errors'])
    return result['normalized']


def validate_caption_track(raw: Any, *, clamp_safe_zone: bool = True) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Validate a standalone caption_track; returns (normalized, warnings) or raises ValidationError."""
    col = _Collector()
    norm = _validate_caption_track(col, raw, clamp_safe_zone=clamp_safe_zone)
    col.raise_if_errors()
    return norm, col.warnings


def validate_layers_v2(
    raw_layers: Any,
    project: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate standalone v2 layers; returns (normalized, warnings) or raises ValidationError."""
    col = _Collector()
    norm = _validate_layers(col, raw_layers, project=project)
    col.raise_if_errors()
    return norm, col.warnings


def validate_timeline_v2(
    raw_timeline: Any,
    project: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate standalone v2 clip timeline; returns (normalized, warnings) or raises ValidationError."""
    col = _Collector()
    norm = _validate_timeline(col, raw_timeline, project=project)
    col.raise_if_errors()
    return norm, col.warnings


def new_layer_id() -> str:
    """Generate a compact hex ID compatible with both v1 (layers.py) and v2 schemas."""
    return uuid.uuid4().hex[:12]
