#!/usr/bin/env python3
"""Open-Track Adobe Premiere Pro Bridge for Sadeq Studio (v0.29.0).

Exports a non-destructive Premiere Pro bundle strictly inside `<data_dir>/<pid>/exports/<version>-premiere/`
using pure Python 3 stdlib + optional `ffmpeg`/`ffprobe`. Source media stays strictly read-only.
Deliverables: `sequence.xml` (FCP7 XML v4), `import_to_premiere.jsx`, `sadeq_flow_manifest.json`.
"""
from __future__ import annotations

import argparse, copy, datetime, json, math, os, re, shutil, subprocess, time, urllib.parse, uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SNAPPY = {"pop", "kinetic", "slam", "whip", "snap", "punch", "card", "zoom"}
AE_CURVES = {"aeSnappy": [0.22, 0.0, 0.14, 1.0], "aeSilk": [0.76, 0.0, 0.24, 1.0]}
_WORK_KEYS = ("timeline", "v2_clips", "layers", "caption_track", "audio_tracks", "film_finish",
              "voiceover", "ratio", "renderer", "style_pack", "typography", "export_settings",
              "edit_spec", "cutout", "cutout_alpha")

def _num(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or val is None: return float(default)
    try:
        f = float(val)
        return f if math.isfinite(f) else float(default)
    except (TypeError, ValueError):
        return float(default)

def _pos(val: Any) -> bool: return not isinstance(val, bool) and val is not None and _num(val, -1.0) > 0.0
def _f(sec: float, fps: int) -> int: return int(round(max(0.0, float(sec)) * int(fps)))
def _db_to_linear(db: float) -> float: return 0.0 if db <= -90.0 else max(0.0, min(3.98109, 10.0 ** (float(db) / 20.0)))
def _as_dict(val: Any) -> dict[str, Any]: return val if isinstance(val, dict) else {"path": str(val)}

def _path_to_fcp7_url(path: str | Path) -> str:
    norm = os.path.normpath(os.path.expanduser(str(path).strip()))
    return "file://localhost" + urllib.parse.quote(norm if norm.startswith("/") else "/" + norm, safe="/-._~@")

def _hex_to_rgba(color: Any) -> tuple[int, int, int, int]:
    h = str(color or "#FFFFFF").strip().lstrip("#")
    h = "".join(c * 2 for c in h) if len(h) == 3 else h
    try: return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255) if len(h) >= 6 else (255, 255, 255, 255)
    except ValueError: return (255, 255, 255, 255)

def _run_ffmpeg(cmd: list[str], out_path: Path, timeout: int = 120) -> bool:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return res.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0
    except (OSError, subprocess.SubprocessError):
        return False

def _probe_duration(path: str | Path | None) -> float | None:
    if not path or not Path(path).is_file() or not shutil.which("ffprobe"): return None
    try:
        res = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                             capture_output=True, text=True, timeout=8, check=False)
        val = _num(res.stdout.strip(), -1.0)
        return val if res.returncode == 0 and val > 0 else None
    except (OSError, subprocess.SubprocessError):
        return None

def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(text, encoding="utf-8"); tmp.replace(path)

def _clip(cid: str, name: str, path: str, sf: int, dur_f: int, track: str,
          *, in_f: int = 0, file_f: int | None = None, vol_db: float = 0.0, **kw: Any) -> dict[str, Any]:
    d = max(1, int(dur_f))
    return {"id": cid, "name": name, "path": path, "start_frame": sf, "end_frame": sf + d,
            "in_frame": in_f, "out_frame": in_f + d, "file_frames": max(in_f + d, int(file_f or d)),
            "volume_db": float(vol_db), "track": track, **kw}

def _make_title(tid: str, name: str, text: str, bidi: str, st_s: float, en_s: float, fps: int,
                *, font: str, size: float, weight: int, color: str, x: float, y: float,
                direction: str, z_plane: str, motion: str, enter_d: float, exit_d: float, enabled: bool) -> dict[str, Any]:
    sf, end_sec = _f(st_s, fps), max(en_s, st_s + 1.0 / fps)
    ef, preset = max(sf + 1, _f(end_sec, fps)), ("aeSnappy" if motion.strip().lower() in _SNAPPY else "aeSilk")
    return {"id": tid, "name": name, "track": "V4_Arabic_Titles", "text": text, "bidi_text": bidi,
            "start_frame": sf, "end_frame": ef, "start_sec": round(st_s, 4), "end_sec": round(end_sec, 4),
            "font": font, "font_size": size, "font_weight": weight, "color": color, "x": x, "y": y,
            "rtl": direction.lower() != "ltr", "dir": direction.lower(), "z_plane": z_plane, "motion": motion,
            "ae_easing_preset": preset, "ae_easing_curve": list(AE_CURVES[preset]),
            "enter_duration": enter_d, "exit_duration": exit_d, "enabled": enabled}

