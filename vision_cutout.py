"""Native macOS Apple Vision 1080p/4K alpha-matte subject cutout engine.

Compiles vision_cutout.swift on demand into <data_dir>/.render-cache/bin/,
caches generated grayscale alpha mattes under <data_dir>/.render-cache/vision-mattes/,
and builds FFmpeg filtergraph snippets for 3-plane behind-subject compositing.
Source media is strictly read-only; no binaries or caches are written inside the repo.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SWIFT_SOURCE = ROOT / 'vision_cutout.swift'
CACHE_VERSION = 1
MATTE_CACHE_LIMIT = 4 * 1024 ** 3  # 4 GiB LRU budget for disposable matte cache
VALID_QUALITIES = ('accurate', 'balanced')


def swift_source_path() -> Path:
    """Return the path to the bundled vision_cutout.swift source file."""
    return SWIFT_SOURCE


def _swiftc_path() -> str | None:
    return shutil.which('swiftc')


def _ffprobe_path() -> str | None:
    return shutil.which('ffprobe')


def is_available() -> bool:
    """Return True if running on macOS with swiftc and vision_cutout.swift available."""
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
    """Compile vision_cutout.swift on demand once and cache under <data_dir>/.render-cache/bin/.

    Automatically rebuilds if vision_cutout.swift changes (keyed by SHA-256 prefix).
    """
    if not is_available():
        raise RuntimeError('Apple Vision cutout requires macOS with swiftc and vision_cutout.swift')

    swiftc = _swiftc_path()
    assert swiftc is not None
    sha_prefix = _swift_source_sha256()[:16]
    bin_dir = Path(data_dir).expanduser() / '.render-cache' / 'bin'
    bin_dir.mkdir(parents=True, exist_ok=True)
    binary_path = bin_dir / f'vision_cutout-{sha_prefix}'

    if (
        not force
        and binary_path.is_file()
        and os.access(binary_path, os.X_OK)
        and binary_path.stat().st_size > 0
    ):
        return binary_path

    tmp_binary = bin_dir / f'vision_cutout-{sha_prefix}.{os.getpid()}.{uuid.uuid4().hex}.tmp'
    try:
        proc = subprocess.run(
            [swiftc, '-O', str(SWIFT_SOURCE), '-o', str(tmp_binary)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or '').strip()
            raise RuntimeError(f'Failed to compile vision_cutout.swift: {err}')
        if not tmp_binary.is_file() or tmp_binary.stat().st_size == 0:
            raise RuntimeError('swiftc produced no output binary')
        os.chmod(tmp_binary, 0o755)
        tmp_binary.replace(binary_path)
    finally:
        tmp_binary.unlink(missing_ok=True)

    return binary_path


def _parse_fps(rate_str: str | None) -> float | None:
    if not rate_str or rate_str in ('0/0', 'N/A'):
        return None
    if '/' in rate_str:
        num_s, den_s = rate_str.split('/', 1)
        try:
            num, den = float(num_s), float(den_s)
            if den > 0 and num > 0:
                return num / den
        except ValueError:
            return None
    try:
        val = float(rate_str)
        return val if val > 0 else None
    except ValueError:
        return None


def _extract_rotation(stream: dict[str, Any]) -> int:
    for side_data in stream.get('side_data_list') or []:
        rot = side_data.get('rotation')
        if rot is not None:
            try:
                return int(round(float(rot)))
            except (ValueError, TypeError):
                pass
    tags = stream.get('tags') or {}
    if 'rotate' in tags:
        try:
            return int(round(float(tags['rotate'])))
        except (ValueError, TypeError):
            pass
    return 0


def _probe_video(path: Path) -> dict[str, Any]:
    ffprobe = _ffprobe_path()
    if not ffprobe:
        return {}
    proc = subprocess.run(
        [ffprobe, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f'ffprobe failed for {path}: {(proc.stderr or "").strip()}')
    payload = json.loads(proc.stdout or '{}')
    streams = payload.get('streams') or []
    vstream = next((s for s in streams if s.get('codec_type') == 'video'), None)
    if not vstream:
        raise ValueError(f'No video stream found in {path}')

    coded_w = int(vstream.get('width') or 0)
    coded_h = int(vstream.get('height') or 0)
    rotation = _extract_rotation(vstream)
    if abs(rotation) % 180 == 90:
        display_w, display_h = coded_h, coded_w
    else:
        display_w, display_h = coded_w, coded_h

    fps = _parse_fps(vstream.get('avg_frame_rate')) or _parse_fps(vstream.get('r_frame_rate')) or 30.0
    dur_raw = vstream.get('duration') or (payload.get('format') or {}).get('duration')
    duration = float(dur_raw) if dur_raw not in (None, 'N/A') else 0.0
    return {
        'width': display_w,
        'height': display_h,
        'coded_width': coded_w,
        'coded_height': coded_h,
        'rotation': rotation,
        'fps': fps,
        'duration': duration,
    }


def _make_even(value: float) -> int:
    rounded = max(2, int(round(value)))
    return rounded if rounded % 2 == 0 else rounded + 1


def _prune_matte_cache(cache_dir: Path, keep: Path) -> None:
    files = sorted(
        (f for f in cache_dir.glob('*.mp4') if f.is_file()),
        key=lambda f: f.stat().st_mtime,
    )
    total = sum(f.stat().st_size for f in files)
    for f in files:
        if total <= MATTE_CACHE_LIMIT:
            break
        if f == keep:
            continue
        total -= f.stat().st_size
        f.unlink(missing_ok=True)
        f.with_suffix('.json').unlink(missing_ok=True)


def _normalize_head_box(raw: dict[str, Any] | None) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    detected = bool(data.get('detected', False))
    left_x = round(min(max(float(data.get('left_x', 0.5)), 0.0), 1.0), 4)
    right_x = round(min(max(float(data.get('right_x', left_x)), left_x), 1.0), 4)
    top_y = round(min(max(float(data.get('top_y', 0.35)), 0.0), 1.0), 4)
    bottom_y = round(min(max(float(data.get('bottom_y', top_y)), top_y), 1.0), 4)
    width = round(max(0.0, float(data.get('width', right_x - left_x))), 4)
    height = round(max(0.0, float(data.get('height', bottom_y - top_y))), 4)
    cx = round(min(max(float(data.get('cx', (left_x + right_x) * 0.5)), 0.0), 1.0), 4)
    cy = round(min(max(float(data.get('cy', (top_y + bottom_y) * 0.5)), 0.0), 1.0), 4)
    sample_count = max(0, int(data.get('sample_count', 0)))
    detected_count = max(0, int(data.get('detected_count', 0)))
    return {
        'detected': detected,
        'cx': cx,
        'cy': cy,
        'width': width,
        'height': height,
        'left_x': left_x,
        'right_x': right_x,
        'top_y': top_y,
        'bottom_y': bottom_y,
        'sample_count': sample_count,
        'detected_count': detected_count,
    }


def detect_head_box(
    src_path: str | Path,
    start: float | None,
    end: float | None,
    data_dir: str | Path,
    sample_fps: float = 2.0,
    force: bool = False,
) -> dict[str, Any]:
    """Detect and cache normalized top-left speaker head/face bounding box via Apple Vision.

    Persists cached JSON strictly under `<data_dir>/.render-cache/vision-mattes/`.
    Source media is strictly read-only.

    Returns:
        dict with keys: detected, cx, cy, width, height, left_x, right_x,
        top_y, bottom_y, sample_count, detected_count, cached
    """
    if not is_available():
        raise RuntimeError('Apple Vision cutout is not available on this platform')

    src = Path(src_path).expanduser()
    if not src.is_file():
        raise FileNotFoundError(f'Source video not found: {src}')

    sfps_val = float(sample_fps)
    if not math.isfinite(sfps_val) or not (0.0 < sfps_val <= 60.0):
        raise ValueError(f'Invalid sample_fps (must be in (0, 60]): {sample_fps!r}')
    sfps_val = round(sfps_val, 4)

    probe_info = _probe_video(src)

    start_val = 0.0 if start is None else float(start)
    if not math.isfinite(start_val) or start_val < 0.0:
        raise ValueError(f'Invalid start time: {start!r}')

    if end is None:
        if probe_info.get('duration', 0.0) > 0.0:
            end_val = float(probe_info['duration'])
        else:
            raise ValueError('end time is required when source duration cannot be probed')
    else:
        end_val = float(end)
    if not math.isfinite(end_val) or end_val <= start_val:
        raise ValueError(f'Invalid range: start={start_val}, end={end_val}')

    start_val = round(start_val, 6)
    end_val = round(end_val, 6)

    stat = src.stat()
    signature = (stat.st_size, stat.st_mtime_ns)
    swift_sha = _swift_source_sha256()[:16]

    recipe = {
        'kind': 'head_box',
        'version': CACHE_VERSION,
        'swift_sha': swift_sha,
        'source': str(src.resolve()),
        'size': signature[0],
        'mtime_ns': signature[1],
        'start': start_val,
        'end': end_val,
        'sample_fps': sfps_val,
    }
    cache_key = hashlib.sha256(
        json.dumps(recipe, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).hexdigest()[:32]

    cache_dir = Path(data_dir).expanduser() / '.render-cache' / 'vision-mattes'
    cache_dir.mkdir(parents=True, exist_ok=True)
    head_path = cache_dir / f'headbox-{cache_key}.json'

    if not force and head_path.is_file() and head_path.stat().st_size > 0:
        try:
            cached_payload = json.loads(head_path.read_text(encoding='utf-8'))
            os.utime(head_path, None)
            out = _normalize_head_box(cached_payload)
            out['cached'] = True
            return out
        except (OSError, ValueError):
            pass

    binary = ensure_binary(data_dir)
    tmp_head = cache_dir / f'headbox-{cache_key}.{os.getpid()}.{uuid.uuid4().hex}.tmp.json'
    cmd = [
        str(binary),
        '--input', str(src),
        '--detect-head-only',
        '--head-box-out', str(tmp_head),
        '--start', f'{start_val:g}',
        '--end', f'{end_val:g}',
        '--sample-fps', f'{sfps_val:g}',
    ]
    timeout_sec = max(60, int((end_val - start_val) * 6) + 30)

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or '').strip()
            raise RuntimeError(f'vision_cutout head detection failed (exit {proc.returncode}): {err}')

        after_stat = src.stat()
        if (after_stat.st_size, after_stat.st_mtime_ns) != signature:
            raise ValueError('Source video changed during Vision head-box detection')

        raw_payload: dict[str, Any] = {}
        if tmp_head.is_file():
            raw_payload = json.loads(tmp_head.read_text(encoding='utf-8'))
        else:
            for line in reversed((proc.stdout or '').splitlines()):
                line = line.strip()
                if line.startswith('{') and line.endswith('}'):
                    try:
                        raw_payload = json.loads(line)
                        break
                    except ValueError:
                        pass

        normalized = _normalize_head_box(raw_payload)
        tmp_head.write_text(json.dumps(normalized, sort_keys=True), encoding='utf-8')
        tmp_head.replace(head_path)
    finally:
        tmp_head.unlink(missing_ok=True)

    result = dict(normalized)
    result['cached'] = False
    return result


def generate_alpha_matte(
    src_path: str | Path,
    start: float | None,
    end: float | None,
    data_dir: str | Path,
    width: int | None = None,
    height: int | None = None,
    fps: float = 30,
    ema_alpha: float = 0.65,
    feather: float = 1.5,
    quality: str = 'accurate',
    force: bool = False,
    decontaminate: bool = True,
    sample_head_fps: float = 2.0,
) -> dict[str, Any]:
    """Generate (or return cached) 1080p/4K Apple Vision grayscale alpha matte MP4.

    Returns:
        dict with keys: matte_path, width, height, fps, cached, duration_sec,
        decontaminate, and optional head_box
    """
    if not is_available():
        raise RuntimeError('Apple Vision cutout is not available on this platform')

    src = Path(src_path).expanduser()
    if not src.is_file():
        raise FileNotFoundError(f'Source video not found: {src}')

    quality_norm = str(quality or 'accurate').strip().lower()
    if quality_norm not in VALID_QUALITIES:
        raise ValueError(f'Invalid quality {quality!r}; expected one of {VALID_QUALITIES}')

    fps_val = float(fps)
    if not math.isfinite(fps_val) or not (0.0 < fps_val <= 240.0):
        raise ValueError(f'Invalid fps: {fps!r}')
    fps_val = round(fps_val, 4)

    ema_val = float(ema_alpha)
    if not math.isfinite(ema_val) or not (0.0 < ema_val <= 1.0):
        raise ValueError(f'Invalid ema_alpha (must be in (0, 1]): {ema_alpha!r}')
    ema_val = round(ema_val, 4)

    feather_val = float(feather)
    if not math.isfinite(feather_val) or not (0.0 <= feather_val <= 32.0):
        raise ValueError(f'Invalid feather (must be in [0, 32]): {feather!r}')
    feather_val = round(feather_val, 4)

    probe_info = _probe_video(src)

    start_val = 0.0 if start is None else float(start)
    if not math.isfinite(start_val) or start_val < 0.0:
        raise ValueError(f'Invalid start time: {start!r}')

    if end is None:
        if probe_info.get('duration', 0.0) > 0.0:
            end_val = float(probe_info['duration'])
        else:
            raise ValueError('end time is required when source duration cannot be probed')
    else:
        end_val = float(end)
    if not math.isfinite(end_val) or end_val <= start_val:
        raise ValueError(f'Invalid range: start={start_val}, end={end_val}')

    start_val = round(start_val, 6)
    end_val = round(end_val, 6)

    # Resolve target upright dimensions cleanly (respecting source rotation metadata).
    target_w: int | None
    target_h: int | None
    if width is not None and height is not None:
        if int(width) < 2 or int(height) < 2:
            raise ValueError(f'Invalid dimensions: {width}x{height}')
        target_w = _make_even(float(width))
        target_h = _make_even(float(height))
    elif width is not None:
        if int(width) < 2:
            raise ValueError(f'Invalid width: {width}')
        target_w = _make_even(float(width))
        if probe_info.get('width') and probe_info.get('height'):
            target_h = _make_even(target_w * (probe_info['height'] / probe_info['width']))
        else:
            target_h = None
    elif height is not None:
        if int(height) < 2:
            raise ValueError(f'Invalid height: {height}')
        target_h = _make_even(float(height))
        if probe_info.get('width') and probe_info.get('height'):
            target_w = _make_even(target_h * (probe_info['width'] / probe_info['height']))
        else:
            target_w = None
    else:
        if probe_info.get('width') and probe_info.get('height'):
            target_w = _make_even(float(probe_info['width']))
            target_h = _make_even(float(probe_info['height']))
        else:
            target_w = None
            target_h = None

    stat = src.stat()
    signature = (stat.st_size, stat.st_mtime_ns)
    swift_sha = _swift_source_sha256()[:16]

    decon_flag = bool(decontaminate)
    head_sfps = float(sample_head_fps)
    if not math.isfinite(head_sfps) or not (0.0 < head_sfps <= 60.0):
        raise ValueError(f'Invalid sample_head_fps (must be in (0, 60]): {sample_head_fps!r}')
    head_sfps = round(head_sfps, 4)

    recipe = {
        'version': CACHE_VERSION,
        'swift_sha': swift_sha,
        'source': str(src.resolve()),
        'size': signature[0],
        'mtime_ns': signature[1],
        'start': start_val,
        'end': end_val,
        'width': target_w,
        'height': target_h,
        'fps': fps_val,
        'ema_alpha': ema_val,
        'feather': feather_val,
        'quality': quality_norm,
        'decontaminate': decon_flag,
    }
    cache_key = hashlib.sha256(
        json.dumps(recipe, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).hexdigest()[:32]

    cache_dir = Path(data_dir).expanduser() / '.render-cache' / 'vision-mattes'
    cache_dir.mkdir(parents=True, exist_ok=True)
    matte_path = cache_dir / f'{cache_key}.mp4'
    meta_path = cache_dir / f'{cache_key}.json'

    if not force and matte_path.is_file() and matte_path.stat().st_size > 0:
        os.utime(matte_path, None)
        meta: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                meta = {}
        if not meta.get('width') or not meta.get('height'):
            probed = _probe_video(matte_path)
            meta = {
                'width': probed.get('width') or target_w,
                'height': probed.get('height') or target_h,
                'fps': probed.get('fps') or fps_val,
                'duration_sec': probed.get('duration') or round(end_val - start_val, 4),
            }
        cached_res: dict[str, Any] = {
            'matte_path': str(matte_path),
            'width': int(meta['width']),
            'height': int(meta['height']),
            'fps': float(meta['fps']),
            'cached': True,
            'duration_sec': float(meta['duration_sec']),
            'decontaminate': bool(meta.get('decontaminate', decon_flag)),
        }
        if isinstance(meta.get('head_box'), dict):
            cached_res['head_box'] = _normalize_head_box(meta['head_box'])
        return cached_res

    binary = ensure_binary(data_dir)
    tmp_matte = cache_dir / f'{cache_key}.{os.getpid()}.{uuid.uuid4().hex}.tmp.mp4'
    tmp_meta = cache_dir / f'{cache_key}.{os.getpid()}.{uuid.uuid4().hex}.tmp.json'
    tmp_head = cache_dir / f'{cache_key}.{os.getpid()}.{uuid.uuid4().hex}.tmp.head.json'

    cmd = [
        str(binary),
        '--input', str(src),
        '--output', str(tmp_matte),
        '--start', f'{start_val:g}',
        '--end', f'{end_val:g}',
        '--fps', f'{fps_val:g}',
        '--ema', f'{ema_val:g}',
        '--feather', f'{feather_val:g}',
        '--quality', quality_norm,
        '--decontaminate' if decon_flag else '--no-decontaminate',
        '--head-box-out', str(tmp_head),
        '--sample-fps', f'{head_sfps:g}',
    ]
    if target_w is not None:
        cmd.extend(['--width', str(target_w)])
    if target_h is not None:
        cmd.extend(['--height', str(target_h)])

    timeout_sec = max(120, int((end_val - start_val) * 20) + 60)

    head_box: dict[str, Any] | None = None
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or '').strip()
            raise RuntimeError(f'vision_cutout failed (exit {proc.returncode}): {err}')

        after_stat = src.stat()
        if (after_stat.st_size, after_stat.st_mtime_ns) != signature:
            raise ValueError('Source video changed during Vision alpha-matte generation')

        if not tmp_matte.is_file() or tmp_matte.stat().st_size == 0:
            raise RuntimeError('vision_cutout did not produce a matte video file')

        cli_meta: dict[str, Any] = {}
        for line in reversed((proc.stdout or '').splitlines()):
            line = line.strip()
            if line.startswith('{') and line.endswith('}'):
                try:
                    cli_meta = json.loads(line)
                    break
                except ValueError:
                    pass

        if tmp_head.is_file():
            try:
                head_box = _normalize_head_box(json.loads(tmp_head.read_text(encoding='utf-8')))
            except (OSError, ValueError):
                head_box = None
        elif isinstance(cli_meta.get('head_box'), dict):
            head_box = _normalize_head_box(cli_meta['head_box'])

        actual_w = int(cli_meta.get('width') or target_w or 0)
        actual_h = int(cli_meta.get('height') or target_h or 0)
        actual_fps = float(cli_meta.get('fps') or fps_val)
        actual_dur = float(cli_meta.get('duration_sec') or round(end_val - start_val, 4))

        if actual_w <= 0 or actual_h <= 0:
            probed = _probe_video(tmp_matte)
            actual_w = int(probed['width'])
            actual_h = int(probed['height'])
            actual_fps = float(probed.get('fps') or actual_fps)
            actual_dur = float(probed.get('duration') or actual_dur)

        tmp_matte.replace(matte_path)
        meta_payload: dict[str, Any] = {
            'width': actual_w,
            'height': actual_h,
            'fps': actual_fps,
            'duration_sec': actual_dur,
            'quality': quality_norm,
            'ema_alpha': ema_val,
            'feather': feather_val,
            'decontaminate': decon_flag,
            'codec': cli_meta.get('codec'),
            'frames': cli_meta.get('frames'),
        }
        if head_box is not None:
            meta_payload['head_box'] = head_box
        tmp_meta.write_text(json.dumps(meta_payload, sort_keys=True), encoding='utf-8')
        tmp_meta.replace(meta_path)
    finally:
        tmp_matte.unlink(missing_ok=True)
        tmp_meta.unlink(missing_ok=True)
        tmp_head.unlink(missing_ok=True)

    _prune_matte_cache(cache_dir, keep=matte_path)

    res: dict[str, Any] = {
        'matte_path': str(matte_path),
        'width': actual_w,
        'height': actual_h,
        'fps': actual_fps,
        'cached': False,
        'duration_sec': actual_dur,
        'decontaminate': decon_flag,
    }
    if head_box is not None:
        res['head_box'] = head_box
    return res


def _strip_brackets(label: str, name: str) -> str:
    if not isinstance(label, str) or not label.strip():
        raise ValueError(f'{name} must be a non-empty FFmpeg pad label')
    clean = label.strip()
    if clean.startswith('[') and clean.endswith(']'):
        clean = clean[1:-1].strip()
    if not clean or any(ch in clean for ch in '[];,'):
        raise ValueError(f'Invalid FFmpeg pad label for {name}: {label!r}')
    return clean


def build_depth_composite_filter(
    bg_label: str,
    overlay_label: str,
    matte_label: str,
    out_label: str = 'depth_out',
) -> str:
    """Build an FFmpeg filtergraph snippet placing overlay_label BEHIND the segmented subject.

    Pipeline:
      1. Splits bg_label into a yuv420p base branch and a yuva420p foreground-extract branch.
      2. Composites overlay_label (converted to yuva420p) onto the base -> [mid].
      3. Expands matte_label to full-range 0..255 gray and applies alphamerge to extract
         the crisp foreground speaker in yuva420p -> [fg].
      4. Composites [fg] over [mid] with eof_action=pass and converts back to yuv420p -> [out_label].
    """
    bg = _strip_brackets(bg_label, 'bg_label')
    ov = _strip_brackets(overlay_label, 'overlay_label')
    mt = _strip_brackets(matte_label, 'matte_label')
    out = _strip_brackets(out_label, 'out_label')

    # Scope internal pad labels to out_label so multiple depth passes never collide.
    scope = re.sub(r'[^a-zA-Z0-9_]', '_', out)
    bg_base = f'_vc_{scope}_bg_base'
    bg_fg = f'_vc_{scope}_bg_fg'
    bg_fg_a = f'_vc_{scope}_bg_fga'
    ov_a = f'_vc_{scope}_ov_a'
    mt_gray = f'_vc_{scope}_mt_gray'
    mid = f'_vc_{scope}_mid'
    fg = f'_vc_{scope}_fg'

    return (
        f'[{bg}]format=yuv420p,split=2[{bg_base}][{bg_fg}];'
        f'[{ov}]format=yuva420p[{ov_a}];'
        f'[{bg_base}][{ov_a}]overlay=eof_action=pass:format=yuv420[{mid}];'
        f'[{bg_fg}]format=yuva420p[{bg_fg_a}];'
        f'[{mt}]scale=out_range=pc,format=gray[{mt_gray}];'
        f'[{bg_fg_a}][{mt_gray}]alphamerge[{fg}];'
        f'[{mid}][{fg}]overlay=eof_action=pass:format=yuv420,format=yuv420p[{out}]'
    )
