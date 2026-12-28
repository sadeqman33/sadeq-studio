"""Timestamped interactive video review & AI feedback loop store for Sadeq Studio.

Persists per-work review notes strictly inside `<data_dir>/<pid>/works/<wid>/review_notes.json`
using atomic temp-file replacement (`os.replace`). Never touches source media.
"""
from __future__ import annotations

import copy
import datetime
import json
import math
import os
import re
import tempfile
import unicodedata
import uuid
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

CATEGORIES: tuple[str, ...] = (
    'caption',
    'card',
    'audio',
    'cut',
    'color',
    'general',
)

CATEGORY_LABELS_AR: dict[str, str] = {
    'caption': 'كابشن',
    'card': 'كارت وموشن',
    'audio': 'صوت وSFX',
    'cut': 'قص وتوقيت',
    'color': 'ألوان وعزل',
    'general': 'عام',
}

NOTE_STATUSES: tuple[str, ...] = ('open', 'resolved')

WORKFLOW_STATUSES: tuple[str, ...] = (
    'in_progress',
    'needs_review',
    'approved',
    'rejected',
    'ready',
    'complete',
)

WORKFLOW_STATUS_LABELS_AR: dict[str, str] = {
    'in_progress': 'قيد العمل',
    'needs_review': 'بانتظار المراجعة',
    'approved': 'موافق عليه',
    'rejected': 'مرفوض',
    'ready': 'جاهز',
    'complete': 'مكتمل',
}

DECISION_VALUES: tuple[str, ...] = ('approved', 'rejected')

_SAFE_CHAT_URL_SCHEMES = ('http://', 'https://', 'conversation://', 'codex://', 'cursor://', 'claude://')

_SAFE_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_ARABIC_DIACRITICS_RE = re.compile(r'[\u064b-\u065f\u0670\u0640]')
_EPS = 1e-6


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def _is_finite(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _validate_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID_RE.fullmatch(value):
        raise ValueError(f'{label} غير صالح: {value!r}')
    return value


def _norm_word(word: Any) -> str:
    s = unicodedata.normalize('NFKC', str(word or '')).casefold().strip()
    s = _ARABIC_DIACRITICS_RE.sub('', s)
    s = s.translate(str.maketrans('أإآىة', 'ااايه'))
    s = re.sub(r'^[^\w\u0600-\u06FF%$€£¥+\-]+|[^\w\u0600-\u06FF%$€£¥+\-]+$', '', s)
    return s


def review_path(data_dir: str | Path, pid: str, wid: str) -> Path:
    """Return the safe, resolved path to `<data_dir>/<pid>/works/<wid>/review_notes.json`."""
    safe_pid = _validate_id(pid, 'معرّف المشروع')
    safe_wid = _validate_id(wid, 'معرّف الفيديو')
    base = Path(data_dir).resolve()
    target = (base / safe_pid / 'works' / safe_wid / 'review_notes.json').resolve()
    if not target.is_relative_to(base):
        raise ValueError('مسار ملف المراجعة خارج مجلد البيانات المسموح')
    return target


def _sanitize_source_chat(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('source_chat يجب أن يكون كائن JSON')
    out: dict[str, Any] = {}
    for k, max_len in (('tool', 64), ('label', 120), ('conversation_id', 128)):
        v = raw.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()[:max_len]
    raw_url = raw.get('url')
    if isinstance(raw_url, str) and raw_url.strip():
        u = raw_url.strip()[:500]
        if not u.lower().startswith(_SAFE_CHAT_URL_SCHEMES):
            raise ValueError('رابط المحادثة غير مسموح (يُقبل http/https/conversation فقط)')
        out['url'] = u
    return out or None


def _empty_review(pid: str, wid: str) -> dict[str, Any]:
    return {
        'schema_version': SCHEMA_VERSION,
        'project_id': pid,
        'work_id': wid,
        'approved': False,
        'approved_at': None,
        'approved_export': None,
        'decision': None,
        'decision_reason': None,
        'decision_at': None,
        'drive_archive': None,
        'workflow_status': None,
        'status_updated_at': None,
        'last_export_version': None,
        'source_chat': None,
        'pending_send': None,
        'notes': [],
    }


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix='.review_notes_',
        suffix='.tmp',
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _normalize_review_data(raw: Any, pid: str, wid: str) -> dict[str, Any]:
    base = _empty_review(pid, wid)
    if not isinstance(raw, dict):
        return base
    notes = raw.get('notes')
    if not isinstance(notes, list):
        notes = []
    clean_notes: list[dict[str, Any]] = []
    for n in notes:
        if not isinstance(n, dict) or not n.get('id'):
            continue
        clean_notes.append(copy.deepcopy(n))
    wf = raw.get('workflow_status')
    if wf not in WORKFLOW_STATUSES:
        wf = None
    try:
        sc_clean = _sanitize_source_chat(raw.get('source_chat'))
    except ValueError:
        sc_clean = None
    ps = raw.get('pending_send') if isinstance(raw.get('pending_send'), dict) else None
    raw_dec = raw.get('decision')
    if raw_dec in DECISION_VALUES:
        decision = str(raw_dec)
    elif bool(raw.get('approved', False)):
        decision = 'approved'
    elif wf == 'rejected':
        decision = 'rejected'
    else:
        decision = None
    dec_reason = raw.get('decision_reason')
    clean_reason = str(dec_reason).strip()[:1000] if isinstance(dec_reason, str) and dec_reason.strip() else None
    da_raw = raw.get('drive_archive')
    drive_archive = copy.deepcopy(da_raw) if isinstance(da_raw, dict) else None
    return {
        'schema_version': int(raw.get('schema_version') or SCHEMA_VERSION),
        'project_id': str(raw.get('project_id') or pid),
        'work_id': str(raw.get('work_id') or wid),
        'approved': bool(raw.get('approved', False)),
        'approved_at': raw.get('approved_at'),
        'approved_export': raw.get('approved_export'),
        'decision': decision,
        'decision_reason': clean_reason,
        'decision_at': raw.get('decision_at') or (raw.get('approved_at') if decision == 'approved' else None),
        'drive_archive': drive_archive,
        'workflow_status': wf,
        'status_updated_at': raw.get('status_updated_at'),
        'last_export_version': raw.get('last_export_version'),
        'source_chat': sc_clean,
        'pending_send': copy.deepcopy(ps),
        'notes': clean_notes,
    }


def _layer_summary_text(layer: dict[str, Any]) -> str:
    """Extract a concise human-readable label/snippet from any v1 or v2 layer."""
    for key in ('text', 'headline', 'title', 'speakerName'):
        val = layer.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:100]
    if layer.get('type') == 'glassStat':
        val = str(layer.get('value', '')).strip()
        lbl = str(layer.get('label', '')).strip()
        if val or lbl:
            return f'{val} {lbl}'.strip()[:100]
    if layer.get('type') == 'progressBar':
        lbl = str(layer.get('label', '')).strip()
        val = layer.get('value', layer.get('toValue'))
        unit = str(layer.get('unit', '%')).strip()
        return f'{lbl} ({val}{unit})'.strip()[:100]
    if layer.get('type') == 'chatMessage':
        hdr = str(layer.get('header', '')).strip()
        msgs = layer.get('messages') or []
        first = str(msgs[0].get('text', '') if isinstance(msgs[0], dict) else msgs[0]).strip() if msgs else ''
        return f'{hdr}: {first}'.strip(': ')[:100]
    if layer.get('type') == 'dataChart':
        title = str(layer.get('title', '')).strip()
        bars = layer.get('bars') or []
        return f'{title} ({len(bars)} أعمدة)'.strip()[:100]
    items = layer.get('items')
    if isinstance(items, list) and items:
        first = items[0]
        if isinstance(first, dict):
            txt = str(first.get('text', '')).strip()
        else:
            txt = str(first).strip()
        if txt:
            suffix = f' (+{len(items) - 1})' if len(items) > 1 else ''
            return (txt + suffix)[:100]
    bullets = layer.get('bullets')
    if isinstance(bullets, list) and bullets:
        return str(bullets[0]).strip()[:100]
    return str(layer.get('name') or layer.get('type') or '')[:100]


def _beat_summary(beat: dict[str, Any]) -> str:
    """Extract concise summary text for an edit_spec beat."""
    for key in ('headline', 'title', 'text', 'quote', 'speaker_name', 'speakerName', 'label', 'name'):
        val = beat.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:100]
    if beat.get('value') is not None:
        lbl = str(beat.get('label', '')).strip()
        return f'{beat["value"]} {lbl}'.strip()[:100]
    tags = beat.get('tags') or beat.get('items')
    if isinstance(tags, list) and tags:
        first = tags[0]
        txt = str(first.get('text', '') if isinstance(first, dict) else first).strip()
        if txt:
            return txt[:100]
    anchor = beat.get('anchor_word')
    if isinstance(anchor, str) and anchor.strip():
        return f'عند كلمة «{anchor.strip()}»'
    return str(beat.get('macro') or '')


