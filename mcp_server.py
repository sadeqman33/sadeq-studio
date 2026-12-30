#!/usr/bin/env python3
"""Local Loopback MCP Server (JSON-RPC 2.0 over stdio) for Sadeq Studio.

Zero external dependencies: uses only Python 3 stdlib plus local `otio_export.py`
(and optional local `prosody_align.py` / `style_packs.py` helpers when present).

Security & AGENTS.md invariants:
- Connects ONLY to local loopback `SADEQ_STUDIO_URL` (default http://127.0.0.1:8794).
  Non-loopback URLs, non-HTTP schemes, and URL credentials are strictly rejected.
- Source media is strictly read-only.
- All mutations go through the running local Sadeq Studio HTTP server with CSRF
  Origin headers and full 4-token optimistic concurrency checks.
- DaVinci Resolve handoff is strictly `.otio` file export under `<data_dir>/<pid>/exports/`
  (never claims an unsupported live DaVinci scripting bridge).
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import env_loader
env_loader.load_dotenv()

import otio_export

try:
    import prosody_align as _prosody_align  # type: ignore
except Exception:
    _prosody_align = None

try:
    import style_packs as _style_packs  # type: ignore
except Exception:
    _style_packs = None

try:
    import sound_design_engine as _sound_design  # type: ignore
except Exception:
    _sound_design = None

try:
    import studio_taste_memory as _taste_memory  # type: ignore
except Exception:
    _taste_memory = None

try:
    import launch_local as _launch_local  # type: ignore
except Exception:
    _launch_local = None

ROOT = Path(__file__).resolve().parent
DEFAULT_RUNTIME_JSON = Path.home() / '.config' / 'sadeq-studio' / 'runtime.json'
SERVER_NAME = 'sadeq-studio'
MCP_CONFIG_KEY = 'sadeq-studio-video'
SERVER_VERSION = '1.8.0'
SUPPORTED_PROTOCOL_VERSIONS = ('2025-06-18', '2025-03-26', '2024-11-05')
DEFAULT_PROTOCOL_VERSION = '2024-11-05'
DEFAULT_STUDIO_URL = 'http://127.0.0.1:8794'
_LOCAL_ONLY_TOOLS = {'search_sfx_library', 'audit_audio_with_ears'}

_LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1'}
_PROJECT_ID_RE = re.compile(r'^[a-f0-9]{12}$')


def resolve_data_dir(
    explicit_data_dir: str | Path | None = None,
    *,
    project: dict[str, Any] | None = None,
    runtime_json_path: str | Path | None = None,
    fallback_root: str | Path | None = None,
) -> Path:
    """Resolve Sadeq Studio local data directory with safe decoupled precedence:

    explicit `--data-dir` -> `SADEQ_DATA_DIR` env -> active project memory path
    -> `runtime.json["data_dir"]` -> `runtime.json["runtime_root"]/data` -> `ROOT/data`.
    """
    if explicit_data_dir:
        return Path(explicit_data_dir).expanduser().resolve()
    env_dir = (os.environ.get('SADEQ_DATA_DIR') or '').strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if isinstance(project, dict):
        mfiles = project.get('memory_files')
        if isinstance(mfiles, list) and mfiles:
            first = mfiles[0]
            if isinstance(first, dict) and first.get('path'):
                # <data_dir>/<pid>/PROJECT.md -> <data_dir>
                return Path(str(first['path'])).expanduser().resolve().parent.parent
    cfg = Path(runtime_json_path).expanduser() if runtime_json_path is not None else DEFAULT_RUNTIME_JSON
    if cfg.is_file():
        try:
            loaded = json.loads(cfg.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                rt_data = str(loaded.get('data_dir') or '').strip()
                if rt_data:
                    return Path(rt_data).expanduser().resolve()
                rt_root = str(loaded.get('runtime_root') or '').strip()
                if rt_root:
                    return (Path(rt_root).expanduser().resolve() / 'data')
        except Exception:
            pass
    base_root = Path(fallback_root).expanduser().resolve() if fallback_root is not None else ROOT
    return (base_root / 'data').resolve()


def _normalize_text(text: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC', str(text or '')).casefold().split())


def validate_loopback_url(url: str) -> str:
    """Validate that `url` targets ONLY local loopback HTTP with no credentials/path/query."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError('SADEQ_STUDIO_URL must be a non-empty loopback HTTP URL')
    raw = url.strip()
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme != 'http':
        raise ValueError(f'Only local loopback http:// URLs are allowed (got scheme {parsed.scheme!r})')
    host = (parsed.hostname or '').lower()
    if host not in _LOOPBACK_HOSTS:
        raise ValueError(
            f'Refusing non-loopback Studio URL host {parsed.hostname!r}; '
            'only 127.0.0.1, localhost, or ::1 is permitted'
        )
    if parsed.username or parsed.password:
        raise ValueError('Refusing Studio URL containing embedded credentials')
    if parsed.query or parsed.fragment or parsed.path not in ('', '/'):
        raise ValueError('Studio base URL must not contain a path, query, or fragment')
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f'Invalid port in Studio URL: {exc}') from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError(f'Port out of range in Studio URL: {port}')
    return raw.rstrip('/')


class StudioHTTPError(RuntimeError):
    """HTTP error returned by the local Sadeq Studio server, preserving structured JSON."""

    def __init__(self, status: int, message: str, payload: Any = None) -> None:
        super().__init__(message)
        self.status = int(status)
        self.message = str(message)
        self.payload = payload


