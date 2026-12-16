"""Tier-3 Deterministic AI Style Compiler (<50ms) for Sadeq Studio.

Compiles compact `sadeq.edit_spec.v1` JSON beat sheets + a verified Style Pack
+ Project Memory + local aligned transcripts + media analysis into a standard,
100% manually editable Timeline v2 work dict.

Core guarantees (AGENTS.md & Verification Review):
- Deterministic pure Python (<50ms, zero external network/LLM calls).
- Strictly grounds captions in aligned_transcripts (never fabricates speech).
- Arabic 2-4 word syntactic chunking (never strands prepositions or splits الـ).
- "One Loud Word" emphasis using emphasis_words + acoustic prosody.
- Chest safe zone y=56..70% and x<85%; face-box avoidance layout solver.
- Silence clamping to 180-240ms (preserving natural micro-breaths, never 0ms).
- Anti-fatigue pacing guardrails (card cooldowns, breathing valleys, zoom cap).
- Preserves manual `locked: true` layers & all 4 optimistic conflict tokens.
- Surgical single-beat patching via `patch_beat()` without full rewrites.
"""
from __future__ import annotations

import copy
import hashlib
import math
import re
import time
import unicodedata
from pathlib import Path
from typing import Any

import style_packs
import timeline_v2 as tv2
import typography

EDIT_SPEC_VERSION = 'sadeq.edit_spec.v1'

SUPPORTED_MACROS = (
    'depth_hook_title',
    'camera_punch_in',
    'glass_stat_card',
    'editorial_callout',
    'hairline_frame',
    'device_mockup',
    'rtl_checklist',
    'lower_third',
    'stack_tags',
    'paper_quote',
    'glass_arch',
    'chat_message',
    'data_chart',
    'pip_mode',
    'music',
    'voiceover',
)

FOREGROUND_CARD_MACROS = {
    'glass_stat_card',
    'editorial_callout',
    'hairline_frame',
    'device_mockup',
    'rtl_checklist',
    'stack_tags',
    'paper_quote',
    'lower_third',
    'chat_message',
    'data_chart',
}

# Bound Arabic prepositions, conjunctions, demonstratives & particles that must
# NEVER be stranded alone at the end of a caption chunk.
ARABIC_NO_STRAND_END = {
    'في', 'على', 'من', 'الى', 'إلى', 'عن', 'مع', 'بين', 'عند', 'حتى',
    'منذ', 'خلال', 'قبل', 'بعد', 'فوق', 'تحت', 'حول', 'ضد', 'نحو', 'لدى',
    'مثل', 'كل', 'بعض', 'غير', 'بدون', 'و', 'او', 'أو', 'ثم', 'بل', 'لكن',
    'لا', 'ما', 'مو', 'مش', 'لم', 'لن', 'ان', 'إن', 'أن', 'لان', 'لأن',
    'اذا', 'إذا', 'لو', 'هل', 'هذا', 'هذه', 'هذي', 'هاي', 'هذول', 'ذلك',
    'تلك', 'اللي', 'الي', 'الذي', 'التي', 'اكثر', 'أكثر', 'اكبر', 'أكبر',
    'افضل', 'أفضل', 'بس', 'يعني', 'شنو', 'ليش', 'شلون', 'ال', 'الـ',
}

ARABIC_STOP_WORDS = ARABIC_NO_STRAND_END | {
    'هو', 'هي', 'هم', 'انت', 'أنت', 'اني', 'أني', 'انا', 'أنا', 'احنا', 'نحن',
    'كان', 'چان', 'يكون', 'راح', 'هسة', 'هسه', 'جدا', 'جداً', 'فقط', 'بعدين',
    'the', 'a', 'an', 'of', 'to', 'in', 'on', 'at', 'for', 'and', 'or', 'is', 'are', 'it', 'that', 'this',
}

_ARABIC_DIACRITICS_RE = re.compile(r'[\u064b-\u065f\u0670\u0640]')
_NUMERIC_TOKEN_RE = re.compile(r'^[+\-$€£¥]?\d+(?:[.,:/-]\d+)*(?:%|[$€£¥×kKmMbB])?$')
_SENTENCE_END_RE = re.compile(r'[.!؟?؛،,]$')


def _norm_word(word: str) -> str:
    s = unicodedata.normalize('NFKC', str(word or '')).casefold().strip()
    s = _ARABIC_DIACRITICS_RE.sub('', s)
    s = s.translate(str.maketrans('أإآىة', 'ااايه'))
    s = re.sub(r'^[^\w\u0600-\u06FF%$€£¥+\-]+|[^\w\u0600-\u06FF%$€£¥+\-]+$', '', s)
    return s


_NO_STRAND_END_NORM = {_norm_word(w) for w in ARABIC_NO_STRAND_END}
_STOP_WORDS_NORM = {_norm_word(w) for w in ARABIC_STOP_WORDS}


def _stable_id(prefix: str, seed: str) -> str:
    digest = hashlib.sha256(f'{prefix}|{seed}'.encode('utf-8')).hexdigest()[:12]
    return digest


