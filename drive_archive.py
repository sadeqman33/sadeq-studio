#!/usr/bin/env python3
"""Sadeq Studio — Google Drive Smart Routing, Verified Archiving & Storage Metrics.

Safety invariants:
- Source media is strictly READ-ONLY forever; this module NEVER modifies or deletes source media.
- Existing Google Drive project hubs (`MS Group Hub/`, `Ecom Creative Hub/`) are preserved and
  reused directly (`.../07-مخرجات-جاهزة`); NEVER creates duplicate `Sadeq Studio/MS Group` folders.
- Folder setup ONLY runs safe `mkdir(parents=True, exist_ok=True)` — NEVER deletes or moves
  existing files on Google Drive.
- Local render cleanup (`clean_local=True`) ONLY removes the heavy rendered `final.mp4` inside
  `<data_dir>/<pid>/exports/<ver>/` AFTER verifying exact byte size + SHA-256 checksum on Drive,
  strictly preserving lightweight `edit.json`, thumbnails, project metadata, and source media.
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
import re
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable

import review_notes as rn

_STORAGE_CACHE_LOCK = threading.Lock()
_STORAGE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_STORAGE_CACHE_TTL_SEC = 3.0

DEFAULT_DRIVE_ACCOUNT = 'sadeqman44@gmail.com'
DEFAULT_DRIVE_ROOT = Path(
    '/Users/sadeq002/Library/CloudStorage/GoogleDrive-sadeqman44@gmail.com/My Drive 2'
)
STUDIO_FOLDER_NAME = 'Sadeq Studio'
MS_GROUP_HUB_NAME = 'MS Group Hub'
MS_GROUP_HUB_REL = 'MS Group Hub/07-مخرجات-جاهزة'
ECOM_HUB_NAME = 'Ecom Creative Hub'
ECOM_HUB_REL = 'Ecom Creative Hub/07-مخرجات-جاهزة'

_SAFE_PID_RE = re.compile(r'^[a-f0-9]{12}$')
_SAFE_VER_RE = re.compile(r'^[A-Za-z0-9_-]{1,80}$')
_ARABIC_DIACRITICS_RE = re.compile(r'[\u064b-\u065f\u0670\u0640]')
_UNSAFE_FS_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_ARABIC_MONTHS_RE = re.compile(
    r'(?:كانون\s+الاول|كانون\s+الثاني|شباط|اذار|نيسان|ايار|حزيران|تموز|اب|ايلول|تشرين\s+الاول|تشرين\s+الثاني|'
    r'يناير|فبراير|مارس|ابريل|مايو|يونيو|يوليو|اغسطس|سبتمبر|اكتوبر|نوفمبر|ديسمبر|'
    r'january|february|march|april|may|june|july|august|september|october|november|december)',
    re.IGNORECASE,
)
_COPY_CHUNK_BYTES = 1024 * 1024  # 1 MiB streaming chunks


def _now_iso() -> str:
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace('+00:00', 'Z')
    )


def _norm_match(text: Any) -> str:
    s = unicodedata.normalize('NFKC', str(text or '')).casefold().strip()
    s = _ARABIC_DIACRITICS_RE.sub('', s)
    s = s.translate(str.maketrans('أإآىة', 'ااايه'))
    return ' '.join(s.split())


def _sanitize_segment(text: Any, *, max_len: int = 60, fallback: str = 'مشروع') -> str:
    s = unicodedata.normalize('NFC', str(text or '')).strip()
    s = _UNSAFE_FS_CHARS_RE.sub(' ', s)
    s = re.sub(r'\s+', ' ', s).strip(' .-_•—–')
    if not s or s in ('.', '..'):
        return fallback
    if len(s) > max_len:
        s = s[:max_len].rstrip(' .-_•—–')
    return s or fallback


def _sanitize_filename(text: Any, *, max_len: int = 56, fallback: str = 'video') -> str:
    s = _sanitize_segment(text, max_len=max_len, fallback=fallback)
    s = s.replace(' ', '_')
    s = re.sub(r'_+', '_', s).strip('_')
    return s or fallback


def _is_date_or_filler_segment(seg: str) -> bool:
    norm = _norm_match(seg)
    if not norm:
        return True
    # Pure Arabic/Latin digits, dates, or "اعلانات <date>"
    stripped = re.sub(r'^(?:اعلانات|اعلان|حملة|حمله|فيديوهات|فيديو|مقاطع)\s+', '', norm)
    if _ARABIC_MONTHS_RE.search(stripped):
        return True
    if re.fullmatch(r'[\d٠-٩/\-\s]+', stripped):
        return True
    return False


def _drive_config_path(data_dir: str | Path) -> Path:
    return Path(data_dir).expanduser().resolve() / 'drive_config.json'


def load_drive_config(data_dir: str | Path | None) -> dict[str, Any]:
    if data_dir is None:
        return {'drive_root': None, 'project_overrides': {}}
    path = _drive_config_path(data_dir)
    if not path.is_file():
        return {'drive_root': None, 'project_overrides': {}}
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(raw, dict):
            return {'drive_root': None, 'project_overrides': {}}
        overrides = raw.get('project_overrides')
        return {
            'drive_root': str(raw['drive_root']).strip() if isinstance(raw.get('drive_root'), str) and raw['drive_root'].strip() else None,
            'project_overrides': copy.deepcopy(overrides) if isinstance(overrides, dict) else {},
        }
    except (OSError, ValueError):
        return {'drive_root': None, 'project_overrides': {}}


def save_drive_config(data_dir: str | Path, config: dict[str, Any]) -> dict[str, Any]:
    path = _drive_config_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = {
        'drive_root': config.get('drive_root') or None,
        'project_overrides': config.get('project_overrides') if isinstance(config.get('project_overrides'), dict) else {},
        'updated_at': _now_iso(),
    }
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix='.drive_config_', suffix='.tmp')
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(json.dumps(clean, ensure_ascii=False, indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return clean


def resolve_drive_account() -> str:
    return (os.environ.get('SADEQ_DRIVE_ACCOUNT') or '').strip() or DEFAULT_DRIVE_ACCOUNT


def resolve_drive_root(
    drive_root: str | Path | None = None,
    *,
    data_dir: str | Path | None = None,
) -> Path:
    if drive_root is not None and str(drive_root).strip():
        return Path(drive_root).expanduser()
    env_root = (os.environ.get('SADEQ_DRIVE_ROOT') or '').strip()
    if env_root:
        return Path(env_root).expanduser()
    if data_dir is not None:
        cfg = load_drive_config(data_dir)
        if cfg.get('drive_root'):
            return Path(cfg['drive_root']).expanduser()
    return DEFAULT_DRIVE_ROOT


def is_drive_connected(drive_root: str | Path) -> bool:
    p = Path(drive_root).expanduser()
    try:
        return p.is_dir() and os.access(p, os.R_OK | os.X_OK)
    except OSError:
        return False


def _validate_relative_drive_path(rel_path: str, drive_root: Path) -> str:
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValueError('مسار مجلد Google Drive مطلوب')
    raw = rel_path.strip().replace('\\', '/')
    if raw.startswith('/') or '\x00' in raw:
        raise ValueError('استخدم مساراً نسبياً داخل My Drive فقط')
    parts = [p.strip() for p in raw.split('/') if p.strip()]
    if not parts or any(p in ('.', '..') for p in parts):
        raise ValueError('مسار مجلد Google Drive غير صالح')
    clean_parts = [_sanitize_segment(p, max_len=80, fallback='folder') for p in parts]
    rel_clean = '/'.join(clean_parts)
    root_res = drive_root.resolve()
    full_res = (root_res / rel_clean).resolve()
    if not full_res.is_relative_to(root_res):
        raise ValueError('مسار المجلد خارج Google Drive المسموح')
    return rel_clean


def set_project_override(
    data_dir: str | Path,
    pid: str,
    *,
    relative_path: str | None = None,
    label: str | None = None,
    clear: bool = False,
    drive_root: str | Path | None = None,
) -> dict[str, Any]:
    if not isinstance(pid, str) or not _SAFE_PID_RE.fullmatch(pid):
        raise ValueError(f'معرّف المشروع غير صالح: {pid!r}')
    cfg = load_drive_config(data_dir)
    overrides = dict(cfg.get('project_overrides') or {})
    if clear or not relative_path:
        overrides.pop(pid, None)
    else:
        droot = resolve_drive_root(drive_root, data_dir=data_dir)
        rel_clean = _validate_relative_drive_path(relative_path, droot)
        is_hub = not rel_clean.startswith(STUDIO_FOLDER_NAME + '/') and rel_clean != STUDIO_FOLDER_NAME
        overrides[pid] = {
            'relative_path': rel_clean,
            'label': (str(label).strip()[:120] if isinstance(label, str) and label.strip() else rel_clean.replace('/', ' / ')),
            'is_existing_hub': is_hub,
        }
    cfg['project_overrides'] = overrides
    return save_drive_config(data_dir, cfg)


def _extract_trendy_subfolder(project_name: str) -> str | None:
    """Extract clean campaign subfolder name under `Sadeq Studio/تريندي/` (stripping dates & prefixes)."""
    parts = [seg.strip() for seg in re.split(r'[|—–•]+', str(project_name or '')) if seg.strip()]
    kept: list[str] = []
    for seg in parts:
        norm = _norm_match(seg)
        if norm in ('تريندي', 'ترندي', 'trendy'):
            continue
        if _is_date_or_filler_segment(seg):
            continue
        # Strip leading trendy prefix if joined with a hyphen or space
        cleaned = re.sub(r'^(?:تريندي|ترندي|trendy)\s*[-–—:]*\s*', '', seg.strip(), flags=re.IGNORECASE).strip()
        if not cleaned or _is_date_or_filler_segment(cleaned):
            continue
        kept.append(_sanitize_segment(cleaned, max_len=48, fallback=''))
    kept = [k for k in kept if k]
    if not kept:
        return None
    joined = ' - '.join(kept[:2])
    return _sanitize_segment(joined, max_len=56, fallback='عام')


def resolve_drive_target(
    project: dict[str, Any] | str,
    *,
    data_dir: str | Path | None = None,
    drive_root: str | Path | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve the exact Google Drive destination folder for a Sadeq Studio project.

    Priority:
    1. Explicit per-project override in `<data_dir>/drive_config.json`.
    2. Existing dedicated Drive Hubs (`MS Group Hub/07-مخرجات-جاهزة`, `Ecom Creative Hub/07-مخرجات-جاهزة`)
       — NEVER duplicated under `Sadeq Studio/`.
    3. Clean categorized subfolders inside `Sadeq Studio/`.
    """
    droot = resolve_drive_root(drive_root, data_dir=data_dir)
    if isinstance(project, dict):
        pid = str(project.get('id') or '').strip()
        pname = str(project.get('name') or pid).strip()
    else:
        pid = ''
        pname = str(project or '').strip()

    cfg = config if isinstance(config, dict) else load_drive_config(data_dir)
    overrides = cfg.get('project_overrides') if isinstance(cfg.get('project_overrides'), dict) else {}

    # 1. Custom per-project override
    if pid and isinstance(overrides.get(pid), dict) and overrides[pid].get('relative_path'):
        ov = overrides[pid]
        try:
            rel_clean = _validate_relative_drive_path(str(ov['relative_path']), droot)
            full_path = (droot.resolve() / rel_clean).resolve()
            is_hub = bool(ov.get('is_existing_hub', not rel_clean.startswith(STUDIO_FOLDER_NAME + '/')))
            hub_name = rel_clean.split('/', 1)[0]
            label = str(ov.get('label') or rel_clean.replace('/', ' / '))
            short_label = hub_name if is_hub else rel_clean.replace(STUDIO_FOLDER_NAME + '/', '', 1).replace('/', ' / ')
            return {
                'label': label,
                'short_label': short_label,
                'relative_path': rel_clean,
                'path': str(full_path),
                'is_existing_hub': is_hub,
                'hub_name': hub_name,
                'exists': full_path.is_dir(),
                'is_override': True,
            }
        except ValueError:
            pass

    norm = _norm_match(pname)

    # 2. Existing dedicated hubs — NEVER create duplicate folders under Sadeq Studio/
    if (
        re.search(r'(?:^|\b)ms[\s_-]*group(?:\b|$)', norm)
        or 'ام اس جروب' in norm
        or 'ام اس كروب' in norm
    ):
        rel = MS_GROUP_HUB_REL
        full_path = (droot.resolve() / rel).resolve()
        return {
            'label': f'{MS_GROUP_HUB_NAME} / 07-مخرجات-جاهزة',
            'short_label': MS_GROUP_HUB_NAME,
            'relative_path': rel,
            'path': str(full_path),
            'is_existing_hub': True,
            'hub_name': MS_GROUP_HUB_NAME,
            'exists': full_path.is_dir(),
            'is_override': False,
        }

    if (
        re.search(r'(?:^|\b)leto(?:\b|$)', norm)
        or 'ليتو' in norm
        or 'ecom creative hub' in norm
    ):
        rel = ECOM_HUB_REL
        full_path = (droot.resolve() / rel).resolve()
        return {
            'label': f'{ECOM_HUB_NAME} / 07-مخرجات-جاهزة',
            'short_label': ECOM_HUB_NAME,
            'relative_path': rel,
            'path': str(full_path),
            'is_existing_hub': True,
            'hub_name': ECOM_HUB_NAME,
            'exists': full_path.is_dir(),
            'is_override': False,
        }

    # 3. Clean categorized subfolders inside `Sadeq Studio/`
    if 'تريندي' in norm or 'ترندي' in norm or re.search(r'(?:^|\b)trendy(?:\b|$)', norm):
        campaign = _extract_trendy_subfolder(pname)
        rel = f'{STUDIO_FOLDER_NAME}/تريندي/{campaign}' if campaign else f'{STUDIO_FOLDER_NAME}/تريندي'
        short_label = f'تريندي / {campaign}' if campaign else 'تريندي'
    elif 'الاكاديميه' in norm or 'اكاديميه' in norm or re.search(r'(?:^|\b)academy(?:\b|$)', norm):
        rel = f'{STUDIO_FOLDER_NAME}/الأكاديمية'
        short_label = 'Sadeq Studio / الأكاديمية'
    elif 'مزرعتي' in norm or 'mazraati' in norm:
        rel = f'{STUDIO_FOLDER_NAME}/مزرعتي'
        short_label = 'Sadeq Studio / مزرعتي'
    elif '8bit' in norm or '8-bit' in norm or '8-بت' in norm or 'علوم 8' in norm:
        rel = f'{STUDIO_FOLDER_NAME}/8Bit Science'
        short_label = 'Sadeq Studio / 8Bit Science'
    elif 'رواق دجله' in norm:
        rel = f'{STUDIO_FOLDER_NAME}/رواق دجلة'
        short_label = 'Sadeq Studio / رواق دجلة'
    elif 'احاطات المهام' in norm or 'operation beacon' in norm:
        rel = f'{STUDIO_FOLDER_NAME}/إحاطات المهام'
        short_label = 'Sadeq Studio / إحاطات المهام'
    elif 'اخبار العراق' in norm:
        rel = f'{STUDIO_FOLDER_NAME}/أخبار العراق'
        short_label = 'Sadeq Studio / أخبار العراق'
    elif 'الرتل' in norm:
        rel = f'{STUDIO_FOLDER_NAME}/الرتل'
        short_label = 'Sadeq Studio / الرتل'
    else:
        primary = re.split(r'[|—–•]+', pname)[0].strip() if pname else ''
        folder = _sanitize_segment(primary or pname or pid, max_len=56, fallback=pid or 'عام')
        rel = f'{STUDIO_FOLDER_NAME}/{folder}'
        short_label = f'Sadeq Studio / {folder}'

    full_path = (droot.resolve() / rel).resolve()
    if not full_path.is_relative_to(droot.resolve()):
        raise ValueError('مسار المجلد المحسوب خارج Google Drive')
    return {
        'label': rel.replace('/', ' / '),
        'short_label': short_label,
        'relative_path': rel,
        'path': str(full_path),
        'is_existing_hub': False,
        'hub_name': STUDIO_FOLDER_NAME,
        'exists': full_path.is_dir(),
        'is_override': False,
    }