def _pack_lanes(items: list[dict[str, Any]], base_name: str, fmt: str) -> list[tuple[str, list[dict[str, Any]]]]:
    lanes: list[tuple[int, list[dict[str, Any]]]] = []
    for it in sorted(items, key=lambda x: (x["start_frame"], x["end_frame"], x.get("id", ""))):
        for idx, (last_end, bucket) in enumerate(lanes):
            if last_end <= it["start_frame"]:
                bucket.append(it); lanes[idx] = (it["end_frame"], bucket); break
        else:
            lanes.append((it["end_frame"], [it]))
    if not lanes: return [(base_name, [])]
    out: list[tuple[str, list[dict[str, Any]]]] = []
    for i, (_, bucket) in enumerate(lanes):
        tname = base_name if i == 0 else fmt.format(idx=i + 1, num=3 + i)
        for it in bucket: it["track"] = tname
        out.append((tname, bucket))
    return out

def _load_project_work(data_dir: Path, pid: str, wid: str | None) -> tuple[dict[str, Any], dict[str, Any], str | None, Path]:
    if not isinstance(pid, str) or not _SAFE_ID_RE.fullmatch(pid): raise ValueError(f"Invalid project id: {pid!r}")
    pdir = (data_dir / pid).resolve()
    pfile = pdir / "project.json"
    if not pfile.is_file(): raise FileNotFoundError(f"Project file not found: {pfile}")
    project = json.loads(pfile.read_text(encoding="utf-8"))
    resolved_wid, work = wid or project.get("active_work_id"), copy.deepcopy(project)
    if wid is not None:
        if not isinstance(wid, str) or not _SAFE_ID_RE.fullmatch(wid): raise ValueError(f"Invalid work id: {wid!r}")
        if wid != project.get("active_work_id"):
            efile = pdir / "works" / wid / "edit.json"
            if not efile.is_file(): raise FileNotFoundError(f"Work edit.json not found: {efile}")
            edit = json.loads(efile.read_text(encoding="utf-8"))
            for k in _WORK_KEYS:
                if k in edit and edit[k] is not None: work[k] = copy.deepcopy(edit[k])
    return project, work, resolved_wid, pdir

def _resolve_meta(project: dict[str, Any], work: dict[str, Any], wid: str | None, extra: dict[str, Any], pdir: Path) -> tuple[int, int, int, str, str, str, Path]:
    es = work.get("export_settings") if isinstance(work.get("export_settings"), dict) else {}
    pes = project.get("export_settings") if isinstance(project.get("export_settings"), dict) else {}
    exports = [e for e in (project.get("exports") or []) if isinstance(e, dict)]
    exp = next((e for e in reversed(exports) if wid and e.get("work_id") == wid), exports[-1] if exports else None)
    assets = [a for a in (project.get("assets") or []) if isinstance(a, dict)]
    fps = max(1, int(round(_num(extra.get("fps") or es.get("fps") or pes.get("fps") or (exp or {}).get("fps") or (assets[0].get("fps") if assets else None) or 30, 30.0))))
    ratio = str(work.get("ratio") or project.get("ratio") or "9:16")
    is_4k = str(es.get("resolution") or pes.get("resolution") or "1080").lower() == "4k"
    dims = {"16:9": (3840, 2160) if is_4k else (1920, 1080), "1:1": (2160, 2160) if is_4k else (1080, 1080), "4:5": (2160, 2700) if is_4k else (1080, 1350)}
    w, h = (int(es["width"]), int(es["height"])) if (_pos(es.get("width")) and _pos(es.get("height"))) else dims.get(ratio, (2160, 3840) if is_4k else (1080, 1920))
    raw_ver = extra.get("version") or (exp or {}).get("version") or f"{time.strftime('%Y%m%d-%H%M%S')}-{(wid or 'work')[:6]}"
    version = re.sub(r"[^A-Za-z0-9._-]", "_", str(raw_ver).strip())[:80] or "v1"
    exports_root = (pdir / "exports").resolve()
    bundle_dir = (exports_root / f"{version}-premiere").resolve(); bundle_dir.relative_to(exports_root)
    wrow = next((r for r in (project.get("video_works") or []) if isinstance(r, dict) and r.get("id") == wid), None)
    seq_name = str((wrow or {}).get("title") or project.get("name") or f"Sadeq Studio {project.get('id', '')}").strip()[:140]
    return fps, w, h, ratio, version, seq_name, bundle_dir

def _render_prores_4444(src: Path, stems_dir: Path, fps: int) -> tuple[Path, bool]:
    if not shutil.which("ffmpeg"): return src, False
    stems_dir.mkdir(parents=True, exist_ok=True)
    out_mov = stems_dir / "subject_alpha_4444.mov"
    enc = ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-movflags", "+faststart", str(out_mov)]
    cmds = (
        [["ffmpeg", "-y", "-framerate", str(fps), "-pattern_type", "glob", "-i", str(src / "*.png"), *enc]] if src.is_dir() and any(src.glob("*.png"))
        else ([["ffmpeg", "-y", "-c:v", "libvpx-vp9", "-i", str(src), *enc], ["ffmpeg", "-y", "-i", str(src), *enc]] if src.is_file() and src.suffix.lower() == ".webm"
              else ([["ffmpeg", "-y", "-loop", "1", "-framerate", str(fps), "-i", str(src), "-t", "1", *enc]] if src.is_file() and src.suffix.lower() == ".png" else []))
    )
    return next(((out_mov, True) for cmd in cmds if _run_ffmpeg(cmd, out_mov, 180)), (src, False))