def _is_finite_num(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _normalize_face_box(raw: Any) -> dict[str, float]:
    """Normalize face_box from either 0..1 or 0..100 coordinates into {cx, cy, w, h} %."""
    default = {'cx': 50.0, 'cy': 32.0, 'w': 32.0, 'h': 28.0}
    if not isinstance(raw, dict):
        return default
    if 'face_box' in raw and isinstance(raw['face_box'], dict):
        raw = raw['face_box']

    if {'cx', 'cy', 'w', 'h'}.issubset(raw):
        cx, cy, w, h = float(raw['cx']), float(raw['cy']), float(raw['w']), float(raw['h'])
    elif {'x', 'y', 'width', 'height'}.issubset(raw):
        x, y, w, h = float(raw['x']), float(raw['y']), float(raw['width']), float(raw['height'])
        cx, cy = x + w / 2.0, y + h / 2.0
    elif {'x', 'y', 'w', 'h'}.issubset(raw):
        x, y, w, h = float(raw['x']), float(raw['y']), float(raw['w']), float(raw['h'])
        cx, cy = x + w / 2.0, y + h / 2.0
    else:
        return default

    # Auto-scale 0..1 normalized coordinates into 0..100%
    if max(abs(cx), abs(cy), abs(w), abs(h)) <= 1.05:
        cx, cy, w, h = cx * 100.0, cy * 100.0, w * 100.0, h * 100.0

    return {
        'cx': max(0.0, min(100.0, cx)),
        'cy': max(0.0, min(100.0, cy)),
        'w': max(5.0, min(90.0, w)),
        'h': max(5.0, min(90.0, h)),
    }


def _rect_from_center(cx: float, cy: float, w: float, h: float) -> tuple[float, float, float, float]:
    return (cx - w / 2.0, cy - h / 2.0, cx + w / 2.0, cy + h / 2.0)


def _overlap_area(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ix0 = max(a[0], b[0])
    iy0 = max(a[1], b[1])
    ix1 = min(a[2], b[2])
    iy1 = min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    return (ix1 - ix0) * (iy1 - iy0)


def _extract_transcript_words(aligned_transcripts: dict[str, Any] | None, asset_id: str) -> list[dict[str, Any]]:
    """Extract normalized word records from any Sadeq Studio transcript cache shape."""
    if not isinstance(aligned_transcripts, dict) or asset_id not in aligned_transcripts:
        return []
    entry = aligned_transcripts[asset_id]
    if entry is None:
        return []
    if isinstance(entry, list):
        raw_words = entry
    elif isinstance(entry, dict):
        if isinstance(entry.get('transcript'), dict):
            entry = entry['transcript']
        if isinstance(entry.get('words'), list) and entry['words']:
            raw_words = entry['words']
        else:
            raw_words = []
            for seg in entry.get('segments', []):
                if isinstance(seg, dict) and isinstance(seg.get('words'), list):
                    raw_words.extend(seg['words'])
    else:
        return []

    words: list[dict[str, Any]] = []
    for w in raw_words:
        if not isinstance(w, dict):
            continue
        text = str(w.get('text', w.get('word', ''))).strip()
        if not text:
            continue
        if not (_is_finite_num(w.get('start')) and _is_finite_num(w.get('end'))):
            continue
        s, e = float(w['start']), float(w['end'])
        if e <= s:
            continue
        row: dict[str, Any] = {
            'text': text,
            'start': s,
            'end': e,
            'emphasis_score': float(w.get('emphasis', w.get('prosody_score', 0.0))) if _is_finite_num(w.get('emphasis', w.get('prosody_score'))) else 0.0,
        }
        if 'confidence' in w and _is_finite_num(w['confidence']):
            row['confidence'] = float(w['confidence'])
        if 'needs_review' in w:
            row['needs_review'] = bool(w['needs_review'])
        words.append(row)

    words.sort(key=lambda item: (item['start'], item['end']))
    return words


def _merge_detached_arabic_article(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Repair rare ASR quirk where standalone 'ال' was split from its following noun without inventing text."""
    if len(words) < 2:
        return words
    merged: list[dict[str, Any]] = []
    i = 0
    while i < len(words):
        cur = words[i]
        if cur['text'] in ('ال', 'الـ') and i + 1 < len(words):
            nxt = words[i + 1]
            # Only glue if immediately adjacent (< 0.12s) and next word is Arabic
            if nxt['start'] - cur['end'] <= 0.12 and re.search(r'[\u0600-\u06FF]', nxt['text']):
                glued = copy.deepcopy(nxt)
                glued['text'] = 'ال' + nxt['text']
                glued['start'] = cur['start']
                glued['emphasis_score'] = max(cur.get('emphasis_score', 0.0), nxt.get('emphasis_score', 0.0))
                merged.append(glued)
                i += 2
                continue
        merged.append(cur)
        i += 1
    return merged


def _chunk_arabic_words(
    words: list[dict[str, Any]],
    *,
    max_words: int = 3,
    max_chars: int = 28,
) -> list[list[dict[str, Any]]]:
    """Chunk aligned words into natural 2-4 word bursts without stranding prepositions."""
    if not words:
        return []
    words = _merge_detached_arabic_article(words)
    max_words = max(2, min(4, int(max_words)))

    # Step 1: Split into hard clause runs at long pauses (>=0.38s), clip changes, or sentence punctuation.
    clauses: list[list[dict[str, Any]]] = []
    cur_clause: list[dict[str, Any]] = []
    for w in words:
        if cur_clause:
            prev = cur_clause[-1]
            gap = w['start'] - prev['end']
            clip_changed = w.get('_clip_idx') != prev.get('_clip_idx')
            punct_break = bool(_SENTENCE_END_RE.search(prev['text']))
            if clip_changed or gap >= 0.38 or punct_break:
                clauses.append(cur_clause)
                cur_clause = []
        cur_clause.append(w)
    if cur_clause:
        clauses.append(cur_clause)

    # Step 2: Slice each clause into natural 2..4 word bursts obeying preposition & char rules.
    chunks: list[list[dict[str, Any]]] = []
    for clause in clauses:
        i = 0
        n = len(clause)
        while i < n:
            # Start with up to max_words within char limit
            take = 1
            chars = len(clause[i]['text'])
            while take < max_words and i + take < n:
                nxt_len = len(clause[i + take]['text'])
                if chars + 1 + nxt_len > max_chars and take >= 2:
                    break
                chars += 1 + nxt_len
                take += 1

            # Avoid leaving a single orphan word at the very end of the clause when we can balance
            remaining = n - (i + take)
            if remaining == 1:
                if take < 4 and chars + 1 + len(clause[i + take]['text']) <= max_chars + 6:
                    take += 1
                elif take >= 3:
                    # Balance e.g. 3+1 -> 2+2
                    take -= 1

            # Never strand an Arabic preposition/conjunction at the end of a non-final chunk
            if i + take < n:
                last_norm = _norm_word(clause[i + take - 1]['text'])
                if last_norm in _NO_STRAND_END_NORM:
                    if take < 4 and i + take < n and (chars + 1 + len(clause[i + take]['text']) <= max_chars + 8):
                        # Pull the bound noun/complement into this chunk (up to 4 words)
                        take += 1
                    elif take >= 2:
                        # Push the preposition to the start of the next chunk
                        take -= 1
                        # Re-check in case preceding word is ALSO a bound particle (e.g. "و في")
                        while take >= 2 and _norm_word(clause[i + take - 1]['text']) in _NO_STRAND_END_NORM:
                            take -= 1

            chunks.append(clause[i:i + take])
            i += take

    return chunks


def _select_one_loud_word(
    chunk: list[dict[str, Any]],
    emphasis_set: set[str],
) -> int | None:
    """Apply the 'One Loud Word' rule: pick at most ONE semantic/prosodic payoff word per phrase."""
    if not chunk:
        return None

    # 1. Explicit agent/user emphasis_words list (highest priority)
    for idx, w in enumerate(chunk):
        nw = _norm_word(w['text'])
        if nw and (nw in emphasis_set or w['text'].strip() in emphasis_set):
            return idx

    # 2. Numeric / percentage / ratio / currency proof token
    for idx, w in enumerate(chunk):
        if _NUMERIC_TOKEN_RE.fullmatch(w['text'].strip()):
            return idx

    # 3. Acoustic prosody emphasis peak (skipping stop words / prepositions)
    best_idx = None
    best_score = 0.64
    for idx, w in enumerate(chunk):
        nw = _norm_word(w['text'])
        if nw in _STOP_WORDS_NORM or len(nw) <= 1:
            continue
        score = float(w.get('emphasis_score', 0.0))
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def _tighten_clip_silences(
    clip: dict[str, Any],
    words: list[dict[str, Any]],
    clamp_ms: tuple[float, float],
) -> list[dict[str, Any]]:
    """Clamp dead-air silences (>550ms) down to 180-240ms while preserving natural breaths."""
    c_start = float(clip['start'])
    c_end = float(clip['end'])
    inside = [w for w in words if w['end'] > c_start + 0.01 and w['start'] < c_end - 0.01]
    if len(inside) < 2:
        return [clip]

    min_ms, max_ms = clamp_ms
    target_gap_sec = max(0.18, min(0.24, ((min_ms + max_ms) / 2.0) / 1000.0))
    half_pad = target_gap_sec / 2.0
    dead_air_threshold = 0.55  # Only clamp dead air > 550ms; preserve 80-550ms natural breaths & pauses!

    segments: list[tuple[float, float]] = []
    seg_start = c_start
    for prev, nxt in zip(inside, inside[1:]):
        gap = nxt['start'] - prev['end']
        if gap > dead_air_threshold:
            cut_out = min(c_end, prev['end'] + half_pad)
            cut_in = max(c_start, nxt['start'] - half_pad)
            if cut_out > seg_start + 0.05 and cut_in > cut_out + 0.05:
                segments.append((round(seg_start, 4), round(cut_out, 4)))
                seg_start = cut_in
    if c_end > seg_start + 0.05:
        segments.append((round(seg_start, 4), round(c_end, 4)))

    if len(segments) <= 1:
        return [clip]

    out: list[dict[str, Any]] = []
    base_id = str(clip['id'])
    for si, (sa, sb) in enumerate(segments):
        sub = copy.deepcopy(clip)
        sub['id'] = base_id if si == 0 else f'{base_id}_s{si + 1}'
        sub['start'] = sa
        sub['end'] = sb
        sub['_origin_clip_id'] = base_id
        # Apply gentle 15ms audio micro-transition / preserve transitionOut on last sub-clip only
        if si < len(segments) - 1:
            sub['transitionOut'] = {'type': 'cut', 'duration': 0.0}
        out.append(sub)
    return out


def _parse_hex_rgb(val: Any) -> tuple[int, int, int] | None:
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s.startswith('#'):
        return None
    h = s[1:]
    if len(h) == 3:
        h = ''.join(ch * 2 for ch in h)
    if len(h) not in (6, 8):
        return None
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return None


def _rel_luminance(rgb: tuple[int, int, int]) -> float:
    def _lin(c: int) -> float:
        u = c / 255.0
        return u / 12.92 if u <= 0.03928 else ((u + 0.055) / 1.055) ** 2.4
    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def _wcag_contrast_ratio(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    l1, l2 = _rel_luminance(fg), _rel_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


# Cliché generic AI purple/cyan/neon hues that look plastic unless pinned by project brand memory
_AI_SLOP_CLICHE_HEXES = {
    '#8B5CF6', '#7C3AED', '#6366F1', '#A855F7', '#9333EA',
    '#00FFFF', '#00F5FF', '#06B6D4', '#FF00FF', '#EC4899',
}


def audit_anti_ai_slop(
    spec: dict[str, Any],
    *,
    data_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Deterministic Anti-AI-Slop visual craft audit for `sadeq.edit_spec.v1` (<1ms, pure Python).

    Catches generic AI design clichés (neon purple/cyan overrides, glassmorphism overuse,
    foreground card overcrowding, wordy Arabic hooks, robotic linear motion, and low WCAG contrast)
    before rendering. Never mutates the spec or blocks compilation; returns craft_score (0..100)
    and actionable bilingual warnings.
    """
    slop_warnings: list[dict[str, Any]] = []
    penalty = 0

    def flag(code: str, field: str, message: str, *, weight: int, item_id: str | None = None, index: int | None = None) -> None:
        nonlocal penalty
        penalty += weight
        slop_warnings.append({
            'code': code,
            'field': field,
            'item_id': item_id,
            'index': index,
            'message': message,
        })

    clips = spec.get('clips') if isinstance(spec.get('clips'), list) else []
    total_dur = 0.0
    for c in clips:
        if isinstance(c, dict) and c.get('role', 'a_roll') != 'b_roll':
            if _is_finite_num(c.get('start')) and _is_finite_num(c.get('end')):
                spd = float(c.get('speed', 1.0)) if _is_finite_num(c.get('speed', 1.0)) and float(c.get('speed', 1.0)) > 0 else 1.0
                total_dur += max(0.0, (float(c['end']) - float(c['start'])) / spd)

    beats = spec.get('beats') if isinstance(spec.get('beats'), list) else []
    fg_card_count = 0
    glass_heavy_count = 0
    for idx, b in enumerate(beats):
        if not isinstance(b, dict):
            continue
        bid = str(b.get('id') or f'beat_{idx + 1}')
        macro = str(b.get('macro') or '')
        if macro in FOREGROUND_CARD_MACROS:
            fg_card_count += 1
        if macro in ('glass_stat_card', 'glass_arch') or b.get('glass') is True:
            glass_heavy_count += 1

        # 1. Generic AI neon purple/cyan override cliché
        for ck in ('color', 'accent', 'accent_color', 'accentColor', 'background', 'paper_tone'):
            raw_c = b.get(ck)
            if isinstance(raw_c, str) and raw_c.strip().upper() in _AI_SLOP_CLICHE_HEXES:
                flag(
                    'anti_ai_slop_neon_palette',
                    f'beats.{ck}',
                    f'Beat {bid} uses cliché AI neon color {raw_c} — prefer project brand palette or warm editorial accents.',
                    weight=12,
                    item_id=bid,
                    index=idx,
                )

        # 2. Low WCAG contrast when caller overrides both foreground color and background/paper_tone
        fg_rgb = _parse_hex_rgb(b.get('color'))
        bg_rgb = _parse_hex_rgb(b.get('background') or b.get('paper_tone'))
        if fg_rgb and bg_rgb:
            cr = _wcag_contrast_ratio(fg_rgb, bg_rgb)
            if cr < 4.5:
                flag(
                    'anti_ai_slop_low_contrast',
                    'beats.color',
                    f'Beat {bid} has low WCAG contrast ratio ({cr:.2f}:1 < 4.5:1) between text and surface.',
                    weight=16,
                    item_id=bid,
                    index=idx,
                )

        # 3. Copy bloat on mobile hook & editorial cards
        if macro == 'depth_hook_title':
            hl = str(b.get('headline') or b.get('text') or '').strip()
            wcount = len(hl.split())
            if wcount > 6:
                flag(
                    'anti_ai_slop_copy_bloat',
                    'beats.headline',
                    f'Hook title on {bid} has {wcount} words (>6) — tighten to 2–5 punchy words for mobile impact.',
                    weight=10,
                    item_id=bid,
                    index=idx,
                )
        elif macro == 'stack_tags':
            tags = b.get('tags') or b.get('items') or []
            if isinstance(tags, list) and len(tags) > 5:
                flag(
                    'anti_ai_slop_copy_bloat',
                    'beats.tags',
                    f'stack_tags on {bid} lists {len(tags)} tags (>5) — distill to 2–4 scannable tags.',
                    weight=8,
                    item_id=bid,
                    index=idx,
                )
        elif macro == 'chat_message':
            msgs = b.get('messages') or []
            if isinstance(msgs, list) and len(msgs) > 4:
                flag(
                    'anti_ai_slop_copy_bloat',
                    'beats.messages',
                    f'chat_message on {bid} has {len(msgs)} bubbles (>4) — keep mobile chat threads to 2–3 crisp turns.',
                    weight=8,
                    item_id=bid,
                    index=idx,
                )

        # 4. Robotic linear motion on structured cards
        if macro in FOREGROUND_CARD_MACROS and b.get('motion') == 'plain' and b.get('spring') == 'none':
            flag(
                'anti_ai_slop_robotic_motion',
                'beats.spring',
                f'Beat {bid} disables both motion & spring — use snappy_card or editorial_settle instead of robotic linear motion.',
                weight=8,
                item_id=bid,
                index=idx,
            )

    # 5. Card overcrowding across total duration
    if total_dur >= 4.0 and fg_card_count > 0:
        cards_per_10s = fg_card_count / (total_dur / 10.0)
        if cards_per_10s > 3.2 or (total_dur < 15.0 and fg_card_count > 4):
            flag(
                'anti_ai_slop_card_overload',
                'beats',
                f'High card density ({fg_card_count} foreground cards in {total_dur:.1f}s) — remove redundant cards so footage breathes.',
                weight=18,
            )

    # 6. Glassmorphism overuse
    if glass_heavy_count > 3:
        flag(
            'anti_ai_slop_glass_overuse',
            'beats',
            f'{glass_heavy_count} glass-heavy beats stacked in one video — mix hairline/paper/clean cuts to avoid generic AI glassmorphism.',
            weight=14,
        )

    craft_score = max(0, min(100, 100 - penalty))
    craft_grade = 'polished' if craft_score >= 82 else ('acceptable' if craft_score >= 60 else 'slop_risk')
    return {
        'craft_score': craft_score,
        'craft_grade': craft_grade,
        'slop_warnings': slop_warnings,
    }


def validate_edit_spec(
    spec: Any,
    data_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Dry-run validate a `sadeq.edit_spec.v1` JSON spec without compiling."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    def err(field: str, message: str, item_id: str | None = None, index: int | None = None) -> None:
        errors.append({'field': field, 'item_id': item_id, 'index': index, 'message': message})

    def warn(field: str, message: str, item_id: str | None = None, index: int | None = None) -> None:
        warnings.append({'field': field, 'item_id': item_id, 'index': index, 'message': message})

    if not isinstance(spec, dict):
        err('', 'Edit spec must be a JSON object')
        return {'ok': False, 'errors': errors, 'warnings': warnings}

    schema_ver = spec.get('schema_version', EDIT_SPEC_VERSION)
    if schema_ver != EDIT_SPEC_VERSION:
        err('schema_version', f'Unsupported edit spec version {schema_ver!r}; expected {EDIT_SPEC_VERSION!r}')

    pack_id = spec.get('style_pack')
    if not isinstance(pack_id, str) or not style_packs.has_style_pack(pack_id, data_dir=data_dir):
        err('style_pack', f'Unknown style_pack {pack_id!r}; expected one of {style_packs.STYLE_PACK_IDS} or a saved custom pack')

    aspect = spec.get('aspect', spec.get('ratio', '9:16'))
    if aspect not in ('9:16', '16:9'):
        err('aspect', f'Unsupported aspect {aspect!r}; expected "9:16" or "16:9"')

    clips = spec.get('clips')
    if not isinstance(clips, list) or not clips:
        err('clips', 'clips must be a non-empty list')
        clips = []

    clip_ids: set[str] = set()
    for idx, c in enumerate(clips):
        if not isinstance(c, dict):
            err('clips', 'Clip must be an object', index=idx)
            continue
        cid = str(c.get('id') or f'c{idx + 1}')
        if cid in clip_ids:
            err('clips.id', f'Duplicate clip id {cid!r}', item_id=cid, index=idx)
        clip_ids.add(cid)
        if not isinstance(c.get('asset'), str) or not c['asset'].strip():
            err('clips.asset', 'Clip asset is required', item_id=cid, index=idx)
        if not _is_finite_num(c.get('start')) or float(c['start']) < 0:
            err('clips.start', 'Clip start must be >= 0', item_id=cid, index=idx)
        if not _is_finite_num(c.get('end')):
            err('clips.end', 'Clip end must be a finite number', item_id=cid, index=idx)
        elif _is_finite_num(c.get('start')) and float(c['end']) <= float(c['start']):
            err('clips.end', 'Clip end must be strictly greater than start', item_id=cid, index=idx)
        role = c.get('role', 'a_roll')
        if role not in ('a_roll', 'b_roll'):
            err('clips.role', f'Unsupported clip role {role!r}', item_id=cid, index=idx)
        if 'speed' in c and (not _is_finite_num(c['speed']) or not (0.25 <= float(c['speed']) <= 4.0)):
            err('clips.speed', 'Clip speed must be in [0.25, 4.0]', item_id=cid, index=idx)

    v2_clips = spec.get('v2_clips', [])
    if v2_clips is not None:
        if not isinstance(v2_clips, list):
            err('v2_clips', 'v2_clips must be a list')
        else:
            for idx, vc in enumerate(v2_clips):
                if not isinstance(vc, dict):
                    err('v2_clips', 'v2 clip must be an object', index=idx)
                    continue
                vid = str(vc.get('id') or f'v2_{idx + 1}')
                if not isinstance(vc.get('asset'), str) or not vc['asset'].strip():
                    err('v2_clips.asset', 'v2 clip asset is required', item_id=vid, index=idx)
                if not _is_finite_num(vc.get('start')) or not _is_finite_num(vc.get('end')) or float(vc['end']) <= float(vc['start']):
                    err('v2_clips.end', 'v2 clip end must be strictly greater than start', item_id=vid, index=idx)
                mode = vc.get('mode', 'cutaway')
                if mode not in tv2.V2_MODES:
                    err('v2_clips.mode', f'Unsupported v2_clips mode {mode!r}', item_id=vid, index=idx)

    captions = spec.get('captions')
    if captions is not None:
        if not isinstance(captions, dict):
            err('captions', 'captions must be an object')
        else:
            source = captions.get('source', 'aligned_transcript')
            if source not in ('aligned_transcript', 'none'):
                err('captions.source', f'Unsupported captions.source {source!r}; speech captions must come from aligned_transcript (no fabricated captions)')
            if 'phrases' in captions:
                err('captions.phrases', 'Inline fabricated caption phrases are disallowed in edit_spec; ground captions via aligned_transcript')
            if 'theme' in captions and captions['theme'] not in tv2.CAPTION_THEMES:
                err('captions.theme', f'Unsupported caption theme {captions["theme"]!r}')
            if 'y' in captions and _is_finite_num(captions['y']):
                yv = float(captions['y'])
                if not (tv2.CHEST_SAFE_Y_MIN <= yv <= tv2.CHEST_SAFE_Y_MAX):
                    warn('captions.y', f'Caption y={yv}% outside chest safe zone [{tv2.CHEST_SAFE_Y_MIN}..{tv2.CHEST_SAFE_Y_MAX}%]; will be clamped')

    beats = spec.get('beats', [])
    if beats is not None:
        if not isinstance(beats, list):
            err('beats', 'beats must be a list')
        else:
            seen_beat_ids: set[str] = set()
            for idx, b in enumerate(beats):
                if not isinstance(b, dict):
                    err('beats', 'Beat must be an object', index=idx)
                    continue
                bid = str(b.get('id') or f'beat_{idx + 1}')
                if bid in seen_beat_ids:
                    err('beats.id', f'Duplicate beat id {bid!r}', item_id=bid, index=idx)
                seen_beat_ids.add(bid)
                macro = b.get('macro')
                if macro not in SUPPORTED_MACROS:
                    err('beats.macro', f'Unsupported macro {macro!r}; expected one of {SUPPORTED_MACROS}', item_id=bid, index=idx)
                    continue
                if 'at_clip' in b and b['at_clip'] is not None and str(b['at_clip']) not in clip_ids:
                    err('beats.at_clip', f'Beat references unknown clip id {b["at_clip"]!r}', item_id=bid, index=idx)
                if 'duration' in b and b['duration'] is not None:
                    if not _is_finite_num(b['duration']) or float(b['duration']) <= 0:
                        err('beats.duration', 'Beat duration must be > 0', item_id=bid, index=idx)
                # Macro-specific required payload checks
                if macro == 'depth_hook_title' and not (b.get('headline') or b.get('text')):
                    err('beats.headline', 'depth_hook_title requires headline or text', item_id=bid, index=idx)
                elif macro == 'glass_stat_card' and b.get('value') is None and b.get('toValue') is None:
                    err('beats.value', 'glass_stat_card requires value or toValue', item_id=bid, index=idx)
                elif macro == 'editorial_callout' and not (b.get('title') or b.get('text') or b.get('bullets')):
                    err('beats.title', 'editorial_callout requires title, text, or bullets', item_id=bid, index=idx)
                elif macro == 'hairline_frame' and not (b.get('headline') or b.get('title') or b.get('text')):
                    err('beats.headline', 'hairline_frame requires headline, title, or text', item_id=bid, index=idx)
                elif macro == 'device_mockup':
                    dev = str(b.get('device', b.get('deviceType', 'phone'))).strip().lower()
                    if dev not in ('phone', 'laptop'):
                        err('beats.device', f'device_mockup.device must be "phone" or "laptop", got {dev!r}', item_id=bid, index=idx)
                    if not (
                        b.get('image_path') or b.get('imagePath') or b.get('asset')
                        or b.get('title') or b.get('headline')
                        or b.get('value') is not None or b.get('label')
                    ):
                        err('beats.title', 'device_mockup requires image_path/asset, title/headline, or value/label', item_id=bid, index=idx)
                elif macro == 'rtl_checklist' and (not isinstance(b.get('items'), list) or not b['items']):
                    err('beats.items', 'rtl_checklist requires non-empty items list', item_id=bid, index=idx)
                elif macro == 'lower_third' and not (b.get('speaker_name') or b.get('speakerName') or b.get('name')):
                    err('beats.speaker_name', 'lower_third requires speaker_name or name', item_id=bid, index=idx)
                elif macro == 'stack_tags' and not (b.get('tags') or b.get('items') or b.get('text')):
                    err('beats.tags', 'stack_tags requires tags, items, or text', item_id=bid, index=idx)
                elif macro == 'paper_quote' and not (b.get('quote') or b.get('text')):
                    err('beats.quote', 'paper_quote requires quote or text', item_id=bid, index=idx)
                elif macro == 'chat_message':
                    msgs = b.get('messages')
                    if not isinstance(msgs, list) or not msgs:
                        err('beats.messages', 'chat_message requires a non-empty messages list', item_id=bid, index=idx)
                elif macro == 'data_chart':
                    bars = b.get('bars') or b.get('items')
                    if not isinstance(bars, list) or len(bars) < 2:
                        err('beats.bars', 'data_chart requires bars list with at least 2 items', item_id=bid, index=idx)

    slop_audit = audit_anti_ai_slop(spec, data_dir=data_dir)
    for sw in slop_audit['slop_warnings']:
        warnings.append(sw)

    return {
        'ok': not errors,
        'errors': errors,
        'warnings': warnings,
        'craft_score': slop_audit['craft_score'],
        'craft_grade': slop_audit['craft_grade'],
        'slop_warnings': slop_audit['slop_warnings'],
    }


def _build_clip_timings(timeline: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], float]:
    """Compute global timeline start/end offset for each clip segment."""
    mapped: list[dict[str, Any]] = []
    cursor = 0.0
    for idx, c in enumerate(timeline):
        speed = float(c.get('speed', 1.0))
        dur = (float(c['end']) - float(c['start'])) / speed
        mapped.append({
            'clip_idx': idx,
            'clip_id': c['id'],
            'origin_clip_id': c.get('_origin_clip_id', c['id']),
            'asset': c['asset'],
            'src_start': float(c['start']),
            'src_end': float(c['end']),
            'speed': speed,
            'global_start': cursor,
            'global_end': cursor + dur,
        })
        cursor += dur
    return mapped, cursor


def _source_time_to_global(clip_map: list[dict[str, Any]], clip_id: str, source_t: float) -> float | None:
    candidates = [m for m in clip_map if m['clip_id'] == clip_id or m['origin_clip_id'] == clip_id]
    if not candidates:
        return None
    for m in candidates:
        if m['src_start'] - 0.05 <= source_t <= m['src_end'] + 0.05:
            clamped = max(m['src_start'], min(m['src_end'], source_t))
            return m['global_start'] + (clamped - m['src_start']) / m['speed']
    # Clamp to nearest segment of that clip
    nearest = min(candidates, key=lambda m: min(abs(source_t - m['src_start']), abs(source_t - m['src_end'])))
    clamped = max(nearest['src_start'], min(nearest['src_end'], source_t))
    return nearest['global_start'] + (clamped - nearest['src_start']) / nearest['speed']


_TRANSITION_ALIASES = {
    'light_leak': 'lightLeak',
    'light_leak_warm': 'lightLeak',
    'rack_focus': 'rackFocus',
    'whip_left': 'whipLeft',
    'whip_right': 'whipRight',
    'whip': 'whipRight',
}


def _normalize_transition_spec(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {'type': 'cut', 'duration': 0.0}
    if isinstance(raw, str):
        t_type = _TRANSITION_ALIASES.get(raw.strip(), raw.strip())
        return {'type': t_type, 'duration': 0.0 if t_type == 'cut' else 0.30}
    if isinstance(raw, dict):
        out = copy.deepcopy(raw)
        raw_t = str(out.pop('preset', out.get('type', 'cut'))).strip()
        out['type'] = _TRANSITION_ALIASES.get(raw_t, raw_t)
        return out
    return {'type': 'cut', 'duration': 0.0}


def _resolve_beat_start(
    beat: dict[str, Any],
    clip_map: list[dict[str, Any]],
    global_words: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    beat_id: str,
) -> tuple[float, dict[str, Any] | None]:
    """Resolve beat start timestamp from `at`, `at_clip`+`anchor_word`, or `at_clip`+`offset`."""
    target_clip_id = beat.get('at_clip')
    clip_entries = (
        [m for m in clip_map if m['clip_id'] == target_clip_id or m['origin_clip_id'] == target_clip_id]
        if target_clip_id else clip_map
    )
    primary_clip = clip_entries[0] if clip_entries else (clip_map[0] if clip_map else None)

    anchor_word = beat.get('anchor_word')
    if isinstance(anchor_word, str) and anchor_word.strip():
        target_norm = _norm_word(anchor_word)
        scoped_words = [
            w for w in global_words
            if not target_clip_id or w.get('_origin_clip_id') == target_clip_id or w.get('_clip_id') == target_clip_id
        ]
        for w in scoped_words:
            nw = _norm_word(w['text'])
            if nw == target_norm or w['text'].strip() == anchor_word.strip() or (target_norm and target_norm in nw):
                offset_shift = float(beat.get('offset', 0.0)) if _is_finite_num(beat.get('offset')) else 0.0
                return max(0.0, round(w['start'] + offset_shift, 4)), primary_clip
        if _is_finite_num(beat.get('_fallback_at')):
            return max(0.0, round(float(beat['_fallback_at']), 4)), primary_clip
        warnings.append({
            'code': 'anchor_word_not_found',
            'field': 'beats.anchor_word',
            'item_id': beat_id,
            'message': f'anchor_word {anchor_word!r} not found in aligned transcript; falling back to clip offset',
        })

    if _is_finite_num(beat.get('at')):
        return max(0.0, round(float(beat['at']), 4)), primary_clip

    if primary_clip is not None:
        offset = float(beat.get('offset', 0.0)) if _is_finite_num(beat.get('offset')) else 0.0
        return max(0.0, round(primary_clip['global_start'] + offset, 4)), primary_clip

    return 0.0, None


def _choose_safe_card_slot(
    *,
    placement: str | None,
    width: float,
    height: float,
    start: float,
    end: float,
    aspect: str,
    face_box: dict[str, float],
    caption_enabled: bool,
    caption_y: float,
    existing_boxes: list[dict[str, Any]],
    explicit_x: float | None = None,
    explicit_y: float | None = None,
    warnings: list[dict[str, Any]] | None = None,
    beat_id: str | None = None,
) -> tuple[float, float]:
    """Spatial layout solver keeping foreground cards clear of face_box, chest captions, and x>=85%."""
    face_rect = _rect_from_center(face_box['cx'], face_box['cy'], face_box['w'] + 4.0, face_box['h'] + 4.0)
    # Reserve generous vertical breathing space (~5-6% clear gap) above the chest caption pill
    caption_rect = (5.0, max(48.0, caption_y - 11.5), 85.0, min(74.0, caption_y + 8.0)) if caption_enabled else None

    if explicit_x is not None and explicit_y is not None:
        cx, cy = float(explicit_x), float(explicit_y)
        # Still check for right-edge or face collision and report helpful warning
        if warnings is not None and cx + width / 2.0 > tv2.SAFE_X_MAX_PCT:
            warnings.append({
                'code': 'card_right_edge_warning',
                'field': 'beats.x',
                'item_id': beat_id,
                'message': f'Manual x={cx} with width={width} crosses x={tv2.SAFE_X_MAX_PCT}% right-action margin',
            })
        return round(cx, 2), round(cy, 2)

    # Candidate slots adapted to aspect ratio; all keep right edge <= 84% for 9:16
    max_cx = min(46.0, tv2.SAFE_X_MAX_PCT - width / 2.0 - 1.0)
    right_cx = max(24.0, tv2.SAFE_X_MAX_PCT - width / 2.0 - 2.0)
    left_cx = min(50.0, max(8.0 + width / 2.0, 28.0))

    if aspect == '16:9':
        slots = {
            'upper_third': (50.0, 20.0),
            'upper_right': (74.0, 26.0),
            'upper_left': (26.0, 26.0),
            'mid_right': (74.0, 48.0),
            'mid_left': (26.0, 48.0),
            'lower_third': (50.0, 74.0),
        }
    else:
        upper_y = round(max(17.5, 8.5 + height / 2.0), 2)
        mid_y = round(min(44.5, caption_y - height / 2.0 - 10.0), 2) if caption_enabled else 47.0
        slots = {
            'upper_third': (max_cx, upper_y),
            'upper_right': (right_cx, round(max(19.5, 9.0 + height / 2.0), 2)),
            'upper_left': (left_cx, round(max(19.5, 9.0 + height / 2.0), 2)),
            'mid_band': (max_cx, max(upper_y, mid_y)),
            'lower_band': (max_cx, 72.0),
        }

    # If caller specified a named placement (e.g. 'upper_third'), try it first unless heavily colliding with face
    preferred_keys = list(slots.keys())
    if placement in slots:
        preferred_keys = [placement] + [k for k in preferred_keys if k != placement]

    def score_slot(key: str, cx: float, cy: float) -> float:
        rect = _rect_from_center(cx, cy, width, height)
        penalty = 0.0
        # 1. Face overlap (heaviest penalty)
        penalty += _overlap_area(rect, face_rect) * 12.0
        # 2. Chest caption band overlap
        if caption_rect is not None:
            penalty += _overlap_area(rect, caption_rect) * 9.0
        # 3. Right UI chrome (x > 85% in 9:16)
        if aspect == '9:16' and rect[2] > tv2.SAFE_X_MAX_PCT:
            penalty += (rect[2] - tv2.SAFE_X_MAX_PCT) * 25.0
        # 4. Bottom platform chrome (y > 74% in 9:16) & top chrome (y < 8%)
        if aspect == '9:16' and rect[3] > 74.0:
            penalty += (rect[3] - 74.0) * 18.0
        if rect[1] < 8.0:
            penalty += (8.0 - rect[1]) * 20.0
        # 5. Concurrent active cards / locked layers overlap
        for other in existing_boxes:
            if other['end'] > start + 0.02 and other['start'] < end - 0.02:
                o_rect = _rect_from_center(other['x'], other['y'], other['w'], other['h'])
                penalty += _overlap_area(rect, o_rect) * 10.0
        # Gentle tie-break favoring preferred placement order
        penalty += preferred_keys.index(key) * 0.25
        return penalty

    best_key = min(preferred_keys, key=lambda k: score_slot(k, slots[k][0], slots[k][1]))
    bx, by = slots[best_key]

    # Clamp horizontally so right edge stays strictly inside <85% on 9:16
    if aspect == '9:16' and bx + width / 2.0 > tv2.SAFE_X_MAX_PCT - 0.5:
        bx = max(width / 2.0 + 4.0, tv2.SAFE_X_MAX_PCT - width / 2.0 - 0.5)

    # Guarantee clean vertical breathing space above the chest caption band on 9:16
    if aspect == '9:16' and caption_enabled and by < caption_y:
        max_card_bottom = caption_y - 9.5
        if by + height / 2.0 > max_card_bottom:
            by = max(8.5 + height / 2.0, max_card_bottom - height / 2.0)

    return round(bx, 2), round(by, 2)


def _compile_single_beat(
    beat: dict[str, Any],
    *,
    pack: dict[str, Any],
    aspect: str,
    clip_map: list[dict[str, Any]],
    total_duration: float,
    global_words: list[dict[str, Any]],
    media_analysis: dict[str, Any] | None,
    caption_enabled: bool,
    caption_y: float,
    occupied_boxes: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compile one semantic beat macro into editable Timeline v2 objects."""
    bid = str(beat['id'])
    macro = beat['macro']
    palette = pack['palette']
    typo = pack['typography']
    surface = pack['surface']
    motion = pack['motion']
    audio_mix = pack['audio_mix']

    start_t, target_clip = _resolve_beat_start(beat, clip_map, global_words, warnings, bid)
    default_dur = 2.6
    duration = float(beat.get('duration', default_dur)) if _is_finite_num(beat.get('duration')) else default_dur
    end_t = round(start_t + duration, 4)

    if total_duration > 0 and macro not in ('music', 'voiceover', 'camera_punch_in'):
        if start_t >= total_duration:
            start_t = max(0.0, round(total_duration - min(duration, total_duration), 4))
            end_t = round(total_duration, 4)
            warnings.append({
                'code': 'beat_clamped',
                'field': 'beats.start',
                'item_id': bid,
                'message': f'Beat {bid} started past timeline end ({total_duration:.2f}s); auto-clamped',
            })
        elif end_t > total_duration + 0.001:
            end_t = round(total_duration, 4)
            warnings.append({
                'code': 'beat_clamped',
                'field': 'beats.end',
                'item_id': bid,
                'message': f'Beat {bid} extended past timeline end ({total_duration:.2f}s); auto-clamped',
            })

    # Determine face_box for this clip's asset
    asset_id = target_clip['asset'] if target_clip else None
    asset_analysis = (media_analysis or {}).get(asset_id) if isinstance(media_analysis, dict) and asset_id else None
    face_box = _normalize_face_box(asset_analysis)

    enter_s = round(motion['enter_ms'] / 1000.0, 3)
    exit_s = round(motion['exit_ms'] / 1000.0, 3)
    accent = beat.get('accent_color') or beat.get('accentColor') or palette['primary_accent']
    color = beat.get('color') or palette['ink']
    size_scale = float(beat.get('size_scale', 1.0)) if _is_finite_num(beat.get('size_scale')) else 1.0
    explicit_x = float(beat['x']) if _is_finite_num(beat.get('x')) else None
    explicit_y = float(beat['y']) if _is_finite_num(beat.get('y')) else None

    result: dict[str, Any] = {
        'layers': [],
        'v2_clips': [],
        'sfx': [],
        'camera_patch': None,
        'music': None,
        'voiceover': None,
    }

    def add_sfx(preset_name: str | None, at_t: float) -> None:
        if not preset_name or preset_name == 'none':
            return
        vol = float(beat.get('sfx_volume_db', audio_mix['sfx_headroom_db']))
        vol = max(-24.0, min(-18.0, vol))
        result['sfx'].append({
            'id': _stable_id('sfx', f'{bid}|{preset_name}|{at_t}'),
            'preset': str(preset_name),
            'at': round(at_t, 4),
            'volumeDb': round(vol, 2),
            'pitchJitter': audio_mix['sfx_pitch_jitter'],
            'sourceMacroId': bid,
        })

    if macro == 'depth_hook_title':
        headline = str(beat.get('headline') or beat.get('text') or '').strip()
        kicker = str(beat.get('kicker', '')).strip()
        behind = bool(beat.get('behind_subject', surface.get('depth_behind_subject', True)))
        z_plane = 'behind_subject' if behind else 'foreground'
        font_size = round((float(beat.get('fontSize', typo['display_size'])) * size_scale), 1)
        x = explicit_x if explicit_x is not None else 50.0
        y = explicit_y if explicit_y is not None else (27.0 if behind else 20.0)
        layer = {
            'id': _stable_id('lyr', f'{bid}|depthTitle'),
            'type': 'depthTitle',
            'name': f'عنوان عمق · {headline[:40]}',
            'text': headline,
            'kicker': kicker,
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': round(min(92.0, float(beat.get('width', 86.0)) * size_scale), 2),
            'font': typo['display_font'],
            'fontSize': max(24.0, min(280.0, font_size)),
            'fontWeight': typo['display_weight'],
            'color': color,
            'accentColor': accent,
            'accentDot': bool(beat.get('accent_dot', typo.get('accent_period', False))),
            'lineHeight': typo['line_height'],
            'textAlign': 'center',
            'dir': 'rtl',
            'isolation': True,
            'motion': 'pop',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': motion['spring_preset'],
            'directionalBlur': motion['directional_blur'],
            'zPlane': z_plane,
            'shadow': surface['shadow'],
            'sourceMacroId': bid,
            'locked': False,
        }
        head_gap = beat.get('head_gap', beat.get('headGap', surface.get('head_gap_kashida', False)))
        if head_gap or 'head_gap' in beat or 'headGap' in beat:
            layer['headGap'] = bool(head_gap)
        head_box = beat.get('head_box', beat.get('headBox'))
        if not isinstance(head_box, dict) and isinstance(asset_analysis, dict):
            head_box = asset_analysis.get('head_box') or asset_analysis.get('headBox')
        if isinstance(head_box, dict):
            layer['headBox'] = copy.deepcopy(head_box)
        result['layers'].append(layer)
        add_sfx(beat.get('sfx', 'riser_soft'), start_t)

    elif macro == 'camera_punch_in':
        mode_map = {
            'smooth_push': 'pushIn',
            'push': 'pushIn',
            'pushIn': 'pushIn',
            'punch': 'punchIn',
            'punchIn': 'punchIn',
            'hard_punch': 'punchIn',
            'pull': 'pullOut',
            'pullOut': 'pullOut',
            'handheld': 'handheld',
            'static': 'static',
        }
        cam_mode = mode_map.get(str(beat.get('mode', 'punchIn')), 'punchIn')
        scale = float(beat.get('scale', pack['pacing_guardrails']['default_punch_in_scale']))
        scale = max(1.0, min(1.5, scale))
        # Eye-line anchor: slightly above vertical center of face box (~38% down from face top)
        eye_y = max(15.0, min(85.0, face_box['cy'] - face_box['h'] * 0.12))
        anchor_x = float(beat.get('anchorX', face_box['cx']))
        anchor_y = float(beat.get('anchorY', eye_y))
        clip_rel_at = max(0.0, round(start_t - (target_clip['global_start'] if target_clip else 0.0), 4))
        hold = float(beat.get('hold', duration)) if _is_finite_num(beat.get('hold', duration)) else 2.5
        result['camera_patch'] = {
            'clip_id': target_clip['clip_id'] if target_clip else None,
            'global_at': start_t,
            'camera': {
                'mode': cam_mode,
                'scale': round(scale, 4),
                'anchorX': round(anchor_x, 2),
                'anchorY': round(anchor_y, 2),
                'driftAmp': motion['default_camera']['driftAmp'],
                'driftHz': motion['default_camera']['driftHz'],
                'at': clip_rel_at,
                'hold': round(hold, 3),
                'easing': motion['spring_preset'],
                'sourceMacroId': bid,
            },
        }
        if beat.get('sfx'):
            add_sfx(beat['sfx'], start_t)

    elif macro == 'glass_stat_card':
        label = str(beat.get('label', '')).strip()
        w = round(min(74.0, float(beat.get('width', 52.0)) * size_scale), 2)
        est_chars_per_line = max(10, int(w * 0.25))
        est_lines = max(1, math.ceil(len(label) / est_chars_per_line)) if label else 0
        default_h = 16.5 + est_lines * 3.0
        h = round(min(32.0, float(beat.get('height', default_h)) * size_scale), 2)
        x, y = _choose_safe_card_slot(
            placement=beat.get('placement', 'auto_away_from_face'),
            width=w, height=h, start=start_t, end=end_t, aspect=aspect,
            face_box=face_box, caption_enabled=caption_enabled, caption_y=caption_y,
            existing_boxes=occupied_boxes, explicit_x=explicit_x, explicit_y=explicit_y,
            warnings=warnings, beat_id=bid,
        )
        occupied_boxes.append({'x': x, 'y': y, 'w': w, 'h': h, 'start': start_t, 'end': end_t})
        val = beat.get('value', beat.get('toValue', ''))
        layer = {
            'id': _stable_id('lyr', f'{bid}|glassStat'),
            'type': 'glassStat',
            'name': f'إحصائية · {str(val)[:30]}',
            'value': str(val),
            'label': label,
            'tabularNums': True,
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': w,
            'height': h,
            'font': typo['display_font'],
            'fontSize': round(float(beat.get('fontSize', 64.0)) * size_scale, 1),
            'fontWeight': typo['display_weight'],
            'color': color,
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'right',
            'dir': 'rtl',
            'isolation': True,
            'glass': {
                'enabled': True,
                'blurPx': surface['glass_blur_px'],
                'tint': surface['tint'],
                'borderColor': surface['border_hairline'],
                'borderWidth': 1.0,
                'borderRadius': surface['border_radius'],
            },
            'padding': [18, 24],
            'shadow': surface['shadow'],
            'motion': 'pop',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': motion['spring_preset'],
            'directionalBlur': motion['directional_blur'],
            'zPlane': 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        for opt in ('delta', 'fromValue', 'toValue', 'unit'):
            if opt in beat and beat[opt] is not None:
                layer[opt] = beat[opt]
        result['layers'].append(layer)
        add_sfx(beat.get('sfx', 'tick_muted'), start_t)

    elif macro == 'editorial_callout':
        bullets = beat.get('bullets') or []
        title = str(beat.get('title', '')).strip()
        kicker = str(beat.get('kicker', '')).strip()
        subtitle = str(beat.get('subtitle', '')).strip()
        body_text = str(beat.get('text', '')).strip()
        w = round(min(76.0, float(beat.get('width', 66.0)) * size_scale), 2)
        extra_rows = (1 if kicker else 0) + (1 if subtitle else 0) + (1 if body_text else 0) + len(bullets)
        h = round(min(34.0, float(beat.get('height', 15.0 + 3.2 * extra_rows)) * size_scale), 2)
        x, y = _choose_safe_card_slot(
            placement=beat.get('placement', 'upper_third'),
            width=w, height=h, start=start_t, end=end_t, aspect=aspect,
            face_box=face_box, caption_enabled=caption_enabled, caption_y=caption_y,
            existing_boxes=occupied_boxes, explicit_x=explicit_x, explicit_y=explicit_y,
            warnings=warnings, beat_id=bid,
        )
        occupied_boxes.append({'x': x, 'y': y, 'w': w, 'h': h, 'start': start_t, 'end': end_t})
        layer = {
            'id': _stable_id('lyr', f'{bid}|calloutFrame'),
            'type': 'calloutFrame',
            'name': f'إطار تركيز · {(title or body_text)[:36]}',
            'kicker': kicker,
            'title': title,
            'subtitle': subtitle,
            'text': body_text,
            'bullets': [str(b).strip() for b in bullets if str(b).strip()],
            'frameStyle': beat.get('frame_style', surface.get('callout_frame_style', 'hairline')),
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': w,
            'height': h,
            'font': typo['display_font'],
            'fontSize': round(float(beat.get('fontSize', 46.0)) * size_scale, 1),
            'fontWeight': typo['emphasis_weight'],
            'color': color,
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'right',
            'dir': 'rtl',
            'isolation': True,
            'background': {'color': surface['tint'], 'borderRadius': surface['border_radius'], 'borderColor': surface['border_hairline'], 'borderWidth': 1.0},
            'padding': [20, 26],
            'shadow': surface['shadow'],
            'motion': 'fade',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': motion['spring_preset'],
            'directionalBlur': motion['directional_blur'],
            'zPlane': 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        result['layers'].append(layer)
        add_sfx(beat.get('sfx'), start_t)

    elif macro == 'hairline_frame':
        kicker = str(beat.get('kicker', '')).strip()
        headline = str(beat.get('headline') or beat.get('title') or beat.get('text') or '').strip()
        title = str(beat.get('title') or headline).strip()
        subtitle = str(beat.get('subtitle', '')).strip()
        body_text = str(beat.get('text', '')).strip()
        w = round(min(76.0, float(beat.get('width', 66.0)) * size_scale), 2)
        extra_rows = (1 if kicker else 0) + (1 if subtitle else 0) + (1 if body_text and body_text != headline else 0)
        h = round(min(30.0, float(beat.get('height', 14.5 + 3.0 * extra_rows)) * size_scale), 2)
        x, y = _choose_safe_card_slot(
            placement=beat.get('placement', 'upper_third'),
            width=w, height=h, start=start_t, end=end_t, aspect=aspect,
            face_box=face_box, caption_enabled=caption_enabled, caption_y=caption_y,
            existing_boxes=occupied_boxes, explicit_x=explicit_x, explicit_y=explicit_y,
            warnings=warnings, beat_id=bid,
        )
        occupied_boxes.append({'x': x, 'y': y, 'w': w, 'h': h, 'start': start_t, 'end': end_t})
        border_col = beat.get('border_color') or beat.get('borderColor') or surface['border_hairline']
        line_w = float(beat.get('line_width', beat.get('lineWidth', surface.get('border_width', 1.0))))
        layer = {
            'id': _stable_id('lyr', f'{bid}|hairlineFrame'),
            'type': 'hairlineFrame',
            'name': f'إطار شعرة · {(headline or title)[:36]}',
            'kicker': kicker,
            'headline': headline,
            'title': title,
            'subtitle': subtitle,
            'text': body_text,
            'frameStyle': beat.get('frame_style', beat.get('frameStyle', 'hairline')),
            'cornerTicks': bool(beat.get('corner_ticks', beat.get('cornerTicks', surface.get('corner_ticks', True)))),
            'lineWidth': round(max(0.5, min(6.0, line_w)), 2),
            'borderColor': border_col,
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': w,
            'height': h,
            'font': typo['display_font'],
            'fontSize': round(float(beat.get('fontSize', 46.0)) * size_scale, 1),
            'fontWeight': typo['display_weight'],
            'color': color,
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'right',
            'dir': 'rtl',
            'isolation': True,
            'background': {
                'color': surface['tint'],
                'borderRadius': min(10, int(surface.get('border_radius', 6))),
                'borderColor': border_col,
                'borderWidth': round(max(0.5, min(6.0, line_w)), 2),
            },
            'padding': [18, 24],
            'shadow': surface['shadow'],
            'motion': 'fade',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': motion['spring_preset'],
            'directionalBlur': motion['directional_blur'],
            'zPlane': 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        result['layers'].append(layer)
        add_sfx(beat.get('sfx'), start_t)

    elif macro == 'device_mockup':
        device = str(beat.get('device', beat.get('deviceType', 'phone'))).strip().lower()
        if device not in ('phone', 'laptop'):
            device = 'phone'
        default_w = 54.0 if device == 'phone' else 70.0
        default_h = 30.0 if device == 'phone' else 26.0
        w = round(min(76.0, float(beat.get('width', default_w)) * size_scale), 2)
        h = round(min(38.0, float(beat.get('height', default_h)) * size_scale), 2)
        x, y = _choose_safe_card_slot(
            placement=beat.get('placement', 'upper_third'),
            width=w, height=h, start=start_t, end=end_t, aspect=aspect,
            face_box=face_box, caption_enabled=caption_enabled, caption_y=caption_y,
            existing_boxes=occupied_boxes, explicit_x=explicit_x, explicit_y=explicit_y,
            warnings=warnings, beat_id=bid,
        )
        occupied_boxes.append({'x': x, 'y': y, 'w': w, 'h': h, 'start': start_t, 'end': end_t})
        kicker = str(beat.get('kicker', '')).strip()
        headline = str(beat.get('headline') or beat.get('title') or '').strip()
        title = str(beat.get('title') or headline).strip()
        subtitle = str(beat.get('subtitle', '')).strip()
        val = beat.get('value', beat.get('metric'))
        label = str(beat.get('label', '')).strip()
        rot_y = float(beat.get('rotate_y', beat.get('rotateY', beat.get('tiltY', surface.get('device_default_tilt_y', -14.0)))))
        rot_x = float(beat.get('rotate_x', beat.get('rotateX', beat.get('tiltX', surface.get('device_default_tilt_x', 6.0)))))
        persp = float(beat.get('perspective', 1100.0))
        theme = str(beat.get('theme', surface.get('adaptive_backdrop', 'auto'))).strip().lower()
        if theme not in ('dark', 'light', 'auto'):
            theme = 'auto'
        layer = {
            'id': _stable_id('lyr', f'{bid}|deviceMockup'),
            'type': 'deviceMockup',
            'name': f'عرض جهاز · {(title or label or device)[:34]}',
            'device': device,
            'kicker': kicker,
            'headline': headline,
            'title': title,
            'subtitle': subtitle,
            'value': str(val).strip() if val is not None else '',
            'label': label,
            'rotateY': round(max(-45.0, min(45.0, rot_y)), 2),
            'rotateX': round(max(-45.0, min(45.0, rot_x)), 2),
            'perspective': round(max(400.0, min(2400.0, persp)), 1),
            'theme': theme,
            'sheen': bool(beat.get('sheen', beat.get('glare', True))),
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': w,
            'height': h,
            'font': typo['display_font'],
            'fontSize': round(float(beat.get('fontSize', 44.0)) * size_scale, 1),
            'fontWeight': typo['display_weight'],
            'color': color,
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'right',
            'dir': 'rtl',
            'isolation': True,
            'glass': {
                'enabled': True,
                'blurPx': surface['glass_blur_px'],
                'tint': surface['tint'],
                'borderColor': surface['border_hairline'],
                'borderWidth': 1.0,
                'borderRadius': surface['border_radius'],
            },
            'padding': [18, 22],
            'shadow': surface['shadow'],
            'motion': 'pop',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': motion['spring_preset'],
            'directionalBlur': motion['directional_blur'],
            'zPlane': 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        img_path = beat.get('image_path') or beat.get('imagePath')
        if isinstance(img_path, str) and img_path.strip():
            layer['imagePath'] = img_path.strip()
        if isinstance(beat.get('asset'), str) and beat['asset'].strip():
            layer['asset'] = beat['asset'].strip()
        if beat.get('delta') is not None:
            layer['delta'] = str(beat['delta']).strip()
        if beat.get('unit') is not None:
            layer['unit'] = str(beat['unit']).strip()
        if isinstance(beat.get('items'), list):
            layer['items'] = [str(x).strip() for x in beat['items'] if str(x).strip()][:6]
        result['layers'].append(layer)
        add_sfx(beat.get('sfx', 'whoosh_soft' if motion['directional_blur'] else 'tick_muted'), start_t)

    elif macro == 'rtl_checklist':
        raw_items = beat.get('items') or []
        dur_span = max(0.2, end_t - start_t)
        step = min(0.55, (dur_span * 0.65) / max(1, len(raw_items)))
        items = []
        for ii, it in enumerate(raw_items[:8]):
            if isinstance(it, str):
                items.append({'text': it.strip(), 'checked': True, 'revealAt': round(ii * step, 3)})
            elif isinstance(it, dict):
                items.append({
                    'text': str(it.get('text', '')).strip(),
                    'checked': bool(it.get('checked', True)),
                    'revealAt': round(float(it.get('revealAt', ii * step)), 3),
                })
        w = round(min(74.0, float(beat.get('width', 64.0)) * size_scale), 2)
        h = round(min(36.0, float(beat.get('height', 12.0 + 4.5 * len(items))) * size_scale), 2)
        x, y = _choose_safe_card_slot(
            placement=beat.get('placement', 'auto_away_from_face'),
            width=w, height=h, start=start_t, end=end_t, aspect=aspect,
            face_box=face_box, caption_enabled=caption_enabled, caption_y=caption_y,
            existing_boxes=occupied_boxes, explicit_x=explicit_x, explicit_y=explicit_y,
            warnings=warnings, beat_id=bid,
        )
        occupied_boxes.append({'x': x, 'y': y, 'w': w, 'h': h, 'start': start_t, 'end': end_t})
        layer = {
            'id': _stable_id('lyr', f'{bid}|rtlChecklist'),
            'type': 'rtlChecklist',
            'name': f'قائمة · {str(beat.get("title", "نقاط"))[:36]}',
            'title': str(beat.get('title', '')).strip(),
            'items': items,
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': w,
            'height': h,
            'font': typo['caption_font'],
            'fontSize': round(float(beat.get('fontSize', 42.0)) * size_scale, 1),
            'fontWeight': typo['emphasis_weight'],
            'color': color,
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'right',
            'dir': 'rtl',
            'isolation': True,
            'glass': {
                'enabled': True,
                'blurPx': surface['glass_blur_px'],
                'tint': surface['tint'],
                'borderColor': surface['border_hairline'],
                'borderWidth': 1.0,
                'borderRadius': surface['border_radius'],
            },
            'padding': [20, 26],
            'shadow': surface['shadow'],
            'motion': 'pop',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': motion['spring_preset'],
            'directionalBlur': motion['directional_blur'],
            'zPlane': 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        result['layers'].append(layer)
        add_sfx(beat.get('sfx', 'tick_muted'), start_t)

    elif macro == 'lower_third':
        speaker = str(beat.get('speaker_name') or beat.get('speakerName') or beat.get('name') or '').strip()
        role = str(beat.get('role') or beat.get('subtitle') or '').strip()
        w = round(min(68.0, float(beat.get('width', 56.0)) * size_scale), 2)
        h = round(float(beat.get('height', 10.0)), 2)
        # RTL right-anchored credential pill kept strictly inside x < 85% and above Reels bottom chrome (y <= 72%)
        default_x = round(tv2.SAFE_X_MAX_PCT - w / 2.0 - 1.5, 2) if aspect == '9:16' else 72.0
        default_y = 51.0 if caption_enabled and caption_y >= 60.0 else 69.0
        x = explicit_x if explicit_x is not None else default_x
        y = explicit_y if explicit_y is not None else default_y
        occupied_boxes.append({'x': x, 'y': y, 'w': w, 'h': h, 'start': start_t, 'end': end_t})
        layer = {
            'id': _stable_id('lyr', f'{bid}|lowerThird'),
            'type': 'lowerThird',
            'name': f'تعريف · {speaker[:36]}',
            'speakerName': speaker,
            'role': role,
            'badge': beat.get('badge', 'accent_bar'),
            'align': beat.get('align', 'right'),
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': w,
            'height': h,
            'font': typo['caption_font'],
            'fontSize': round(float(beat.get('fontSize', 38.0)) * size_scale, 1),
            'fontWeight': typo['emphasis_weight'],
            'color': color,
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'right',
            'dir': 'rtl',
            'isolation': True,
            'glass': {
                'enabled': True,
                'blurPx': surface['glass_blur_px'],
                'tint': surface['tint'],
                'borderColor': surface['border_hairline'],
                'borderWidth': 1.0,
                'borderRadius': 14,
            },
            'padding': [14, 22],
            'shadow': surface['shadow'],
            'motion': 'fade',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': motion['spring_preset'],
            'zPlane': 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        result['layers'].append(layer)
        add_sfx(beat.get('sfx'), start_t)

    elif macro == 'stack_tags':
        raw_tags = beat.get('tags') or beat.get('items') or ([beat['text']] if beat.get('text') else [])
        tags = [str(t).strip() for t in raw_tags if str(t).strip()][:6]
        w = round(min(74.0, float(beat.get('width', 62.0)) * size_scale), 2)
        h = round(min(30.0, float(beat.get('height', 7.0 + 4.5 * len(tags))) * size_scale), 2)
        x, y = _choose_safe_card_slot(
            placement=beat.get('placement', 'auto_away_from_face'),
            width=w, height=h, start=start_t, end=end_t, aspect=aspect,
            face_box=face_box, caption_enabled=caption_enabled, caption_y=caption_y,
            existing_boxes=occupied_boxes, explicit_x=explicit_x, explicit_y=explicit_y,
            warnings=warnings, beat_id=bid,
        )
        occupied_boxes.append({'x': x, 'y': y, 'w': w, 'h': h, 'start': start_t, 'end': end_t})
        layer = {
            'id': _stable_id('lyr', f'{bid}|stackTag'),
            'type': 'stackTag',
            'name': f'وسوم · {(tags[0] if tags else "")[:36]}',
            'text': tags[0] if tags else '',
            'items': tags,
            'stackIndex': int(beat.get('stack_index', 0)),
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': w,
            'height': h,
            'font': typo['caption_font'],
            'fontSize': round(float(beat.get('fontSize', 40.0)) * size_scale, 1),
            'fontWeight': typo['emphasis_weight'],
            'color': color,
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'right',
            'dir': 'rtl',
            'isolation': True,
            'glass': {
                'enabled': True,
                'blurPx': surface['glass_blur_px'],
                'tint': surface['tint'],
                'borderColor': surface['border_hairline'],
                'borderWidth': 1.0,
                'borderRadius': 14,
            },
            'padding': [14, 20],
            'shadow': surface['shadow'],
            'motion': 'pop',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': motion['spring_preset'],
            'directionalBlur': motion['directional_blur'],
            'zPlane': 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        result['layers'].append(layer)
        add_sfx(beat.get('sfx', 'pop_subtle'), start_t)

    elif macro == 'paper_quote':
        quote = str(beat.get('quote') or beat.get('text') or '').strip()
        w = round(min(76.0, float(beat.get('width', 68.0)) * size_scale), 2)
        h = round(min(30.0, float(beat.get('height', 18.0)) * size_scale), 2)
        x, y = _choose_safe_card_slot(
            placement=beat.get('placement', 'upper_third'),
            width=w, height=h, start=start_t, end=end_t, aspect=aspect,
            face_box=face_box, caption_enabled=caption_enabled, caption_y=caption_y,
            existing_boxes=occupied_boxes, explicit_x=explicit_x, explicit_y=explicit_y,
            warnings=warnings, beat_id=bid,
        )
        occupied_boxes.append({'x': x, 'y': y, 'w': w, 'h': h, 'start': start_t, 'end': end_t})
        layer = {
            'id': _stable_id('lyr', f'{bid}|paperQuote'),
            'type': 'paperQuote',
            'name': f'بطاقة ورقية · {quote[:32]}',
            'text': quote,
            'attribution': str(beat.get('attribution', '')).strip(),
            'kicker': str(beat.get('kicker', '')).strip(),
            'paperTone': beat.get('paper_tone') or palette['paper_surface'],
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': w,
            'height': h,
            'font': typo['display_font'],
            'fontSize': round(float(beat.get('fontSize', 44.0)) * size_scale, 1),
            'fontWeight': typo['emphasis_weight'],
            'color': beat.get('color') or palette['paper_ink'],
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'right',
            'dir': 'rtl',
            'isolation': True,
            'borderRadius': surface['border_radius'],
            'padding': [22, 28],
            'shadow': 'physical_paper',
            'motion': 'paper',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': motion['spring_preset'],
            'directionalBlur': motion['directional_blur'],
            'zPlane': 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        result['layers'].append(layer)
        add_sfx(beat.get('sfx', 'paper_flick'), start_t)

    elif macro == 'glass_arch':
        headline = str(beat.get('headline') or beat.get('text') or '').strip()
        kicker = str(beat.get('kicker', '')).strip()
        x = explicit_x if explicit_x is not None else 50.0
        y = explicit_y if explicit_y is not None else 36.0
        layer = {
            'id': _stable_id('lyr', f'{bid}|glassArch'),
            'type': 'glassArch',
            'name': f'قوس زجاجي · {(headline or "خلفية")[:34]}',
            'headline': headline,
            'kicker': kicker,
            'badge': str(beat.get('badge', '')).strip(),
            'archRadius': float(beat.get('arch_radius', 64.0)),
            'edgeGlow': bool(beat.get('edge_glow', True)),
            'borderColor': beat.get('border_color') or surface['border_hairline'],
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': round(min(84.0, float(beat.get('width', 74.0)) * size_scale), 2),
            'height': round(min(72.0, float(beat.get('height', 54.0)) * size_scale), 2),
            'font': typo['display_font'],
            'fontSize': round(float(beat.get('fontSize', 88.0)) * size_scale, 1),
            'fontWeight': typo['display_weight'],
            'color': color,
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'center',
            'dir': 'rtl',
            'isolation': True,
            'glass': {
                'enabled': True,
                'blurPx': surface['glass_blur_px'],
                'tint': surface['tint'],
                'borderColor': surface['border_hairline'],
                'borderWidth': 1.2,
                'borderRadius': 64,
            },
            'motion': 'fade',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': motion['spring_preset'],
            'zPlane': 'behind_subject' if beat.get('behind_subject', True) else 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        result['layers'].append(layer)
        add_sfx(beat.get('sfx', 'riser_soft'), start_t)

    elif macro == 'chat_message':
        msgs = beat.get('messages') or []
        header = str(beat.get('header') or beat.get('title') or '').strip()
        subtitle = str(beat.get('subtitle', '')).strip()
        w = round(min(78.0, float(beat.get('width', 68.0 if aspect == '9:16' else 44.0)) * size_scale), 2)
        h = round(min(40.0, float(beat.get('height', 12.0 + min(4, len(msgs)) * 6.5)) * size_scale), 2)
        x, y = _choose_safe_card_slot(
            aspect=aspect, width=w, height=h, start=start_t, end=end_t,
            placement=beat.get('placement'),
            face_box=face_box, caption_enabled=caption_enabled, caption_y=caption_y,
            existing_boxes=occupied_boxes, explicit_x=explicit_x, explicit_y=explicit_y,
            warnings=warnings, beat_id=bid,
        )
        occupied_boxes.append({'x': x, 'y': y, 'w': w, 'h': h, 'start': start_t, 'end': end_t})
        first_txt = str(msgs[0].get('text', '') if isinstance(msgs[0], dict) else msgs[0])[:30] if msgs else 'محادثة'
        layer = {
            'id': _stable_id('lyr', f'{bid}|chatMessage'),
            'type': 'chatMessage',
            'name': f'محادثة · {(header or first_txt)[:34]}',
            'header': header,
            'subtitle': subtitle,
            'theme': str(beat.get('theme', 'dark')).strip().lower(),
            'messages': copy.deepcopy(msgs[:4]),
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': w,
            'height': h,
            'font': typo.get('body_font', typo['display_font']),
            'fontSize': round(float(beat.get('fontSize', 28.0)) * size_scale, 1),
            'fontWeight': typo.get('body_weight', typo['emphasis_weight']),
            'color': color,
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'right',
            'dir': 'rtl',
            'isolation': True,
            'borderRadius': surface['border_radius'],
            'glass': {
                'enabled': True,
                'blurPx': surface['glass_blur_px'],
                'tint': surface['tint'],
                'borderColor': surface['border_hairline'],
                'borderWidth': 1.0,
                'borderRadius': surface['border_radius'],
            },
            'shadow': surface['shadow'],
            'motion': 'pop',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': 'snappy_card',
            'directionalBlur': motion['directional_blur'],
            'zPlane': 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        result['layers'].append(layer)
        add_sfx(beat.get('sfx', 'pop_subtle'), start_t)

    elif macro == 'data_chart':
        bars = beat.get('bars') or beat.get('items') or []
        title = str(beat.get('title') or beat.get('headline') or '').strip()
        kicker = str(beat.get('kicker', '')).strip()
        footnote = str(beat.get('footnote') or beat.get('subtitle') or '').strip()
        w = round(min(78.0, float(beat.get('width', 70.0 if aspect == '9:16' else 46.0)) * size_scale), 2)
        h = round(min(42.0, float(beat.get('height', 12.0 + min(5, len(bars)) * 5.6)) * size_scale), 2)
        x, y = _choose_safe_card_slot(
            aspect=aspect, width=w, height=h, start=start_t, end=end_t,
            placement=beat.get('placement'),
            face_box=face_box, caption_enabled=caption_enabled, caption_y=caption_y,
            existing_boxes=occupied_boxes, explicit_x=explicit_x, explicit_y=explicit_y,
            warnings=warnings, beat_id=bid,
        )
        occupied_boxes.append({'x': x, 'y': y, 'w': w, 'h': h, 'start': start_t, 'end': end_t})
        layer = {
            'id': _stable_id('lyr', f'{bid}|dataChart'),
            'type': 'dataChart',
            'name': f'رسم بياني · {(title or kicker or "مقارنة")[:34]}',
            'kicker': kicker,
            'title': title,
            'footnote': footnote,
            'bars': copy.deepcopy(bars[:5]),
            'start': start_t,
            'end': end_t,
            'x': x,
            'y': y,
            'width': w,
            'height': h,
            'font': typo['display_font'],
            'fontSize': round(float(beat.get('fontSize', 30.0)) * size_scale, 1),
            'fontWeight': typo['emphasis_weight'],
            'color': color,
            'accentColor': accent,
            'lineHeight': typo['line_height'],
            'textAlign': 'right',
            'dir': 'rtl',
            'isolation': True,
            'borderRadius': surface['border_radius'],
            'glass': {
                'enabled': True,
                'blurPx': surface['glass_blur_px'],
                'tint': surface['tint'],
                'borderColor': surface['border_hairline'],
                'borderWidth': 1.0,
                'borderRadius': surface['border_radius'],
            },
            'shadow': surface['shadow'],
            'motion': 'kinetic',
            'enterDuration': enter_s,
            'exitDuration': exit_s,
            'exitMotion': 'fade',
            'spring': 'snappy_card',
            'directionalBlur': motion['directional_blur'],
            'zPlane': 'foreground',
            'sourceMacroId': bid,
            'locked': False,
        }
        if _is_finite_num(beat.get('max_value', beat.get('maxValue'))):
            layer['maxValue'] = float(beat.get('max_value', beat.get('maxValue')))
        result['layers'].append(layer)
        add_sfx(beat.get('sfx', 'tick_muted'), start_t)

    elif macro == 'pip_mode':
        pip_asset = beat.get('asset') or (target_clip['asset'] if target_clip else None)
        if pip_asset:
            src_start = float(beat.get('source_start', target_clip['src_start'] if target_clip else 0.0))
            src_end = float(beat.get('source_end', src_start + (end_t - start_t)))
            if src_end <= src_start:
                src_end = src_start + max(0.5, end_t - start_t)
            pip_rect = beat.get('pip_rect') or beat.get('pipRect') or {
                'x': 44.0, 'y': 23.0, 'width': 46.0, 'height': 32.0, 'borderRadius': 24.0,
            }
            result['v2_clips'].append({
                'id': _stable_id('v2', f'{bid}|pip'),
                'asset': pip_asset,
                'start': round(src_start, 4),
                'end': round(src_end, 4),
                'at': start_t,
                'duration': round(max(0.1, end_t - start_t), 4),
                'mode': 'pip',
                'pipRect': copy.deepcopy(pip_rect),
                'jCutMs': float(beat.get('j_cut_ms', pack['pacing_guardrails']['default_jcut_ms'])),
                'mute': bool(beat.get('mute', True)),
                'sourceMacroId': bid,
            })
            add_sfx(beat.get('sfx', 'whoosh_soft'), start_t)

    elif macro == 'music':
        result['music'] = {
            'enabled': bool(beat.get('enabled', True)),
            'asset': beat.get('asset'),
            'path': beat.get('path'),
            'volumeDb': float(beat.get('volume_db', beat.get('volumeDb', audio_mix['music_volume_db']))),
            'duckDb': float(beat.get('duck_db', beat.get('duckDb', audio_mix['music_duck_db']))),
            'fadeIn': float(beat.get('fade_in', beat.get('fadeIn', 0.6))),
            'fadeOut': float(beat.get('fade_out', beat.get('fadeOut', 1.2))),
            'startOffset': float(beat.get('start_offset', beat.get('startOffset', 0.0))),
            'sourceMacroId': bid,
        }

    elif macro == 'voiceover':
        result['voiceover'] = {
            'enabled': bool(beat.get('enabled', True)),
            'asset': beat.get('asset'),
            'path': beat.get('path'),
            'gain': float(beat.get('gain', 1.0)),
            'volumeDb': float(beat.get('volume_db', beat.get('volumeDb', 0.0))),
            'trimStart': float(beat.get('trim_start', beat.get('trimStart', 0.0))),
            'trimEnd': float(beat.get('trim_end', beat.get('trimEnd', 0.0))),
            'offset': float(beat.get('offset', 0.0)),
            'sourceMacroId': bid,
        }

    return result


def _check_pacing_guardrails(
    beats: list[dict[str, Any]],
    compiled_layers: list[dict[str, Any]],
    zoom_events: list[float],
    total_duration: float,
    pack: dict[str, Any],
    warnings: list[dict[str, Any]],
) -> None:
    guard = pack['pacing_guardrails']
    min_gap = float(guard['min_gap_between_cards_sec'])
    valley_interval = float(guard['breathing_valley_interval_sec'])
    valley_min = float(guard['breathing_valley_min_sec'])
    max_zooms_15s = int(guard['max_zoom_punches_per_15s'])

    # 1. Card cooldown check
    fg_cards = sorted(
        [l for l in compiled_layers if l.get('zPlane', 'foreground') == 'foreground' and l.get('type') in tv2.STRUCTURED_LAYER_TYPES],
        key=lambda l: (l['start'], l['end']),
    )
    for prev, nxt in zip(fg_cards, fg_cards[1:]):
        gap = nxt['start'] - prev['start']
        if gap < min_gap - 0.01:
            warnings.append({
                'code': 'pacing_card_cooldown',
                'field': 'beats',
                'item_id': nxt.get('sourceMacroId') or nxt['id'],
                'message': f'Cards {prev.get("sourceMacroId") or prev["id"]} and {nxt.get("sourceMacroId") or nxt["id"]} start {gap:.2f}s apart (< {min_gap:.1f}s cooldown)',
            })

    # 2. Breathing valley check on windows >= valley_interval
    if total_duration >= valley_interval and fg_cards:
        win_start = 0.0
        while win_start + valley_interval <= total_duration + 0.01:
            win_end = win_start + valley_interval
            intervals = sorted(
                (max(win_start, c['start']), min(win_end, c['end']))
                for c in fg_cards
                if c['end'] > win_start and c['start'] < win_end
            )
            # Merge overlapping intervals
            merged: list[tuple[float, float]] = []
            for a, b in intervals:
                if merged and a <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], b))
                else:
                    merged.append((a, b))
            # Find largest gap without foreground cards inside [win_start, win_end]
            quiet_gaps: list[float] = []
            cursor = win_start
            for a, b in merged:
                quiet_gaps.append(max(0.0, a - cursor))
                cursor = max(cursor, b)
            quiet_gaps.append(max(0.0, win_end - cursor))
            max_quiet = max(quiet_gaps) if quiet_gaps else valley_interval
            if max_quiet < valley_min - 0.01:
                warnings.append({
                    'code': 'pacing_breathing_valley',
                    'field': 'beats',
                    'item_id': None,
                    'message': f'Window {win_start:.1f}-{win_end:.1f}s lacks a >= {valley_min:.1f}s breathing valley (longest quiet stretch: {max_quiet:.2f}s)',
                })
            win_start += valley_interval

    # 3. Zoom punch budget per 15s window
    zoom_sorted = sorted(zoom_events)
    for i, t0 in enumerate(zoom_sorted):
        count = sum(1 for t in zoom_sorted[i:] if t - t0 <= 15.0)
        if count > max_zooms_15s:
            warnings.append({
                'code': 'pacing_zoom_budget',
                'field': 'beats',
                'item_id': None,
                'message': f'{count} camera punch-ins within 15s starting at {t0:.2f}s (recommended max {max_zooms_15s})',
            })
            break


def _build_global_words(
    clip_map: list[dict[str, Any]],
    aligned_transcripts: dict[str, Any] | None,
    warnings: list[dict[str, Any]],
    warn_missing: bool = False,
) -> list[dict[str, Any]]:
    global_words: list[dict[str, Any]] = []
    warned_assets: set[str] = set()
    for seg in clip_map:
        src_words = _extract_transcript_words(aligned_transcripts, seg['asset'])
        if not src_words:
            if warn_missing and seg['asset'] not in warned_assets:
                warned_assets.add(seg['asset'])
                warnings.append({
                    'code': 'missing_aligned_transcript',
                    'field': 'captions',
                    'item_id': seg['asset'],
                    'message': f'No aligned transcript for asset {seg["asset"]!r}; captions omitted without fabricating speech',
                })
            continue
        for w in src_words:
            if w['end'] <= seg['src_start'] + 0.01 or w['start'] >= seg['src_end'] - 0.01:
                continue
            ca = max(seg['src_start'], w['start'])
            cb = min(seg['src_end'], w['end'])
            if cb <= ca + 0.005:
                continue
            ga = round(seg['global_start'] + (ca - seg['src_start']) / seg['speed'], 4)
            gb = round(seg['global_start'] + (cb - seg['src_start']) / seg['speed'], 4)
            if gb <= ga:
                continue
            global_words.append({
                **w,
                'start': ga,
                'end': gb,
                '_clip_idx': seg['clip_idx'],
                '_clip_id': seg['clip_id'],
                '_origin_clip_id': seg['origin_clip_id'],
            })
    return global_words


def _compile_caption_track(
    captions_cfg: dict[str, Any] | None,
    pack: dict[str, Any],
    aspect: str,
    global_words: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    cfg = captions_cfg or {}
    enabled = bool(cfg.get('enabled', True))
    p_cap = pack['captions']

    raw_y = float(cfg['y']) if _is_finite_num(cfg.get('y')) else float(p_cap['safe_y_pct'])
    y = max(tv2.CHEST_SAFE_Y_MIN, min(tv2.CHEST_SAFE_Y_MAX, raw_y))
    if y != raw_y:
        warnings.append({
            'code': 'caption_y_clamped',
            'field': 'captions.y',
            'item_id': None,
            'message': f'Caption y={raw_y}% clamped to chest safe zone [{tv2.CHEST_SAFE_Y_MIN}..{tv2.CHEST_SAFE_Y_MAX}%] -> {y}%',
        })

    theme = cfg.get('theme') or p_cap['theme']
    max_words = int(cfg.get('max_words_per_chunk', p_cap['max_words_per_chunk']))
    max_chars = 28 if aspect == '9:16' else 44
    emphasis_raw = cfg.get('emphasis_words') or []
    emphasis_set = {_norm_word(w) for w in emphasis_raw if str(w).strip()} | {str(w).strip() for w in emphasis_raw if str(w).strip()}

    phrases: list[dict[str, Any]] = []
    if enabled and cfg.get('source', 'aligned_transcript') == 'aligned_transcript' and global_words:
        chunks = _chunk_arabic_words(global_words, max_words=max_words, max_chars=max_chars)
        for idx, chunk in enumerate(chunks):
            loud_idx = _select_one_loud_word(chunk, emphasis_set)
            p_text = ' '.join(w['text'] for w in chunk)
            p_start = chunk[0]['start']
            p_end = max(chunk[-1]['end'], p_start + 0.05)
            p_words = []
            for wi, w in enumerate(chunk):
                is_loud = (wi == loud_idx)
                w_item: dict[str, Any] = {
                    'text': w['text'],
                    'start': w['start'],
                    'end': w['end'],
                    'emphasis': is_loud,
                    'accent': is_loud,
                }
                if 'confidence' in w:
                    w_item['confidence'] = w['confidence']
                if 'needs_review' in w:
                    w_item['needs_review'] = w['needs_review']
                p_words.append(w_item)
            phrases.append({
                'id': f'cap_{idx + 1:04d}',
                'start': round(p_start, 4),
                'end': round(p_end, 4),
                'text': p_text,
                'bidiText': tv2.wrap_bidi_rtl(p_text),
                'words': p_words,
            })

    return {
        'enabled': enabled,
        'theme': theme,
        'font': p_cap['font'],
        'emphasisFont': p_cap['emphasisFont'],
        'fontWeight': p_cap['fontWeight'],
        'emphasisWeight': p_cap['emphasisWeight'],
        'fontSize': p_cap['fontSize'],
        'x': p_cap['x_pct'],
        'y': round(y, 2),
        'maxWidthPct': p_cap['max_width_pct'],
        'color': p_cap['color'],
        'emphasisColor': p_cap['emphasisColor'],
        'accentBg': p_cap['accent_bg'],
        'dir': 'rtl',
        'lineHeight': p_cap['line_height'],
        'isolation': True,
        'phrases': phrases,
    }


def compile_edit_spec(
    spec: dict[str, Any],
    project_memory: dict[str, Any] | None = None,
    aligned_transcripts: dict[str, Any] | None = None,
    media_analysis: dict[str, Any] | None = None,
    existing_work: dict[str, Any] | None = None,
    data_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Deterministically compile a compact `sadeq.edit_spec.v1` into an editable Timeline v2 work (<50ms)."""
    t0 = time.perf_counter()

    check = validate_edit_spec(spec, data_dir=data_dir)
    if not check['ok']:
        raise tv2.ValidationError(check['errors'][0]['message'], errors=check['errors'])

    warnings: list[dict[str, Any]] = [
        {'code': 'spec_warning', **w} for w in check['warnings']
    ]

    norm_spec = copy.deepcopy(spec)
    norm_spec.setdefault('schema_version', EDIT_SPEC_VERSION)
    aspect = norm_spec.get('aspect', norm_spec.get('ratio', '9:16'))
    pack = style_packs.get_style_pack(norm_spec['style_pack'], project_memory=project_memory, data_dir=data_dir)
    palette = pack['palette']
    guard = pack['pacing_guardrails']

    # 1. Partition A-roll clips vs inline B-roll clips & apply optional silence tightening
    a_roll_raw: list[dict[str, Any]] = []
    inline_b_roll: list[dict[str, Any]] = []
    for idx, c in enumerate(norm_spec['clips']):
        c_copy = copy.deepcopy(c)
        c_copy['id'] = str(c_copy.get('id') or f'c{idx + 1}')
        if c_copy.get('role') == 'b_roll' and ('overlay_on' in c_copy or 'at' in c_copy):
            inline_b_roll.append(c_copy)
        else:
            a_roll_raw.append(c_copy)

    # Normalize & optionally tighten silences on A-roll clips
    compiled_timeline: list[dict[str, Any]] = []
    for idx, c in enumerate(a_roll_raw):
        default_cam = copy.deepcopy(pack['motion']['default_camera'])
        clip_obj: dict[str, Any] = {
            'id': c['id'],
            'asset': c['asset'],
            'start': round(float(c['start']), 4),
            'end': round(float(c['end']), 4),
            'text': str(c.get('text', ''))[:90],
            'motion': 'inherit',
            'textY': pack['captions']['safe_y_pct'],
            'mute': bool(c.get('mute', False)),
            'role': c.get('role', 'a_roll'),
            'speed': round(float(c.get('speed', 1.0)), 4),
            'camera': c.get('camera') if isinstance(c.get('camera'), dict) else default_cam,
            'color': {
                'preset': pack['color_grade']['preset'],
                'exposure': 0.0,
                'contrast': 1.0,
                'saturation': 1.0,
                'grain': 0.0,
                'halation': 0.0,
                'vignette': 0.0,
                'matchWhiteBalance': pack['color_grade']['match_footage_white_balance'],
                **(c.get('color') if isinstance(c.get('color'), dict) else {}),
            },
            'audioGain': round(float(c.get('audio_gain', c.get('audioGain', 0.0))), 2),
            'audioLeadMs': round(float(c.get('j_cut_ms', c.get('audioLeadMs', 0.0))), 1),
            'audioLagMs': round(float(c.get('l_cut_ms', c.get('audioLagMs', 0.0))), 1),
        }

        if 'transition_out' in c or 'transitionOut' in c:
            clip_obj['transitionOut'] = _normalize_transition_spec(c.get('transitionOut', c.get('transition_out')))
        elif idx < len(a_roll_raw) - 1:
            clip_obj['transitionOut'] = copy.deepcopy(pack['motion']['default_transition'])
        else:
            clip_obj['transitionOut'] = {'type': 'cut', 'duration': 0.0}

        if 'transition_in' in c or 'transitionIn' in c:
            tr_in = _normalize_transition_spec(c.get('transitionIn', c.get('transition_in')))
            clip_obj['transitionIn'] = tr_in
            # Map transition_in onto preceding clip's transitionOut for clean sequential bridges
            if compiled_timeline:
                compiled_timeline[-1]['transitionOut'] = tr_in

        if c.get('tighten_silences'):
            src_words = _extract_transcript_words(aligned_transcripts, c['asset'])
            clamp_pair = c.get('silence_clamp_ms') or guard['silence_clamp_ms']
            if isinstance(clamp_pair, (int, float)):
                clamp_tuple = (float(clamp_pair), float(clamp_pair))
            else:
                clamp_tuple = (float(clamp_pair[0]), float(clamp_pair[1]))
            sub_clips = _tighten_clip_silences(clip_obj, src_words, clamp_tuple)
            compiled_timeline.extend(sub_clips)
        else:
            compiled_timeline.append(clip_obj)

    clip_map, total_duration = _build_clip_timings(compiled_timeline)

    # 2. Build global aligned words & decoupled caption_track
    captions_cfg = norm_spec.get('captions')
    global_words = _build_global_words(
        clip_map,
        aligned_transcripts,
        warnings,
        warn_missing=bool(captions_cfg is None or captions_cfg.get('enabled', True)),
    )
    caption_track = _compile_caption_track(captions_cfg, pack, aspect, global_words, warnings)

    # 3. Compile V2 B-roll cutaways (both inline b_roll clips and explicit spec['v2_clips'])
    compiled_v2_clips: list[dict[str, Any]] = []
    for bc in inline_b_roll:
        at_t = None
        if 'overlay_on' in bc and _is_finite_num(bc.get('at_source_t')):
            at_t = _source_time_to_global(clip_map, str(bc['overlay_on']), float(bc['at_source_t']))
        if at_t is None:
            at_t = float(bc.get('at', 0.0)) if _is_finite_num(bc.get('at')) else 0.0
        s_in, s_out = float(bc['start']), float(bc['end'])
        compiled_v2_clips.append({
            'id': bc['id'],
            'asset': bc['asset'],
            'start': round(s_in, 4),
            'end': round(s_out, 4),
            'at': round(max(0.0, at_t), 4),
            'duration': round(float(bc.get('duration', s_out - s_in)), 4),
            'mode': bc.get('mode', 'cutaway'),
            'jCutMs': round(float(bc.get('j_cut_ms', bc.get('jCutMs', guard['default_jcut_ms']))), 1),
            'mute': bool(bc.get('mute', True)),
        })

    for idx, vc in enumerate(norm_spec.get('v2_clips') or []):
        vid = str(vc.get('id') or f'v2_{idx + 1:03d}')
        s_in, s_out = float(vc['start']), float(vc['end'])
        if _is_finite_num(vc.get('at')):
            at_t = float(vc['at'])
        elif vc.get('at_clip'):
            base = next((m['global_start'] for m in clip_map if m['clip_id'] == vc['at_clip'] or m['origin_clip_id'] == vc['at_clip']), 0.0)
            at_t = base + (float(vc.get('offset', 0.0)) if _is_finite_num(vc.get('offset')) else 0.0)
        else:
            at_t = 0.0
        row: dict[str, Any] = {
            'id': vid,
            'asset': vc['asset'],
            'start': round(s_in, 4),
            'end': round(s_out, 4),
            'at': round(max(0.0, at_t), 4),
            'duration': round(float(vc.get('duration', s_out - s_in)), 4),
            'mode': vc.get('mode', 'cutaway'),
            'jCutMs': round(float(vc.get('j_cut_ms', vc.get('jCutMs', guard['default_jcut_ms']))), 1),
            'mute': bool(vc.get('mute', True)),
        }
        if 'pip_rect' in vc or 'pipRect' in vc:
            row['pipRect'] = copy.deepcopy(vc.get('pipRect', vc.get('pip_rect')))
        compiled_v2_clips.append(row)

    # 4. Preserve manual `locked: true` layers from existing_work and register them as spatial obstacles
    preserved_locked: list[dict[str, Any]] = []
    occupied_boxes: list[dict[str, Any]] = []
    locked_ids: set[str] = set()
    if isinstance(existing_work, dict):
        for lyr in existing_work.get('layers', []):
            if isinstance(lyr, dict) and lyr.get('locked') is True:
                kept = copy.deepcopy(lyr)
                preserved_locked.append(kept)
                locked_ids.add(str(kept.get('id', '')))
                occupied_boxes.append({
                    'x': float(kept.get('x', 50.0)),
                    'y': float(kept.get('y', 50.0)),
                    'w': float(kept.get('width', 40.0)),
                    'h': float(kept.get('height', 14.0)),
                    'start': float(kept.get('start', 0.0)),
                    'end': float(kept.get('end', total_duration or 10.0)),
                })

    # 5. Compile semantic beats[] macros deterministically
    compiled_layers: list[dict[str, Any]] = []
    compiled_sfx: list[dict[str, Any]] = []
    zoom_events: list[float] = []
    audio_music: dict[str, Any] | None = None
    audio_vo: dict[str, Any] | None = None

    # Top-level optional music / voiceover shortcuts
    if isinstance(norm_spec.get('music'), dict):
        m_in = norm_spec['music']
        audio_music = {
            'enabled': bool(m_in.get('enabled', True)),
            'asset': m_in.get('asset'),
            'path': m_in.get('path'),
            'volumeDb': float(m_in.get('volume_db', m_in.get('volumeDb', pack['audio_mix']['music_volume_db']))),
            'duckDb': float(m_in.get('duck_db', m_in.get('duckDb', pack['audio_mix']['music_duck_db']))),
            'fadeIn': float(m_in.get('fade_in', m_in.get('fadeIn', 0.6))),
            'fadeOut': float(m_in.get('fade_out', m_in.get('fadeOut', 1.2))),
            'startOffset': float(m_in.get('start_offset', m_in.get('startOffset', 0.0))),
        }
    if isinstance(norm_spec.get('voiceover'), dict):
        vo_in = norm_spec['voiceover']
        audio_vo = copy.deepcopy(vo_in)
        audio_vo.setdefault('enabled', True)

    normalized_beats: list[dict[str, Any]] = []
    clip_by_id = {c['id']: c for c in compiled_timeline}

    for idx, raw_beat in enumerate(norm_spec.get('beats') or []):
        beat = copy.deepcopy(raw_beat)
        beat['id'] = str(beat.get('id') or f'beat_{idx + 1}')
        normalized_beats.append(beat)

        res = _compile_single_beat(
            beat,
            pack=pack,
            aspect=aspect,
            clip_map=clip_map,
            total_duration=total_duration,
            global_words=global_words,
            media_analysis=media_analysis,
            caption_enabled=caption_track['enabled'],
            caption_y=caption_track['y'],
            occupied_boxes=occupied_boxes,
            warnings=warnings,
        )
        for lyr in res['layers']:
            if lyr['id'] in locked_ids:
                lyr['id'] = _stable_id('lyr', f"{lyr['id']}|dedup|{idx}")
            compiled_layers.append(lyr)
        compiled_v2_clips.extend(res['v2_clips'])
        compiled_sfx.extend(res['sfx'])
        if res['camera_patch'] and res['camera_patch']['clip_id'] in clip_by_id:
            clip_by_id[res['camera_patch']['clip_id']]['camera'] = res['camera_patch']['camera']
            zoom_events.append(res['camera_patch']['global_at'])
        if res['music'] is not None:
            audio_music = res['music']
        if res['voiceover'] is not None:
            audio_vo = res['voiceover']

    norm_spec['beats'] = normalized_beats

    # Add transition SFX for clips whose transitionOut defines an sfx preset
    for seg, clip in zip(clip_map, compiled_timeline):
        tr = clip.get('transitionOut')
        if isinstance(tr, dict) and tr.get('sfx') and tr.get('type', 'cut') != 'cut':
            compiled_sfx.append({
                'id': _stable_id('tr_sfx', f'{clip["id"]}|{tr["sfx"]}|{seg["global_end"]}'),
                'preset': str(tr['sfx']),
                'at': round(max(0.0, seg['global_end'] - float(tr.get('duration', 0.25)) / 2.0), 4),
                'volumeDb': pack['audio_mix']['sfx_headroom_db'],
                'pitchJitter': pack['audio_mix']['sfx_pitch_jitter'],
                'sourceMacroId': clip.get('sourceMacroId'),
            })

    # 6. Pacing cooldowns & breathing valley checks
    _check_pacing_guardrails(normalized_beats, compiled_layers, zoom_events, total_duration, pack, warnings)

    # Strip internal helper keys from timeline clips
    for c in compiled_timeline:
        c.pop('_origin_clip_id', None)

    all_layers = preserved_locked + compiled_layers
    auto_velocity_sfx = bool(
        norm_spec.get(
            'auto_velocity_sfx',
            norm_spec.get('autoVelocitySfx', pack['audio_mix'].get('velocity_sfx', False)),
        )
    )
    work_candidate: dict[str, Any] = {
        'schema_version': tv2.SCHEMA_VERSION,
        'style_pack': pack['id'],
        'ratio': aspect,
        'renderer': norm_spec.get('renderer', 'hybrid'),
        'typography': {
            'font': pack['typography']['display_font'],
            'style': 'classic',
        },
        'profile_colors': [palette['brand_primary'], palette['primary_accent']],
        'timeline': compiled_timeline,
        'v2_clips': compiled_v2_clips,
        'caption_track': caption_track,
        'layers': all_layers,
        'audio_tracks': {
            'voiceover': audio_vo,
            'music': audio_music,
            'sfx': compiled_sfx,
            'targetLufs': pack['audio_mix']['target_lufs'],
            'autoVelocitySfx': auto_velocity_sfx,
        },
        'autoVelocitySfx': auto_velocity_sfx,
        'film_finish': copy.deepcopy(pack['film_finish']),
        'font_css': typography.css_font_faces(pack['font_families']),
        'edit_spec': norm_spec,
        'warnings': warnings,
    }

    # Preserve all 4 optimistic conflict tokens verbatim (spec overrides existing_work)
    for token_key in tv2.CONFLICT_TOKEN_KEYS:
        if token_key in norm_spec:
            work_candidate[token_key] = copy.deepcopy(norm_spec[token_key])
        elif isinstance(existing_work, dict) and token_key in existing_work:
            work_candidate[token_key] = copy.deepcopy(existing_work[token_key])

    validated = tv2.validate_work_v2(work_candidate)
    validated['warnings'] = warnings
    validated['craft_score'] = check.get('craft_score', 100)
    validated['craft_grade'] = check.get('craft_grade', 'polished')
    validated['slop_warnings'] = check.get('slop_warnings', [])
    validated['compile_ms'] = round((time.perf_counter() - t0) * 1000.0, 3)
    return validated


def patch_beat(
    work: dict[str, Any],
    beat_id: str,
    changes: dict[str, Any],
    project_memory: dict[str, Any] | None = None,
    aligned_transcripts: dict[str, Any] | None = None,
    media_analysis: dict[str, Any] | None = None,
    data_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Surgically update a single macro/beat without rewriting unrelated layers or locked items."""
    if not isinstance(work, dict):
        raise tv2.ValidationError('Work must be a dict', field='work', item_id=beat_id)
    if not isinstance(beat_id, str) or not beat_id.strip():
        raise tv2.ValidationError('beat_id must be a non-empty string', field='beat_id')
    if not isinstance(changes, dict):
        raise tv2.ValidationError('changes must be an object', field='changes', item_id=beat_id)

    patched = copy.deepcopy(work)
    warnings: list[dict[str, Any]] = list(patched.get('warnings', []))
    edit_spec = patched.get('edit_spec') if isinstance(patched.get('edit_spec'), dict) else None

    # Check if any existing layer owned by beat_id was manually locked by the user
    locked_for_beat = [
        l for l in patched.get('layers', [])
        if l.get('sourceMacroId') == beat_id and l.get('locked') is True
    ]

    beat_obj = None
    beat_idx = None
    if edit_spec and isinstance(edit_spec.get('beats'), list):
        for i, b in enumerate(edit_spec['beats']):
            if isinstance(b, dict) and b.get('id') == beat_id:
                beat_obj = b
                beat_idx = i
                break

    if beat_obj is not None:
        # Merge surgical changes into the beat spec (supporting convenient `delay` shift!)
        prev_existing = next(
            (l for l in patched.get('layers', []) if l.get('sourceMacroId') == beat_id),
            next((c for c in patched.get('v2_clips', []) if c.get('sourceMacroId') == beat_id), None),
        )
        prev_start = float(prev_existing['start'] if 'start' in prev_existing else prev_existing.get('at', 0.0)) if prev_existing else None

        updated_beat = copy.deepcopy(beat_obj)
        delay_sec = float(changes['delay']) if _is_finite_num(changes.get('delay')) else 0.0
        for k, v in changes.items():
            if k in ('id', 'delay'):
                continue
            updated_beat[k] = copy.deepcopy(v)
        if delay_sec:
            if _is_finite_num(updated_beat.get('at')):
                updated_beat['at'] = round(max(0.0, float(updated_beat['at']) + delay_sec), 4)
            else:
                updated_beat['offset'] = round(float(updated_beat.get('offset', 0.0)) + delay_sec, 4)

        edit_spec['beats'][beat_idx] = copy.deepcopy(updated_beat)
        # Preserve anchor_word timing across patch_beat even when transcripts aren't re-supplied
        compile_beat = copy.deepcopy(updated_beat)
        if prev_start is not None and compile_beat.get('anchor_word') and aligned_transcripts is None and 'at' not in changes and 'anchor_word' not in changes:
            compile_beat['_fallback_at'] = round(max(0.0, prev_start + delay_sec), 4)

        if locked_for_beat:
            warnings.append({
                'code': 'locked_layer_preserved',
                'field': 'layers',
                'item_id': beat_id,
                'message': f'Beat {beat_id} has {len(locked_for_beat)} locked layer(s) preserved unchanged',
            })
            patched['warnings'] = warnings
            return tv2.validate_work_v2(patched)

        # Build effective project_memory fallback from work's own profile_colors if caller didn't pass one
        eff_memory = project_memory
        if eff_memory is None and isinstance(patched.get('profile_colors'), list):
            eff_memory = {'profile': {'colors': patched['profile_colors']}}

        pack_id = patched.get('style_pack') or edit_spec.get('style_pack') or 'studio-wall-depth'
        pack = style_packs.get_style_pack(pack_id, project_memory=eff_memory, data_dir=data_dir)
        aspect = patched.get('ratio', '9:16')
        clip_map, total_duration = _build_clip_timings(patched.get('timeline', []))
        global_words = _build_global_words(clip_map, aligned_transcripts, warnings, warn_missing=False)

        # Collect spatial boxes of OTHER layers so the patched beat still avoids collisions
        occupied_boxes = [
            {
                'x': float(l.get('x', 50.0)),
                'y': float(l.get('y', 50.0)),
                'w': float(l.get('width', 40.0)),
                'h': float(l.get('height', 14.0)),
                'start': float(l.get('start', 0.0)),
                'end': float(l.get('end', total_duration or 10.0)),
            }
            for l in patched.get('layers', [])
            if l.get('sourceMacroId') != beat_id
        ]

        cap = patched.get('caption_track') or {}
        res = _compile_single_beat(
            compile_beat,
            pack=pack,
            aspect=aspect,
            clip_map=clip_map,
            total_duration=total_duration,
            global_words=global_words,
            media_analysis=media_analysis,
            caption_enabled=bool(cap.get('enabled', False)),
            caption_y=float(cap.get('y', tv2.CHEST_SAFE_Y_DEFAULT)),
            occupied_boxes=occupied_boxes,
            warnings=warnings,
        )

        # Replace ONLY unlocked layers/v2_clips/sfx belonging to beat_id, preserving insertion position
        existing_layers = patched.get('layers', [])
        first_pos = next((i for i, l in enumerate(existing_layers) if l.get('sourceMacroId') == beat_id), len(existing_layers))
        kept_layers = [l for l in existing_layers if l.get('sourceMacroId') != beat_id or l.get('locked') is True]
        insert_at = min(first_pos, len(kept_layers))
        patched['layers'] = kept_layers[:insert_at] + res['layers'] + kept_layers[insert_at:]

        if 'v2_clips' in patched or res['v2_clips']:
            kept_v2 = [c for c in patched.get('v2_clips', []) if c.get('sourceMacroId') != beat_id]
            patched['v2_clips'] = kept_v2 + res['v2_clips']

        audio = patched.setdefault('audio_tracks', {'voiceover': None, 'music': None, 'sfx': [], 'targetLufs': -14.0})
        kept_sfx = [s for s in audio.get('sfx', []) if s.get('sourceMacroId') != beat_id]
        audio['sfx'] = kept_sfx + res['sfx']
        if res['music'] is not None:
            audio['music'] = res['music']
        if res['voiceover'] is not None:
            audio['voiceover'] = res['voiceover']

        if res['camera_patch'] and res['camera_patch']['clip_id']:
            for c in patched.get('timeline', []):
                if c.get('id') == res['camera_patch']['clip_id']:
                    c['camera'] = res['camera_patch']['camera']
                    break

        patched['warnings'] = warnings
        return tv2.validate_work_v2(patched)

    # Fallback mode: no edit_spec attached, directly patch unlocked items tagged with sourceMacroId == beat_id
    matched_any = False
    delay_sec = float(changes['delay']) if _is_finite_num(changes.get('delay')) else 0.0
    size_scale = float(changes['size_scale']) if _is_finite_num(changes.get('size_scale')) else 1.0

    for lyr in patched.get('layers', []):
        if lyr.get('sourceMacroId') != beat_id:
            continue
        matched_any = True
        if lyr.get('locked') is True:
            warnings.append({
                'code': 'locked_layer_preserved',
                'field': 'layers',
                'item_id': lyr.get('id'),
                'message': f'Locked layer {lyr.get("id")} skipped during patch_beat({beat_id})',
            })
            continue
        if delay_sec:
            lyr['start'] = round(max(0.0, float(lyr['start']) + delay_sec), 4)
            lyr['end'] = round(max(lyr['start'] + 0.05, float(lyr['end']) + delay_sec), 4)
        if size_scale != 1.0:
            if 'fontSize' in lyr:
                lyr['fontSize'] = round(float(lyr['fontSize']) * size_scale, 1)
            if 'width' in lyr:
                lyr['width'] = round(min(95.0, float(lyr['width']) * size_scale), 2)
        if 'duration' in changes and _is_finite_num(changes['duration']):
            lyr['end'] = round(float(lyr['start']) + float(changes['duration']), 4)
        for k, v in changes.items():
            if k in ('id', 'delay', 'size_scale', 'duration'):
                continue
            lyr[k] = copy.deepcopy(v)

    for c in patched.get('timeline', []):
        cam = c.get('camera')
        if isinstance(cam, dict) and cam.get('sourceMacroId') == beat_id:
            matched_any = True
            for k in ('mode', 'scale', 'anchorX', 'anchorY', 'driftAmp', 'driftHz', 'at', 'hold'):
                if k in changes:
                    cam[k] = changes[k]

    if not matched_any:
        raise tv2.ValidationError(f'Beat {beat_id!r} not found in work', field='beat_id', item_id=beat_id)

    patched['warnings'] = warnings
    return tv2.validate_work_v2(patched)
