#!/usr/bin/env python3
"""Pure-Python OpenTimelineIO (.otio) serializer for Sadeq Studio.

Exports an independent Sadeq Studio work (Timeline v1 or v2) to a standards-compliant
OpenTimelineIO JSON file (`OTIO_SCHEMA: "Timeline.1"`) suitable for manual finishing
in DaVinci Resolve (File -> Import -> Timeline).

Strict AGENTS.md guarantees:
- Zero external native dependencies (pure Python 3 stdlib).
- Source media is strictly read-only; never writes next to source footage.
- Writes ONLY inside `<data_dir>/<project_id>/exports/`.
- Honest file handoff: never claims a live DaVinci scripting bridge.

Track layout:
- V1 - A-Roll (sequential cuts, RationalTime frames, camera/color/transition metadata, LinearTimeWarp)
- V2 - B-Roll & PiP (`v2_clips` positioned via Gap.1 with cutaway/pipRect metadata)
- A1 - Source Speech (frame-locked to V1 with J/L-cut `audioLeadMs`/`audioLagMs` offsets)
- A2 - Voiceover (`audio_tracks.voiceover` or legacy `voiceover`)
- A3 - Music Bed (`audio_tracks.music` or legacy music voiceover asset)
- A4 - SFX (`audio_tracks.sfx` clips + exact-frame track markers)
- Stack Markers (`caption_track.phrases`, `edit_spec.beats`, and `layers`)
"""
from __future__ import annotations

import argparse
import copy
import datetime
import json
import math
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

OTIO_VALID_MARKER_COLORS = {
    'PINK', 'RED', 'ORANGE', 'YELLOW', 'GREEN',
    'CYAN', 'BLUE', 'PURPLE', 'MAGENTA', 'BLACK', 'WHITE',
}

_SAFE_PID_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_SAFE_FILENAME_RE = re.compile(r'^[A-Za-z0-9._-]{1,120}$')


