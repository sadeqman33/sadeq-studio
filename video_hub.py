#!/usr/bin/env python3
"""Sadeq Studio — Global Video Hub & Local Voice-to-Timestamped-Notes Engine.

1. Aggregates all works across all local projects into one clean status-driven hub
   (`in_progress`, `needs_review`, `ready`, `complete`) so videos never get lost
   across scattered AI chat threads.
2. Generates lazy, read-only poster thumbnails strictly inside `<data_dir>/.render-cache/hub-thumbs/`.
3. Transcribes browser-recorded voice feedback strictly locally via `.venv-asr`
   (Silero VAD + MLX Whisper) and maps every spoken utterance to the exact video
   timestamp where the user was watching, paused, or scrubbing.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

import drive_archive as da
import review_notes as rn

MAX_VOICE_AUDIO_BYTES = 15 * 1024 * 1024  # 15 MB safety cap
_ALLOWED_AUDIO_EXTS = {
    'audio/webm': '.webm',
    'audio/ogg': '.ogg',
    'audio/mp4': '.m4a',
    'audio/x-m4a': '.m4a',
    'audio/mpeg': '.mp3',
    'audio/wav': '.wav',
    'audio/x-wav': '.wav',
    'audio/flac': '.flac',
}

_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ('caption', ('كابشن', 'ترجمة', 'نص', 'خط', 'كتابة', 'كلمة', 'إملاء', 'caption', 'subtitle', 'font', 'text')),
    ('card', ('كارت', 'بطاقة', 'موشن', 'أيقونة', 'صورة', 'رسم', 'محادثة', 'عنوان', 'card', 'motion', 'graphic', 'chart', 'badge')),
    ('audio', ('صوت', 'موسيقى', 'تعليق', 'مؤثر', 'ساوند', 'sfx', 'audio', 'music', 'volume', 'loud', 'quiet', 'voice', 'whoosh')),
    ('cut', ('قص', 'توقيت', 'أسرع', 'أبطأ', 'ثانية', 'فراغ', 'انتقال', 'زووم', 'cut', 'trim', 'pace', 'timing', 'faster', 'slower', 'zoom', 'transition')),
    ('color', ('لون', 'ألوان', 'إضاءة', 'عزل', 'ظلام', 'فاتح', 'غامق', 'color', 'grade', 'bright', 'dark', 'cutout', 'blur')),
]


def _ffmpeg_bin() -> str:
    found = shutil.which('ffmpeg')
    if found:
        return found
    for prefix in ('/opt/homebrew/bin', '/usr/local/bin', '/usr/bin'):
        cand = Path(prefix) / 'ffmpeg'
        if cand.is_file():
            return str(cand)
    return 'ffmpeg'


def effective_workflow_status(review_data: dict[str, Any] | None, has_exports: bool) -> str:
    """Resolve effective workflow status with clean backward compatibility for legacy works."""
    rev = review_data if isinstance(review_data, dict) else {}
    explicit = rev.get('workflow_status')
    if explicit in rn.WORKFLOW_STATUSES:
        return str(explicit)
    if rev.get('decision') == 'approved':
        return 'approved'
    if rev.get('decision') == 'rejected':
        return 'rejected'
    if rev.get('approved'):
        return 'ready'
    if has_exports:
        return 'needs_review'
    return 'in_progress'


def hub_thumbs_dir(data_dir: str | Path) -> Path:
    d = Path(data_dir).expanduser().resolve() / '.render-cache' / 'hub-thumbs'
    d.mkdir(parents=True, exist_ok=True)
    return d


def cached_hub_thumbnail_path(data_dir: str | Path, pid: str, wid: str, version: str) -> Path:
    safe_ver = re.sub(r'[^A-Za-z0-9_-]', '', str(version or 'v1'))[:40] or 'v1'
    cache_dir = hub_thumbs_dir(data_dir)
    out_jpg = (cache_dir / f'{pid}_{wid}_{safe_ver}.jpg').resolve()
    if not out_jpg.is_relative_to(cache_dir.resolve()):
        raise ValueError('مسار الصورة المصغّرة غير مسموح')
    return out_jpg


def ensure_hub_thumbnail(
    export_path: str | Path,
    data_dir: str | Path,
    pid: str,
    wid: str,
    version: str,
    duration: float | None = None,
) -> Path | None:
    """Extract & cache a compact 480px JPEG poster frame from an export MP4 (strictly read-only)."""
    src = Path(export_path).expanduser().resolve()
    if not src.is_file():
        return None
    safe_ver = re.sub(r'[^A-Za-z0-9_-]', '', str(version or 'v1'))[:40] or 'v1'
    cache_dir = hub_thumbs_dir(data_dir)
    out_jpg = (cache_dir / f'{pid}_{wid}_{safe_ver}.jpg').resolve()
    if not out_jpg.is_relative_to(cache_dir.resolve()):
        raise ValueError('مسار الصورة المصغّرة غير مسموح')
    try:
        if out_jpg.is_file() and out_jpg.stat().st_size > 1000 and out_jpg.stat().st_mtime >= src.stat().st_mtime:
            return out_jpg
    except OSError:
        pass
    seek_t = 0.4
    if isinstance(duration, (int, float)) and math.isfinite(duration) and duration > 0.2:
        seek_t = round(min(1.5, max(0.15, float(duration) * 0.18)), 3)
    tmp_jpg = out_jpg.with_suffix(f'.tmp.{os.getpid()}.jpg')
    cmd = [
        _ffmpeg_bin(), '-y', '-hide_banner', '-loglevel', 'error',
        '-ss', f'{seek_t:.3f}', '-i', str(src),
        '-frames:v', '1',
        '-vf', 'scale=480:-2:flags=lanczos',
        '-q:v', '4',
        str(tmp_jpg),
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=20)
    if res.returncode != 0 or not tmp_jpg.is_file() or tmp_jpg.stat().st_size == 0:
        tmp_jpg.unlink(missing_ok=True)
        return None
    os.replace(tmp_jpg, out_jpg)
    return out_jpg


def _iso_or_ts_to_epoch(val: Any) -> float:
    if isinstance(val, (int, float)) and math.isfinite(val):
        return float(val)
    if isinstance(val, str) and val.strip():
        try:
            import datetime
            s = val.strip().replace('Z', '+00:00')
            return datetime.datetime.fromisoformat(s).timestamp()
        except Exception:
            return 0.0
    return 0.0


_HUB_SNAPSHOT_CACHE: dict[str, tuple[tuple[Any, ...], float, dict[str, Any]]] = {}
_HUB_CACHE_TTL_SEC = 8.0


def invalidate_hub_cache() -> None:
    _HUB_SNAPSHOT_CACHE.clear()


def _hub_cache_signature(ddir: Path, projects: list[dict[str, Any]]) -> tuple[Any, ...]:
    sig_items: list[tuple[Any, ...]] = []
    for proj in projects:
        if not isinstance(proj, dict) or not proj.get('id'):
            continue
        pid = str(proj['id'])
        pfile = ddir / pid / 'project.json'
        pmt = 0
        try:
            pmt = pfile.stat().st_mtime_ns if pfile.is_file() else 0
        except OSError:
            pmt = 0
        rdir = ddir / pid / 'reviews'
        rmax = 0
        if rdir.is_dir():
            try:
                for rf in rdir.iterdir():
                    if rf.suffix == '.json':
                        st = rf.stat()
                        if st.st_mtime_ns > rmax:
                            rmax = st.st_mtime_ns
            except OSError:
                pass
        sig_items.append((pid, pmt, rmax, len(proj.get('exports') or []), len(proj.get('video_works') or []), proj.get('active_work_id')))
    return tuple(sorted(sig_items))


def build_hub_snapshot(
    data_dir: str | Path,
    projects: list[dict[str, Any]],
    *,
    status_filter: str | None = None,
    project_filter: str | None = None,
    query: str | None = None,
    drive_root: str | Path | None = None,
) -> dict[str, Any]:
    """Aggregate all independent video works across all projects into a unified review & production hub."""
    import copy as _copy
    ddir = Path(data_dir).expanduser().resolve()
    droot = da.resolve_drive_root(drive_root, data_dir=ddir)
    cache_key = f"{ddir}|{droot}|{status_filter or ''}|{project_filter or ''}|{query or ''}"
    sig = _hub_cache_signature(ddir, projects)
    now_mono = time.monotonic()
    hit = _HUB_SNAPSHOT_CACHE.get(cache_key)
    if hit is not None and hit[0] == sig and (now_mono - hit[1]) < _HUB_CACHE_TTL_SEC:
        return _copy.deepcopy(hit[2])
    drive_cfg = da.load_drive_config(ddir)
    drive_connected = da.is_drive_connected(droot)
    drive_account = da.resolve_drive_account()
    studio_root = droot / da.STUDIO_FOLDER_NAME
    all_items: list[dict[str, Any]] = []
    channels: list[dict[str, Any]] = []
    total_local_bytes = 0
    total_exports_bytes = 0
    approved_cleanable_bytes = 0
    archived_count = 0
    local_cleaned_count = 0

    for proj in projects:
        if not isinstance(proj, dict) or not proj.get('id'):
            continue
        pid = str(proj['id'])
        pname = str(proj.get('name') or pid)
        exports_all = [e for e in (proj.get('exports') or []) if isinstance(e, dict)]
        drive_target = da.resolve_drive_target(proj, data_dir=ddir, drive_root=droot, config=drive_cfg)
        p_storage = da.project_storage_stats(ddir, pid)
        total_local_bytes += p_storage['local_size_bytes']
        total_exports_bytes += p_storage['exports_size_bytes']

        # Collect every known work in this project (saved works + active work)
        works_map: dict[str, dict[str, Any]] = {}
        for w in (proj.get('video_works') or []):
            if isinstance(w, dict) and w.get('id'):
                works_map[str(w['id'])] = dict(w)
        active_wid = proj.get('active_work_id')
        if active_wid and str(active_wid) not in works_map:
            works_map[str(active_wid)] = {
                'id': str(active_wid),
                'title': str(proj.get('draft_reason') or 'الفيديو النشط').splitlines()[0][:100],
                'updated': proj.get('updated') or time.time(),
            }

        # Group exports by work_id
        exp_by_work: dict[str, list[dict[str, Any]]] = {}
        for e in exports_all:
            ewid = str(e.get('work_id') or '')
            if ewid:
                exp_by_work.setdefault(ewid, []).append(e)
        # Also include orphan works that have exports on disk
        for ewid in exp_by_work:
            if ewid not in works_map:
                works_map[ewid] = {'id': ewid, 'title': f'فيديو {ewid[:6]}', 'updated': exp_by_work[ewid][-1].get('at', 0)}

        proj_needs_review = 0
        proj_total = 0

        for wid, wmeta in works_map.items():
            try:
                rev = rn.load_review(ddir, pid, wid)
            except Exception:
                rev = {'notes': [], 'approved': False}
            w_exports = sorted(exp_by_work.get(wid, []), key=lambda x: float(x.get('at') or 0.0))
            latest_exp = w_exports[-1] if w_exports else None
            has_exp = latest_exp is not None
            wf_status = effective_workflow_status(rev, has_exp)

            notes = rev.get('notes') if isinstance(rev.get('notes'), list) else []
            open_notes = sum(1 for n in notes if isinstance(n, dict) and n.get('status', 'open') != 'resolved')
            resolved_notes = len(notes) - open_notes

            # Extract style_pack & aspect from active work or saved edit.json
            style_pack = None
            aspect = proj.get('ratio', '9:16')
            if wid == active_wid:
                style_pack = proj.get('style_pack')
            else:
                edit_file = ddir / pid / 'works' / wid / 'edit.json'
                if edit_file.is_file():
                    try:
                        ed = json.loads(edit_file.read_text(encoding='utf-8'))
                        style_pack = ed.get('style_pack')
                        aspect = ed.get('ratio', aspect)
                    except Exception:
                        pass

            latest_ver = str(latest_exp.get('version') or '') if latest_exp else None
            thumb_url = None
            if latest_exp and latest_ver:
                local_exp_ok = bool(latest_exp.get('path') and Path(latest_exp['path']).is_file())
                cached_thumb_ok = False
                if not local_exp_ok:
                    try:
                        cached_thumb_ok = cached_hub_thumbnail_path(ddir, pid, wid, latest_ver).is_file()
                    except ValueError:
                        cached_thumb_ok = False
                if local_exp_ok or cached_thumb_ok:
                    thumb_url = f'/hub-thumb/{pid}/{wid}/{latest_ver}.jpg'

            w_storage = da.work_storage_stats(ddir, pid, wid, w_exports)
            drive_archive = rev.get('drive_archive') if isinstance(rev.get('drive_archive'), dict) else None
            is_archived = bool(drive_archive and drive_archive.get('archived'))
            if is_archived:
                archived_count += 1
                if drive_archive.get('local_cleaned'):
                    local_cleaned_count += 1

            decision = rev.get('decision')
            if decision not in rn.DECISION_VALUES:
                decision = 'approved' if rev.get('approved') else ('rejected' if wf_status == 'rejected' else None)

            if (decision == 'approved' or wf_status in ('approved', 'ready')) and w_storage['local_mp4_exists']:
                approved_cleanable_bytes += w_storage['latest_export_size_bytes']

            updated_ts = max(
                _iso_or_ts_to_epoch(wmeta.get('updated')),
                _iso_or_ts_to_epoch(latest_exp.get('at') if latest_exp else 0),
                _iso_or_ts_to_epoch(rev.get('status_updated_at')),
                _iso_or_ts_to_epoch(rev.get('decision_at')),
                _iso_or_ts_to_epoch(rev.get('approved_at')),
                _iso_or_ts_to_epoch(drive_archive.get('archived_at') if drive_archive else 0),
                _iso_or_ts_to_epoch((rev.get('pending_send') or {}).get('queued_at') if isinstance(rev.get('pending_send'), dict) else 0),
            )
            title = str(wmeta.get('title') or f'فيديو {wid[:6]}').strip()[:120]
            qa = latest_exp.get('qa') if isinstance(latest_exp, dict) else None

            proj_total += 1
            if wf_status == 'needs_review':
                proj_needs_review += 1

            all_items.append({
                'project_id': pid,
                'project_name': pname,
                'work_id': wid,
                'title': title,
                'is_active_work': wid == active_wid,
                'workflow_status': wf_status,
                'workflow_status_ar': rn.WORKFLOW_STATUS_LABELS_AR.get(wf_status, wf_status),
                'decision': decision,
                'decision_reason': rev.get('decision_reason'),
                'decision_at': rev.get('decision_at'),
                'approved': bool(rev.get('approved', False) or decision == 'approved'),
                'approved_export': rev.get('approved_export'),
                'local_size_bytes': w_storage['local_size_bytes'],
                'local_size_mb': w_storage['local_size_mb'],
                'exports_size_bytes': w_storage['exports_size_bytes'],
                'exports_size_mb': w_storage['exports_size_mb'],
                'latest_export_size_bytes': w_storage['latest_export_size_bytes'],
                'latest_export_size_mb': w_storage['latest_export_size_mb'],
                'local_mp4_exists': w_storage['local_mp4_exists'],
                'drive_target': drive_target,
                'drive_archive': drive_archive,
                'is_archived': is_archived,
                'version_count': len(w_exports),
                'latest_version': latest_ver,
                'latest_export_url': f'/export/{pid}/{latest_ver}/final.mp4' if latest_ver else None,
                'duration': round(float(latest_exp.get('duration') or 0.0), 2) if latest_exp else 0.0,
                'resolution': f"{latest_exp.get('width', 0)}×{latest_exp.get('height', 0)}" if latest_exp and latest_exp.get('width') else None,
                'aspect': aspect,
                'style_pack': style_pack,
                'qa_status': qa.get('status') if isinstance(qa, dict) else None,
                'open_notes': open_notes,
                'resolved_notes': resolved_notes,
                'total_notes': len(notes),
                'source_chat': rev.get('source_chat'),
                'pending_send': rev.get('pending_send'),
                'thumb_url': thumb_url,
                'review_url': f'/review/{pid}/{wid}',
                'editor_url': f'/?project={pid}&work={wid}',
                'updated_at': round(updated_ts, 3),
            })

        channels.append({
            'project_id': pid,
            'project_name': pname,
            'total_works': proj_total,
            'needs_review': proj_needs_review,
            'local_size_bytes': p_storage['local_size_bytes'],
            'local_size_mb': round(p_storage['local_size_bytes'] / (1024 * 1024), 2),
            'exports_size_bytes': p_storage['exports_size_bytes'],
            'exports_size_mb': round(p_storage['exports_size_bytes'] / (1024 * 1024), 2),
            'drive_target': drive_target,
        })

    # Counts across unfiltered global hub
    counts = {st: 0 for st in rn.WORKFLOW_STATUSES}
    counts['all'] = len(all_items)
    counts['pending_send'] = sum(1 for x in all_items if isinstance(x.get('pending_send'), dict) and (x['pending_send'].get('count') or 0) > 0)
    counts['archived'] = archived_count
    for item in all_items:
        counts[item['workflow_status']] = counts.get(item['workflow_status'], 0) + 1

    # Apply optional filters
    filtered = all_items
    if project_filter and str(project_filter).strip() not in ('', 'all'):
        pf = str(project_filter).strip()
        filtered = [x for x in filtered if x['project_id'] == pf]
    if status_filter and str(status_filter).strip() not in ('', 'all'):
        sf = str(status_filter).strip().lower()
        if sf == 'pending_send':
            filtered = [x for x in filtered if isinstance(x.get('pending_send'), dict) and (x['pending_send'].get('count') or 0) > 0]
        elif sf == 'archived':
            filtered = [x for x in filtered if x.get('is_archived')]
        elif sf in rn.WORKFLOW_STATUSES:
            filtered = [x for x in filtered if x['workflow_status'] == sf]
    if query and str(query).strip():
        q = str(query).strip().casefold()
        filtered = [
            x for x in filtered
            if q in x['title'].casefold()
            or q in x['project_name'].casefold()
            or q in str(x.get('style_pack') or '').casefold()
            or q in x['work_id'].casefold()
            or q in str((x.get('drive_target') or {}).get('label') or '').casefold()
        ]

    # Sort: pending_send & needs_review first, then newest updated_at
    priority = {'needs_review': 0, 'in_progress': 1, 'approved': 2, 'ready': 3, 'complete': 4, 'rejected': 5}
    filtered.sort(
        key=lambda x: (
            0 if (isinstance(x.get('pending_send'), dict) and (x['pending_send'].get('count') or 0) > 0) else 1,
            priority.get(x['workflow_status'], 9),
            -float(x.get('updated_at') or 0.0),
        )
    )
    channels.sort(key=lambda c: (-c['needs_review'], -c['total_works'], c['project_name']))

    fp = da.studio_disk_footprint(ddir)
    storage_summary = {
        'studio_data_bytes': fp['studio_data_bytes'],
        'studio_data_gb': fp['studio_data_gb'],
        'studio_data_mb': fp['studio_data_mb'],
        'cache_and_assets_bytes': fp['cache_and_assets_bytes'],
        'cache_and_assets_mb': fp['cache_and_assets_mb'],
        'total_local_bytes': fp['studio_data_bytes'],
        'total_local_gb': fp['studio_data_gb'],
        'projects_local_bytes': total_local_bytes,
        'projects_local_gb': round(total_local_bytes / (1024 ** 3), 2),
        'total_exports_bytes': total_exports_bytes,
        'total_exports_gb': round(total_exports_bytes / (1024 ** 3), 2),
        'approved_cleanable_bytes': approved_cleanable_bytes,
        'approved_cleanable_gb': round(approved_cleanable_bytes / (1024 ** 3), 2),
        'archived_count': archived_count,
        'local_cleaned_count': local_cleaned_count,
        'drive_connected': drive_connected,
        'drive_account': drive_account,
        'drive_root': str(droot),
        'studio_root': str(studio_root),
    }

    result = {
        'ok': True,
        'counts': counts,
        'storage_summary': storage_summary,
        'channels': channels,
        'videos': filtered,
        'total_videos': len(filtered),
    }
    _HUB_SNAPSHOT_CACHE[cache_key] = (sig, now_mono, _copy.deepcopy(result))
    return result


def infer_note_category(text: str) -> str:
    """Classify a spoken/written Arabic or English feedback note into one of the 6 review categories."""
    low = str(text or '').casefold()
    for cat, kws in _CATEGORY_KEYWORDS:
        if any(kw in low for kw in kws):
            return cat
    return 'general'


def map_audio_time_to_video_time(
    audio_sec: float,
    timeline_events: list[dict[str, Any]] | None,
    *,
    default_t: float = 0.0,
    max_video_t: float | None = None,
) -> float:
    """Map an utterance's audio recording timestamp (`audio_sec`) to the exact video second watched/paused on.

    Each event in `timeline_events` has:
      - `audio_sec`: seconds since recording started
      - `video_t`: video playhead seconds at that instant
      - `playing`: bool (if True, video advances linearly at `rate` until next event; if False, pinned on paused frame!)
      - `rate`: optional playbackRate (default 1.0)
    """
    a_t = max(0.0, float(audio_sec))
    clean_ev: list[dict[str, Any]] = []
    for ev in (timeline_events or []):
        if not isinstance(ev, dict):
            continue
        try:
            ea = float(ev.get('audio_sec', 0.0))
            ev_t = float(ev.get('video_t', default_t))
            rate = float(ev.get('rate', 1.0))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(ea) and math.isfinite(ev_t) and math.isfinite(rate)):
            continue
        clean_ev.append({
            'audio_sec': max(0.0, ea),
            'video_t': max(0.0, ev_t),
            'playing': bool(ev.get('playing', False)),
            'rate': max(0.25, min(4.0, rate)),
        })
    if not clean_ev:
        out = max(0.0, float(default_t))
        return round(min(max_video_t, out) if max_video_t is not None else out, 3)

    clean_ev.sort(key=lambda e: e['audio_sec'])
    # Find last event at or before audio_sec
    anchor = clean_ev[0]
    for ev in clean_ev:
        if ev['audio_sec'] <= a_t + 1e-4:
            anchor = ev
        else:
            break

    if anchor['playing'] and a_t >= anchor['audio_sec']:
        mapped = anchor['video_t'] + (a_t - anchor['audio_sec']) * anchor['rate']
    else:
        mapped = anchor['video_t']
    mapped = max(0.0, mapped)
    if max_video_t is not None and math.isfinite(max_video_t) and max_video_t > 0:
        mapped = min(float(max_video_t), mapped)
    return round(mapped, 3)


def _run_local_whisper_on_file(audio_path: Path, root_dir: Path, data_dir: Path) -> dict[str, Any]:
    """Run Sadeq Studio's existing offline `.venv-asr` speech_worker.py on a temporary audio file."""
    asr_py = Path(os.environ.get('SADEQ_ASR_PYTHON', str(root_dir / '.venv-asr' / 'bin' / 'python')))
    worker = root_dir / 'speech_worker.py'
    if not asr_py.is_file():
        raise RuntimeError('بيئة التفريغ الصوتي المحلية (.venv-asr) غير منصّبة؛ شغّل setup-transcription.command')
    if not worker.is_file():
        raise RuntimeError('ملف speech_worker.py غير موجود')

    with tempfile.TemporaryDirectory(prefix='sadeq_voice_asr_') as tmp_out:
        out_dir = Path(tmp_out)
        prompt = 'ملاحظات مراجعة مونتاج فيديو بالعراقي والعربي والإنجليزي: كابشن، كارت، موشن، زووم، صوت، موسيقى، SFX، قص، ألوان، تايملاين.'
        cmd = [
            str(asr_py),
            str(worker),
            str(audio_path),
            str(out_dir),
            '--initial-prompt',
            prompt,
            '--data-dir',
            str(data_dir),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        tr_file = out_dir / 'transcript.json'
        if res.returncode != 0 or not tr_file.is_file():
            err_tail = (res.stderr or res.stdout or '').strip()[-300:]
            raise RuntimeError(f'فشل التفريغ الصوتي المحلي: {err_tail or "خطأ غير متوقع"}')
        return json.loads(tr_file.read_text(encoding='utf-8'))


def transcribe_voice_review(
    audio_b64: str,
    *,
    mime_type: str = 'audio/webm',
    timeline_events: list[dict[str, Any]] | None = None,
    data_dir: str | Path,
    root_dir: str | Path,
    fallback_t: float = 0.0,
    max_video_t: float | None = None,
    transcriber: Callable[[Path], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Decode browser-recorded voice feedback, transcribe locally, and map utterances to video timestamps."""
    if not isinstance(audio_b64, str) or not audio_b64.strip():
        raise ValueError('التسجيل الصوتي فارغ')
    raw_b64 = audio_b64.strip()
    if ',' in raw_b64 and raw_b64.lower().startswith('data:'):
        header, raw_b64 = raw_b64.split(',', 1)
        m_mime = re.search(r'data:([^;,]+)', header, re.I)
        if m_mime:
            mime_type = m_mime.group(1).strip().lower()
    try:
        audio_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception:
        raise ValueError('بيانات الصوت (base64) غير صالحة')
    if not audio_bytes:
        raise ValueError('التسجيل الصوتي فارغ')
    if len(audio_bytes) > MAX_VOICE_AUDIO_BYTES:
        raise ValueError(f'التسجيل الصوتي أكبر من الحد المسموح ({MAX_VOICE_AUDIO_BYTES // (1024 * 1024)} MB)')

    base_mime = str(mime_type or 'audio/webm').split(';', 1)[0].strip().lower()
    ext = _ALLOWED_AUDIO_EXTS.get(base_mime, '.webm')

    with tempfile.TemporaryDirectory(prefix='sadeq_voice_in_') as tmp_in:
        in_path = Path(tmp_in) / f'voice_review{ext}'
        in_path.write_bytes(audio_bytes)
        if transcriber is not None:
            tr = transcriber(in_path)
        else:
            tr = _run_local_whisper_on_file(in_path, Path(root_dir), Path(data_dir))

    segments = [s for s in (tr.get('segments') or []) if isinstance(s, dict) and str(s.get('text', '')).strip()]
    if not segments and isinstance(tr.get('uncertain'), list):
        # Include short voice feedback segments even if VAD was conservative on brief single-sentence notes
        segments = [s for s in tr['uncertain'] if isinstance(s, dict) and str(s.get('text', '')).strip()]

    # Group utterances that happen on virtually the same video timestamp (<=0.35s video delta & <=1.2s speech pause)
    draft_notes: list[dict[str, Any]] = []
    for seg in segments:
        txt = str(seg.get('text', '')).strip()
        if not txt:
            continue
        a_start = float(seg.get('start', 0.0))
        a_end = float(seg.get('end', a_start))
        # Anchor to speech onset (+0.15s) so talking right after seeing an issue pins to the moment spotted
        video_t = map_audio_time_to_video_time(
            a_start + min(0.15, max(0.0, (a_end - a_start) * 0.25)),
            timeline_events,
            default_t=fallback_t,
            max_video_t=max_video_t,
        )
        if (
            draft_notes
            and abs(video_t - draft_notes[-1]['t']) <= 0.35
            and (a_start - draft_notes[-1]['audio_end']) <= 1.2
            and len(draft_notes[-1]['text']) + len(txt) < 260
        ):
            draft_notes[-1]['text'] = (draft_notes[-1]['text'] + ' ' + txt).strip()
            draft_notes[-1]['audio_end'] = round(a_end, 3)
            draft_notes[-1]['category'] = infer_note_category(draft_notes[-1]['text'])
        else:
            draft_notes.append({
                't': video_t,
                'text': txt[:500],
                'category': infer_note_category(txt),
                'audio_start': round(a_start, 3),
                'audio_end': round(a_end, 3),
            })

    full_text = ' '.join(d['text'] for d in draft_notes).strip()
    return {
        'ok': True,
        'engine': tr.get('engine') or 'Silero VAD + MLX Whisper (local)',
        'language': tr.get('language'),
        'duration_sec': round(float(tr.get('duration') or 0.0), 3),
        'transcript': full_text,
        'draft_notes': draft_notes,
        'count': len(draft_notes),
    }