def _build_clip_map(work: dict[str, Any]) -> tuple[list[dict[str, Any]], float]:
    """Compute cumulative timeline windows for all clips in `work['timeline']`."""
    raw_tl = work.get('timeline')
    if not isinstance(raw_tl, list):
        return [], 0.0
    mapped: list[dict[str, Any]] = []
    cursor = 0.0
    for idx, clip in enumerate(raw_tl):
        if not isinstance(clip, dict):
            continue
        src_start = float(clip.get('start', 0.0)) if _is_finite(clip.get('start')) else 0.0
        src_end = float(clip.get('end', src_start)) if _is_finite(clip.get('end')) else src_start
        raw_speed = clip.get('speed', 1.0)
        speed = float(raw_speed) if _is_finite(raw_speed) and float(raw_speed) > 0 else 1.0
        src_span = max(0.0, src_end - src_start)
        tl_dur = src_span / speed
        tl_start = cursor
        tl_end = cursor + tl_dur
        clip_id = str(clip.get('id') or f'clip_{idx + 1:03d}')
        mapped.append({
            'clip_index': idx,
            'clip_id': clip_id,
            'origin_clip_id': str(clip.get('_origin_clip_id') or clip_id),
            'asset': clip.get('asset'),
            'src_start': src_start,
            'src_end': src_end,
            'speed': speed,
            'tl_start': tl_start,
            'tl_end': tl_end,
            'raw': clip,
        })
        cursor = tl_end
    return mapped, cursor


def _all_caption_words(work: dict[str, Any]) -> list[dict[str, Any]]:
    cap = work.get('caption_track')
    if not isinstance(cap, dict):
        return []
    words: list[dict[str, Any]] = []
    for phrase in cap.get('phrases') or []:
        if not isinstance(phrase, dict):
            continue
        for w in phrase.get('words') or []:
            if isinstance(w, dict) and _is_finite(w.get('start')) and _is_finite(w.get('end')):
                words.append(w)
    return words