def _stage_dialogue_wav(src_path: str | None, stems_dir: Path) -> str | None:
    if not src_path: return None
    p = Path(src_path).expanduser()
    if not p.is_file(): return str(src_path)
    stems_dir.mkdir(parents=True, exist_ok=True)
    if p.suffix.lower() == ".wav":
        dst = stems_dir / p.name
        if p.resolve() != dst.resolve(): shutil.copy2(p, dst)
        return str(dst)
    dst = stems_dir / f"{p.stem}_48k.wav"
    return str(dst) if shutil.which("ffmpeg") and _run_ffmpeg(["ffmpeg", "-y", "-i", str(p), "-vn", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(dst)], dst, 60) else str(p)

def _resolve_sfx_path(cue: dict[str, Any], vo_map: dict[str, dict[str, Any]], data_dir: Path, stems_dir: Path) -> str:
    if cue.get("path"): return str(cue["path"])
    va = vo_map.get(str(cue.get("asset") or "")) or {}
    if va.get("path"): return str(va["path"])
    preset = str(cue.get("preset") or cue.get("name") or cue.get("id") or "sfx").strip()
    cached = data_dir / ".render-cache" / "assets" / "sfx" / f"{preset}.wav"
    if cached.is_file(): return str(cached)
    if (data_dir / "sfx-library").is_dir():
        for ext in (".wav", ".mp3"):
            hit = next((data_dir / "sfx-library").rglob(f"{preset}{ext}"), None)
            if hit is not None: return str(hit)
    return str(stems_dir / f"{re.sub(r'[^A-Za-z0-9._-]', '_', preset) or 'sfx'}.wav")

