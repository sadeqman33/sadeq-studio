"""Server-side .env loader for Sadeq Studio (pure Python stdlib).

Loads local environment variables (such as ELEVENLABS_API_KEY) into os.environ
strictly in server-side Python processes. Never prints, logs, or returns secret
values, and never overwrites already-set non-empty environment variables unless
`override=True` is explicitly requested.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
_KEY_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def _strip_inline_comment(value: str) -> str:
    """Remove unquoted trailing `# ...` comment from a raw .env value."""
    out: list[str] = []
    in_escape = False
    for idx, ch in enumerate(value):
        if in_escape:
            out.append(ch)
            in_escape = False
            continue
        if ch == '\\':
            out.append(ch)
            in_escape = True
            continue
        if ch == '#' and (idx == 0 or value[idx - 1].isspace()):
            break
        out.append(ch)
    return ''.join(out).strip()


def _parse_value(raw: str) -> str:
    val = raw.strip()
    if not val:
        return ''
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        quote = val[0]
        inner = val[1:-1]
        if quote == '"':
            inner = (
                inner.replace('\\n', '\n')
                .replace('\\r', '\r')
                .replace('\\t', '\t')
                .replace('\\"', '"')
                .replace('\\\\', '\\')
            )
        return inner
    return _strip_inline_comment(val)


def resolve_env_path(env_path: str | Path | None = None) -> Path:
    if env_path is not None:
        return Path(env_path).expanduser()
    override = (os.environ.get('SADEQ_ENV_FILE') or '').strip()
    if override:
        return Path(override).expanduser()
    return ROOT / '.env'


def load_dotenv(
    env_path: str | Path | None = None,
    *,
    override: bool = False,
    environ: dict[str, str] | None = None,
) -> list[str]:
    """Load key-value pairs from `.env` into `environ` (default: `os.environ`).

    Returns ONLY the list of environment variable *names* loaded (never values).
    Silently returns `[]` if the env file does not exist or cannot be read.
    """
    target_env = os.environ if environ is None else environ
    path = resolve_env_path(env_path)
    if not path.is_file():
        return []

    loaded_keys: list[str] = []
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('export ') and len(line) > 7:
            line = line[7:].strip()
        if '=' not in line:
            continue
        key, raw_val = line.split('=', 1)
        key = key.strip()
        if not _KEY_RE.fullmatch(key):
            continue
        value = _parse_value(raw_val)
        existing = target_env.get(key)
        if not override and existing is not None and str(existing).strip() != '':
            continue
        target_env[key] = value
        loaded_keys.append(key)
    return loaded_keys