def resolve_context_at_time(work: dict[str, Any] | None, t: float) -> dict[str, Any]:
    """Resolve active clip, source_t (respecting speed), caption phrase, layers, and beats at timeline time `t`."""
    if not _is_finite(t) or float(t) < 0.0:
        raise ValueError(f'الوقت غير صالح: {t!r}')
    ts = round(float(t), 4)

    empty: dict[str, Any] = {
        't': ts,
        'clip_index': None,
        'clip_id': None,
        'asset': None,
        'source_t': None,
        'speed': None,
        'clip_timeline_start': None,
        'clip_timeline_end': None,
        'caption_phrase': None,
        'active_layers': [],
        'active_beats': [],
        'active_v2_clips': [],
        'active_sfx': [],
    }
    if not isinstance(work, dict):
        return empty

    # 1. Active timeline clip & exact source_t respecting clip speed and cumulative durations
    clip_map, total_duration = _build_clip_map(work)
    active_seg: dict[str, Any] | None = None
    last_idx = len(clip_map) - 1
    for i, seg in enumerate(clip_map):
        if i < last_idx:
            if seg['tl_start'] - _EPS <= ts < seg['tl_end'] - _EPS:
                active_seg = seg
                break
        else:
            if seg['tl_start'] - _EPS <= ts <= seg['tl_end'] + _EPS:
                active_seg = seg
                break

    if active_seg is not None:
        local_t = max(0.0, ts - active_seg['tl_start'])
        raw_source_t = active_seg['src_start'] + local_t * active_seg['speed']
        clamped_source_t = max(active_seg['src_start'], min(active_seg['src_end'], raw_source_t))
        empty['clip_index'] = active_seg['clip_index']
        empty['clip_id'] = active_seg['clip_id']
        empty['asset'] = active_seg['asset']
        empty['source_t'] = round(clamped_source_t, 4)
        empty['speed'] = round(active_seg['speed'], 4)
        empty['clip_timeline_start'] = round(active_seg['tl_start'], 4)
        empty['clip_timeline_end'] = round(active_seg['tl_end'], 4)

    # 2. Active V2 B-roll / PiP clips
    active_v2: list[dict[str, Any]] = []
    active_macro_ids: set[str] = set()
    for vc in work.get('v2_clips') or []:
        if not isinstance(vc, dict):
            continue
        if not _is_finite(vc.get('at')):
            continue
        at_val = float(vc['at'])
        dur = float(vc['duration']) if _is_finite(vc.get('duration')) else (
            max(0.0, float(vc.get('end', 0.0)) - float(vc.get('start', 0.0)))
            if _is_finite(vc.get('start')) and _is_finite(vc.get('end')) else 0.0
        )
        if at_val - _EPS <= ts <= at_val + dur + _EPS:
            if vc.get('sourceMacroId'):
                active_macro_ids.add(str(vc['sourceMacroId']))
            active_v2.append({
                'id': vc.get('id'),
                'asset': vc.get('asset'),
                'mode': vc.get('mode', 'cutaway'),
                'at': round(at_val, 4),
                'duration': round(dur, 4),
                'sourceMacroId': vc.get('sourceMacroId'),
            })
    empty['active_v2_clips'] = active_v2

    # Active clip / camera macro linkage
    if active_seg is not None:
        raw_clip = active_seg['raw']
        if raw_clip.get('sourceMacroId'):
            active_macro_ids.add(str(raw_clip['sourceMacroId']))
        cam = raw_clip.get('camera')
        if isinstance(cam, dict) and cam.get('sourceMacroId'):
            cam_at = cam.get('at')
            cam_hold = cam.get('hold')
            if _is_finite(cam_at):
                c_start = float(cam_at)
                c_end = c_start + (float(cam_hold) if _is_finite(cam_hold) else max(0.5, active_seg['tl_end'] - c_start))
                if c_start - _EPS <= ts <= c_end + _EPS:
                    active_macro_ids.add(str(cam['sourceMacroId']))
            else:
                active_macro_ids.add(str(cam['sourceMacroId']))

    # 3. Active caption_phrase from caption_track.phrases
    cap = work.get('caption_track')
    if isinstance(cap, dict) and cap.get('enabled', True) is not False:
        phrases = cap.get('phrases') or []
        chosen_phrase: dict[str, Any] | None = None
        for p in phrases:
            if not isinstance(p, dict):
                continue
            if not (_is_finite(p.get('start')) and _is_finite(p.get('end'))):
                continue
            ps, pe = float(p['start']), float(p['end'])
            if ps - _EPS <= ts <= pe + _EPS:
                # Prefer strict [start, end) match over an outgoing phrase ending right at ts
                if chosen_phrase is None or (ps - _EPS <= ts < pe - _EPS):
                    chosen_phrase = p
                    if ps - _EPS <= ts < pe - _EPS:
                        break
        if chosen_phrase is not None:
            active_word: str | None = None
            for w in chosen_phrase.get('words') or []:
                if isinstance(w, dict) and _is_finite(w.get('start')) and _is_finite(w.get('end')):
                    if float(w['start']) - _EPS <= ts <= float(w['end']) + _EPS:
                        active_word = str(w.get('text', '')).strip() or None
                        break
            phrase_info: dict[str, Any] = {
                'id': chosen_phrase.get('id'),
                'start': round(float(chosen_phrase['start']), 4),
                'end': round(float(chosen_phrase['end']), 4),
                'text': str(chosen_phrase.get('text', '')),
            }
            if chosen_phrase.get('subline'):
                phrase_info['subline'] = str(chosen_phrase['subline'])
            if active_word:
                phrase_info['active_word'] = active_word
            empty['caption_phrase'] = phrase_info

    # 4. Active layers
    active_layers: list[dict[str, Any]] = []
    for layer in work.get('layers') or []:
        if not isinstance(layer, dict):
            continue
        if layer.get('enabled', True) is False:
            continue
        if not (_is_finite(layer.get('start')) and _is_finite(layer.get('end'))):
            continue
        ls, le = float(layer['start']), float(layer['end'])
        if ls - _EPS <= ts <= le + _EPS:
            macro_id = layer.get('sourceMacroId')
            if macro_id:
                active_macro_ids.add(str(macro_id))
            active_layers.append({
                'id': layer.get('id'),
                'type': layer.get('type'),
                'name': str(layer.get('name') or layer.get('type') or ''),
                'sourceMacroId': macro_id,
                'start': round(ls, 4),
                'end': round(le, 4),
                'zPlane': layer.get('zPlane'),
                'text': _layer_summary_text(layer),
            })
    empty['active_layers'] = active_layers

    # 5. Active SFX near timestamp (±0.5s window)
    audio_tracks = work.get('audio_tracks')
    active_sfx: list[dict[str, Any]] = []
    if isinstance(audio_tracks, dict):
        for sfx in audio_tracks.get('sfx') or []:
            if not isinstance(sfx, dict) or not _is_finite(sfx.get('at')):
                continue
            sfx_at = float(sfx['at'])
            if abs(sfx_at - ts) <= 0.5 + _EPS:
                if sfx.get('sourceMacroId'):
                    active_macro_ids.add(str(sfx['sourceMacroId']))
                active_sfx.append({
                    'id': sfx.get('id'),
                    'preset': sfx.get('preset'),
                    'at': round(sfx_at, 4),
                    'volumeDb': sfx.get('volumeDb'),
                    'sourceMacroId': sfx.get('sourceMacroId'),
                })
    empty['active_sfx'] = active_sfx

    # 6. Matching edit_spec.beats (prefer compiled sourceMacroId windows, fall back to direct beat timing)
    compiled_beat_windows: dict[str, tuple[float, float]] = {}
    for layer in work.get('layers') or []:
        if not isinstance(layer, dict) or layer.get('enabled', True) is False:
            continue
        mid = layer.get('sourceMacroId')
        if mid and _is_finite(layer.get('start')) and _is_finite(layer.get('end')):
            key = str(mid)
            ls, le = float(layer['start']), float(layer['end'])
            prev = compiled_beat_windows.get(key)
            compiled_beat_windows[key] = (min(prev[0], ls), max(prev[1], le)) if prev else (ls, le)
    for vc in work.get('v2_clips') or []:
        if not isinstance(vc, dict):
            continue
        mid = vc.get('sourceMacroId')
        if mid and _is_finite(vc.get('at')):
            key = str(mid)
            vs = float(vc['at'])
            vd = float(vc['duration']) if _is_finite(vc.get('duration')) else max(
                0.0, float(vc.get('end', 0.0)) - float(vc.get('start', 0.0))
            )
            ve = vs + vd
            prev = compiled_beat_windows.get(key)
            compiled_beat_windows[key] = (min(prev[0], vs), max(prev[1], ve)) if prev else (vs, ve)

    edit_spec = work.get('edit_spec')
    beats = edit_spec.get('beats') if isinstance(edit_spec, dict) else None
    active_beats: list[dict[str, Any]] = []
    seen_beat_ids: set[str] = set()
    if isinstance(beats, list):
        caption_words = _all_caption_words(work)
        for idx, beat in enumerate(beats):
            if not isinstance(beat, dict):
                continue
            bid = str(beat.get('id') or f'beat_{idx + 1}')
            if bid in seen_beat_ids:
                continue

            b_start: float | None = None
            b_end: float | None = None

            if bid in compiled_beat_windows:
                b_start, b_end = compiled_beat_windows[bid]
            elif _is_finite(beat.get('start')) and _is_finite(beat.get('end')):
                b_start = float(beat['start'])
                b_end = float(beat['end'])
            elif _is_finite(beat.get('at')):
                b_start = float(beat['at'])
                raw_dur = beat.get('duration')
                if not _is_finite(raw_dur) and beat.get('macro') == 'camera_punch_in':
                    raw_dur = beat.get('hold')
                dur = float(raw_dur) if _is_finite(raw_dur) and float(raw_dur) > 0 else 2.5
                b_end = b_start + dur
            elif beat.get('at_clip'):
                target_cid = str(beat['at_clip'])
                clip_matches = [
                    m for m in clip_map
                    if m['clip_id'] == target_cid or m['origin_clip_id'] == target_cid
                ]
                primary = clip_matches[0] if clip_matches else None
                if primary is not None:
                    offset = float(beat.get('offset', 0.0)) if _is_finite(beat.get('offset')) else 0.0
                    anchor = beat.get('anchor_word')
                    anchor_hit: float | None = None
                    if isinstance(anchor, str) and anchor.strip():
                        target_norm = _norm_word(anchor)
                        clip_lo = primary['tl_start'] - 0.05
                        clip_hi = clip_matches[-1]['tl_end'] + 0.05
                        for w in caption_words:
                            ws = float(w['start'])
                            if not (clip_lo <= ws <= clip_hi):
                                continue
                            nw = _norm_word(w.get('text', ''))
                            if nw == target_norm or (target_norm and target_norm in nw):
                                anchor_hit = max(0.0, ws + offset)
                                break
                    b_start = anchor_hit if anchor_hit is not None else max(0.0, primary['tl_start'] + offset)
                    raw_dur = beat.get('duration')
                    if not _is_finite(raw_dur) and beat.get('macro') == 'camera_punch_in':
                        raw_dur = beat.get('hold')
                    if _is_finite(raw_dur) and float(raw_dur) > 0:
                        b_end = b_start + float(raw_dur)
                    else:
                        b_end = max(b_start + 0.1, clip_matches[-1]['tl_end'])

            matched_by_macro = bid in active_macro_ids
            matched_by_time = (
                b_start is not None
                and b_end is not None
                and (b_start - _EPS <= ts <= b_end + _EPS)
            )
            if matched_by_macro or matched_by_time:
                seen_beat_ids.add(bid)
                b_dur = round(max(0.0, b_end - b_start), 4) if (b_start is not None and b_end is not None) else None
                active_beats.append({
                    'id': bid,
                    'macro': beat.get('macro'),
                    'at': round(b_start, 4) if b_start is not None else None,
                    'duration': b_dur,
                    'summary': _beat_summary(beat),
                })

    empty['active_beats'] = active_beats
    return empty