def _collect_tracks(project: dict[str, Any], work: dict[str, Any], pdir: Path, data_dir: Path,
                    stems_dir: Path, fps: int, render_prores_alpha: bool, extra: dict[str, Any]) -> dict[str, Any]:
    assets = {str(a["id"]): a for a in (project.get("assets") or []) if isinstance(a, dict) and a.get("id")}
    vo_map = {str(a["id"]): a for a in (project.get("voiceover_assets") or []) if isinstance(a, dict) and a.get("id")}
    at = work.get("audio_tracks") if isinstance(work.get("audio_tracks"), dict) else {}

    # V1_Base
    v1, cursor_f = [], 0
    for idx, c in enumerate(work.get("timeline") or []):
        if isinstance(c, dict):
            a = assets.get(str(c.get("asset") or "")) or {}
            st, en, path = max(0.0, _num(c.get("start"))), _num(c.get("end")), str(a.get("path") or c.get("path") or "")
            if en > st and path:
                spd, in_f = max(0.25, min(4.0, _num(c.get("speed"), 1.0))), _f(st, fps)
                raw_df = max(1, _f(en, fps) - in_f)
                df = max(1, int(round(raw_df / spd))) if abs(spd - 1.0) > 1e-4 else raw_df
                v1.append(_clip(str(c.get("id") or f"v1_{idx + 1:03d}"), str(c.get("label") or a.get("name") or Path(path).name), path, cursor_f, df, "V1_Base", in_f=in_f, file_f=_f(_num(a.get("duration"), en), fps), vol_db=_num(c.get("audioGain")), mute=bool(c.get("mute", False)), speed=spd))
                cursor_f += df
    if not v1 and extra.get("base_video"):
        bv = _as_dict(extra["base_video"])
        cursor_f = max(1, _f(_num(bv.get("duration")) or _probe_duration(bv["path"]) or 10.0, fps))
        v1.append(_clip("v1_base_001", Path(bv["path"]).name, bv["path"], 0, cursor_f, "V1_Base", mute=False))

    # V2_Subject_Alpha
    v2, cutout_info = [], None
    raw_cut = extra.get("cutout_alpha") or work.get("cutout_alpha") or work.get("cutout") or project.get("cutout_alpha") or project.get("cutout") or next((a.get("path") for a in assets.values() if a.get("role") == "cutout" or a.get("kind") == "cutout"), None)
    if raw_cut:
        cd = _as_dict(raw_cut); cp, prores_ok = Path(cd["path"]).expanduser(), False
        if render_prores_alpha and (cp.is_dir() or cp.suffix.lower() in (".webm", ".png")):
            cp, prores_ok = _render_prores_4444(cp, stems_dir, fps)
        probed = None if _pos(cd.get("duration")) or cp.is_dir() else _probe_duration(cp)
        df = max(1, _f(float(cd["duration"]), fps) if _pos(cd.get("duration")) else (len(list(cp.glob("*.png"))) if cp.is_dir() else (_f(probed, fps) if probed else (cursor_f or fps * 5))))
        v2.append(_clip("v2_subject_alpha", cp.name, str(cp), _f(_num(cd.get("start")), fps), df, "V2_Subject_Alpha", prores_4444=prores_ok))
        cutout_info = {"path": str(cp), "prores_4444": prores_ok, "track": "V2_Subject_Alpha"}

    # V3_Overlays (v2_clips + non-text media layers + extra overlays)
    v3_raw: list[dict[str, Any]] = []
    for idx, vc in enumerate(work.get("v2_clips") or []):
        if isinstance(vc, dict):
            a = assets.get(str(vc.get("asset") or "")) or {}
            path, src_s = str(vc.get("path") or a.get("path") or ""), max(0.0, _num(vc.get("start")))
            dur_s = _num(vc.get("duration"), max(0.0, _num(vc.get("end"), src_s) - src_s))
            if path and dur_s > 0:
                v3_raw.append(_clip(str(vc.get("id") or f"v3_ov_{idx + 1:03d}"), str(a.get("name") or Path(path).name), path, _f(_num(vc.get("at")), fps), _f(dur_s, fps), "V3_Overlays", in_f=_f(src_s, fps), file_f=_f(_num(a.get("duration"), src_s + dur_s), fps)))
    ext_ov = extra.get("overlays") or []
    media_lyrs = [l for l in (work.get("layers") or []) if isinstance(l, dict) and str(l.get("type") or "text") != "text"] + [_as_dict(o) for o in ([ext_ov] if isinstance(ext_ov, (str, Path, dict)) else ext_ov)]
    for idx, od in enumerate(media_lyrs):
        path = str(od.get("path") or (assets.get(str(od.get("asset") or "")) or {}).get("path") or "")
        if path:
            at_s = max(0.0, _num(od.get("at", od.get("start"))))
            dur_s = _num(od.get("duration"), max(0.5, _num(od.get("end"), at_s + 1.5) - at_s))
            v3_raw.append(_clip(str(od.get("id") or f"v3_ext_{idx + 1:03d}"), str(od.get("name") or Path(path).name), path, _f(at_s, fps), _f(dur_s, fps), "V3_Overlays"))
    v3 = sorted(v3_raw, key=lambda x: (x["start_frame"], x["end_frame"]))

    # V4_Arabic_Titles (text layers + caption_track)
    titles, def_font = [], str((work.get("typography") or {}).get("font") or "29LT Bukra")
    for idx, lyr in enumerate(work.get("layers") or []):
        if isinstance(lyr, dict):
            txt = str(lyr.get("text") or lyr.get("title") or lyr.get("headline") or "").strip()
            if str(lyr.get("type") or "text") == "text" or (txt and not lyr.get("path")):
                titles.append(_make_title(str(lyr.get("id") or f"title_{idx + 1:03d}"), str(lyr.get("name") or txt[:48] or f"Title {idx + 1}"), txt, str(lyr.get("bidiText") or txt), max(0.0, _num(lyr.get("start"))), _num(lyr.get("end")), fps, font=str(lyr.get("font") or def_font), size=_num(lyr.get("fontSize"), 52.0), weight=int(_num(lyr.get("fontWeight"), 700)), color=str(lyr.get("color") or "#FFFFFF"), x=_num(lyr.get("x"), 50.0), y=_num(lyr.get("y"), 75.0), direction=str(lyr.get("dir") or "rtl"), z_plane=str(lyr.get("zPlane") or "foreground"), motion=str(lyr.get("motion") or work.get("motion_style") or "blur"), enter_d=_num(lyr.get("enterDuration"), 0.3), exit_d=_num(lyr.get("exitDuration"), 0.18), enabled=bool(lyr.get("enabled", True))))
    cap = work.get("caption_track") if isinstance(work.get("caption_track"), dict) else None
    for idx, ph in enumerate((cap or {}).get("phrases") or []):
        if isinstance(ph, dict) and str(ph.get("text") or "").strip():
            txt, st_s = str(ph["text"]).strip(), max(0.0, _num(ph.get("start")))
            titles.append(_make_title(str(ph.get("id") or f"cap_{idx + 1:03d}"), f"Caption · {txt[:36]}", txt, str(ph.get("bidiText") or txt), st_s, max(_num(ph.get("end")), st_s + 0.5), fps, font=def_font, size=48.0, weight=700, color="#FFFFFF", x=50.0, y=_num(cap.get("y"), 76.0), direction="rtl", z_plane="foreground", motion="pop", enter_d=0.24, exit_d=0.14, enabled=True))

    # A1_Dialogue_VO & A2_Music_Bed
    a1, dialogue_stem, a2, music_stem = [], None, [], None
    lvo = work.get("voiceover") if isinstance(work.get("voiceover"), dict) else None
    lvo_kind = (vo_map.get(str((lvo or {}).get("asset") or "")) or {}).get("kind")
    vo_cfg = extra.get("vo_purified") or extra.get("dialogue") or extra.get("voiceover") or at.get("voiceover") or (lvo if lvo and lvo.get("enabled") and lvo_kind != "music" else None) or next(({"path": str(c)} for c in (pdir / "vo_purified.wav", pdir / "audio" / "vo_purified.wav") if c.is_file()), None)
    if vo_cfg is not None:
        vd = _as_dict(vo_cfg); va = vo_map.get(str(vd.get("asset") or "")) or {}; raw_p = vd.get("path") or va.get("path")
        if vd.get("enabled", True) and raw_p:
            staged = _stage_dialogue_wav(str(raw_p), stems_dir) or str(raw_p)
            off_s, ts, te = max(0.0, _num(vd.get("offset", vd.get("start")))), max(0.0, _num(vd.get("trimStart"))), _num(vd.get("trimEnd"))
            dur_s = (te - ts) if te > ts else (_num(va.get("duration")) - ts if _pos(va.get("duration")) else (_probe_duration(staged) or max(1.0, cursor_f / fps - off_s)))
            vdb = _num(vd.get("volumeDb", vd.get("volume_db")), round(20.0 * math.log10(float(vd["gain"])), 2) if _pos(vd.get("gain")) else 0.0)
            a1.append(_clip("a1_dialogue_vo", Path(staged).name, staged, _f(off_s, fps), _f(max(0.1, dur_s), fps), "A1_Dialogue_VO", in_f=_f(ts, fps), vol_db=vdb))
            dialogue_stem = {"path": staged, "track": "A1_Dialogue_VO", "volume_db": vdb, "sample_rate": 48000}
    if not a1:
        a1 = [_clip(f"a1_{c['id']}", f"{c['name']} [Audio]", c["path"], c["start_frame"], c["end_frame"] - c["start_frame"], "A1_Dialogue_VO", in_f=c["in_frame"], file_f=c["file_frames"], vol_db=c["volume_db"]) for c in v1 if not c.get("mute")]

    m_cfg = extra.get("music") or extra.get("music_bed") or at.get("music") or ({"path": vo_map[str(lvo["asset"])].get("path"), "asset": lvo["asset"], "volumeDb": -16.0} if lvo and lvo.get("enabled") and lvo_kind == "music" else None)
    if m_cfg is not None:
        md = _as_dict(m_cfg); ma = vo_map.get(str(md.get("asset") or "")) or {}; mp = md.get("path") or ma.get("path")
        if md.get("enabled", True) and mp:
            sf, so_s = _f(max(0.0, _num(md.get("offset"))), fps), max(0.0, _num(md.get("startOffset", md.get("start_offset"))))
            mdur, avail = _num(ma.get("duration")) or (_probe_duration(mp) or 0.0), max(1, (cursor_f or fps * 30) - sf)
            df, vdb = (min(avail, max(1, _f(mdur - so_s, fps))) if mdur > so_s else avail), _num(md.get("volumeDb", md.get("volume_db")), -16.0)
            a2.append(_clip("a2_music_bed", Path(str(mp)).name, str(mp), sf, df, "A2_Music_Bed", in_f=_f(so_s, fps), file_f=_f(mdur, fps) if mdur > 0 else None, vol_db=vdb))
            music_stem = {"path": str(mp), "track": "A2_Music_Bed", "volume_db": vdb, "duck_db": _num(md.get("duckDb", md.get("duck_db")), -12.0), "fade_in": _num(md.get("fadeIn", md.get("fade_in")), 0.5), "fade_out": _num(md.get("fadeOut", md.get("fade_out")), 1.0)}

    # A3_SFX_Foley + overflow A4_SFX_Foley_2...
    sfx_raw: list[dict[str, Any]] = []
    for idx, cue in enumerate(list(at.get("sfx") or []) + list(extra.get("sfx") or []) + list(extra.get("foley") or [])):
        if isinstance(cue, dict):
            at_s, sp = max(0.0, _num(cue.get("at", cue.get("start")))), _resolve_sfx_path(cue, vo_map, data_dir, stems_dir)
            va = vo_map.get(str(cue.get("asset") or "")) or {}
            dur_s = float(cue["duration"]) if _pos(cue.get("duration")) else (float(cue["end"]) - at_s if _num(cue.get("end")) > at_s else (float(va["duration"]) if _pos(va.get("duration")) else (_probe_duration(sp) or 0.5)))
            df, preset = max(1, _f(dur_s, fps)), str(cue.get("preset") or cue.get("name") or Path(sp).stem)
            vdb = _num(cue.get("volumeDb", cue.get("volume_db", cue.get("gain_db"))), -18.0)
            sfx_raw.append(_clip(str(cue.get("id") or f"sfx_{idx + 1:03d}"), str(cue.get("name") or preset), sp, _f(at_s, fps), df, "A3_SFX_Foley", vol_db=vdb, preset=preset, at_sec=round(at_s, 4), duration_sec=round(df / fps, 4)))

    sfx_lanes, title_lanes = _pack_lanes(sfx_raw, "A3_SFX_Foley", "A{num}_SFX_Foley_{idx}"), _pack_lanes(titles, "V4_Arabic_Titles", "V4_Arabic_Titles_{idx}")
    ends = [cursor_f] + [it["end_frame"] for grp in (v2, v3, titles, a1, a2, sfx_raw) for it in grp]
    return {"total_frames": max(1, max(ends)), "v1": v1, "v2": v2, "v3": v3, "title_lanes": title_lanes, "arabic_titles": titles, "a1": a1, "a2": a2, "sfx_lanes": sfx_lanes, "sfx_items": sfx_raw, "cutout_info": cutout_info, "dialogue_stem": dialogue_stem, "music_stem": music_stem}