class LoopbackStudioClient:
    """Thin stdlib HTTP client strictly locked to local loopback Sadeq Studio."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 60.0,
        *,
        auto_start: bool | None = None,
        runtime_json_path: str | Path | None = None,
    ) -> None:
        raw = base_url if base_url is not None else os.environ.get('SADEQ_STUDIO_URL', DEFAULT_STUDIO_URL)
        self.base_url = validate_loopback_url(raw)
        self.timeout = float(timeout)
        self.runtime_json_path = Path(runtime_json_path).expanduser() if runtime_json_path is not None else None
        parsed = urllib.parse.urlparse(self.base_url)
        self.port = parsed.port or 8794
        if auto_start is None:
            env_flag = (os.environ.get('SADEQ_MCP_AUTO_START', '1') or '1').strip().lower()
            self.auto_start = (env_flag not in ('0', 'false', 'no', 'off')) and (self.port == 8794)
        else:
            self.auto_start = bool(auto_start)
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._last_health_check_at: float = 0.0
        self._last_stale_warning: str | None = None

    def _stale_warning_from_health(self, health: Any) -> str | None:
        if not isinstance(health, dict) or _launch_local is None:
            return None
        disk = _launch_local.compute_code_signature(ROOT)
        has_new_guard = 'code_signature' in health or 'stale' in health
        if has_new_guard:
            mem_sig = health.get('code_signature')
            if health.get('stale') is True or (mem_sig and mem_sig != disk['code_signature']):
                pid_note = f" (PID {health['pid']})" if health.get('pid') else ''
                return (
                    f'تحذير: السيرفر الشغّال على {self.base_url}{pid_note} يعمل على نسخة قديمة بالذاكرة '
                    f'(running={mem_sig}, disk={disk["code_signature"]}). '
                    'شغّل `python3 launch_local.py --restart` أو `python3 workflow.py restart-server` لتحديثه بأمان.'
                )
            return None
        # Legacy real server detection (avoid false positives on minimal mock servers in tests)
        if self.port == 8794 and 'builtin_style_packs' in health:
            expected_builtin = len(_style_packs.STYLE_PACK_IDS) if _style_packs is not None else 12
            if health.get('builtin_style_packs') != expected_builtin or not health.get('video_hub'):
                return (
                    f'تحذير: السيرفر الشغّال على {self.base_url} يعمل على نسخة قديمة بالذاكرة أقدم من الكود على القرص '
                    f'(builtin_style_packs={health.get("builtin_style_packs")} بدل {expected_builtin}). '
                    'شغّل `python3 launch_local.py --restart` أو `python3 workflow.py restart-server`.'
                )
        return None

    def check_or_start_studio(self, *, force_check: bool = False, trigger: str = 'call') -> dict[str, Any]:
        """Verify /api/health; auto-start local server if stopped, and detect stale in-memory code."""
        now = time.monotonic()
        if not force_check and self._last_health_check_at > 0 and (now - self._last_health_check_at) < 15.0:
            return {
                'ok': True,
                'cached': True,
                'stale': bool(self._last_stale_warning),
                'warning': self._last_stale_warning,
            }

        self._last_health_check_at = now
        try:
            req = urllib.request.Request(f'{self.base_url}/api/health', headers={'Accept': 'application/json'})
            with self._opener.open(req, timeout=2.5) as resp:
                raw_bytes = resp.read()
                health = json.loads(raw_bytes.decode('utf-8')) if raw_bytes else {}
            warn = self._stale_warning_from_health(health)
            self._last_stale_warning = warn
            if warn:
                print(f'[sadeq-studio-video] {warn}', file=sys.stderr, flush=True)
            return {'ok': True, 'running': True, 'auto_started': False, 'stale': bool(warn), 'warning': warn, 'health': health}
        except urllib.error.URLError:
            if not self.auto_start or _launch_local is None:
                return {'ok': False, 'running': False, 'auto_started': False, 'stale': False, 'warning': None}
            print(
                f'[sadeq-studio-video] Local Sadeq Studio unreachable at {self.base_url} ({trigger}); auto-starting server.py…',
                file=sys.stderr,
                flush=True,
            )
            started = _launch_local.start_studio_server(
                port=self.port,
                root=ROOT,
                config_path=self.runtime_json_path,
                wait_timeout=10.0,
            )
            self._last_stale_warning = None
            self._last_health_check_at = time.monotonic()
            print(
                f'[sadeq-studio-video] Auto-started server.py PID {started.get("pid")} '
                f'(v{started.get("studio_version")}, sig={started.get("code_signature")}) on {self.base_url}',
                file=sys.stderr,
                flush=True,
            )
            return {
                'ok': bool(started.get('ok')),
                'running': True,
                'auto_started': True,
                'stale': bool(started.get('stale', False)),
                'warning': None,
                'health': started.get('health'),
            }
        except Exception:
            return {'ok': False, 'running': False, 'auto_started': False, 'stale': False, 'warning': None}

    def request(
        self,
        method: str,
        path: str,
        data: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
        _retry_after_start: bool = True,
    ) -> Any:
        if not path.startswith('/'):
            path = '/' + path
        url = self.base_url + path
        body = None
        headers: dict[str, str] = {'Accept': 'application/json'}
        if data is not None:
            body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
            headers['Origin'] = self.base_url
        elif method.upper() == 'POST':
            body = b'{}'
            headers['Content-Type'] = 'application/json'
            headers['Origin'] = self.base_url

        req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
        try:
            with self._opener.open(req, timeout=timeout or self.timeout) as resp:
                raw_bytes = resp.read()
                if not raw_bytes:
                    return {}
                return json.loads(raw_bytes.decode('utf-8'))
        except urllib.error.HTTPError as exc:
            raw_err = exc.read()
            payload: Any = None
            msg = f'Studio HTTP {exc.code}'
            if raw_err:
                try:
                    payload = json.loads(raw_err.decode('utf-8'))
                    if isinstance(payload, dict):
                        msg = str(payload.get('error') or payload.get('message') or msg)
                except Exception:
                    msg = raw_err.decode('utf-8', errors='replace')[:400] or msg
            if exc.code == 404 and path != '/api/health':
                status = self.check_or_start_studio(force_check=True, trigger='http_404')
                if status.get('warning'):
                    msg = f"{msg} — {status['warning']}"
            raise StudioHTTPError(exc.code, msg, payload) from exc
        except urllib.error.URLError as exc:
            if _retry_after_start and self.auto_start and _launch_local is not None:
                started = self.check_or_start_studio(force_check=True, trigger='request_retry')
                if started.get('running'):
                    return self.request(method, path, data, timeout=timeout, _retry_after_start=False)
            raise RuntimeError(
                f'Local Sadeq Studio server is unreachable at {self.base_url}. '
                'Start `python3 launch_local.py --restart` or `python3 server.py --port 8794` from the verified Studio runtime.'
            ) from exc

    def get(self, path: str, *, timeout: float | None = None) -> Any:
        return self.request('GET', path, None, timeout=timeout)

    def post(self, path: str, data: dict[str, Any], *, timeout: float | None = None) -> Any:
        return self.request('POST', path, data, timeout=timeout)

    def resolve_project_id(self, selector: str) -> str:
        if not isinstance(selector, str) or not selector.strip():
            raise ValueError('project_id is required')
        sel = selector.strip()
        if _PROJECT_ID_RE.fullmatch(sel):
            return sel
        rows = self.get('/api/projects')
        if not isinstance(rows, list):
            raise ValueError('Unexpected response from /api/projects')
        key = _normalize_text(sel)
        matches = [
            p for p in rows
            if isinstance(p, dict) and (p.get('id') == sel or _normalize_text(p.get('name', '')) == key)
        ]
        if not matches:
            raise ValueError(f'Project {sel!r} not found in local Sadeq Studio')
        if len(matches) > 1:
            raise ValueError(f'Ambiguous project name {sel!r}; pass explicit project_id')
        return str(matches[0]['id'])


# ---------------------------------------------------------------------------
# MCP Tool Definitions (23 Typed Tools)
# ---------------------------------------------------------------------------

TOOLS: list[dict[str, Any]] = [
    {
        'name': 'list_projects',
        'description': (
            'List all registered projects in the local Sadeq Studio instance '
            '(id, name, source path, and analysis status).'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {},
            'additionalProperties': False,
        },
    },
    {
        'name': 'search_media',
        'description': (
            'Search a project media library across filenames, cached transcripts, '
            'prosody summaries, and visual analyses (semantic/keyword search).'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'query': {
                    'type': 'string',
                    'default': '',
                    'description': 'Search query across filenames, speech transcripts, and visual notes.',
                },
                'limit': {
                    'type': 'integer',
                    'minimum': 1,
                    'maximum': 100,
                    'default': 20,
                    'description': 'Maximum number of matching assets to return.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'get_work_context',
        'description': (
            'Fetch complete context for the active work: all 4 conflict tokens '
            '(work_id, memory_revision, base_fingerprint, asset_fingerprints), project identity, '
            'current timeline/layers/captions/audio, prosody-annotated transcripts, and face/chest safe zones.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'asset_ids': {
                    'type': 'array',
                    'maxItems': 12,
                    'items': {'type': 'string'},
                    'description': (
                        'Optional up to 12 asset IDs to load transcripts/prosody/safe zones for. '
                        'Defaults to unique assets currently referenced in the active timeline.'
                    ),
                },
                'include_transcripts': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Whether to include per-asset prosody transcripts and speech_picks.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'list_style_packs',
        'description': (
            'List all 12 built-in Arabic+English Sadeq Studio Style Packs '
            '(studio-wall-depth, editorial-spotlight, podcast-rhythm, glass-clarity, '
            'lounge-prestige, tactile-story, hairline-editorial, documentary-depth, '
            'device-showcase, realestate-speedramp, walktalk-gold-depth, luxury-serif-authority) '
            'plus any custom user-extracted or Reference Gateway packs saved under <data_dir>/style-packs/, '
            'optionally tailored to a project memory palette.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Optional project ID/name to resolve project-memory brand colors and fonts.',
                },
                'include_details': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Include full resolved typography chains, captions, and pacing guardrails.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'list_fonts',
        'description': (
            'List locally discovered installed fonts on this machine (Arabic and Latin, '
            'including variable-font weight ranges and static weights).'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'arabic_only': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Filter to fonts supporting Arabic script.',
                },
                'query': {
                    'type': 'string',
                    'default': '',
                    'description': 'Optional case-insensitive font family name filter.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'validate_spec',
        'description': (
            'Dry-run validate a compact `sadeq.edit_spec.v1` JSON spec without saving. '
            'Returns pinpointed `{field, item_id, message}` errors and pacing/safe-zone warnings.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id', 'spec'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'spec': {
                    'type': 'object',
                    'description': 'Compact `sadeq.edit_spec.v1` beat sheet JSON object.',
                },
                'work_id': {'type': 'string', 'description': 'Optional work ID when validating a revision.'},
                'memory_revision': {'type': 'integer', 'description': 'Optional memory revision token.'},
                'base_fingerprint': {'type': 'string', 'description': 'Optional edit fingerprint token.'},
                'asset_fingerprints': {
                    'type': 'object',
                    'additionalProperties': {'type': 'string'},
                    'description': 'Optional asset source fingerprint map.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'compile_edit_spec',
        'description': (
            'Compile a compact ~50-line `sadeq.edit_spec.v1` into an editable Timeline v2 work '
            'with all 4 conflict tokens enforced and manual `locked: true` layers preserved.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id', 'spec', 'memory_revision', 'base_fingerprint', 'asset_fingerprints'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'spec': {
                    'type': 'object',
                    'description': 'Compact `sadeq.edit_spec.v1` JSON object.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Omit to create a NEW independent work; supply exact open work_id to revise.',
                },
                'title': {
                    'type': 'string',
                    'maxLength': 100,
                    'description': 'Optional title for a new independent work.',
                },
                'memory_revision': {
                    'type': 'integer',
                    'description': 'Exact memory_revision conflict token from get_work_context.',
                },
                'base_fingerprint': {
                    'type': 'string',
                    'description': 'Exact base_fingerprint conflict token from get_work_context.',
                },
                'asset_fingerprints': {
                    'type': 'object',
                    'additionalProperties': {'type': 'string'},
                    'description': 'Exact asset_fingerprints map from get_work_context.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'patch_beat',
        'description': (
            'Surgically update a single beat/macro (e.g., delay, headline, value, size_scale, placement) '
            'without rewriting unrelated layers or manually locked items.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': [
                'project_id',
                'work_id',
                'beat_id',
                'changes',
                'memory_revision',
                'base_fingerprint',
                'asset_fingerprints',
            ],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Exact open work_id to patch.',
                },
                'beat_id': {
                    'type': 'string',
                    'description': 'Target beat id (or sourceMacroId) to update.',
                },
                'changes': {
                    'type': 'object',
                    'description': 'Partial beat properties to update (e.g. {"delay": 0.35, "headline": "..."}).',
                },
                'memory_revision': {
                    'type': 'integer',
                    'description': 'Exact memory_revision conflict token from get_work_context.',
                },
                'base_fingerprint': {
                    'type': 'string',
                    'description': 'Fresh base_fingerprint conflict token from get_work_context or prior mutation.',
                },
                'asset_fingerprints': {
                    'type': 'object',
                    'additionalProperties': {'type': 'string'},
                    'description': 'Exact asset_fingerprints conflict map from get_work_context.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'render_preflight_sheet',
        'description': (
            'Render a fast (<2s) labeled PNG contact sheet of key frames (hook, captions, cards, '
            'transitions, end) for visual inspection before committing to a full MP4 export.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Optional work ID (defaults to active work).',
                },
                'timestamps': {
                    'type': 'array',
                    'items': {'type': 'number', 'minimum': 0},
                    'description': 'Optional explicit timeline timestamps in seconds to sample.',
                },
                'width': {'type': 'integer', 'minimum': 160, 'maximum': 3840},
                'height': {'type': 'integer', 'minimum': 160, 'maximum': 3840},
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'generate_vision_matte',
        'description': (
            'Generate & cache an Apple Vision 1080p/4K grayscale alpha matte MP4 on Apple Silicon '
            'for behind-subject depth typography (`zPlane: "behind_subject"`).'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id', 'asset_id'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'asset_id': {
                    'type': 'string',
                    'description': 'Source video asset ID in the project.',
                },
                'start': {'type': 'number', 'minimum': 0, 'description': 'Optional source start second.'},
                'end': {'type': 'number', 'exclusiveMinimum': 0, 'description': 'Optional source end second.'},
                'width': {'type': 'integer', 'minimum': 64, 'maximum': 3840},
                'height': {'type': 'integer', 'minimum': 64, 'maximum': 3840},
                'fps': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 120},
                'quality': {
                    'type': 'string',
                    'enum': ['accurate', 'balanced'],
                    'default': 'accurate',
                    'description': 'Apple Vision segmentation quality.',
                },
                'force': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Bypass matte cache and regenerate.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'export_work',
        'description': (
            'Render the active editable work to MP4 using the selected engine '
            '(`hybrid`, `remotion`, `hyperframes`, or `basic`) with optional `wait: true` polling. '
            'Always returns both `editor_url` and timestamped `review_url` (`/review/<pid>/<wid>`), '
            'plus automatic `qa` summary when returned by Studio.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Exact work ID to export (defaults to active work).',
                },
                'renderer': {
                    'type': 'string',
                    'enum': ['hybrid', 'remotion', 'hyperframes', 'basic'],
                    'default': 'hybrid',
                    'description': 'Render engine (`hybrid` is the fast Apple Silicon Split-Plane compositor).',
                },
                'resolution': {
                    'type': 'string',
                    'enum': ['1080', '4k'],
                    'description': 'Optional output resolution override.',
                },
                'fps': {
                    'type': 'integer',
                    'enum': [30, 60],
                    'description': 'Optional output frame rate override.',
                },
                'wait': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Poll /api/status/<pid> until the export finishes or fails.',
                },
                'poll_interval_sec': {
                    'type': 'number',
                    'minimum': 0.05,
                    'maximum': 10.0,
                    'default': 0.5,
                    'description': 'Status poll interval in seconds when wait=true.',
                },
                'timeout_sec': {
                    'type': 'number',
                    'minimum': 1.0,
                    'maximum': 3600.0,
                    'default': 600.0,
                    'description': 'Maximum wait timeout in seconds when wait=true.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'export_otio',
        'description': (
            'Export a Sadeq Studio work to a standards-compliant OpenTimelineIO (.otio) file '
            'under `<data_dir>/<project_id>/exports/` for manual finishing in DaVinci Resolve '
            '(File -> Import -> Timeline). Does not claim a live DaVinci bridge; source media stays read-only.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Optional work ID (defaults to active work).',
                },
                'fps': {
                    'type': 'number',
                    'exclusiveMinimum': 0,
                    'maximum': 120,
                    'description': 'Optional frame rate override (defaults to work export_settings.fps or 30).',
                },
                'filename': {
                    'type': 'string',
                    'description': 'Optional basename for the .otio file inside `<data_dir>/<pid>/exports/`.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'get_review_notes',
        'description': (
            'Fetch timestamped review notes for a specific work via GET /api/review/<pid>/<wid>, '
            'including auto-resolved active clip/source_t/beat/caption/layer context, `review_url`, '
            '`approved` status, and structured Iraqi Arabic `agent_brief`.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id', 'work_id'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Exact work ID whose review notes should be retrieved.',
                },
                'status': {
                    'type': 'string',
                    'enum': ['open', 'all'],
                    'default': 'open',
                    'description': 'Filter returned notes to only open notes (`open`, default) or all notes (`all`).',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'resolve_review_notes',
        'description': (
            'Mark one or more timestamped review notes as resolved (with a concise resolution summary) '
            'or re-open them (`reopen: true`) via POST /api/review/<pid>/<wid>/resolve.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id', 'work_id', 'note_ids'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Exact work ID owning the review notes.',
                },
                'note_ids': {
                    'type': 'array',
                    'minItems': 1,
                    'items': {'type': 'string'},
                    'description': 'List of review note IDs (e.g. ["rn_abc123..."]) to resolve or re-open.',
                },
                'resolution': {
                    'type': 'string',
                    'default': '',
                    'description': 'Concise summary of the applied revision (used when resolving notes).',
                },
                'reopen': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Set true to re-open previously resolved notes instead of marking resolved.',
                },
                'save_to_learnings': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Automatically append resolved note preferences into project LEARNINGS.md memory so future videos remember what the user liked/fixed (default true when resolving).',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'extract_style_pack',
        'description': (
            'Analyze a read-only local reference video, project asset (`project_id` + `asset_id`), '
            'or public unauthenticated URL via POST /api/extract-style to synthesize and save a custom '
            'Style Pack under `<data_dir>/style-packs/` plus a labeled `contact_sheet_path` PNG for visual inspection.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['name'],
            'properties': {
                'name': {
                    'type': 'string',
                    'description': 'Human-readable Arabic or English display name for the new custom Style Pack.',
                },
                'video_path': {
                    'type': 'string',
                    'description': 'Optional local absolute path to a reference video file (read-only).',
                },
                'project_id': {
                    'type': 'string',
                    'description': 'Optional project ID or unique name (paired with `asset_id`).',
                },
                'asset_id': {
                    'type': 'string',
                    'description': 'Optional video asset ID inside `project_id` to use as reference.',
                },
                'url': {
                    'type': 'string',
                    'description': 'Optional public unauthenticated http(s) reference video URL (gated/login URLs rejected).',
                },
                'pack_id': {
                    'type': 'string',
                    'description': 'Optional custom pack slug (sanitized to `custom-<slug>`; built-in IDs protected).',
                },
                'respect_brand_memory': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Preserve per-project brand palette precedence over extracted colors (default true).',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'qa_check_export',
        'description': (
            'Run automated read-only Export QA via POST /api/export-qa returning pass/warn/fail checks '
            '(BT.709 stream metadata + faststart, black frames, frozen frames, audio loudness/clipping, '
            'and source-to-export color fidelity).'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id', 'work_id'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Exact work ID whose export should be inspected.',
                },
                'export_version': {
                    'type': 'string',
                    'description': 'Optional specific export version identifier (defaults to latest export of that work).',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'audit_transcript',
        'description': (
            'Audit a cached local asset transcript via POST /api/audit-transcript for Whisper boilerplate '
            'hallucinations, stuck repetition loops, collapsed/invalid timestamps, impossible speech bursts, '
            'and high `needs_review` ratios without fabricating replacement speech.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id', 'asset_id'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'asset_id': {
                    'type': 'string',
                    'description': 'Source media asset ID whose cached transcript should be audited.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'elevenlabs_status',
        'description': (
            'Check ElevenLabs integration readiness on the local Sadeq Studio server via '
            'GET /api/elevenlabs/status (reports configured boolean, @elevenlabs/elevenlabs-js SDK '
            'availability/version, default models, and hosted MCP URL without ever exposing ELEVENLABS_API_KEY).'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {},
            'additionalProperties': False,
        },
    },
    {
        'name': 'elevenlabs_list_voices',
        'description': (
            'List available ElevenLabs voices via GET /api/elevenlabs/voices with optional '
            'category (e.g. "premade") and search filters.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'category': {
                    'type': 'string',
                    'description': 'Optional voice category filter (e.g. "premade", "cloned", "generated").',
                },
                'search': {
                    'type': 'string',
                    'description': 'Optional case-insensitive substring filter over voice name, description, and labels.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'elevenlabs_generate_voiceover',
        'description': (
            'Generate an ElevenLabs TTS voiceover via POST /api/elevenlabs/tts (defaults to model '
            'eleven_v4 and pre-made voice George JBFqnCBsd6RMkjVDRZzb), save strictly under '
            '<SADEQ_DATA_DIR>/<project_id>/voiceovers/, import into voiceover.py (48kHz WAV), '
            'and optionally attach to the active work.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id', 'text'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'text': {
                    'type': 'string',
                    'description': 'Voiceover script text to synthesize (1..5000 characters).',
                },
                'voice_id': {
                    'type': 'string',
                    'description': 'ElevenLabs voice ID (default: JBFqnCBsd6RMkjVDRZzb — George).',
                },
                'model_id': {
                    'type': 'string',
                    'description': 'ElevenLabs TTS model ID (default: eleven_v4).',
                },
                'language_code': {
                    'type': 'string',
                    'description': 'Optional ISO 639-1 language code (e.g. "ar", "en"; ignored on eleven_multilingual_v2).',
                },
                'stability': {
                    'type': 'number',
                    'description': 'Optional voice stability (0.0..1.0).',
                },
                'similarity_boost': {
                    'type': 'number',
                    'description': 'Optional voice similarity boost (0.0..1.0).',
                },
                'output_format': {
                    'type': 'string',
                    'description': 'Optional ElevenLabs output format (default: mp3_44100_128).',
                },
                'apply_text_normalization': {
                    'type': 'string',
                    'enum': ['auto', 'on', 'off'],
                    'description': 'Optional text normalization mode ("auto", "on", or "off").',
                },
                'attach': {
                    'type': 'boolean',
                    'description': 'Attach generated voiceover to the active work immediately (default: true).',
                },
                'offset': {
                    'type': 'number',
                    'description': 'Optional timeline start offset in seconds when attaching.',
                },
                'gain': {
                    'type': 'number',
                    'description': 'Optional voiceover gain (0.0..1.0) when attaching.',
                },
                'original_gain': {
                    'type': 'number',
                    'description': 'Optional original footage audio gain (0.0..1.0) when attaching.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Optional active work ID conflict guard.',
                },
                'base_fingerprint': {
                    'type': 'string',
                    'description': 'Optional edit fingerprint conflict guard.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'elevenlabs_generate_sfx',
        'description': (
            'Generate an ElevenLabs sound effect via POST /api/elevenlabs/sfx (defaults to model '
            'eleven_text_to_sound_v3), save strictly under <SADEQ_DATA_DIR>/<project_id>/sfx/, '
            'and optionally append to the active work Timeline v2 audio_tracks.sfx.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id', 'prompt'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'prompt': {
                    'type': 'string',
                    'description': 'Text description of the desired sound effect (1..2000 characters).',
                },
                'duration_seconds': {
                    'type': 'number',
                    'description': 'Optional target duration in seconds (0.5..30.0; omit for auto).',
                },
                'prompt_influence': {
                    'type': 'number',
                    'description': 'Optional prompt adherence (0.0..1.0; default ~0.3).',
                },
                'loop': {
                    'type': 'boolean',
                    'description': 'Generate a seamlessly looping sound effect (default: false).',
                },
                'model_id': {
                    'type': 'string',
                    'description': 'ElevenLabs SFX model ID (default: eleven_text_to_sound_v3).',
                },
                'output_format': {
                    'type': 'string',
                    'description': 'Optional ElevenLabs output format (default: mp3_44100_128).',
                },
                'attach': {
                    'type': 'boolean',
                    'description': 'Append generated SFX to active work audio_tracks.sfx (default: true).',
                },
                'at': {
                    'type': 'number',
                    'description': 'Timeline placement timestamp in seconds when attaching (default: 0.0).',
                },
                'volume_db': {
                    'type': 'number',
                    'description': 'Mix level in dBFS (-40.0..0.0; default: -20.0).',
                },
                'pitch_jitter': {
                    'type': 'number',
                    'description': 'Optional pitch variance ratio (0.0..0.15; default: 0.0).',
                },
                'sfx_id': {
                    'type': 'string',
                    'description': 'Optional safe SFX identifier (alphanumeric/underscore/hyphen).',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Optional active work ID conflict guard.',
                },
                'base_fingerprint': {
                    'type': 'string',
                    'description': 'Optional edit fingerprint conflict guard.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'analyze_reference_link',
        'description': (
            'Run the fast 7-layer Reference Link Reverse-Engineering Gateway via '
            'POST /api/reference-gateway/analyze on a public unauthenticated URL '
            '(Pinterest pin.it/pinterest.com, YouTube/Shorts, Vimeo, direct MP4/MOV), '
            'local read-only video_path, or project_id+asset_id. Returns all 7 forensic layers '
            '(video/pacing/cuts, color/mood/headroom, Apple Vision Arabic+English OCR, local audio '
            'LUFS/BPM/beat-sync/SFX forensics, optional Whisper speech/prosody, archetype & saved '
            'Custom Style Pack, clone_blueprint + Arabic summary_ar) plus local hook_strip_path '
            '(0-6s @ 2fps) and contact_sheet_path PNGs for direct frame inspection. '
            'Never bypasses login/paywalls/CAPTCHAs; source media stays strictly read-only.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'url': {
                    'type': 'string',
                    'description': (
                        'Optional public unauthenticated http(s) reference video URL '
                        '(Pinterest pin.it/pinterest.com/pin/, YouTube/Shorts, Vimeo, or direct .mp4/.mov).'
                    ),
                },
                'video_path': {
                    'type': 'string',
                    'description': 'Optional local absolute path to a reference video file (read-only).',
                },
                'project_id': {
                    'type': 'string',
                    'description': 'Optional project ID (12-char hex) or unique project name (paired with asset_id).',
                },
                'asset_id': {
                    'type': 'string',
                    'description': 'Optional video asset ID inside project_id to analyze as reference.',
                },
                'name': {
                    'type': 'string',
                    'description': 'Optional human-readable Arabic or English name for the reference and synthesized Style Pack.',
                },
                'pack_id': {
                    'type': 'string',
                    'description': 'Optional custom Style Pack slug (sanitized to custom-<slug>; built-in IDs protected).',
                },
                'run_ocr': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Run native Apple Vision Arabic+English on-screen text OCR (default true).',
                },
                'run_audio_dsp': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Run local audio forensics for LUFS, BPM, beat-sync, music bed, bass drops, and SFX cues (default true).',
                },
                'run_asr': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Run local Whisper speech transcription & prosody analysis when .venv-asr is available (default true).',
                },
                'save_style_pack': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Synthesize and persist a reusable Custom Style Pack under <data_dir>/style-packs/ (default true).',
                },
                'respect_brand_memory': {
                    'type': 'boolean',
                    'default': True,
                    'description': 'Preserve per-project brand palette precedence over extracted reference colors (default true).',
                },
                'keep_video': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Keep a local cached copy of the reference video under .render-cache/reference-gateway/<ref_id>/source_ref.mp4 so verify_reference_parity can later run closed-loop visual & motion diff verification (default false).',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'apply_reference_style',
        'description': (
            'Compile an analyzed reference\'s editing DNA (ref_id from analyze_reference_link or '
            'explicit style_pack) onto a Sadeq Studio project\'s OWN real footage and aligned transcripts '
            'via POST /api/reference-gateway/apply into a 100% editable Timeline v2 work. '
            'Enforces all 4 conflict tokens (work_id, memory_revision, base_fingerprint, asset_fingerprints), '
            'preserves manual locked: true layers and project-memory brand colors, mirrors '
            'base_fingerprint <-> edit_fingerprint, and NEVER copies reference speech, footage, or claims.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': [
                'project_id',
                'asset_ids',
                'memory_revision',
                'base_fingerprint',
                'asset_fingerprints',
            ],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'ref_id': {
                    'type': 'string',
                    'description': 'Analyzed reference ID returned by analyze_reference_link (provide ref_id or style_pack).',
                },
                'style_pack': {
                    'type': 'string',
                    'description': 'Optional built-in or custom Style Pack ID override/fallback.',
                },
                'asset_ids': {
                    'type': 'array',
                    'minItems': 1,
                    'maxItems': 12,
                    'items': {'type': 'string'},
                    'description': 'User project asset IDs (1..12) to compile using the reference editing rhythm and style.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Omit to create a NEW independent work; supply exact open work_id to revise preserving locked layers.',
                },
                'memory_revision': {
                    'type': 'integer',
                    'description': 'Exact memory_revision conflict token from get_work_context.',
                },
                'base_fingerprint': {
                    'type': 'string',
                    'description': 'Exact base_fingerprint conflict token from get_work_context.',
                },
                'asset_fingerprints': {
                    'type': 'object',
                    'additionalProperties': {'type': 'string'},
                    'description': 'Exact asset_fingerprints conflict map from get_work_context.',
                },
                'aspect': {
                    'type': 'string',
                    'enum': ['9:16', '16:9'],
                    'default': '9:16',
                    'description': 'Target canvas aspect ratio ("9:16" or "16:9").',
                },
                'custom_headline': {
                    'type': 'string',
                    'maxLength': 64,
                    'description': 'Optional grounded Arabic/English opening headline override (never copied from reference).',
                },
                'custom_kicker': {
                    'type': 'string',
                    'maxLength': 40,
                    'description': 'Optional short kicker text above the opening headline.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'verify_reference_parity',
        'description': (
            'Run Sadeq Studio\'s native closed-loop Motion, Easing & Audio/SFX Parity verification '
            'comparing a reference video (ref_id or reference_path) against a rendered Sadeq Studio '
            'export (project_id/work_id or clone_path) via POST /api/reference-gateway/verify-parity. '
            'Measures temporal motion-rhythm similarity, sub-frame timing lag (ms), easing/spring '
            'burst profiles (snap_cut, easeOutCubic, easeInOut_bell, spring_overshoot), audio/SFX '
            'envelope sync, luminance-arc match, blurred structural similarity, pinpointed Arabic '
            'drift suggestions, and generates a 3-row REF | CLONE | DIFF visual proof sheet PNG '
            'under <data_dir>/.render-cache/ (source media strictly read-only).'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'ref_id': {
                    'type': 'string',
                    'description': 'Analyzed reference ID from analyze_reference_link (kept video or local source path).',
                },
                'reference_path': {
                    'type': 'string',
                    'description': 'Optional absolute local path to the reference video (read-only).',
                },
                'clone_path': {
                    'type': 'string',
                    'description': 'Optional absolute local path to the rendered clone/export MP4 (read-only).',
                },
                'project_id': {
                    'type': 'string',
                    'description': 'Optional Sadeq Studio project ID or unique name (resolves latest exported MP4 when clone_path is omitted).',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Optional work ID inside project_id to select that work\'s latest export.',
                },
                'export_version': {
                    'type': 'string',
                    'description': 'Optional specific export version (e.g. v3) inside project_id.',
                },
                'sample_fps': {
                    'type': 'number',
                    'minimum': 4,
                    'maximum': 20,
                    'default': 10,
                    'description': 'Temporal sampling rate in fps for motion/easing curve extraction (4..20, default 10).',
                },
                'sheet_frames': {
                    'type': 'integer',
                    'minimum': 4,
                    'maximum': 12,
                    'default': 8,
                    'description': 'Number of comparison columns in the 3-row REF|CLONE|DIFF proof sheet (4..12, default 8).',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'list_all_videos',
        'description': (
            'Fetch the Global Video Hub snapshot (GET /api/hub) across ALL local Sadeq Studio projects '
            'and works so videos never get lost across chat sessions. Returns per-status counts '
            '(needs_review, in_progress, pending_send, ready, complete), per-project channels, open review '
            'notes counts, latest export versions, source_chat backlinks, and direct review_url / editor_url links.'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'status': {
                    'type': 'string',
                    'enum': ['all', 'needs_review', 'in_progress', 'approved', 'rejected', 'archived', 'pending_send', 'ready', 'complete'],
                    'default': 'all',
                    'description': 'Optional workflow status filter (default "all").',
                },
                'project_id': {
                    'type': 'string',
                    'description': 'Optional project ID or unique name to filter to a single project channel.',
                },
                'query': {
                    'type': 'string',
                    'description': 'Optional substring search across work titles, project names, and style packs.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'set_work_status',
        'description': (
            'Update a work\'s Global Video Hub workflow_status (in_progress | needs_review | ready | complete) '
            'and/or attach/update its originating source_chat backlink ({tool, label, url, conversation_id}) '
            'via POST /api/review/<pid>/<wid>/status so Sadeq can jump back to the original chat from /hub or /review.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['project_id', 'work_id'],
            'properties': {
                'project_id': {
                    'type': 'string',
                    'description': 'Project ID (12-char hex) or unique project name.',
                },
                'work_id': {
                    'type': 'string',
                    'description': 'Exact work ID to update.',
                },
                'workflow_status': {
                    'type': 'string',
                    'enum': ['in_progress', 'needs_review', 'approved', 'rejected', 'ready', 'complete'],
                    'description': 'Optional new workflow status.',
                },
                'source_chat': {
                    'type': 'object',
                    'properties': {
                        'tool': {'type': 'string', 'description': 'Agent/client label (e.g. "Antigravity", "Codex", "Claude Code").'},
                        'label': {'type': 'string', 'description': 'Short button text (e.g. "فتح محادثة الريل").'},
                        'url': {'type': 'string', 'description': 'Optional http(s):// or conversation:// link back to the originating chat.'},
                        'conversation_id': {'type': 'string', 'description': 'Optional originating conversation ID.'},
                    },
                    'additionalProperties': False,
                },
                'clear_source_chat': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Set true to remove an existing source_chat link.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'search_sfx_library',
        'description': (
            'Search Sadeq Studio\'s local real-SFX libraries (24 organic editorial Foley WAVs in studio-v4-editorial '
            '+ 320 CC0 48kHz/24-bit WAVs in wyzowl-sfx-kit + 18 ElevenLabs studio-v3 Foley WAVs) using Arabic or English '
            'visual-moment descriptions. Supports text_animation pairing (e.g. typewriter -> soft keystrokes, NEVER whoosh!) '
            'and returns exact sync_at_sec, under_voiceover_db, use_for, avoid_for warnings, and directly usable cue IDs.'
        ),
        'inputSchema': {
            'type': 'object',
            'required': ['query'],
            'properties': {
                'query': {
                    'type': 'string',
                    'description': 'Visual moment or SFX description in Arabic or English (e.g. "كتابة تايبرايتر", "تقليب صفحة", "انتقال ناعم").',
                },
                'category': {
                    'type': 'string',
                    'description': 'Optional category filter (e.g. "writing_typewriter", "paper_editorial", "organic_scene_foley", "musical_organic_accents", "whooshes").',
                },
                'text_animation': {
                    'type': 'string',
                    'enum': ['typewriter', 'pen_write', 'split_reveal', 'mask_rise', 'word_stagger', 'focus_expand', 'editorial_anchor', 'book_plate', 'whisper_hold'],
                    'description': 'Optional Arabic text animation type — enforces matched subtle SFX and forbids mismatched sounds (e.g. no whoosh on typewriter).',
                },
                'duration_sec': {
                    'type': 'number',
                    'description': 'Optional duration of the visual movement in seconds to match ideal fits_seconds.',
                },
                'under_voiceover': {
                    'type': 'boolean',
                    'default': False,
                    'description': 'Set true when the SFX sits underneath spoken voiceover (penalizes harsh sounds and returns under_voiceover_db).',
                },
                'avoid_terms': {
                    'type': 'array',
                    'items': {'type': 'string'},
                    'description': 'Optional contexts to avoid (checked against each sound\'s avoid_for rules).',
                },
                'library': {
                    'type': 'string',
                    'enum': ['all', 'editorial', 'wyzowl', 'studio-v3'],
                    'default': 'all',
                    'description': 'Which local library to search (default "all").',
                },
                'limit': {
                    'type': 'integer',
                    'minimum': 1,
                    'maximum': 25,
                    'default': 6,
                    'description': 'Maximum number of ranked picks to return.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'audit_audio_with_ears',
        'description': (
            'Give the agent real offline AI Ears (Earshot CLAP + AudioSet listening models) to hear and critique '
            'any local audio file or exported video strictly read-only. Supports mode="status" (check earshot & '
            'library health), "full" (describe + realness + launch-film critique in one warm run), "realness" '
            '(detect real studio recording vs synthetic beep), "describe", "critique", "timeline", "match", or "ab".'
        ),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'mode': {
                    'type': 'string',
                    'enum': ['full', 'describe', 'realness', 'critique', 'timeline', 'match', 'ab', 'status'],
                    'default': 'full',
                    'description': 'Listening mode (default "full"). Use "status" without media_path to inspect ears & SFX libraries.',
                },
                'media_path': {
                    'type': 'string',
                    'description': 'Absolute path to local audio/video file (.wav, .mp3, .mp4, .mov) to listen to read-only.',
                },
                'video_path': {
                    'type': 'string',
                    'description': 'Optional video file path for cut-to-SFX sync scoring when media_path is a separate WAV.',
                },
                'query': {
                    'type': 'string',
                    'description': 'Plain-English target sound description (required for mode="match", optional for mode="ab").',
                },
                'alts': {
                    'type': 'array',
                    'items': {'type': 'string'},
                    'description': 'Optional contrasting alternative sound descriptions for mode="match".',
                },
                'compare_path': {
                    'type': 'string',
                    'description': 'Second audio/video path for side-by-side listening comparison (required for mode="ab").',
                },
                'sheet_out_path': {
                    'type': 'string',
                    'description': 'Optional output PNG path for an annotated Earshot audio+frame visual sheet.',
                },
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'curate_style_pack',
        'description': 'List all 52 Style Packs + 6 Visual Tricks with curation status or record Sadeq approval/rejection before codegen.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'style_id': {'type': 'string', 'description': 'Style pack ID when saving a decision; omit to list full catalog.'},
                'decision': {'type': 'string', 'enum': ['approved_for_codegen', 'rejected', 'pending_review']},
                'note': {'type': 'string'},
                'refresh': {'type': 'boolean', 'default': False},
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'export_premiere_bundle',
        'description': 'Export an open-tracks Adobe Premiere Pro & Sadeq Flow bundle (FCP7 sequence.xml, import_to_premiere.jsx, sadeq_flow_manifest.json, separated audio stems, optional ProRes 4444 alpha).',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'project_id': {'type': 'string'},
                'work_id': {'type': 'string'},
                'render_prores_alpha': {'type': 'boolean', 'default': False},
            },
            'required': ['project_id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'list_3d_glb_library',
        'description': 'List the local categorized 360-degree PBR .glb 3D studio library or convert an RGBA cutout PNG into a rotatable 3D relief .glb.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'image_path': {'type': 'string', 'description': 'Optional RGBA PNG path to convert into a 3D relief .glb.'},
                'name': {'type': 'string'},
                'grid': {'type': 'integer', 'default': 64},
                'thickness': {'type': 'number', 'default': 0.28},
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'track_planar_surface',
        'description': 'Run 3D planar perspective homography tracking (Lucas-Kanade + RANSAC + CSS matrix3d) on real video and optionally composite an RGBA overlay.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'video_path': {'type': 'string'},
                'quad': {'type': 'array', 'items': {'type': 'array', 'items': {'type': 'number'}}},
                'anchor_frame': {'type': 'integer', 'default': 0},
                'max_frames': {'type': 'integer'},
                'smooth_window': {'type': 'integer', 'default': 5},
                'overlay_rgba_path': {'type': 'string'},
                'out_mp4': {'type': 'string'},
                'opacity': {'type': 'number', 'default': 1.0},
            },
            'required': ['video_path'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'render_bezier_speedramp',
        'description': 'Render a smooth C1 Cubic-Bezier Optical-Flow speed-ramp (DIS bidirectional slow-mo synthesis + velocity shutter blur) or evaluate a speed curve.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'video_path': {'type': 'string'},
                'out_mp4': {'type': 'string'},
                'keyframes': {'type': 'array', 'items': {'type': 'object'}},
                'out_duration_sec': {'type': 'number'},
                'out_fps': {'type': 'number', 'default': 60.0},
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'correct_iraqi_transcript',
        'description': 'Apply 180-rule contextual Iraqi dialect ASR post-correction (preserving exact word timestamps and Iraqi چ/گ orthography) or direct Iraqi VO prosody.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'mode': {'type': 'string', 'enum': ['correct', 'prosody'], 'default': 'correct'},
                'text': {'type': 'string'},
                'transcript': {'type': 'object'},
                'project_id': {'type': 'string'},
                'project_terms': {'type': 'array', 'items': {'type': 'string'}},
                'persona': {'type': 'string', 'default': 'confident_modern_iraqi'},
                'pace': {'type': 'string', 'default': 'balanced'},
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'generate_abc_hooks',
        'description': 'Generate 3 distinct Iraqi first-3-second Hook Variants (A contrarian, B proof-first, C Iraqi pain question) + 9:16/4:5/1:1 safe-zone layouts.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'topic_ar': {'type': 'string'},
                'style_pack': {'type': 'string', 'default': 'custom-infinite-spatial-3d-canvas'},
                'offer_or_cta': {'type': 'string', 'default': 'اكتب AI بالتعليقات'},
                'core_benefit': {'type': 'string', 'default': ''},
                'placements': {'type': 'array', 'items': {'type': 'string'}},
            },
            'required': ['topic_ar'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'record_campaign_outcome',
        'description': 'Record real Meta Ads / Reels retention outcomes, diagnose drop-off seconds, or inspect the empirical Iraqi Style Pack leaderboard.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'mode': {'type': 'string', 'enum': ['record', 'leaderboard', 'diagnose'], 'default': 'leaderboard'},
                'project_id': {'type': 'string'},
                'work_id': {'type': 'string'},
                'style_pack': {'type': 'string'},
                'hook_variant': {'type': 'string'},
                'platform': {'type': 'string'},
                'views': {'type': 'integer'},
                'hold_3s_pct': {'type': 'number'},
                'watch_50_pct': {'type': 'number'},
                'avg_watch_sec': {'type': 'number'},
                'video_duration_sec': {'type': 'number'},
                'dropoff_sec': {'type': 'number'},
                'ctr_pct': {'type': 'number'},
                'cpa_usd': {'type': 'number'},
                'roas': {'type': 'number'},
                'cod_orders_iraq': {'type': 'integer'},
                'comment_keyword_count': {'type': 'integer'},
                'timeline': {'type': 'array', 'items': {'type': 'object'}},
                'layers': {'type': 'array', 'items': {'type': 'object'}},
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'turbo_batch_pipeline',
        'description': 'Control the balanced Turbo Parallel Pipeline (1 Heavy GPU Slot + 3 Light CPU/Audio Slots, chained SHA-256 stage cache, <4s Draft Steering Gate, Turbo JSON & Hero Custom modes): queue, submit, batch, steer, promote, or cancel.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'action': {'type': 'string', 'enum': ['queue', 'submit', 'batch', 'steer', 'promote', 'cancel'], 'default': 'queue'},
                'job_id': {'type': 'string'},
                'spec': {'type': 'object'},
                'jobs': {'type': 'array', 'items': {'type': 'object'}},
                'patch': {'type': 'object'},
                'rerun_from_stage': {'type': 'string'},
                'force_clean': {'type': 'boolean', 'default': False},
                'auto_master': {'type': 'boolean', 'default': False},
            },
            'additionalProperties': False,
        },
    },
]


# ---------------------------------------------------------------------------
# Tool Dispatcher & MCP JSON-RPC 2.0 Server
# ---------------------------------------------------------------------------

def _extract_prosody_text(record: dict[str, Any] | None) -> str | None:
    if not isinstance(record, dict):
        return None
    tr = record.get('transcript')
    if not isinstance(tr, dict):
        return None
    if isinstance(tr.get('annotated_transcript'), str) and tr['annotated_transcript'].strip():
        return tr['annotated_transcript']
    prosody = tr.get('prosody')
    if isinstance(prosody, dict) and isinstance(prosody.get('annotated_transcript'), str) and prosody['annotated_transcript'].strip():
        return prosody['annotated_transcript']
    words = tr.get('words')
    if isinstance(words, list) and words and _prosody_align is not None:
        try:
            formatted = _prosody_align.format_prosody_transcript(words)
            if isinstance(formatted, str) and formatted.strip():
                return formatted
        except Exception:
            pass
    segments = tr.get('segments')
    if isinstance(segments, list) and segments:
        lines = []
        for seg in segments[:200]:
            if isinstance(seg, dict) and str(seg.get('text', '')).strip():
                lines.append(f'[{float(seg.get("start", 0.0)):.2f}-{float(seg.get("end", 0.0)):.2f}] {str(seg["text"]).strip()}')
        if lines:
            return '\n'.join(lines)
    if isinstance(tr.get('text'), str) and tr['text'].strip():
        return tr['text']
    return None


def _extract_safe_zones(record: dict[str, Any] | None) -> dict[str, Any]:
    default_zones: dict[str, Any] = {
        'chest_caption_safe_zone': {
            'y_min_pct': 56.0,
            'y_max_pct': 70.0,
            'x_max_pct': 85.0,
            'default_y_pct': 63.0,
        },
        'face_box': None,
        'card_zones': None,
        'p5_black_rgb': None,
        'p95_white_rgb': None,
    }
    if not isinstance(record, dict):
        return default_zones
    anchors = record.get('visual_anchors') or record.get('safe_zones') or record.get('face_safe_zones')
    if isinstance(anchors, dict):
        out = dict(default_zones)
        for key in ('face_box', 'card_zones', 'p5_black_rgb', 'p95_white_rgb', 'warmth_shift', 'chest_caption_safe_zone'):
            if key in anchors and anchors[key] is not None:
                out[key] = anchors[key]
        return out
    if isinstance(record.get('face_box'), dict):
        default_zones['face_box'] = record['face_box']
    return default_zones


class SadeqStudioMCPServer:
    """MCP JSON-RPC 2.0 server dispatching 28 tools to local loopback Sadeq Studio."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        data_dir: str | Path | None = None,
        runtime_json_path: str | Path | None = None,
        timeout: float = 60.0,
        auto_start: bool | None = None,
    ) -> None:
        self.client = LoopbackStudioClient(
            base_url=base_url,
            timeout=timeout,
            auto_start=auto_start,
            runtime_json_path=runtime_json_path,
        )
        self.explicit_data_dir = Path(data_dir).expanduser().resolve() if data_dir else None
        self.runtime_json_path = Path(runtime_json_path).expanduser() if runtime_json_path is not None else None
        self._tool_map = {t['name']: t for t in TOOLS}

    def ensure_studio_ready(self, *, force_check: bool = False, trigger: str = 'call') -> dict[str, Any]:
        return self.client.check_or_start_studio(force_check=force_check, trigger=trigger)

    def _editor_url(self, pid: str, work_id: str | None = None) -> str:
        base = f'{self.client.base_url}/?project={pid}'
        return f'{base}&work={work_id}' if work_id else base

    def _review_url(self, pid: str, work_id: str | None = None) -> str | None:
        if not pid or not work_id:
            return None
        return f'{self.client.base_url}/review/{pid}/{work_id}'

    def _resolve_data_dir(self, project: dict[str, Any] | None = None) -> Path:
        return resolve_data_dir(
            self.explicit_data_dir,
            project=project,
            runtime_json_path=self.runtime_json_path,
        )

    # --- Tool Implementations ---

    def _tool_list_projects(self, _args: dict[str, Any]) -> dict[str, Any]:
        rows = self.client.get('/api/projects')
        if isinstance(rows, dict) and isinstance(rows.get('projects'), list):
            projects = rows['projects']
        elif isinstance(rows, list):
            projects = rows
        else:
            projects = []
        return {'ok': True, 'count': len(projects), 'projects': projects}

    def _tool_search_media(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        query = str(args.get('query', '') or '')
        limit = max(1, min(100, int(args.get('limit', 20))))
        qs = urllib.parse.urlencode({'q': query, 'limit': str(limit)})
        try:
            res = self.client.get(f'/api/search-media/{pid}?{qs}')
            if isinstance(res, dict):
                res.setdefault('ok', True)
                res.setdefault('project_id', pid)
                return res
            return {'ok': True, 'project_id': pid, 'query': query, 'results': res}
        except StudioHTTPError as exc:
            if exc.status != 404:
                raise
            # Graceful fallback for older Studio instances without /api/search-media
            proj_resp = self.client.get(f'/api/project/{pid}')
            p = proj_resp.get('project', proj_resp)
            key = _normalize_text(query)
            analyses = p.get('video_analyses') or {}
            matches = []
            for asset in p.get('assets', []):
                rec = analyses.get(asset.get('id')) or {}
                analysis_obj = rec.get('analysis') if isinstance(rec.get('analysis'), dict) else {}
                rec_summary = rec.get('summary') or analysis_obj.get('summary')
                haystack = _normalize_text(' '.join([
                    str(asset.get('name', '')),
                    str(rec_summary or ''),
                    str((rec.get('transcript') or {}).get('text', '') if isinstance(rec.get('transcript'), dict) else ''),
                ]))
                if not key or key in haystack:
                    matches.append({
                        'asset_id': asset.get('id'),
                        'name': asset.get('name'),
                        'duration': asset.get('duration'),
                        'analysis_status': asset.get('analysis_status'),
                        'speech_status': asset.get('speech_status'),
                        'summary': rec_summary,
                    })
            return {
                'ok': True,
                'project_id': pid,
                'query': query,
                'matched': len(matches),
                'results': matches[:limit],
            }

    def _tool_get_work_context(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        proj_resp = self.client.get(f'/api/project/{pid}')
        p = proj_resp.get('project') if isinstance(proj_resp, dict) and 'project' in proj_resp else proj_resp
        if not isinstance(p, dict):
            raise ValueError('Unexpected /api/project response shape')

        try:
            health = self.client.get('/api/health')
        except Exception:
            health = {}

        assets_by_id = {a['id']: a for a in p.get('assets', []) if isinstance(a, dict) and 'id' in a}
        raw_ids = args.get('asset_ids')
        if raw_ids is None:
            inferred: list[str] = []
            for clip in (p.get('timeline') or []) + (p.get('v2_clips') or []):
                aid = clip.get('asset') if isinstance(clip, dict) else None
                if aid and aid in assets_by_id and aid not in inferred:
                    inferred.append(aid)
            selected_ids = inferred[:12]
        else:
            if not isinstance(raw_ids, list):
                raise ValueError('asset_ids must be a list of strings')
            selected_ids = list(dict.fromkeys(str(i) for i in raw_ids))
            if len(selected_ids) > 12:
                raise ValueError('Select at most 12 asset_ids per get_work_context call')
            missing = [i for i in selected_ids if i not in assets_by_id]
            if missing:
                raise ValueError(f'Unknown asset_id(s) for project {pid}: {missing}')

        include_tr = bool(args.get('include_transcripts', True))
        evidence: list[dict[str, Any]] = []
        asset_fingerprints: dict[str, str] = {}
        for aid in selected_ids:
            v_resp = self.client.get(f'/api/video/{pid}/{aid}')
            rec = v_resp.get('record') if isinstance(v_resp, dict) else None
            fp = str(v_resp.get('source_fingerprint', '')) if isinstance(v_resp, dict) else ''
            asset_fingerprints[aid] = fp
            entry: dict[str, Any] = {
                'asset': assets_by_id[aid],
                'stale': bool(v_resp.get('stale', False)) if isinstance(v_resp, dict) else False,
                'source_fingerprint': fp,
                'face_safe_zones': _extract_safe_zones(rec),
            }
            if include_tr:
                entry['speech_picks'] = v_resp.get('speech_picks') if isinstance(v_resp, dict) else None
                entry['prosody_transcript'] = _extract_prosody_text(rec)
                if isinstance(rec, dict):
                    analysis_obj = rec.get('analysis') if isinstance(rec.get('analysis'), dict) else {}
                    entry['summary'] = rec.get('summary') or analysis_obj.get('summary')
                    entry['transcript_status'] = (rec.get('transcript') or {}).get('status') if isinstance(rec.get('transcript'), dict) else None
            evidence.append(entry)

        active_work_id = p.get('active_work_id')
        mem_rev = (p.get('project_memory') or {}).get('revision') if isinstance(p.get('project_memory'), dict) else None
        base_fp = proj_resp.get('edit_fingerprint') or p.get('edit_fingerprint')

        return {
            'ok': True,
            'project_id': pid,
            'project_name': p.get('name'),
            'source': p.get('source'),
            'work_id': active_work_id,
            'active_work_id': active_work_id,
            'memory_revision': mem_rev,
            'base_fingerprint': base_fp,
            'asset_fingerprints': asset_fingerprints,
            'conflict_tokens': {
                'work_id': active_work_id,
                'memory_revision': mem_rev,
                'base_fingerprint': base_fp,
                'asset_fingerprints': asset_fingerprints,
            },
            'video_works': p.get('work_list', []),
            'identity': p.get('memory_view'),
            'memory_files': p.get('memory_files', []),
            'memory_warnings': p.get('memory_document_warnings', []),
            'available_renderers': health,
            'style_pack': p.get('style_pack'),
            'ratio': p.get('ratio', '9:16'),
            'renderer': p.get('renderer', 'hybrid'),
            'export_settings': p.get('export_settings'),
            'typography': p.get('typography'),
            'timeline': p.get('timeline', []),
            'v2_clips': p.get('v2_clips', []),
            'caption_track': p.get('caption_track'),
            'layers': p.get('layers', []),
            'audio_tracks': p.get('audio_tracks'),
            'film_finish': p.get('film_finish'),
            'voiceover': p.get('voiceover'),
            'voiceover_assets': p.get('voiceover_assets', []),
            'overlay_assets': p.get('overlay_assets', []),
            'edit_spec': p.get('edit_spec'),
            'selected_assets': selected_ids,
            'assets_evidence': evidence,
            'job': proj_resp.get('job', {}) if isinstance(proj_resp, dict) else {},
            'editor_url': self._editor_url(pid, active_work_id),
            'sadeq_taste_rules': (
                _taste_memory.compact_prompt_summary(self._resolve_data_dir(project=p))
                if _taste_memory is not None else None
            ),
        }

    def _tool_list_style_packs(self, args: dict[str, Any]) -> dict[str, Any]:
        params: dict[str, str] = {}
        pid: str | None = None
        if args.get('project_id'):
            pid = self.client.resolve_project_id(args['project_id'])
            params['project'] = pid
        if args.get('include_details'):
            params['details'] = '1'
        qs = ('?' + urllib.parse.urlencode(params)) if params else ''
        taste_digest = (
            _taste_memory.compact_prompt_summary(self._resolve_data_dir())
            if _taste_memory is not None else None
        )
        try:
            res = self.client.get(f'/api/style-packs{qs}')
            if isinstance(res, dict):
                res.setdefault('ok', True)
                if pid:
                    res.setdefault('project_id', pid)
                if taste_digest is not None:
                    res.setdefault('sadeq_taste_rules', taste_digest)
                return res
            if isinstance(res, list):
                return {'ok': True, 'project_id': pid, 'count': len(res), 'style_packs': res, 'sadeq_taste_rules': taste_digest}
            return {'ok': True, 'project_id': pid, 'style_packs': [], 'sadeq_taste_rules': taste_digest}
        except StudioHTTPError as exc:
            if exc.status != 404 or _style_packs is None:
                raise
            packs = _style_packs.list_style_packs(
                include_details=bool(args.get('include_details', False)),
                data_dir=self._resolve_data_dir(),
            )
            return {'ok': True, 'project_id': pid, 'count': len(packs), 'style_packs': packs, 'sadeq_taste_rules': taste_digest}

    def _tool_list_fonts(self, args: dict[str, Any]) -> dict[str, Any]:
        res = self.client.get('/api/fonts')
        if isinstance(res, dict) and isinstance(res.get('fonts'), list):
            fonts = res['fonts']
        elif isinstance(res, list):
            fonts = res
        else:
            fonts = []

        arabic_only = bool(args.get('arabic_only', False))
        query = _normalize_text(args.get('query', ''))
        filtered = []
        for f in fonts:
            if not isinstance(f, dict):
                continue
            if arabic_only and not f.get('arabic'):
                continue
            if query and query not in _normalize_text(f.get('family') or f.get('name', '')):
                continue
            filtered.append(f)

        return {'ok': True, 'count': len(filtered), 'fonts': filtered}

    def _tool_validate_spec(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        spec = args.get('spec')
        if not isinstance(spec, dict):
            raise ValueError('spec must be a JSON object')
        spec_copy = dict(spec)
        payload: dict[str, Any] = {
            'id': pid,
            'project_id': pid,
            'spec': spec_copy,
            'dry_run': True,
        }
        for key in ('work_id', 'memory_revision', 'base_fingerprint', 'asset_fingerprints'):
            if key in args and args[key] is not None:
                payload[key] = args[key]
                spec_copy.setdefault(key, args[key])
        try:
            res = self.client.post('/api/compile-spec', payload)
            if isinstance(res, dict):
                res.setdefault('dry_run', True)
                res.setdefault('errors', [])
                res.setdefault('warnings', [])
                res.setdefault('ok', not res['errors'])
                return res
            return {'ok': True, 'dry_run': True, 'errors': [], 'warnings': [], 'result': res}
        except StudioHTTPError as exc:
            if exc.status in (400, 409, 422) and isinstance(exc.payload, dict):
                errors = exc.payload.get('errors')
                if not isinstance(errors, list):
                    errors = [{
                        'field': exc.payload.get('field', ''),
                        'item_id': exc.payload.get('item_id'),
                        'message': exc.message,
                    }]
                return {
                    'ok': False,
                    'dry_run': True,
                    'status': exc.status,
                    'error': exc.message,
                    'errors': errors,
                    'warnings': exc.payload.get('warnings', []),
                }
            raise

    def _tool_compile_edit_spec(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        spec = args.get('spec')
        if not isinstance(spec, dict):
            raise ValueError('spec must be a JSON object')
        spec_copy = dict(spec)
        for key in ('work_id', 'memory_revision', 'base_fingerprint', 'asset_fingerprints'):
            if args.get(key) is not None:
                spec_copy.setdefault(key, args[key])
        payload: dict[str, Any] = {
            'id': pid,
            'project_id': pid,
            'spec': spec_copy,
            'dry_run': False,
            'memory_revision': args['memory_revision'],
            'base_fingerprint': args['base_fingerprint'],
            'asset_fingerprints': args['asset_fingerprints'],
        }
        if args.get('work_id') is not None:
            payload['work_id'] = args['work_id']
        if args.get('title') is not None:
            payload['title'] = args['title']

        res = self.client.post('/api/compile-spec', payload)
        if not isinstance(res, dict):
            return {'ok': True, 'project_id': pid, 'result': res}
        work_id = res.get('work_id') or (res.get('work') or {}).get('work_id') or args.get('work_id')
        fp = res.get('base_fingerprint') or res.get('edit_fingerprint')
        if fp:
            res.setdefault('base_fingerprint', fp)
            res.setdefault('edit_fingerprint', fp)
        res.setdefault('ok', True)
        res.setdefault('project_id', pid)
        if work_id:
            res.setdefault('work_id', work_id)
            res.setdefault('editor_url', self._editor_url(pid, work_id))
        return res

    def _tool_patch_beat(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        payload: dict[str, Any] = {
            'id': pid,
            'project_id': pid,
            'work_id': args['work_id'],
            'beat_id': args['beat_id'],
            'changes': args['changes'],
            'memory_revision': args['memory_revision'],
            'base_fingerprint': args['base_fingerprint'],
            'asset_fingerprints': args['asset_fingerprints'],
        }
        res = self.client.post('/api/patch-beat', payload)
        if not isinstance(res, dict):
            return {'ok': True, 'project_id': pid, 'work_id': args['work_id'], 'beat_id': args['beat_id'], 'result': res}
        fp = res.get('base_fingerprint') or res.get('edit_fingerprint')
        if fp:
            res.setdefault('base_fingerprint', fp)
            res.setdefault('edit_fingerprint', fp)
        res.setdefault('ok', True)
        res.setdefault('project_id', pid)
        res.setdefault('work_id', args['work_id'])
        res.setdefault('beat_id', args['beat_id'])
        res.setdefault('editor_url', self._editor_url(pid, args['work_id']))
        return res

    def _tool_render_preflight_sheet(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        payload: dict[str, Any] = {'id': pid, 'project_id': pid}
        for key in ('work_id', 'timestamps', 'width', 'height'):
            if key in args and args[key] is not None:
                payload[key] = args[key]
        res = self.client.post('/api/preflight-sheet', payload, timeout=120.0)
        if not isinstance(res, dict):
            return {'ok': True, 'project_id': pid, 'result': res}
        res.setdefault('ok', True)
        res.setdefault('project_id', pid)
        if args.get('work_id'):
            res.setdefault('work_id', args['work_id'])
        return res

    def _tool_generate_vision_matte(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        asset_id = str(args['asset_id'])
        payload: dict[str, Any] = {
            'id': pid,
            'project_id': pid,
            'asset_id': asset_id,
            'asset': asset_id,
            'quality': args.get('quality', 'accurate'),
            'force': bool(args.get('force', False)),
        }
        for key in ('start', 'end', 'width', 'height', 'fps'):
            if key in args and args[key] is not None:
                payload[key] = args[key]
        res = self.client.post('/api/vision-matte', payload, timeout=300.0)
        if not isinstance(res, dict):
            return {'ok': True, 'project_id': pid, 'asset_id': asset_id, 'result': res}
        res.setdefault('ok', True)
        res.setdefault('project_id', pid)
        res.setdefault('asset_id', asset_id)
        return res

    def _tool_export_work(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        work_id = args.get('work_id')
        if not work_id:
            # Resolve active work_id cleanly via lightweight status endpoint (or /api/project)
            try:
                st = self.client.get(f'/api/status/{pid}')
                if isinstance(st, dict):
                    work_id = st.get('active_work_id')
            except Exception:
                pass
            if not work_id:
                proj = self.client.get(f'/api/project/{pid}')
                p = proj.get('project', proj) if isinstance(proj, dict) else {}
                work_id = p.get('active_work_id')

        renderer = str(args.get('renderer', 'hybrid'))
        payload: dict[str, Any] = {
            'id': pid,
            'project_id': pid,
            'renderer': renderer,
        }
        if work_id:
            payload['work_id'] = work_id
        export_settings: dict[str, Any] = {}
        if args.get('resolution') is not None:
            payload['resolution'] = args['resolution']
            export_settings['resolution'] = args['resolution']
        if args.get('fps') is not None:
            payload['fps'] = int(args['fps'])
            export_settings['fps'] = int(args['fps'])
        if export_settings:
            payload['export_settings'] = export_settings

        start_res = self.client.post('/api/export', payload, timeout=120.0)
        wait = bool(args.get('wait', True))
        if not wait:
            return {
                'ok': True,
                'started': True,
                'completed': False,
                'project_id': pid,
                'work_id': work_id,
                'renderer': renderer,
                'job': start_res,
                'editor_url': self._editor_url(pid, work_id),
                'review_url': self._review_url(pid, work_id),
            }

        poll_interval = max(0.05, min(10.0, float(args.get('poll_interval_sec', 0.5))))
        timeout_sec = max(1.0, min(3600.0, float(args.get('timeout_sec', 600.0))))
        deadline = time.monotonic() + timeout_sec

        last_status: dict[str, Any] = start_res if isinstance(start_res, dict) else {}
        job: dict[str, Any] = last_status.get('job', last_status) if isinstance(last_status, dict) else {}

        # If start_res already completed synchronously, skip waiting
        def _is_running(status_obj: dict[str, Any], job_obj: dict[str, Any]) -> bool:
            if status_obj.get('running') is True:
                return True
            if job_obj.get('running') is True:
                return True
            st_val = str(job_obj.get('status') or status_obj.get('status') or '').lower()
            if st_val in ('running', 'queued', 'pending', 'rendering'):
                return True
            return False

        if _is_running(last_status, job):
            while True:
                st_resp = self.client.get(f'/api/status/{pid}')
                if isinstance(st_resp, dict):
                    last_status = st_resp
                    job = st_resp.get('job') if isinstance(st_resp.get('job'), dict) else st_resp
                if not _is_running(last_status, job):
                    break
                if time.monotonic() >= deadline:
                    return {
                        'ok': False,
                        'completed': False,
                        'timed_out': True,
                        'project_id': pid,
                        'work_id': work_id,
                        'renderer': renderer,
                        'job': job,
                        'editor_url': self._editor_url(pid, work_id),
                        'review_url': self._review_url(pid, work_id),
                    }
                time.sleep(poll_interval)

        # Fetch latest export record for this work
        latest_export = None
        if isinstance(last_status, dict) and isinstance(last_status.get('export'), dict):
            latest_export = last_status['export']
        else:
            try:
                proj_resp = self.client.get(f'/api/project/{pid}')
                p = proj_resp.get('project', proj_resp) if isinstance(proj_resp, dict) else {}
                exports = p.get('exports') if isinstance(p, dict) else []
                if isinstance(exports, list) and exports:
                    matching = [e for e in exports if not work_id or e.get('work_id') == work_id]
                    latest_export = matching[-1] if matching else exports[-1]
            except Exception:
                pass

        effective_work_id = work_id or (
            latest_export.get('work_id') if isinstance(latest_export, dict) else None
        )
        qa_summary = None
        if isinstance(latest_export, dict) and isinstance(latest_export.get('qa'), dict):
            qa_summary = latest_export['qa']
        elif isinstance(last_status, dict) and isinstance(last_status.get('qa'), dict):
            qa_summary = last_status['qa']
        elif isinstance(job, dict) and isinstance(job.get('qa'), dict):
            qa_summary = job['qa']

        job_error = job.get('error') if isinstance(job, dict) else None
        job_failed = bool(job_error) or str(job.get('status', '')).lower() in ('error', 'failed')
        out: dict[str, Any] = {
            'ok': not job_failed,
            'completed': True,
            'timed_out': False,
            'project_id': pid,
            'work_id': effective_work_id,
            'renderer': renderer,
            'error': job_error,
            'job': job,
            'export': latest_export,
            'editor_url': self._editor_url(pid, effective_work_id),
            'review_url': self._review_url(pid, effective_work_id),
        }
        if qa_summary is not None:
            out['qa'] = qa_summary
        return out

    def _tool_export_otio(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        proj_resp = self.client.get(f'/api/project/{pid}')
        project = proj_resp.get('project') if isinstance(proj_resp, dict) and 'project' in proj_resp else proj_resp
        if not isinstance(project, dict):
            raise ValueError('Unexpected /api/project response shape')
        project.setdefault('id', pid)

        data_dir = self._resolve_data_dir(project)
        work_id = args.get('work_id') or project.get('active_work_id')
        work_override = None
        if work_id and work_id != project.get('active_work_id'):
            # Load target work snapshot read-only without switching the active work in UI
            w_path = data_dir / pid / 'works' / str(work_id) / 'edit.json'
            if not w_path.is_file():
                raise ValueError(f'Work {work_id!r} snapshot not found under {data_dir / pid / "works"}')
            work_override = json.loads(w_path.read_text(encoding='utf-8'))
            work_override['work_id'] = work_id

        result = otio_export.export_work_to_otio(
            project,
            work_override,
            data_dir=data_dir,
            filename=args.get('filename'),
            fps=args.get('fps'),
        )
        result['editor_url'] = self._editor_url(pid, work_id)
        return result

    def _tool_get_review_notes(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        wid = str(args.get('work_id') or '').strip()
        if not wid:
            raise ValueError('work_id is required')
        status_filter = str(args.get('status') or 'open').strip().lower()
        if status_filter not in ('open', 'all'):
            raise ValueError(f'status must be "open" or "all" (got {status_filter!r})')

        res = self.client.get(f'/api/review/{pid}/{wid}')
        if not isinstance(res, dict):
            raise ValueError('Unexpected /api/review response shape')

        review = res.get('review') if isinstance(res.get('review'), dict) else {}
        agent_brief = res.get('agent_brief') if isinstance(res.get('agent_brief'), dict) else {}
        raw_notes = review.get('notes') if isinstance(review.get('notes'), list) else []

        # Merge freshly resolved live clip/beat/caption contexts from agent_brief onto note items
        ctx_by_id: dict[str, dict[str, Any]] = {}
        for item in agent_brief.get('notes_with_context') or []:
            if isinstance(item, dict) and item.get('id') and isinstance(item.get('context'), dict):
                ctx_by_id[str(item['id'])] = item['context']

        enriched_notes: list[dict[str, Any]] = []
        for note in raw_notes:
            if not isinstance(note, dict):
                continue
            copy_note = dict(note)
            nid = str(copy_note.get('id') or '')
            if nid in ctx_by_id:
                copy_note['context'] = ctx_by_id[nid]
            enriched_notes.append(copy_note)

        if status_filter == 'open':
            filtered_notes = [n for n in enriched_notes if n.get('status', 'open') != 'resolved']
        else:
            filtered_notes = enriched_notes

        open_count = sum(1 for n in enriched_notes if n.get('status', 'open') != 'resolved')
        resolved_count = sum(1 for n in enriched_notes if n.get('status') == 'resolved')

        raw_review_url = res.get('review_url')
        if isinstance(raw_review_url, str) and raw_review_url.startswith('/'):
            review_url = self.client.base_url + raw_review_url
        elif isinstance(raw_review_url, str) and raw_review_url.startswith('http://'):
            review_url = raw_review_url
        else:
            review_url = self._review_url(pid, wid)

        return {
            'ok': True,
            'project_id': pid,
            'project_name': res.get('project_name'),
            'work_id': wid,
            'work_title': res.get('work_title'),
            'style_pack': res.get('style_pack'),
            'status_filter': status_filter,
            'approved': bool(review.get('approved', False)),
            'approved_at': review.get('approved_at'),
            'approved_export': review.get('approved_export'),
            'open_count': open_count,
            'resolved_count': resolved_count,
            'total_count': len(enriched_notes),
            'notes': filtered_notes,
            'latest_export': res.get('latest_export'),
            'exports': res.get('exports', []),
            'agent_brief': agent_brief,
            'review_url': review_url,
            'editor_url': self._editor_url(pid, wid),
        }

    def _tool_resolve_review_notes(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        wid = str(args.get('work_id') or '').strip()
        if not wid:
            raise ValueError('work_id is required')

        raw_ids = args.get('note_ids')
        if isinstance(raw_ids, str):
            clean_ids = [raw_ids.strip()] if raw_ids.strip() else []
        elif isinstance(raw_ids, list):
            clean_ids = [str(i).strip() for i in raw_ids if str(i).strip()]
        else:
            raise ValueError('note_ids must be a non-empty list of note IDs')
        if not clean_ids:
            raise ValueError('note_ids must contain at least one note ID')

        reopen = bool(args.get('reopen', False))
        resolution = '' if reopen else str(args.get('resolution') or '').strip()
        target_status = 'open' if reopen else 'resolved'
        payload: dict[str, Any] = {
            'note_ids': clean_ids,
            'resolution': resolution,
            'reopen': reopen,
            'status': target_status,
            'save_to_learnings': bool(args.get('save_to_learnings', True)) and not reopen,
        }

        res = self.client.post(f'/api/review/{pid}/{wid}/resolve', payload)
        if not isinstance(res, dict):
            return {
                'ok': True,
                'project_id': pid,
                'work_id': wid,
                'note_ids': clean_ids,
                'reopen': reopen,
                'status': target_status,
                'review_url': self._review_url(pid, wid),
                'editor_url': self._editor_url(pid, wid),
                'result': res,
            }
        out = dict(res)
        out.setdefault('ok', True)
        out.setdefault('project_id', pid)
        out.setdefault('work_id', wid)
        out.setdefault('note_ids', clean_ids)
        out.setdefault('reopen', reopen)
        out.setdefault('status', target_status)
        out.setdefault('review_url', self._review_url(pid, wid))
        out.setdefault('editor_url', self._editor_url(pid, wid))
        return out

    def _tool_extract_style_pack(self, args: dict[str, Any]) -> dict[str, Any]:
        clean_name = str(args.get('name') or '').strip()
        if not clean_name:
            raise ValueError('name is required')

        video_path = str(args.get('video_path') or '').strip()
        url = str(args.get('url') or '').strip()
        raw_pid = str(args.get('project_id') or '').strip()
        asset_id = str(args.get('asset_id') or '').strip()

        if asset_id and not raw_pid:
            raise ValueError('project_id is required when asset_id is supplied')
        if raw_pid and not asset_id and not video_path and not url:
            raise ValueError('asset_id is required when extracting from a project asset')
        if not (video_path or url or (raw_pid and asset_id)):
            raise ValueError('Provide one of video_path, project_id+asset_id, or public url')

        pid = self.client.resolve_project_id(raw_pid) if raw_pid else None
        payload: dict[str, Any] = {
            'name': clean_name,
            'respect_brand_memory': bool(args.get('respect_brand_memory', True)),
        }
        if video_path:
            payload['video_path'] = video_path
        if pid:
            payload['project_id'] = pid
            payload['id'] = pid
        if asset_id:
            payload['asset_id'] = asset_id
        if url:
            payload['url'] = url
        if args.get('pack_id'):
            payload['pack_id'] = str(args['pack_id']).strip()

        res = self.client.post('/api/extract-style', payload, timeout=240.0)
        if not isinstance(res, dict):
            return {'ok': True, 'name': clean_name, 'result': res}

        out = dict(res)
        out.setdefault('ok', True)
        pack = out.get('pack') if isinstance(out.get('pack'), dict) else None
        if pack:
            out.setdefault('pack_id', pack.get('id'))
            if not out.get('contact_sheet_path') and pack.get('contact_sheet_path'):
                out['contact_sheet_path'] = pack['contact_sheet_path']
            if not out.get('metrics') and isinstance(pack.get('extracted_metrics'), dict):
                out['metrics'] = pack['extracted_metrics']
        cs_url = out.get('contact_sheet_url')
        if isinstance(cs_url, str) and cs_url.startswith('/'):
            out['contact_sheet_full_url'] = self.client.base_url + cs_url
        return out

    def _tool_qa_check_export(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        wid = str(args.get('work_id') or '').strip()
        if not wid:
            raise ValueError('work_id is required')

        payload: dict[str, Any] = {
            'id': pid,
            'project_id': pid,
            'work_id': wid,
        }
        if args.get('export_version'):
            payload['export_version'] = str(args['export_version']).strip()

        res = self.client.post('/api/export-qa', payload, timeout=180.0)
        if not isinstance(res, dict):
            return {
                'ok': True,
                'project_id': pid,
                'work_id': wid,
                'review_url': self._review_url(pid, wid),
                'editor_url': self._editor_url(pid, wid),
                'result': res,
            }
        out = dict(res)
        out.setdefault('ok', True)
        out.setdefault('project_id', pid)
        out.setdefault('work_id', wid)
        out.setdefault('review_url', self._review_url(pid, wid))
        out.setdefault('editor_url', self._editor_url(pid, wid))
        return out

    def _tool_audit_transcript(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        aid = str(args.get('asset_id') or '').strip()
        if not aid:
            raise ValueError('asset_id is required')

        payload: dict[str, Any] = {
            'id': pid,
            'project_id': pid,
            'asset_id': aid,
        }
        res = self.client.post('/api/audit-transcript', payload, timeout=60.0)
        if not isinstance(res, dict):
            return {'ok': True, 'project_id': pid, 'asset_id': aid, 'result': res}
        out = dict(res)
        out.setdefault('ok', True)
        out.setdefault('project_id', pid)
        out.setdefault('asset_id', aid)
        return out

    def _tool_elevenlabs_status(self, _args: dict[str, Any]) -> dict[str, Any]:
        res = self.client.get('/api/elevenlabs/status', timeout=20.0)
        if not isinstance(res, dict):
            return {'ok': True, 'result': res}
        out = dict(res)
        out.setdefault('ok', True)
        return out

    def _tool_elevenlabs_list_voices(self, args: dict[str, Any]) -> dict[str, Any]:
        qs: dict[str, str] = {}
        if args.get('category') is not None and str(args['category']).strip():
            qs['category'] = str(args['category']).strip()
        if args.get('search') is not None and str(args['search']).strip():
            qs['search'] = str(args['search']).strip()
        path = '/api/elevenlabs/voices'
        if qs:
            path += '?' + urllib.parse.urlencode(qs)
        res = self.client.get(path, timeout=45.0)
        if not isinstance(res, dict):
            return {'ok': True, 'voices': [], 'result': res}
        out = dict(res)
        out.setdefault('ok', True)
        return out

    def _tool_elevenlabs_generate_voiceover(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        text = str(args.get('text') or '').strip()
        if not text:
            raise ValueError('text is required')
        payload: dict[str, Any] = {
            'id': pid,
            'project_id': pid,
            'text': text,
            'attach': bool(args.get('attach', True)),
        }
        for key in (
            'voice_id', 'model_id', 'language_code', 'stability', 'similarity_boost',
            'output_format', 'apply_text_normalization', 'offset', 'gain',
            'original_gain', 'work_id', 'base_fingerprint',
        ):
            if key in args and args[key] is not None:
                payload[key] = args[key]
        res = self.client.post('/api/elevenlabs/tts', payload, timeout=180.0)
        if not isinstance(res, dict):
            return {'ok': True, 'project_id': pid, 'result': res}
        out = dict(res)
        out.setdefault('ok', True)
        out.setdefault('project_id', pid)
        wid = out.get('work_id') or args.get('work_id')
        out['editor_url'] = self._editor_url(pid, str(wid) if wid else None)
        return out

    def _tool_elevenlabs_generate_sfx(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        prompt = str(args.get('prompt') or '').strip()
        if not prompt:
            raise ValueError('prompt is required')
        payload: dict[str, Any] = {
            'id': pid,
            'project_id': pid,
            'prompt': prompt,
            'attach': bool(args.get('attach', True)),
        }
        for key in (
            'duration_seconds', 'prompt_influence', 'loop', 'model_id',
            'output_format', 'at', 'volume_db', 'pitch_jitter',
            'sfx_id', 'work_id', 'base_fingerprint',
        ):
            if key in args and args[key] is not None:
                payload[key] = args[key]
        res = self.client.post('/api/elevenlabs/sfx', payload, timeout=180.0)
        if not isinstance(res, dict):
            return {'ok': True, 'project_id': pid, 'result': res}
        out = dict(res)
        out.setdefault('ok', True)
        out.setdefault('project_id', pid)
        wid = out.get('work_id') or args.get('work_id')
        out['editor_url'] = self._editor_url(pid, str(wid) if wid else None)
        return out

    def _tool_analyze_reference_link(self, args: dict[str, Any]) -> dict[str, Any]:
        url = str(args.get('url') or '').strip()
        video_path = str(args.get('video_path') or '').strip()
        raw_pid = str(args.get('project_id') or '').strip()
        asset_id = str(args.get('asset_id') or '').strip()

        if asset_id and not raw_pid:
            raise ValueError('project_id is required when asset_id is supplied')
        if raw_pid and not asset_id and not video_path and not url:
            raise ValueError('asset_id is required when analyzing a project asset')
        if not (url or video_path or (raw_pid and asset_id)):
            raise ValueError('Provide one of url, video_path, or project_id+asset_id')

        pid = self.client.resolve_project_id(raw_pid) if raw_pid else None
        payload: dict[str, Any] = {
            'run_ocr': bool(args.get('run_ocr', True)),
            'run_audio_dsp': bool(args.get('run_audio_dsp', True)),
            'run_asr': bool(args.get('run_asr', True)),
            'save_style_pack': bool(args.get('save_style_pack', True)),
            'respect_brand_memory': bool(args.get('respect_brand_memory', True)),
            'keep_video': bool(args.get('keep_video', False)),
        }
        if url:
            payload['url'] = url
        if video_path:
            payload['video_path'] = video_path
        if pid:
            payload['project_id'] = pid
            payload['id'] = pid
        if asset_id:
            payload['asset_id'] = asset_id
        if args.get('name') is not None and str(args['name']).strip():
            payload['name'] = str(args['name']).strip()
        if args.get('pack_id') is not None and str(args['pack_id']).strip():
            payload['pack_id'] = str(args['pack_id']).strip()

        res = self.client.post('/api/reference-gateway/analyze', payload, timeout=300.0)
        if not isinstance(res, dict):
            return {'ok': True, 'result': res}

        out = dict(res)
        out.setdefault('ok', True)
        visuals = out.get('visuals') if isinstance(out.get('visuals'), dict) else {}
        if not out.get('hook_strip_path') and visuals.get('hook_strip_path'):
            out['hook_strip_path'] = visuals['hook_strip_path']
        if not out.get('contact_sheet_path') and visuals.get('contact_sheet_path'):
            out['contact_sheet_path'] = visuals['contact_sheet_path']

        hs_url = out.get('hook_strip_url')
        if isinstance(hs_url, str) and hs_url.startswith('/'):
            out['hook_strip_full_url'] = self.client.base_url + hs_url
        cs_url = out.get('contact_sheet_url')
        if isinstance(cs_url, str) and cs_url.startswith('/'):
            out['contact_sheet_full_url'] = self.client.base_url + cs_url

        saved_pack = out.get('saved_pack') if isinstance(out.get('saved_pack'), dict) else None
        if saved_pack and saved_pack.get('id'):
            out.setdefault('style_pack_id', saved_pack['id'])
            out.setdefault('pack_id', saved_pack['id'])
        return out

    def _tool_apply_reference_style(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        ref_id = str(args.get('ref_id') or '').strip()
        style_pack = str(args.get('style_pack') or '').strip()
        if not ref_id and not style_pack:
            raise ValueError('Provide ref_id or style_pack')

        raw_assets = args.get('asset_ids')
        if not isinstance(raw_assets, list) or not raw_assets:
            raise ValueError('asset_ids must be a non-empty list of project asset IDs')
        clean_assets = list(dict.fromkeys(str(a).strip() for a in raw_assets if str(a).strip()))
        if not clean_assets:
            raise ValueError('asset_ids must contain at least one valid asset ID')
        if len(clean_assets) > 12:
            raise ValueError('Select at most 12 asset_ids per apply_reference_style call')

        mem_rev = args.get('memory_revision')
        if isinstance(mem_rev, bool) or not isinstance(mem_rev, int):
            raise ValueError('memory_revision integer conflict token is required')
        base_fp = str(args.get('base_fingerprint') or '').strip()
        if not base_fp:
            raise ValueError('base_fingerprint conflict token is required')
        asset_fps = args.get('asset_fingerprints')
        if not isinstance(asset_fps, dict):
            raise ValueError('asset_fingerprints conflict map is required')

        aspect = str(args.get('aspect') or '9:16').strip()
        if aspect not in ('9:16', '16:9'):
            raise ValueError(f'aspect must be "9:16" or "16:9" (got {aspect!r})')

        payload: dict[str, Any] = {
            'id': pid,
            'project_id': pid,
            'asset_ids': clean_assets,
            'memory_revision': mem_rev,
            'base_fingerprint': base_fp,
            'asset_fingerprints': asset_fps,
            'aspect': aspect,
        }
        if ref_id:
            payload['ref_id'] = ref_id
        if style_pack:
            payload['style_pack'] = style_pack
        if args.get('work_id') is not None and str(args['work_id']).strip():
            payload['work_id'] = str(args['work_id']).strip()
        if args.get('custom_headline') is not None:
            payload['custom_headline'] = str(args['custom_headline'])
        if args.get('custom_kicker') is not None:
            payload['custom_kicker'] = str(args['custom_kicker'])

        res = self.client.post('/api/reference-gateway/apply', payload, timeout=120.0)
        if not isinstance(res, dict):
            return {'ok': True, 'project_id': pid, 'result': res}

        out = dict(res)
        wid = out.get('work_id') or (out.get('work') or {}).get('work_id') or payload.get('work_id')
        fp = out.get('base_fingerprint') or out.get('edit_fingerprint')
        if fp:
            out['base_fingerprint'] = fp
            out['edit_fingerprint'] = fp
        out.setdefault('ok', True)
        out.setdefault('project_id', pid)
        if wid:
            out.setdefault('work_id', str(wid))
            out.setdefault('editor_url', self._editor_url(pid, str(wid)))
        raw_review_url = out.get('review_url')
        if isinstance(raw_review_url, str) and raw_review_url.startswith('/'):
            out['review_url'] = self.client.base_url + raw_review_url
        elif not raw_review_url and wid:
            out['review_url'] = self._review_url(pid, str(wid))
        return out

    def _tool_verify_reference_parity(self, args: dict[str, Any]) -> dict[str, Any]:
        ref_id = str(args.get('ref_id') or '').strip()
        ref_path = str(args.get('reference_path') or '').strip()
        clone_path = str(args.get('clone_path') or '').strip()
        raw_pid = str(args.get('project_id') or '').strip()

        if not ref_id and not ref_path:
            raise ValueError('Provide ref_id or reference_path for the reference video')
        if not clone_path and not raw_pid:
            raise ValueError('Provide clone_path or project_id (with an exported video) to verify')

        payload: dict[str, Any] = {
            'sample_fps': float(args.get('sample_fps', 10.0)),
            'sheet_frames': int(args.get('sheet_frames', 8)),
        }
        if ref_id:
            payload['ref_id'] = ref_id
        if ref_path:
            payload['reference_path'] = ref_path
        if clone_path:
            payload['clone_path'] = clone_path
        if raw_pid:
            pid = self.client.resolve_project_id(raw_pid)
            payload['project_id'] = pid
            payload['id'] = pid
        if args.get('work_id') is not None and str(args['work_id']).strip():
            payload['work_id'] = str(args['work_id']).strip()
        if args.get('export_version') is not None and str(args['export_version']).strip():
            payload['export_version'] = str(args['export_version']).strip()

        res = self.client.post('/api/reference-gateway/verify-parity', payload, timeout=180.0)
        if not isinstance(res, dict):
            return {'ok': True, 'result': res}
        out = dict(res)
        out.setdefault('ok', True)
        ds_url = out.get('diff_sheet_url')
        if isinstance(ds_url, str) and ds_url.startswith('/'):
            out['diff_sheet_full_url'] = self.client.base_url + ds_url
        return out

    def _tool_list_all_videos(self, args: dict[str, Any]) -> dict[str, Any]:
        params: dict[str, str] = {}
        st = str(args.get('status') or '').strip()
        if st and st != 'all':
            params['status'] = st
        raw_pid = str(args.get('project_id') or '').strip()
        if raw_pid:
            params['project'] = self.client.resolve_project_id(raw_pid)
        q = str(args.get('query') or '').strip()
        if q:
            params['q'] = q
        path = '/api/hub' + (('?' + urllib.parse.urlencode(params)) if params else '')
        res = self.client.get(path)
        out = dict(res) if isinstance(res, dict) else {'ok': True, 'videos': []}
        out.setdefault('ok', True)
        out['hub_url'] = self.client.base_url + '/hub'
        videos = out.get('videos')
        if isinstance(videos, list):
            for v in videos:
                if not isinstance(v, dict):
                    continue
                if isinstance(v.get('review_url'), str) and v['review_url'].startswith('/'):
                    v['review_full_url'] = self.client.base_url + v['review_url']
                if isinstance(v.get('editor_url'), str) and v['editor_url'].startswith('/'):
                    v['editor_full_url'] = self.client.base_url + v['editor_url']
        return out

    def _tool_set_work_status(self, args: dict[str, Any]) -> dict[str, Any]:
        pid = self.client.resolve_project_id(args['project_id'])
        wid = str(args.get('work_id') or '').strip()
        if not wid:
            raise ValueError('work_id is required')
        payload: dict[str, Any] = {}
        if args.get('workflow_status') is not None:
            payload['workflow_status'] = str(args['workflow_status']).strip()
        if args.get('source_chat') is not None:
            payload['source_chat'] = args['source_chat']
        if args.get('clear_source_chat'):
            payload['clear_source_chat'] = True
        if not payload:
            raise ValueError('Provide workflow_status, source_chat, or clear_source_chat=true')
        res = self.client.post(f'/api/review/{pid}/{wid}/status', payload)
        out = dict(res) if isinstance(res, dict) else {'ok': True}
        out.setdefault('ok', True)
        out['project_id'] = pid
        out['work_id'] = wid
        out['hub_url'] = self.client.base_url + '/hub'
        out['review_url'] = self._review_url(pid, wid)
        return out

    def _tool_search_sfx_library(self, args: dict[str, Any]) -> dict[str, Any]:
        if _sound_design is None:
            raise RuntimeError('sound_design_engine module is unavailable')
        query = str(args.get('query') or '').strip()
        if not query:
            raise ValueError('query is required')
        return _sound_design.choose_sfx_for_moment(
            query,
            category=args.get('category'),
            duration_sec=args.get('duration_sec'),
            under_voiceover=bool(args.get('under_voiceover', False)),
            avoid_terms=args.get('avoid_terms'),
            library=str(args.get('library') or 'all'),
            limit=int(args.get('limit', 6)),
            text_animation=args.get('text_animation'),
            data_dir=self._resolve_data_dir(),
        )

    def _tool_audit_audio_with_ears(self, args: dict[str, Any]) -> dict[str, Any]:
        if _sound_design is None:
            raise RuntimeError('sound_design_engine module is unavailable')
        mode = str(args.get('mode') or 'full').strip().lower()
        if mode == 'status':
            return _sound_design.earshot_status(data_dir=self._resolve_data_dir())
        media_path = str(args.get('media_path') or '').strip()
        if not media_path:
            raise ValueError('media_path is required unless mode="status"')
        return _sound_design.audit_audio_with_ears(
            media_path,
            mode=mode,
            video_path=args.get('video_path'),
            query=args.get('query'),
            alts=args.get('alts'),
            compare_path=args.get('compare_path'),
            sheet_out_path=args.get('sheet_out_path'),
        )

    def _tool_curate_style_pack(self, args: dict[str, Any]) -> dict[str, Any]:
        sid = str(args.get('style_id') or '').strip()
        if sid and args.get('decision'):
            return self.client.post_json('/api/styles/curation', {
                'style_id': sid,
                'decision': args['decision'],
                'note': str(args.get('note') or ''),
            })
        qs = '?refresh=1' if args.get('refresh') else ''
        return self.client.get_json(f'/api/styles/curation{qs}')

    def _tool_export_premiere_bundle(self, args: dict[str, Any]) -> dict[str, Any]:
        payload = {'project_id': str(args['project_id']).strip(), 'render_prores_alpha': bool(args.get('render_prores_alpha', False))}
        if args.get('work_id'):
            payload['work_id'] = str(args['work_id']).strip()
        return self.client.post_json('/api/export-premiere', payload, timeout=180.0)

    def _tool_list_3d_glb_library(self, args: dict[str, Any]) -> dict[str, Any]:
        if args.get('image_path'):
            return self.client.post_json('/api/3d-library/relief-from-image', args, timeout=60.0)
        return self.client.get_json('/api/3d-library')

    def _tool_track_planar_surface(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.client.post_json('/api/vfx/planar-track', args, timeout=240.0)

    def _tool_render_bezier_speedramp(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.client.post_json('/api/vfx/speedramp', args, timeout=240.0)

    def _tool_correct_iraqi_transcript(self, args: dict[str, Any]) -> dict[str, Any]:
        if str(args.get('mode') or 'correct') == 'prosody':
            return self.client.post_json('/api/iraqi/direct-prosody', {
                'script_ar': str(args.get('text') or ''),
                'persona': str(args.get('persona') or 'confident_modern_iraqi'),
                'pace': str(args.get('pace') or 'balanced'),
            })
        return self.client.post_json('/api/iraqi/correct-transcript', args)

    def _tool_generate_abc_hooks(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.client.post_json('/api/growth/abc-hooks', args)

    def _tool_record_campaign_outcome(self, args: dict[str, Any]) -> dict[str, Any]:
        mode = str(args.get('mode') or 'leaderboard')
        if mode == 'leaderboard':
            return self.client.get_json('/api/growth/outcomes')
        payload = dict(args)
        if mode == 'diagnose':
            payload['diagnose_only'] = True
        return self.client.post_json('/api/growth/outcomes', payload)

    def _tool_turbo_batch_pipeline(self, args: dict[str, Any]) -> dict[str, Any]:
        action = str(args.get('action') or 'queue').strip().lower()
        if action == 'queue':
            return self.client.get_json('/api/turbo/queue')
        if action == 'submit':
            return self.client.post_json('/api/turbo/submit', args.get('spec') if isinstance(args.get('spec'), dict) else args)
        if action == 'batch':
            return self.client.post_json('/api/turbo/batch', {'jobs': args.get('jobs') or []})
        if action == 'steer':
            return self.client.post_json('/api/turbo/steer', {
                'job_id': str(args.get('job_id') or '').strip(),
                'patch': args.get('patch') or {},
                'rerun_from_stage': args.get('rerun_from_stage'),
                'force_clean': bool(args.get('force_clean', False)),
                'auto_master': bool(args.get('auto_master', False)),
            })
        if action == 'promote':
            return self.client.post_json('/api/turbo/promote', {'job_id': str(args.get('job_id') or '').strip()})
        if action == 'cancel':
            return self.client.post_json('/api/turbo/cancel', {'job_id': str(args.get('job_id') or '').strip()})
        raise ValueError(f'Unknown turbo_batch_pipeline action: {action}')

    def call_tool(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        if name not in self._tool_map:
            raise KeyError(f'Unknown tool: {name}')
        args = arguments if isinstance(arguments, dict) else {}
        stale_warning: str | None = None
        if name not in _LOCAL_ONLY_TOOLS:
            status = self.client.check_or_start_studio(trigger=f'tool:{name}')
            stale_warning = status.get('warning')
        handler = getattr(self, f'_tool_{name}')
        result = handler(args)
        if stale_warning and isinstance(result, dict) and '_server_warning' not in result:
            result = dict(result)
            result['_server_warning'] = stale_warning
        return result

    # --- JSON-RPC 2.0 Protocol Dispatch ---

    def handle_message(self, msg: Any) -> dict[str, Any] | None:
        if not isinstance(msg, dict):
            return {
                'jsonrpc': '2.0',
                'id': None,
                'error': {'code': -32600, 'message': 'Invalid Request: message must be a JSON object'},
            }

        req_id = msg.get('id')
        method = msg.get('method')
        params = msg.get('params')
        is_notification = 'id' not in msg

        if not isinstance(method, str) or not method:
            if is_notification:
                return None
            return {
                'jsonrpc': '2.0',
                'id': req_id,
                'error': {'code': -32600, 'message': 'Invalid Request: missing method'},
            }

        # Notifications produce no response per JSON-RPC 2.0
        if method == 'notifications/initialized' or method.startswith('notifications/'):
            return None

        if method == 'initialize':
            req_ver = params.get('protocolVersion') if isinstance(params, dict) else None
            proto = req_ver if req_ver in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
            return {
                'jsonrpc': '2.0',
                'id': req_id,
                'result': {
                    'protocolVersion': proto,
                    'capabilities': {
                        'tools': {'listChanged': False},
                    },
                    'serverInfo': {
                        'name': SERVER_NAME,
                        'version': SERVER_VERSION,
                    },
                },
            }

        if method == 'ping':
            return {'jsonrpc': '2.0', 'id': req_id, 'result': {}}

        if method == 'tools/list':
            return {'jsonrpc': '2.0', 'id': req_id, 'result': {'tools': TOOLS}}

        if method == 'resources/list':
            return {'jsonrpc': '2.0', 'id': req_id, 'result': {'resources': []}}

        if method == 'prompts/list':
            return {'jsonrpc': '2.0', 'id': req_id, 'result': {'prompts': []}}

        if method == 'tools/call':
            if not isinstance(params, dict) or not isinstance(params.get('name'), str):
                return {
                    'jsonrpc': '2.0',
                    'id': req_id,
                    'error': {'code': -32602, 'message': 'Invalid params: tools/call requires string "name"'},
                }
            tool_name = params['name']
            tool_args = params.get('arguments') or {}
            if tool_name not in self._tool_map:
                return {
                    'jsonrpc': '2.0',
                    'id': req_id,
                    'error': {'code': -32602, 'message': f'Unknown tool: {tool_name}'},
                }
            if not isinstance(tool_args, dict):
                return {
                    'jsonrpc': '2.0',
                    'id': req_id,
                    'error': {'code': -32602, 'message': 'Invalid params: arguments must be an object'},
                }
            try:
                result = self.call_tool(tool_name, tool_args)
                text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
                return {
                    'jsonrpc': '2.0',
                    'id': req_id,
                    'result': {
                        'content': [{'type': 'text', 'text': text}],
                        'isError': False,
                    },
                }
            except (StudioHTTPError, ValueError, KeyError, RuntimeError, OSError) as exc:
                err_obj: dict[str, Any] = {'ok': False, 'error': str(exc)}
                if isinstance(exc, StudioHTTPError):
                    err_obj['status'] = exc.status
                    if exc.payload is not None:
                        err_obj['details'] = exc.payload
                return {
                    'jsonrpc': '2.0',
                    'id': req_id,
                    'result': {
                        'content': [{'type': 'text', 'text': json.dumps(err_obj, ensure_ascii=False, indent=2)}],
                        'isError': True,
                    },
                }

        if is_notification:
            return None
        return {
            'jsonrpc': '2.0',
            'id': req_id,
            'error': {'code': -32601, 'message': f'Method not found: {method}'},
        }

    # --- Stdio Transport (NDJSON primary + optional Content-Length auto-detection) ---

    def serve_stdio(
        self,
        in_stream: io.BufferedIOBase | Any = None,
        out_stream: io.BufferedIOBase | Any = None,
    ) -> None:
        raw_in = in_stream if in_stream is not None else sys.stdin.buffer
        raw_out = out_stream if out_stream is not None else sys.stdout.buffer

        def _write(response: dict[str, Any], framed: bool) -> None:
            encoded = json.dumps(response, ensure_ascii=False, allow_nan=False).encode('utf-8')
            if framed:
                header = f'Content-Length: {len(encoded)}\r\n\r\n'.encode('ascii')
                raw_out.write(header + encoded)
            else:
                raw_out.write(encoded + b'\n')
            raw_out.flush()

        while True:
            line = raw_in.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                continue

            # Auto-detect Content-Length framing vs newline-delimited JSON
            framed = False
            if stripped.lower().startswith(b'content-length:'):
                framed = True
                try:
                    content_length = int(stripped.split(b':', 1)[1].strip())
                except ValueError:
                    _write({
                        'jsonrpc': '2.0',
                        'id': None,
                        'error': {'code': -32700, 'message': 'Invalid Content-Length header'},
                    }, True)
                    continue
                # Consume remaining headers until blank line
                while True:
                    hdr = raw_in.readline()
                    if not hdr or hdr in (b'\r\n', b'\n'):
                        break
                body_bytes = raw_in.read(content_length)
                if not body_bytes:
                    break
            else:
                body_bytes = stripped

            try:
                msg = json.loads(body_bytes.decode('utf-8'))
            except Exception as exc:
                _write({
                    'jsonrpc': '2.0',
                    'id': None,
                    'error': {'code': -32700, 'message': f'Parse error: {exc}'},
                }, framed)
                continue

            response = self.handle_message(msg)
            if response is not None:
                _write(response, framed)


def main(argv: list[str] | None = None) -> int:
    env_loader.load_dotenv()
    parser = argparse.ArgumentParser(
        description='Run the Sadeq Studio local loopback MCP server over stdin/stdout.'
    )
    parser.add_argument(
        '--url',
        default=os.environ.get('SADEQ_STUDIO_URL', DEFAULT_STUDIO_URL),
        help='Local loopback Studio URL (default: http://127.0.0.1:8794)',
    )
    parser.add_argument(
        '--data-dir',
        default=None,
        help='Optional explicit SADEQ_DATA_DIR override for OTIO exports',
    )
    args = parser.parse_args(argv)

    try:
        server = SadeqStudioMCPServer(base_url=args.url, data_dir=args.data_dir)
    except ValueError as exc:
        print(f'[sadeq-studio-mcp] {exc}', file=sys.stderr)
        return 2

    try:
        server.ensure_studio_ready(force_check=True, trigger='startup')
    except Exception as exc:
        print(f'[sadeq-studio-video] startup health check notice: {exc}', file=sys.stderr, flush=True)

    server.serve_stdio()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