def load_review(data_dir: str | Path, pid: str, wid: str) -> dict[str, Any]:
    """Load persisted review data for a specific project work, or return an empty schema v1 object."""
    path = review_path(data_dir, pid, wid)
    if not path.is_file():
        return _empty_review(pid, wid)
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return _empty_review(pid, wid)
    return _normalize_review_data(raw, pid, wid)


def _save_review(data_dir: str | Path, pid: str, wid: str, review_data: dict[str, Any]) -> dict[str, Any]:
    path = review_path(data_dir, pid, wid)
    normalized = _normalize_review_data(review_data, pid, wid)
    _atomic_write_json(path, normalized)
    return normalized


def _validate_coord(value: Any, name: str) -> float | None:
    if value is None:
        return None
    if not _is_finite(value):
        raise ValueError(f'إحداثي {name} غير صالح: {value!r}')
    v = float(value)
    if not (0.0 <= v <= 100.0):
        raise ValueError(f'إحداثي {name} لازم يكون بين 0 و 100')
    return round(v, 2)


def _validate_category(category: Any) -> str:
    if category is None or (isinstance(category, str) and not category.strip()):
        return 'general'
    cat = str(category).strip().lower()
    if cat not in CATEGORIES:
        raise ValueError(f'تصنيف الملاحظة غير مدعوم: {cat!r} (المتاح: {", ".join(CATEGORIES)})')
    return cat