def _el(parent: ET.Element, tag: str, text: Any = None, **attrib: str) -> ET.Element:
    n = ET.SubElement(parent, tag, attrib)
    if text is not None: n.text = str(text)
    return n

def _kv(parent: ET.Element, *pairs: tuple[str, Any]) -> None:
    for tag, val in pairs: _el(parent, tag, val)

def _add_clipitem(trk: ET.Element, c: dict[str, Any], cid: str, fps: int, w: int, h: int, fids: dict[str, str], *, audio: bool, has_aud: bool) -> None:
    ci = _el(trk, "clipitem", id=cid)
    _kv(ci, ("name", c["name"]), ("enabled", "TRUE"), ("duration", c["file_frames"]))
    _kv(_el(ci, "rate"), ("timebase", fps), ("ntsc", "FALSE"))
    _kv(ci, ("start", c["start_frame"]), ("end", c["end_frame"]), ("in", c["in_frame"]), ("out", c["out_frame"]))
    key = os.path.normpath(os.path.expanduser(c["path"]))
    if key in fids: _el(ci, "file", id=fids[key])
    else:
        fids[key] = fid = f"file-{len(fids) + 1}"; fe = _el(ci, "file", id=fid)
        _kv(fe, ("name", c["name"]), ("pathurl", _path_to_fcp7_url(c["path"])))
        _kv(_el(fe, "rate"), ("timebase", fps), ("ntsc", "FALSE")); _el(fe, "duration", c["file_frames"])
        media = _el(fe, "media")
        if not audio:
            sc = _el(_el(media, "video"), "samplecharacteristics"); _kv(_el(sc, "rate"), ("timebase", fps), ("ntsc", "FALSE")); _kv(sc, ("width", w), ("height", h))
        if has_aud:
            au = _el(media, "audio"); _kv(_el(au, "samplecharacteristics"), ("depth", 16), ("samplerate", 48000)); _el(au, "channelcount", 2)
    if audio:
        _kv(_el(ci, "sourcetrack"), ("mediatype", "audio"), ("trackindex", 1))
        ef = _el(_el(ci, "filter"), "effect")
        _kv(ef, ("name", "Basic Levels"), ("effectid", "audiolevels"), ("effectcategory", "audiolevels"), ("effecttype", "audiolevels"), ("mediatype", "audio"))
        _kv(_el(ef, "parameter"), ("name", "Level"), ("parameterid", "level"), ("valuemin", "0"), ("valuemax", "3.98109"), ("value", f"{_db_to_linear(c['volume_db']):.6f}"))
        _el(_el(ci, "comments"), "mastercomment1", f"gain_db={c['volume_db']:.2f};track={c['track']}")

