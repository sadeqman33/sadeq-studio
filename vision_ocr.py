"""Native macOS Apple Vision Arabic+English on-screen text OCR engine for Sadeq Studio.

Compiles `vision_ocr.swift` on demand once and caches the native binary strictly under
`<data_dir>/.render-cache/bin/vision_ocr-<sha256_prefix>` (never inside the repo root).
All input frame images are read strictly read-only.
"""

from __future__ import annotations

import argparse
from difflib import SequenceMatcher
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent
SWIFT_SOURCE = ROOT / 'vision_ocr.swift'
DEFAULT_LANGUAGES = ('ar-SA', 'en-US')
VALID_LEVELS = ('accurate', 'fast')
VALID_ZONES = ('upper_depth', 'chest_caption', 'lower_third', 'side')
PRIMARY_CAPTION_ZONES = ('upper_depth', 'chest_caption', 'lower_third')
VALID_SCRIPTS = ('arabic', 'latin', 'mixed_bidi')

_ARABIC_LETTER_RE = re.compile(
    r'[\u0600-\u064A\u0660-\u066F\u0671-\u06FF\u0750-\u077F\u0870-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]'
)
_ARABIC_DIACRITICS_RE = re.compile(r'[\u0640\u064B-\u065F\u0670\u06D6-\u06ED]')
_LATIN_LETTER_RE = re.compile(r'[A-Za-z\u00C0-\u024F]')
_WHITESPACE_RE = re.compile(r'\s+')
_OUTER_PUNCT_RE = re.compile(r'^[\s\-–—•·.,!?;:"\'()\[\]{}«»؟،]+|[\s\-–—•·.,!?;:"\'()\[\]{}«»؟،]+$')


def swift_source_path() -> Path:
    """Return the path to the bundled vision_ocr.swift source file."""
    return SWIFT_SOURCE


def _swiftc_path() -> str | None:
    return shutil.which('swiftc')


def is_available() -> bool:
    """Return True if running on macOS with swiftc and vision_ocr.swift available."""
    return (
        sys.platform == 'darwin'
        and _swiftc_path() is not None
        and SWIFT_SOURCE.is_file()
    )


def _swift_source_sha256() -> str:
    if not SWIFT_SOURCE.is_file():
        raise FileNotFoundError(f'Missing Swift source: {SWIFT_SOURCE}')
    return hashlib.sha256(SWIFT_SOURCE.read_bytes()).hexdigest()


