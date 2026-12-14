"""Fast Reference Link Reverse-Engineering Gateway for Sadeq Studio.

Takes ANY public reference video link (Pinterest `pin.it`/`pinterest.com/pin/`,
YouTube/Shorts, Vimeo, direct `.mp4`/`.mov` URL, or a local read-only file /
project asset), runs a fast parallel 7-layer forensic pipeline:

  1. Probe & Pacing/Cuts (`ffprobe` + `scdet=t=12` + hook ASL + climax min shot + motion)
  2. Visual Sheets (`hook_strip.png` 0-6s @ 2fps + 12-frame `contact_sheet.png`) + Color/Mood/Headroom
  3. On-Screen Writing OCR (`vision_ocr.ocr_frames` with graceful fallback)
  4. Audio, Music, BPM, Beat-Sync & SFX (`audio_forensics.analyze_audio` with pure-Python DSP fallback)
  5. Speech Transcription & Prosody (`speech_worker.py` via `.venv-asr` when available & enabled)
  6. Archetype Classification & Custom Style Pack Synthesis (`origin='reference_gateway'`)
  7. Actionable `clone_blueprint` + Iraqi/Arabic Forensic Summary (`summary_ar`)

And compiles that reference's editing DNA onto any Sadeq Studio project's OWN
real footage & transcripts (`apply_reference_to_project`) into a 100% editable
Timeline v2 work via `style_compiler.compile_edit_spec()`.

Design & Safety Rules (AGENTS.md):
- Source media is strictly read-only — never modified or written beside.
- Caches & analysis outputs persist ONLY under `<data_dir>/.render-cache/reference-gateway/`
  and `<data_dir>/style-packs/`.
- NEVER bypasses paywalls, login walls, cookies, or CAPTCHAs.
- NEVER copies reference video speech, footage, or commercial claims into the user's
  video — transfers ONLY editing style, rhythm, palette (respecting project brand
  memory), layout, transitions, camera motion, SFX cadence, and film finish onto
  the user's OWN real footage and aligned transcripts.
"""
from __future__ import annotations

import argparse
import array
import concurrent.futures
import copy
import datetime
import hashlib
import html as html_lib
import importlib
import inspect
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFont

import project_memory as pm
import style_compiler
import style_extractor
import style_packs
import timeline_v2 as tv2
import typography

try:
    import prosody_align  # noqa: F401
except Exception:
    prosody_align = None  # type: ignore

ROOT = Path(__file__).resolve().parent
SCHEMA_VERSION = 'sadeq.reference_analysis.v1'
MAX_DIRECT_DOWNLOAD_BYTES = 250 * 1024 * 1024  # 250 MB safety cap
DEFAULT_USER_AGENT = (
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15'
)

_SAFE_REF_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,80}$')
_PIN_ID_RE = re.compile(r'(?:/pin/|id=)(\d{6,})')
_DIRECT_VIDEO_EXTS = ('.mp4', '.mov', '.m4v', '.webm')
_ARABIC_CHAR_RE = re.compile(r'[\u0600-\u06FF]')
_NUMERIC_TOKEN_RE = re.compile(r'^[+\-$€£¥]?\d+(?:[.,:/-]\d+)*(?:%|[$€£¥×kKmMbB])?$')
_EBUR128_I_RE = re.compile(r'\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS')
_EBUR128_LRA_RE = re.compile(r'\bLRA:\s*(-?\d+(?:\.\d+)?)\s*LU')
_EBUR128_PEAK_RE = re.compile(r'\bPeak:\s*(-?\d+(?:\.\d+)?)\s*dBFS')

_FORBIDDEN_DOWNLOAD_FLAGS = (
    '--cookies',
    '--cookies-from-browser',
    '--username',
    '--password',
    '--netrc',
    '--twofactor',
    '--video-password',
    '--impersonate',
)

_GATED_ERROR_TOKENS = (
    'sign in',
    'login',
    'log in',
    'private video',
    'private pin',
    'members-only',
    'members only',
    'cookies',
    'confirm your age',
    'age-restricted',
    'captcha',
    'verify you are human',
    'cloudflare',
    'turnstile',
    'challenge',
    'bot',
    'paywall',
    'subscription',
    'purchase',
    'drm',
    'http error 401',
    'http error 403',
    '403 forbidden',
    '401 unauthorized',
    'authentication',
    'account required',
)

SUPPORTED_ARCHETYPES = (
    'realestate-speedramp',
    'walktalk-gold-depth',
    'luxury-serif-authority',
    'glass-clarity',
    'editorial-spotlight',
    'studio-wall-depth',
    'podcast-rhythm',
    'hairline-editorial',
    'tactile-story',
)

_ARCHETYPE_FALLBACK_BUILTIN: dict[str, str] = {
    'realestate-speedramp': 'studio-wall-depth',
    'walktalk-gold-depth': 'editorial-spotlight',
    'luxury-serif-authority': 'lounge-prestige',
    'glass-clarity': 'glass-clarity',
    'editorial-spotlight': 'editorial-spotlight',
    'studio-wall-depth': 'studio-wall-depth',
    'podcast-rhythm': 'podcast-rhythm',
    'hairline-editorial': 'hairline-editorial',
    'tactile-story': 'tactile-story',
}

_ARCHETYPE_LABELS_AR: dict[str, str] = {
    'realestate-speedramp': 'تور عقاري سبيد-رامب (إيقاع سريع متزامن)',
    'walktalk-gold-depth': 'مشي وحوار عمق ذهبي (عنوان خلف المتحدث)',
    'luxury-serif-authority': 'سلطة تحريرية فاخرة (تباين خطي رصين)',
    'glass-clarity': 'بطاقات زجاجية نظيفة (إعلانات وشرح خدمات)',
    'editorial-spotlight': 'تغطية تحريرية دافئة (ومضات ضوء وإطارات)',
    'studio-wall-depth': 'عمق الجدار للاستوديو (متحدث وعنوان بالعمق)',
    'podcast-rhythm': 'إيقاع البودكاست والمقابلات',
    'hairline-editorial': 'خط شعرة تحريري هادئ',
    'tactile-story': 'قصة ورقية دافئة وملموسة',
}


class ReferenceSourceError(RuntimeError):
    """Honest Arabic + English error when a reference link/file cannot be resolved cleanly."""

    def __init__(self, code: str, message_ar: str, message_en: str) -> None:
        self.code = str(code)
        self.message_ar = str(message_ar)
        self.message_en = str(message_en)
        super().__init__(f'{message_ar} | {message_en}')


# ---------------------------------------------------------------------------
# Optional Wave-4A Module Loaders (graceful ImportError handling)
# ---------------------------------------------------------------------------

def _load_optional_module(module_name: str) -> Any | None:
    """Import an optional sibling module dynamically, returning None on ImportError."""
    try:
        return importlib.import_module(module_name)
    except ImportError:
        return None
    except Exception:
        return None


def _emit_progress(
    progress_cb: Callable[..., Any] | None,
    stage: str,
    pct: float,
    message: str,
) -> None:
    if progress_cb is None:
        return
    payload = {'stage': stage, 'pct': round(float(pct), 1), 'message': message}
    try:
        sig = inspect.signature(progress_cb)
        params = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
        if has_varargs or len(params) >= 3:
            progress_cb(stage, pct, message)
        elif len(params) == 2:
            progress_cb(stage, message)
        else:
            progress_cb(payload)
    except Exception:
        try:
            progress_cb(payload)
        except Exception:
            pass


def _now_iso() -> str:
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace('+00:00', 'Z')
    )


def _atomic_write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w',
            encoding='utf-8',
            dir=str(path.parent),
            prefix=f'.{path.name}.',
            suffix='.tmp',
            delete=False,
        ) as fh:
            tmp_path = fh.name
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    return path


def _atomic_save_png(image: Image.Image, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=str(path.parent),
            prefix=f'.{path.stem}.',
            suffix='.png',
            delete=False,
        ) as fh:
            tmp_path = fh.name
        image.save(tmp_path, format='PNG', optimize=True)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    return path


def _sanitize_slug(raw: str | None, fallback_seed: str = 'reference') -> str:
    seed = str(raw or '').strip()
    if seed:
        lowered = seed.lower()
        if lowered.startswith('custom-'):
            lowered = lowered[len('custom-'):]
        slug = re.sub(r'[^a-z0-9]+', '-', lowered).strip('-')
    else:
        slug = ''
    digest = hashlib.sha256(f'{seed}|{fallback_seed}'.encode('utf-8')).hexdigest()[:8]
    if not slug:
        return f'ref-{digest}'
    slug = slug[:44].strip('-') or 'ref'
    return f'{slug}-{digest}'


def gateway_cache_dir(data_dir: str | Path) -> Path:
    """Return `<data_dir>/.render-cache/reference-gateway` directory."""
    if not data_dir:
        raise ValueError('data_dir is required')
    return Path(data_dir).expanduser() / '.render-cache' / 'reference-gateway'


def _is_http_url(value: str) -> bool:
    low = value.strip().lower()
    return low.startswith('http://') or low.startswith('https://')


def _validate_public_http_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ReferenceSourceError(
            'invalid_url',
            'الرابط فارغ أو غير صالح.',
            'Reference URL must be a non-empty http(s) URL.',
        )
    cleaned = url.strip()
    if any(ch.isspace() for ch in cleaned) or cleaned.startswith('-'):
        raise ReferenceSourceError(
            'invalid_url',
            'صيغة الرابط غير صالحة.',
            'Invalid reference URL format.',
        )
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ReferenceSourceError(
            'unsupported_scheme',
            'ندعم فقط الروابط العامة بصيغة http أو https.',
            f'Only public http:// or https:// URLs are supported (got {parsed.scheme!r}).',
        )
    if parsed.username or parsed.password:
        raise ReferenceSourceError(
            'auth_refused',
            'الروابط التي تحتوي بيانات دخول غير مدعومة؛ نستخدم الروابط العامة فقط.',
            'Authenticated URLs with embedded credentials are not supported.',
        )
    return cleaned


def _is_pinterest_host(hostname: str) -> bool:
    host = (hostname or '').lower().strip('.')
    if host == 'pin.it' or host.endswith('.pin.it'):
        return True
    parts = host.split('.')
    return 'pinterest' in parts


def _detect_platform(url: str) -> str:
    host = (urllib.parse.urlparse(url).hostname or '').lower()
    if _is_pinterest_host(host):
        return 'pinterest'
    if 'youtube.com' in host or host == 'youtu.be' or host.endswith('.youtu.be'):
        return 'youtube_shorts' if '/shorts/' in url.lower() else 'youtube'
    if 'vimeo.com' in host:
        return 'vimeo'
    if 'instagram.com' in host:
        return 'instagram'
    if 'tiktok.com' in host:
        return 'tiktok'
    path_low = urllib.parse.urlparse(url).path.lower()
    if any(path_low.endswith(ext) for ext in _DIRECT_VIDEO_EXTS):
        return 'direct_video'
    return 'public_web'


def _looks_gated_text(text: str) -> bool:
    low = (text or '').casefold()
    return any(tok in low for tok in _GATED_ERROR_TOKENS)


def _open_public_url(
    url: str,
    *,
    timeout: int = 25,
    accept: str = '*/*',
    method: str = 'GET',
) -> Any:
    """Open a public HTTP(S) URL strictly WITHOUT cookies or auth bypass."""
    req = urllib.request.Request(
        url,
        headers={
            'User-Agent': DEFAULT_USER_AGENT,
            'Accept': accept,
            'Accept-Language': 'en-US,en;q=0.9,ar;q=0.8',
        },
        method=method,
    )
    return urllib.request.urlopen(req, timeout=timeout)