def _build_fcp7_xml(seq_name: str, fps: int, w: int, h: int, tr: dict[str, Any]) -> str:
    root = ET.Element("xmeml", version="4"); seq = _el(root, "sequence", id="sequence-1")
    _kv(seq, ("name", seq_name), ("duration", tr["total_frames"])); _kv(_el(seq, "rate"), ("timebase", fps), ("ntsc", "FALSE"))
    tc = _el(seq, "timecode"); _kv(_el(tc, "rate"), ("timebase", fps), ("ntsc", "FALSE")); _kv(tc, ("string", "00:00:00:00"), ("frame", 0), ("displayformat", "NDF"))
    media = _el(seq, "media"); vid = _el(media, "video")
    vsc = _el(_el(vid, "format"), "samplecharacteristics"); _kv(_el(vsc, "rate"), ("timebase", fps), ("ntsc", "FALSE"))
    _kv(vsc, ("width", w), ("height", h), ("anamorphic", "FALSE"), ("pixelaspectratio", "square"), ("fielddominance", "none"), ("colordepth", 24))
    fids, cnum = {}, 0
    for tname, clips in (("V1_Base", tr["v1"]), ("V2_Subject_Alpha", tr["v2"]), ("V3_Overlays", tr["v3"])):
        trk = _el(vid, "track", id=tname, name=tname)
        for c in clips: cnum += 1; _add_clipitem(trk, c, f"clipitem-{cnum}", fps, w, h, fids, audio=False, has_aud=(tname == "V1_Base"))
        _kv(trk, ("enabled", "TRUE"), ("locked", "FALSE"))
    for tname, titles in tr["title_lanes"]:
        trk = _el(vid, "track", id=tname, name=tname)
        for idx, t in enumerate(titles):
            dur = max(1, t["end_frame"] - t["start_frame"]); gi = _el(trk, "generatoritem", id=f"title-{t['id']}-{idx + 1}")
            _kv(gi, ("name", t["name"]), ("enabled", "TRUE" if t["enabled"] else "FALSE"), ("duration", dur))
            _kv(_el(gi, "rate"), ("timebase", fps), ("ntsc", "FALSE")); _kv(gi, ("start", t["start_frame"]), ("end", t["end_frame"]), ("in", 0), ("out", dur))
            ef = _el(gi, "effect"); _kv(ef, ("name", "Text"), ("effectid", "Text"), ("effectcategory", "Text"), ("effecttype", "generator"), ("mediatype", "video"))
            for pid, pname, pval in (("str", "Text", t["text"]), ("fontname", "Font", t["font"]), ("fontsize", "Size", t["font_size"]), ("rtl", "RTL", "TRUE" if t["rtl"] else "FALSE")):
                _kv(_el(ef, "parameter"), ("name", pname), ("parameterid", pid), ("value", pval))
            r, g, b, a = _hex_to_rgba(t["color"])
            cp = _el(ef, "parameter"); _kv(cp, ("name", "Font Color"), ("parameterid", "fontcolor")); _kv(_el(cp, "value"), ("alpha", a), ("red", r), ("green", g), ("blue", b))
            op = _el(ef, "parameter"); _kv(op, ("name", "Origin"), ("parameterid", "origin")); _kv(_el(op, "value"), ("horiz", round((t["x"] - 50.0) / 100.0, 4)), ("vert", round((t["y"] - 50.0) / 100.0, 4)))
        _kv(trk, ("enabled", "TRUE"), ("locked", "FALSE"))
    aud = _el(media, "audio"); _el(aud, "numOutputChannels", 2); _kv(_el(_el(aud, "format"), "samplecharacteristics"), ("depth", 16), ("samplerate", 48000))
    for tname, clips in [("A1_Dialogue_VO", tr["a1"]), ("A2_Music_Bed", tr["a2"])] + list(tr["sfx_lanes"]):
        trk = _el(aud, "track", id=tname, name=tname)
        for c in clips: cnum += 1; _add_clipitem(trk, c, f"clipitem-{cnum}", fps, w, h, fids, audio=True, has_aud=True)
        _kv(trk, ("enabled", "TRUE"), ("locked", "FALSE"))
    for t in tr["arabic_titles"]:
        _kv(_el(seq, "marker"), ("name", t["text"][:80] or t["name"]), ("comment", f"RTL={t['rtl']} | font={t['font']} {t['font_size']}px | color={t['color']} | pos=({t['x']},{t['y']}) | ease={t['ae_easing_preset']}"), ("in", t["start_frame"]), ("out", t["end_frame"]))
    ET.indent(root, space="  ")
    full_xml = f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n{ET.tostring(root, encoding="unicode")}\n'
    ET.fromstring(full_xml)
    return full_xml