def _validate_note_text(text: Any) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError('نص الملاحظة مطلوب')
    clean = text.strip()
    if len(clean) > 2000:
        raise ValueError('نص الملاحظة طويل جداً (الحد الأقصى 2000 حرف)')
    return clean


def add_note(
    data_dir: str | Path,
    pid: str,
    wid: str,
    work: dict[str, Any] | None,
    t: float,
    text: str,
    category: str = 'general',
    x: float | None = None,
    y: float | None = None,
    end_t: float | None = None,
    export_version: str | None = None,
) -> dict[str, Any]:
    """Create and atomically persist a timestamped review note with auto-resolved timeline context."""
    if not _is_finite(t) or float(t) < 0.0:
        raise ValueError(f'وقت الملاحظة غير صالح: {t!r}')
    t_val = round(float(t), 4)

    end_t_val: float | None = None
    if end_t is not None:
        if not _is_finite(end_t) or float(end_t) < t_val:
            raise ValueError('وقت نهاية الملاحظة لازم يكون أكبر أو يساوي وقت البداية')
        end_t_val = round(float(end_t), 4)

    x_val = _validate_coord(x, 'x')
    y_val = _validate_coord(y, 'y')
    cat = _validate_category(category)
    clean_text = _validate_note_text(text)
    exp_ver = str(export_version).strip()[:80] if isinstance(export_version, str) and export_version.strip() else None

    context = resolve_context_at_time(work, t_val)
    review = load_review(data_dir, pid, wid)

    note: dict[str, Any] = {
        'id': f'rn_{uuid.uuid4().hex[:10]}',
        't': t_val,
        'end_t': end_t_val,
        'x': x_val,
        'y': y_val,
        'category': cat,
        'text': clean_text,
        'export_version': exp_ver,
        'status': 'open',
        'resolution': None,
        'created_at': _now_iso(),
        'resolved_at': None,
        'context': context,
    }
    review['notes'].append(note)
    _save_review(data_dir, pid, wid, review)
    return copy.deepcopy(note)


def update_note(
    data_dir: str | Path,
    pid: str,
    wid: str,
    note_id: str,
    **fields: Any,
) -> dict[str, Any]:
    """Update mutable fields of an existing note and persist atomically. Returns the updated note."""
    review = load_review(data_dir, pid, wid)
    target = next((n for n in review['notes'] if n.get('id') == note_id), None)
    if target is None:
        raise ValueError(f'الملاحظة غير موجودة: {note_id}')

    allowed = {
        't', 'end_t', 'x', 'y', 'category', 'text',
        'export_version', 'status', 'resolution', 'resolved_at', 'context', 'work',
    }
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f'حقول غير مدعومة لتعديل الملاحظة: {sorted(unknown)}')

    work_for_context = fields.pop('work', None)
    time_changed = False

    if 't' in fields:
        if not _is_finite(fields['t']) or float(fields['t']) < 0.0:
            raise ValueError(f'وقت الملاحظة غير صالح: {fields["t"]!r}')
        target['t'] = round(float(fields['t']), 4)
        time_changed = True

    if 'end_t' in fields:
        et = fields['end_t']
        if et is None:
            target['end_t'] = None
        else:
            if not _is_finite(et) or float(et) < float(target['t']):
                raise ValueError('وقت نهاية الملاحظة لازم يكون أكبر أو يساوي وقت البداية')
            target['end_t'] = round(float(et), 4)
    elif target.get('end_t') is not None and float(target['end_t']) < float(target['t']):
        target['end_t'] = None

    if 'x' in fields:
        target['x'] = _validate_coord(fields['x'], 'x')
    if 'y' in fields:
        target['y'] = _validate_coord(fields['y'], 'y')
    if 'category' in fields:
        target['category'] = _validate_category(fields['category'])
    if 'text' in fields:
        target['text'] = _validate_note_text(fields['text'])
    if 'export_version' in fields:
        ev = fields['export_version']
        target['export_version'] = str(ev).strip()[:80] if isinstance(ev, str) and ev.strip() else None

    if 'status' in fields:
        st = str(fields['status']).strip().lower()
        if st not in NOTE_STATUSES:
            raise ValueError(f'حالة الملاحظة غير صالحة: {st!r}')
        target['status'] = st
        if st == 'resolved':
            if 'resolved_at' not in fields:
                target['resolved_at'] = target.get('resolved_at') or _now_iso()
        else:
            if 'resolved_at' not in fields:
                target['resolved_at'] = None
            if 'resolution' not in fields:
                target['resolution'] = None

    if 'resolution' in fields:
        res = fields['resolution']
        target['resolution'] = str(res).strip()[:1000] if isinstance(res, str) and res.strip() else None
    if 'resolved_at' in fields:
        target['resolved_at'] = fields['resolved_at']
    if 'context' in fields and isinstance(fields['context'], dict):
        target['context'] = copy.deepcopy(fields['context'])
    elif time_changed and isinstance(work_for_context, dict):
        target['context'] = resolve_context_at_time(work_for_context, target['t'])

    _save_review(data_dir, pid, wid, review)
    return copy.deepcopy(target)