def _dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return int(path.stat().st_size)
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(path):
        for fname in files:
            try:
                total += int((Path(root) / fname).stat().st_size)
            except OSError:
                continue
    return total


def work_storage_stats(
    data_dir: str | Path,
    pid: str,
    wid: str,
    work_exports: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute exact local disk bytes for a single work (its exports + work metadata dir)."""
    base = Path(data_dir).expanduser().resolve() / pid
    exports_root = base / 'exports'
    seen_vers: set[str] = set()
    exports_bytes = 0
    latest_export_bytes = 0
    local_mp4_exists = False

    exps = [e for e in (work_exports or []) if isinstance(e, dict)]
    for exp in exps:
        ver = str(exp.get('version') or '').strip()
        if ver and _SAFE_VER_RE.fullmatch(ver) and ver not in seen_vers:
            seen_vers.add(ver)
            vdir = (exports_root / ver).resolve()
            if vdir.is_relative_to(exports_root.resolve()) and vdir.exists():
                exports_bytes += _dir_size_bytes(vdir)
        elif exp.get('path'):
            p = Path(str(exp['path']))
            if p.is_file() and p.resolve().is_relative_to(exports_root.resolve()):
                exports_bytes += int(p.stat().st_size)

    if exps:
        latest = exps[-1]
        lp = Path(str(latest.get('path') or '')) if latest.get('path') else None
        if lp and lp.is_file():
            local_mp4_exists = True
            try:
                latest_export_bytes = int(lp.stat().st_size)
            except OSError:
                latest_export_bytes = 0

    work_dir = (base / 'works' / wid).resolve()
    work_dir_bytes = (
        _dir_size_bytes(work_dir)
        if work_dir.is_relative_to((base / 'works').resolve()) and work_dir.exists()
        else 0
    )
    local_bytes = exports_bytes + work_dir_bytes
    return {
        'local_size_bytes': local_bytes,
        'local_size_mb': round(local_bytes / (1024 * 1024), 2),
        'exports_size_bytes': exports_bytes,
        'exports_size_mb': round(exports_bytes / (1024 * 1024), 2),
        'work_dir_size_bytes': work_dir_bytes,
        'latest_export_size_bytes': latest_export_bytes,
        'latest_export_size_mb': round(latest_export_bytes / (1024 * 1024), 2),
        'local_mp4_exists': local_mp4_exists,
    }


def invalidate_storage_cache(data_dir: str | Path | None = None) -> None:
    """Clear cached Sadeq Studio disk footprint so deletes/cleans/exports reflect immediately."""
    with _STORAGE_CACHE_LOCK:
        if data_dir is None:
            _STORAGE_CACHE.clear()
        else:
            key = str(Path(data_dir).expanduser().resolve())
            _STORAGE_CACHE.pop(key, None)


def studio_disk_footprint(
    data_dir: str | Path,
    *,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Compute exact real local disk usage occupied by Sadeq Studio (`data_dir`),
    breaking it down into projects, exports, and caches/libraries (3s TTL cached).
    """
    ddir = Path(data_dir).expanduser().resolve()
    key = str(ddir)
    now = time.monotonic()
    if not force_refresh:
        with _STORAGE_CACHE_LOCK:
            cached = _STORAGE_CACHE.get(key)
            if cached and (now - cached[0]) < _STORAGE_CACHE_TTL_SEC:
                return copy.deepcopy(cached[1])

    total_bytes = 0
    projects_bytes = 0
    exports_bytes = 0
    cache_bytes = 0
    project_count = 0

    if ddir.is_dir():
        try:
            with os.scandir(ddir) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            sz = int(entry.stat(follow_symlinks=False).st_size)
                            total_bytes += sz
                            cache_bytes += sz
                        elif entry.is_dir(follow_symlinks=False):
                            epath = Path(entry.path)
                            sz = _dir_size_bytes(epath)
                            total_bytes += sz
                            if _SAFE_PID_RE.fullmatch(entry.name) and (epath / 'project.json').is_file():
                                project_count += 1
                                projects_bytes += sz
                                exports_bytes += _dir_size_bytes(epath / 'exports')
                            else:
                                cache_bytes += sz
                    except OSError:
                        continue
        except OSError:
            pass

    result: dict[str, Any] = {
        'studio_data_bytes': total_bytes,
        'studio_data_gb': round(total_bytes / (1024 ** 3), 2),
        'studio_data_mb': round(total_bytes / (1024 * 1024), 2),
        'projects_bytes': projects_bytes,
        'projects_gb': round(projects_bytes / (1024 ** 3), 2),
        'exports_bytes': exports_bytes,
        'exports_gb': round(exports_bytes / (1024 ** 3), 2),
        'cache_and_assets_bytes': cache_bytes,
        'cache_and_assets_mb': round(cache_bytes / (1024 * 1024), 2),
        'project_count': project_count,
        'data_dir': key,
    }
    with _STORAGE_CACHE_LOCK:
        _STORAGE_CACHE[key] = (now, copy.deepcopy(result))
    return result


def project_storage_stats(data_dir: str | Path, pid: str) -> dict[str, int]:
    """Compute total local bytes and exports bytes for an entire project folder in data_dir."""
    base = Path(data_dir).expanduser().resolve() / pid
    if not base.is_dir():
        return {'local_size_bytes': 0, 'exports_size_bytes': 0}
    return {
        'local_size_bytes': _dir_size_bytes(base),
        'exports_size_bytes': _dir_size_bytes(base / 'exports'),
    }


def ensure_drive_folders(
    projects: list[dict[str, Any]],
    *,
    data_dir: str | Path | None = None,
    drive_root: str | Path | None = None,
) -> dict[str, Any]:
    """Safely create `Sadeq Studio/`, `MS Group Hub/07-مخرجات-جاهزة`, and categorized project folders.

    NEVER deletes, moves, or overwrites any existing Drive file or folder.
    """
    droot = resolve_drive_root(drive_root, data_dir=data_dir)
    account = resolve_drive_account()
    studio_root = droot / STUDIO_FOLDER_NAME
    if not is_drive_connected(droot):
        return {
            'ok': False,
            'drive_connected': False,
            'drive_account': account,
            'drive_root': str(droot),
            'studio_root': str(studio_root),
            'error': f'مجلد Google Drive غير متصل أو غير موجود: {droot}',
            'created_folders': [],
            'existing_folders': [],
            'projects': [],
        }

    cfg = load_drive_config(data_dir)
    created: list[str] = []
    existing: list[str] = []
    seen_rels: set[str] = set()

    def _ensure_rel(rel: str) -> None:
        if rel in seen_rels:
            return
        seen_rels.add(rel)
        target = (droot.resolve() / rel).resolve()
        if not target.is_relative_to(droot.resolve()):
            raise ValueError(f'مسار خارج Google Drive: {rel}')
        if target.is_dir():
            existing.append(rel)
        else:
            target.mkdir(parents=True, exist_ok=True)
            created.append(rel)

    _ensure_rel(STUDIO_FOLDER_NAME)
    if (droot / MS_GROUP_HUB_NAME).is_dir():
        _ensure_rel(MS_GROUP_HUB_REL)
    if (droot / ECOM_HUB_NAME).is_dir():
        _ensure_rel(ECOM_HUB_REL)

    project_rows: list[dict[str, Any]] = []
    for proj in projects:
        if not isinstance(proj, dict) or not proj.get('id'):
            continue
        target = resolve_drive_target(proj, data_dir=data_dir, drive_root=droot, config=cfg)
        _ensure_rel(target['relative_path'])
        # Refresh exists flag after safe mkdir
        target['exists'] = Path(target['path']).is_dir()
        project_rows.append({
            'project_id': str(proj['id']),
            'project_name': str(proj.get('name') or proj['id']),
            'drive_target': target,
        })

    return {
        'ok': True,
        'drive_connected': True,
        'drive_account': account,
        'drive_root': str(droot),
        'studio_root': str(studio_root),
        'studio_root_exists': studio_root.is_dir(),
        'created_folders': sorted(created),
        'existing_folders': sorted(existing),
        'projects': project_rows,
    }


def sha256_file(path: Path) -> tuple[int, str]:
    """Compute exact byte size and SHA-256 hex digest using constant-memory streaming chunks."""
    h = hashlib.sha256()
    total = 0
    with path.open('rb') as f:
        while True:
            chunk = f.read(_COPY_CHUNK_BYTES)
            if not chunk:
                break
            h.update(chunk)
            total += len(chunk)
    return total, h.hexdigest()


def _stream_copy_atomic(src: Path, dest: Path) -> None:
    """Stream-copy `src` into `dest` via a sibling temp file + fsync + atomic replace."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f'{dest.stem}.sadeq_tmp_{os.getpid()}_{os.urandom(4).hex()}.part'
    try:
        with src.open('rb') as fin, tmp.open('wb') as fout:
            while True:
                buf = fin.read(_COPY_CHUNK_BYTES)
                if not buf:
                    break
                fout.write(buf)
            fout.flush()
            os.fsync(fout.fileno())
        os.replace(tmp, dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _assert_not_source_media(candidate: Path, project: dict[str, Any]) -> None:
    cand_res = candidate.resolve()
    sources: list[str] = []
    if project.get('source'):
        sources.append(str(project['source']))
    for ms in project.get('media_sources') or []:
        if ms:
            sources.append(str(ms))
    for asset in project.get('assets') or []:
        if isinstance(asset, dict) and asset.get('path'):
            sources.append(str(asset['path']))
    for s in sources:
        try:
            sp = Path(s).expanduser().resolve()
        except OSError:
            continue
        if cand_res == sp or sp.is_relative_to(cand_res):
            raise ValueError('عملية محظورة: ملفات المصدر للقراءة فقط ولا يمكن حذفها أبداً')


def archive_work_export(
    data_dir: str | Path,
    project: dict[str, Any],
    work_id: str,
    *,
    export_version: str | None = None,
    clean_local: bool = False,
    drive_root: str | Path | None = None,
    ensure_thumb_cb: Callable[[Path, Path, str, str, str, float | None], Any] | None = None,
) -> dict[str, Any]:
    """Copy a work's rendered MP4 to its resolved Google Drive folder, verify SHA-256 + byte size,
    persist `drive_archive` metadata, and optionally clean ONLY the local heavy `final.mp4`.

    Note: Mutates the matching export record inside `project['exports']` in-place so the caller
    can persist `project.json` under `LOCK`.
    """
    ddir = Path(data_dir).expanduser().resolve()
    pid = str(project.get('id') or '').strip()
    if not _SAFE_PID_RE.fullmatch(pid):
        raise ValueError(f'معرّف المشروع غير صالح: {pid!r}')

    droot = resolve_drive_root(drive_root, data_dir=ddir)
    if not is_drive_connected(droot):
        raise RuntimeError(f'مجلد Google Drive غير متصل حالياً ({droot}) — تأكد من تشغيل Google Drive')

    all_work_exports = [
        e for e in (project.get('exports') or [])
        if isinstance(e, dict) and str(e.get('work_id') or '') == str(work_id)
    ]
    if not all_work_exports:
        raise ValueError('لا يوجد تصدير MP4 جاهز لهذا الفيديو — صدّر الفيديو أولاً قبل الأرشفة للدرايف')

    if export_version:
        target_exp = next((e for e in reversed(all_work_exports) if str(e.get('version') or '') == str(export_version)), None)
        if target_exp is None:
            raise ValueError(f'نسخة التصدير غير موجودة لهذا الفيديو: {export_version}')
    else:
        # Prefer latest export whose local final.mp4 still exists; otherwise fall back to latest export
        existing_local = [
            e for e in all_work_exports
            if e.get('path') and Path(str(e['path'])).is_file()
        ]
        target_exp = existing_local[-1] if existing_local else all_work_exports[-1]

    ver = str(target_exp.get('version') or '').strip()
    if not _SAFE_VER_RE.fullmatch(ver):
        raise ValueError(f'اسم نسخة التصدير غير صالح: {ver!r}')

    raw_src = str(target_exp.get('path') or '').strip()
    if not raw_src:
        raise ValueError('مسار ملف التصدير مفقود')
    src_mp4 = Path(raw_src).expanduser().resolve()
    exports_root = (ddir / pid / 'exports').resolve()
    if src_mp4.name != 'final.mp4' or not src_mp4.is_relative_to(exports_root):
        raise ValueError('مسار ملف التصدير خارج مجلد exports المسموح')
    _assert_not_source_media(src_mp4, project)

    target = resolve_drive_target(project, data_dir=ddir, drive_root=droot)
    review_before = rn.load_review(ddir, pid, work_id)
    prev_archive = review_before.get('drive_archive') if isinstance(review_before.get('drive_archive'), dict) else None

    # Idempotent handling if local MP4 was ALREADY cleaned after a verified Drive archive of this exact version
    if not src_mp4.is_file():
        if (
            prev_archive
            and prev_archive.get('archived')
            and str(prev_archive.get('export_version') or '') == ver
            and prev_archive.get('path')
            and Path(str(prev_archive['path'])).is_file()
        ):
            drive_file = Path(str(prev_archive['path']))
            expected_size = int(prev_archive.get('size_bytes') or 0)
            if expected_size > 0 and drive_file.stat().st_size == expected_size:
                return {
                    'ok': True,
                    'project_id': pid,
                    'work_id': work_id,
                    'export_version': ver,
                    'drive_target': target,
                    'drive_archive': copy.deepcopy(prev_archive),
                    'freed_bytes': 0,
                    'freed_mb': 0.0,
                    'already_archived': True,
                    'local_cleaned': bool(prev_archive.get('local_cleaned', True)),
                    'review': review_before,
                }
        raise FileNotFoundError(f'ملف التصدير المحلي غير موجود على القرص: {ver}/final.mp4')

    # Guarantee poster thumbnail is cached BEFORE any optional local cleanup
    if ensure_thumb_cb is not None:
        try:
            ensure_thumb_cb(src_mp4, ddir, pid, work_id, ver, target_exp.get('duration'))
        except Exception:
            pass

    src_size, src_sha = sha256_file(src_mp4)
    if src_size <= 0:
        raise ValueError('ملف التصدير فارغ (0 bytes) ولا يمكن أرشفته')

    work_row = next(
        (w for w in (project.get('video_works') or []) if isinstance(w, dict) and str(w.get('id')) == str(work_id)),
        None,
    )
    work_title = str((work_row or {}).get('title') or f'video_{work_id[:6]}').strip()
    safe_title = _sanitize_filename(work_title, max_len=52, fallback=f'video_{work_id[:6]}')

    target_dir = Path(target['path'])
    target_dir.mkdir(parents=True, exist_ok=True)
    target['exists'] = True

    base_stem = f'{safe_title}__{work_id[:6]}__{ver}'
    dest_path = (target_dir / f'{base_stem}.mp4').resolve()
    if not dest_path.is_relative_to(droot.resolve()):
        raise ValueError('مسار الحفظ على Google Drive خارج المجلد المسموح')

    already_identical = False
    if dest_path.is_file():
        dst_size, dst_sha = sha256_file(dest_path)
        if dst_size == src_size and dst_sha == src_sha:
            already_identical = True
        else:
            dest_path = (target_dir / f'{base_stem}__{src_sha[:8]}.mp4').resolve()
            if dest_path.is_file():
                dst_size2, dst_sha2 = sha256_file(dest_path)
                if dst_size2 == src_size and dst_sha2 == src_sha:
                    already_identical = True

    if not already_identical:
        _stream_copy_atomic(src_mp4, dest_path)
        dst_size, dst_sha = sha256_file(dest_path)
        if dst_size != src_size or dst_sha != src_sha:
            dest_path.unlink(missing_ok=True)
            raise RuntimeError(
                'فشل التحقق من تطابق الحجم و SHA-256 بعد النسخ إلى Google Drive — '
                'تم حذف النسخة الناقصة والإبقاء على الملف المحلي سليماً'
            )

    now_iso = _now_iso()
    archive_meta: dict[str, Any] = {
        'archived': True,
        'path': str(dest_path),
        'relative_path': str(dest_path.relative_to(droot.resolve())),
        'folder_path': str(target_dir),
        'folder_label': target['label'],
        'short_label': target['short_label'],
        'is_existing_hub': bool(target['is_existing_hub']),
        'filename': dest_path.name,
        'export_version': ver,
        'size_bytes': src_size,
        'size_mb': round(src_size / (1024 * 1024), 2),
        'sha256': src_sha,
        'verified': True,
        'archived_at': now_iso,
        'local_cleaned': False,
        'local_cleaned_at': None,
        'freed_bytes': 0,
        'freed_mb': 0.0,
    }

    # Record verified archive metadata BEFORE any local deletion
    review_after = rn.record_drive_archive(ddir, pid, work_id, archive_meta)
    target_exp['drive_archive_path'] = str(dest_path)
    target_exp['drive_archived_at'] = now_iso
    target_exp['drive_sha256'] = src_sha

    freed_bytes = 0
    if clean_local:
        # Final sanity verification right before removing ONLY local final.mp4
        if not dest_path.is_file() or dest_path.stat().st_size != src_size:
            raise RuntimeError('تعذر تأكيد وجود نسخة Google Drive قبل التنظيف المحلي — لم يُحذف أي ملف')
        src_mp4.unlink()
        freed_bytes = src_size
        archive_meta['local_cleaned'] = True
        archive_meta['local_cleaned_at'] = _now_iso()
        archive_meta['freed_bytes'] = freed_bytes
        archive_meta['freed_mb'] = round(freed_bytes / (1024 * 1024), 2)
        review_after = rn.record_drive_archive(ddir, pid, work_id, archive_meta)
        target_exp['local_cleaned'] = True
        target_exp['local_cleaned_at'] = archive_meta['local_cleaned_at']

    return {
        'ok': True,
        'project_id': pid,
        'work_id': work_id,
        'export_version': ver,
        'drive_target': target,
        'drive_archive': archive_meta,
        'freed_bytes': freed_bytes,
        'freed_mb': round(freed_bytes / (1024 * 1024), 2),
        'already_archived': already_identical,
        'local_cleaned': bool(archive_meta['local_cleaned']),
        'review': review_after,
    }


def build_drive_status(
    data_dir: str | Path,
    projects: list[dict[str, Any]],
    *,
    drive_root: str | Path | None = None,
) -> dict[str, Any]:
    """Return full Google Drive connection status, storage totals, and per-project folder routing."""
    ddir = Path(data_dir).expanduser().resolve()
    droot = resolve_drive_root(drive_root, data_dir=ddir)
    account = resolve_drive_account()
    connected = is_drive_connected(droot)
    studio_root = droot / STUDIO_FOLDER_NAME
    cfg = load_drive_config(ddir)

    total_local = 0
    total_exports = 0
    approved_cleanable = 0
    archived_count = 0
    local_cleaned_count = 0
    proj_rows: list[dict[str, Any]] = []

    for proj in projects:
        if not isinstance(proj, dict) or not proj.get('id'):
            continue
        pid = str(proj['id'])
        target = resolve_drive_target(proj, data_dir=ddir, drive_root=droot, config=cfg)
        pstats = project_storage_stats(ddir, pid)
        total_local += pstats['local_size_bytes']
        total_exports += pstats['exports_size_bytes']

        works_list = [w for w in (proj.get('video_works') or []) if isinstance(w, dict) and w.get('id')]
        exps_all = [e for e in (proj.get('exports') or []) if isinstance(e, dict)]
        exp_by_work: dict[str, list[dict[str, Any]]] = {}
        for e in exps_all:
            ewid = str(e.get('work_id') or '')
            if ewid:
                exp_by_work.setdefault(ewid, []).append(e)

        for w in works_list:
            wid = str(w['id'])
            try:
                rev = rn.load_review(ddir, pid, wid)
            except Exception:
                rev = {}
            da = rev.get('drive_archive') if isinstance(rev.get('drive_archive'), dict) else None
            if da and da.get('archived'):
                archived_count += 1
                if da.get('local_cleaned'):
                    local_cleaned_count += 1
            is_approved = (
                rev.get('decision') == 'approved'
                or rev.get('workflow_status') in ('approved', 'ready')
                or bool(rev.get('approved'))
            )
            if is_approved:
                wexps = exp_by_work.get(wid, [])
                if wexps:
                    latest_p = Path(str(wexps[-1].get('path') or '')) if wexps[-1].get('path') else None
                    if latest_p and latest_p.is_file():
                        try:
                            approved_cleanable += int(latest_p.stat().st_size)
                        except OSError:
                            pass

        proj_rows.append({
            'project_id': pid,
            'project_name': str(proj.get('name') or pid),
            'works_count': len(works_list),
            'exports_count': len(exps_all),
            'local_size_bytes': pstats['local_size_bytes'],
            'local_size_mb': round(pstats['local_size_bytes'] / (1024 * 1024), 2),
            'exports_size_bytes': pstats['exports_size_bytes'],
            'exports_size_mb': round(pstats['exports_size_bytes'] / (1024 * 1024), 2),
            'drive_target': target,
        })

    proj_rows.sort(key=lambda r: (-r['exports_size_bytes'], r['project_name']))
    fp = studio_disk_footprint(ddir, force_refresh=True)
    storage_summary = {
        'studio_data_bytes': fp['studio_data_bytes'],
        'studio_data_gb': fp['studio_data_gb'],
        'studio_data_mb': fp['studio_data_mb'],
        'cache_and_assets_bytes': fp['cache_and_assets_bytes'],
        'cache_and_assets_mb': fp['cache_and_assets_mb'],
        'total_local_bytes': fp['studio_data_bytes'],
        'total_local_gb': fp['studio_data_gb'],
        'projects_local_bytes': total_local,
        'projects_local_gb': round(total_local / (1024 ** 3), 2),
        'total_exports_bytes': total_exports,
        'total_exports_gb': round(total_exports / (1024 ** 3), 2),
        'approved_cleanable_bytes': approved_cleanable,
        'approved_cleanable_gb': round(approved_cleanable / (1024 ** 3), 2),
        'archived_count': archived_count,
        'local_cleaned_count': local_cleaned_count,
        'drive_connected': connected,
        'drive_account': account,
        'drive_root': str(droot),
        'studio_root': str(studio_root),
    }

    return {
        'ok': True,
        'drive_connected': connected,
        'drive_account': account,
        'drive_root': str(droot),
        'studio_root': str(studio_root),
        'studio_root_exists': studio_root.is_dir() if connected else False,
        'storage_summary': storage_summary,
        'projects': proj_rows,
    }