def _is_finite(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _rt(value: float, rate: float) -> dict[str, Any]:
    return {
        'OTIO_SCHEMA': 'RationalTime.1',
        'rate': float(rate),
        'value': float(value),
    }


def _tr(start_frames: float, duration_frames: float, rate: float) -> dict[str, Any]:
    return {
        'OTIO_SCHEMA': 'TimeRange.1',
        'start_time': _rt(start_frames, rate),
        'duration': _rt(duration_frames, rate),
    }


def _sec_to_frames(sec: float, fps: float) -> int:
    return int(round(float(sec) * float(fps)))


def _path_to_uri(path: str | Path) -> str:
    return Path(path).expanduser().resolve().as_uri()


def _media_ref(
    path: str | Path | None,
    name: str,
    duration_sec: float | None,
    fps: float,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    avail = None
    if duration_sec is not None and _is_finite(duration_sec) and float(duration_sec) > 0:
        avail = _tr(0.0, float(max(1, _sec_to_frames(float(duration_sec), fps))), fps)

    if isinstance(path, (str, Path)) and str(path).strip():
        return {
            'OTIO_SCHEMA': 'ExternalReference.1',
            'name': str(name or Path(str(path)).name),
            'target_url': _path_to_uri(path),
            'available_range': avail,
            'metadata': copy.deepcopy(metadata) if metadata else {},
        }

    return {
        'OTIO_SCHEMA': 'MissingReference.1',
        'name': str(name or 'missing_media'),
        'available_range': avail,
        'metadata': copy.deepcopy(metadata) if metadata else {},
    }


def _make_gap(duration_frames: int, fps: float, name: str = '', metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        'OTIO_SCHEMA': 'Gap.1',
        'name': name,
        'source_range': _tr(0.0, float(max(0, duration_frames)), fps),
        'effects': [],
        'markers': [],
        'enabled': True,
        'metadata': copy.deepcopy(metadata) if metadata else {},
    }


def _make_clip(
    name: str,
    src_start_frames: int,
    duration_frames: int,
    fps: float,
    ref: dict[str, Any],
    *,
    effects: list[dict[str, Any]] | None = None,
    markers: list[dict[str, Any]] | None = None,
    enabled: bool = True,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        'OTIO_SCHEMA': 'Clip.2',
        'name': str(name),
        'source_range': _tr(float(max(0, src_start_frames)), float(max(1, duration_frames)), fps),
        'media_references': {
            'DEFAULT_MEDIA': ref,
        },
        'active_media_reference_key': 'DEFAULT_MEDIA',
        'effects': list(effects or []),
        'markers': list(markers or []),
        'enabled': bool(enabled),
        'metadata': copy.deepcopy(metadata) if metadata else {},
    }


def _make_transition(
    tr_spec: dict[str, Any],
    in_frames: int,
    out_frames: int,
    fps: float,
) -> dict[str, Any]:
    tr_type = str(tr_spec.get('type', 'dissolve'))
    return {
        'OTIO_SCHEMA': 'Transition.1',
        'name': tr_type,
        'transition_type': 'SMPTE_Dissolve',
        'in_offset': _rt(float(in_frames), fps),
        'out_offset': _rt(float(out_frames), fps),
        'metadata': {
            'sadeq_studio': copy.deepcopy(tr_spec),
        },
    }


def _make_marker(
    name: str,
    start_frames: int,
    duration_frames: int,
    fps: float,
    color: str = 'CYAN',
    comment: str = '',
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    safe_color = color.upper() if isinstance(color, str) and color.upper() in OTIO_VALID_MARKER_COLORS else 'CYAN'
    return {
        'OTIO_SCHEMA': 'Marker.2',
        'name': str(name)[:160],
        'marked_range': _tr(float(max(0, start_frames)), float(max(0, duration_frames)), fps),
        'color': safe_color,
        'comment': str(comment)[:1000],
        'metadata': copy.deepcopy(metadata) if metadata else {},
    }


def _resolve_fps(work: dict[str, Any], project: dict[str, Any], explicit_fps: float | None = None) -> float:
    if explicit_fps is not None:
        if not _is_finite(explicit_fps) or float(explicit_fps) <= 0:
            raise ValueError(f'Invalid fps: {explicit_fps!r}')
        return float(explicit_fps)
    for src in (work, project):
        es = src.get('export_settings')
        if isinstance(es, dict) and _is_finite(es.get('fps')) and float(es['fps']) > 0:
            return float(es['fps'])
    return 30.0


def _resolve_dimensions(work: dict[str, Any], project: dict[str, Any]) -> tuple[int, int, str]:
    ratio = str(work.get('ratio') or project.get('ratio') or '9:16')
    es = work.get('export_settings') or project.get('export_settings') or {}
    res = str(es.get('resolution', '1080')).lower() if isinstance(es, dict) else '1080'
    if ratio == '16:9':
        return (3840, 2160, ratio) if res == '4k' else (1920, 1080, ratio)
    return (2160, 3840, ratio) if res == '4k' else (1080, 1920, ratio)


def _merge_work_and_project(project: dict[str, Any], work: dict[str, Any] | None) -> dict[str, Any]:
    """Return an effective work dict without mutating inputs."""
    if work is None:
        return copy.deepcopy(project)
    merged = copy.deepcopy(project)
    for key in (
        'timeline', 'v2_clips', 'layers', 'caption_track', 'audio_tracks',
        'film_finish', 'voiceover', 'ratio', 'renderer', 'style_pack',
        'typography', 'export_settings', 'edit_spec', 'schema_version',
        'draft_reason', 'work_id', 'active_work_id',
    ):
        if key in work and work[key] is not None:
            merged[key] = copy.deepcopy(work[key])
    return merged


def _build_v1_and_a1(
    timeline: list[dict[str, Any]],
    asset_map: dict[str, dict[str, Any]],
    fps: float,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], int]:
    """Build Video Track V1 (A-Roll) and Audio Track A1 (Source Speech with J/L cuts)."""
    entries: list[dict[str, Any]] = []
    cursor_f = 0

    for idx, c in enumerate(timeline):
        if not isinstance(c, dict):
            continue
        asset_id = str(c.get('asset', ''))
        asset = asset_map.get(asset_id) or {}
        src_start_s = max(0.0, float(c.get('start', 0.0)))
        src_end_s = float(c.get('end', src_start_s))
        if src_end_s <= src_start_s:
            continue

        speed = float(c.get('speed', 1.0)) if _is_finite(c.get('speed')) else 1.0
        speed = max(0.25, min(4.0, speed))
        src_start_f = _sec_to_frames(src_start_s, fps)
        src_end_f = max(src_start_f + 1, _sec_to_frames(src_end_s, fps))
        raw_dur_f = src_end_f - src_start_f
        tl_dur_f = max(1, int(round(raw_dur_f / speed))) if abs(speed - 1.0) > 1e-4 else raw_dur_f

        asset_dur_s = asset.get('duration')
        asset_max_f = _sec_to_frames(float(asset_dur_s), fps) if _is_finite(asset_dur_s) and float(asset_dur_s) > 0 else None

        entries.append({
            'idx': idx,
            'clip': c,
            'id': str(c.get('id') or f'clip_{idx + 1:03d}'),
            'asset_id': asset_id,
            'asset': asset,
            'src_start_s': src_start_s,
            'src_end_s': src_end_s,
            'src_start_f': src_start_f,
            'src_end_f': src_end_f,
            'tl_start_f': cursor_f,
            'tl_end_f': cursor_f + tl_dur_f,
            'tl_dur_f': tl_dur_f,
            'speed': speed,
            'asset_max_f': asset_max_f,
        })
        cursor_f += tl_dur_f

    total_frames = cursor_f

    # --- V1 Video Track ---
    v1_children: list[dict[str, Any]] = []
    for i, e in enumerate(entries):
        c = e['clip']
        asset = e['asset']
        clip_name = str(c.get('label') or asset.get('name') or e['id'])
        ref = _media_ref(
            asset.get('path'),
            asset.get('name') or e['asset_id'],
            asset.get('duration'),
            fps,
            metadata={'sadeq_studio': {'asset_id': e['asset_id']}},
        )

        effects: list[dict[str, Any]] = []
        if abs(e['speed'] - 1.0) > 1e-4:
            effects.append({
                'OTIO_SCHEMA': 'LinearTimeWarp.1',
                'name': 'Speed',
                'effect_name': 'LinearTimeWarp',
                'time_scalar': round(e['speed'], 4),
                'metadata': {},
            })

        clip_meta: dict[str, Any] = {
            'clip_id': e['id'],
            'asset_id': e['asset_id'],
            'role': c.get('role', 'a_roll'),
            'source_start_sec': round(e['src_start_s'], 4),
            'source_end_sec': round(e['src_end_s'], 4),
            'speed': round(e['speed'], 4),
            'mute': bool(c.get('mute', False)),
        }
        for opt in ('camera', 'color', 'transitionOut', 'transitionIn', 'audioGain', 'audioLeadMs', 'audioLagMs', 'sourceMacroId', 'text', 'motion'):
            if opt in c and c[opt] is not None:
                clip_meta[opt] = copy.deepcopy(c[opt])

        v1_clip = _make_clip(
            clip_name,
            e['src_start_f'],
            e['tl_dur_f'],
            fps,
            ref,
            effects=effects,
            metadata={'sadeq_studio': clip_meta},
        )
        v1_children.append(v1_clip)

        # Transition to next V1 clip
        tr_out = c.get('transitionOut')
        if i < len(entries) - 1 and isinstance(tr_out, dict):
            tr_type = str(tr_out.get('type', 'cut'))
            tr_dur_s = float(tr_out.get('duration', 0.0)) if _is_finite(tr_out.get('duration')) else 0.0
            if tr_type != 'cut' and tr_dur_s > 0.0:
                nxt = entries[i + 1]
                half = max(1, int(round((tr_dur_s * fps) / 2.0)))
                in_off = min(half, e['tl_dur_f'] // 2)
                out_off = min(half, nxt['tl_dur_f'] // 2)
                if in_off > 0 and out_off > 0:
                    v1_children.append(_make_transition(tr_out, in_off, out_off, fps))

    v1_track = {
        'OTIO_SCHEMA': 'Track.1',
        'name': 'V1 - A-Roll',
        'kind': 'Video',
        'source_range': None,
        'effects': [],
        'markers': [],
        'enabled': True,
        'metadata': {'sadeq_studio': {'track_id': 'V1', 'role': 'a_roll'}},
        'children': v1_children,
    }

    # --- A1 Audio Track (with J/L cut offsets, strictly frame-locked to V1) ---
    # Compute boundary shifts shift[k] for k in 1..len(entries)-1:
    #   negative shift => J-cut (clip k audio enters early, eating into clip k-1's tail)
    #   positive shift => L-cut (clip k-1 audio extends late, eating into clip k's head)
    n = len(entries)
    shifts = [0] * (n + 1)
    applied_lead = [0] * n
    applied_lag = [0] * n

    for k in range(1, n):
        prev_e = entries[k - 1]
        cur_e = entries[k]
        req_lead_ms = float(cur_e['clip'].get('audioLeadMs', 0.0) or 0.0)
        req_lag_ms = float(prev_e['clip'].get('audioLagMs', 0.0) or 0.0)
        req_lead_f = max(0, _sec_to_frames(req_lead_ms / 1000.0, fps))
        req_lag_f = max(0, _sec_to_frames(req_lag_ms / 1000.0, fps))

        # Half-clip budget on each side guarantees every clip retains >= 1 frame
        max_left_budget = max(0, (prev_e['tl_dur_f'] - 1) // 2)
        max_right_budget = max(0, (cur_e['tl_dur_f'] - 1) // 2)

        clamped_lead = min(req_lead_f, cur_e['src_start_f'], max_left_budget)
        max_prev_ext = max_right_budget
        if prev_e['asset_max_f'] is not None:
            max_prev_ext = min(max_prev_ext, max(0, prev_e['asset_max_f'] - prev_e['src_end_f']))
        clamped_lag = min(req_lag_f, max_prev_ext)

        net = clamped_lag - clamped_lead
        shifts[k] = net
        if net < 0:
            applied_lead[k] = -net
        elif net > 0:
            applied_lag[k - 1] = net

    a1_children: list[dict[str, Any]] = []
    for i, e in enumerate(entries):
        c = e['clip']
        asset = e['asset']
        left_shift = shifts[i]
        right_shift = shifts[i + 1]
        a_dur_f = max(1, e['tl_dur_f'] - left_shift + right_shift)
        a_src_start_f = max(0, e['src_start_f'] + left_shift)

        if bool(c.get('mute', False)):
            a1_children.append(_make_gap(
                a_dur_f,
                fps,
                name=f'Muted: {e["id"]}',
                metadata={'sadeq_studio': {'clip_id': e['id'], 'mute': True}},
            ))
            continue

        ref = _media_ref(
            asset.get('path'),
            asset.get('name') or e['asset_id'],
            asset.get('duration'),
            fps,
            metadata={'sadeq_studio': {'asset_id': e['asset_id'], 'stream': 'audio'}},
        )
        effects: list[dict[str, Any]] = []
        if abs(e['speed'] - 1.0) > 1e-4:
            effects.append({
                'OTIO_SCHEMA': 'LinearTimeWarp.1',
                'name': 'Speed',
                'effect_name': 'LinearTimeWarp',
                'time_scalar': round(e['speed'], 4),
                'metadata': {},
            })

        audio_meta = {
            'clip_id': e['id'],
            'asset_id': e['asset_id'],
            'audioGain': float(c.get('audioGain', 0.0) or 0.0),
            'audioLeadMs': float(c.get('audioLeadMs', 0.0) or 0.0),
            'audioLagMs': float(c.get('audioLagMs', 0.0) or 0.0),
            'appliedLeadFrames': applied_lead[i],
            'appliedLagFrames': applied_lag[i],
            'appliedLeadMs': round((applied_lead[i] / fps) * 1000.0, 1),
            'appliedLagMs': round((applied_lag[i] / fps) * 1000.0, 1),
            'boundaryShiftInFrames': left_shift,
            'boundaryShiftOutFrames': right_shift,
        }
        a1_clip = _make_clip(
            f'{asset.get("name") or e["id"]} [Audio]',
            a_src_start_f,
            a_dur_f,
            fps,
            ref,
            effects=effects,
            metadata={'sadeq_studio': audio_meta},
        )
        a1_children.append(a1_clip)

    a1_track = {
        'OTIO_SCHEMA': 'Track.1',
        'name': 'A1 - Source Speech',
        'kind': 'Audio',
        'source_range': None,
        'effects': [],
        'markers': [],
        'enabled': True,
        'metadata': {'sadeq_studio': {'track_id': 'A1', 'role': 'source_speech'}},
        'children': a1_children,
    }

    return v1_track, a1_track, entries, total_frames


def _build_v2_track(
    v2_clips: list[dict[str, Any]],
    asset_map: dict[str, dict[str, Any]],
    fps: float,
) -> dict[str, Any]:
    """Build Video Track V2 (B-Roll Cutaways & PiP overlays)."""
    sorted_v2 = sorted(
        [vc for vc in (v2_clips or []) if isinstance(vc, dict)],
        key=lambda x: (float(x.get('at', 0.0)), float(x.get('start', 0.0))),
    )
    children: list[dict[str, Any]] = []
    cursor_f = 0

    for idx, vc in enumerate(sorted_v2):
        vid = str(vc.get('id') or f'v2_{idx + 1:03d}')
        asset_id = str(vc.get('asset', ''))
        asset = asset_map.get(asset_id) or {}
        src_start_s = max(0.0, float(vc.get('start', 0.0)))
        src_end_s = float(vc.get('end', src_start_s))
        dur_s = float(vc.get('duration', max(0.0, src_end_s - src_start_s)))
        if dur_s <= 0:
            continue

        at_f = max(0, _sec_to_frames(float(vc.get('at', 0.0)), fps))
        overlap_f = 0
        if at_f > cursor_f:
            children.append(_make_gap(at_f - cursor_f, fps))
            cursor_f = at_f
        elif at_f < cursor_f:
            overlap_f = cursor_f - at_f

        dur_f = _sec_to_frames(dur_s, fps) - overlap_f
        if dur_f <= 0:
            continue
        src_start_f = _sec_to_frames(src_start_s, fps) + overlap_f

        ref = _media_ref(
            asset.get('path'),
            asset.get('name') or asset_id,
            asset.get('duration'),
            fps,
            metadata={'sadeq_studio': {'asset_id': asset_id}},
        )
        v2_meta: dict[str, Any] = {
            'v2_clip_id': vid,
            'asset_id': asset_id,
            'mode': vc.get('mode', 'cutaway'),
            'at_sec': round(float(vc.get('at', 0.0)), 4),
            'jCutMs': float(vc.get('jCutMs', 0.0) or 0.0),
            'lCutMs': float(vc.get('lCutMs', 0.0) or 0.0),
            'mute': bool(vc.get('mute', True)),
            'audioGain': float(vc.get('audioGain', 0.0) or 0.0),
        }
        if 'pipRect' in vc and vc['pipRect'] is not None:
            v2_meta['pipRect'] = copy.deepcopy(vc['pipRect'])
        if 'sourceMacroId' in vc and vc['sourceMacroId'] is not None:
            v2_meta['sourceMacroId'] = vc['sourceMacroId']
        if overlap_f > 0:
            v2_meta['overlap_trimmed_frames'] = overlap_f

        children.append(_make_clip(
            str(asset.get('name') or vid),
            src_start_f,
            dur_f,
            fps,
            ref,
            metadata={'sadeq_studio': v2_meta},
        ))
        cursor_f += dur_f

    return {
        'OTIO_SCHEMA': 'Track.1',
        'name': 'V2 - B-Roll & PiP',
        'kind': 'Video',
        'source_range': None,
        'effects': [],
        'markers': [],
        'enabled': True,
        'metadata': {'sadeq_studio': {'track_id': 'V2', 'role': 'b_roll_pip'}},
        'children': children,
    }


def _build_voiceover_and_music_tracks(
    work: dict[str, Any],
    vo_assets: dict[str, dict[str, Any]],
    total_frames: int,
    fps: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build Audio Track A2 (Voiceover) and Audio Track A3 (Music Bed)."""
    audio_tracks = work.get('audio_tracks') if isinstance(work.get('audio_tracks'), dict) else {}
    vo_cfg = audio_tracks.get('voiceover') if isinstance(audio_tracks.get('voiceover'), dict) else None
    music_cfg = audio_tracks.get('music') if isinstance(audio_tracks.get('music'), dict) else None

    # Fallback to legacy project-level voiceover dict
    legacy_vo = work.get('voiceover') if isinstance(work.get('voiceover'), dict) else None
    if legacy_vo and legacy_vo.get('enabled'):
        legacy_asset = vo_assets.get(str(legacy_vo.get('asset') or ''))
        if legacy_asset and legacy_asset.get('kind') == 'music':
            if music_cfg is None:
                music_cfg = {
                    'enabled': True,
                    'asset': legacy_vo.get('asset'),
                    'path': legacy_asset.get('path'),
                    'startOffset': float(legacy_vo.get('trimStart', 0.0) or 0.0),
                    'offset': float(legacy_vo.get('offset', 0.0) or 0.0),
                    'gain': float(legacy_vo.get('gain', 1.0) or 1.0),
                }
        elif vo_cfg is None:
            vo_cfg = copy.deepcopy(legacy_vo)

    # --- A2 Voiceover ---
    a2_children: list[dict[str, Any]] = []
    if vo_cfg and vo_cfg.get('enabled', True):
        aid = str(vo_cfg.get('asset') or '')
        asset = vo_assets.get(aid) or {}
        path = vo_cfg.get('path') or asset.get('path')
        if path or aid:
            offset_s = max(0.0, float(vo_cfg.get('offset', 0.0) or 0.0))
            offset_f = _sec_to_frames(offset_s, fps)
            if offset_f > 0:
                a2_children.append(_make_gap(offset_f, fps))

            trim_start_s = max(0.0, float(vo_cfg.get('trimStart', 0.0) or 0.0))
            trim_end_s = float(vo_cfg.get('trimEnd', 0.0) or 0.0)
            asset_dur = asset.get('duration')
            if trim_end_s > trim_start_s:
                dur_s = trim_end_s - trim_start_s
            elif _is_finite(asset_dur) and float(asset_dur) > trim_start_s:
                dur_s = float(asset_dur) - trim_start_s
            else:
                dur_s = max(1.0, (total_frames / fps) - offset_s)

            ref = _media_ref(
                path,
                asset.get('name') or aid or 'voiceover',
                asset_dur,
                fps,
                metadata={'sadeq_studio': {'asset_id': aid or None, 'role': 'voiceover'}},
            )
            a2_children.append(_make_clip(
                str(asset.get('name') or 'Voiceover'),
                _sec_to_frames(trim_start_s, fps),
                max(1, _sec_to_frames(dur_s, fps)),
                fps,
                ref,
                metadata={'sadeq_studio': {
                    'asset_id': aid or None,
                    'gain': vo_cfg.get('gain', 1.0),
                    'volumeDb': vo_cfg.get('volumeDb', 0.0),
                    'offset_sec': round(offset_s, 4),
                    'dialect': vo_cfg.get('dialect'),
                    'voice': vo_cfg.get('voice'),
                    'sourceMacroId': vo_cfg.get('sourceMacroId'),
                }},
            ))

    a2_track = {
        'OTIO_SCHEMA': 'Track.1',
        'name': 'A2 - Voiceover',
        'kind': 'Audio',
        'source_range': None,
        'effects': [],
        'markers': [],
        'enabled': True,
        'metadata': {'sadeq_studio': {'track_id': 'A2', 'role': 'voiceover'}},
        'children': a2_children,
    }

    # --- A3 Music Bed ---
    a3_children: list[dict[str, Any]] = []
    if music_cfg and music_cfg.get('enabled', True):
        aid = str(music_cfg.get('asset') or '')
        asset = vo_assets.get(aid) or {}
        path = music_cfg.get('path') or asset.get('path')
        if path or aid:
            offset_s = max(0.0, float(music_cfg.get('offset', 0.0) or 0.0))
            offset_f = _sec_to_frames(offset_s, fps)
            if offset_f > 0:
                a3_children.append(_make_gap(offset_f, fps))

            start_off_s = max(0.0, float(music_cfg.get('startOffset', 0.0) or 0.0))
            asset_dur = asset.get('duration')
            avail_tl_f = max(1, total_frames - offset_f) if total_frames > 0 else _sec_to_frames(30.0, fps)
            if _is_finite(asset_dur) and float(asset_dur) > start_off_s:
                asset_rem_f = max(1, _sec_to_frames(float(asset_dur) - start_off_s, fps))
                dur_f = min(asset_rem_f, avail_tl_f) if total_frames > 0 else asset_rem_f
            else:
                dur_f = avail_tl_f

            ref = _media_ref(
                path,
                asset.get('name') or aid or 'music_bed',
                asset_dur,
                fps,
                metadata={'sadeq_studio': {'asset_id': aid or None, 'role': 'music'}},
            )
            a3_children.append(_make_clip(
                str(asset.get('name') or 'Music Bed'),
                _sec_to_frames(start_off_s, fps),
                max(1, dur_f),
                fps,
                ref,
                metadata={'sadeq_studio': {
                    'asset_id': aid or None,
                    'volumeDb': music_cfg.get('volumeDb', -15.0),
                    'duckDb': music_cfg.get('duckDb', -16.0),
                    'fadeIn': music_cfg.get('fadeIn', 0.6),
                    'fadeOut': music_cfg.get('fadeOut', 1.2),
                    'startOffset': round(start_off_s, 4),
                    'sourceMacroId': music_cfg.get('sourceMacroId'),
                }},
            ))

    a3_track = {
        'OTIO_SCHEMA': 'Track.1',
        'name': 'A3 - Music Bed',
        'kind': 'Audio',
        'source_range': None,
        'effects': [],
        'markers': [],
        'enabled': True,
        'metadata': {'sadeq_studio': {'track_id': 'A3', 'role': 'music_bed'}},
        'children': a3_children,
    }

    return a2_track, a3_track


def _build_sfx_track(
    work: dict[str, Any],
    data_dir: Path | None,
    fps: float,
) -> dict[str, Any]:
    """Build Audio Track A4 (SFX clips + exact-frame cue markers)."""
    audio_tracks = work.get('audio_tracks') if isinstance(work.get('audio_tracks'), dict) else {}
    raw_sfx = audio_tracks.get('sfx') if isinstance(audio_tracks.get('sfx'), list) else []
    sorted_sfx = sorted(
        [s for s in raw_sfx if isinstance(s, dict)],
        key=lambda x: float(x.get('at', 0.0) or 0.0),
    )

    children: list[dict[str, Any]] = []
    markers: list[dict[str, Any]] = []
    cursor_f = 0
    default_sfx_frames = max(1, _sec_to_frames(0.45, fps))

    for idx, s in enumerate(sorted_sfx):
        sid = str(s.get('id') or f'sfx_{idx + 1:03d}')
        preset = str(s.get('preset') or 'custom_sfx')
        at_s = max(0.0, float(s.get('at', 0.0) or 0.0))
        at_f = _sec_to_frames(at_s, fps)

        # Resolve optional file path (explicit or cached procedural SFX WAV under data_dir)
        sfx_path = s.get('path')
        if not sfx_path and data_dir is not None and preset:
            cand = data_dir / '.render-cache' / 'assets' / 'sfx' / f'{preset}.wav'
            if cand.is_file():
                sfx_path = str(cand)

        sfx_meta = {
            'sfx_id': sid,
            'preset': preset,
            'at_sec': round(at_s, 4),
            'volumeDb': float(s.get('volumeDb', -20.0) or -20.0),
            'pitchJitter': float(s.get('pitchJitter', 0.04) or 0.04),
            'sourceMacroId': s.get('sourceMacroId'),
        }

        # Always attach exact-frame marker on A4 so overlapping triggers stay visible
        markers.append(_make_marker(
            f'SFX: {preset}',
            at_f,
            1,
            fps,
            color='GREEN',
            comment=f'{preset} ({sfx_meta["volumeDb"]} dBFS)',
            metadata={'sadeq_studio': {'kind': 'sfx', **sfx_meta}},
        ))

        if at_f >= cursor_f:
            if at_f > cursor_f:
                children.append(_make_gap(at_f - cursor_f, fps))
                cursor_f = at_f
            # Cap duration before next SFX trigger so clips never overlap on A4
            dur_f = default_sfx_frames
            if idx + 1 < len(sorted_sfx):
                next_at_f = _sec_to_frames(max(0.0, float(sorted_sfx[idx + 1].get('at', 0.0) or 0.0)), fps)
                if next_at_f > at_f:
                    dur_f = max(1, min(dur_f, next_at_f - at_f))

            ref = _media_ref(
                sfx_path,
                f'{preset}.wav' if not sfx_path else Path(str(sfx_path)).name,
                dur_f / fps,
                fps,
                metadata={'sadeq_studio': {'preset': preset}},
            )
            children.append(_make_clip(
                f'SFX · {preset}',
                0,
                dur_f,
                fps,
                ref,
                metadata={'sadeq_studio': sfx_meta},
            ))
            cursor_f += dur_f

    return {
        'OTIO_SCHEMA': 'Track.1',
        'name': 'A4 - SFX',
        'kind': 'Audio',
        'source_range': None,
        'effects': [],
        'markers': markers,
        'enabled': True,
        'metadata': {'sadeq_studio': {'track_id': 'A4', 'role': 'sfx'}},
        'children': children,
    }


def _build_timeline_markers(work: dict[str, Any], fps: float) -> list[dict[str, Any]]:
    """Build Stack-level Timeline Markers for caption_track phrases, beat macros, and layers."""
    markers: list[dict[str, Any]] = []

    # 1. Caption phrases
    cap = work.get('caption_track')
    if isinstance(cap, dict) and isinstance(cap.get('phrases'), list):
        theme = cap.get('theme', 'one_loud_word')
        for idx, ph in enumerate(cap['phrases']):
            if not isinstance(ph, dict):
                continue
            start_s = max(0.0, float(ph.get('start', 0.0) or 0.0))
            end_s = float(ph.get('end', start_s))
            dur_f = max(1, _sec_to_frames(max(0.0, end_s - start_s), fps))
            text = str(ph.get('text', '')).strip()
            words = ph.get('words') if isinstance(ph.get('words'), list) else []
            loud = [w.get('text', '') for w in words if isinstance(w, dict) and (w.get('emphasis') or w.get('accent'))]
            comment = text
            if loud:
                comment = f'{text} | emphasis: {", ".join(loud)}'
            markers.append(_make_marker(
                f'Caption: {text[:56]}' if text else f'Caption #{idx + 1}',
                _sec_to_frames(start_s, fps),
                dur_f,
                fps,
                color='CYAN',
                comment=comment,
                metadata={'sadeq_studio': {
                    'kind': 'caption_phrase',
                    'id': ph.get('id') or f'cap_{idx + 1:04d}',
                    'text': text,
                    'bidiText': ph.get('bidiText', text),
                    'theme': theme,
                    'y': cap.get('y'),
                    'words': copy.deepcopy(words),
                }},
            ))

    # 2. Beat macros from edit_spec (resolved via compiled layers/v2_clips/camera when available)
    layers = work.get('layers') if isinstance(work.get('layers'), list) else []
    v2_clips = work.get('v2_clips') if isinstance(work.get('v2_clips'), list) else []
    timeline = work.get('timeline') if isinstance(work.get('timeline'), list) else []

    layers_by_macro: dict[str, list[dict[str, Any]]] = {}
    for lyr in layers:
        if isinstance(lyr, dict) and lyr.get('sourceMacroId'):
            layers_by_macro.setdefault(str(lyr['sourceMacroId']), []).append(lyr)

    edit_spec = work.get('edit_spec') if isinstance(work.get('edit_spec'), dict) else None
    seen_beat_ids: set[str] = set()
    if edit_spec and isinstance(edit_spec.get('beats'), list):
        for idx, b in enumerate(edit_spec['beats']):
            if not isinstance(b, dict):
                continue
            bid = str(b.get('id') or f'beat_{idx + 1}')
            seen_beat_ids.add(bid)
            macro = str(b.get('macro') or 'beat')
            linked = layers_by_macro.get(bid) or []
            if linked:
                start_s = min(float(l.get('start', 0.0) or 0.0) for l in linked)
                end_s = max(float(l.get('end', start_s) or start_s) for l in linked)
            else:
                v2_match = next((v for v in v2_clips if isinstance(v, dict) and v.get('sourceMacroId') == bid), None)
                if v2_match:
                    start_s = float(v2_match.get('at', 0.0) or 0.0)
                    end_s = start_s + float(v2_match.get('duration', 1.0) or 1.0)
                else:
                    start_s = max(0.0, float(b.get('at', 0.0) or 0.0))
                    end_s = start_s + max(0.1, float(b.get('duration', 2.0) or 2.0))
            label = b.get('headline') or b.get('title') or b.get('value') or b.get('speaker_name') or b.get('quote') or macro
            markers.append(_make_marker(
                f'Beat [{macro}]: {str(label)[:48]}',
                _sec_to_frames(start_s, fps),
                max(1, _sec_to_frames(max(0.0, end_s - start_s), fps)),
                fps,
                color='ORANGE' if macro == 'camera_punch_in' else 'PURPLE',
                comment=f'macro={macro} id={bid}',
                metadata={'sadeq_studio': {
                    'kind': 'beat_macro',
                    'beat_id': bid,
                    'macro': macro,
                    'beat': copy.deepcopy(b),
                }},
            ))

    # 3. Independent overlay layers (structured cards, depth titles, text/image/icon)
    for idx, lyr in enumerate(layers):
        if not isinstance(lyr, dict):
            continue
        lid = str(lyr.get('id') or f'layer_{idx + 1}')
        ltype = str(lyr.get('type') or 'text')
        start_s = max(0.0, float(lyr.get('start', 0.0) or 0.0))
        end_s = float(lyr.get('end', start_s))
        dur_f = max(1, _sec_to_frames(max(0.0, end_s - start_s), fps))
        summary = str(
            lyr.get('name') or lyr.get('text') or lyr.get('title') or lyr.get('headline') or lyr.get('value') or ltype
        ).strip()
        color = 'YELLOW' if lyr.get('zPlane') == 'behind_subject' else ('PURPLE' if ltype not in ('text', 'image', 'icon') else 'BLUE')
        markers.append(_make_marker(
            f'Layer [{ltype}]: {summary[:52]}',
            _sec_to_frames(start_s, fps),
            dur_f,
            fps,
            color=color,
            comment=f'id={lid} zPlane={lyr.get("zPlane", "foreground")} locked={bool(lyr.get("locked", False))}',
            metadata={'sadeq_studio': {
                'kind': 'layer',
                'layer_id': lid,
                'type': ltype,
                'zPlane': lyr.get('zPlane', 'foreground'),
                'locked': bool(lyr.get('locked', False)),
                'sourceMacroId': lyr.get('sourceMacroId'),
                'x': lyr.get('x'),
                'y': lyr.get('y'),
                'width': lyr.get('width'),
                'text': lyr.get('text') or lyr.get('title') or lyr.get('headline') or lyr.get('value') or '',
            }},
        ))

    # 4. Clip camera punch-in markers if not already covered by edit_spec beats
    cursor_s = 0.0
    for c in timeline:
        if not isinstance(c, dict):
            continue
        speed = max(0.25, min(4.0, float(c.get('speed', 1.0) or 1.0)))
        dur_s = max(0.0, (float(c.get('end', 0.0)) - float(c.get('start', 0.0))) / speed)
        cam = c.get('camera')
        if isinstance(cam, dict) and cam.get('mode') not in (None, 'static'):
            macro_id = str(cam.get('sourceMacroId') or '')
            if not macro_id or macro_id not in seen_beat_ids:
                cam_at = cursor_s + float(cam.get('at', 0.0) or 0.0)
                cam_hold = float(cam.get('hold', min(2.0, dur_s)) or min(2.0, dur_s))
                markers.append(_make_marker(
                    f'Camera [{cam.get("mode")}]: {cam.get("scale", 1.0)}x',
                    _sec_to_frames(cam_at, fps),
                    max(1, _sec_to_frames(cam_hold, fps)),
                    fps,
                    color='ORANGE',
                    comment=f'anchor=({cam.get("anchorX", 50)}, {cam.get("anchorY", 38)})',
                    metadata={'sadeq_studio': {'kind': 'camera', 'clip_id': c.get('id'), 'camera': copy.deepcopy(cam)}},
                ))
        cursor_s += dur_s

    markers.sort(key=lambda m: (m['marked_range']['start_time']['value'], m['name']))
    return markers


def build_otio_timeline(
    project: dict[str, Any],
    work: dict[str, Any] | None = None,
    *,
    data_dir: str | Path | None = None,
    fps: float | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """Serialize a Sadeq Studio project/work into an OpenTimelineIO `Timeline.1` dict."""
    if not isinstance(project, dict):
        raise ValueError('project must be a dict')

    effective = _merge_work_and_project(project, work)
    eff_fps = _resolve_fps(effective, project, explicit_fps=fps)
    width, height, ratio = _resolve_dimensions(effective, project)
    data_path = Path(data_dir).expanduser().resolve() if data_dir else None

    asset_map = {
        str(a['id']): a
        for a in (project.get('assets') or [])
        if isinstance(a, dict) and a.get('id')
    }
    vo_assets = {
        str(a['id']): a
        for a in (project.get('voiceover_assets') or [])
        if isinstance(a, dict) and a.get('id')
    }

    timeline_clips = effective.get('timeline') if isinstance(effective.get('timeline'), list) else []
    v1_track, a1_track, _entries, total_frames = _build_v1_and_a1(timeline_clips, asset_map, eff_fps)
    v2_track = _build_v2_track(effective.get('v2_clips') or [], asset_map, eff_fps)
    a2_track, a3_track = _build_voiceover_and_music_tracks(effective, vo_assets, total_frames, eff_fps)
    a4_track = _build_sfx_track(effective, data_path, eff_fps)
    stack_markers = _build_timeline_markers(effective, eff_fps)

    work_id = effective.get('work_id') or effective.get('active_work_id') or project.get('active_work_id')
    work_title = name
    if not work_title:
        work_list = project.get('work_list') or project.get('video_works') or []
        match = next((w for w in work_list if isinstance(w, dict) and w.get('id') == work_id), None)
        if match and match.get('title'):
            work_title = str(match['title'])
        else:
            work_title = f'{project.get("name") or "Sadeq Studio"} · {work_id or "timeline"}'

    audio_tracks = effective.get('audio_tracks') if isinstance(effective.get('audio_tracks'), dict) else {}

    doc: dict[str, Any] = {
        'OTIO_SCHEMA': 'Timeline.1',
        'name': str(work_title)[:160],
        'global_start_time': _rt(0.0, eff_fps),
        'metadata': {
            'sadeq_studio': {
                'exporter': 'sadeq_studio.otio_export',
                'exporter_version': '1.0',
                'schema_version': effective.get('schema_version', 'sadeq.timeline.v2'),
                'project_id': project.get('id'),
                'project_name': project.get('name'),
                'work_id': work_id,
                'ratio': ratio,
                'width': width,
                'height': height,
                'fps': eff_fps,
                'duration_frames': total_frames,
                'duration_sec': round(total_frames / eff_fps, 4),
                'style_pack': effective.get('style_pack'),
                'film_finish': copy.deepcopy(effective.get('film_finish')),
                'target_lufs': audio_tracks.get('targetLufs', -14.0),
                'source_media_read_only': True,
                'handoff_mode': 'manual_otio_import',
                'exported_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            },
        },
        'tracks': {
            'OTIO_SCHEMA': 'Stack.1',
            'name': 'tracks',
            'source_range': None,
            'effects': [],
            'markers': stack_markers,
            'enabled': True,
            'metadata': {},
            'children': [
                v1_track,
                v2_track,
                a1_track,
                a2_track,
                a3_track,
                a4_track,
            ],
        },
    }
    return doc


def _validate_rt(rt: Any, path: str, errors: list[str]) -> None:
    if not isinstance(rt, dict) or rt.get('OTIO_SCHEMA') != 'RationalTime.1':
        errors.append(f'{path}: expected RationalTime.1')
        return
    if not _is_finite(rt.get('rate')) or float(rt['rate']) <= 0:
        errors.append(f'{path}.rate: must be finite > 0')
    if not _is_finite(rt.get('value')):
        errors.append(f'{path}.value: must be finite')


def _validate_tr(tr: Any, path: str, errors: list[str], *, allow_zero: bool = True) -> None:
    if not isinstance(tr, dict) or tr.get('OTIO_SCHEMA') != 'TimeRange.1':
        errors.append(f'{path}: expected TimeRange.1')
        return
    _validate_rt(tr.get('start_time'), f'{path}.start_time', errors)
    _validate_rt(tr.get('duration'), f'{path}.duration', errors)
    st = tr.get('start_time')
    du = tr.get('duration')
    if isinstance(st, dict) and _is_finite(st.get('value')) and float(st['value']) < 0:
        errors.append(f'{path}.start_time.value: cannot be negative')
    if isinstance(du, dict) and _is_finite(du.get('value')):
        dv = float(du['value'])
        if (allow_zero and dv < 0) or (not allow_zero and dv <= 0):
            errors.append(f'{path}.duration.value: invalid duration {dv}')


def _validate_markers(markers: Any, path: str, errors: list[str]) -> None:
    if not isinstance(markers, list):
        errors.append(f'{path}: markers must be a list')
        return
    for i, m in enumerate(markers):
        mp = f'{path}[{i}]'
        if not isinstance(m, dict) or m.get('OTIO_SCHEMA') != 'Marker.2':
            errors.append(f'{mp}: expected Marker.2')
            continue
        _validate_tr(m.get('marked_range'), f'{mp}.marked_range', errors, allow_zero=True)
        color = m.get('color')
        if color not in OTIO_VALID_MARKER_COLORS:
            errors.append(f'{mp}.color: invalid marker color {color!r}')


def validate_otio(doc: Any) -> dict[str, Any]:
    """Validate an OpenTimelineIO Timeline.1 dictionary structure."""
    errors: list[str] = []
    if not isinstance(doc, dict):
        return {'ok': False, 'errors': ['root: OTIO document must be an object']}
    if doc.get('OTIO_SCHEMA') != 'Timeline.1':
        errors.append(f'root.OTIO_SCHEMA: expected "Timeline.1", got {doc.get("OTIO_SCHEMA")!r}')
    if not isinstance(doc.get('name'), str) or not doc['name'].strip():
        errors.append('root.name: must be a non-empty string')

    _validate_rt(doc.get('global_start_time'), 'root.global_start_time', errors)

    tracks = doc.get('tracks')
    if not isinstance(tracks, dict) or tracks.get('OTIO_SCHEMA') != 'Stack.1':
        errors.append('root.tracks: expected Stack.1')
    else:
        _validate_markers(tracks.get('markers', []), 'root.tracks.markers', errors)
        children = tracks.get('children')
        if not isinstance(children, list) or not children:
            errors.append('root.tracks.children: must be a non-empty list of tracks')
        else:
            for ti, trk in enumerate(children):
                tp = f'tracks[{ti}]'
                if not isinstance(trk, dict) or trk.get('OTIO_SCHEMA') != 'Track.1':
                    errors.append(f'{tp}: expected Track.1')
                    continue
                if trk.get('kind') not in ('Video', 'Audio'):
                    errors.append(f'{tp}.kind: expected Video or Audio, got {trk.get("kind")!r}')
                _validate_markers(trk.get('markers', []), f'{tp}.markers', errors)
                t_children = trk.get('children')
                if not isinstance(t_children, list):
                    errors.append(f'{tp}.children: must be a list')
                    continue
                for ci, item in enumerate(t_children):
                    cp = f'{tp}.children[{ci}]'
                    if not isinstance(item, dict):
                        errors.append(f'{cp}: item must be an object')
                        continue
                    schema = item.get('OTIO_SCHEMA')
                    if schema == 'Clip.2':
                        _validate_tr(item.get('source_range'), f'{cp}.source_range', errors, allow_zero=False)
                        refs = item.get('media_references')
                        active_key = item.get('active_media_reference_key')
                        if not isinstance(refs, dict) or active_key not in refs:
                            errors.append(f'{cp}.media_references: missing active reference {active_key!r}')
                        else:
                            ref = refs[active_key]
                            if not isinstance(ref, dict) or ref.get('OTIO_SCHEMA') not in ('ExternalReference.1', 'MissingReference.1'):
                                errors.append(f'{cp}.media_references[{active_key}]: invalid reference schema')
                        _validate_markers(item.get('markers', []), f'{cp}.markers', errors)
                    elif schema == 'Gap.1':
                        _validate_tr(item.get('source_range'), f'{cp}.source_range', errors, allow_zero=True)
                    elif schema == 'Transition.1':
                        _validate_rt(item.get('in_offset'), f'{cp}.in_offset', errors)
                        _validate_rt(item.get('out_offset'), f'{cp}.out_offset', errors)
                    else:
                        errors.append(f'{cp}.OTIO_SCHEMA: unsupported composable schema {schema!r}')

    # Confirm strict JSON serializability (no NaN/Infinity)
    if not errors:
        try:
            json.dumps(doc, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as exc:
            errors.append(f'json: non-serializable value ({exc})')

    return {'ok': not errors, 'errors': errors}


def _resolve_safe_export_path(
    data_dir: str | Path,
    project_id: str,
    work_id: str | None,
    output_path: str | Path | None = None,
    filename: str | None = None,
) -> Path:
    if not isinstance(project_id, str) or not _SAFE_PID_RE.fullmatch(project_id):
        raise ValueError(f'Invalid project_id for OTIO export: {project_id!r}')

    exports_dir = (Path(data_dir).expanduser().resolve() / project_id / 'exports').resolve()

    if output_path is not None:
        candidate = Path(output_path).expanduser().resolve()
        try:
            candidate.relative_to(exports_dir)
        except ValueError as exc:
            raise ValueError(
                f'OTIO output path must stay strictly inside {exports_dir} (source media directories are read-only)'
            ) from exc
        if candidate.suffix.lower() != '.otio':
            candidate = candidate.with_suffix('.otio')
        return candidate

    if filename is not None:
        clean = str(filename).strip()
        if '/' in clean or '\\' in clean or '..' in clean or not _SAFE_FILENAME_RE.fullmatch(clean):
            raise ValueError(f'Invalid OTIO filename {filename!r}')
        if not clean.lower().endswith('.otio'):
            clean += '.otio'
        return exports_dir / clean

    stamp = time.strftime('%Y%m%d-%H%M%S')
    wid_tag = re.sub(r'[^A-Za-z0-9_-]', '', str(work_id or 'work'))[:16] or 'work'
    return exports_dir / f'otio-{wid_tag}-{stamp}-{uuid.uuid4().hex[:4]}.otio'


def export_work_to_otio(
    project: dict[str, Any],
    work: dict[str, Any] | None = None,
    *,
    data_dir: str | Path,
    output_path: str | Path | None = None,
    filename: str | None = None,
    fps: float | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """Build, validate, and atomically write an `.otio` file strictly inside `<data_dir>/<pid>/exports/`."""
    pid = str(project.get('id') or '')
    effective_work_id = (
        (work.get('work_id') or work.get('active_work_id')) if isinstance(work, dict) else None
    ) or project.get('active_work_id')

    target = _resolve_safe_export_path(
        data_dir=data_dir,
        project_id=pid,
        work_id=effective_work_id,
        output_path=output_path,
        filename=filename,
    )

    doc = build_otio_timeline(
        project,
        work,
        data_dir=data_dir,
        fps=fps,
        name=name,
    )
    check = validate_otio(doc)
    if not check['ok']:
        raise ValueError('OTIO validation failed: ' + '; '.join(check['errors']))

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f'.{target.name}.{uuid.uuid4().hex[:8]}.tmp')
    payload = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    tmp.write_text(payload, encoding='utf-8')
    tmp.replace(target)

    meta = doc['metadata']['sadeq_studio']
    track_summary = [
        {
            'name': t['name'],
            'kind': t['kind'],
            'items': len(t['children']),
            'clips': sum(1 for c in t['children'] if c.get('OTIO_SCHEMA') == 'Clip.2'),
            'transitions': sum(1 for c in t['children'] if c.get('OTIO_SCHEMA') == 'Transition.1'),
            'markers': len(t.get('markers', [])),
        }
        for t in doc['tracks']['children']
    ]

    return {
        'ok': True,
        'path': str(target),
        'project_id': pid,
        'work_id': effective_work_id,
        'fps': meta['fps'],
        'duration_sec': meta['duration_sec'],
        'duration_frames': meta['duration_frames'],
        'tracks': track_summary,
        'marker_count': len(doc['tracks']['markers']),
        'source_media_read_only': True,
        'handoff_note': (
            'OpenTimelineIO (.otio) file exported for manual import into DaVinci Resolve '
            '(File -> Import -> Timeline). No live DaVinci scripting bridge is connected; '
            'original source media files were not modified.'
        ),
    }


def _load_project_and_work(data_dir: Path, project_id: str, work_id: str | None = None) -> tuple[dict[str, Any], dict[str, Any] | None]:
    p_path = data_dir / project_id / 'project.json'
    if not p_path.is_file():
        raise FileNotFoundError(f'Project not found: {p_path}')
    project = json.loads(p_path.read_text(encoding='utf-8'))
    work = None
    if work_id and work_id != project.get('active_work_id'):
        w_path = data_dir / project_id / 'works' / work_id / 'edit.json'
        if not w_path.is_file():
            raise FileNotFoundError(f'Work not found: {w_path}')
        work = json.loads(w_path.read_text(encoding='utf-8'))
        work['work_id'] = work_id
    return project, work


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Export a Sadeq Studio work to OpenTimelineIO (.otio).')
    parser.add_argument('--project', required=True, help='Project ID (12-char hex)')
    parser.add_argument('--work', default=None, help='Optional work ID (defaults to active work)')
    parser.add_argument(
        '--data-dir',
        default=os.environ.get('SADEQ_DATA_DIR', str(Path(__file__).resolve().parent / 'data')),
        help='Sadeq Studio local data directory',
    )
    parser.add_argument('--out', default=None, help='Optional output .otio path (must stay inside <data_dir>/<pid>/exports/)')
    parser.add_argument('--filename', default=None, help='Optional output filename inside <data_dir>/<pid>/exports/')
    parser.add_argument('--fps', type=float, default=None, help='Override timeline frame rate')
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir).expanduser().resolve()
    project, work = _load_project_and_work(data_dir, args.project, args.work)
    result = export_work_to_otio(
        project,
        work,
        data_dir=data_dir,
        output_path=args.out,
        filename=args.filename,
        fps=args.fps,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