def ensure_binary(data_dir: str | Path, force: bool = False) -> Path:
    """Compile vision_ocr.swift on demand once and cache under <data_dir>/.render-cache/bin/.

    Automatically rebuilds if vision_ocr.swift changes (keyed by SHA-256 prefix).
    """
    if not is_available():
        raise RuntimeError('Apple Vision OCR requires macOS with swiftc and vision_ocr.swift')

    swiftc = _swiftc_path()
    assert swiftc is not None
    sha_prefix = _swift_source_sha256()[:16]
    bin_dir = Path(data_dir).expanduser() / '.render-cache' / 'bin'
    bin_dir.mkdir(parents=True, exist_ok=True)
    binary_path = bin_dir / f'vision_ocr-{sha_prefix}'

    if (
        not force
        and binary_path.is_file()
        and os.access(binary_path, os.X_OK)
        and binary_path.stat().st_size > 0
    ):
        return binary_path

    tmp_binary = bin_dir / f'vision_ocr-{sha_prefix}.{os.getpid()}.{uuid.uuid4().hex}.tmp'
    try:
        proc = subprocess.run(
            [swiftc, '-O', str(SWIFT_SOURCE), '-o', str(tmp_binary)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or '').strip()
            raise RuntimeError(f'Failed to compile vision_ocr.swift: {err}')
        if not tmp_binary.is_file() or tmp_binary.stat().st_size == 0:
            raise RuntimeError('swiftc produced no output binary for vision_ocr')
        os.chmod(tmp_binary, 0o755)
        tmp_binary.replace(binary_path)
    finally:
        tmp_binary.unlink(missing_ok=True)

    return binary_path


def _normalize_text_key(text: str) -> str:
    cleaned = _ARABIC_DIACRITICS_RE.sub('', text or '')
    cleaned = (
        cleaned
        .replace('أ', 'ا')
        .replace('إ', 'ا')
        .replace('آ', 'ا')
        .replace('ٱ', 'ا')
        .replace('ة', 'ه')
        .replace('ى', 'ي')
    )
    cleaned = _WHITESPACE_RE.sub(' ', cleaned).strip().lower()
    cleaned = _OUTER_PUNCT_RE.sub('', cleaned).strip()
    return cleaned


def _count_script_letters(text: str) -> tuple[int, int]:
    ar = len(_ARABIC_LETTER_RE.findall(text or ''))
    la = len(_LATIN_LETTER_RE.findall(text or ''))
    return ar, la


def _classify_script(text: str) -> str:
    ar, la = _count_script_letters(text)
    if ar > 0 and la > 0:
        return 'mixed_bidi'
    if ar > 0:
        return 'arabic'
    return 'latin'


def _classify_zone(center_x: float, center_y: float, width: float) -> str:
    if (center_x < 0.22 or center_x > 0.78) and width < 0.45:
        return 'side'
    if center_y < 0.44:
        return 'upper_depth'
    if center_y <= 0.75:
        return 'chest_caption'
    return 'lower_third'


def _word_count(text: str) -> int:
    tokens = [tok for tok in _WHITESPACE_RE.split((text or '').strip()) if tok]
    return len(tokens)


def _normalize_box(raw: dict[str, Any]) -> dict[str, Any] | None:
    text = _WHITESPACE_RE.sub(' ', str(raw.get('text') or '')).strip()
    if not text:
        return None
    try:
        conf = float(raw.get('confidence', 0.0))
        x = min(max(float(raw.get('x', 0.0)), 0.0), 1.0)
        y = min(max(float(raw.get('y', 0.0)), 0.0), 1.0)
        w = min(max(float(raw.get('w', 0.0)), 0.0), 1.0 - x)
        h = min(max(float(raw.get('h', 0.0)), 0.0), 1.0 - y)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (conf, x, y, w, h)) or w <= 0.0 or h <= 0.0:
        return None

    cx = min(max(float(raw.get('center_x', x + w * 0.5)), 0.0), 1.0)
    cy = min(max(float(raw.get('center_y', y + h * 0.5)), 0.0), 1.0)
    height_pct = float(raw.get('height_pct', h * 100.0))
    if not math.isfinite(height_pct) or height_pct <= 0.0:
        height_pct = h * 100.0

    zone = str(raw.get('zone') or '').strip()
    if zone not in VALID_ZONES:
        zone = _classify_zone(cx, cy, w)

    script = str(raw.get('script') or '').strip()
    if script not in VALID_SCRIPTS:
        script = _classify_script(text)

    return {
        'text': text,
        'confidence': round(min(max(conf, 0.0), 1.0), 4),
        'x': round(x, 4),
        'y': round(y, 4),
        'w': round(w, 4),
        'h': round(h, 4),
        'center_x': round(cx, 4),
        'center_y': round(cy, 4),
        'height_pct': round(height_pct, 2),
        'zone': zone,
        'script': script,
    }


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * min(max(pct, 0.0), 1.0)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def aggregate_ocr_frames(
    frames: Sequence[dict[str, Any]],
    min_confidence: float = 0.25,
) -> dict[str, Any]:
    """Aggregate normalized per-frame OCR detections into Sadeq Studio typography analytics."""
    min_conf = min(max(float(min_confidence), 0.0), 1.0)
    clean_frames: list[dict[str, Any]] = []
    zone_counts: dict[str, int] = {z: 0 for z in VALID_ZONES}
    all_boxes: list[tuple[float, dict[str, Any]]] = []
    frames_with_text = 0

    for idx, frame in enumerate(frames):
        ts_raw = frame.get('timestamp')
        ts = float(ts_raw) if isinstance(ts_raw, (int, float)) and math.isfinite(float(ts_raw)) else float(idx)
        raw_boxes = frame.get('boxes') or []
        boxes: list[dict[str, Any]] = []
        for rb in raw_boxes:
            if not isinstance(rb, dict):
                continue
            nb = _normalize_box(rb)
            if nb is None or nb['confidence'] < min_conf:
                continue
            boxes.append(nb)
            zone_counts[nb['zone']] += 1
            all_boxes.append((ts, nb))

        if boxes:
            frames_with_text += 1

        clean_frames.append({
            'index': int(frame.get('index', idx)),
            'frame_path': str(frame.get('frame_path') or ''),
            'timestamp': round(ts, 4),
            'width': int(frame.get('width') or 0),
            'height': int(frame.get('height') or 0),
            'boxes': boxes,
        })

    frame_count = len(clean_frames)
    text_density_ratio = round(frames_with_text / frame_count, 4) if frame_count > 0 else 0.0

    # Deduplicate texts across frames using normalized key + fuzzy near-duplicate merging per zone.
    clusters: list[dict[str, Any]] = []
    for ts, box in all_boxes:
        key = _normalize_text_key(box['text'])
        if not key:
            continue
        matched_cluster: dict[str, Any] | None = None
        for cl in clusters:
            if cl['zone'] != box['zone']:
                continue
            if cl['normalized'] == key:
                matched_cluster = cl
                break
            if len(key) >= 4 and len(cl['normalized']) >= 4:
                if SequenceMatcher(None, cl['normalized'], key).ratio() >= 0.84:
                    matched_cluster = cl
                    break

        if matched_cluster is None:
            clusters.append({
                'normalized': key,
                'zone': box['zone'],
                'texts': [(box['text'], box['confidence'])],
                'timestamps': [round(ts, 4)],
                'heights': [box['height_pct']],
                'confidences': [box['confidence']],
                'scripts': [box['script']],
            })
        else:
            matched_cluster['texts'].append((box['text'], box['confidence']))
            matched_cluster['timestamps'].append(round(ts, 4))
            matched_cluster['heights'].append(box['height_pct'])
            matched_cluster['confidences'].append(box['confidence'])
            matched_cluster['scripts'].append(box['script'])

    detected_texts: list[dict[str, Any]] = []
    for cl in clusters:
        # Prefer highest-confidence clean display text (tie-break by length).
        best_text = max(cl['texts'], key=lambda item: (round(item[1], 2), len(item[0])))[0]
        uniq_ts = sorted(set(cl['timestamps']))
        heights = cl['heights']
        confs = cl['confidences']
        # Resolve dominant script for this cluster.
        script_votes: dict[str, int] = {}
        for s in cl['scripts']:
            script_votes[s] = script_votes.get(s, 0) + 1
        if 'mixed_bidi' in script_votes or ('arabic' in script_votes and 'latin' in script_votes):
            cl_script = 'mixed_bidi'
        else:
            cl_script = max(script_votes.items(), key=lambda kv: kv[1])[0]

        detected_texts.append({
            'text': best_text,
            'normalized': cl['normalized'],
            'first_timestamp': uniq_ts[0],
            'last_timestamp': uniq_ts[-1],
            'timestamps': uniq_ts,
            'occurrences': len(cl['timestamps']),
            'zone': cl['zone'],
            'script': cl_script,
            'avg_height_pct': round(sum(heights) / len(heights), 2),
            'max_height_pct': round(max(heights), 2),
            'avg_confidence': round(sum(confs) / len(confs), 4),
            'word_count': _word_count(best_text),
        })

    detected_texts.sort(key=lambda item: (item['first_timestamp'], -item['avg_height_pct'], item['text']))

    # Primary script aggregation across all detected boxes.
    if not all_boxes:
        primary_script = 'none'
    else:
        total_ar = 0
        total_la = 0
        ar_boxes = 0
        la_boxes = 0
        mixed_boxes = 0
        for _ts, box in all_boxes:
            ar_c, la_c = _count_script_letters(box['text'])
            total_ar += ar_c
            total_la += la_c
            if ar_c >= 2 and la_c >= 2:
                mixed_boxes += 1
            elif ar_c >= 2:
                ar_boxes += 1
            elif la_c >= 2:
                la_boxes += 1

        total_letters = total_ar + total_la
        if total_ar > 0 and total_la > 0:
            minority_ratio = min(total_ar, total_la) / max(1, total_letters)
            if minority_ratio >= 0.12 or mixed_boxes > 0 or (ar_boxes >= 1 and la_boxes >= 1):
                primary_script = 'mixed_bidi'
            elif total_ar >= total_la:
                primary_script = 'arabic'
            else:
                primary_script = 'latin'
        elif total_ar > 0:
            primary_script = 'arabic'
        else:
            primary_script = 'latin'

    # Dominant caption zone strictly within {'upper_depth', 'chest_caption', 'lower_third', 'none'}.
    primary_zone_counts = {z: zone_counts[z] for z in PRIMARY_CAPTION_ZONES}
    max_zone_count = max(primary_zone_counts.values(), default=0)
    if max_zone_count > 0:
        # Tie-break order favors chest_caption -> upper_depth -> lower_third.
        tie_order = {'chest_caption': 0, 'upper_depth': 1, 'lower_third': 2}
        dominant_caption_zone = max(
            PRIMARY_CAPTION_ZONES,
            key=lambda z: (primary_zone_counts[z], -tie_order[z]),
        )
    else:
        dominant_caption_zone = 'none'

    # Hero scale contrast: detects if hero titles are >= 1.7x taller than body/whisper captions.
    dedup_primary_heights = [
        item['avg_height_pct']
        for item in detected_texts
        if item['zone'] in PRIMARY_CAPTION_ZONES and item['avg_height_pct'] >= 1.0 and len(item['text']) >= 2
    ]
    raw_primary_heights = [
        box['height_pct']
        for _ts, box in all_boxes
        if box['zone'] in PRIMARY_CAPTION_ZONES and box['height_pct'] >= 1.0 and len(box['text']) >= 2
    ]
    eval_heights = dedup_primary_heights if len(dedup_primary_heights) >= 2 else raw_primary_heights
    if len(eval_heights) < 2:
        fallback_heights = [
            box['height_pct']
            for _ts, box in all_boxes
            if box['height_pct'] >= 1.0 and len(box['text']) >= 2
        ]
        eval_heights = fallback_heights

    if len(eval_heights) >= 2:
        sorted_h = sorted(eval_heights)
        hero_h = sorted_h[-1]
        body_h = _percentile(sorted_h, 0.25) if len(sorted_h) >= 4 else sorted_h[0]
        scale_contrast_ratio = round(hero_h / max(body_h, 0.01), 3)
        has_hero_scale_contrast = bool(hero_h >= 4.5 and scale_contrast_ratio >= 1.7)
    else:
        scale_contrast_ratio = 1.0
        has_hero_scale_contrast = False

    if detected_texts:
        avg_words = round(
            sum(item['word_count'] for item in detected_texts) / len(detected_texts),
            2,
        )
    else:
        avg_words = 0.0

    return {
        'frame_count': frame_count,
        'frames_with_text': frames_with_text,
        'total_boxes': len(all_boxes),
        'frames': clean_frames,
        'detected_texts': detected_texts,
        'primary_script': primary_script,
        'dominant_caption_zone': dominant_caption_zone,
        'zone_counts': zone_counts,
        'has_hero_scale_contrast': has_hero_scale_contrast,
        'scale_contrast_ratio': scale_contrast_ratio,
        'avg_words_per_caption': avg_words,
        'text_density_ratio': text_density_ratio,
    }