def delete_note(data_dir: str | Path, pid: str, wid: str, note_id: str) -> dict[str, Any]:
    """Delete a note by ID and persist atomically. Returns the updated review object."""
    review = load_review(data_dir, pid, wid)
    before = len(review['notes'])
    review['notes'] = [n for n in review['notes'] if n.get('id') != note_id]
    if len(review['notes']) == before:
        raise ValueError(f'الملاحظة غير موجودة: {note_id}')
    return _save_review(data_dir, pid, wid, review)


def resolve_notes(
    data_dir: str | Path,
    pid: str,
    wid: str,
    note_ids: list[str] | tuple[str, ...] | set[str] | str,
    resolution: str = '',
    *,
    reopen: bool = False,
    status: str | None = None,
) -> dict[str, Any]:
    """Mark one or more notes as resolved (or re-open them when `reopen=True` or `status='open'`).

    Returns the updated review object.
    """
    if isinstance(note_ids, str):
        id_set = {note_ids} if note_ids.strip() else set()
    elif isinstance(note_ids, (list, tuple, set)):
        id_set = {str(i).strip() for i in note_ids if str(i).strip()}
    else:
        raise ValueError('note_ids لازم تكون قائمة معرّفات')

    if not id_set:
        raise ValueError('لازم تحدد ملاحظة وحدة على الأقل')

    target_status = 'open' if reopen or (isinstance(status, str) and status.strip().lower() == 'open') else 'resolved'
    if status is not None and str(status).strip().lower() not in NOTE_STATUSES:
        raise ValueError(f'حالة الملاحظة غير صالحة: {status!r}')

    clean_res = str(resolution).strip()[:1000] if isinstance(resolution, str) and resolution.strip() else None
    now = _now_iso()

    review = load_review(data_dir, pid, wid)
    matched = 0
    for note in review['notes']:
        if note.get('id') in id_set:
            matched += 1
            note['status'] = target_status
            if target_status == 'resolved':
                note['resolution'] = clean_res
                note['resolved_at'] = now
            else:
                note['resolution'] = None
                note['resolved_at'] = None

    if matched == 0:
        raise ValueError('ما لگيت أي ملاحظة مطابقة للمعرّفات المطلوبة')

    return _save_review(data_dir, pid, wid, review)


def set_approval(
    data_dir: str | Path,
    pid: str,
    wid: str,
    approved: bool = True,
    export_version: str | None = None,
) -> dict[str, Any]:
    """Approve or un-approve a work (locally only — never triggers external publication)."""
    review = load_review(data_dir, pid, wid)
    is_approved = bool(approved)
    now = _now_iso()
    review['approved'] = is_approved
    if is_approved:
        review['approved_at'] = now
        review['approved_export'] = (
            str(export_version).strip()[:80]
            if isinstance(export_version, str) and export_version.strip()
            else review.get('approved_export')
        )
        review['decision'] = 'approved'
        review['decision_at'] = now
        if review.get('workflow_status') in (None, 'in_progress', 'needs_review', 'rejected'):
            review['workflow_status'] = 'approved'
            review['status_updated_at'] = now
    else:
        review['approved_at'] = None
        review['approved_export'] = None
        if review.get('decision') == 'approved':
            review['decision'] = None
            review['decision_at'] = None
            review['decision_reason'] = None
        if review.get('workflow_status') in ('ready', 'approved'):
            review['workflow_status'] = 'needs_review'
            review['status_updated_at'] = now
    return _save_review(data_dir, pid, wid, review)


def set_decision(
    data_dir: str | Path,
    pid: str,
    wid: str,
    decision: str | None,
    *,
    reason: str | None = None,
    export_version: str | None = None,
) -> dict[str, Any]:
    """Record an explicit Approve / Reject / Clear decision on a work atomically."""
    raw = '' if decision is None else str(decision).strip().lower()
    now = _now_iso()
    clean_reason = str(reason).strip()[:1000] if isinstance(reason, str) and reason.strip() else None
    review = load_review(data_dir, pid, wid)

    if raw in ('approve', 'approved'):
        review['decision'] = 'approved'
        review['decision_reason'] = clean_reason
        review['decision_at'] = now
        review['approved'] = True
        review['approved_at'] = now
        if isinstance(export_version, str) and export_version.strip():
            review['approved_export'] = export_version.strip()[:80]
        review['workflow_status'] = 'approved'
        review['status_updated_at'] = now
        review['pending_send'] = None
    elif raw in ('reject', 'rejected'):
        review['decision'] = 'rejected'
        review['decision_reason'] = clean_reason
        review['decision_at'] = now
        review['approved'] = False
        review['approved_at'] = None
        review['approved_export'] = None
        review['workflow_status'] = 'rejected'
        review['status_updated_at'] = now
    elif raw in ('', 'clear', 'reset', 'none', 'null'):
        review['decision'] = None
        review['decision_reason'] = None
        review['decision_at'] = None
        review['approved'] = False
        review['approved_at'] = None
        review['approved_export'] = None
        if review.get('workflow_status') in ('approved', 'rejected'):
            review['workflow_status'] = 'needs_review'
            review['status_updated_at'] = now
    else:
        raise ValueError(f'القرار غير صالح: {decision!r} — المسموح: approve أو reject أو clear')

    return _save_review(data_dir, pid, wid, review)


