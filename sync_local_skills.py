#!/usr/bin/env python3
"""Safe, idempotent canonical skills symlink synchronizer for Sadeq Studio.

Defaults to `--dry-run` (no filesystem mutations). Pass `--apply` to update
symlinks under `~/.gemini/config/skills/<skill>` so every Sadeq Studio skill
in this workspace points cleanly to `<repo>/skills/<skill>`.

Safety guarantees:
- NEVER deletes unrelated non-Sadeq skills in the target skills directory.
- NEVER overwrites or deletes a real non-symlink directory/file at a target path.
- NEVER modifies `~/.config/sadeq-studio/runtime.json` unless `--update-runtime`
  is explicitly passed alongside `--apply`, keeping Sadeq's live `data/` projects untouched.
- When `--update-runtime` IS passed, automatically preserves any existing live
  `data_dir` (if `old_runtime_root/data` has projects and `new_runtime_root/data` is
  empty, writes `"data_dir": "<old_runtime_root>/data"` explicitly into `runtime.json`
  unless `--data-dir <path>` overrides it).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_SOURCE_SKILLS = REPO_ROOT / 'skills'
DEFAULT_TARGET_SKILLS = Path.home() / '.gemini' / 'config' / 'skills'
DEFAULT_RUNTIME_JSON = Path.home() / '.config' / 'sadeq-studio' / 'runtime.json'
DEFAULT_MCP_CONFIG = Path.home() / '.gemini' / 'config' / 'mcp_config.json'
MCP_SERVER_KEY = 'sadeq-studio-video'
DEFAULT_STUDIO_URL = 'http://127.0.0.1:8794'


def discover_workspace_skills(source_dir: Path) -> list[Path]:
    """Return sorted skill directories inside `source_dir` that contain a SKILL.md."""
    src = Path(source_dir).expanduser().resolve()
    if not src.is_dir():
        raise FileNotFoundError(f'Source skills directory not found: {src}')
    skills = [
        entry
        for entry in sorted(src.iterdir(), key=lambda p: p.name)
        if entry.is_dir() and (entry / 'SKILL.md').is_file()
    ]
    return skills


def _dir_has_projects(data_dir: Path) -> bool:
    """Return True if `data_dir` contains at least one Sadeq Studio project directory."""
    if not data_dir.is_dir():
        return False
    try:
        for entry in data_dir.iterdir():
            if not entry.is_dir() or entry.name.startswith('.'):
                continue
            if (entry / 'project.json').is_file() or (entry / 'PROJECT.md').is_file():
                return True
    except OSError:
        return False
    return False


def sync_mcp_config(
    *,
    mcp_config_path: str | Path = DEFAULT_MCP_CONFIG,
    repo_root: str | Path = REPO_ROOT,
    python_executable: str | Path | None = None,
    studio_url: str = DEFAULT_STUDIO_URL,
    server_key: str = MCP_SERVER_KEY,
    apply: bool = False,
) -> dict[str, Any]:
    """Safely register/update `sadeq-studio-video` in Antigravity's mcp_config.json.

    Strictly preserves every other MCP server entry (e.g. `sadeq-studio` invoice MCP,
    `performance-coach`, `sadeq-premiere-director`) and refuses to overwrite invalid JSON.
    """
    cfg_path = Path(mcp_config_path).expanduser()
    base_root = Path(repo_root).expanduser().resolve()
    mcp_script = (base_root / 'mcp_server.py').resolve()
    if not mcp_script.is_file():
        raise FileNotFoundError(f'mcp_server.py not found at {mcp_script}')

    py_cmd = str(Path(python_executable).expanduser()) if python_executable else os.path.abspath(sys.executable)
    desired_entry: dict[str, Any] = {
        'command': py_cmd,
        'args': [str(mcp_script)],
        'env': {
            'PYTHONUNBUFFERED': '1',
            'SADEQ_STUDIO_URL': str(studio_url or DEFAULT_STUDIO_URL).strip().rstrip('/'),
        },
    }

    existing_doc: dict[str, Any] = {}
    if cfg_path.is_file():
        raw_text = cfg_path.read_text(encoding='utf-8')
        try:
            loaded = json.loads(raw_text)
        except ValueError as exc:
            raise ValueError(f'Refusing to modify malformed JSON in {cfg_path}: {exc}') from exc
        if not isinstance(loaded, dict):
            raise ValueError(f'Expected top-level JSON object in {cfg_path}')
        existing_doc = loaded

    existing_servers = existing_doc.get('mcpServers')
    if existing_servers is None:
        servers_map: dict[str, Any] = {}
    elif isinstance(existing_servers, dict):
        servers_map = dict(existing_servers)
    else:
        raise ValueError(f'Expected "mcpServers" object in {cfg_path}')

    preserved_servers = [k for k in servers_map.keys() if k != server_key]
    previous_entry = servers_map.get(server_key)

    if previous_entry == desired_entry:
        return {
            'path': str(cfg_path),
            'server_key': server_key,
            'action': 'unchanged',
            'entry': desired_entry,
            'preserved_servers': preserved_servers,
        }

    existed = server_key in servers_map
    updated_doc = dict(existing_doc)
    servers_map[server_key] = desired_entry
    updated_doc['mcpServers'] = servers_map

    if apply:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_cfg = cfg_path.with_name(f'.{cfg_path.name}.{uuid.uuid4().hex[:8]}.tmp')
        serialized = json.dumps(updated_doc, ensure_ascii=False, indent=2) + '\n'
        with tmp_cfg.open('w', encoding='utf-8') as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        tmp_cfg.replace(cfg_path)
        action = 'updated' if existed else 'created'
    else:
        action = 'would_update' if existed else 'would_create'

    res: dict[str, Any] = {
        'path': str(cfg_path),
        'server_key': server_key,
        'action': action,
        'entry': desired_entry,
        'preserved_servers': preserved_servers,
    }
    if existed:
        res['previous_entry'] = previous_entry
    return res


def sync_skills(
    *,
    source_dir: str | Path = DEFAULT_SOURCE_SKILLS,
    target_dir: str | Path = DEFAULT_TARGET_SKILLS,
    apply: bool = False,
    update_runtime: bool = False,
    runtime_json_path: str | Path = DEFAULT_RUNTIME_JSON,
    runtime_root: str | Path | None = None,
    data_dir: str | Path | None = None,
    sync_mcp: bool = False,
    mcp_config_path: str | Path = DEFAULT_MCP_CONFIG,
    mcp_python: str | Path | None = None,
    studio_url: str = DEFAULT_STUDIO_URL,
) -> dict[str, Any]:
    """Plan or apply canonical skill symlinks without touching unrelated skills or runtime.json."""
    src_root = Path(source_dir).expanduser().resolve()
    dst_root = Path(target_dir).expanduser().resolve()
    skills = discover_workspace_skills(src_root)

    actions: list[dict[str, Any]] = []
    counts = {
        'unchanged': 0,
        'created': 0,
        'updated': 0,
        'skipped_non_symlink': 0,
    }

    if apply:
        dst_root.mkdir(parents=True, exist_ok=True)

    for skill_src in skills:
        name = skill_src.name
        link_path = dst_root / name
        desired_target = skill_src.resolve()

        if link_path.is_symlink():
            current_raw = os.readlink(link_path)
            current_resolved = Path(current_raw)
            if not current_resolved.is_absolute():
                current_resolved = (link_path.parent / current_resolved).resolve()
            else:
                current_resolved = current_resolved.resolve()

            if current_resolved == desired_target:
                counts['unchanged'] += 1
                actions.append({
                    'skill': name,
                    'action': 'unchanged',
                    'link': str(link_path),
                    'target': str(desired_target),
                })
                continue

            counts['updated'] += 1
            if apply:
                # Atomic symlink swap using a temp symlink in the same directory
                tmp_link = dst_root / f'.{name}.{uuid.uuid4().hex[:8]}.tmp'
                os.symlink(str(desired_target), str(tmp_link))
                os.replace(str(tmp_link), str(link_path))
            actions.append({
                'skill': name,
                'action': 'updated' if apply else 'would_update',
                'link': str(link_path),
                'previous_target': current_raw,
                'target': str(desired_target),
            })

        elif link_path.exists():
            # Safety rule: NEVER delete or replace an existing non-symlink file/directory
            counts['skipped_non_symlink'] += 1
            actions.append({
                'skill': name,
                'action': 'skipped_non_symlink',
                'link': str(link_path),
                'target': str(desired_target),
                'reason': 'Target exists and is not a symlink; refusing to overwrite.',
            })

        else:
            counts['created'] += 1
            if apply:
                os.symlink(str(desired_target), str(link_path))
            actions.append({
                'skill': name,
                'action': 'created' if apply else 'would_create',
                'link': str(link_path),
                'target': str(desired_target),
            })

    # Runtime JSON handling: strictly untouched unless --update-runtime is explicitly passed
    rt_path = Path(runtime_json_path).expanduser()
    rt_status: dict[str, Any] = {
        'path': str(rt_path),
        'action': 'untouched',
    }
    if update_runtime:
        desired_rt_root = str(Path(runtime_root).expanduser().resolve() if runtime_root else src_root.parent.resolve())
        existing_cfg: dict[str, Any] = {}
        if rt_path.is_file():
            try:
                loaded = json.loads(rt_path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    existing_cfg = loaded
            except Exception:
                existing_cfg = {}

        prev_root = existing_cfg.get('runtime_root')
        prev_data_dir = existing_cfg.get('data_dir')

        desired_data_dir: str | None = None
        data_dir_reason: str | None = None
        if data_dir is not None and str(data_dir).strip():
            desired_data_dir = str(Path(data_dir).expanduser().resolve())
            data_dir_reason = 'explicit_override'
        elif isinstance(prev_data_dir, str) and prev_data_dir.strip():
            desired_data_dir = prev_data_dir.strip()
            data_dir_reason = 'preserved_existing_data_dir'
        elif isinstance(prev_root, str) and prev_root.strip():
            old_root_path = Path(prev_root).expanduser().resolve()
            new_root_path = Path(desired_rt_root).resolve()
            if old_root_path != new_root_path:
                old_data_path = old_root_path / 'data'
                new_data_path = new_root_path / 'data'
                if _dir_has_projects(old_data_path) and not _dir_has_projects(new_data_path):
                    desired_data_dir = str(old_data_path)
                    data_dir_reason = 'auto_preserved_old_runtime_data'

        updated_cfg = dict(existing_cfg)
        updated_cfg['runtime_root'] = desired_rt_root
        if desired_data_dir:
            updated_cfg['data_dir'] = desired_data_dir

        if updated_cfg == existing_cfg:
            rt_status['action'] = 'unchanged'
            rt_status['runtime_root'] = desired_rt_root
            if desired_data_dir:
                rt_status['data_dir'] = desired_data_dir
        else:
            rt_status['previous_runtime_root'] = prev_root
            rt_status['runtime_root'] = desired_rt_root
            if prev_data_dir is not None:
                rt_status['previous_data_dir'] = prev_data_dir
            if desired_data_dir:
                rt_status['data_dir'] = desired_data_dir
            if data_dir_reason:
                rt_status['data_dir_reason'] = data_dir_reason
            if apply:
                rt_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_rt = rt_path.with_name(f'.{rt_path.name}.{uuid.uuid4().hex[:8]}.tmp')
                serialized = json.dumps(updated_cfg, ensure_ascii=False, indent=2) + '\n'
                with tmp_rt.open('w', encoding='utf-8') as handle:
                    handle.write(serialized)
                    handle.flush()
                    os.fsync(handle.fileno())
                tmp_rt.replace(rt_path)
                rt_status['action'] = 'updated'
            else:
                rt_status['action'] = 'would_update'

    # Antigravity MCP config handling: untouched unless --sync-mcp is explicitly passed
    mcp_status: dict[str, Any] = {
        'path': str(Path(mcp_config_path).expanduser()),
        'server_key': MCP_SERVER_KEY,
        'action': 'untouched',
    }
    if sync_mcp:
        mcp_status = sync_mcp_config(
            mcp_config_path=mcp_config_path,
            repo_root=Path(runtime_root).expanduser().resolve() if runtime_root else src_root.parent.resolve(),
            python_executable=mcp_python,
            studio_url=studio_url,
            server_key=MCP_SERVER_KEY,
            apply=apply,
        )

    return {
        'ok': True,
        'mode': 'apply' if apply else 'dry_run',
        'source_dir': str(src_root),
        'target_dir': str(dst_root),
        'total_workspace_skills': len(skills),
        'counts': counts,
        'actions': actions,
        'runtime_json': rt_status,
        'mcp_config': mcp_status,
    }


def _print_human(report: dict[str, Any]) -> None:
    mode_label = 'APPLIED' if report['mode'] == 'apply' else 'DRY-RUN (no changes written)'
    print(f'Sadeq Studio Canonical Skills Sync [{mode_label}]')
    print(f'  Source: {report["source_dir"]}')
    print(f'  Target: {report["target_dir"]}')
    print(f'  Workspace skills: {report["total_workspace_skills"]}')
    c = report['counts']
    print(
        f'  Summary: unchanged={c["unchanged"]}, updated={c["updated"]}, '
        f'created={c["created"]}, skipped_non_symlink={c["skipped_non_symlink"]}'
    )
    for row in report['actions']:
        act = row['action']
        if act == 'unchanged':
            continue
        extra = f' (was: {row["previous_target"]})' if 'previous_target' in row else ''
        reason = f' [{row["reason"]}]' if 'reason' in row else ''
        print(f'  - {row["skill"]}: {act} -> {row["target"]}{extra}{reason}')
    rt = report['runtime_json']
    print(f'  runtime.json: {rt["action"]} ({rt["path"]})')
    if rt.get('data_dir'):
        reason = f' [{rt["data_dir_reason"]}]' if rt.get('data_dir_reason') else ''
        print(f'  data_dir: {rt["data_dir"]}{reason}')
    mc = report.get('mcp_config') or {}
    if mc:
        print(f'  mcp_config ({mc.get("server_key")}): {mc.get("action")} ({mc.get("path")})')
        if mc.get('preserved_servers'):
            print(f'  preserved MCP servers: {", ".join(mc["preserved_servers"])}')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Safely sync ~/.gemini/config/skills/<skill> symlinks to this Sadeq Studio workspace.'
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        '--dry-run',
        action='store_true',
        default=True,
        help='Preview symlink updates without modifying disk (default).',
    )
    mode.add_argument(
        '--apply',
        action='store_true',
        default=False,
        help='Apply symlink creations and updates atomically.',
    )
    parser.add_argument(
        '--source-dir',
        default=str(DEFAULT_SOURCE_SKILLS),
        help='Workspace skills directory (default: <repo>/skills).',
    )
    parser.add_argument(
        '--target-dir',
        default=str(DEFAULT_TARGET_SKILLS),
        help='Target user skills directory (default: ~/.gemini/config/skills).',
    )
    parser.add_argument(
        '--update-runtime',
        action='store_true',
        default=False,
        help='Explicitly opt in to updating ~/.config/sadeq-studio/runtime.json (off by default).',
    )
    parser.add_argument(
        '--runtime-json',
        default=str(DEFAULT_RUNTIME_JSON),
        help='Path to runtime.json (only touched if --update-runtime and --apply are both set).',
    )
    parser.add_argument(
        '--runtime-root',
        default=None,
        help='Optional runtime_root path to record when --update-runtime is set (default: parent of --source-dir).',
    )
    parser.add_argument(
        '--data-dir',
        default=None,
        help='Explicit data_dir override when --update-runtime is set (otherwise existing live data is preserved automatically).',
    )
    parser.add_argument(
        '--sync-mcp',
        action='store_true',
        default=False,
        help='Register/update sadeq-studio-video in ~/.gemini/config/mcp_config.json without touching other servers.',
    )
    parser.add_argument(
        '--mcp-config',
        default=str(DEFAULT_MCP_CONFIG),
        help='Path to Antigravity mcp_config.json (only touched when --sync-mcp and --apply are both set).',
    )
    parser.add_argument(
        '--mcp-python',
        default=None,
        help='Optional Python executable path to record in sadeq-studio-video MCP config (default: current Python).',
    )
    parser.add_argument(
        '--studio-url',
        default=DEFAULT_STUDIO_URL,
        help=f'Loopback Studio URL for sadeq-studio-video MCP env (default: {DEFAULT_STUDIO_URL}).',
    )
    parser.add_argument(
        '--json',
        action='store_true',
        default=False,
        help='Output structured JSON report.',
    )
    args = parser.parse_args(argv)

    try:
        report = sync_skills(
            source_dir=args.source_dir,
            target_dir=args.target_dir,
            apply=bool(args.apply),
            update_runtime=bool(args.update_runtime),
            runtime_json_path=args.runtime_json,
            runtime_root=args.runtime_root,
            data_dir=args.data_dir,
            sync_mcp=bool(args.sync_mcp),
            mcp_config_path=args.mcp_config,
            mcp_python=args.mcp_python,
            studio_url=args.studio_url,
        )
    except (OSError, ValueError) as exc:
        if args.json:
            print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        else:
            print(f'Error: {exc}', file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_human(report)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