def _build_extendscript(seq_name: str, xml_path: Path, stems_dir: Path, tr: dict[str, Any], fps: int) -> str:
    bin_name = f"Sadeq Studio — {seq_name}"
    paths = [str(xml_path)] + ([str(f) for f in sorted(stems_dir.iterdir()) if f.is_file() and not f.name.startswith(".")] if stems_dir.is_dir() else [])
    markers = ([{"name": t["text"][:64] or t["name"], "comment": f"[AR RTL] {t['font']} {t['font_size']}px {t['color']} ({t['ae_easing_preset']})", "start": round(t["start_frame"] / fps, 4), "end": round(t["end_frame"] / fps, 4), "color": 7} for t in tr["arabic_titles"]]
               + [{"name": f"SFX: {s['name']}", "comment": f"[{s['track']}] {s['volume_db']} dB ({s['preset']})", "start": round(s["start_frame"] / fps, 4), "end": round(s["end_frame"] / fps, 4), "color": 0} for s in tr["sfx_items"]])
    return (
        "// Sadeq Studio — Adobe Premiere Pro Auto-Import Bridge (ExtendScript ES3)\n"
        f"(function () {{\n  if (typeof app === \"undefined\" || !app.project) {{ alert(\"Open Adobe Premiere Pro with an active project first.\"); return; }}\n"
        f"  var binName = {json.dumps(bin_name, ensure_ascii=False)}, seqName = {json.dumps(seq_name, ensure_ascii=False)};\n"
        f"  var importPaths = {json.dumps(paths, ensure_ascii=False)}, markerList = {json.dumps(markers, ensure_ascii=False)};\n"
        "  var root = app.project.rootItem, targetBin = null;\n"
        "  for (var i = 0; i < root.children.numItems; i++) { if (root.children[i].type === ProjectItemType.BIN && root.children[i].name === binName) { targetBin = root.children[i]; break; } }\n"
        "  if (!targetBin) { targetBin = root.createBin(binName); }\n"
        "  app.project.importFiles(importPaths, true, targetBin, false);\n"
        "  var seq = null;\n"
        "  for (var s = 0; s < app.project.sequences.numSequences; s++) { if (app.project.sequences[s].name === seqName) { seq = app.project.sequences[s]; break; } }\n"
        "  if (!seq) { seq = app.project.activeSequence; }\n"
        "  if (seq && seq.markers) { for (var m = 0; m < markerList.length; m++) { var it = markerList[m], mk = seq.markers.createMarker(it.start); mk.name = it.name; mk.comments = it.comment; mk.end = it.end; if (typeof mk.setColorByIndex === \"function\") { mk.setColorByIndex(it.color); } } }\n"
        "  alert(\"Sadeq Studio imported: \" + binName + \" (\" + markerList.length + \" markers)\");\n})();\n"
    )