def _download_direct_video(
    url: str,
    dest_path: Path,
    *,
    timeout_sec: int = 120,
    max_bytes: int = MAX_DIRECT_DOWNLOAD_BYTES,
) -> dict[str, Any]:
    """Stream-download a public direct video URL safely with size cap and timeout."""
    clean_url = _validate_public_http_url(url)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with _open_public_url(clean_url, timeout=timeout_sec) as resp:
            status = getattr(resp, 'status', 200) or 200
            if status in (401, 403):
                raise ReferenceSourceError(
                    'gated_url',
                    'الرابط محمي أو يتطلب تسجيل دخول؛ ندعم فقط الفيديوات العامة.',
                    f'Public video download rejected with HTTP {status}; login/paywall bypass is not supported.',
                )
            content_type = str(resp.headers.get('Content-Type') or '').lower()
            if 'text/html' in content_type or 'application/xhtml' in content_type:
                preview = resp.read(2048).decode('utf-8', errors='ignore')
                if _looks_gated_text(preview):
                    raise ReferenceSourceError(
                        'gated_url',
                        'الرابط أعاد صفحة تسجيل دخول أو تحقق أمان (CAPTCHA)؛ ندعم فقط الروابط العامة المباشرة.',
                        'URL returned a login/CAPTCHA/gated HTML page instead of a public video file.',
                    )
                raise ReferenceSourceError(
                    'not_a_video',
                    'الرابط المباشر أعاد صفحة ويب وليس ملف فيديو قابل للتشغيل.',
                    f'Direct URL returned HTML ({content_type}) rather than a playable video stream.',
                )

            cl_header = resp.headers.get('Content-Length')
            if cl_header:
                try:
                    expected_size = int(cl_header)
                    if expected_size > max_bytes:
                        raise ReferenceSourceError(
                            'file_too_large',
                            f'حجم الفيديو أكبر من الحد المسموح ({max_bytes // (1024 * 1024)} MB).',
                            f'Reference video exceeds {max_bytes // (1024 * 1024)} MB safety limit ({expected_size} bytes).',
                        )
                except ValueError:
                    pass

            with tempfile.NamedTemporaryFile(
                dir=str(dest_path.parent),
                prefix='.ref_dl_',
                suffix=dest_path.suffix or '.mp4',
                delete=False,
            ) as fh:
                tmp_path = fh.name
                total = 0
                first_chunk = True
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    if first_chunk:
                        first_chunk = False
                        head_low = chunk[:512].lstrip().lower()
                        if head_low.startswith(b'<!doctype html') or head_low.startswith(b'<html'):
                            raise ReferenceSourceError(
                                'not_a_video',
                                'الرابط أعاد صفحة HTML وليس ملف فيديو صالح.',
                                'Direct URL payload is HTML rather than video data.',
                            )
                    total += len(chunk)
                    if total > max_bytes:
                        raise ReferenceSourceError(
                            'file_too_large',
                            f'تجاوز حجم التحميل الحد الأقصى المسموح ({max_bytes // (1024 * 1024)} MB).',
                            f'Reference video download exceeded {max_bytes // (1024 * 1024)} MB limit.',
                        )
                    fh.write(chunk)
                fh.flush()

            if total <= 0:
                raise ReferenceSourceError(
                    'empty_download',
                    'تم تحميل ملف فارغ من الرابط.',
                    'Downloaded reference video file was empty.',
                )
            os.replace(tmp_path, dest_path)
            tmp_path = None
            return {
                'path': str(dest_path),
                'size_bytes': total,
                'content_type': content_type,
                'final_url': getattr(resp, 'geturl', lambda: clean_url)(),
            }
    except ReferenceSourceError:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 429):
            raise ReferenceSourceError(
                'gated_url',
                f'الرابط محمي أو مرفوض من المصدر (HTTP {exc.code})؛ لا نتجاوز جدران الدخول أو التحقق.',
                f'Reference URL returned HTTP {exc.code} (gated, private, or rate-limited).',
            ) from exc
        raise ReferenceSourceError(
            'download_failed',
            f'فشل تحميل الفيديو من الرابط (HTTP {exc.code}).',
            f'Failed to download reference video (HTTP {exc.code}).',
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ReferenceSourceError(
            'network_error',
            f'تعذّر الاتصال بالرابط أو انتهت المهلة: {exc}',
            f'Network error or timeout downloading reference video: {exc}',
        ) from exc
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _extract_pinterest_video_urls_from_blob(blob: str) -> tuple[str | None, str | None]:
    """Extract best public MP4 (preferred) and HLS m3u8 URLs from a Pinterest HTML/JSON blob."""
    unescaped = (
        blob.replace('\\/', '/')
        .replace('\\u0026', '&')
        .replace('\\u002F', '/')
        .replace('\\u002f', '/')
    )
    unescaped = html_lib.unescape(unescaped)

    # 1. Inspect structured video_list entries in preferred quality order (legacy + modern Relay camelCase)
    mp4_candidates: list[tuple[int, str]] = []
    priority_keys = (
        'V_720P', 'v720P',
        'V_EXP7', 'vExp7',
        'V_EXP6', 'vExp6',
        'V_EXP5', 'vExp5',
        'V_480P', 'v480P',
        'V_EXP4', 'vExp4',
        'V_360P', 'v360P',
    )
    for rank, key in enumerate(priority_keys):
        pattern = re.compile(
            rf'"{key}"\s*:\s*\{{[^{{}}]{{0,800}}?"url"\s*:\s*"(https?://[^"]+?\.mp4(?:\?[^"]*)?)"',
            re.IGNORECASE,
        )
        m = pattern.search(unescaped)
        if m:
            mp4_candidates.append((rank, m.group(1)))

    # 2. General pinimg.com MP4 URLs
    for m in re.finditer(
        r'https?://v\d*\.pinimg\.com/videos/[^\s"\'<>\\]+\.mp4(?:\?[^\s"\'<>\\]*)?',
        unescaped,
        re.IGNORECASE,
    ):
        u = m.group(0)
        score = 20
        ul = u.lower()
        if '720p' in ul or '720w' in ul:
            score = 12
        elif 'exp' in ul:
            score = 14
        elif '480p' in ul or '480w' in ul:
            score = 16
        mp4_candidates.append((score, u))

    if not mp4_candidates:
        for m in re.finditer(
            r'https?://[^\s"\'<>\\]*pinimg\.com/[^\s"\'<>\\]+\.mp4(?:\?[^\s"\'<>\\]*)?',
            unescaped,
            re.IGNORECASE,
        ):
            mp4_candidates.append((30, m.group(0)))

    best_mp4 = min(mp4_candidates, key=lambda item: item[0])[1] if mp4_candidates else None

    # 3. Optional public pinimg HLS fallback (prefer master playlist over sub-variant/audio-only)
    hls_candidates: list[tuple[int, str]] = []
    for m in re.finditer(
        r'https?://v\d*\.pinimg\.com/videos/[^\s"\'<>\\]+\.m3u8(?:\?[^\s"\'<>\\]*)?',
        unescaped,
        re.IGNORECASE,
    ):
        u = m.group(0)
        ul = u.lower()
        if '_audio.m3u8' in ul:
            continue
        score = 1 if not re.search(r'_\d+w\.m3u8', ul) else 5
        hls_candidates.append((score, u))

    best_hls = min(hls_candidates, key=lambda item: item[0])[1] if hls_candidates else None
    return best_mp4, best_hls


def _extract_pinterest_video_urls(
    embed_html: str,
    *,
    pin_id: str | None = None,
) -> tuple[str | None, str | None]:
    """Parse public MP4 (preferred) or HLS m3u8 URL from Pinterest embed or public Pin HTML.

    When `pin_id` is provided, inspects script blocks referencing that exact Pin ID first
    (e.g. Pinterest's public `data-relay-completed-request` payloads) so related pins on
    the same page can never hijack the target pin's video.
    """
    if pin_id:
        scoped_chunks: list[str] = []
        for m in re.finditer(r'<script[^>]*>(.*?)</script>', embed_html, re.IGNORECASE | re.DOTALL):
            body = m.group(1)
            if pin_id in body and 'pinimg.com/videos' in body:
                scoped_chunks.append(body)
        if scoped_chunks:
            mp4_url, hls_url = _extract_pinterest_video_urls_from_blob('\n'.join(scoped_chunks))
            if mp4_url or hls_url:
                return mp4_url, hls_url

    return _extract_pinterest_video_urls_from_blob(embed_html)


def _remux_pinterest_hls(
    hls_url: str,
    out_mp4: Path,
    work_dir: Path,
    *,
    timeout_sec: int,
    max_bytes: int,
) -> int:
    """Remux a public Pinterest HLS stream to MP4 with ffmpeg, enforcing max_bytes."""
    ffmpeg = style_extractor._find_binary('ffmpeg', 'SADEQ_FFMPEG')
    work_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        '-hide_banner',
        '-loglevel', 'error',
        '-y',
        '-i', hls_url,
        '-c', 'copy',
        '-movflags', '+faststart',
        str(out_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    if proc.returncode != 0 or not out_mp4.is_file() or out_mp4.stat().st_size == 0:
        raise ReferenceSourceError(
            'pinterest_hls_failed',
            'فيديو بنترست متاح بصيغة بث لم نتمكن من حفظه محلياً بأمان.',
            f'Pinterest public HLS stream could not be remuxed cleanly: {proc.stderr.strip()[:240]}',
        )
    size_bytes = out_mp4.stat().st_size
    if size_bytes > max_bytes:
        out_mp4.unlink(missing_ok=True)
        raise ReferenceSourceError(
            'file_too_large',
            f'حجم فيديو بنترست أكبر من الحد الأقصى ({max_bytes // (1024 * 1024)} MB).',
            f'Pinterest video exceeded {max_bytes // (1024 * 1024)} MB safety limit.',
        )
    return size_bytes


def _resolve_pinterest_reference(
    clean_url: str,
    work_dir: Path,
    *,
    timeout_sec: int = 120,
    max_bytes: int = MAX_DIRECT_DOWNLOAD_BYTES,
) -> dict[str, Any]:
    """Resolve a public Pinterest Pin via official oEmbed + embed.html + public Pin page."""
    canonical_url = clean_url
    parsed = urllib.parse.urlparse(clean_url)
    host = (parsed.hostname or '').lower()

    # Expand public pin.it shortlinks without cookies
    if host == 'pin.it' or host.endswith('.pin.it'):
        try:
            with _open_public_url(clean_url, timeout=min(25, timeout_sec)) as resp:
                canonical_url = resp.geturl() or clean_url
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 429):
                raise ReferenceSourceError(
                    'pinterest_gated',
                    f'بنترست رفض الوصول لهذا الرابط المختصر (HTTP {exc.code}).',
                    f'Pinterest rejected short link resolution (HTTP {exc.code}).',
                ) from exc
        except Exception:
            canonical_url = clean_url

    oembed_url = (
        'https://www.pinterest.com/oembed.json?url='
        + urllib.parse.quote(canonical_url, safe='')
    )
    oembed_data: dict[str, Any] = {}
    try:
        with _open_public_url(
            oembed_url,
            timeout=min(25, timeout_sec),
            accept='application/json',
        ) as resp:
            raw_json = resp.read(256 * 1024).decode('utf-8', errors='replace')
            parsed_obj = json.loads(raw_json)
            if isinstance(parsed_obj, dict):
                oembed_data = parsed_obj
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 404, 429):
            raise ReferenceSourceError(
                'pinterest_oembed_rejected',
                f'بنترست لم يُتح هذا الرابط بشكل عام عبر oEmbed (HTTP {exc.code})؛ قد يكون الرابط خاصاً أو محذوفاً أو غير عام.',
                f'Pinterest public oEmbed rejected this pin (HTTP {exc.code}); it may be private, removed, or unavailable.',
            ) from exc
        raise ReferenceSourceError(
            'pinterest_oembed_error',
            f'تعذّر قراءة بيانات رابط بنترست عبر oEmbed (HTTP {exc.code}).',
            f'Failed to query Pinterest oEmbed endpoint (HTTP {exc.code}).',
        ) from exc
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError) as exc:
        raise ReferenceSourceError(
            'pinterest_oembed_error',
            f'تعذّر جلب بيانات رابط بنترست العام: {exc}',
            f'Failed to fetch Pinterest public oEmbed metadata: {exc}',
        ) from exc

    pin_id: str | None = None
    for candidate in (
        str(oembed_data.get('url') or ''),
        str(oembed_data.get('html') or ''),
        canonical_url,
        clean_url,
    ):
        m = _PIN_ID_RE.search(candidate)
        if m:
            pin_id = m.group(1)
            break

    if not pin_id:
        raise ReferenceSourceError(
            'pinterest_no_pin_id',
            'لم نتمكن من استخراج معرّف الـ Pin من رابط بنترست؛ تأكد أنه رابط Pin عام صحيح.',
            'Could not determine a valid public Pinterest Pin ID from the provided URL.',
        )

    embed_url = f'https://assets.pinterest.com/ext/embed.html?id={pin_id}&src=oembed'
    try:
        with _open_public_url(
            embed_url,
            timeout=min(30, timeout_sec),
            accept='text/html,application/xhtml+xml',
        ) as resp:
            embed_html = resp.read(2 * 1024 * 1024).decode('utf-8', errors='replace')
    except urllib.error.HTTPError as exc:
        raise ReferenceSourceError(
            'pinterest_embed_rejected',
            f'صفحة التضمين الرسمية في بنترست رفضت الطلب (HTTP {exc.code}).',
            f'Pinterest official embed endpoint rejected Pin {pin_id} (HTTP {exc.code}).',
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ReferenceSourceError(
            'pinterest_embed_error',
            f'تعذّر فتح تضمين بنترست الرسمي لهذا الفيديو: {exc}',
            f'Failed to fetch Pinterest official embed page for Pin {pin_id}: {exc}',
        ) from exc

    mp4_url, hls_url = _extract_pinterest_video_urls(embed_html, pin_id=pin_id)
    resolved_via = 'embed_html'
    public_pin_url = f'https://www.pinterest.com/pin/{pin_id}/'
    pin_html = ''

    # Modern Pinterest embed.html is a lightweight JS loader shell (`assets.pinterest.com/js/embed.js`)
    # that does not inline video_list. When embed.html yields no video URLs, read the public
    # unauthenticated canonical Pin page (`isAuth: false` Relay data) without cookies.
    if not mp4_url and not hls_url:
        try:
            with _open_public_url(
                public_pin_url,
                timeout=min(30, timeout_sec),
                accept='text/html,application/xhtml+xml',
            ) as resp:
                pin_html = resp.read(4 * 1024 * 1024).decode('utf-8', errors='replace')
            mp4_url, hls_url = _extract_pinterest_video_urls(pin_html, pin_id=pin_id)
            if mp4_url or hls_url:
                resolved_via = 'public_pin_page'
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 429):
                raise ReferenceSourceError(
                    'pinterest_gated',
                    f'بنترست رفض الوصول العام لصفحة هذا الـ Pin (HTTP {exc.code}).',
                    f'Pinterest rejected unauthenticated access to public Pin {pin_id} (HTTP {exc.code}).',
                ) from exc
        except (urllib.error.URLError, TimeoutError, OSError):
            pin_html = ''

    out_mp4 = work_dir / 'source_ref.mp4'
    size_bytes: int = 0

    if mp4_url:
        try:
            dl = _download_direct_video(
                mp4_url,
                out_mp4,
                timeout_sec=timeout_sec,
                max_bytes=max_bytes,
            )
            size_bytes = dl['size_bytes']
        except ReferenceSourceError:
            if hls_url:
                size_bytes = _remux_pinterest_hls(
                    hls_url,
                    out_mp4,
                    work_dir,
                    timeout_sec=timeout_sec,
                    max_bytes=max_bytes,
                )
            else:
                raise
    elif hls_url:
        size_bytes = _remux_pinterest_hls(
            hls_url,
            out_mp4,
            work_dir,
            timeout_sec=timeout_sec,
            max_bytes=max_bytes,
        )
    else:
        # Final safe fallback: if real Pinterest embed.html was the JS shell AND the public
        # pin page indicates video metadata (not a static image pin), try strict no-cookie yt-dlp.
        is_live_embed_shell = 'assets.pinterest.com/js/embed.js' in embed_html
        pin_hints_video = any(
            marker in pin_html
            for marker in ('"video_list"', '"v_hlsv4_video_list"', '"story_pin_data"', '"isVideo":true')
        )
        if is_live_embed_shell and pin_hints_video and shutil.which('yt-dlp'):
            yt_res = _resolve_ytdlp_reference(
                public_pin_url,
                work_dir,
                timeout_sec=timeout_sec,
                max_bytes=max_bytes,
            )
            yt_res['original_source'] = clean_url
            yt_res['canonical_url'] = public_pin_url
            yt_res['platform'] = 'pinterest'
            yt_res['metadata']['pin_id'] = pin_id
            yt_res['metadata']['resolved_via'] = 'ytdlp_public_fallback'
            return yt_res

        raise ReferenceSourceError(
            'pinterest_no_video',
            'هذا الرابط على بنترست لا يحتوي على فيديو عام قابل للتشغيل (قد يكون صورة ثابتة أو محتوى غير عام).',
            f'Pinterest Pin {pin_id} does not expose a playable public video stream (it may be a static image pin or restricted).',
        )

    title = str(oembed_data.get('title') or '').strip() or f'Pinterest Pin {pin_id}'
    author = str(oembed_data.get('author_name') or '').strip() or None
    return {
        'source_kind': 'pinterest_oembed',
        'original_source': clean_url,
        'canonical_url': public_pin_url,
        'video_path': str(out_mp4),
        'title': title,
        'author': author,
        'platform': 'pinterest',
        'downloaded': True,
        'cleanup_video': True,
        'metadata': {
            'pin_id': pin_id,
            'oembed_url': oembed_url,
            'embed_url': embed_url,
            'resolved_via': resolved_via,
            'thumbnail_url': oembed_data.get('thumbnail_url'),
            'author_url': oembed_data.get('author_url'),
            'size_bytes': size_bytes,
        },
    }


