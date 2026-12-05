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

import otio_export

try:
    import prosody_align as _prosody_align  # type: ignore
except Exception:
    _prosody_align = None

try:
    import style_packs as _style_packs  # type: ignore
except Exception:
    _style_packs = None

ROOT = Path(__file__).resolve().parent
DEFAULT_RUNTIME_JSON = Path.home() / '.config' / 'sadeq-studio' / 'runtime.json'
SERVER_NAME = 'sadeq-studio'
SERVER_VERSION = '1.1.0'
SUPPORTED_PROTOCOL_VERSIONS = ('2025-06-18', '2025-03-26', '2024-11-05')
DEFAULT_PROTOCOL_VERSION = '2024-11-05'
DEFAULT_STUDIO_URL = 'http://127.0.0.1:8794'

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

    def __init__(self, base_url: str | None = None, timeout: float = 60.0) -> None:
        raw = base_url if base_url is not None else os.environ.get('SADEQ_STUDIO_URL', DEFAULT_STUDIO_URL)
        self.base_url = validate_loopback_url(raw)
        self.timeout = float(timeout)

    def request(
        self,
        method: str,
        path: str,
        data: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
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
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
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
            raise StudioHTTPError(exc.code, msg, payload) from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f'Local Sadeq Studio server is unreachable at {self.base_url}. '
                'Start `python3 server.py --port 8794` from the verified Studio runtime.'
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
# MCP Tool Definitions (17 Typed Tools)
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
            'List all 9 built-in Arabic+English Sadeq Studio Style Packs '
            '(studio-wall-depth, editorial-spotlight, podcast-rhythm, glass-clarity, '
            'lounge-prestige, tactile-story, hairline-editorial, documentary-depth, device-showcase) '
            'plus any custom user-extracted packs saved under <data_dir>/style-packs/, '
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
    """MCP JSON-RPC 2.0 server dispatching 17 tools to local loopback Sadeq Studio."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        data_dir: str | Path | None = None,
        runtime_json_path: str | Path | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.client = LoopbackStudioClient(base_url=base_url, timeout=timeout)
        self.explicit_data_dir = Path(data_dir).expanduser().resolve() if data_dir else None
        self.runtime_json_path = Path(runtime_json_path).expanduser() if runtime_json_path is not None else None
        self._tool_map = {t['name']: t for t in TOOLS}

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
        try:
            res = self.client.get(f'/api/style-packs{qs}')
            if isinstance(res, dict):
                res.setdefault('ok', True)
                if pid:
                    res.setdefault('project_id', pid)
                return res
            if isinstance(res, list):
                return {'ok': True, 'project_id': pid, 'count': len(res), 'style_packs': res}
            return {'ok': True, 'project_id': pid, 'style_packs': []}
        except StudioHTTPError as exc:
            if exc.status != 404 or _style_packs is None:
                raise
            packs = _style_packs.list_style_packs(
                include_details=bool(args.get('include_details', False)),
                data_dir=self._resolve_data_dir(),
            )
            return {'ok': True, 'project_id': pid, 'count': len(packs), 'style_packs': packs}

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

    def call_tool(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        if name not in self._tool_map:
            raise KeyError(f'Unknown tool: {name}')
        args = arguments if isinstance(arguments, dict) else {}
        handler = getattr(self, f'_tool_{name}')
        return handler(args)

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

    server.serve_stdio()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