def export_premiere_bundle(data_dir: Path | str, pid: str, wid: str | None = None,
                           *, render_prores_alpha: bool = False, extra_stems: dict | None = None) -> dict[str, Any]:
    """Export an open-track Premiere Pro bundle strictly inside `<data_dir>/<pid>/exports/<version>-premiere/`."""
    data_root, extra = Path(data_dir).expanduser().resolve(), dict(extra_stems or {})
    project, work, resolved_wid, pdir = _load_project_work(data_root, pid, wid)
    fps, w, h, ratio, version, seq_name, bundle_dir = _resolve_meta(project, work, resolved_wid, extra, pdir)
    bundle_dir.mkdir(parents=True, exist_ok=True); stems_dir = bundle_dir / "stems"
    tr = _collect_tracks(project, work, pdir, data_root, stems_dir, fps, render_prores_alpha, extra)
    xml_path, jsx_path, manifest_path = bundle_dir / "sequence.xml", bundle_dir / "import_to_premiere.jsx", bundle_dir / "sadeq_flow_manifest.json"
    _atomic_write(xml_path, _build_fcp7_xml(seq_name, fps, w, h, tr))
    _atomic_write(jsx_path, _build_extendscript(seq_name, xml_path, stems_dir, tr, fps))
    tracks_summary = {"V1_Base": {"kind": "video", "clips": len(tr["v1"])}, "V2_Subject_Alpha": {"kind": "video", "clips": len(tr["v2"])},
                      "V3_Overlays": {"kind": "video", "clips": len(tr["v3"])}, **{tn: {"kind": "video", "clips": len(ts)} for tn, ts in tr["title_lanes"]},
                      "A1_Dialogue_VO": {"kind": "audio", "clips": len(tr["a1"])}, "A2_Music_Bed": {"kind": "audio", "clips": len(tr["a2"])},
                      **{tn: {"kind": "audio", "clips": len(cs)} for tn, cs in tr["sfx_lanes"]}}
    clips_count = sum(len(tr[k]) for k in ("v1", "v2", "v3", "a1", "a2", "sfx_items"))
    manifest = {
        "schema": "sadeq.premiere.bridge.v1", "plugin": "sadeq-premiere-director", "plugin_name_ar": "صادق فلو",
        "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "project_id": pid, "project_name": project.get("name"), "work_id": resolved_wid, "version": version,
        "sequence": {"name": seq_name, "width": w, "height": h, "fps": fps, "timebase": fps, "ntsc": False, "duration_frames": tr["total_frames"], "duration_sec": round(tr["total_frames"] / fps, 4), "ratio": ratio},
        "deliverables": {"bundle_dir": str(bundle_dir), "sequence_xml": str(xml_path), "import_jsx": str(jsx_path), "manifest_json": str(manifest_path), "stems_dir": str(stems_dir)},
        "stems": {"base_video": [{"id": c["id"], "name": c["name"], "path": c["path"], "track": "V1_Base"} for c in tr["v1"]], "cutout_alpha": tr["cutout_info"],
                  "overlays": [{"id": c["id"], "name": c["name"], "path": c["path"], "track": "V3_Overlays"} for c in tr["v3"]],
                  "dialogue_vo": tr["dialogue_stem"], "music_bed": tr["music_stem"], "sfx_foley": tr["sfx_items"]},
        "tracks": tracks_summary, "arabic_titles": tr["arabic_titles"],
        "motion_presets": {"aeSnappy": {"bezier": AE_CURVES["aeSnappy"], "use_ar": "دخول وخروج سريع وحاد للعناوين والبطاقات"},
                           "aeSilk": {"bezier": AE_CURVES["aeSilk"], "use_ar": "حركة ناعمة وانسيابية للكاميرا والانتقالات"}},
        "source_media_read_only": True,
        "import_instructions_ar": [
            "١. افتح Adobe Premiere Pro واختار File -> Import ثم حدّد sequence.xml حتى ينفتح التايملاين بكل مساراته (V1..V4 و A1..A4).",
            "٢. أو شغّل import_to_premiere.jsx من Premiere أو عبر إضافة «صادق فلو» لإنشاء فولدر المشروع واستيراد الستيمات مع الماركرات الملوّنة للعناوين العربية ونقاط الـ SFX.",
            "٣. طبقة العزل بشفافية ProRes 4444 Alpha موجودة على V2_Subject_Alpha، وكل ضربة فولي على A3/A4 مستقلة وتقدر تحرّكها أو تعدّل صوتها بسهولة.",
            "٤. الملفات الأصلية بقت للقراءة فقط وما انلمست — كل مخرجات الحزمة محفوظة داخل مجلد exports الخاص بالمشروع.",
        ],
    }
    _atomic_write(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return {"ok": True, "bundle_dir": str(bundle_dir), "xml_path": str(xml_path), "jsx_path": str(jsx_path),
            "manifest_path": str(manifest_path), "tracks_summary": tracks_summary, "clips_count": clips_count,
            "sfx_count": len(tr["sfx_items"]), "layers_count": len(tr["arabic_titles"]), "fps": fps, "width": w, "height": h}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Export a Sadeq Studio work to an open-track Adobe Premiere Pro bundle.")
    ap.add_argument("--project", required=True); ap.add_argument("--work", default=None)
    ap.add_argument("--data-dir", default=os.environ.get("SADEQ_DATA_DIR", str(Path(__file__).resolve().parent / "data")))
    ap.add_argument("--prores-alpha", action="store_true")
    args = ap.parse_args(argv)
    print(json.dumps(export_premiere_bundle(args.data_dir, args.project, args.work, render_prores_alpha=args.prores_alpha), ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
