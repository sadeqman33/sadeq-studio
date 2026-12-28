"""Server-side ElevenLabs bridge for Sadeq Studio (pure Python stdlib).

Delegates SDK calls to `elevenlabs_client.mjs` (`@elevenlabs/elevenlabs-js`)
using `ELEVENLABS_API_KEY` loaded from the environment / local `.env` via
`env_loader.py`.

Security & AGENTS.md invariants:
- Keeps existing local VoiceStudio integration (`voicestudio_bridge.py`) untouched.
- Never prints, logs, or returns `ELEVENLABS_API_KEY`.
- Never writes outside the caller's configured `SADEQ_DATA_DIR` output directory.
- Never makes automatic background or fallback calls without explicit user request.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import env_loader

ROOT = Path(__file__).resolve().parent
CLIENT_SCRIPT = ROOT / 'elevenlabs_client.mjs'
SDK_PKG_JSON = ROOT / 'node_modules' / '@elevenlabs' / 'elevenlabs-js' / 'package.json'

DEFAULT_VOICE_ID = 'JBFqnCBsd6RMkjVDRZzb'  # George (pre-made)
DEFAULT_TTS_MODEL = 'eleven_v4'
DEFAULT_SFX_MODEL = 'eleven_text_to_sound_v3'
DEFAULT_MUSIC_MODEL = 'music_v2_5'
DEFAULT_OUTPUT_FORMAT = 'mp3_44100_128'
DEFAULT_SFX_HQ_OUTPUT_FORMAT = 'wav_48000'
DEFAULT_MUSIC_OUTPUT_FORMAT = 'mp3_48000_192'
HOSTED_MCP_URL = 'https://api.us.elevenlabs.io/v1/mcp'

HIGH_QUALITY_SFX_FORMATS = (
    'wav_48000',
    'pcm_48000',
    'wav_44100',
    'pcm_44100',
    'mp3_44100_192',
    'mp3_44100_128',
    'opus_48000_192',
    'opus_48000_128',
)
SUPPORTED_MUSIC_FORMATS = (
    'auto',
    'mp3_48000_320',
    'mp3_48000_240',
    'mp3_48000_192',
    'mp3_48000_128',
    'mp3_44100_192',
    'mp3_44100_128',
    'pcm_48000',
    'pcm_44100',
    'opus_48000_192',
    'opus_48000_128',
)

MAX_AUDIO_BYTES = 20 * 1024 * 1024
MAX_MUSIC_BYTES = 50 * 1024 * 1024
MAX_TTS_CHARS = 5000
MAX_SFX_CHARS = 2000
MAX_MUSIC_CHARS = 4000
MIN_MUSIC_LENGTH_MS = 3000
MAX_MUSIC_LENGTH_MS = 600000

class ElevenLabsMusicUnavailableError(ValueError):
    """Raised cleanly when the ElevenLabs Music API is unavailable on the active key/plan."""

_VOICE_ID_RE = re.compile(r'^[A-Za-z0-9_-]{2,128}$')
_MODEL_ID_RE = re.compile(r'^[A-Za-z0-9_.-]{2,128}$')
_FORMAT_RE = re.compile(r'^[a-z0-9_]{3,64}$')
_LANG_RE = re.compile(r'^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$')
_NORM_MODES = {'auto', 'on', 'off'}

# Load server-side .env into os.environ without overwriting existing env vars.
env_loader.load_dotenv()


def _sanitize(text: Any) -> str:
    out = str(text or '')
    key = (os.environ.get('ELEVENLABS_API_KEY') or '').strip()
    if key and len(key) >= 6:
        out = out.replace(key, '[REDACTED]')
    return out


def _find_node() -> str | None:
    try:
        import hyperframes_bridge as hf
        candidate = hf.node()
        if candidate and (Path(candidate).is_file() or shutil.which(candidate)):
            return str(candidate)
    except Exception:
        pass
    return shutil.which('node')


def _is_configured() -> bool:
    env_loader.load_dotenv()
    return bool((os.environ.get('ELEVENLABS_API_KEY') or '').strip())


def _sdk_package_meta() -> tuple[bool, str | None]:
    if not SDK_PKG_JSON.is_file():
        return False, None
    try:
        data = json.loads(SDK_PKG_JSON.read_text(encoding='utf-8'))
        return True, str(data.get('version') or '') or None
    except Exception:
        return True, None


def extension_for_output_format(output_format: str) -> str:
    fmt = str(output_format or DEFAULT_OUTPUT_FORMAT).strip().lower()
    if fmt == 'auto' or fmt.startswith('mp3_'):
        return '.mp3'
    if fmt.startswith('wav_'):
        return '.wav'
    if fmt.startswith('opus_'):
        return '.ogg'
    if fmt.startswith('pcm_') or fmt.startswith('ulaw_') or fmt.startswith('alaw_'):
        return '.wav'
    return '.mp3'


def _validate_out_path(out_path: str | Path, allowed_root: str | Path | None = None) -> Path:
    if not out_path or not str(out_path).strip():
        raise ValueError('out_path is required')
    resolved = Path(out_path).expanduser().resolve()
    if allowed_root is not None:
        root_resolved = Path(allowed_root).expanduser().resolve()
        if not resolved.is_relative_to(root_resolved):
            raise ValueError('Output path must stay inside the configured project data directory')
    return resolved


def _run_client(command: str, payload: dict[str, Any] | None = None, *, timeout: float = 60.0) -> dict[str, Any]:
    env_loader.load_dotenv()
    node_bin = _find_node()
    if not node_bin:
        raise ValueError('Node.js is not available to run elevenlabs_client.mjs')
    if not CLIENT_SCRIPT.is_file():
        raise ValueError('elevenlabs_client.mjs is missing from Sadeq Studio')

    body = json.dumps(payload or {}, ensure_ascii=False, allow_nan=False)
    try:
        proc = subprocess.run(
            [node_bin, str(CLIENT_SCRIPT), command],
            input=body,
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            timeout=timeout,
            env=dict(os.environ),
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f'ElevenLabs request timed out after {int(timeout)}s') from exc
    except OSError as exc:
        raise ValueError(f'Failed to launch ElevenLabs SDK runner: {_sanitize(exc)}') from exc

    if proc.returncode != 0:
        err_msg = ''
        music_unavailable = False
        raw_err = (proc.stderr or proc.stdout or '').strip()
        if raw_err:
            try:
                parsed_err = json.loads(raw_err.splitlines()[-1])
                if isinstance(parsed_err, dict):
                    if parsed_err.get('error'):
                        err_msg = str(parsed_err['error'])
                    if parsed_err.get('music_unavailable'):
                        music_unavailable = True
            except Exception:
                err_msg = raw_err[:500]
        err_msg = _sanitize(err_msg) or f'ElevenLabs SDK runner failed (exit {proc.returncode})'
        if music_unavailable:
            raise ElevenLabsMusicUnavailableError(err_msg)
        raise ValueError(err_msg)

    raw_out = (proc.stdout or '').strip()
    if not raw_out:
        raise ValueError('ElevenLabs SDK runner returned empty output')
    try:
        parsed = json.loads(raw_out.splitlines()[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(f'Invalid JSON returned by ElevenLabs SDK runner: {_sanitize(raw_out[:200])}') from exc
    if not isinstance(parsed, dict):
        raise ValueError('Unexpected non-object response from ElevenLabs SDK runner')
    return parsed


def status(*, check_sdk: bool = True) -> dict[str, Any]:
    """Return ElevenLabs integration readiness without making live API calls or leaking keys."""
    configured = _is_configured()
    node_bin = _find_node()
    pkg_present, sdk_version = _sdk_package_meta()
    client_present = CLIENT_SCRIPT.is_file()

    result: dict[str, Any] = {
        'ok': True,
        'provider': 'ElevenLabs',
        'configured': configured,
        'sdk_available': bool(pkg_present and node_bin and client_present),
        'music_supported': bool(pkg_present and node_bin and client_present),
        'sdk_package': '@elevenlabs/elevenlabs-js',
        'sdk_version': sdk_version,
        'node_available': bool(node_bin),
        'client_script': client_present,
        'default_voice_id': DEFAULT_VOICE_ID,
        'default_tts_model': DEFAULT_TTS_MODEL,
        'default_sfx_model': DEFAULT_SFX_MODEL,
        'default_music_model': DEFAULT_MUSIC_MODEL,
        'default_output_format': DEFAULT_OUTPUT_FORMAT,
        'default_sfx_hq_format': DEFAULT_SFX_HQ_OUTPUT_FORMAT,
        'default_music_output_format': DEFAULT_MUSIC_OUTPUT_FORMAT,
        'mcp_url': HOSTED_MCP_URL,
    }

    if check_sdk and node_bin and client_present and pkg_present:
        try:
            probe = _run_client('status', {}, timeout=15.0)
            result['configured'] = bool(probe.get('configured', configured))
            result['sdk_available'] = bool(probe.get('sdk_available', False))
            if 'music_supported' in probe:
                result['music_supported'] = bool(probe['music_supported'])
            if probe.get('sdk_version'):
                result['sdk_version'] = str(probe['sdk_version'])
            if probe.get('sdk_error'):
                result['sdk_error'] = _sanitize(probe['sdk_error'])
        except ValueError as exc:
            result['sdk_available'] = False
            result['music_supported'] = False
            result['sdk_error'] = _sanitize(exc)

    if result['configured'] and result['sdk_available']:
        result['message'] = 'جاهز · ElevenLabs SDK مربوط ومفتاح البيئة مفعّل محلياً'
    elif not result['sdk_available']:
        result['message'] = 'ثبّت حزمة @elevenlabs/elevenlabs-js عبر npm install أولاً'
    else:
        result['message'] = 'ELEVENLABS_API_KEY غير مفعّل؛ شغّل npx -y @elevenlabs/cli@latest onboard init'
    return result


def list_voices(
    *,
    category: str | None = None,
    search: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """List available ElevenLabs voices via the server-side SDK."""
    if not _is_configured():
        raise ValueError(
            'ELEVENLABS_API_KEY غير مفعّل؛ شغّل `npx -y @elevenlabs/cli@latest onboard init` في مجلد المشروع'
        )
    payload: dict[str, Any] = {}
    if category is not None and str(category).strip():
        payload['category'] = str(category).strip()[:64]
    if search is not None and str(search).strip():
        payload['search'] = str(search).strip()[:120]

    res = _run_client('voices', payload, timeout=timeout)
    voices = res.get('voices') if isinstance(res.get('voices'), list) else []
    # Apply local filtering defensively in case a mock returned unfiltered voices
    cat_f = str(payload.get('category', '')).lower()
    srch_f = str(payload.get('search', '')).lower()
    if cat_f or srch_f:
        filtered = []
        for v in voices:
            if not isinstance(v, dict):
                continue
            if cat_f and str(v.get('category', '')).lower() != cat_f:
                continue
            if srch_f:
                labels = v.get('labels') if isinstance(v.get('labels'), dict) else {}
                hay = ' '.join([
                    str(v.get('name', '')),
                    str(v.get('description', '')),
                    str(v.get('category', '')),
                    ' '.join(str(val) for val in labels.values()),
                ]).lower()
                if srch_f not in hay:
                    continue
            filtered.append(v)
        voices = filtered

    return {
        'ok': True,
        'provider': 'ElevenLabs',
        'count': len(voices),
        'voices': voices,
    }


def _check_opt_float(value: Any, lo: float, hi: float, name: str) -> float | None:
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{name} must be a number between {lo} and {hi}') from exc
    if not math.isfinite(num) or not (lo <= num <= hi):
        raise ValueError(f'{name} must be between {lo} and {hi}')
    return num


def generate_voiceover(
    text: str,
    voice_id: str | None = None,
    out_path: str | Path | None = None,
    *,
    model_id: str = DEFAULT_TTS_MODEL,
    language_code: str | None = None,
    stability: float | None = None,
    similarity_boost: float | None = None,
    style: float | None = None,
    speed: float | None = None,
    use_speaker_boost: bool | None = None,
    output_format: str = DEFAULT_OUTPUT_FORMAT,
    apply_text_normalization: str | None = None,
    allowed_root: str | Path | None = None,
    timeout: float = 180.0,
) -> dict[str, Any]:
    """Generate a TTS voiceover audio file via ElevenLabs into `out_path`."""
    if not _is_configured():
        raise ValueError(
            'ELEVENLABS_API_KEY غير مفعّل؛ شغّل `npx -y @elevenlabs/cli@latest onboard init` في مجلد المشروع'
        )
    if not isinstance(text, str) or not text.strip() or len(text.strip()) > MAX_TTS_CHARS:
        raise ValueError(f'نص التعليق لازم يكون بين 1 و {MAX_TTS_CHARS} حرف')
    clean_text = text.strip()

    vid = str(voice_id or DEFAULT_VOICE_ID).strip()
    if not _VOICE_ID_RE.fullmatch(vid):
        raise ValueError('معرّف الصوت voice_id غير صالح')

    mid = str(model_id or DEFAULT_TTS_MODEL).strip()
    if not _MODEL_ID_RE.fullmatch(mid):
        raise ValueError('معرّف الموديل model_id غير صالح')

    fmt = str(output_format or DEFAULT_OUTPUT_FORMAT).strip().lower()
    if not _FORMAT_RE.fullmatch(fmt):
        raise ValueError('صيغة الصوت output_format غير صالحة')

    target = _validate_out_path(out_path or '', allowed_root=allowed_root)

    payload: dict[str, Any] = {
        'text': clean_text,
        'voice_id': vid,
        'model_id': mid,
        'output_format': fmt,
        'out_path': str(target),
    }

    if language_code is not None and str(language_code).strip():
        lc = str(language_code).strip()
        if not _LANG_RE.fullmatch(lc):
            raise ValueError('رمز اللغة language_code غير صالح (مثال: ar أو en)')
        if mid != 'eleven_multilingual_v2':
            payload['language_code'] = lc

    if apply_text_normalization is not None and str(apply_text_normalization).strip():
        mode = str(apply_text_normalization).strip().lower()
        if mode not in _NORM_MODES:
            raise ValueError('apply_text_normalization must be one of: auto, on, off')
        payload['apply_text_normalization'] = mode

    stab = _check_opt_float(stability, 0.0, 1.0, 'stability')
    sim = _check_opt_float(similarity_boost, 0.0, 1.0, 'similarity_boost')
    if stab is not None:
        payload['stability'] = stab
    if sim is not None:
        payload['similarity_boost'] = sim

    is_v4 = mid in ('eleven_v4', 'eleven_v4_turbo')
    if not is_v4:
        st = _check_opt_float(style, 0.0, 1.0, 'style')
        sp = _check_opt_float(speed, 0.25, 4.0, 'speed')
        if st is not None:
            payload['style'] = st
        if sp is not None:
            payload['speed'] = sp
        if use_speaker_boost is not None:
            payload['use_speaker_boost'] = bool(use_speaker_boost)

    res = _run_client('tts', payload, timeout=timeout)
    if not target.is_file():
        raise ValueError('ElevenLabs لم ينشئ ملف الصوت المطلوب')
    size = target.stat().st_size
    if size <= 0 or size > MAX_AUDIO_BYTES:
        raise ValueError('حجم ملف الصوت المولّد خارج الحد المسموح (20 MB)')

    return {
        'ok': True,
        'provider': 'ElevenLabs',
        'path': str(target),
        'bytes': size,
        'voice_id': vid,
        'model_id': mid,
        'output_format': fmt,
        'language_code': payload.get('language_code'),
        'text_chars': len(clean_text),
        **{k: v for k, v in res.items() if k in ('bytes',) and isinstance(v, int)},
    }


def generate_sfx(
    prompt: str,
    out_path: str | Path | None = None,
    *,
    duration_seconds: float | None = None,
    prompt_influence: float | None = None,
    loop: bool = False,
    model_id: str = DEFAULT_SFX_MODEL,
    output_format: str = DEFAULT_OUTPUT_FORMAT,
    allow_format_fallback: bool = False,
    allowed_root: str | Path | None = None,
    timeout: float = 180.0,
) -> dict[str, Any]:
    """Generate a sound effect audio file via ElevenLabs into `out_path`.

    Supports high-quality uncompressed/high-bitrate formats (`wav_48000`, `pcm_48000`,
    `mp3_44100_192`, `mp3_44100_128`), `loop: bool`, `prompt_influence`, and
    `model_id='eleven_text_to_sound_v3'`.
    """
    if not _is_configured():
        raise ValueError(
            'ELEVENLABS_API_KEY غير مفعّل؛ شغّل `npx -y @elevenlabs/cli@latest onboard init` في مجلد المشروع'
        )
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt.strip()) > MAX_SFX_CHARS:
        raise ValueError(f'وصف المؤثر الصوتي لازم يكون بين 1 و {MAX_SFX_CHARS} حرف')
    clean_prompt = prompt.strip()

    mid = str(model_id or DEFAULT_SFX_MODEL).strip()
    if not _MODEL_ID_RE.fullmatch(mid):
        raise ValueError('معرّف موديل المؤثرات model_id غير صالح')

    fmt = str(output_format or DEFAULT_OUTPUT_FORMAT).strip().lower()
    if not _FORMAT_RE.fullmatch(fmt):
        raise ValueError('صيغة الصوت output_format غير صالحة')

    dur = _check_opt_float(duration_seconds, 0.5, 30.0, 'duration_seconds')
    infl = _check_opt_float(prompt_influence, 0.0, 1.0, 'prompt_influence')
    target = _validate_out_path(out_path or '', allowed_root=allowed_root)

    payload: dict[str, Any] = {
        'prompt': clean_prompt,
        'model_id': mid,
        'output_format': fmt,
        'out_path': str(target),
        'loop': bool(loop),
    }
    if allow_format_fallback:
        payload['allow_format_fallback'] = True
    if dur is not None:
        payload['duration_seconds'] = dur
    if infl is not None:
        payload['prompt_influence'] = infl

    res = _run_client('sfx', payload, timeout=timeout)
    if not target.is_file():
        raise ValueError('ElevenLabs لم ينشئ ملف المؤثر الصوتي المطلوب')
    size = target.stat().st_size
    if size <= 0 or size > MAX_AUDIO_BYTES:
        raise ValueError('حجم ملف المؤثر الصوتي خارج الحد المسموح (20 MB)')

    actual_fmt = str(res.get('output_format') or fmt).strip().lower() if isinstance(res, dict) else fmt
    return {
        'ok': True,
        'provider': 'ElevenLabs',
        'path': str(target),
        'bytes': size,
        'prompt': clean_prompt,
        'model_id': mid,
        'output_format': actual_fmt,
        'requested_output_format': fmt,
        'duration_seconds': dur,
        'prompt_influence': infl,
        'loop': bool(loop),
    }


def generate_music(
    prompt: str | None = None,
    out_path: str | Path | None = None,
    *,
    duration_seconds: float | None = None,
    music_length_ms: int | None = None,
    force_instrumental: bool = True,
    model_id: str = DEFAULT_MUSIC_MODEL,
    output_format: str = DEFAULT_MUSIC_OUTPUT_FORMAT,
    composition_plan: dict[str, Any] | None = None,
    respect_sections_durations: bool | None = None,
    allow_format_fallback: bool = True,
    allowed_root: str | Path | None = None,
    timeout: float = 240.0,
) -> dict[str, Any]:
    """Generate a bespoke music track via ElevenLabs Music API (`client.music.compose`).

    Raises `ElevenLabsMusicUnavailableError` (subclass of `ValueError`) cleanly if the
    configured API key / subscription plan does not include the Music API.
    """
    if not _is_configured():
        raise ValueError(
            'ELEVENLABS_API_KEY غير مفعّل؛ شغّل `npx -y @elevenlabs/cli@latest onboard init` في مجلد المشروع'
        )

    clean_prompt: str | None = None
    if prompt is not None and str(prompt).strip():
        if not isinstance(prompt, str):
            raise ValueError('وصف الموسيقى لازم يكون نصاً صالحاً')
        clean_prompt = prompt.strip()
        if len(clean_prompt) > MAX_MUSIC_CHARS:
            raise ValueError(f'وصف الموسيقى لازم يكون بين 1 و {MAX_MUSIC_CHARS} حرف')

    if not clean_prompt and not isinstance(composition_plan, dict):
        raise ValueError('لازم تمرّر وصف الموسيقى prompt أو خطة composition_plan')
    if clean_prompt and composition_plan is not None:
        raise ValueError('لا يمكن تمرير prompt و composition_plan معاً')

    mid = str(model_id or DEFAULT_MUSIC_MODEL).strip()
    if not _MODEL_ID_RE.fullmatch(mid):
        raise ValueError('معرّف موديل الموسيقى model_id غير صالح')

    fmt = str(output_format or DEFAULT_MUSIC_OUTPUT_FORMAT).strip().lower()
    if fmt != 'auto' and not _FORMAT_RE.fullmatch(fmt):
        raise ValueError('صيغة الصوت output_format غير صالحة')

    length_ms: int | None = None
    if music_length_ms is not None:
        try:
            length_ms = int(round(float(music_length_ms)))
        except (TypeError, ValueError) as exc:
            raise ValueError('music_length_ms must be an integer between 3000 and 600000') from exc
    elif duration_seconds is not None:
        dur_s = _check_opt_float(duration_seconds, 3.0, 600.0, 'duration_seconds')
        if dur_s is not None:
            length_ms = int(round(dur_s * 1000.0))

    if length_ms is not None and not (MIN_MUSIC_LENGTH_MS <= length_ms <= MAX_MUSIC_LENGTH_MS):
        raise ValueError(
            f'music_length_ms must be between {MIN_MUSIC_LENGTH_MS} and {MAX_MUSIC_LENGTH_MS}'
        )

    target = _validate_out_path(out_path or '', allowed_root=allowed_root)

    payload: dict[str, Any] = {
        'model_id': mid,
        'output_format': fmt,
        'out_path': str(target),
        'allow_format_fallback': bool(allow_format_fallback),
    }
    if clean_prompt is not None:
        payload['prompt'] = clean_prompt
        payload['force_instrumental'] = bool(force_instrumental)
        if length_ms is not None:
            payload['music_length_ms'] = length_ms
    else:
        payload['composition_plan'] = composition_plan
        if respect_sections_durations is not None:
            payload['respect_sections_durations'] = bool(respect_sections_durations)

    res = _run_client('music', payload, timeout=timeout)
    if not target.is_file():
        raise ValueError('ElevenLabs لم ينشئ ملف الموسيقى المطلوب')
    size = target.stat().st_size
    if size <= 0 or size > MAX_MUSIC_BYTES:
        raise ValueError('حجم ملف الموسيقى المولّد خارج الحد المسموح (50 MB)')

    actual_fmt = str(res.get('output_format') or fmt).strip().lower() if isinstance(res, dict) else fmt
    return {
        'ok': True,
        'provider': 'ElevenLabs',
        'path': str(target),
        'bytes': size,
        'prompt': clean_prompt,
        'model_id': mid,
        'output_format': actual_fmt,
        'requested_output_format': fmt,
        'music_length_ms': length_ms,
        'duration_seconds': round(length_ms / 1000.0, 3) if length_ms is not None else None,
        'force_instrumental': bool(force_instrumental) if clean_prompt is not None else None,
    }