def record_drive_archive(
    data_dir: str | Path,
    pid: str,
    wid: str,
    archive_meta: dict[str, Any] | None,
) -> dict[str, Any]:
    """Persist verified Google Drive archive metadata onto the work's review store atomically."""
    review = load_review(data_dir, pid, wid)
    review['drive_archive'] = copy.deepcopy(archive_meta) if isinstance(archive_meta, dict) else None
    return _save_review(data_dir, pid, wid, review)


def set_workflow_status(
    data_dir: str | Path,
    pid: str,
    wid: str,
    *,
    workflow_status: str | None = None,
    source_chat: dict[str, Any] | None = None,
    clear_source_chat: bool = False,
) -> dict[str, Any]:
    """Update a work's workflow pipeline status and/or linked origin chat metadata atomically."""
    review = load_review(data_dir, pid, wid)
    if workflow_status is not None:
        clean_st = str(workflow_status).strip().lower()
        if clean_st not in WORKFLOW_STATUSES:
            raise ValueError(f'حالة العمل غير صالحة: {workflow_status!r} — المسموح: {WORKFLOW_STATUSES}')
        now = _now_iso()
        review['workflow_status'] = clean_st
        review['status_updated_at'] = now
        if clean_st == 'approved':
            review['decision'] = 'approved'
            review['decision_at'] = review.get('decision_at') or now
            review['approved'] = True
            review['approved_at'] = review.get('approved_at') or now
            review['pending_send'] = None
        elif clean_st == 'rejected':
            review['decision'] = 'rejected'
            review['decision_at'] = now
            review['approved'] = False
            review['approved_at'] = None
            review['approved_export'] = None
        elif clean_st in ('ready', 'complete'):
            review['pending_send'] = None
    if clear_source_chat:
        review['source_chat'] = None
    elif source_chat is not None:
        review['source_chat'] = _sanitize_source_chat(source_chat)
    return _save_review(data_dir, pid, wid, review)


def mark_export_ready_for_review(
    data_dir: str | Path,
    pid: str,
    wid: str,
    export_version: str | None = None,
) -> dict[str, Any]:
    """Automatically transition a work to `needs_review` whenever a new local export completes."""
    if not pid or not wid:
        return {}
    review = load_review(data_dir, pid, wid)
    review['workflow_status'] = 'needs_review'
    review['status_updated_at'] = _now_iso()
    if isinstance(export_version, str) and export_version.strip():
        review['last_export_version'] = export_version.strip()[:80]
    review['pending_send'] = None
    return _save_review(data_dir, pid, wid, review)