def ocr_frames(
    frame_paths: Sequence[str | Path],
    data_dir: str | Path,
    timestamps: Sequence[float] | None = None,
    *,
    languages: Sequence[str] | None = None,
    recognition_level: str = 'accurate',
    min_confidence: float = 0.25,
    min_height: float = 0.01,
    force_recompile: bool = False,
) -> dict[str, Any]:
    """Run native macOS Apple Vision OCR over a batch of image frames and aggregate analytics.

    Source frames are opened strictly read-only. Compiled binaries and temporary manifests are
    stored exclusively under `<data_dir>/.render-cache/`.
    """
    t0 = time.monotonic()
    level_norm = str(recognition_level or 'accurate').strip().lower()
    if level_norm not in VALID_LEVELS:
        raise ValueError(f'Invalid recognition_level {recognition_level!r}; expected one of {VALID_LEVELS}')

    min_conf_val = float(min_confidence)
    if not math.isfinite(min_conf_val) or not (0.0 <= min_conf_val <= 1.0):
        raise ValueError(f'Invalid min_confidence: {min_confidence!r}')

    min_h_val = float(min_height)
    if not math.isfinite(min_h_val) or not (0.0 <= min_h_val <= 1.0):
        raise ValueError(f'Invalid min_height: {min_height!r}')

    paths = [Path(p).expanduser() for p in frame_paths]
    if timestamps is not None and len(timestamps) != len(paths):
        raise ValueError(
            f'timestamps length ({len(timestamps)}) must match frame_paths length ({len(paths)})'
        )

    if not paths:
        empty = aggregate_ocr_frames([], min_confidence=min_conf_val)
        empty.update({
            'available': is_available(),
            'engine': 'apple_vision',
            'languages': list(languages or DEFAULT_LANGUAGES),
            'elapsed_sec': round(time.monotonic() - t0, 3),
        })
        return empty

    if not is_available():
        raise RuntimeError('Apple Vision OCR is not available on this platform')

    for p in paths:
        if not p.is_file():
            raise FileNotFoundError(f'Frame image not found: {p}')

    lang_list = [str(l).strip() for l in (languages or DEFAULT_LANGUAGES) if str(l).strip()]
    if not lang_list:
        lang_list = list(DEFAULT_LANGUAGES)

    binary = ensure_binary(data_dir, force=force_recompile)

    scratch_dir = Path(data_dir).expanduser() / '.render-cache' / 'vision-ocr'
    scratch_dir.mkdir(parents=True, exist_ok=True)
    run_id = f'{os.getpid()}.{uuid.uuid4().hex}'
    manifest_path = scratch_dir / f'manifest-{run_id}.json'
    out_json_path = scratch_dir / f'ocr-{run_id}.json'

    manifest_entries: list[dict[str, Any]] = []
    for idx, p in enumerate(paths):
        entry: dict[str, Any] = {'path': str(p)}
        if timestamps is not None:
            ts = float(timestamps[idx])
            if not math.isfinite(ts):
                raise ValueError(f'Non-finite timestamp at index {idx}: {timestamps[idx]!r}')
            entry['timestamp'] = round(ts, 4)
        else:
            entry['timestamp'] = float(idx)
        manifest_entries.append(entry)

    cmd = [
        str(binary),
        '--manifest', str(manifest_path),
        '--output', str(out_json_path),
        '--languages', ','.join(lang_list),
        '--level', level_norm,
        '--min-height', f'{min_h_val:g}',
        '--min-confidence', f'{min_conf_val:g}',
    ]
    timeout_sec = max(30, len(paths) * 8 + 20)

    try:
        manifest_path.write_text(
            json.dumps({'frames': manifest_entries}, ensure_ascii=False),
            encoding='utf-8',
        )
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or '').strip()
            raise RuntimeError(f'vision_ocr failed (exit {proc.returncode}): {err}')
        if not out_json_path.is_file():
            raise RuntimeError('vision_ocr did not produce output JSON')
        raw_payload = json.loads(out_json_path.read_text(encoding='utf-8'))
    finally:
        manifest_path.unlink(missing_ok=True)
        out_json_path.unlink(missing_ok=True)

    raw_frames = raw_payload.get('frames') or []
    aggregated = aggregate_ocr_frames(raw_frames, min_confidence=min_conf_val)
    aggregated.update({
        'available': True,
        'engine': 'apple_vision',
        'level': level_norm,
        'languages': lang_list,
        'binary_path': str(binary),
        'vision_elapsed_sec': float(raw_payload.get('elapsed_sec') or 0.0),
        'elapsed_sec': round(time.monotonic() - t0, 3),
    })
    return aggregated


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Native Apple Vision Arabic+English on-screen text OCR for Sadeq Studio'
    )
    parser.add_argument('frames', nargs='+', help='One or more image paths (read-only)')
    parser.add_argument(
        '--data-dir',
        default=os.environ.get('SADEQ_DATA_DIR', str(ROOT / 'data')),
        help='Sadeq Studio local data dir for compiled binary cache',
    )
    parser.add_argument('--level', default='accurate', choices=VALID_LEVELS)
    parser.add_argument('--min-confidence', type=float, default=0.25)
    args = parser.parse_args(argv)

    result = ocr_frames(
        args.frames,
        data_dir=args.data_dir,
        recognition_level=args.level,
        min_confidence=args.min_confidence,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