def _resolve_ytdlp_reference(
    clean_url: str,
    work_dir: Path,
    *,
    timeout_sec: int = 180,
    max_bytes: int = MAX_DIRECT_DOWNLOAD_BYTES,
) -> dict[str, Any]:
    """Download a public YouTube/Shorts/Vimeo/Reel URL strictly via no-cookie yt-dlp."""
    yt_dlp = shutil.which('yt-dlp')
    if not yt_dlp:
        raise ReferenceSourceError(
            'ytdlp_missing',
            'أداة yt-dlp غير مثبتة محلياً لتحميل هذا الرابط؛ يمكنك تمرير ملف فيديو محلي مباشرة.',
            'yt-dlp is not installed on PATH. Install yt-dlp locally or pass a local video path.',
        )

    work_dir.mkdir(parents=True, exist_ok=True)
    max_mb = max(1, int(max_bytes // (1024 * 1024)))
    out_template = str(work_dir / 'source_ref.%(ext)s')
    primary_fmt_selector = 'bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b'
    fallback_fmt_selector = 'bv*[height<=1080]+ba/bv*+ba/b'

    def _build_cmd(fmt_selector: str) -> list[str]:
        built = [
            yt_dlp,
            '--no-cookies',
            '--no-cookies-from-browser',
            '--no-playlist',
            '--no-warnings',
            '--max-filesize', f'{max_mb}M',
            '-f', fmt_selector,
            '--merge-output-format', 'mp4',
            '--write-info-json',
            '--no-simulate',
            '-o', out_template,
            '--',
            clean_url,
        ]
        # Defensive invariant check: never allow auth/cookie flags
        for arg in built:
            low = str(arg).strip().lower()
            for forbidden in _FORBIDDEN_DOWNLOAD_FLAGS:
                if low == forbidden or low.startswith(forbidden + '='):
                    raise ReferenceSourceError(
                        'forbidden_flag',
                        'تم رفض خيارات المصادقة أو ملفات الكوكيز حفاظاً على القواعد.',
                        f'Refused disallowed authentication/cookie flag {arg!r}.',
                    )
        return built

    cmd = _build_cmd(primary_fmt_selector)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    except subprocess.TimeoutExpired as exc:
        raise ReferenceSourceError(
            'download_timeout',
            'انتهت مهلة تحميل الرابط المرجعي.',
            f'Timed out downloading public reference link after {timeout_sec}s.',
        ) from exc

    if proc.returncode != 0:
        err_text = (proc.stderr or proc.stdout or '').strip()
        if 'requested format is not available' in err_text.lower():
            retry_cmd = _build_cmd(fallback_fmt_selector)
            try:
                proc = subprocess.run(retry_cmd, capture_output=True, text=True, timeout=timeout_sec)
            except subprocess.TimeoutExpired as exc:
                raise ReferenceSourceError(
                    'download_timeout',
                    'انتهت مهلة تحميل الرابط المرجعي.',
                    f'Timed out downloading public reference link after {timeout_sec}s.',
                ) from exc

    if proc.returncode != 0:
        err_text = (proc.stderr or proc.stdout or '').strip()
        if _looks_gated_text(err_text):
            raise ReferenceSourceError(
                'gated_url',
                'هذا الرابط خاص أو مدفوع أو يتطلب تسجيل دخول/تحقق CAPTCHA؛ ندعم فقط الروابط العامة المفتوحة.',
                'Reference URL is private, paywalled, or requires login/CAPTCHA; only public unauthenticated videos are supported.',
            )
        raise ReferenceSourceError(
            'ytdlp_failed',
            f'تعذّر تحميل الفيديو العام من الرابط: {err_text[:240]}',
            f'Failed to download public reference video via yt-dlp: {err_text[:240]}',
        )

    # Locate downloaded video file
    video_path: Path | None = None
    preferred = work_dir / 'source_ref.mp4'
    if preferred.is_file() and preferred.stat().st_size > 0:
        video_path = preferred
    else:
        for cand in sorted(work_dir.glob('source_ref.*')):
            if cand.suffix.lower() in ('.json', '.part', '.ytdl', '.txt'):
                continue
            if cand.is_file() and cand.stat().st_size > 0:
                video_path = cand
                break

    info_meta: dict[str, Any] = {}
    info_json_path = work_dir / 'source_ref.info.json'
    if info_json_path.is_file():
        try:
            loaded = json.loads(info_json_path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                info_meta = loaded
        except Exception:
            pass
        try:
            info_json_path.unlink()
        except OSError:
            pass

    if video_path is None:
        raise ReferenceSourceError(
            'empty_download',
            'اكتمل التحميل بدون إنتاج ملف فيديو صالح (قد يكون حجم الملف تجاوز الحد المسموح 250MB).',
            'yt-dlp finished without producing a readable local video file (it may have exceeded the 250 MB cap).',
        )

    if video_path.stat().st_size > max_bytes:
        video_path.unlink(missing_ok=True)
        raise ReferenceSourceError(
            'file_too_large',
            f'حجم الفيديو أكبر من الحد المسموح ({max_mb} MB).',
            f'Downloaded reference video exceeded {max_mb} MB limit.',
        )

    title = str(info_meta.get('title') or '').strip() or video_path.stem
    author = (
        str(info_meta.get('uploader') or info_meta.get('channel') or info_meta.get('creator') or '').strip()
        or None
    )
    platform = _detect_platform(clean_url)
    return {
        'source_kind': 'ytdlp_public',
        'original_source': clean_url,
        'canonical_url': str(info_meta.get('webpage_url') or clean_url),
        'video_path': str(video_path),
        'title': title,
        'author': author,
        'platform': platform,
        'downloaded': True,
        'cleanup_video': True,
        'metadata': {
            'extractor': info_meta.get('extractor_key') or info_meta.get('extractor'),
            'video_id': info_meta.get('id'),
            'size_bytes': video_path.stat().st_size,
        },
    }


def resolve_reference_source(
    source: str | Path | dict[str, Any],
    data_dir: str | Path,
    slug: str | None = None,
    *,
    timeout_sec: int = 120,
    max_bytes: int = MAX_DIRECT_DOWNLOAD_BYTES,
) -> dict[str, Any]:
    """Resolve a local file, project asset, Pinterest link, direct MP4 URL, or public video URL.

    Local files are strictly read-only and never modified or deleted.
    Remote public videos are cached ONLY under `<data_dir>/.render-cache/reference-gateway/<slug>/`.
    """
    if not data_dir:
        raise ValueError('data_dir is required')

    # Accept project asset dict convenience: {'id': ..., 'path': ..., 'name': ...}
    asset_name: str | None = None
    if isinstance(source, dict) and source.get('path'):
        asset_name = str(source.get('name') or '').strip() or None
        source = str(source['path'])

    if isinstance(source, Path):
        raw_source = str(source)
    elif isinstance(source, str):
        raw_source = source.strip()
    else:
        raise ReferenceSourceError(
            'invalid_source',
            'المصدر المرجعي يجب أن يكون مسار ملف محلي أو رابط فيديو عام.',
            'Reference source must be a local file path or a public http(s) URL.',
        )

    if not raw_source:
        raise ReferenceSourceError(
            'empty_source',
            'المصدر المرجعي فارغ.',
            'Reference source cannot be empty.',
        )

    resolved_slug = slug if (isinstance(slug, str) and _SAFE_REF_ID_RE.fullmatch(slug)) else _sanitize_slug(slug, fallback_seed=raw_source)
    work_dir = gateway_cache_dir(data_dir) / resolved_slug

    # 1. Remote public URLs
    if _is_http_url(raw_source):
        clean_url = _validate_public_http_url(raw_source)
        parsed = urllib.parse.urlparse(clean_url)
        host = (parsed.hostname or '').lower()
        path_low = (parsed.path or '').lower()

        if _is_pinterest_host(host):
            res = _resolve_pinterest_reference(
                clean_url,
                work_dir,
                timeout_sec=timeout_sec,
                max_bytes=max_bytes,
            )
            res['slug'] = resolved_slug
            res['work_dir'] = str(work_dir)
            return res

        if any(path_low.endswith(ext) for ext in _DIRECT_VIDEO_EXTS):
            ext = Path(path_low).suffix or '.mp4'
            out_file = work_dir / f'source_ref{ext}'
            dl = _download_direct_video(
                clean_url,
                out_file,
                timeout_sec=timeout_sec,
                max_bytes=max_bytes,
            )
            url_stem = Path(urllib.parse.unquote(parsed.path)).stem or 'direct_video'
            return {
                'source_kind': 'direct_url',
                'original_source': clean_url,
                'canonical_url': dl.get('final_url') or clean_url,
                'video_path': str(out_file),
                'title': url_stem,
                'author': None,
                'platform': 'direct_video',
                'downloaded': True,
                'cleanup_video': True,
                'slug': resolved_slug,
                'work_dir': str(work_dir),
                'metadata': {
                    'size_bytes': dl['size_bytes'],
                    'content_type': dl.get('content_type'),
                },
            }

        res = _resolve_ytdlp_reference(
            clean_url,
            work_dir,
            timeout_sec=max(timeout_sec, 120),
            max_bytes=max_bytes,
        )
        res['slug'] = resolved_slug
        res['work_dir'] = str(work_dir)
        return res

    # Reject non-http URL schemes like ftp://, file:// with credentials, javascript:, etc.
    if '://' in raw_source and not raw_source.startswith('/'):
        raise ReferenceSourceError(
            'unsupported_scheme',
            'بروتوكول الرابط غير مدعوم؛ استخدم رابط http/https عام أو مسار ملف محلي.',
            f'Unsupported URL scheme in reference source: {raw_source[:80]}',
        )

    # 2. Local file path (strictly read-only!)
    local_path = Path(raw_source).expanduser()
    if not local_path.is_file():
        raise ReferenceSourceError(
            'file_not_found',
            f'ملف الفيديو المرجعي غير موجود: {local_path}',
            f'Local reference video file not found: {local_path}',
        )
    if not os.access(local_path, os.R_OK):
        raise ReferenceSourceError(
            'file_unreadable',
            f'لا يمكن قراءة ملف الفيديو المرجعي: {local_path}',
            f'Local reference video file is not readable: {local_path}',
        )
    stat = local_path.stat()
    if stat.st_size <= 0:
        raise ReferenceSourceError(
            'empty_file',
            f'ملف الفيديو المرجعي فارغ: {local_path.name}',
            f'Local reference video file is empty: {local_path.name}',
        )

    work_dir.mkdir(parents=True, exist_ok=True)
    return {
        'source_kind': 'local_file',
        'original_source': str(local_path.resolve()),
        'canonical_url': None,
        'video_path': str(local_path.resolve()),
        'title': asset_name or local_path.stem,
        'author': None,
        'platform': 'local',
        'downloaded': False,
        'cleanup_video': False,
        'slug': resolved_slug,
        'work_dir': str(work_dir),
        'metadata': {
            'filename': local_path.name,
            'size_bytes': stat.st_size,
        },
    }


# ---------------------------------------------------------------------------
# Layer 1 & 2: Probe, Cuts, Hook Strip, Contact Sheet, Color & Headroom
# ---------------------------------------------------------------------------

def _classify_aspect(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return '9:16'
    ratio = width / float(height)
    if abs(ratio - 9.0 / 16.0) <= 0.08:
        return '9:16'
    if abs(ratio - 16.0 / 9.0) <= 0.12:
        return '16:9'
    if abs(ratio - 1.0) <= 0.08:
        return '1:1'
    if abs(ratio - 4.0 / 5.0) <= 0.08:
        return '4:5'
    return '9:16' if height > width else '16:9'


def _fps_feel_label(fps: float) -> str:
    if fps <= 25.5:
        return '24fps'
    if fps <= 45.0:
        return '30fps'
    return '60fps'


def _compute_pacing_summary(
    cut_metrics: dict[str, Any],
    duration: float,
    motion_metrics: dict[str, Any],
) -> dict[str, Any]:
    cuts = list(cut_metrics.get('cuts_timestamps') or [])
    shot_durations = list(cut_metrics.get('shot_durations_sec') or [round(duration, 3)])
    asl_sec = round(float(cut_metrics.get('mean_shot_sec') or duration), 3)
    median_shot = round(float(cut_metrics.get('median_shot_sec') or duration), 3)

    # Hook ASL (0..6s window)
    hook_end = min(6.0, max(0.1, duration))
    hook_cuts = [c for c in cuts if 0.08 < c < hook_end - 0.08]
    hook_edges = [0.0] + hook_cuts + [hook_end]
    hook_shots = [round(b - a, 3) for a, b in zip(hook_edges, hook_edges[1:]) if (b - a) > 0.05]
    if not hook_shots:
        hook_shots = [round(hook_end, 3)]
    hook_asl_sec = round(float(statistics.mean(hook_shots)), 3)

    # Climax shortest shot (minimum sustained shot >= 0.12s if available)
    sustained = [s for s in shot_durations if s >= 0.12]
    climax_min_shot_sec = round(float(min(sustained or shot_durations)), 3)

    # Check if edit accelerates toward climax (speed-ramp pattern)
    accelerating = False
    if len(shot_durations) >= 4:
        mid = len(shot_durations) // 2
        first_half = statistics.mean(shot_durations[:mid])
        second_half = statistics.mean(shot_durations[mid:])
        if second_half < first_half * 0.78 or climax_min_shot_sec <= 0.65:
            accelerating = True
    elif climax_min_shot_sec <= 0.65 and len(cuts) >= 2:
        accelerating = True

    return {
        'cut_timestamps': cuts,
        'cuts_count': int(cut_metrics['cuts_count']),
        'cuts_per_10s': float(cut_metrics['cuts_per_10s']),
        'shot_durations_sec': shot_durations,
        'asl_sec': asl_sec,
        'mean_shot_sec': asl_sec,
        'median_shot_sec': median_shot,
        'hook_asl_sec': hook_asl_sec,
        'hook_cuts_count': len(hook_cuts),
        'climax_min_shot_sec': climax_min_shot_sec,
        'accelerating_climax': accelerating,
        'pacing_profile': str(cut_metrics['pacing_profile']),
        'in_shot_motion_energy': float(motion_metrics['motion_energy']),
        'peak_motion_energy': float(motion_metrics['peak_motion_energy']),
        'motion_profile': str(motion_metrics['motion_profile']),
        'spring_preset': str(motion_metrics['spring_preset']),
    }


def _extract_hook_strip_frames(
    video_path: Path,
    duration: float,
    width: int,
    height: int,
    *,
    fps: float = 2.0,
    max_frames: int = 12,
    max_side: int = 360,
) -> list[tuple[float, Image.Image]]:
    """Fast single-FFmpeg-pass extraction of 0-6s opening hook at 2 fps (up to 12 frames)."""
    ffmpeg = style_extractor._find_binary('ffmpeg', 'SADEQ_FFMPEG')
    out_w, out_h = style_extractor._compute_sample_dimensions(width, height, max_side=max_side)
    clip_len = min(6.0, max(0.25, duration))
    cmd = [
        ffmpeg,
        '-hide_banner',
        '-loglevel', 'error',
        '-i', str(video_path),
        '-t', f'{clip_len:.3f}',
        '-vf', f'fps={fps:g},scale={out_w}:{out_h}:flags=bicubic',
        '-frames:v', str(max_frames),
        '-f', 'rawvideo',
        '-pix_fmt', 'rgb24',
        'pipe:1',
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=45)
    frames: list[tuple[float, Image.Image]] = []
    frame_bytes = out_w * out_h * 3
    if proc.returncode == 0 and proc.stdout and frame_bytes > 0:
        n = min(max_frames, len(proc.stdout) // frame_bytes)
        for i in range(n):
            chunk = proc.stdout[i * frame_bytes:(i + 1) * frame_bytes]
            if len(chunk) == frame_bytes:
                ts = round(min(max(0.0, duration - 0.02), i / float(fps)), 3)
                frames.append((ts, Image.frombytes('RGB', (out_w, out_h), chunk)))
    if not frames:
        burst = style_extractor._extract_burst_rgb_frames(video_path, 0.0, out_w, out_h, frame_count=1)
        if burst:
            frames.append((0.0, burst[0]))
    return frames


def _choose_contact_timestamps(
    duration: float,
    cuts: list[float],
    target_count: int = 12,
) -> list[float]:
    """Select up to 12 timestamps combining post-cut anchors and evenly-spaced beats."""
    count = max(4, min(12, int(target_count)))
    if duration <= 0.5:
        return [round(duration * (i + 0.5) / count, 3) for i in range(count)]

    start_t = min(0.25, duration * 0.04)
    end_t = max(start_t + 0.05, duration - min(0.25, duration * 0.04))

    selected: list[float] = []
    # Prioritize up to 6 post-cut frames (+0.18s after each cut so new shot has settled)
    min_spacing = max(0.18, min(0.45, duration / float(count * 1.8)))
    for cut_t in cuts:
        cand = min(end_t, max(start_t, cut_t + 0.18))
        if all(abs(cand - prev) >= min_spacing for prev in selected):
            selected.append(round(cand, 3))
            if len(selected) >= min(6, count // 2):
                break

    # Fill remaining slots evenly across the video
    span = max(0.01, end_t - start_t)
    grid = [start_t + span * (i / max(1, count - 1)) for i in range(count)]
    for t in grid:
        if len(selected) >= count:
            break
        cand = t
        for cut_t in cuts:
            if abs(cand - cut_t) < 0.10:
                cand = min(end_t, cut_t + 0.16) if (cut_t + 0.16) < end_t else max(start_t, cut_t - 0.16)
                break
        cand = round(max(0.0, min(max(0.0, duration - 0.04), cand)), 3)
        if all(abs(cand - prev) >= min_spacing * 0.65 for prev in selected):
            selected.append(cand)

    # Top up if deduplication left fewer than count on very short clips
    if len(selected) < min(count, 8):
        for t in grid:
            cand = round(max(0.0, min(max(0.0, duration - 0.04), t)), 3)
            if cand not in selected:
                selected.append(cand)
            if len(selected) >= count:
                break

    selected.sort()
    return selected[:count]


def _extract_single_rgb_frame(
    video_path: Path,
    timestamp: float,
    width: int,
    height: int,
) -> tuple[float, Image.Image | None]:
    burst = style_extractor._extract_burst_rgb_frames(
        video_path,
        timestamp,
        width,
        height,
        frame_count=1,
    )
    return timestamp, (burst[0] if burst else None)


def _extract_contact_and_motion_frames(
    video_path: Path,
    video_meta: dict[str, Any],
    cuts: list[float],
) -> tuple[list[tuple[float, Image.Image]], list[tuple[Image.Image, Image.Image]]]:
    """Extract 12 crisp OCR-ready contact frames + interior motion-energy burst pairs in parallel."""
    duration = float(video_meta['duration'])
    width, height = int(video_meta['width']), int(video_meta['height'])
    fps = float(video_meta['fps'])

    ocr_w, ocr_h = style_extractor._compute_sample_dimensions(width, height, max_side=720)
    mot_w, mot_h = style_extractor._compute_sample_dimensions(width, height, max_side=360)

    timestamps = _choose_contact_timestamps(duration, cuts, target_count=12)

    # Pick up to 6 interior timestamps that don't cross a scene cut for motion energy bursts
    pair_span_sec = 4.0 / max(fps, 15.0)
    motion_ts: list[float] = []
    for ts in timestamps[::2]:
        crosses_cut = any((ts - 0.05) <= cut_t <= (ts + pair_span_sec + 0.08) for cut_t in cuts)
        if not crosses_cut:
            motion_ts.append(ts)
    if not motion_ts and timestamps:
        motion_ts = [timestamps[0]]

    contact_frames: list[tuple[float, Image.Image]] = []
    motion_pairs: list[tuple[Image.Image, Image.Image]] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        frame_futs = [
            pool.submit(_extract_single_rgb_frame, video_path, ts, ocr_w, ocr_h)
            for ts in timestamps
        ]
        burst_futs = [
            pool.submit(style_extractor._extract_burst_rgb_frames, video_path, ts, mot_w, mot_h, 4)
            for ts in motion_ts[:6]
        ]

        for fut in frame_futs:
            ts, img = fut.result()
            if img is not None:
                contact_frames.append((ts, img))

        for fut in burst_futs:
            burst = fut.result()
            if len(burst) >= 2:
                motion_pairs.append((burst[0], burst[-1]))

    if not contact_frames:
        burst0 = style_extractor._extract_burst_rgb_frames(video_path, 0.0, ocr_w, ocr_h, frame_count=2)
        if not burst0:
            raise RuntimeError(f'Could not decode video frames from {video_path.name}')
        contact_frames.append((0.0, burst0[0]))
        if len(burst0) >= 2 and not motion_pairs:
            motion_pairs.append((burst0[0], burst0[-1]))

    contact_frames.sort(key=lambda item: item[0])
    return contact_frames, motion_pairs


def _analyze_upper_headroom(frames: list[Image.Image]) -> dict[str, Any]:
    """Analyze upper-35% luminance & visual calmness for behind-subject depth title suitability."""
    if not frames:
        return {
            'upper_luma_mean': 0.5,
            'upper_luma_std': 0.25,
            'upper_edge_energy': 0.15,
            'headroom_calmness_score': 0.35,
            'depth_canvas_suitable': False,
            'headroom_brightness': 'mid',
        }

    means: list[float] = []
    stds: list[float] = []
    edges: list[float] = []

    for img in frames:
        w, h = img.size
        crop_h = max(8, int(round(h * 0.35)))
        top_band = img.crop((0, 0, w, crop_h)).resize((72, 40), Image.Resampling.BILINEAR).convert('L')
        pix = top_band.tobytes()
        n = len(pix)
        if n == 0:
            continue
        mu = sum(pix) / float(n)
        var = sum((p - mu) * (p - mu) for p in pix) / float(n)
        means.append(mu / 255.0)
        stds.append(math.sqrt(var) / 255.0)

        # Horizontal + vertical gradient magnitude in upper 35%
        tw, th = 72, 40
        grad_sum = 0
        grad_cnt = 0
        for y in range(th - 1):
            row_off = y * tw
            next_off = (y + 1) * tw
            for x in range(tw - 1):
                c = pix[row_off + x]
                grad_sum += abs(pix[row_off + x + 1] - c) + abs(pix[next_off + x] - c)
                grad_cnt += 2
        edges.append((grad_sum / float(max(1, grad_cnt))) / 255.0)

    luma_mean = round(float(statistics.mean(means)) if means else 0.5, 4)
    luma_std = round(float(statistics.mean(stds)) if stds else 0.25, 4)
    edge_energy = round(float(statistics.mean(edges)) if edges else 0.15, 4)
    calmness = round(max(0.0, min(1.0, 1.0 - (luma_std * 1.65 + edge_energy * 2.75))), 4)

    if luma_mean < 0.35:
        brightness = 'dark'
    elif luma_mean > 0.65:
        brightness = 'bright'
    else:
        brightness = 'mid'

    return {
        'upper_luma_mean': luma_mean,
        'upper_luma_std': luma_std,
        'upper_edge_energy': edge_energy,
        'headroom_calmness_score': calmness,
        'depth_canvas_suitable': bool(calmness >= 0.48),
        'headroom_brightness': brightness,
    }


def _analyze_color_and_headroom(frames: list[Image.Image]) -> dict[str, Any]:
    """Run style_extractor color/contrast metrics + gateway mood mapping + upper-35% headroom."""
    base = style_extractor._analyze_color_contrast_mood(frames)
    raw_mood = str(base['mood'])
    mean_luma = float(base['mean_luma'])
    temp_bias = float(base['color_temp_bias'])
    color_temp = str(base['color_temp'])

    # Map cleanly to the 3 gateway editorial moods: dark_luxury | warm_editorial | clean_commercial
    if mean_luma < 0.36:
        mood = 'dark_luxury'
    elif color_temp == 'warm' or temp_bias > 0.025:
        mood = 'warm_editorial'
    else:
        mood = 'clean_commercial'

    headroom = _analyze_upper_headroom(frames)
    return {
        **base,
        'raw_mood': raw_mood,
        'mood': mood,
        'headroom': headroom,
        'headroom_calmness_score': headroom['headroom_calmness_score'],
        'depth_canvas_suitable': headroom['depth_canvas_suitable'],
    }


def _render_hook_strip(
    frames: list[tuple[float, Image.Image]],
    out_path: Path,
    *,
    title: str,
    ref_id: str,
    video_meta: dict[str, Any],
    pacing: dict[str, Any],
) -> Path:
    """Render 0-6s @ 2fps labeled Hook Strip PNG atomically."""
    if not frames:
        raise ValueError('Cannot build hook strip with zero frames')

    n = len(frames)
    cols = min(6, n)
    rows = int(math.ceil(n / float(cols)))

    sample_w, sample_h = frames[0][1].size
    cell_w = 220 if sample_w >= sample_h else 168
    scale = cell_w / float(max(1, sample_w))
    cell_h = max(92, int(round(sample_h * scale)))
    label_h = 24
    pad = 12
    header_h = 72

    canvas_w = pad + cols * (cell_w + pad)
    canvas_h = header_h + pad + rows * (cell_h + label_h + pad)

    canvas = Image.new('RGB', (canvas_w, canvas_h), (15, 17, 22))
    draw = ImageDraw.Draw(canvas)
    title_font = style_extractor._load_contact_sheet_font(16)
    meta_font = style_extractor._load_contact_sheet_font(11)

    draw.rectangle([0, 0, canvas_w, header_h], fill=(22, 25, 32))
    draw.line([(0, header_h - 1), (canvas_w, header_h - 1)], fill=(64, 70, 84), width=1)

    header_text = f'Hook Strip (0-6s @ 2fps) · {title[:48]} [{ref_id}]'
    draw.text((pad, 12), header_text[:96], fill=(246, 242, 232), font=title_font)
    sub_text = (
        f"{video_meta['width']}x{video_meta['height']} ({video_meta['aspect']}, {video_meta['fps']:.1f}fps)  |  "
        f"Hook ASL: {pacing['hook_asl_sec']:.2f}s ({pacing['hook_cuts_count']} cuts in 0-6s)  |  "
        f"Overall ASL: {pacing['asl_sec']:.2f}s  |  Pacing: {pacing['pacing_profile']}"
    )
    draw.text((pad, 40), sub_text[:130], fill=(192, 198, 212), font=meta_font)

    cuts = pacing.get('cut_timestamps') or []
    for idx, (ts, img) in enumerate(frames):
        row_i = idx // cols
        col_i = idx % cols
        x0 = pad + col_i * (cell_w + pad)
        y0 = header_h + pad + row_i * (cell_h + label_h + pad)

        resized = img.resize((cell_w, cell_h), Image.Resampling.LANCZOS)
        canvas.paste(resized, (x0, y0))
        near_cut = any(abs(ts - c) <= 0.30 for c in cuts)
        border_col = (232, 196, 124) if near_cut else (56, 62, 74)
        draw.rectangle([x0, y0, x0 + cell_w - 1, y0 + cell_h + label_h - 1], outline=border_col, width=1)
        draw.rectangle([x0 + 1, y0 + cell_h, x0 + cell_w - 2, y0 + cell_h + label_h - 2], fill=(24, 27, 35))
        tag = f'H{idx + 1:02d}  {ts:.2f}s' + (' [CUT]' if near_cut else '')
        draw.text((x0 + 6, y0 + cell_h + 5), tag, fill=(242, 238, 228), font=meta_font)

    return _atomic_save_png(canvas, out_path)


def _render_contact_sheet(
    frames: list[tuple[float, Image.Image]],
    out_path: Path,
    *,
    title: str,
    ref_id: str,
    video_meta: dict[str, Any],
    pacing: dict[str, Any],
    color: dict[str, Any],
) -> Path:
    """Render 12-frame labeled Full Contact Sheet PNG atomically."""
    return style_extractor._build_contact_sheet(
        frames,
        out_path,
        title=title,
        pack_id=ref_id,
        video_meta=video_meta,
        cut_metrics={
            'cuts_count': pacing['cuts_count'],
            'cuts_per_10s': pacing['cuts_per_10s'],
            'cuts_timestamps': pacing['cut_timestamps'],
            'median_shot_sec': pacing['median_shot_sec'],
            'pacing_profile': pacing['pacing_profile'],
        },
        color_metrics=color,
        motion_metrics={
            'motion_energy': pacing['in_shot_motion_energy'],
            'motion_profile': pacing['motion_profile'],
        },
    )


# ---------------------------------------------------------------------------
# Layer 3: On-Screen Writing OCR (vision_ocr.py with graceful fallback)
# ---------------------------------------------------------------------------

def _run_ocr_layer(
    contact_frames: list[tuple[float, Image.Image]],
    hook_frames: list[tuple[float, Image.Image]],
    work_dir: Path,
    data_dir: Path,
    *,
    run_ocr: bool = True,
) -> dict[str, Any]:
    empty = {
        'available': False,
        'engine': 'skipped' if not run_ocr else 'unavailable',
        'reason': 'OCR skipped by caller' if not run_ocr else 'vision_ocr module unavailable',
        'detected_texts': [],
        'primary_script': 'none',
        'dominant_caption_zone': 'none',
        'has_hero_scale_contrast': False,
        'avg_words_per_caption': 0.0,
        'text_density_ratio': 0.0,
        'frames': [],
    }
    if not run_ocr:
        return empty

    vision_ocr_mod = _load_optional_module('vision_ocr')
    if vision_ocr_mod is None:
        return empty

    try:
        if hasattr(vision_ocr_mod, 'is_available') and not vision_ocr_mod.is_available():
            empty['reason'] = 'Apple Vision OCR runtime not available on this host'
            return empty
    except Exception as exc:
        empty['reason'] = f'vision_ocr availability check failed: {exc}'
        return empty

    # Select up to 10 crisp deduplicated frames (preferring higher-res contact_frames + opening hook frame)
    selected: list[tuple[float, Image.Image]] = []
    for ts, img in contact_frames:
        selected.append((ts, img))
    if hook_frames and (not selected or selected[0][0] > 0.6):
        selected.insert(0, hook_frames[0])
    selected = selected[:10]
    if not selected:
        return empty

    ocr_dir = work_dir / 'ocr_frames'
    ocr_dir.mkdir(parents=True, exist_ok=True)
    frame_paths: list[str] = []
    timestamps: list[float] = []
    try:
        for idx, (ts, img) in enumerate(selected):
            p = ocr_dir / f'frame_{idx:02d}.png'
            img.save(p, format='PNG')
            frame_paths.append(str(p))
            timestamps.append(float(ts))

        raw = vision_ocr_mod.ocr_frames(frame_paths, data_dir, timestamps=timestamps)
        if not isinstance(raw, dict):
            return {**empty, 'reason': 'Unexpected return shape from vision_ocr.ocr_frames'}

        return {
            'available': bool(raw.get('available', True)),
            'engine': str(raw.get('engine') or 'apple_vision'),
            'frame_count': int(raw.get('frame_count', len(frame_paths))),
            'frames_with_text': int(raw.get('frames_with_text', 0)),
            'total_boxes': int(raw.get('total_boxes', 0)),
            'detected_texts': list(raw.get('detected_texts') or []),
            'primary_script': str(raw.get('primary_script') or 'none'),
            'dominant_caption_zone': str(raw.get('dominant_caption_zone') or 'none'),
            'zone_counts': dict(raw.get('zone_counts') or {}),
            'has_hero_scale_contrast': bool(raw.get('has_hero_scale_contrast', False)),
            'scale_contrast_ratio': round(float(raw.get('scale_contrast_ratio') or 1.0), 3),
            'avg_words_per_caption': round(float(raw.get('avg_words_per_caption') or 0.0), 2),
            'text_density_ratio': round(float(raw.get('text_density_ratio') or 0.0), 3),
            'frames': list(raw.get('frames') or []),
        }
    except Exception as exc:
        return {**empty, 'engine': 'fallback_error', 'reason': f'vision_ocr runtime error: {exc}'}
    finally:
        shutil.rmtree(ocr_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Layer 4: Audio, Music, BPM, Beat-Sync & SFX (audio_forensics.py + fallback)
# ---------------------------------------------------------------------------

def _measure_ebur128_loudness(video_path: Path) -> dict[str, Any]:
    """Measure real LUFS, LRA, and True Peak via FFmpeg ebur128=peak=true."""
    ffmpeg = style_extractor._find_binary('ffmpeg', 'SADEQ_FFMPEG')
    cmd = [
        ffmpeg,
        '-hide_banner',
        '-nostats',
        '-i', str(video_path),
        '-vn',
        '-af', 'ebur128=peak=true',
        '-f', 'null',
        '-',
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    stderr = proc.stderr or ''
    i_matches = _EBUR128_I_RE.findall(stderr)
    lra_matches = _EBUR128_LRA_RE.findall(stderr)
    peak_matches = _EBUR128_PEAK_RE.findall(stderr)
    return {
        'integrated_lufs': round(float(i_matches[-1]), 2) if i_matches else -18.0,
        'loudness_range_lu': round(float(lra_matches[-1]), 2) if lra_matches else 0.0,
        'true_peak_dbtp': round(float(peak_matches[-1]), 2) if peak_matches else -1.0,
    }


def _fallback_analyze_audio(
    video_path: Path,
    cut_timestamps: list[float],
    has_audio: bool,
) -> dict[str, Any]:
    """Pure-Python stdlib + FFmpeg audio forensics fallback when audio_forensics.py is unavailable."""
    if not has_audio:
        return {
            'available': True,
            'engine': 'gateway_stdlib_fallback',
            'has_audio': False,
            'integrated_lufs': None,
            'loudness_range_lu': None,
            'true_peak_dbtp': None,
            'bpm': None,
            'bpm_confidence': 0.0,
            'beat_times': [],
            'beat_sync_ratio': 0.0,
            'cut_sync_mode': 'speech_clause_synced',
            'has_music_bed': False,
            'music_energy_profile': 'foley_only',
            'bass_drops': [],
            'sfx_events': [],
            'audio_summary_ar': 'الفيديو بدون مسار صوتي.',
        }

    loudness = _measure_ebur128_loudness(video_path)
    ffmpeg = style_extractor._find_binary('ffmpeg', 'SADEQ_FFMPEG')
    sr = 16000
    cmd = [
        ffmpeg,
        '-hide_banner',
        '-loglevel', 'error',
        '-i', str(video_path),
        '-t', '120',
        '-vn',
        '-ac', '1',
        '-ar', str(sr),
        '-f', 'f32le',
        'pipe:1',
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=60)
    raw_bytes = proc.stdout or b''
    usable = (len(raw_bytes) // 4) * 4
    samples = array.array('f')
    if usable > 0:
        samples.frombytes(raw_bytes[:usable])

    if len(samples) < int(sr * 0.25):
        return {
            'available': True,
            'engine': 'gateway_stdlib_fallback',
            'has_audio': True,
            **loudness,
            'bpm': None,
            'bpm_confidence': 0.0,
            'beat_times': [],
            'beat_sync_ratio': 0.0,
            'cut_sync_mode': 'speech_clause_synced',
            'has_music_bed': False,
            'music_energy_profile': 'ambient_minimal',
            'bass_drops': [],
            'sfx_events': [],
            'audio_summary_ar': 'مسار الصوت قصير جداً أو صامت تقريباً.',
        }

    # 20ms hop frames with simple 1-pole low-pass (~180 Hz) to separate sub/bass vs mid/high energy
    hop = int(sr * 0.02)  # 320 samples
    alpha_lp = (2.0 * math.pi * 180.0 / sr) / (1.0 + 2.0 * math.pi * 180.0 / sr)
    alpha_mid = (2.0 * math.pi * 1800.0 / sr) / (1.0 + 2.0 * math.pi * 1800.0 / sr)

    rms_env: list[float] = []
    low_env: list[float] = []
    high_env: list[float] = []
    lp = 0.0
    mp = 0.0
    n_samples = len(samples)
    for start in range(0, n_samples - hop + 1, hop):
        sq_all = 0.0
        sq_low = 0.0
        sq_high = 0.0
        for idx in range(start, start + hop):
            x = samples[idx]
            lp = lp + alpha_lp * (x - lp)
            mp = mp + alpha_mid * (x - mp)
            hi = x - mp
            sq_all += x * x
            sq_low += lp * lp
            sq_high += hi * hi
        inv = 1.0 / float(hop)
        rms_env.append(math.sqrt(sq_all * inv))
        low_env.append(math.sqrt(sq_low * inv))
        high_env.append(math.sqrt(sq_high * inv))

    n_frames = len(rms_env)
    hop_sec = hop / float(sr)

    # Half-wave rectified onset flux envelope
    flux: list[float] = [0.0]
    for i in range(1, n_frames):
        d_all = max(0.0, rms_env[i] - rms_env[i - 1])
        d_low = max(0.0, low_env[i] - low_env[i - 1])
        d_hi = max(0.0, high_env[i] - high_env[i - 1])
        flux.append(d_all + 1.2 * d_low + 0.8 * d_hi)

    # Estimate BPM via autocorrelation over lags corresponding to 65..165 BPM
    bpm: float | None = None
    bpm_conf = 0.0
    beat_times: list[float] = []
    mean_flux = sum(flux) / float(max(1, n_frames))
    centered = [f - mean_flux for f in flux]
    energy0 = sum(c * c for c in centered)
    if energy0 > 1e-12 and n_frames >= 60:
        lag_min = max(1, int(round(60.0 / (165.0 * hop_sec))))
        lag_max = min(n_frames // 2, int(round(60.0 / (65.0 * hop_sec))))
        best_lag = 0
        best_corr = -1.0
        corrs: dict[int, float] = {}
        for lag in range(lag_min, lag_max + 1):
            num = 0.0
            for i in range(n_frames - lag):
                num += centered[i] * centered[i + lag]
            c_norm = num / energy0
            corrs[lag] = c_norm
            if c_norm > best_corr:
                best_corr = c_norm
                best_lag = lag
        if best_lag > 0 and best_corr > 0.06:
            est_bpm = 60.0 / (best_lag * hop_sec)
            # Check half-lag (double tempo) if within 65..165 and nearly as strong
            half_lag = int(round(best_lag / 2.0))
            if half_lag in corrs and corrs[half_lag] >= best_corr * 0.88:
                est_bpm = 60.0 / (half_lag * hop_sec)
                best_lag = half_lag
                best_corr = corrs[half_lag]
            bpm = round(est_bpm, 1)
            bpm_conf = round(max(0.0, min(1.0, best_corr * 1.4)), 3)

            # Build beat grid aligned to strongest phase offset
            period_frames = max(1, best_lag)
            best_phase = 0
            best_phase_score = -1.0
            for ph in range(period_frames):
                sc = sum(flux[i] for i in range(ph, n_frames, period_frames))
                if sc > best_phase_score:
                    best_phase_score = sc
                    best_phase = ph
            period_sec = 60.0 / bpm
            t = best_phase * hop_sec
            total_dur = n_frames * hop_sec
            while t <= total_dur + 0.01:
                beat_times.append(round(t, 3))
                t += period_sec

    # Onset peaks for beat-sync measurement
    sorted_flux = sorted(flux)
    flux_thresh = sorted_flux[int(len(sorted_flux) * 0.85)] if sorted_flux else 0.0
    onset_times = [
        round(i * hop_sec, 3)
        for i in range(1, n_frames - 1)
        if flux[i] > max(flux_thresh, 0.015) and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1]
    ]
    sync_anchors = beat_times if (beat_times and bpm_conf >= 0.18) else onset_times
    if cut_timestamps and sync_anchors:
        matched = sum(
            1 for c in cut_timestamps
            if any(abs(c - b) <= 0.12 for b in sync_anchors)
        )
        beat_sync_ratio = round(matched / float(len(cut_timestamps)), 3)
    else:
        beat_sync_ratio = 0.0

    if beat_sync_ratio >= 0.55:
        cut_sync_mode = 'beat_synced'
    elif beat_sync_ratio >= 0.30:
        cut_sync_mode = 'hybrid_beat_and_clause'
    else:
        cut_sync_mode = 'speech_clause_synced'

    # Music bed detection: continuous floor energy at 20th percentile
    sorted_rms = sorted(rms_env)
    p20 = sorted_rms[int(len(sorted_rms) * 0.20)]
    p50 = sorted_rms[int(len(sorted_rms) * 0.50)]
    p90 = sorted_rms[int(len(sorted_rms) * 0.90)]
    has_music_bed = bool(p20 > 0.008 or (bpm is not None and bpm_conf >= 0.22 and p50 > 0.012))

    if has_music_bed and (cut_sync_mode == 'beat_synced' or (bpm_conf >= 0.35 and p20 > 0.018)):
        music_profile = 'music_driven_montage'
    elif has_music_bed:
        music_profile = 'speech_dominant_ducked'
    elif p90 > 0.03:
        music_profile = 'ambient_minimal'
    else:
        music_profile = 'foley_only'

    # Bass drops: sudden >+6dB jump in low-band energy over 0.4s rolling baseline
    bass_drops: list[float] = []
    win = 20  # 0.4s
    for i in range(win, n_frames):
        base_low = max(1e-5, sum(low_env[i - win:i]) / float(win))
        if low_env[i] > base_low * 2.0 and low_env[i] > 0.03:
            ts = round(i * hop_sec, 3)
            if not bass_drops or (ts - bass_drops[-1]) >= 0.6:
                bass_drops.append(ts)

    # SFX transient spotting
    sfx_events: list[dict[str, Any]] = []
    med_rms = max(1e-4, p50)
    i = 2
    while i < n_frames - 2:
        if flux[i] > max(flux_thresh * 1.35, med_rms * 0.9, 0.025) and rms_env[i] > med_rms * 1.45:
            peak_i = i
            j = i
            while j < min(n_frames, i + 20) and rms_env[j] > med_rms * 1.15:
                if rms_env[j] > rms_env[peak_i]:
                    peak_i = j
                j += 1
            dur_ms = (j - i) * hop_sec * 1000.0
            ts = round(peak_i * hop_sec, 3)
            low_e = low_env[peak_i]
            hi_e = high_env[peak_i]
            if 35.0 <= dur_ms <= 420.0:
                if low_e > hi_e * 1.4 and low_e > 0.03:
                    preset = 'thump_soft'
                elif dur_ms <= 100.0 and hi_e >= low_e * 0.8:
                    preset = 'pop_subtle' if hi_e > 0.05 else 'tick_muted'
                else:
                    preset = 'whoosh_soft'
                if not sfx_events or (ts - sfx_events[-1]['at']) >= 0.30:
                    sfx_events.append({
                        'at': ts,
                        'time': ts,
                        'preset': preset,
                        'cue': preset,
                        'duration_ms': round(dur_ms, 1),
                        'near_cut': any(abs(ts - c) <= 0.25 for c in cut_timestamps),
                    })
            i = max(j, i + 4)
        else:
            i += 1

    # Riser detection leading into cuts
    for c in cut_timestamps:
        c_idx = int(round(c / hop_sec))
        if c_idx >= 20 and c_idx < n_frames:
            ramp_a = sum(rms_env[c_idx - 20:c_idx - 10]) / 10.0
            ramp_b = sum(rms_env[c_idx - 10:c_idx]) / 10.0
            if ramp_b > max(ramp_a * 1.65, 0.025):
                riser_t = round(max(0.0, c - 0.45), 3)
                if not any(abs(e['at'] - riser_t) < 0.35 for e in sfx_events):
                    sfx_events.append({
                        'at': riser_t,
                        'time': riser_t,
                        'preset': 'riser_soft',
                        'cue': 'riser_soft',
                        'duration_ms': 420.0,
                        'near_cut': True,
                    })

    sfx_events.sort(key=lambda e: e['at'])
    sfx_events = sfx_events[:24]

    bpm_txt = f'إيقاع ~{bpm:.0f} BPM' if bpm else 'إيقاع حر بدون BPM ثابت'
    summary_ar = (
        f"صوت بعلو {loudness['integrated_lufs']:.1f} LUFS، {bpm_txt} "
        f"(تزامن القطوعات {int(round(beat_sync_ratio * 100))}%)، "
        f"وملف موسيقى {music_profile} مع {len(sfx_events)} مؤثر صوتي مرصود."
    )
    return {
        'available': True,
        'engine': 'gateway_stdlib_fallback',
        'has_audio': True,
        **loudness,
        'bpm': bpm,
        'bpm_confidence': bpm_conf,
        'beat_times': beat_times[:240],
        'beat_sync_ratio': beat_sync_ratio,
        'cut_sync_mode': cut_sync_mode,
        'has_music_bed': has_music_bed,
        'music_energy_profile': music_profile,
        'bass_drops': bass_drops[:30],
        'sfx_events': sfx_events,
        'audio_summary_ar': summary_ar,
    }


def _run_audio_layer(
    video_path: Path,
    cut_timestamps: list[float],
    has_audio: bool,
    data_dir: Path,
    *,
    run_audio_dsp: bool = True,
) -> dict[str, Any]:
    if not run_audio_dsp:
        return {
            'available': False,
            'engine': 'skipped',
            'has_audio': has_audio,
            'integrated_lufs': None,
            'loudness_range_lu': None,
            'true_peak_dbtp': None,
            'bpm': None,
            'bpm_confidence': 0.0,
            'beat_times': [],
            'beat_sync_ratio': 0.0,
            'cut_sync_mode': 'speech_clause_synced',
            'has_music_bed': False,
            'music_energy_profile': 'foley_only',
            'bass_drops': [],
            'sfx_events': [],
            'audio_summary_ar': 'تم تخطي تحليل الصوت بناءً على الإعدادات.',
        }

    af_mod = _load_optional_module('audio_forensics')
    if af_mod is not None and hasattr(af_mod, 'analyze_audio'):
        try:
            raw = af_mod.analyze_audio(
                str(video_path),
                cut_timestamps=cut_timestamps,
                data_dir=str(data_dir),
            )
            if isinstance(raw, dict):
                norm_sfx: list[dict[str, Any]] = []
                for ev in (raw.get('sfx_events') or []):
                    if not isinstance(ev, dict):
                        continue
                    cue = str(ev.get('cue') or ev.get('preset') or '').strip()
                    at_val = ev.get('at') if ev.get('at') is not None else ev.get('time', 0.0)
                    norm_sfx.append({
                        **ev,
                        'cue': cue,
                        'preset': cue,
                        'at': float(at_val),
                        'time': float(at_val),
                    })
                return {
                    'available': bool(raw.get('available', True)),
                    'engine': str(raw.get('engine') or 'audio_forensics'),
                    'backend': str(raw.get('backend') or 'stdlib'),
                    'has_audio': bool(raw.get('has_audio', has_audio)),
                    'integrated_lufs': raw.get('integrated_lufs'),
                    'loudness_range_lu': raw.get('loudness_range_lu'),
                    'true_peak_dbtp': raw.get('true_peak_dbtp'),
                    'mean_volume_db': raw.get('mean_volume_db'),
                    'bpm': raw.get('bpm'),
                    'bpm_confidence': round(float(raw.get('bpm_confidence') or 0.0), 3),
                    'beat_times': list(raw.get('beat_times') or []),
                    'beat_sync_ratio': round(float(raw.get('beat_sync_ratio') or 0.0), 3),
                    'cut_sync_mode': str(raw.get('cut_sync_mode') or 'speech_clause_synced'),
                    'cuts_analyzed': int(raw.get('cuts_analyzed') or len(cut_timestamps)),
                    'cuts_synced': int(raw.get('cuts_synced') or 0),
                    'has_music_bed': bool(raw.get('has_music_bed', False)),
                    'music_energy_profile': str(raw.get('music_energy_profile') or 'ambient_minimal'),
                    'bass_drops': list(raw.get('bass_drops') or []),
                    'bass_drop_times': list(raw.get('bass_drop_times') or []),
                    'sfx_events': norm_sfx,
                    'sfx_counts': dict(raw.get('sfx_counts') or {}),
                    'energy_envelope_summary': dict(raw.get('energy_envelope_summary') or {}),
                    'audio_summary_ar': str(raw.get('audio_summary_ar') or ''),
                }
        except Exception:
            pass

    return _fallback_analyze_audio(video_path, cut_timestamps, has_audio)


# ---------------------------------------------------------------------------
# Layer 5: Speech Transcription & Prosody (speech_worker.py via .venv-asr)
# ---------------------------------------------------------------------------

def _find_asr_runtime() -> tuple[Path | None, str | None]:
    asr_python = Path(os.environ.get('SADEQ_ASR_PYTHON', str(ROOT / '.venv-asr' / 'bin' / 'python')))
    if not asr_python.is_file():
        return None, '.venv-asr Python runtime not installed'
    worker = ROOT / 'speech_worker.py'
    if not worker.is_file():
        return None, 'speech_worker.py not found'

    env_model = (os.environ.get('SADEQ_ASR_MODEL') or '').strip()
    if env_model and Path(env_model).exists():
        return asr_python, None

    cache_base = Path.home() / '.cache' / 'huggingface' / 'hub' / 'models--mlx-community--whisper-large-v3-turbo' / 'snapshots'
    if cache_base.is_dir() and any((p / 'weights.safetensors').exists() for p in cache_base.glob('*')):
        return asr_python, None
    return None, 'Local MLX Whisper model weights not cached'


def _run_speech_layer(
    video_path: Path,
    has_audio: bool,
    work_dir: Path,
    data_dir: Path,
    *,
    run_asr: bool = True,
) -> dict[str, Any]:
    empty: dict[str, Any] = {
        'available': False,
        'status': 'skipped' if not run_asr else ('no_audio' if not has_audio else 'unavailable'),
        'reason': 'ASR skipped' if not run_asr else ('No audio track' if not has_audio else ''),
        'language': None,
        'full_text': '',
        'hook_opening_line': '',
        'word_count': 0,
        'speaking_duration_sec': 0.0,
        'speaking_rate_wps': 0.0,
        'emphasis_peaks': [],
        'pause_map': [],
        'pause_counts': {'micro_breath': 0, 'clause_boundary': 0, 'dead_air': 0},
        'segments_count': 0,
        'has_speech': False,
    }
    if not run_asr or not has_audio:
        return empty

    asr_python, missing_reason = _find_asr_runtime()
    if asr_python is None:
        empty['reason'] = missing_reason or 'ASR runtime unavailable'
        return empty

    asr_dir = work_dir / 'asr_tmp'
    asr_dir.mkdir(parents=True, exist_ok=True)
    try:
        env = {**os.environ, 'HF_HUB_OFFLINE': '1', 'TOKENIZERS_PARALLELISM': 'false'}
        proc = subprocess.run(
            [
                str(asr_python),
                str(ROOT / 'speech_worker.py'),
                str(video_path),
                str(asr_dir),
                '--data-dir', str(data_dir),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        out_json = asr_dir / 'transcript.json'
        if proc.returncode != 0 or not out_json.is_file():
            empty['reason'] = f'speech_worker exited {proc.returncode}'
            return empty

        raw = json.loads(out_json.read_text(encoding='utf-8'))
        segments = raw.get('segments') or []
        flat_words: list[dict[str, Any]] = []
        hook_parts: list[str] = []
        speaking_dur = 0.0
        for seg in segments:
            seg_text = str(seg.get('text') or '').strip()
            s0 = float(seg.get('start') or 0.0)
            s1 = float(seg.get('end') or 0.0)
            speaking_dur += max(0.0, s1 - s0)
            if s0 < 4.0 and seg_text:
                hook_parts.append(seg_text)
            for w in seg.get('words') or []:
                if isinstance(w, dict) and str(w.get('text') or '').strip():
                    flat_words.append(w)

        full_text = str(raw.get('text') or ' '.join(str(s.get('text') or '').strip() for s in segments)).strip()
        word_count = len(flat_words) if flat_words else len(full_text.split())
        wps = round(word_count / max(0.25, speaking_dur), 2) if word_count > 0 else 0.0

        pros = raw.get('prosody') if isinstance(raw.get('prosody'), dict) else {}
        psummary = pros.get('prosody_summary') if isinstance(pros.get('prosody_summary'), dict) else {}
        emphasis_peaks = list(pros.get('emphasis_words') or [])[:15]
        pause_map = list(pros.get('gaps') or [])[:30]

        return {
            'available': True,
            'status': str(raw.get('status') or ('transcribed' if word_count > 0 else 'no_speech_detected')),
            'reason': '',
            'language': raw.get('language'),
            'full_text': full_text,
            'hook_opening_line': ' '.join(hook_parts).strip(),
            'word_count': word_count,
            'speaking_duration_sec': round(speaking_dur, 3),
            'speaking_rate_wps': wps,
            'emphasis_peaks': emphasis_peaks,
            'pause_map': pause_map,
            'pause_counts': {
                'micro_breath': int(psummary.get('micro_breath_count') or 0),
                'clause_boundary': int(psummary.get('clause_boundary_count') or 0),
                'dead_air': int(psummary.get('dead_air_count') or 0),
            },
            'segments_count': len(segments),
            'has_speech': bool(word_count > 0),
        }
    except Exception as exc:
        empty['reason'] = f'ASR failed gracefully: {exc}'
        return empty
    finally:
        shutil.rmtree(asr_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Layer 6: Archetype Classification & Custom Style Pack Synthesis
# ---------------------------------------------------------------------------

def _is_warm_gold_accent(rgb: list[int] | tuple[int, int, int]) -> bool:
    r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
    return r >= 175 and g >= 130 and b <= 195 and (r - b) >= 35


def _classify_archetype(
    video_meta: dict[str, Any],
    pacing: dict[str, Any],
    color: dict[str, Any],
    ocr: dict[str, Any],
    audio: dict[str, Any],
    speech: dict[str, Any],
) -> dict[str, Any]:
    """Score-based transparent classifier mapping measured signals to the 9 Sadeq Studio archetypes."""
    scores: dict[str, float] = {aid: 0.0 for aid in SUPPORTED_ARCHETYPES}
    reasons: dict[str, list[str]] = {aid: [] for aid in SUPPORTED_ARCHETYPES}

    asl = float(pacing['asl_sec'])
    median_shot = float(pacing['median_shot_sec'])
    climax_min = float(pacing['climax_min_shot_sec'])
    pacing_profile = str(pacing['pacing_profile'])
    motion_profile = str(pacing['motion_profile'])
    mood = str(color['mood'])
    color_temp = str(color['color_temp'])
    mean_luma = float(color['mean_luma'])
    contrast_span = float(color['contrast_span'])
    accent_rgb = color.get('accent_rgb') or [200, 180, 140]
    depth_ok = bool(color.get('depth_canvas_suitable', False))
    headroom_score = float(color.get('headroom_calmness_score', 0.4))

    dom_zone = str(ocr.get('dominant_caption_zone') or 'none')
    hero_contrast = bool(ocr.get('has_hero_scale_contrast', False))
    text_density = float(ocr.get('text_density_ratio') or 0.0)

    beat_sync = float(audio.get('beat_sync_ratio') or 0.0)
    cut_sync = str(audio.get('cut_sync_mode') or 'speech_clause_synced')
    music_prof = str(audio.get('music_energy_profile') or 'ambient_minimal')
    has_music = bool(audio.get('has_music_bed', False))
    sfx_presets = {
        str(e.get('preset') or e.get('cue') or '')
        for e in (audio.get('sfx_events') or [])
        if isinstance(e, dict)
    }
    has_speech = bool(speech.get('has_speech', False)) or music_prof == 'speech_dominant_ducked'

    def add(aid: str, pts: float, why: str) -> None:
        scores[aid] += pts
        reasons[aid].append(why)

    # 1. realestate-speedramp
    if asl <= 2.1 or median_shot <= 1.9 or pacing_profile == 'high_energy':
        add('realestate-speedramp', 2.8, f'fast pacing (ASL {asl:.2f}s)')
    if cut_sync == 'beat_synced' or beat_sync >= 0.50:
        add('realestate-speedramp', 2.6, f'beat-synced cuts ({int(beat_sync * 100)}%)')
    if pacing.get('accelerating_climax') or climax_min <= 0.70:
        add('realestate-speedramp', 1.6, f'tight climax shot ({climax_min:.2f}s)')
    if motion_profile in ('kinetic_snappy', 'punch_in'):
        add('realestate-speedramp', 1.4, f'kinetic motion ({motion_profile})')
    if music_prof == 'music_driven_montage' or (has_music and not speech.get('has_speech')):
        add('realestate-speedramp', 1.6, 'music-driven montage bed')
    if sfx_presets & {'whoosh_soft', 'thump_soft', 'riser_soft'}:
        add('realestate-speedramp', 0.8, 'kinetic impact/whoosh SFX')

    # 2. walktalk-gold-depth
    if 1.8 <= asl <= 3.5:
        add('walktalk-gold-depth', 2.2, f'walk-and-talk cadence (ASL {asl:.2f}s)')
    if color_temp == 'warm' or _is_warm_gold_accent(accent_rgb):
        add('walktalk-gold-depth', 2.1, 'warm/champagne-gold palette')
    if depth_ok or dom_zone == 'upper_depth' or hero_contrast:
        add('walktalk-gold-depth', 2.0, 'upper-35% depth headline canvas')
    if has_speech:
        add('walktalk-gold-depth', 1.5, 'spoken host delivery')
    if motion_profile in ('punch_in', 'kinetic_snappy'):
        add('walktalk-gold-depth', 1.0, 'active gimbal/walk motion')

    # 3. luxury-serif-authority
    if asl >= 2.5:
        add('luxury-serif-authority', 1.8, f'authoritative cadence (ASL {asl:.2f}s)')
    if mood == 'dark_luxury' or contrast_span >= 0.65:
        add('luxury-serif-authority', 2.4, f'luxury high-contrast mood ({mood})')
    if hero_contrast or dom_zone in ('upper_depth', 'chest_caption'):
        add('luxury-serif-authority', 1.5, 'editorial typographic hierarchy')
    if motion_profile in ('subtle_drift', 'punch_in'):
        add('luxury-serif-authority', 1.1, 'restrained editorial camera')
    if has_speech:
        add('luxury-serif-authority', 1.0, 'authority commentary')

    # 4. glass-clarity
    if mood == 'clean_commercial' and color_temp in ('cool', 'neutral'):
        add('glass-clarity', 2.5, 'clean cool/neutral commercial look')
    if text_density >= 0.50:
        add('glass-clarity', 1.9, f'high on-screen text density ({int(text_density * 100)}%)')
    if 1.4 <= asl <= 3.0:
        add('glass-clarity', 1.2, 'structured commercial pacing')
    if sfx_presets & {'pop_subtle', 'tick_muted'}:
        add('glass-clarity', 1.0, 'crisp tactile UI SFX')

    # 5. editorial-spotlight
    if mood == 'warm_editorial':
        add('editorial-spotlight', 2.2, 'warm editorial grade')
    if pacing_profile == 'editorial':
        add('editorial-spotlight', 1.6, 'editorial pacing')
    if motion_profile == 'punch_in':
        add('editorial-spotlight', 1.0, 'smooth push-in framing')
    if dom_zone == 'chest_caption':
        add('editorial-spotlight', 0.9, 'chest caption placement')

    # 6. studio-wall-depth
    if depth_ok and headroom_score >= 0.58:
        add('studio-wall-depth', 2.3, f'clean studio headroom ({headroom_score:.2f})')
    if 2.0 <= asl <= 4.2 and motion_profile == 'subtle_drift':
        add('studio-wall-depth', 1.9, 'steady studio talking-head pace')
    if has_speech:
        add('studio-wall-depth', 1.2, 'speech-led talking head')

    # 7. podcast-rhythm
    if asl >= 3.2 and pacing['cuts_count'] <= max(2, int(video_meta['duration'] / 4.0)):
        add('podcast-rhythm', 2.5, f'long conversational shots (ASL {asl:.2f}s)')
    if motion_profile == 'subtle_drift':
        add('podcast-rhythm', 1.5, 'locked/static podcast framing')
    if not has_music or music_prof == 'speech_dominant_ducked':
        add('podcast-rhythm', 1.5, 'speech-dominant mix')
    if dom_zone in ('chest_caption', 'lower_third'):
        add('podcast-rhythm', 1.0, f'{dom_zone} overlay placement')

    # 8. hairline-editorial
    if mean_luma >= 0.52 and mood in ('clean_commercial', 'warm_editorial'):
        add('hairline-editorial', 2.2, 'bright minimalist editorial aesthetic')
    if motion_profile == 'subtle_drift':
        add('hairline-editorial', 1.5, 'calm restrained camera')
    if len(sfx_presets) <= 1 and cut_sync == 'speech_clause_synced':
        add('hairline-editorial', 1.2, 'minimalist audio restraint')

    # 9. tactile-story
    if color_temp == 'warm' and 0.42 <= mean_luma <= 0.72:
        add('tactile-story', 2.2, 'warm paper-like midtone palette')
    if asl >= 2.2 and music_prof in ('ambient_minimal', 'foley_only'):
        add('tactile-story', 1.7, 'organic storytelling audio')
    if text_density >= 0.35 and dom_zone != 'upper_depth':
        add('tactile-story', 1.0, 'story card text presence')

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], SUPPORTED_ARCHETYPES.index(kv[0])))
    best_id, best_score = ranked[0]
    second_id, second_score = ranked[1]
    margin = max(0.0, best_score - second_score)
    confidence = min(0.98, max(0.35, 0.52 + (best_score / 12.0) * 0.30 + (margin / 6.0) * 0.16))

    return {
        'archetype': best_id,
        'label_ar': _ARCHETYPE_LABELS_AR.get(best_id, best_id),
        'confidence': round(confidence, 3),
        'runner_up': second_id,
        'scores': {k: round(v, 2) for k, v in ranked},
        'reasons': reasons[best_id][:6],
    }


def _resolve_fallback_builtin_pack(archetype: str, data_dir: str | Path | None = None) -> str:
    if style_packs.has_style_pack(archetype, data_dir=data_dir):
        return archetype
    mapped = _ARCHETYPE_FALLBACK_BUILTIN.get(archetype, 'studio-wall-depth')
    if style_packs.has_style_pack(mapped, data_dir=data_dir):
        return mapped
    return 'studio-wall-depth'


def _synthesize_gateway_style_pack(
    *,
    pack_id: str,
    name: str,
    ref_id: str,
    resolved_source: dict[str, Any],
    video_meta: dict[str, Any],
    pacing: dict[str, Any],
    color: dict[str, Any],
    ocr: dict[str, Any],
    audio: dict[str, Any],
    speech: dict[str, Any],
    archetype_info: dict[str, Any],
    contact_sheet_path: Path,
    respect_brand_memory: bool,
) -> dict[str, Any]:
    """Synthesize a complete, guardrail-compliant Custom Style Pack from all 7 forensic layers."""
    archetype = archetype_info['archetype']
    mood = color['mood']
    color_temp = color['color_temp']
    pacing_profile = pacing['pacing_profile']
    motion_profile = pacing['motion_profile']
    depth_enabled = bool(
        color.get('depth_canvas_suitable')
        or ocr.get('dominant_caption_zone') == 'upper_depth'
        or archetype in ('realestate-speedramp', 'walktalk-gold-depth', 'luxury-serif-authority', 'studio-wall-depth')
    )

    has_arabic = bool(_ARABIC_CHAR_RE.search(name))
    name_ar = name if has_arabic else f'ستايل مرجعي · {name}'
    name_en = name if not has_arabic else f'Reference Style · {pack_id}'

    # Archetype-aware typography & surface craft using Sadeq's verified local fonts
    if archetype == 'realestate-speedramp':
        font_chains = {
            'display': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Alexandria', 'Noto Sans Arabic', 'Cairo', 'Hacen Beirut'],
            'emphasis': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Montserrat', 'Poppins', 'Alexandria'],
        }
        caption_theme = 'one_loud_word'
        surface_mode = 'clean_translucent'
        color_grade_preset = 'moody_lounge' if mood == 'dark_luxury' else 'clean_commercial'
        border_radius, glass_blur = 16, 16
        signature_macros = ['depth_hook_title', 'camera_punch_in', 'glass_stat_card', 'lower_third']
    elif archetype == 'walktalk-gold-depth':
        font_chains = {
            'display': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'caption': ['Noto Sans Arabic', 'Alexandria', 'Almarai', 'Hacen Beirut'],
            'emphasis': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'latin': ['Montserrat', 'Poppins', 'Alexandria'],
        }
        caption_theme = 'chest_whisper'
        surface_mode = 'clean_translucent'
        color_grade_preset = 'warm_editorial'
        border_radius, glass_blur = 18, 18
        signature_macros = ['depth_hook_title', 'glass_stat_card', 'editorial_callout', 'lower_third']
    elif archetype == 'luxury-serif-authority':
        font_chains = {
            'display': ['Kufam', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Cairo', 'Noto Sans Arabic', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['Kufam', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Montserrat', 'Poppins'],
        }
        caption_theme = 'chest_whisper' if mood != 'dark_luxury' else 'soft_glow'
        surface_mode = 'hairline_editorial'
        color_grade_preset = 'moody_lounge' if mood == 'dark_luxury' else 'clean_commercial'
        border_radius, glass_blur = 10, 18
        signature_macros = ['depth_hook_title', 'hairline_frame', 'glass_stat_card', 'lower_third']
    elif archetype == 'glass-clarity':
        font_chains = {
            'display': ['29LT Bukra', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Almarai', 'Noto Sans Arabic', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['29LT Bukra', 'Alexandria', 'Almarai', 'Hacen Beirut'],
            'latin': ['Poppins', 'Montserrat', 'Alexandria'],
        }
        caption_theme = 'frosted_pill'
        surface_mode = 'frosted_glass'
        color_grade_preset = 'crisp_tech' if color_temp == 'cool' else 'clean_commercial'
        border_radius, glass_blur = 20, 20
        signature_macros = ['glass_stat_card', 'rtl_checklist', 'stack_tags', 'pip_mode']
    elif archetype == 'podcast-rhythm':
        font_chains = {
            'display': ['Alexandria', 'Cairo', 'Noto Kufi Arabic', 'Hacen Beirut'],
            'caption': ['Noto Sans Arabic', 'Almarai', 'Cairo', 'Hacen Beirut'],
            'emphasis': ['Kufam', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Poppins', 'Montserrat', 'Alexandria'],
        }
        caption_theme = 'two_tone_stack'
        surface_mode = 'warm_card_and_pill'
        color_grade_preset = 'podcast_amber'
        border_radius, glass_blur = 16, 14
        signature_macros = ['depth_hook_title', 'camera_punch_in', 'lower_third', 'paper_quote']
    elif archetype == 'hairline-editorial':
        font_chains = {
            'display': ['Alexandria', 'Cairo', 'Noto Kufi Arabic', 'Hacen Beirut'],
            'caption': ['Noto Sans Arabic', 'Cairo', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Montserrat', 'Poppins'],
        }
        caption_theme = 'chest_whisper'
        surface_mode = 'hairline_geometric'
        color_grade_preset = 'clean_commercial' if color_temp == 'cool' else 'warm_editorial'
        border_radius, glass_blur = 8, 12
        signature_macros = ['hairline_frame', 'editorial_callout', 'depth_hook_title']
    elif archetype == 'tactile-story':
        font_chains = {
            'display': ['Rakkas', 'Hacen Beirut', 'Cairo', 'Alexandria'],
            'caption': ['Almarai', 'Cairo', 'Noto Sans Arabic', 'Hacen Beirut'],
            'emphasis': ['Cairo', 'Alexandria', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Poppins', 'Montserrat'],
        }
        caption_theme = 'one_loud_word'
        surface_mode = 'tactile_paper'
        color_grade_preset = 'tactile_warm'
        border_radius, glass_blur = 14, 10
        signature_macros = ['paper_quote', 'editorial_callout', 'stack_tags']
    elif archetype == 'editorial-spotlight':
        font_chains = {
            'display': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'caption': ['Cairo', 'Noto Sans Arabic', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Montserrat', 'Poppins'],
        }
        caption_theme = 'chest_whisper'
        surface_mode = 'hairline_editorial'
        color_grade_preset = 'warm_editorial'
        border_radius, glass_blur = 12, 14
        signature_macros = ['editorial_callout', 'depth_hook_title', 'paper_quote']
    else:  # studio-wall-depth
        font_chains = {
            'display': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Alexandria', 'Noto Sans Arabic', 'Almarai', 'Hacen Beirut'],
            'emphasis': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Montserrat', 'Poppins', 'Alexandria'],
        }
        caption_theme = 'one_loud_word'
        surface_mode = 'clean_translucent'
        color_grade_preset = 'moody_lounge' if mood == 'dark_luxury' else 'natural'
        border_radius, glass_blur = 18, 16
        signature_macros = ['depth_hook_title', 'camera_punch_in', 'glass_stat_card']

    # Camera & transition tuning from measured motion, pacing, and beat sync
    cut_sync = str(audio.get('cut_sync_mode') or 'speech_clause_synced')
    sfx_found = [
        str(e.get('preset') or e.get('cue') or '')
        for e in (audio.get('sfx_events') or [])
        if isinstance(e, dict)
    ]
    has_kinetic_sfx = any(p in ('whoosh_soft', 'thump_soft', 'riser_soft', 'pop_subtle') for p in sfx_found)

    if archetype == 'realestate-speedramp' or (pacing_profile == 'high_energy' and motion_profile == 'kinetic_snappy'):
        spring_preset = 'kinetic_pop'
        enter_ms, exit_ms = 195, 110
        directional_blur = True
        default_camera = {'mode': 'pushIn', 'scale': 1.07, 'anchorX': 50.0, 'anchorY': 40.0, 'driftAmp': 0.15, 'driftHz': 0.32}
        default_transition = {'type': 'whipLeft', 'duration': 0.22, 'sfx': 'whoosh_soft'}
    elif archetype == 'walktalk-gold-depth':
        spring_preset = 'snappy_card'
        enter_ms, exit_ms = 230, 120
        directional_blur = True
        default_camera = {'mode': 'pullOut', 'scale': 1.05, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.25, 'driftHz': 0.26}
        default_transition = {'type': 'lightLeak', 'duration': 0.28, 'sfx': 'whoosh_soft'}
    elif archetype == 'luxury-serif-authority':
        spring_preset = 'editorial_settle'
        enter_ms, exit_ms = 260, 140
        directional_blur = False
        default_camera = {'mode': 'pullOut', 'scale': 1.04, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.18, 'driftHz': 0.24}
        default_transition = {'type': 'rackFocus', 'duration': 0.30, 'sfx': 'whoosh_soft'}
    elif motion_profile == 'kinetic_snappy':
        spring_preset = 'kinetic_pop'
        enter_ms, exit_ms = 200, 110
        directional_blur = True
        default_camera = {'mode': 'punchIn', 'scale': 1.08, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.16, 'driftHz': 0.34}
        default_transition = {'type': 'whipLeft', 'duration': 0.22, 'sfx': 'whoosh_soft'}
    elif motion_profile == 'punch_in':
        spring_preset = 'snappy_card'
        enter_ms, exit_ms = 225, 125
        directional_blur = pacing_profile == 'high_energy'
        default_camera = {'mode': 'pushIn', 'scale': 1.05, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.20, 'driftHz': 0.28}
        default_transition = {'type': 'lightLeak' if color_temp == 'warm' else 'rackFocus', 'duration': 0.28}
    else:
        spring_preset = 'editorial_settle'
        enter_ms, exit_ms = 260, 140
        directional_blur = False
        default_camera = {'mode': 'handheld', 'scale': 1.03, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.28, 'driftHz': 0.25}
        default_transition = {'type': 'rackFocus' if mood == 'dark_luxury' else 'cut', 'duration': 0.30 if mood == 'dark_luxury' else 0.0}

    # Film finish tuned to mood
    if mood == 'dark_luxury':
        grain_op, halation_op, vig = 0.16, 0.20, 0.25
    elif mood == 'warm_editorial':
        grain_op, halation_op, vig = 0.14, 0.17, 0.18
    else:
        grain_op, halation_op, vig = 0.10, 0.10, 0.14

    # Pacing guardrails adapted to measured ASL while staying strictly within Sadeq Studio bounds
    if pacing_profile == 'high_energy':
        pacing_guardrails = {
            'min_gap_between_cards_sec': 2.5,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 2.2,
            'max_zoom_punches_per_15s': 3 if archetype == 'realestate-speedramp' else 2,
            'silence_clamp_ms': [180, 220],
            'default_jcut_ms': 180,
            'default_punch_in_scale': 1.13,
        }
    elif pacing_profile == 'editorial':
        pacing_guardrails = {
            'min_gap_between_cards_sec': 3.0,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 2.6,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [185, 230],
            'default_jcut_ms': 200,
            'default_punch_in_scale': 1.10,
        }
    else:
        pacing_guardrails = {
            'min_gap_between_cards_sec': 3.5,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 3.0,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [195, 240],
            'default_jcut_ms': 220,
            'default_punch_in_scale': 1.09,
        }

    # Loudness & SFX mix tuned from Layer 4
    measured_lufs = audio.get('integrated_lufs')
    target_lufs = -14.0
    if isinstance(measured_lufs, (int, float)) and math.isfinite(measured_lufs):
        target_lufs = round(max(-16.0, min(-13.0, float(measured_lufs))), 1)
    velocity_sfx = bool(
        pacing_profile == 'high_energy'
        or motion_profile == 'kinetic_snappy'
        or cut_sync == 'beat_synced'
        or has_kinetic_sfx
    )

    surf_rgb = color['dominant_surface_rgb']
    tint_r = max(10, min(42, int(round(surf_rgb[0] * 0.24))))
    tint_g = max(10, min(42, int(round(surf_rgb[1] * 0.24))))
    tint_b = max(10, min(42, int(round(surf_rgb[2] * 0.24))))
    surface_tint = f'rgba({tint_r},{tint_g},{tint_b},0.58)'

    extracted_palette = {
        'brand_primary': color['dominant_surface_hex'],
        'primary_accent': color['accent_hex'],
        'ink': '#F5F3EE',
        'surface': surface_tint,
        'p5_hex': color['p5_hex'],
        'p95_hex': color['p95_hex'],
    }

    extracted_metrics = {
        'ref_id': ref_id,
        'archetype': archetype,
        'archetype_confidence': archetype_info['confidence'],
        'video': video_meta,
        'cuts_count': pacing['cuts_count'],
        'cuts_per_10s': pacing['cuts_per_10s'],
        'asl_sec': pacing['asl_sec'],
        'median_shot_sec': pacing['median_shot_sec'],
        'hook_asl_sec': pacing['hook_asl_sec'],
        'climax_min_shot_sec': pacing['climax_min_shot_sec'],
        'pacing_profile': pacing_profile,
        'in_shot_motion_energy': pacing['in_shot_motion_energy'],
        'motion_profile': motion_profile,
        'mood': mood,
        'color_temp': color_temp,
        'p5_hex': color['p5_hex'],
        'p95_hex': color['p95_hex'],
        'accent_hex': color['accent_hex'],
        'headroom_calmness_score': color['headroom_calmness_score'],
        'depth_canvas_suitable': color['depth_canvas_suitable'],
        'ocr_primary_script': ocr.get('primary_script', 'none'),
        'ocr_dominant_zone': ocr.get('dominant_caption_zone', 'none'),
        'ocr_hero_contrast': bool(ocr.get('has_hero_scale_contrast', False)),
        'audio_lufs': audio.get('integrated_lufs'),
        'audio_bpm': audio.get('bpm'),
        'beat_sync_ratio': audio.get('beat_sync_ratio', 0.0),
        'cut_sync_mode': cut_sync,
        'has_music_bed': bool(audio.get('has_music_bed', False)),
        'music_energy_profile': audio.get('music_energy_profile', 'ambient_minimal'),
        'sfx_count': len(audio.get('sfx_events') or []),
        'speech_rate_wps': speech.get('speaking_rate_wps', 0.0),
        'speech_language': speech.get('language'),
    }

    summary_ar = (
        f"ستايل مستخلص من مرجع ({_ARCHETYPE_LABELS_AR.get(archetype, archetype)}) — "
        f"متوسط اللقطة {pacing['asl_sec']:.2f}ث، مزاج {mood}، وكابشن {caption_theme}."
    )
    summary_en = (
        f"Reference gateway style ({archetype}) — ASL {pacing['asl_sec']:.2f}s, "
        f"{mood} ({color_temp}) grade, {cut_sync} rhythm, {caption_theme} captions."
    )

    return {
        'id': pack_id,
        'version': '1.0',
        'origin': 'reference_gateway',
        'name_ar': name_ar,
        'name_en': name_en,
        'summary_ar': summary_ar,
        'summary_en': summary_en,
        'best_for': ['reference_gateway', archetype, pacing_profile, mood],
        'signature_macros': signature_macros,
        'font_chains': font_chains,
        'typography': {
            'arabic_optical_scale': 1.10,
            'line_height': 1.42,
            'whole_word_only': True,
            'isolation': True,
            'bidi_isolation': True,
            'tabular_nums': True,
            'display_weight': 900 if archetype in ('realestate-speedramp', 'walktalk-gold-depth') else 800,
            'caption_weight': 300 if caption_theme == 'chest_whisper' else 400,
            'emphasis_weight': 800,
            'display_size': 124 if depth_enabled else 108,
            'caption_size': 52 if caption_theme == 'chest_whisper' else 54,
            'kashida_head_gap': depth_enabled,
        },
        'captions': {
            'theme': caption_theme,
            'max_words_per_chunk': 3,
            'safe_y_pct': 64.0 if caption_theme == 'chest_whisper' else 63.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 74.0 if caption_theme == 'chest_whisper' else 76.0,
            'accent_bg': 'transparent' if caption_theme == 'chest_whisper' else surface_tint,
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': surface_mode,
            'tint': surface_tint,
            'border_hairline': 'rgba(245,243,238,0.26)' if mood != 'clean_commercial' else 'rgba(255,255,255,0.22)',
            'border_radius': border_radius,
            'glass_blur_px': glass_blur,
            'shadow': 'physical_paper' if archetype == 'tactile-story' else 'soft_ambient',
            'depth_behind_subject': depth_enabled,
            'head_gap_kashida': depth_enabled,
        },
        'motion': {
            'spring_preset': spring_preset,
            'enter_ms': enter_ms,
            'exit_ms': exit_ms,
            'directional_blur': directional_blur,
            'default_camera': default_camera,
            'default_transition': default_transition,
        },
        'pacing_guardrails': pacing_guardrails,
        'color_grade': {
            'preset': color_grade_preset,
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': grain_op,
            'halationOpacity': halation_op,
            'vignetteStrength': vig,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.30,
        },
        'audio_mix': {
            'sfx_kit': 'clean_tactile' if velocity_sfx else 'organic_minimal',
            'velocity_sfx': velocity_sfx,
            'sfx_headroom_db': -19.5 if velocity_sfx else -21.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -15.0 if audio.get('has_music_bed') else -16.5,
            'music_duck_db': -16.5,
            'target_lufs': target_lufs,
        },
        'respect_brand_memory': bool(respect_brand_memory),
        'extracted_palette': extracted_palette,
        'extracted_metrics': extracted_metrics,
        'contact_sheet_path': str(contact_sheet_path),
        'source_info': {
            'ref_id': ref_id,
            'platform': resolved_source.get('platform'),
            'title': resolved_source.get('title'),
            'author': resolved_source.get('author'),
            'duration': video_meta['duration'],
            'width': video_meta['width'],
            'height': video_meta['height'],
            'fps': video_meta['fps'],
        },
    }


# ---------------------------------------------------------------------------
# Layer 7: Actionable Clone Blueprint + Iraqi/Arabic Forensic Summary
# ---------------------------------------------------------------------------

def _build_clone_blueprint(
    *,
    draft_pack: dict[str, Any],
    saved_pack_id: str | None,
    fallback_builtin_pack: str,
    video_meta: dict[str, Any],
    pacing: dict[str, Any],
    color: dict[str, Any],
    ocr: dict[str, Any],
    audio: dict[str, Any],
    speech: dict[str, Any],
    archetype_info: dict[str, Any],
) -> dict[str, Any]:
    archetype = archetype_info['archetype']
    motion = draft_pack['motion']
    primary_tr = motion['default_transition']['type']
    if primary_tr == 'whipLeft':
        secondary_tr = 'lightLeak' if color['color_temp'] == 'warm' else 'rackFocus'
        outro_tr = 'lightLeak'
    elif primary_tr == 'lightLeak':
        secondary_tr = 'whipLeft'
        outro_tr = 'lightLeak'
    elif primary_tr == 'rackFocus':
        secondary_tr = 'dissolve'
        outro_tr = 'dissolve'
    else:
        secondary_tr = 'rackFocus' if color['mood'] == 'dark_luxury' else 'dissolve'
        outro_tr = 'dissolve'

    sfx_events = audio.get('sfx_events') or []
    observed_sfx = list(dict.fromkeys(
        str(e.get('preset') or e.get('cue') or '') for e in sfx_events
        if isinstance(e, dict)
        and str(e.get('preset') or e.get('cue') or '') in tv2.SFX_PRESETS
        and str(e.get('preset') or e.get('cue') or '') != 'none'
    ))
    if not observed_sfx:
        if pacing['pacing_profile'] == 'high_energy':
            observed_sfx = ['whoosh_soft', 'thump_soft', 'riser_soft']
        elif archetype == 'glass-clarity':
            observed_sfx = ['tick_muted', 'pop_subtle', 'whoosh_soft']
        else:
            observed_sfx = ['whoosh_soft', 'tick_muted']

    if len(sfx_events) >= 5 or draft_pack['audio_mix']['velocity_sfx']:
        sfx_cadence = 'high_kinetic'
    elif len(sfx_events) >= 2:
        sfx_cadence = 'accent_transitions'
    else:
        sfx_cadence = 'minimal_organic'

    depth_hook = bool(draft_pack['surface'].get('depth_behind_subject', False))
    filming_tips_ar: list[str] = []
    if depth_hook:
        filming_tips_ar.append(
            'اترك أعلى 35% من الكادر فاضي وبخلفية هادئة (جدار/سقف/سماء) حتى نضع عنوان العمق خلف المتحدث بوضوح.'
        )
    if archetype in ('walktalk-gold-depth', 'luxury-serif-authority'):
        filming_tips_ar.append(
            'صوّر بحركة جيمبل راجعة للخلف أثناء المشي والحوار، وحافظ على عين المتحدث بالثلث الأعلى من الكادر.'
        )
    elif archetype == 'realestate-speedramp':
        filming_tips_ar.append(
            f"صوّر لقطات قصيرة متحركة للأمام (Push-In) بمتوسط {max(1.2, min(2.2, pacing['asl_sec'])):.1f} ثانية لكل لقطة مع لقطات ذروة سريعة."
        )
    else:
        filming_tips_ar.append(
            f"التزم بإيقاع لقطات قريب من {pacing['asl_sec']:.1f} ثانية لكل لقطة وتثبيت جيد بالإضاءة."
        )

    if color['mood'] == 'dark_luxury':
        filming_tips_ar.append('اعتمد إضاءة جانبية درامية وخلفية داكنة متماسكة مع إبراز الوجه بإضاءة ناعمة (Key Light).')
    elif color['mood'] == 'warm_editorial':
        filming_tips_ar.append('اعتمد إضاءة دافئة طبيعية أو توازن أبيض دافئ قريب من لون الجلد بدون فلاتر مبالغ فيها.')
    else:
        filming_tips_ar.append('حافظ على إضاءة تجارية نظيفة ومتوازنة ووايت بالانس محايد حتى تبرز البطاقات الزجاجية.')

    if audio.get('cut_sync_mode') == 'beat_synced' and audio.get('bpm'):
        filming_tips_ar.append(
            f"اربط قطوعات اللقطات على إيقاع موسيقى قريب من {audio['bpm']:.0f} BPM مع ترك 70% قطوعات نظيفة و20% انتقالات سريعة و10% ومضات ضوء."
        )
    else:
        filming_tips_ar.append(
            'اعتمد الجسور الصوتية J-Cut بمقدار ~200ms بين اللقطات مع الحفاظ على أنفاس طبيعية (180–240ms) بدون قص آلي حاد.'
        )

    return {
        'archetype': archetype,
        'archetype_label_ar': archetype_info['label_ar'],
        'style_pack': saved_pack_id or fallback_builtin_pack,
        'fallback_builtin_pack': fallback_builtin_pack,
        'caption_theme': draft_pack['captions']['theme'],
        'caption_safe_y_pct': draft_pack['captions']['safe_y_pct'],
        'camera_mode': motion['default_camera']['mode'],
        'camera_scale': motion['default_camera']['scale'],
        'transition_mix': {
            'primary': primary_tr,
            'secondary': secondary_tr,
            'outro': outro_tr,
            'ratios': {'clean_cut': 0.70, 'kinetic_or_optical': 0.20, 'accent_bridge': 0.10},
            'types': list(dict.fromkeys(['cut', primary_tr, secondary_tr])),
        },
        'target_asl_sec': round(max(1.0, min(5.5, float(pacing['asl_sec']))), 2),
        'hook_target_asl_sec': round(max(0.8, min(4.5, float(pacing['hook_asl_sec']))), 2),
        'climax_target_shot_sec': round(max(0.35, min(2.5, float(pacing['climax_min_shot_sec']))), 2),
        'pacing_profile': pacing['pacing_profile'],
        'cut_sync_mode': audio.get('cut_sync_mode', 'speech_clause_synced'),
        'target_bpm': audio.get('bpm'),
        'j_cut_ms': draft_pack['pacing_guardrails']['default_jcut_ms'],
        'sfx_cadence': sfx_cadence,
        'sfx_presets': observed_sfx,
        'auto_velocity_sfx': bool(draft_pack['audio_mix']['velocity_sfx']),
        'depth_hook_enabled': depth_hook,
        'head_gap_kashida': bool(draft_pack['surface'].get('head_gap_kashida', False)),
        'preferred_macros': list(draft_pack['signature_macros']),
        'film_finish': copy.deepcopy(draft_pack['film_finish']),
        'color_grade_preset': draft_pack['color_grade']['preset'],
        'target_lufs': draft_pack['audio_mix']['target_lufs'],
        'has_music_bed': bool(audio.get('has_music_bed', False)),
        'music_energy_profile': audio.get('music_energy_profile', 'ambient_minimal'),
        'reference_aspect': video_meta['aspect'],
        'reference_fps_feel': video_meta['fps_feel'],
        'filming_tips_ar': filming_tips_ar,
    }


def _build_arabic_forensic_summary(
    *,
    name: str,
    video_meta: dict[str, Any],
    pacing: dict[str, Any],
    color: dict[str, Any],
    ocr: dict[str, Any],
    audio: dict[str, Any],
    speech: dict[str, Any],
    archetype_info: dict[str, Any],
    blueprint: dict[str, Any],
    saved_pack_id: str | None,
) -> str:
    lines: list[str] = []
    lines.append(f"تحليل الفيديو المرجعي: {name}")
    lines.append(
        f"• النمط المصنّف: {archetype_info['label_ar']} ({archetype_info['archetype']} · ثقة {int(round(archetype_info['confidence'] * 100))}%)."
    )
    lines.append(
        f"• المواصفات والإيقاع: المدة {video_meta['duration']:.1f}ث بدقة {video_meta['width']}×{video_meta['height']} ({video_meta['aspect']} · {video_meta['fps_feel']})، "
        f"{pacing['cuts_count']} قطع ({pacing['cuts_per_10s']:.1f} قطع/10ث)، متوسط اللقطة {pacing['asl_sec']:.2f}ث، "
        f"إيقاع أول 6 ثواني {pacing['hook_asl_sec']:.2f}ث، وأقصر لقطة {pacing['climax_min_shot_sec']:.2f}ث (حركة {pacing['motion_profile']})."
    )
    headroom_ar = (
        'مناسبة جداً لعنوان العمق خلف المتحدث'
        if color.get('depth_canvas_suitable')
        else 'مزدحمة نسبياً (يفضل عنوان أمامي أو إطار خفيف)'
    )
    lines.append(
        f"• الألوان والجو العام: مزاج {color['mood']} وحرارة لونية {color['color_temp']} "
        f"(السطح {color['dominant_surface_hex']}، الإبراز {color['accent_hex']}، الظل {color['p5_hex']}، الإضاءة {color['p95_hex']})، "
        f"ومساحة أعلى 35% {headroom_ar} (درجة هدوء {color['headroom_calmness_score']:.2f})."
    )

    if ocr.get('available') and ocr.get('detected_texts'):
        lines.append(
            f"• النصوص الظاهرة على الشاشة (OCR): رُصد {len(ocr['detected_texts'])} نصاً "
            f"(لغة {ocr['primary_script']}، المنطقة الغالبة {ocr['dominant_caption_zone']}، "
            f"كثافة النص {int(round(float(ocr.get('text_density_ratio', 0.0)) * 100))}%، "
            f"تباين حجم العنوان الرئيسي: {'نعم' if ocr.get('has_hero_scale_contrast') else 'لا'})."
        )
    elif ocr.get('available'):
        lines.append('• النصوص الظاهرة على الشاشة (OCR): لم تُرصد نصوص مكتوبة واضحة على اللقطات.')
    else:
        lines.append(f"• النصوص الظاهرة على الشاشة: غير متاح حالياً ({ocr.get('reason') or 'تم التخطي'}).")

    if audio.get('has_audio'):
        bpm_str = f"{audio['bpm']:.0f} BPM" if audio.get('bpm') else 'بدون BPM ثابت'
        lufs_str = f"{audio['integrated_lufs']:.1f} LUFS" if audio.get('integrated_lufs') is not None else 'غير مقاس'
        sfx_types = ', '.join(blueprint['sfx_presets'][:4])
        lines.append(
            f"• الصوت والموسيقى والـ SFX: العلو {lufs_str}، الإيقاع {bpm_str}، "
            f"تزامن القطوعات {int(round(float(audio.get('beat_sync_ratio', 0.0)) * 100))}% ({audio.get('cut_sync_mode')})، "
            f"خلفية موسيقية: {'نعم' if audio.get('has_music_bed') else 'لا'} ({audio.get('music_energy_profile')})، "
            f"ومؤثرات مرصودة ({len(audio.get('sfx_events') or [])}): {sfx_types}."
        )
    else:
        lines.append('• الصوت والموسيقى: الفيديو المرجعي بدون مسار صوتي.')

    if speech.get('available') and speech.get('has_speech'):
        lines.append(
            f"• الكلام والنبرة: لغة {speech.get('language') or 'غير محددة'}، "
            f"{speech['word_count']} كلمة بسرعة {speech['speaking_rate_wps']:.1f} كلمة/ثانية "
            '(لتحليل الإيقاع فقط — لا ننسخ كلام المرجع أبداً لفيديوك).'
        )
    elif speech.get('available'):
        lines.append('• الكلام والنبرة: لم يُرصد كلام واضح في المرجع (اعتماد بصري/موسيقي).')
    else:
        lines.append('• الكلام والنبرة: لم يُشغّل التفريغ الصوتي لهذه الجولة (يمكن تفعيله بـ run_asr=True).')

    pack_note = f"تم حفظ الـ Style Pack باسم {saved_pack_id}" if saved_pack_id else f"يُنصح بـ {blueprint['style_pack']}"
    lines.append(
        f"• خطة التطبيق على لقطاتك الحقيقية: {pack_note} مع كابشن {blueprint['caption_theme']} بمنطقة الصدر الآمنة، "
        f"حركة كاميرا {blueprint['camera_mode']}، انتقال أساسي {blueprint['transition_mix']['primary']}، "
        'مع الالتزام التام بألوان براند مشروعك وكلامك ولقطاتك الحقيقية فقط.'
    )
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# Main 7-Layer Parallel Pipeline
# ---------------------------------------------------------------------------

def analyze_reference(
    source: str | Path | dict[str, Any],
    data_dir: str | Path,
    name: str | None = None,
    pack_id: str | None = None,
    run_ocr: bool = True,
    run_audio_dsp: bool = True,
    run_asr: bool = True,
    save_style_pack: bool = True,
    respect_brand_memory: bool = True,
    keep_video: bool = False,
    progress_cb: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Run the fast parallel 7-layer forensic reference pipeline and save a reusable Style Pack."""
    t_start = time.perf_counter()
    if not data_dir:
        raise ValueError('data_dir is required')
    data_root = Path(data_dir).expanduser()

    if isinstance(pack_id, str) and pack_id.strip() in style_packs.BUILTIN_STYLE_PACK_IDS:
        raise ValueError(f'Cannot overwrite built-in style pack {pack_id.strip()!r}')

    source_seed = str(source.get('path') if isinstance(source, dict) else source)
    ref_id = _sanitize_slug(pack_id or name, fallback_seed=f'{source_seed}|{time.time_ns()}')
    _emit_progress(progress_cb, 'resolve', 5.0, 'جارٍ التحقق من الرابط أو الملف المرجعي...')

    resolved = resolve_reference_source(source, data_root, slug=ref_id)
    work_dir = Path(resolved['work_dir'])
    work_dir.mkdir(parents=True, exist_ok=True)
    video_path = Path(resolved['video_path'])

    clean_name = (str(name).strip() if isinstance(name, str) and name.strip() else '') or str(resolved.get('title') or ref_id)

    try:
        # Layer 1a: Fast ffprobe
        _emit_progress(progress_cb, 'probe', 12.0, 'فحص أبعاد ومدّة ومعدل إطارات المرجع...')
        raw_probe = style_extractor._probe_video(video_path)
        video_meta = {
            **raw_probe,
            'aspect': _classify_aspect(raw_probe['width'], raw_probe['height']),
            'fps_feel': _fps_feel_label(raw_probe['fps']),
        }

        # Wave 1 (parallel): Scene cut detection + Hook strip extraction + optional ASR
        _emit_progress(progress_cb, 'forensics_wave1', 25.0, 'تحليل القطوعات وشريط الهوك (0-6ث) بالتوازي...')
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            cuts_fut = pool.submit(
                style_extractor._detect_scene_cuts,
                video_path,
                video_meta['duration'],
                12.0,
            )
            hook_fut = pool.submit(
                _extract_hook_strip_frames,
                video_path,
                video_meta['duration'],
                video_meta['width'],
                video_meta['height'],
            )
            asr_fut = pool.submit(
                _run_speech_layer,
                video_path,
                bool(video_meta['has_audio']),
                work_dir,
                data_root,
                run_asr=run_asr,
            )

            cut_metrics = cuts_fut.result()
            hook_frames = hook_fut.result()
            cut_timestamps = list(cut_metrics.get('cuts_timestamps') or [])

            # Wave 2 (parallel): Contact+motion frames AND Audio DSP (with cut_timestamps!)
            _emit_progress(progress_cb, 'forensics_wave2', 52.0, 'استخراج اللقطات وتحليل الألوان والصوت والإيقاع...')
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as wave2_pool:
                frames_fut = wave2_pool.submit(
                    _extract_contact_and_motion_frames,
                    video_path,
                    video_meta,
                    cut_timestamps,
                )
                audio_fut = wave2_pool.submit(
                    _run_audio_layer,
                    video_path,
                    cut_timestamps,
                    bool(video_meta['has_audio']),
                    data_root,
                    run_audio_dsp=run_audio_dsp,
                )
                contact_frames, motion_pairs = frames_fut.result()
                audio_result = audio_fut.result()

            # Compute color, headroom, motion & pacing metrics
            all_color_imgs = [img for _, img in contact_frames]
            if hook_frames:
                all_color_imgs = [img for _, img in hook_frames[:4]] + all_color_imgs
            color_metrics = _analyze_color_and_headroom(all_color_imgs)
            motion_metrics = style_extractor._measure_motion_energy(motion_pairs)
            pacing_metrics = _compute_pacing_summary(cut_metrics, video_meta['duration'], motion_metrics)

            # Wave 3 (parallel): Vision OCR + hook_strip.png + contact_sheet.png
            _emit_progress(progress_cb, 'forensics_wave3', 76.0, 'قراءة النصوص الظاهرة (OCR) وتجهيز لوحات المرجع البصرية...')
            hook_strip_path = work_dir / 'hook_strip.png'
            contact_sheet_path = work_dir / 'contact_sheet.png'
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as wave3_pool:
                ocr_fut = wave3_pool.submit(
                    _run_ocr_layer,
                    contact_frames,
                    hook_frames,
                    work_dir,
                    data_root,
                    run_ocr=run_ocr,
                )
                hook_png_fut = wave3_pool.submit(
                    _render_hook_strip,
                    hook_frames,
                    hook_strip_path,
                    title=clean_name,
                    ref_id=ref_id,
                    video_meta=video_meta,
                    pacing=pacing_metrics,
                )
                contact_png_fut = wave3_pool.submit(
                    _render_contact_sheet,
                    contact_frames,
                    contact_sheet_path,
                    title=clean_name,
                    ref_id=ref_id,
                    video_meta=video_meta,
                    pacing=pacing_metrics,
                    color=color_metrics,
                )
                ocr_result = ocr_fut.result()
                hook_png_fut.result()
                contact_png_fut.result()

            # Collect ASR result from Wave 1
            speech_result = asr_fut.result()

        # Layer 6: Archetype classification & Custom Style Pack synthesis
        _emit_progress(progress_cb, 'synthesize', 90.0, 'تصنيف النمط وبناء الـ Style Pack وخطة التطبيق...')
        archetype_info = _classify_archetype(
            video_meta,
            pacing_metrics,
            color_metrics,
            ocr_result,
            audio_result,
            speech_result,
        )

        resolved_pack_id = style_packs.sanitize_custom_pack_id(pack_id, fallback_name=clean_name)
        draft_pack = _synthesize_gateway_style_pack(
            pack_id=resolved_pack_id,
            name=clean_name,
            ref_id=ref_id,
            resolved_source=resolved,
            video_meta=video_meta,
            pacing=pacing_metrics,
            color=color_metrics,
            ocr=ocr_result,
            audio=audio_result,
            speech=speech_result,
            archetype_info=archetype_info,
            contact_sheet_path=contact_sheet_path,
            respect_brand_memory=respect_brand_memory,
        )

        saved_pack_info: dict[str, Any] | None = None
        saved_pack_id: str | None = None
        if save_style_pack:
            saved_raw = style_packs.save_custom_style_pack(data_root, draft_pack)
            saved_pack_id = saved_raw['id']
            resolved_pack = style_packs.get_style_pack(saved_pack_id, data_dir=data_root)
            pack_path = style_packs.custom_style_packs_dir(data_root) / f'{saved_pack_id}.json'
            saved_pack_info = {
                'id': saved_pack_id,
                'origin': saved_raw.get('origin', 'reference_gateway'),
                'name_ar': saved_raw['name_ar'],
                'name_en': saved_raw['name_en'],
                'respect_brand_memory': bool(saved_raw.get('respect_brand_memory', True)),
                'pack_path': str(pack_path),
                'resolved_fonts': resolved_pack.get('resolved_fonts'),
                'captions': resolved_pack.get('captions'),
                'motion': resolved_pack.get('motion'),
            }

        fallback_builtin = _resolve_fallback_builtin_pack(archetype_info['archetype'], data_dir=data_root)

        # Layer 7: Clone blueprint + Arabic forensic summary
        clone_blueprint = _build_clone_blueprint(
            draft_pack=draft_pack,
            saved_pack_id=saved_pack_id,
            fallback_builtin_pack=fallback_builtin,
            video_meta=video_meta,
            pacing=pacing_metrics,
            color=color_metrics,
            ocr=ocr_result,
            audio=audio_result,
            speech=speech_result,
            archetype_info=archetype_info,
        )
        summary_ar = _build_arabic_forensic_summary(
            name=clean_name,
            video_meta=video_meta,
            pacing=pacing_metrics,
            color=color_metrics,
            ocr=ocr_result,
            audio=audio_result,
            speech=speech_result,
            archetype_info=archetype_info,
            blueprint=clone_blueprint,
            saved_pack_id=saved_pack_id,
        )

        elapsed_sec = round(time.perf_counter() - t_start, 3)
        analysis_path = work_dir / 'analysis.json'
        kept_video_path: str | None = (
            str(video_path)
            if (not resolved['downloaded'] or keep_video)
            else None
        )

        report: dict[str, Any] = {
            'schema_version': SCHEMA_VERSION,
            'ref_id': ref_id,
            'name': clean_name,
            'created_at': _now_iso(),
            'elapsed_sec': elapsed_sec,
            'source': {
                'kind': resolved['source_kind'],
                'platform': resolved['platform'],
                'original': resolved['original_source'],
                'canonical_url': resolved.get('canonical_url'),
                'title': resolved.get('title'),
                'author': resolved.get('author'),
                'downloaded': bool(resolved['downloaded']),
                'kept_video_path': kept_video_path,
            },
            'video': video_meta,
            'pacing': pacing_metrics,
            'color': color_metrics,
            'visuals': {
                'hook_strip_path': str(hook_strip_path),
                'contact_sheet_path': str(contact_sheet_path),
                'hook_frame_count': len(hook_frames),
                'contact_frame_count': len(contact_frames),
            },
            'ocr': ocr_result,
            'audio': audio_result,
            'speech': speech_result,
            'archetype': archetype_info,
            'saved_pack': saved_pack_info,
            'clone_blueprint': clone_blueprint,
            'summary_ar': summary_ar,
            'analysis_path': str(analysis_path),
            # Direct top-level shortcuts for UI / API / tests
            'cuts_count': pacing_metrics['cuts_count'],
            'asl_sec': pacing_metrics['asl_sec'],
            'hook_strip_path': str(hook_strip_path),
            'contact_sheet_path': str(contact_sheet_path),
            'style_pack_id': saved_pack_id or fallback_builtin,
        }

        _atomic_write_json(analysis_path, report)
        _emit_progress(progress_cb, 'done', 100.0, 'اكتمل تحليل الفيديو المرجعي بنجاح.')
        return report
    finally:
        # Clean up downloaded temporary video when keep_video=False; NEVER touch local user files!
        if resolved.get('downloaded') and resolved.get('cleanup_video') and not keep_video:
            try:
                if video_path.exists() and work_dir.resolve() in video_path.resolve().parents:
                    video_path.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# History Helpers
# ---------------------------------------------------------------------------

def load_reference_analysis(data_dir: str | Path, ref_id: str) -> dict[str, Any]:
    """Load a persisted reference forensic analysis JSON by `ref_id`."""
    if not data_dir:
        raise ValueError('data_dir is required')
    if not isinstance(ref_id, str) or not _SAFE_REF_ID_RE.fullmatch(ref_id.strip()):
        raise ValueError(f'Invalid ref_id {ref_id!r}')
    clean_id = ref_id.strip()
    target = gateway_cache_dir(data_dir) / clean_id / 'analysis.json'
    if not target.is_file():
        raise FileNotFoundError(f'Reference analysis not found for ref_id={clean_id!r}')
    data = json.loads(target.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError(f'Corrupt reference analysis JSON for ref_id={clean_id!r}')
    return data


def list_reference_analyses(data_dir: str | Path) -> list[dict[str, Any]]:
    """List all saved reference analyses under `<data_dir>/.render-cache/reference-gateway/`, newest first."""
    if not data_dir:
        return []
    root = gateway_cache_dir(data_dir)
    if not root.is_dir():
        return []

    rows: list[dict[str, Any]] = []
    try:
        entries = list(root.iterdir())
    except OSError:
        return []

    for sub in entries:
        if not sub.is_dir() or sub.name.startswith('.'):
            continue
        analysis_file = sub / 'analysis.json'
        if not analysis_file.is_file():
            continue
        try:
            data = json.loads(analysis_file.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                continue
        except (OSError, ValueError, json.JSONDecodeError):
            continue

        video = data.get('video') if isinstance(data.get('video'), dict) else {}
        pacing = data.get('pacing') if isinstance(data.get('pacing'), dict) else {}
        audio = data.get('audio') if isinstance(data.get('audio'), dict) else {}
        arch = data.get('archetype') if isinstance(data.get('archetype'), dict) else {}
        src = data.get('source') if isinstance(data.get('source'), dict) else {}
        visuals = data.get('visuals') if isinstance(data.get('visuals'), dict) else {}

        rows.append({
            'ref_id': str(data.get('ref_id') or sub.name),
            'name': str(data.get('name') or sub.name),
            'created_at': str(data.get('created_at') or ''),
            'platform': str(src.get('platform') or 'unknown'),
            'archetype': str(arch.get('archetype') or ''),
            'archetype_label_ar': str(arch.get('label_ar') or ''),
            'style_pack_id': str(data.get('style_pack_id') or (data.get('clone_blueprint') or {}).get('style_pack') or ''),
            'duration': video.get('duration'),
            'aspect': video.get('aspect'),
            'cuts_count': pacing.get('cuts_count', data.get('cuts_count')),
            'asl_sec': pacing.get('asl_sec', data.get('asl_sec')),
            'bpm': audio.get('bpm'),
            'hook_strip_path': visuals.get('hook_strip_path', data.get('hook_strip_path')),
            'contact_sheet_path': visuals.get('contact_sheet_path', data.get('contact_sheet_path')),
            'analysis_path': str(analysis_file),
            'summary_ar': str(data.get('summary_ar') or ''),
        })

    rows.sort(key=lambda r: (r['created_at'], r['ref_id']), reverse=True)
    return rows


# ---------------------------------------------------------------------------
# One-Click "Make One Like It" Compiler (`apply_reference_to_project`)
# ---------------------------------------------------------------------------

def _hydrate_project_asset_data(
    project: dict[str, Any],
    asset_ids: list[str],
    data_dir: Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """Collect user assets, aligned transcripts, and media analysis strictly from user's own project."""
    assets_list = project.get('assets') or []
    known: dict[str, dict[str, Any]] = {
        str(a['id']): a for a in assets_list if isinstance(a, dict) and a.get('id')
    }
    pid = str(project.get('id') or '').strip()

    selected_assets: dict[str, dict[str, Any]] = {}
    aligned_transcripts: dict[str, Any] = {}
    media_analysis: dict[str, Any] = {}

    for aid in asset_ids:
        if aid not in known:
            raise ValueError(f'Asset {aid!r} does not belong to project')
        asset = known[aid]
        selected_assets[aid] = asset

        # 1. Hydrate transcript from project.video_analyses[aid].transcript (including sidecars) or project.transcripts[aid]
        rec = (project.get('video_analyses') or {}).get(aid)
        transcript_obj: Any = None
        if isinstance(rec, dict):
            t_raw = rec.get('transcript')
            if isinstance(t_raw, dict) and t_raw.get('sidecar') and 'segments' not in t_raw and 'words' not in t_raw and pid:
                rel = str(t_raw.get('sidecar') or '')
                cand = data_dir / pid / rel
                if not cand.is_file():
                    cand = data_dir / pid / 'videos' / aid / 'transcript_cache.json'
                if cand.is_file():
                    try:
                        loaded = json.loads(cand.read_text(encoding='utf-8'))
                        if isinstance(loaded, dict):
                            t_raw = loaded
                    except (OSError, ValueError):
                        pass
            if t_raw is not None:
                transcript_obj = t_raw

            ma: dict[str, Any] = {}
            if isinstance(rec.get('analysis'), dict):
                ma.update(rec['analysis'])
            if isinstance(rec.get('visual_anchors'), dict):
                ma.update(rec['visual_anchors'])
            for direct_k in ('face_box', 'head_box', 'headBox'):
                if direct_k in rec:
                    ma[direct_k] = copy.deepcopy(rec[direct_k])
            if ma:
                media_analysis[aid] = ma

        if transcript_obj is None and isinstance(project.get('transcripts'), dict) and aid in project['transcripts']:
            transcript_obj = project['transcripts'][aid]
        if transcript_obj is not None:
            aligned_transcripts[aid] = transcript_obj

        if isinstance(project.get('media_analysis'), dict) and aid in project['media_analysis']:
            existing_ma = media_analysis.setdefault(aid, {})
            if isinstance(project['media_analysis'][aid], dict):
                existing_ma.update(project['media_analysis'][aid])

    return selected_assets, aligned_transcripts, media_analysis


def _resolve_asset_duration(
    asset: dict[str, Any],
    transcript_entry: Any,
) -> float:
    for cand in (
        asset.get('duration'),
        (asset.get('meta') or {}).get('duration') if isinstance(asset.get('meta'), dict) else None,
        transcript_entry.get('duration') if isinstance(transcript_entry, dict) else None,
    ):
        if isinstance(cand, (int, float)) and math.isfinite(cand) and cand > 0.05:
            return float(cand)

    # Probe local asset file read-only if it exists on disk
    path_str = asset.get('path')
    if isinstance(path_str, str) and path_str.strip() and Path(path_str).expanduser().is_file():
        try:
            meta = style_extractor._probe_video(Path(path_str).expanduser())
            if meta['duration'] > 0.05:
                return float(meta['duration'])
        except Exception:
            pass

    # Infer from aligned transcript words if provided (mock/unit test project)
    words = style_compiler._extract_transcript_words({'_': transcript_entry}, '_') if transcript_entry is not None else []
    if words:
        return round(max(float(w['end']) for w in words) + 0.35, 3)

    raise ValueError(
        f"Cannot determine duration for asset {asset.get('id')!r}; provide duration metadata or an existing local video file"
    )


def _extract_project_memory_context(project: dict[str, Any]) -> dict[str, Any]:
    """Build project_memory dict matching `server.py._style_memory(project)` for strict brand precedence."""
    if not isinstance(project, dict):
        return {}
    if project.get('id') and project.get('name'):
        ctx = pm.context(project)
    else:
        ctx = {
            'project_id': project.get('id', ''),
            'project_name': project.get('name', ''),
            'render_style': {
                k: (project.get('profile') or {}).get(k)
                for k in ('colors', 'font', 'pace', 'visual_rules')
            } if isinstance(project.get('profile'), dict) else {},
        }
    if isinstance(project.get('profile'), dict):
        ctx['profile'] = copy.deepcopy(project['profile'])
    if isinstance(project.get('project_memory'), dict):
        ctx['overrides'] = copy.deepcopy(project['project_memory'].get('overrides', {}))
    if isinstance(project.get('typography'), dict):
        ctx['typography'] = copy.deepcopy(project['typography'])
    for passthrough in ('brand_colors', 'colors', 'primary_accent', 'brand_primary', 'preferred_font', 'pin_font'):
        if passthrough in project:
            ctx[passthrough] = copy.deepcopy(project[passthrough])
    return ctx


def _split_clip_at_natural_pauses(
    asset_id: str,
    duration: float,
    words: list[dict[str, Any]],
    target_asl: float,
    max_segments: int = 3,
) -> list[tuple[float, float]]:
    """Split a long clip into pause-aligned segments approximating target_asl without mid-word cuts."""
    if duration < max(3.6, target_asl * 1.9) or max_segments <= 1:
        return [(0.0, round(duration, 4))]

    desired_n = min(max_segments, max(2, int(round(duration / max(1.4, target_asl)))))
    cut_points: list[float] = []
    for k in range(1, desired_n):
        ideal_t = duration * (k / float(desired_n))
        # Prefer natural inter-word pause closest to ideal_t
        best_t = ideal_t
        if len(words) >= 2:
            candidates: list[tuple[float, float]] = []
            for prev_w, nxt_w in zip(words, words[1:]):
                mid = 0.5 * (prev_w['end'] + nxt_w['start'])
                gap = max(0.0, nxt_w['start'] - prev_w['end'])
                if abs(mid - ideal_t) <= max(1.4, target_asl * 0.65):
                    # Reward longer pauses and closeness to ideal_t
                    score = abs(mid - ideal_t) - min(0.8, gap * 2.0)
                    candidates.append((score, mid))
            if candidates:
                best_t = min(candidates, key=lambda item: item[0])[1]
        if (best_t > 0.6) and (duration - best_t > 0.6):
            if not cut_points or (best_t - cut_points[-1]) >= 0.8:
                cut_points.append(round(best_t, 4))

    edges = [0.0] + cut_points + [round(duration, 4)]
    segments = [(a, b) for a, b in zip(edges, edges[1:]) if (b - a) >= 0.4]
    return segments or [(0.0, round(duration, 4))]


def _collect_grounded_user_emphasis_words(
    aligned_transcripts: dict[str, Any],
    asset_ids: list[str],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Extract emphasis words & numeric proof tokens strictly from the USER's own transcripts."""
    emphasis_words: list[str] = []
    all_words: list[dict[str, Any]] = []
    seen_norm: set[str] = set()

    for aid in asset_ids:
        entry = aligned_transcripts.get(aid)
        if isinstance(entry, dict):
            pros = entry.get('prosody')
            if isinstance(pros, dict):
                for ew in pros.get('emphasis_words') or []:
                    txt = str(ew.get('text') if isinstance(ew, dict) else ew).strip()
                    if txt and txt not in seen_norm:
                        seen_norm.add(txt)
                        emphasis_words.append(txt)

        words = style_compiler._extract_transcript_words(aligned_transcripts, aid)
        for w in words:
            all_words.append({**w, '_asset': aid})
            txt = w['text'].strip()
            score = float(w.get('emphasis_score', 0.0))
            if (score >= 0.68 or _NUMERIC_TOKEN_RE.fullmatch(txt)) and txt not in seen_norm:
                seen_norm.add(txt)
                emphasis_words.append(txt)

    return emphasis_words[:12], all_words


def _derive_grounded_hook_headline(
    custom_headline: str | None,
    user_words: list[dict[str, Any]],
    project: dict[str, Any],
) -> str | None:
    """Choose a hook headline grounded 100% in user input or the user's own transcript (NEVER reference text!)."""
    if isinstance(custom_headline, str) and custom_headline.strip():
        return custom_headline.strip()[:64]

    if user_words:
        # Take the first 2-4 words from the user's own opening spoken phrase (within first 3.5s)
        opening = [w['text'].strip() for w in user_words if w['start'] <= 3.5 and w['text'].strip()]
        if not opening:
            opening = [w['text'].strip() for w in user_words[:3] if w['text'].strip()]
        if opening:
            return ' '.join(opening[:3])[:48]

    proj_name = str(project.get('name') or '').strip()
    if proj_name:
        return proj_name[:48]
    return None


def apply_reference_to_project(
    ref_id_or_analysis: str | dict[str, Any],
    project: dict[str, Any],
    asset_ids: list[str],
    data_dir: str | Path,
    aspect: str = '9:16',
    existing_work: dict[str, Any] | None = None,
    custom_headline: str | None = None,
    custom_kicker: str | None = None,
) -> dict[str, Any]:
    """Compile a reference analysis's editing style onto a user project's OWN real footage & transcripts.

    Strictly grounded (AGENTS.md):
    - Uses ONLY the user's own `asset_ids` and their own aligned transcripts/prosody.
    - NEVER copies any speech, words, claims, or footage from the reference video.
    - Preserves `locked: true` layers, conflict tokens, and project-memory brand colors!
    """
    if not data_dir:
        raise ValueError('data_dir is required')
    if not isinstance(project, dict):
        raise ValueError('project must be a dict')
    if not isinstance(asset_ids, list) or not asset_ids:
        raise ValueError('asset_ids must be a non-empty list of project asset IDs')
    if aspect not in ('9:16', '16:9'):
        raise ValueError(f'Unsupported aspect {aspect!r}; expected "9:16" or "16:9"')

    data_root = Path(data_dir).expanduser()

    if isinstance(ref_id_or_analysis, str):
        analysis = load_reference_analysis(data_root, ref_id_or_analysis)
    elif isinstance(ref_id_or_analysis, dict):
        analysis = ref_id_or_analysis
    else:
        raise ValueError('ref_id_or_analysis must be a ref_id string or analysis dict')

    blueprint = analysis.get('clone_blueprint')
    if not isinstance(blueprint, dict):
        raise ValueError('Reference analysis is missing clone_blueprint')

    ref_id = str(analysis.get('ref_id') or 'reference')
    clean_asset_ids = [str(aid).strip() for aid in asset_ids if str(aid).strip()]
    if not clean_asset_ids:
        raise ValueError('asset_ids must contain at least one valid asset ID')

    selected_assets, aligned_transcripts, media_analysis = _hydrate_project_asset_data(
        project,
        clean_asset_ids,
        data_root,
    )

    # Resolve Style Pack (saved custom gateway pack if present, else fallback built-in)
    requested_pack_id = str(
        (analysis.get('saved_pack') or {}).get('id')
        or blueprint.get('style_pack')
        or blueprint.get('fallback_builtin_pack')
        or 'studio-wall-depth'
    )
    if style_packs.has_style_pack(requested_pack_id, data_dir=data_root):
        chosen_pack_id = requested_pack_id
    else:
        chosen_pack_id = _resolve_fallback_builtin_pack(
            str(blueprint.get('archetype') or 'studio-wall-depth'),
            data_dir=data_root,
        )

    proj_mem = _extract_project_memory_context(project)
    resolved_pack = style_packs.get_style_pack(chosen_pack_id, project_memory=proj_mem, data_dir=data_root)

    # Extract user's own emphasis words & transcript words (ZERO reference text!)
    user_emphasis_words, user_words = _collect_grounded_user_emphasis_words(
        aligned_transcripts,
        clean_asset_ids,
    )
    has_user_transcript = bool(user_words)

    target_asl = float(blueprint.get('target_asl_sec') or 2.4)
    j_cut_ms = float(blueprint.get('j_cut_ms') or resolved_pack['pacing_guardrails']['default_jcut_ms'])
    cam_mode = str(blueprint.get('camera_mode') or resolved_pack['motion']['default_camera']['mode'])
    if cam_mode not in tv2.CAMERA_MODES:
        cam_mode = 'pushIn'
    cam_scale = float(blueprint.get('camera_scale') or resolved_pack['motion']['default_camera']['scale'])

    tr_mix = blueprint.get('transition_mix') if isinstance(blueprint.get('transition_mix'), dict) else {}
    primary_tr = str(tr_mix.get('primary') or resolved_pack['motion']['default_transition']['type'])
    secondary_tr = str(tr_mix.get('secondary') or 'cut')
    if primary_tr not in tv2.TRANSITION_TYPES:
        primary_tr = 'cut'
    if secondary_tr not in tv2.TRANSITION_TYPES:
        secondary_tr = 'cut'

    # Build user timeline clips mirroring the reference's pacing, J-cuts, camera, and 70/20/10 transitions
    raw_segments: list[dict[str, Any]] = []
    for aid in clean_asset_ids:
        asset = selected_assets[aid]
        dur = _resolve_asset_duration(asset, aligned_transcripts.get(aid))
        asset_words = style_compiler._extract_transcript_words(aligned_transcripts, aid)
        # If single asset is long, split along natural speech pauses to achieve reference rhythm
        max_segs = 3 if len(clean_asset_ids) == 1 else (2 if dur > target_asl * 2.4 else 1)
        segs = _split_clip_at_natural_pauses(aid, dur, asset_words, target_asl, max_segments=max_segs)
        for s0, s1 in segs:
            raw_segments.append({
                'asset': aid,
                'start': s0,
                'end': s1,
                'has_words': bool(asset_words),
            })

    clips: list[dict[str, Any]] = []
    n_clips = len(raw_segments)
    total_est_dur = 0.0
    for idx, seg in enumerate(raw_segments):
        cid = f'c{idx + 1}'
        dur = max(0.1, seg['end'] - seg['start'])
        total_est_dur += dur

        # Apply 70/20/10 transition discipline across clip seams
        if idx == n_clips - 1:
            tr_out: dict[str, Any] = {'type': 'cut', 'duration': 0.0}
        elif idx == 0 and primary_tr != 'cut':
            tr_out = {'type': primary_tr, 'duration': 0.24 if 'whip' in primary_tr else 0.30}
            if primary_tr in ('whipLeft', 'whipRight', 'lightLeak'):
                tr_out['sfx'] = 'whoosh_soft'
        elif idx == n_clips - 2 and secondary_tr != 'cut' and n_clips >= 3:
            tr_out = {'type': secondary_tr, 'duration': 0.28}
        else:
            tr_out = {'type': 'cut', 'duration': 0.0}

        clip_cam = {
            'mode': cam_mode,
            'scale': round(max(1.0, min(1.25, cam_scale)), 4),
            'anchorX': 50.0,
            'anchorY': 38.0,
            'driftAmp': float(resolved_pack['motion']['default_camera'].get('driftAmp', 0.20)),
            'driftHz': float(resolved_pack['motion']['default_camera'].get('driftHz', 0.26)),
        }

        clip_item: dict[str, Any] = {
            'id': cid,
            'asset': seg['asset'],
            'start': round(seg['start'], 4),
            'end': round(seg['end'], 4),
            'role': 'a_roll',
            'camera': clip_cam,
            'transition_out': tr_out,
            'j_cut_ms': round(j_cut_ms, 1) if (idx > 0 and seg['has_words'] and j_cut_ms > 0) else 0.0,
            'tighten_silences': bool(seg['has_words']),
        }
        clips.append(clip_item)

    # Build grounded semantic beats using ONLY user's custom text / real transcript / project info
    beats: list[dict[str, Any]] = []
    headline_text = _derive_grounded_hook_headline(custom_headline, user_words, project)
    kicker_text = str(custom_kicker or '').strip()[:40]

    # 1. Behind-subject depth hook title (when reference uses upper-depth text & grounded headline exists)
    if blueprint.get('depth_hook_enabled') and headline_text:
        hook_dur = round(min(2.6, max(1.2, total_est_dur * 0.42)), 3)
        beats.append({
            'id': 'ref_depth_hook',
            'macro': 'depth_hook_title',
            'at_clip': clips[0]['id'],
            'offset': 0.15,
            'duration': hook_dur,
            'headline': headline_text,
            'kicker': kicker_text,
            'behind_subject': True,
            'head_gap': bool(blueprint.get('head_gap_kashida', False)),
            'sfx': 'riser_soft' if 'riser_soft' in (blueprint.get('sfx_presets') or []) else 'whoosh_soft',
        })
    elif headline_text and (
        bool(custom_headline and str(custom_headline).strip())
        or 'hairline_frame' in (blueprint.get('preferred_macros') or [])
        or 'editorial_callout' in (blueprint.get('preferred_macros') or [])
    ):
        card_dur = round(min(2.4, max(1.2, total_est_dur * 0.35)), 3)
        macro_name = 'hairline_frame' if 'hairline_frame' in (blueprint.get('preferred_macros') or []) else 'editorial_callout'
        beats.append({
            'id': 'ref_opening_card',
            'macro': macro_name,
            'at_clip': clips[0]['id'],
            'offset': 0.25,
            'duration': card_dur,
            'headline': headline_text,
            'title': headline_text,
            'kicker': kicker_text,
        })

    # 2. Grounded numeric proof card ONLY if the USER's own transcript spoke a real number/metric!
    numeric_word = next(
        (w for w in user_words if _NUMERIC_TOKEN_RE.fullmatch(w['text'].strip())),
        None,
    )
    if numeric_word is not None and total_est_dur >= 4.0:
        stat_at = round(max(0.6, min(total_est_dur - 1.5, float(numeric_word['start']))), 3)
        # Ensure clean spacing if an opening foreground card exists
        if not any(b['macro'] in style_compiler.FOREGROUND_CARD_MACROS and abs(stat_at - 0.25) < 3.0 for b in beats):
            # Build a short label strictly from the surrounding words spoken by the USER
            idx_n = user_words.index(numeric_word)
            ctx_words = [
                w['text'].strip()
                for w in user_words[max(0, idx_n - 1):min(len(user_words), idx_n + 2)]
                if w is not numeric_word
            ]
            beats.append({
                'id': 'ref_grounded_stat',
                'macro': 'glass_stat_card',
                'at': stat_at,
                'duration': round(min(2.4, max(1.2, total_est_dur - stat_at - 0.2)), 3),
                'value': numeric_word['text'].strip(),
                'label': ' '.join(ctx_words)[:36],
                'sfx': 'tick_muted',
            })

    # 3. Camera punch-in on user's strongest prosody peak (or second clip) when timeline >= 3.5s
    if total_est_dur >= 3.5:
        target_punch_clip = clips[min(1, len(clips) - 1)]['id']
        punch_beat: dict[str, Any] = {
            'id': 'ref_emphasis_punch',
            'macro': 'camera_punch_in',
            'at_clip': target_punch_clip,
            'mode': 'punchIn' if blueprint.get('pacing_profile') == 'high_energy' else 'pushIn',
            'scale': resolved_pack['pacing_guardrails']['default_punch_in_scale'],
            'duration': round(min(2.4, max(1.0, total_est_dur * 0.3)), 3),
        }
        if user_emphasis_words:
            punch_beat['anchor_word'] = user_emphasis_words[0]
            punch_beat['_fallback_at'] = round(total_est_dur * 0.45, 3)
        else:
            punch_beat['offset'] = 0.2
        beats.append(punch_beat)

    caption_theme = str(blueprint.get('caption_theme') or resolved_pack['captions']['theme'])
    if caption_theme not in tv2.CAPTION_THEMES:
        caption_theme = 'one_loud_word'

    edit_spec: dict[str, Any] = {
        'schema_version': style_compiler.EDIT_SPEC_VERSION,
        'style_pack': chosen_pack_id,
        'aspect': aspect,
        'renderer': 'hybrid',
        'auto_velocity_sfx': bool(blueprint.get('auto_velocity_sfx', False)),
        'clips': clips,
        'captions': {
            'enabled': has_user_transcript,
            'source': 'aligned_transcript' if has_user_transcript else 'none',
            'theme': caption_theme,
            'y': float(blueprint.get('caption_safe_y_pct') or resolved_pack['captions']['safe_y_pct']),
            'emphasis_words': user_emphasis_words,
        },
        'beats': beats,
    }

    compiled = style_compiler.compile_edit_spec(
        edit_spec,
        project_memory=proj_mem,
        aligned_transcripts=aligned_transcripts,
        media_analysis=media_analysis,
        existing_work=existing_work,
        data_dir=data_root,
    )

    # Ensure blueprint film_finish is applied cleanly and re-validated
    if isinstance(blueprint.get('film_finish'), dict) and isinstance(compiled.get('film_finish'), dict):
        saved_warnings = compiled.get('warnings', [])
        saved_compile_ms = compiled.get('compile_ms', 0.0)
        merged_finish = {**compiled['film_finish'], **copy.deepcopy(blueprint['film_finish'])}
        compiled['film_finish'] = merged_finish
        compiled = tv2.validate_work_v2(compiled)
        compiled['warnings'] = saved_warnings
        compiled['compile_ms'] = saved_compile_ms

    return {
        'ok': True,
        'ref_id': ref_id,
        'archetype': blueprint.get('archetype'),
        'style_pack': compiled['style_pack'],
        'aspect': compiled['ratio'],
        'edit_spec': edit_spec,
        'work': compiled,
        'warnings': compiled.get('warnings', []),
        'compile_ms': compiled.get('compile_ms', 0.0),
        'grounding': {
            'user_assets_used': clean_asset_ids,
            'reference_speech_copied': False,
            'reference_footage_copied': False,
            'brand_palette_source': resolved_pack['palette']['accent_source'],
            'captions_grounded_in_user_transcript': has_user_transcript,
        },
    }


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Fast 7-layer Reference Link Reverse-Engineering Gateway for Sadeq Studio.'
    )
    parser.add_argument('source', help='Public reference URL (Pinterest/YouTube/Vimeo/MP4) or local read-only video path')
    parser.add_argument('--data-dir', required=True, help='Sadeq Studio local data directory (SADEQ_DATA_DIR)')
    parser.add_argument('--name', default=None, help='Optional human-readable style name')
    parser.add_argument('--pack-id', default=None, help='Optional custom style pack slug')
    parser.add_argument('--no-ocr', action='store_true', help='Skip Apple Vision OCR layer')
    parser.add_argument('--no-audio-dsp', action='store_true', help='Skip audio BPM/LUFS/SFX analysis layer')
    parser.add_argument('--no-asr', action='store_true', help='Skip local Whisper ASR layer')
    parser.add_argument('--no-save-pack', action='store_true', help='Do not persist custom Style Pack JSON')
    parser.add_argument('--keep-video', action='store_true', help='Keep downloaded reference MP4 in cache')
    parser.add_argument('--override-brand-memory', action='store_true', help='Allow reference palette to override project brand colors')
    parser.add_argument('--json', action='store_true', dest='as_json', help='Print full forensic analysis JSON to stdout')
    args = parser.parse_args(argv)

    try:
        report = analyze_reference(
            source=args.source,
            data_dir=args.data_dir,
            name=args.name,
            pack_id=args.pack_id,
            run_ocr=not args.no_ocr,
            run_audio_dsp=not args.no_audio_dsp,
            run_asr=not args.no_asr,
            save_style_pack=not args.no_save_pack,
            respect_brand_memory=not args.override_brand_memory,
            keep_video=args.keep_video,
        )
    except (ReferenceSourceError, ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(report['summary_ar'])
        print('')
        print(f"ref_id:             {report['ref_id']}")
        print(f"elapsed_sec:        {report['elapsed_sec']}s")
        print(f"analysis_path:      {report['analysis_path']}")
        print(f"hook_strip_path:    {report['hook_strip_path']}")
        print(f"contact_sheet_path: {report['contact_sheet_path']}")
        if report.get('saved_pack'):
            print(f"style_pack:         {report['saved_pack']['id']} ({report['saved_pack']['pack_path']})")
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