def mark_pending_send(
    data_dir: str | Path,
    pid: str,
    wid: str,
    note_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Queue open review notes as ready for the agent to revise, transitioning status to `in_progress`."""
    review = load_review(data_dir, pid, wid)
    open_ids = [n['id'] for n in review.get('notes', []) if n.get('status', 'open') != 'resolved']
    selected = [nid for nid in (note_ids or open_ids) if nid in open_ids] if note_ids else open_ids
    review['pending_send'] = {
        'queued_at': _now_iso(),
        'note_ids': selected,
        'count': len(selected),
    }
    if selected:
        review['workflow_status'] = 'in_progress'
        review['status_updated_at'] = _now_iso()
    return _save_review(data_dir, pid, wid, review)


def _format_tc(seconds: float) -> str:
    s = max(0.0, float(seconds))
    mins = int(s // 60)
    rem = s - mins * 60
    return f'{mins:02d}:{rem:05.2f}'


def build_agent_brief(
    project: dict[str, Any] | None,
    work: dict[str, Any] | None,
    review_data: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build a structured AI agent brief and ready-to-paste Iraqi/structured Arabic prompt."""
    proj = project if isinstance(project, dict) else {}
    wk = work if isinstance(work, dict) else {}
    rev = review_data if isinstance(review_data, dict) else {}

    all_notes = [n for n in (rev.get('notes') or []) if isinstance(n, dict)]
    open_notes = [n for n in all_notes if n.get('status', 'open') != 'resolved']
    resolved_notes = [n for n in all_notes if n.get('status') == 'resolved']
    approved = bool(rev.get('approved', False))

    # Chronological order so the AI processes edits cleanly along the timeline
    open_notes_sorted = sorted(open_notes, key=lambda n: (float(n.get('t', 0.0)), str(n.get('created_at') or '')))

    notes_with_context: list[dict[str, Any]] = []
    for n in open_notes_sorted:
        enriched = copy.deepcopy(n)
        if wk:
            try:
                enriched['context'] = resolve_context_at_time(wk, float(n.get('t', 0.0)))
            except ValueError:
                enriched['context'] = copy.deepcopy(n.get('context') or {})
        else:
            enriched['context'] = copy.deepcopy(n.get('context') or {})
        notes_with_context.append(enriched)

    project_name = str(proj.get('name') or rev.get('project_id') or 'مشروع Sadeq Studio').strip()
    project_id = str(proj.get('id') or rev.get('project_id') or '').strip()
    work_id = str(rev.get('work_id') or wk.get('work_id') or '').strip()
    work_title = ''
    if isinstance(proj.get('video_works'), list) and work_id:
        row = next((w for w in proj['video_works'] if isinstance(w, dict) and w.get('id') == work_id), None)
        if row and row.get('title'):
            work_title = str(row['title']).strip()
    if not work_title:
        reason = str(wk.get('draft_reason') or '').strip()
        work_title = reason.splitlines()[0][:100] if reason else (work_id or 'الفيديو الحالي')

    style_pack = wk.get('style_pack') or 'مخصص'
    total_count = len(all_notes)
    open_count = len(notes_with_context)

    lines: list[str] = [
        f'تعديلات مراجعة الفيديو — مشروع «{project_name}»',
        f'الفيديو: {work_title}' + (f' (work_id: {work_id})' if work_id else '') + (f' | project_id: {project_id}' if project_id else ''),
        f'الستايل: {style_pack} | الملاحظات المفتوحة: {open_count} من أصل {total_count}',
    ]

    if open_count == 0:
        if approved:
            exp_note = f' (النسخة المعتمدة: {rev.get("approved_export")})' if rev.get('approved_export') else ''
            lines.append(f'الحالة: العمل معتمد وجاهز{exp_note}، وماكو أي ملاحظات مفتوحة.')
        else:
            lines.append('ماكو ملاحظات مفتوحة حالياً على هالفيديو.')
        prompt_ar = '\n'.join(lines)
        return {
            'open_count': 0,
            'total_count': total_count,
            'resolved_count': len(resolved_notes),
            'approved': approved,
            'approved_export': rev.get('approved_export'),
            'notes_with_context': [],
            'prompt_ar': prompt_ar,
        }

    lines.append('')
    lines.append('نفّذ التعديلات التالية بدقة على التايملاين بدون تخريب باقي المشاهد أو الطبقات المقفولة (locked: true):')
    lines.append('')

    open_ids: list[str] = []
    for idx, note in enumerate(notes_with_context, 1):
        nid = str(note.get('id', f'note_{idx}'))
        open_ids.append(nid)
        t_val = float(note.get('t', 0.0))
        tc = _format_tc(t_val)
        if note.get('end_t') is not None:
            tc = f'{tc} → {_format_tc(float(note["end_t"]))}'
        cat = str(note.get('category') or 'general')
        cat_ar = CATEGORY_LABELS_AR.get(cat, cat)

        header = f'{idx}) [{tc}] ({cat_ar} / {cat}) — معرّف: {nid}'
        if note.get('x') is not None and note.get('y') is not None:
            header += f' | نقطة الشاشة: X={note["x"]}% Y={note["y"]}%'
        if note.get('export_version'):
            header += f' | نسخة: {note["export_version"]}'
        lines.append(header)
        lines.append(f'   الملاحظة: «{note.get("text", "")}»')

        ctx = note.get('context') or {}
        if ctx.get('clip_id') is not None or ctx.get('clip_index') is not None:
            clip_num = (int(ctx['clip_index']) + 1) if ctx.get('clip_index') is not None else '?'
            src_t = f'{ctx["source_t"]}s' if ctx.get('source_t') is not None else '—'
            spd = f', speed={ctx["speed"]}x' if ctx.get('speed') and ctx['speed'] != 1.0 else ''
            lines.append(
                f'   المقطع النشط: #{clip_num} (clip_id={ctx.get("clip_id")}, asset={ctx.get("asset")}, source_t={src_t}{spd})'
            )

        cap_phrase = ctx.get('caption_phrase')
        if isinstance(cap_phrase, dict) and cap_phrase.get('text'):
            word_hint = f' | الكلمة عند اللحظة: «{cap_phrase["active_word"]}»' if cap_phrase.get('active_word') else ''
            lines.append(
                f'   الكابشن النشط: «{cap_phrase["text"]}» (id={cap_phrase.get("id")}, {cap_phrase.get("start")}s–{cap_phrase.get("end")}s{word_hint})'
            )

        active_beats = ctx.get('active_beats') or []
        if active_beats:
            beat_parts = []
            for b in active_beats:
                part = f'{b.get("id")} [{b.get("macro")}]'
                if b.get('summary'):
                    part += f': {b["summary"]}'
                beat_parts.append(part)
            lines.append('   الـBeats النشطة: ' + ' ؛ '.join(beat_parts))

        active_layers = ctx.get('active_layers') or []
        if active_layers:
            layer_parts = []
            for lyr in active_layers:
                part = f'{lyr.get("name") or lyr.get("type")} ({lyr.get("type")}, id={lyr.get("id")}'
                if lyr.get('sourceMacroId'):
                    part += f', beat={lyr["sourceMacroId"]}'
                part += ')'
                layer_parts.append(part)
            lines.append('   الطبقات الظاهرة: ' + ' ، '.join(layer_parts))

        active_sfx = ctx.get('active_sfx') or []
        if active_sfx:
            sfx_parts = [f'{s.get("preset") or s.get("id")}@{s.get("at")}s ({s.get("volumeDb")}dB)' for s in active_sfx]
            lines.append('   مؤثرات صوتية قريبة: ' + ' ، '.join(sfx_parts))

        lines.append('')

    lines.append(
        'خطوات التنفيذ المطلوبة: عدّل الـbeats أو الطبقات المحددة فقط (بـ patch_beat أو تعديل موضعي)، '
        'حافظ على ملفات المصدر للقراءة فقط، صدّر نسخة MP4 جديدة محلياً، ثم علّم الملاحظات '
        f'({", ".join(open_ids)}) كمنجزة مع ملخص مختصر للتعديل.'
    )

    return {
        'open_count': open_count,
        'total_count': total_count,
        'resolved_count': len(resolved_notes),
        'approved': approved,
        'approved_export': rev.get('approved_export'),
        'notes_with_context': notes_with_context,
        'prompt_ar': '\n'.join(lines),
    }
