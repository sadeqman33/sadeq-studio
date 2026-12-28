"""Automated Final Export QA Gate & Whisper Hallucination Auditor for Sadeq Studio.

Provides read-only, deterministic local quality inspection for exported MP4 files
using local FFmpeg / ffprobe + Python stdlib (with optional NumPy acceleration
and a pure-stdlib fallback), plus a Whisper transcript hallucination & timestamp
sanity auditor that never fabricates replacement speech.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from operator import sub
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
import unicodedata

try:
    import numpy as _np  # type: ignore
except ImportError:  # pragma: no cover - optional acceleration
    _np = None


# ---------------------------------------------------------------------------
# Constants & Thresholds
# ---------------------------------------------------------------------------

SUPPORTED_VIDEO_CODECS = frozenset({"h264", "hevc"})
SUPPORTED_AUDIO_CODECS = frozenset({"aac"})
EXPECTED_PIX_FMT = "yuv420p"
EXPECTED_COLOR_TAG = "bt709"

# Black-frame rules
BLACK_DETECT_MIN_DUR = 0.35
BLACK_DETECT_PIX_TH = 0.08
BLACK_FAIL_ANYWHERE_SEC = 2.0
BLACK_FAIL_START_SEC = 0.6
BLACK_START_WINDOW_SEC = 0.15

# Frozen-frame rules
FREEZE_DETECT_NOISE = 0.002
FREEZE_DETECT_MIN_DUR = 1.5
FREEZE_FLAG_MIN_SEC = 1.8
FREEZE_FAIL_MIN_SEC = 3.0

# Post-render motion-craft gates (v0.25.0)
MOTION_CRAFT_SAMPLE_W = 96
MOTION_CRAFT_SAMPLE_H = 54
MOTION_FRAME_DIFF_EPS = 0.35      # mean |luma diff| (0..255) for trailing static end-card hold
MOTION_DEAD_DIFF_EPS = 0.03       # mean |luma diff| (0..255) for mid-video truly frozen frames (avoids false positives on subtle 60fps dark UI drift)
MOTION_FLAT_STD_EPS = 1.5         # spatial luma std below which a frame is flat/blank
MOTION_FLAT_RANGE_EPS = 8         # spatial luma (max - min) below which a frame is flat/blank
DEAD_FRAME_MAX_RUN = 3            # flag mid-video flat/frozen runs strictly > 3 consecutive frames
END_HOLD_MAX_SEC = 1.4            # warning gate: trailing static end-card hold <= 1.4s
END_HOLD_MAX_RATIO = 0.25         # warning gate: trailing static end-card hold <= 25% of duration

# Audio loudness / peak / silence rules
LOUDNESS_MIN_LUFS = -24.0
LOUDNESS_MAX_LUFS = -9.0
LOUDNESS_IDEAL_MIN_LUFS = -16.0
LOUDNESS_IDEAL_MAX_LUFS = -12.0
LOUDNESS_SILENT_FAIL_LUFS = -60.0
TRUE_PEAK_WARN_DBTP = -0.3
TRUE_PEAK_FAIL_DBTP = 0.0
SILENCE_DETECT_NOISE_DB = -45.0
SILENCE_DETECT_MIN_DUR = 1.2
SILENCE_MID_WARN_SEC = 2.0
SILENCE_TAIL_WARN_SEC = 1.8
AUDIO_TRUNCATION_WARN_SEC = 0.5

# Color fidelity rules (0..255 RGB channel delta)
COLOR_WARN_DELTA = 6.0
COLOR_FAIL_DELTA = 15.0
COLOR_DEFAULT_CROP_MARGIN = 0.25

# Transcript audit rules
MAX_SPEECH_WORDS_PER_SEC = 9.0
FAIL_SPEECH_WORDS_PER_SEC = 12.0
SPEECH_BURST_MIN_DUR_SEC = 1.0
COLLAPSED_WORD_MAX_DUR_SEC = 0.01
NEEDS_REVIEW_WARN_RATIO = 0.35
NEEDS_REVIEW_FAIL_RATIO = 0.70

IMAGE_EXTENSIONS = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".heic", ".heif", ".bmp", ".tif", ".tiff"}
)
STATIC_CLIP_KINDS = frozenset(
    {
        "still",
        "photo",
        "image",
        "static",
        "static_card",
        "static-card",
        "title_card",
        "title-card",
        "card",
        "end_card",
        "end-card",
        "slate",
        "graphic",
    }
)

# Normalized Whisper Arabic & English hallucination boilerplate phrases.
# Phrases are stored in normalized form (lowercase, no tashkeel/tatweel, unified alef/yaa/haa).
HARD_CREDIT_BOILERPLATE = (
    "ترجمه نانسي",
    "ترجمه وتدقيق",
    "ترجمه و تدقيق",
    "ترجمه قناه",
    "الترجمه بواسطه",
    "الترجمه الي العربيه",
    "subtitles by",
    "captioned by",
    "translated by",
    "amara org",
)

COMMON_BOILERPLATE_PHRASES = (
    "اشتركوا في القناه",
    "اشترك في القناه",
    "اشترك بالقناه",
    "لا تنسوا الاشتراك",
    "لا تنسي الاشتراك",
    "شكرا للمشاهده",
    "شكرا علي المشاهده",
    "شكرا لمشاهدتكم",
    "اشكركم علي المشاهده",
    "لا تنسوا الاعجاب",
    "لا تنسي الاعجاب",
    "اضغط علي زر الاشتراك",
    "فعلوا جرس التنبيهات",
    "تفعيل الجرس",
    "نراكم في الفيديو القادم",
    "الي اللقاء في الفيديو القادم",
    "thank you for watching",
    "thank you so much for watching",
    "thanks for watching",
    "subscribe to my channel",
    "subscribe to the channel",
    "subscribe to our channel",
    "please subscribe",
    "subscribe now",
    "like and subscribe",
    "dont forget to subscribe",
    "don t forget to subscribe",
    "hit the subscribe button",
)

# Standalone short-segment hallucination words (avoid false positives mid-sentence)
STANDALONE_BOILERPLATE_WORDS = frozenset({"subscribe", "اشترك", "اشتركوا"})


# ---------------------------------------------------------------------------
# Tool / Process Helpers (Read-Only)
# ---------------------------------------------------------------------------

def _resolve_binary(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for prefix in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        candidate = os.path.join(prefix, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return name


def _run_subprocess(
    cmd: Sequence[str],
    timeout: float = 180.0,
    text: bool = True,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(cmd),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=text,
        timeout=timeout,
    )


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        x = float(val)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _parse_fraction(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val) if math.isfinite(float(val)) and float(val) > 0 else None
    text = str(val).strip()
    if not text:
        return None
    if "/" in text:
        parts = text.split("/", 1)
        num = _safe_float(parts[0])
        den = _safe_float(parts[1])
        if num is None or den is None or den == 0.0:
            return None
        out = num / den
        return out if math.isfinite(out) and out > 0.0 else None
    out = _safe_float(text)
    return out if out is not None and out > 0.0 else None


def _stream_rotation(stream: Dict[str, Any]) -> int:
    for item in stream.get("side_data_list") or []:
        if isinstance(item, dict) and item.get("rotation") is not None:
            rot = _safe_float(item.get("rotation"))
            if rot is not None:
                return int(round(rot))
    tags = stream.get("tags") or {}
    if isinstance(tags, dict) and tags.get("rotate") is not None:
        rot = _safe_float(tags.get("rotate"))
        if rot is not None:
            return int(round(rot))
    return 0


def _display_dimensions(stream: Dict[str, Any]) -> Tuple[int, int]:
    w = int(stream.get("width") or 0)
    h = int(stream.get("height") or 0)
    rot = _stream_rotation(stream)
    if abs(rot) % 180 == 90:
        return h, w
    return w, h


def _worst_status(statuses: Iterable[str]) -> str:
    rank = {"skipped": 0, "pass": 1, "warn": 2, "fail": 3}
    best = "pass"
    best_rank = 1
    saw_active = False
    for st in statuses:
        if st == "skipped":
            continue
        saw_active = True
        r = rank.get(st, 1)
        if r > best_rank:
            best = st
            best_rank = r
    return best if saw_active else "pass"


# ---------------------------------------------------------------------------
# Pure-Stdlib ISO BMFF (MP4) Faststart Atom Inspector (Read-Only)
# ---------------------------------------------------------------------------

def inspect_mp4_faststart(mp4_path: str | Path) -> Dict[str, Any]:
    """Read top-level MP4 boxes without loading media payload to verify moov before mdat."""
    path = Path(mp4_path)
    result: Dict[str, Any] = {
        "faststart": False,
        "moov_offset": None,
        "mdat_offset": None,
        "atoms": [],
        "error": None,
    }
    try:
        file_size = path.stat().st_size
        if file_size < 8:
            result["error"] = "File too small to be a valid MP4 container"
            return result
        offset = 0
        box_count = 0
        with path.open("rb") as fh:
            while offset + 8 <= file_size and box_count < 1024:
                fh.seek(offset)
                header = fh.read(8)
                if len(header) < 8:
                    break
                size32, raw_type = struct.unpack(">I4s", header)
                atom_type = raw_type.decode("latin1", errors="replace")
                if size32 == 1:
                    ext = fh.read(8)
                    if len(ext) < 8:
                        result["error"] = f"Truncated 64-bit box header at offset {offset}"
                        break
                    box_size = struct.unpack(">Q", ext)[0]
                    if box_size < 16:
                        result["error"] = f"Invalid 64-bit box size {box_size} at offset {offset}"
                        break
                elif size32 == 0:
                    box_size = file_size - offset
                else:
                    if size32 < 8:
                        result["error"] = f"Invalid box size {size32} at offset {offset}"
                        break
                    box_size = size32

                result["atoms"].append({"type": atom_type, "offset": offset, "size": box_size})
                if atom_type == "moov" and result["moov_offset"] is None:
                    result["moov_offset"] = offset
                elif atom_type == "mdat" and result["mdat_offset"] is None:
                    result["mdat_offset"] = offset

                next_offset = offset + box_size
                if next_offset <= offset:
                    break
                offset = next_offset
                box_count += 1
    except OSError as exc:
        result["error"] = str(exc)
        return result

    moov = result["moov_offset"]
    mdat = result["mdat_offset"]
    result["faststart"] = moov is not None and (mdat is None or moov < mdat)
    return result


# ---------------------------------------------------------------------------
# Check 1: Stream, Container & BT.709 Color Metadata
# ---------------------------------------------------------------------------

def _probe_media(mp4_path: Path, ffprobe_bin: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(mp4_path),
    ]
    try:
        proc = _run_subprocess(cmd, timeout=30.0, text=True)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"تعذّر تشغيل ffprobe: {exc}"
    if proc.returncode != 0:
        err = (proc.stderr or "").strip() or f"ffprobe exited with {proc.returncode}"
        return None, err
    try:
        data = json.loads(proc.stdout or "{}")
    except ValueError as exc:
        return None, f"مخرجات ffprobe غير صالحة: {exc}"
    if not isinstance(data, dict):
        return None, "مخرجات ffprobe غير متوقعة"
    return data, None


def _check_stream_metadata(
    mp4_path: Path,
    ffprobe_bin: str,
    expected_width: Optional[int] = None,
    expected_height: Optional[int] = None,
    expected_fps: Optional[float] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Run Check 1 and return (check_dict, extracted_probe_summary)."""
    warnings: List[str] = []
    failures: List[str] = []
    probe_summary: Dict[str, Any] = {
        "exists": False,
        "file_size_bytes": 0,
        "duration": 0.0,
        "video_duration": 0.0,
        "audio_duration": 0.0,
        "has_video": False,
        "has_audio": False,
        "width": 0,
        "height": 0,
        "fps": None,
    }

    if not mp4_path.is_file():
        failures.append(f"ملف التصدير غير موجود: {mp4_path}")
        return (
            {
                "name": "stream_metadata",
                "status": "fail",
                "details": {**probe_summary, "error": "file_not_found"},
                "warnings": warnings,
                "failures": failures,
                "message_ar": "ملف الفيديو المصدّر غير موجود.",
            },
            probe_summary,
        )

    file_size = mp4_path.stat().st_size
    probe_summary["exists"] = True
    probe_summary["file_size_bytes"] = file_size
    if file_size <= 0:
        failures.append("حجم ملف التصدير صفر بايت (ملف فارغ).")
        return (
            {
                "name": "stream_metadata",
                "status": "fail",
                "details": {**probe_summary, "error": "empty_file"},
                "warnings": warnings,
                "failures": failures,
                "message_ar": "ملف الفيديو فارغ (0 بايت).",
            },
            probe_summary,
        )

    probe_data, probe_err = _probe_media(mp4_path, ffprobe_bin)
    if probe_err or not probe_data:
        failures.append(f"فشل فحص الملف عبر ffprobe: {probe_err}")
        return (
            {
                "name": "stream_metadata",
                "status": "fail",
                "details": {**probe_summary, "error": probe_err},
                "warnings": warnings,
                "failures": failures,
                "message_ar": "ملف الفيديو تالف أو غير قابل للقراءة.",
            },
            probe_summary,
        )

    fmt = probe_data.get("format") or {}
    streams = probe_data.get("streams") or []

    video_stream = None
    audio_stream = None
    for s in streams:
        if not isinstance(s, dict):
            continue
        ctype = s.get("codec_type")
        if ctype == "video" and video_stream is None:
            disp = s.get("disposition") or {}
            if not disp.get("attached_pic"):
                video_stream = s
        elif ctype == "audio" and audio_stream is None:
            audio_stream = s

    fmt_dur = _safe_float(fmt.get("duration")) or 0.0
    vid_dur = _safe_float(video_stream.get("duration")) if video_stream else None
    aud_dur = _safe_float(audio_stream.get("duration")) if audio_stream else None
    duration = fmt_dur or vid_dur or 0.0
    video_duration = vid_dur if (vid_dur is not None and vid_dur > 0.0) else duration
    audio_duration = aud_dur if (aud_dur is not None and aud_dur > 0.0) else (duration if audio_stream else 0.0)

    probe_summary.update(
        {
            "duration": round(duration, 4),
            "video_duration": round(video_duration, 4),
            "audio_duration": round(audio_duration, 4),
            "has_video": video_stream is not None,
            "has_audio": audio_stream is not None,
        }
    )

    if duration <= 0.0:
        failures.append("مدة الفيديو صفر أو غير صالحة.")

    details: Dict[str, Any] = {
        "file_size_bytes": file_size,
        "format_name": fmt.get("format_name"),
        "duration": round(duration, 4),
        "video": None,
        "audio": None,
        "faststart": None,
    }

    # --- Video stream checks ---
    if video_stream is None:
        failures.append("لا يوجد مسار فيديو (video stream) داخل الملف.")
    else:
        vcodec = str(video_stream.get("codec_name") or "").lower()
        pix_fmt = str(video_stream.get("pix_fmt") or "").lower()
        w, h = _display_dimensions(video_stream)
        avg_fps = _parse_fraction(video_stream.get("avg_frame_rate"))
        r_fps = _parse_fraction(video_stream.get("r_frame_rate"))
        fps = avg_fps if avg_fps is not None else r_fps
        color_space = video_stream.get("color_space")
        color_primaries = video_stream.get("color_primaries")
        color_transfer = video_stream.get("color_transfer")
        color_range = video_stream.get("color_range")

        probe_summary["width"] = w
        probe_summary["height"] = h
        probe_summary["fps"] = round(fps, 4) if fps is not None else None

        details["video"] = {
            "codec_name": vcodec,
            "width": w,
            "height": h,
            "coded_width": int(video_stream.get("width") or 0),
            "coded_height": int(video_stream.get("height") or 0),
            "rotation": _stream_rotation(video_stream),
            "fps": round(fps, 4) if fps is not None else None,
            "avg_frame_rate": video_stream.get("avg_frame_rate"),
            "r_frame_rate": video_stream.get("r_frame_rate"),
            "pix_fmt": pix_fmt,
            "color_space": color_space,
            "color_primaries": color_primaries,
            "color_transfer": color_transfer,
            "color_range": color_range,
            "duration": round(video_duration, 4),
        }

        if vcodec not in SUPPORTED_VIDEO_CODECS:
            failures.append(
                f"ترميز الفيديو '{vcodec or 'unknown'}' غير مدعوم للتسليم (المطلوب H.264 أو HEVC)."
            )
        if w <= 0 or h <= 0:
            failures.append(f"أبعاد الفيديو غير صالحة ({w}x{h}).")
        if expected_width is not None and w != int(expected_width):
            failures.append(f"العرض لا يطابق المطلوب: الفعلي {w}px مقابل المتوقع {int(expected_width)}px.")
        if expected_height is not None and h != int(expected_height):
            failures.append(f"الارتفاع لا يطابق المطلوب: الفعلي {h}px مقابل المتوقع {int(expected_height)}px.")
        if expected_fps is not None:
            exp_f = float(expected_fps)
            if fps is None:
                failures.append(f"تعذّر تحديد معدل الفريمات (المتوقع {exp_f:g} fps).")
            else:
                fps_ok = abs(fps - exp_f) <= 0.15
                if not fps_ok and r_fps is not None and abs(r_fps - exp_f) <= 0.05 and abs(fps - exp_f) <= 0.3:
                    fps_ok = True
                if not fps_ok:
                    failures.append(
                        f"معدل الفريمات لا يطابق المطلوب: الفعلي {fps:.3f} fps مقابل المتوقع {exp_f:g} fps."
                    )

        if pix_fmt != EXPECTED_PIX_FMT:
            failures.append(
                f"تنسيق البكسل '{pix_fmt or 'unknown'}' ليس {EXPECTED_PIX_FMT} (ممكن يسبب مشاكل تشغيل أو تغيّر ألوان على الموبايل)."
            )

        color_tags = {
            "color_space": color_space,
            "color_primaries": color_primaries,
            "color_transfer": color_transfer,
        }
        bad_color_tags = {
            k: v for k, v in color_tags.items() if str(v or "").lower() != EXPECTED_COLOR_TAG
        }
        details["video"]["bt709_ok"] = len(bad_color_tags) == 0
        if bad_color_tags:
            tag_desc = ", ".join(f"{k}={v!r}" for k, v in bad_color_tags.items())
            failures.append(
                f"وسوم ألوان BT.709 ناقصة أو غير مطابقة ({tag_desc})؛ هذا يسبب انحراف ألوان في QuickTime والآيفون."
            )

    # --- Audio stream checks ---
    if audio_stream is None:
        failures.append("لا يوجد مسار صوتي (AAC audio stream) داخل ملف التصدير.")
    else:
        acodec = str(audio_stream.get("codec_name") or "").lower()
        sample_rate = int(_safe_float(audio_stream.get("sample_rate")) or 0)
        channels = int(_safe_float(audio_stream.get("channels")) or 0)
        details["audio"] = {
            "codec_name": acodec,
            "sample_rate": sample_rate,
            "channels": channels,
            "duration": round(audio_duration, 4),
        }
        if acodec not in SUPPORTED_AUDIO_CODECS:
            failures.append(
                f"ترميز الصوت '{acodec or 'unknown'}' ليس AAC (المطلوب AAC لضمان التوافق على كل الأجهزة)."
            )

    # --- Faststart (moov before mdat) check ---
    fs_info = inspect_mp4_faststart(mp4_path)
    details["faststart"] = {
        "ok": fs_info["faststart"],
        "moov_offset": fs_info["moov_offset"],
        "mdat_offset": fs_info["mdat_offset"],
        "atom_order": [a["type"] for a in fs_info["atoms"][:12]],
        "error": fs_info["error"],
    }
    if fs_info["moov_offset"] is None:
        failures.append("ذرّة moov غير موجودة في حاوية MP4 (ملف غير مكتمل أو ليس MP4 قياسي).")
    elif not fs_info["faststart"]:
        warnings.append(
            "ذرّة moov جاية بعد mdat (بدون +faststart)؛ التشغيل المباشر على الويب والمنصات يكون أبطأ."
        )

    status = "fail" if failures else ("warn" if warnings else "pass")
    if status == "pass":
        msg_ar = (
            f"فحص الحاوية وبيانات BT.709 سليم ({probe_summary['width']}×{probe_summary['height']}@"
            f"{probe_summary['fps'] or 0:g}fps، {EXPECTED_PIX_FMT}، AAC، faststart)."
        )
    elif status == "warn":
        msg_ar = "فحص المسارات سليم مع ملاحظة على الحاوية: " + " ".join(warnings)
    else:
        msg_ar = "فشل فحص المسارات أو بيانات BT.709: " + " ".join(failures)

    return (
        {
            "name": "stream_metadata",
            "status": status,
            "details": details,
            "warnings": warnings,
            "failures": failures,
            "message_ar": msg_ar,
        },
        probe_summary,
    )


# ---------------------------------------------------------------------------
# Checks 2 & 3: Black-Frame & Frozen-Frame Detectors (Single Read-Only Pass)
# ---------------------------------------------------------------------------

_BLACK_RE = re.compile(
    r"black_start:(?P<start>[0-9.eE+-]+)\s+black_end:(?P<end>[0-9.eE+-]+)\s+black_duration:(?P<dur>[0-9.eE+-]+)"
)
_FREEZE_START_RE = re.compile(r"lavfi\.freezedetect\.freeze_start:\s*(?P<val>[0-9.eE+-]+)")
_FREEZE_DUR_RE = re.compile(r"lavfi\.freezedetect\.freeze_duration:\s*(?P<val>[0-9.eE+-]+)")
_FREEZE_END_RE = re.compile(r"lavfi\.freezedetect\.freeze_end:\s*(?P<val>[0-9.eE+-]+)")


def _parse_blackdetect(stderr: str) -> List[Dict[str, float]]:
    segments: List[Dict[str, float]] = []
    for match in _BLACK_RE.finditer(stderr):
        st = _safe_float(match.group("start"))
        en = _safe_float(match.group("end"))
        dur = _safe_float(match.group("dur"))
        if st is None or en is None:
            continue
        if dur is None:
            dur = max(0.0, en - st)
        segments.append({"start": round(st, 3), "end": round(en, 3), "duration": round(dur, 3)})
    return segments


def _parse_freezedetect(stderr: str, video_duration: float) -> List[Dict[str, float]]:
    segments: List[Dict[str, float]] = []
    cur_start: Optional[float] = None
    cur_dur: Optional[float] = None
    for line in stderr.splitlines():
        m_start = _FREEZE_START_RE.search(line)
        if m_start:
            if cur_start is not None:
                # Close an earlier unclosed freeze if FFmpeg omitted freeze_end
                end_t = _safe_float(m_start.group("val")) or video_duration
                d = cur_dur if cur_dur is not None else max(0.0, end_t - cur_start)
                if d > 0.0:
                    segments.append(
                        {"start": round(cur_start, 3), "end": round(cur_start + d, 3), "duration": round(d, 3)}
                    )
            cur_start = _safe_float(m_start.group("val"))
            cur_dur = None
            continue
        m_dur = _FREEZE_DUR_RE.search(line)
        if m_dur:
            cur_dur = _safe_float(m_dur.group("val"))
            continue
        m_end = _FREEZE_END_RE.search(line)
        if m_end and cur_start is not None:
            en = _safe_float(m_end.group("val"))
            if en is not None:
                d = cur_dur if cur_dur is not None else max(0.0, en - cur_start)
                segments.append({"start": round(cur_start, 3), "end": round(en, 3), "duration": round(d, 3)})
            cur_start = None
            cur_dur = None

    # FFmpeg omits freeze_end/freeze_duration if a freeze continues all the way to EOF.
    if cur_start is not None and video_duration > cur_start:
        d = cur_dur if cur_dur is not None else max(0.0, video_duration - cur_start)
        if d >= FREEZE_DETECT_MIN_DUR - 0.05:
            segments.append(
                {
                    "start": round(cur_start, 3),
                    "end": round(min(video_duration, cur_start + d), 3),
                    "duration": round(d, 3),
                }
            )
    return segments


def _is_image_path(val: Any) -> bool:
    if not isinstance(val, (str, Path)):
        return False
    return Path(str(val)).suffix.lower() in IMAGE_EXTENSIONS


def _clip_is_static_still(clip: Dict[str, Any], asset_map: Dict[str, Dict[str, Any]]) -> bool:
    for key in ("kind", "type", "media_type", "mediaType", "clip_type", "clipType", "source_type"):
        v = clip.get(key)
        if isinstance(v, str) and v.strip().lower() in STATIC_CLIP_KINDS:
            return True
    for flag in ("is_still", "isStill", "static", "is_static", "allow_freeze", "allowFreeze"):
        if clip.get(flag) is True:
            return True
    for pkey in ("path", "src", "source", "srcPath", "file"):
        if _is_image_path(clip.get(pkey)):
            return True
    aid = clip.get("asset") or clip.get("asset_id") or clip.get("assetId")
    if aid and str(aid) in asset_map:
        asset = asset_map[str(aid)]
        for key in ("kind", "type", "media_type", "mediaType"):
            v = asset.get(key)
            if isinstance(v, str) and v.strip().lower() in STATIC_CLIP_KINDS:
                return True
        if asset.get("is_still") is True or asset.get("isStill") is True:
            return True
        if _is_image_path(asset.get("path")):
            return True
    return False


def _merge_intervals(intervals: Iterable[Tuple[float, float]]) -> List[Tuple[float, float]]:
    cleaned = sorted(
        (float(a), float(b))
        for a, b in intervals
        if math.isfinite(a) and math.isfinite(b) and b > a
    )
    if not cleaned:
        return []
    merged = [cleaned[0]]
    for a, b in cleaned[1:]:
        pa, pb = merged[-1]
        if a <= pb + 0.02:
            merged[-1] = (pa, max(pb, b))
        else:
            merged.append((a, b))
    return merged


def _interval_overlap(a: float, b: float, intervals: Sequence[Tuple[float, float]]) -> float:
    total = 0.0
    for lo, hi in intervals:
        ov = min(b, hi) - max(a, lo)
        if ov > 0.0:
            total += ov
    return total


def _extract_intentional_static_ranges(work: Optional[Dict[str, Any]]) -> List[Tuple[float, float]]:
    """Extract timeline intervals [start, end] where the work explicitly uses still photos / static cards."""
    if not isinstance(work, dict):
        return []

    asset_map: Dict[str, Dict[str, Any]] = {}
    for bucket in ("assets", "overlay_assets", "media"):
        items = work.get(bucket)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and item.get("id") is not None:
                    asset_map[str(item["id"])] = item

    ranges: List[Tuple[float, float]] = []

    # 1. Explicit still / static ranges if provided directly
    for key in ("still_ranges", "static_ranges", "allowed_freezes"):
        raw = work.get(key)
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                    a, b = _safe_float(entry[0]), _safe_float(entry[1])
                    if a is not None and b is not None and b > a:
                        ranges.append((a, b))
                elif isinstance(entry, dict):
                    a = _safe_float(entry.get("start"))
                    b = _safe_float(entry.get("end"))
                    if a is not None and b is not None and b > a:
                        ranges.append((a, b))

    # 2. Primary timeline clips (sequential unless explicit output timestamps are present)
    timeline = work.get("timeline")
    if not isinstance(timeline, list):
        timeline = work.get("clips") if isinstance(work.get("clips"), list) else []
    cursor = 0.0
    for clip in timeline:
        if not isinstance(clip, dict):
            continue
        out_start = _safe_float(clip.get("at"))
        if out_start is None:
            out_start = _safe_float(clip.get("out_start"))
        if out_start is None:
            out_start = _safe_float(clip.get("outStart"))

        out_end = _safe_float(clip.get("out_end"))
        if out_end is None:
            out_end = _safe_float(clip.get("outEnd"))

        dur = _safe_float(clip.get("duration"))
        if dur is None:
            s_in = _safe_float(clip.get("start"))
            s_out = _safe_float(clip.get("end"))
            speed = _safe_float(clip.get("speed")) or 1.0
            if speed <= 0.0:
                speed = 1.0
            if s_in is not None and s_out is not None and s_out > s_in:
                dur = (s_out - s_in) / speed

        if out_start is None:
            out_start = cursor
        if out_end is None:
            out_end = out_start + (dur or 0.0)
        if out_end > out_start:
            if _clip_is_static_still(clip, asset_map):
                ranges.append((out_start, out_end))
            cursor = max(cursor, out_end)

    # 3. V2 overlay / B-roll full-frame still clips
    v2_clips = work.get("v2_clips")
    if isinstance(v2_clips, list):
        for vc in v2_clips:
            if not isinstance(vc, dict):
                continue
            at = _safe_float(vc.get("at"))
            dur = _safe_float(vc.get("duration"))
            if dur is None:
                s_in = _safe_float(vc.get("start"))
                s_out = _safe_float(vc.get("end"))
                if s_in is not None and s_out is not None and s_out > s_in:
                    dur = s_out - s_in
            if at is not None and dur is not None and dur > 0.0:
                mode = str(vc.get("mode") or "full").lower()
                if mode == "full" and _clip_is_static_still(vc, asset_map):
                    ranges.append((at, at + dur))

    # 4. Full-screen static card layers
    layers = work.get("layers")
    if isinstance(layers, list):
        for layer in layers:
            if not isinstance(layer, dict):
                continue
            st = _safe_float(layer.get("start"))
            en = _safe_float(layer.get("end"))
            if st is None or en is None or en <= st:
                continue
            ltype = str(layer.get("type") or "").lower()
            w_pct = _safe_float(layer.get("width")) or 0.0
            h_pct = _safe_float(layer.get("height")) or 0.0
            is_full_static = (
                layer.get("allow_freeze") is True
                or layer.get("allowFreeze") is True
                or layer.get("is_static_card") is True
                or layer.get("fullscreen") is True
                or ltype in ("static_card", "static-card", "title_card", "title-card", "end_card", "end-card", "slate")
                or (ltype == "image" and w_pct >= 90.0 and h_pct >= 90.0)
            )
            if is_full_static:
                ranges.append((st, en))

    return _merge_intervals(ranges)


def _check_video_black_and_freeze(
    mp4_path: Path,
    ffmpeg_bin: str,
    video_duration: float,
    work: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Run Checks 2 (blackdetect) and 3 (freezedetect) in one read-only FFmpeg decode pass."""
    vf = (
        f"blackdetect=d={BLACK_DETECT_MIN_DUR}:pix_th={BLACK_DETECT_PIX_TH},"
        f"freezedetect=n={FREEZE_DETECT_NOISE}:d={FREEZE_DETECT_MIN_DUR}"
    )
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-nostats",
        "-i",
        str(mp4_path),
        "-an",
        "-sn",
        "-dn",
        "-vf",
        vf,
        "-f",
        "null",
        "-",
    ]
    try:
        proc = _run_subprocess(cmd, timeout=300.0, text=True)
    except (OSError, subprocess.TimeoutExpired) as exc:
        err_msg = f"تعذّر تشغيل فحص فريمات الفيديو عبر FFmpeg: {exc}"
        return (
            {
                "name": "black_frames",
                "status": "fail",
                "details": {"error": str(exc), "segments": []},
                "warnings": [],
                "failures": [err_msg],
                "message_ar": err_msg,
            },
            {
                "name": "frozen_frames",
                "status": "fail",
                "details": {"error": str(exc), "segments": []},
                "warnings": [],
                "failures": [err_msg],
                "message_ar": err_msg,
            },
        )

    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or "").strip().splitlines()[-3:])
        err_msg = f"فشل فك ترميز مسار الفيديو أثناء الفحص: {tail or f'exit {proc.returncode}'}"
        return (
            {
                "name": "black_frames",
                "status": "fail",
                "details": {"error": tail, "segments": []},
                "warnings": [],
                "failures": [err_msg],
                "message_ar": err_msg,
            },
            {
                "name": "frozen_frames",
                "status": "fail",
                "details": {"error": tail, "segments": []},
                "warnings": [],
                "failures": [err_msg],
                "message_ar": err_msg,
            },
        )

    stderr = proc.stderr or ""

    # --- Check 2: Black frames ---
    raw_black = _parse_blackdetect(stderr)
    black_warnings: List[str] = []
    black_failures: List[str] = []
    classified_black: List[Dict[str, Any]] = []

    for seg in raw_black:
        st, en, dur = seg["start"], seg["end"], seg["duration"]
        at_start = st <= BLACK_START_WINDOW_SEC
        if dur >= BLACK_FAIL_ANYWHERE_SEC:
            sev = "fail"
            black_failures.append(
                f"فجوة سوداء طويلة ({dur:.2f} ثانية من {st:.2f}s إلى {en:.2f}s) — تتجاوز الحد {BLACK_FAIL_ANYWHERE_SEC:.1f}s."
            )
        elif at_start and dur > BLACK_FAIL_START_SEC:
            sev = "fail"
            black_failures.append(
                f"شاشة سوداء بالبداية لمدة {dur:.2f} ثانية (عند t={st:.2f}s) — لازم الهوك يبدأ بصورة فورية."
            )
        else:
            sev = "warn"
            black_warnings.append(
                f"مقطع داكن/انتقال قصير ({dur:.2f} ثانية من {st:.2f}s إلى {en:.2f}s) — للمراجعة فقط."
            )
        classified_black.append({**seg, "at_start": at_start, "severity": sev})

    black_status = "fail" if black_failures else ("warn" if black_warnings else "pass")
    if black_status == "pass":
        black_msg = "ماكو فريمات سوداء غير متوقعة بالفيديو."
    elif black_status == "warn":
        black_msg = f"اكو {len(black_warnings)} انتقال داكن قصير (< {BLACK_FAIL_ANYWHERE_SEC:g}s) — للملاحظة فقط."
    else:
        black_msg = "تم رصد فجوات سوداء غير مقبولة: " + " ".join(black_failures)

    black_check = {
        "name": "black_frames",
        "status": black_status,
        "details": {
            "filter": f"blackdetect=d={BLACK_DETECT_MIN_DUR}:pix_th={BLACK_DETECT_PIX_TH}",
            "segment_count": len(classified_black),
            "segments": classified_black,
        },
        "warnings": black_warnings,
        "failures": black_failures,
        "message_ar": black_msg,
    }

    # --- Check 3: Frozen frames ---
    raw_freezes = _parse_freezedetect(stderr, video_duration)
    static_ranges = _extract_intentional_static_ranges(work)
    freeze_warnings: List[str] = []
    freeze_failures: List[str] = []
    classified_freezes: List[Dict[str, Any]] = []

    for seg in raw_freezes:
        st, en, dur = seg["start"], seg["end"], seg["duration"]
        covered = _interval_overlap(st, en, static_ranges) if static_ranges else 0.0
        uncovered = max(0.0, dur - covered)
        effective_dur = uncovered if static_ranges else dur
        exempt = bool(static_ranges) and uncovered < FREEZE_FLAG_MIN_SEC

        if exempt:
            sev = "exempt"
        elif effective_dur >= FREEZE_FAIL_MIN_SEC:
            sev = "fail"
            freeze_failures.append(
                f"تجمّد واضح بالصورة لمدة {effective_dur:.2f} ثانية (من {st:.2f}s إلى {en:.2f}s) بدون مقطع صورة ثابتة مقصود."
            )
        elif effective_dur >= FREEZE_FLAG_MIN_SEC:
            sev = "warn"
            freeze_warnings.append(
                f"صورة ثابتة/مجمّدة محتملة لمدة {effective_dur:.2f} ثانية (من {st:.2f}s إلى {en:.2f}s) — تأكد إنها مو تعليقة."
            )
        else:
            sev = "info"

        classified_freezes.append(
            {
                **seg,
                "exempt": exempt,
                "intentional_static_overlap": round(covered, 3),
                "severity": sev,
            }
        )

    freeze_status = "fail" if freeze_failures else ("warn" if freeze_warnings else "pass")
    if freeze_status == "pass":
        exempt_count = sum(1 for s in classified_freezes if s["exempt"])
        if exempt_count:
            freeze_msg = f"ماكو تجمّد غير مقصود ({exempt_count} لقطة ثابتة مطابقة للعمل)."
        else:
            freeze_msg = "ماكو فريمات مجمّدة أو معلّقة بالفيديو."
    elif freeze_status == "warn":
        freeze_msg = "تم رصد ثبات/تجمّد محتمل بالصورة: " + " ".join(freeze_warnings)
    else:
        freeze_msg = "تم رصد تجمّد طويل بالصورة: " + " ".join(freeze_failures)

    freeze_check = {
        "name": "frozen_frames",
        "status": freeze_status,
        "details": {
            "filter": f"freezedetect=n={FREEZE_DETECT_NOISE}:d={FREEZE_DETECT_MIN_DUR}",
            "segment_count": len(classified_freezes),
            "intentional_static_ranges": [[round(a, 3), round(b, 3)] for a, b in static_ranges],
            "segments": classified_freezes,
        },
        "warnings": freeze_warnings,
        "failures": freeze_failures,
        "message_ar": freeze_msg,
    }

    return black_check, freeze_check


# ---------------------------------------------------------------------------
# Post-Render Motion-Craft Gate: Dead-Frame Runs & Trailing End-Hold (v0.25.0)
# ---------------------------------------------------------------------------

def _frame_luma_stats(frame_bytes: bytes) -> Tuple[float, int]:
    """Compute spatial `(std, value_range)` on a packed 8-bit grayscale frame."""
    n = len(frame_bytes)
    if n <= 0:
        return 0.0, 0
    if _np is not None:
        arr = _np.frombuffer(frame_bytes, dtype=_np.uint8)
        v_range = int(arr.max()) - int(arr.min())
        if v_range >= MOTION_FLAT_RANGE_EPS:
            return float(arr.std()), v_range
        return float(arr.std()), v_range
    lo = min(frame_bytes)
    hi = max(frame_bytes)
    v_range = hi - lo
    # Fast reject: if peak-to-peak range already exceeds flat threshold, std cannot trigger flatness
    if v_range >= MOTION_FLAT_RANGE_EPS:
        return float(v_range) * 0.25, v_range
    counts = Counter(frame_bytes)
    mean_v = sum(val * cnt for val, cnt in counts.items()) / float(n)
    var_v = sum(((val - mean_v) ** 2) * cnt for val, cnt in counts.items()) / float(n)
    return math.sqrt(max(0.0, var_v)), v_range


def _frame_mean_abs_diff(prev_bytes: bytes, cur_bytes: bytes) -> float:
    """Compute mean absolute luma difference (0..255) between two equal-sized gray8 frames."""
    if prev_bytes == cur_bytes:
        return 0.0
    n = min(len(prev_bytes), len(cur_bytes))
    if n <= 0:
        return 0.0
    if _np is not None:
        a = _np.frombuffer(prev_bytes[:n], dtype=_np.uint8).astype(_np.int16)
        b = _np.frombuffer(cur_bytes[:n], dtype=_np.uint8).astype(_np.int16)
        return float(_np.abs(a - b).mean())
    return sum(map(abs, map(sub, prev_bytes[:n], cur_bytes[:n]))) / float(n)


def analyze_frame_motion_metrics(
    frame_diffs: Sequence[float],
    frame_is_flat: Sequence[bool],
    fps: float,
    duration: float = 0.0,
    *,
    max_dead_frames: int = DEAD_FRAME_MAX_RUN,
    diff_eps: float = MOTION_FRAME_DIFF_EPS,
    dead_diff_eps: Optional[float] = None,
    max_end_hold_sec: float = END_HOLD_MAX_SEC,
    max_end_hold_ratio: float = END_HOLD_MAX_RATIO,
    static_ranges: Sequence[Tuple[float, float]] = (),
) -> Dict[str, Any]:
    """Deterministically evaluate mid-video dead-frame runs and trailing end-card hold.

    `frame_is_flat` has length `N` (one bool per decoded frame).
    `frame_diffs` has length `max(0, N - 1)` (mean |F[i+1] - F[i]| on 0..255 luma scale).
    `diff_eps` controls trailing static end-card hold sensitivity (default `0.35`);
    `dead_diff_eps` controls mid-video truly frozen non-flat frame runs (default `0.03`,
    preventing false positives on smooth subtle 60fps dark-mode motion).
    """
    n_frames = len(frame_is_flat)
    eff_fps = float(fps) if (fps and math.isfinite(float(fps)) and float(fps) > 0.0) else 30.0
    eff_dur = float(duration) if (duration and math.isfinite(float(duration)) and float(duration) > 0.0) else (
        n_frames / eff_fps if n_frames > 0 else 0.0
    )
    dead_thresh = max(1, int(max_dead_frames))
    eps = max(0.0, float(diff_eps))
    frozen_eps = max(0.0, float(MOTION_DEAD_DIFF_EPS if dead_diff_eps is None else dead_diff_eps))
    hold_sec_cap = max(0.0, float(max_end_hold_sec))
    hold_ratio_cap = max(0.0, min(1.0, float(max_end_hold_ratio)))

    if n_frames <= 1:
        return {
            "name": "motion_craft",
            "status": "pass",
            "dead_frame_runs": [],
            "end_hold_sec": 0.0,
            "end_hold_ratio": 0.0,
            "end_hold_frames": 0,
            "details": {
                "dead_frame_runs": [],
                "unexempt_dead_frame_run_count": 0,
                "max_dead_run_frames": 0,
                "dead_frame_threshold": dead_thresh,
                "diff_eps": round(eps, 4),
                "dead_diff_eps": round(frozen_eps, 4),
                "end_hold_sec": 0.0,
                "end_hold_ratio": 0.0,
                "end_hold_frames": 0,
                "end_hold_exempt": False,
                "max_end_hold_sec": round(hold_sec_cap, 3),
                "max_end_hold_ratio": round(hold_ratio_cap, 4),
                "mean_frame_diff": 0.0,
                "frame_count": n_frames,
                "fps": round(eff_fps, 4),
                "duration": round(eff_dur, 4),
            },
            "warnings": [],
            "failures": [],
            "message_ar": "فحص سلاسة الحركة سليم (فريم واحد فقط).",
        }

    diffs = [float(d) for d in frame_diffs[: max(0, n_frames - 1)]]
    mean_diff = round(sum(diffs) / float(len(diffs)), 3) if diffs else 0.0

    # 1. Measure trailing static end-card hold (consecutive static diffs reaching the final frame)
    trailing_static_pairs = 0
    for d in reversed(diffs):
        if d < eps:
            trailing_static_pairs += 1
        else:
            break

    if trailing_static_pairs > 0:
        end_hold_frames = trailing_static_pairs + 1
        end_hold_start_frame = n_frames - end_hold_frames
        end_hold_sec = round(min(eff_dur, end_hold_frames / eff_fps), 3)
        end_hold_ratio = round(min(1.0, end_hold_sec / eff_dur), 4) if eff_dur > 0.0 else 0.0
    else:
        end_hold_frames = 0
        end_hold_start_frame = n_frames
        end_hold_sec = 0.0
        end_hold_ratio = 0.0

    # Determine if trailing static hold is intentionally covered by a still clip/end-card in `work`
    end_hold_exempt = False
    if end_hold_frames > 0 and static_ranges:
        eh_start_s = end_hold_start_frame / eff_fps
        eh_cov = _interval_overlap(eh_start_s, eff_dur, static_ranges)
        eh_uncovered = max(0.0, end_hold_sec - eh_cov)
        eh_uncov_ratio = (eh_uncovered / eff_dur) if eff_dur > 0.0 else 0.0
        end_hold_exempt = (eh_uncovered <= hold_sec_cap) and (eh_uncov_ratio <= hold_ratio_cap)

    # 2. Collect dead-frame runs (> max_dead_frames):
    #    - Flat/blank frame runs anywhere (even at tail, since solid blank is not an end card)
    #    - Truly frozen mid-video runs (`diff < frozen_eps`) strictly before trailing non-flat end hold
    raw_runs: List[Tuple[int, int, str]] = []

    # 2a. Flat/blank runs across all frames
    i = 0
    while i < n_frames:
        if frame_is_flat[i]:
            j = i
            while j + 1 < n_frames and frame_is_flat[j + 1]:
                j += 1
            if (j - i + 1) > dead_thresh:
                raw_runs.append((i, j, "flat"))
            i = j + 1
        else:
            i += 1

    # 2b. Mid-video truly frozen runs (consecutive diffs < frozen_eps not belonging to trailing end hold)
    i = 0
    n_diffs = len(diffs)
    while i < n_diffs:
        if diffs[i] < frozen_eps:
            j = i
            while j + 1 < n_diffs and diffs[j + 1] < frozen_eps:
                j += 1
            run_start = i
            run_end = j + 1  # inclusive frame index
            # Exclude trailing non-flat end-card hold (measured separately via end_hold_sec/ratio)
            if run_end < end_hold_start_frame:
                if (run_end - run_start + 1) > dead_thresh:
                    raw_runs.append((run_start, run_end, "static"))
            i = j + 1
        else:
            i += 1

    # Merge overlapping flat & static frame runs cleanly
    raw_runs.sort(key=lambda item: (item[0], item[1]))
    merged_runs: List[Tuple[int, int, str]] = []
    for st_f, en_f, kind in raw_runs:
        if merged_runs and st_f <= merged_runs[-1][1] + 1:
            prev_st, prev_en, prev_kind = merged_runs[-1]
            new_st = min(prev_st, st_f)
            new_en = max(prev_en, en_f)
            flat_cnt = sum(1 for k in range(new_st, new_en + 1) if frame_is_flat[k])
            new_kind = "flat" if flat_cnt >= ((new_en - new_st + 1) * 0.5) else (
                "flat" if (prev_kind == "flat" and kind == "flat") else "static"
            )
            merged_runs[-1] = (new_st, new_en, new_kind)
        else:
            merged_runs.append((st_f, en_f, kind))

    dead_frame_runs: List[Dict[str, Any]] = []
    for st_f, en_f, kind in merged_runs:
        run_len = en_f - st_f + 1
        if run_len <= dead_thresh:
            continue
        start_sec = round(st_f / eff_fps, 3)
        end_sec = round((en_f + 1) / eff_fps, 3)
        dur_sec = round(run_len / eff_fps, 3)
        covered = _interval_overlap(start_sec, end_sec, static_ranges) if static_ranges else 0.0
        uncovered_sec = max(0.0, dur_sec - covered)
        uncovered_frames = int(round(uncovered_sec * eff_fps))
        exempt = bool(static_ranges) and uncovered_frames <= dead_thresh
        dead_frame_runs.append(
            {
                "start_frame": st_f,
                "end_frame": en_f,
                "frames": run_len,
                "start_sec": start_sec,
                "end_sec": end_sec,
                "duration_sec": dur_sec,
                "kind": kind,
                "exempt": exempt,
            }
        )

    unexempt_runs = [r for r in dead_frame_runs if not r["exempt"]]
    max_dead_run_frames = max((r["frames"] for r in unexempt_runs), default=0)

    warnings: List[str] = []
    if unexempt_runs:
        worst = max(unexempt_runs, key=lambda r: r["frames"])
        warnings.append(
            f"تم رصد {len(unexempt_runs)} مقطع فريمات ميتة/ثابتة وسط الفيديو "
            f"(أطولها {worst['frames']} فريم / {worst['duration_sec']:.2f}s عند {worst['start_sec']:.2f}s؛ الحد > {dead_thresh} فريم)."
        )

    end_hold_exceeded = (
        end_hold_frames > 0
        and not end_hold_exempt
        and (end_hold_sec > hold_sec_cap or end_hold_ratio > hold_ratio_cap)
    )
    if end_hold_exceeded:
        pct = round(end_hold_ratio * 100.0, 1)
        warnings.append(
            f"ثبات النهاية (end-card hold) طويل نسبياً: {end_hold_sec:.2f}s ({pct}% من المدة؛ "
            f"الحد المقترح <= {hold_sec_cap:g}s و <= {int(round(hold_ratio_cap * 100))}%)."
        )

    status = "warn" if warnings else "pass"
    if status == "pass":
        msg_ar = (
            f"فحص سلاسة الحركة سليم (فريمات ميتة: 0، ثبات النهاية: {end_hold_sec:.2f}s / "
            f"{round(end_hold_ratio * 100.0, 1)}%)."
        )
    else:
        msg_ar = "ملاحظات جودة الحركة: " + " ".join(warnings)

    return {
        "name": "motion_craft",
        "status": status,
        "dead_frame_runs": dead_frame_runs,
        "end_hold_sec": end_hold_sec,
        "end_hold_ratio": end_hold_ratio,
        "end_hold_frames": end_hold_frames,
        "details": {
            "dead_frame_runs": dead_frame_runs,
            "unexempt_dead_frame_run_count": len(unexempt_runs),
            "max_dead_run_frames": max_dead_run_frames,
            "dead_frame_threshold": dead_thresh,
            "diff_eps": round(eps, 4),
            "dead_diff_eps": round(frozen_eps, 4),
            "end_hold_sec": end_hold_sec,
            "end_hold_ratio": end_hold_ratio,
            "end_hold_frames": end_hold_frames,
            "end_hold_exempt": end_hold_exempt,
            "max_end_hold_sec": round(hold_sec_cap, 3),
            "max_end_hold_ratio": round(hold_ratio_cap, 4),
            "mean_frame_diff": mean_diff,
            "frame_count": n_frames,
            "fps": round(eff_fps, 4),
            "duration": round(eff_dur, 4),
        },
        "warnings": warnings,
        "failures": [],
        "message_ar": msg_ar,
    }


def check_motion_craft(
    mp4_path: str | Path,
    ffmpeg_bin: Optional[str] = None,
    ffprobe_bin: Optional[str] = None,
    video_duration: Optional[float] = None,
    fps: Optional[float] = None,
    work: Optional[Dict[str, Any]] = None,
    *,
    max_dead_frames: int = DEAD_FRAME_MAX_RUN,
    diff_eps: float = MOTION_FRAME_DIFF_EPS,
    dead_diff_eps: Optional[float] = None,
    max_end_hold_sec: float = END_HOLD_MAX_SEC,
    max_end_hold_ratio: float = END_HOLD_MAX_RATIO,
) -> Dict[str, Any]:
    """Decode downscaled luma frames read-only to measure `dead_frame_runs` and `end_hold`."""
    target = Path(mp4_path)
    ffm = ffmpeg_bin or _resolve_binary("ffmpeg")
    ffp = ffprobe_bin or _resolve_binary("ffprobe")

    if not target.is_file():
        return {
            "name": "motion_craft",
            "status": "skipped",
            "dead_frame_runs": [],
            "end_hold_sec": 0.0,
            "end_hold_ratio": 0.0,
            "end_hold_frames": 0,
            "details": {"reason": "file_not_found", "dead_frame_runs": [], "end_hold_sec": 0.0, "end_hold_ratio": 0.0},
            "warnings": [],
            "failures": [],
            "message_ar": "تخطّي فحص سلاسة الحركة لعدم وجود الملف.",
        }

    eff_fps = _safe_float(fps)
    eff_dur = _safe_float(video_duration)
    if eff_fps is None or eff_dur is None:
        probe_data, _ = _probe_media(target, ffp)
        if probe_data:
            if eff_dur is None:
                eff_dur = _safe_float((probe_data.get("format") or {}).get("duration"))
            for s in probe_data.get("streams") or []:
                if isinstance(s, dict) and s.get("codec_type") == "video":
                    if eff_fps is None:
                        eff_fps = _parse_fraction(s.get("avg_frame_rate")) or _parse_fraction(s.get("r_frame_rate"))
                    if eff_dur is None:
                        eff_dur = _safe_float(s.get("duration"))
                    break

    w, h = MOTION_CRAFT_SAMPLE_W, MOTION_CRAFT_SAMPLE_H
    frame_size = w * h
    cmd = [
        ffm,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(target),
        "-an",
        "-sn",
        "-dn",
        "-vf",
        f"scale={w}:{h}:flags=fast_bilinear,format=gray",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "pipe:1",
    ]
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        return {
            "name": "motion_craft",
            "status": "skipped",
            "dead_frame_runs": [],
            "end_hold_sec": 0.0,
            "end_hold_ratio": 0.0,
            "end_hold_frames": 0,
            "details": {"reason": "ffmpeg_error", "error": str(exc), "dead_frame_runs": [], "end_hold_sec": 0.0, "end_hold_ratio": 0.0},
            "warnings": [],
            "failures": [],
            "message_ar": f"تخطّي فحص سلاسة الحركة: {exc}",
        }

    frame_diffs: List[float] = []
    frame_is_flat: List[bool] = []
    prev_frame: Optional[bytes] = None
    assert proc.stdout is not None
    try:
        while True:
            chunk = proc.stdout.read(frame_size)
            if not chunk or len(chunk) < frame_size:
                break
            std_v, rng_v = _frame_luma_stats(chunk)
            frame_is_flat.append(std_v < MOTION_FLAT_STD_EPS and rng_v < MOTION_FLAT_RANGE_EPS)
            if prev_frame is not None:
                frame_diffs.append(_frame_mean_abs_diff(prev_frame, chunk))
            prev_frame = chunk
        proc.stdout.close()
        stderr_b = proc.stderr.read() if proc.stderr else b""
        if proc.stderr:
            proc.stderr.close()
        rc = proc.wait(timeout=180.0)
    except (OSError, subprocess.TimeoutExpired) as exc:
        proc.kill()
        proc.wait()
        return {
            "name": "motion_craft",
            "status": "skipped",
            "dead_frame_runs": [],
            "end_hold_sec": 0.0,
            "end_hold_ratio": 0.0,
            "end_hold_frames": 0,
            "details": {"reason": "decode_error", "error": str(exc), "dead_frame_runs": [], "end_hold_sec": 0.0, "end_hold_ratio": 0.0},
            "warnings": [],
            "failures": [],
            "message_ar": f"تخطّي فحص سلاسة الحركة أثناء فك الترميز: {exc}",
        }

    if rc != 0 and not frame_is_flat:
        err_txt = stderr_b.decode("utf-8", errors="replace").strip()
        return {
            "name": "motion_craft",
            "status": "skipped",
            "dead_frame_runs": [],
            "end_hold_sec": 0.0,
            "end_hold_ratio": 0.0,
            "end_hold_frames": 0,
            "details": {"reason": "decode_failed", "error": err_txt, "dead_frame_runs": [], "end_hold_sec": 0.0, "end_hold_ratio": 0.0},
            "warnings": [],
            "failures": [],
            "message_ar": "تخطّي فحص سلاسة الحركة لعدم توفر فريمات قابلة للفك.",
        }

    static_ranges = _extract_intentional_static_ranges(work)
    return analyze_frame_motion_metrics(
        frame_diffs=frame_diffs,
        frame_is_flat=frame_is_flat,
        fps=eff_fps or 30.0,
        duration=eff_dur or 0.0,
        max_dead_frames=max_dead_frames,
        diff_eps=diff_eps,
        dead_diff_eps=dead_diff_eps,
        max_end_hold_sec=max_end_hold_sec,
        max_end_hold_ratio=max_end_hold_ratio,
        static_ranges=static_ranges,
    )


# ---------------------------------------------------------------------------
# Check 4: Audio Loudness, Clipping & Silence
# ---------------------------------------------------------------------------

_EBU_SUMMARY_I_RE = re.compile(
    r"Integrated loudness:\s*[\r\n]+\s*I:\s*(?P<val>-?inf|[+-]?\d+(?:\.\d+)?)\s*LUFS",
    re.IGNORECASE,
)
_EBU_SUMMARY_LRA_RE = re.compile(
    r"Loudness range:\s*[\r\n]+\s*LRA:\s*(?P<val>-?inf|[+-]?\d+(?:\.\d+)?)\s*LU",
    re.IGNORECASE,
)
_EBU_SUMMARY_PEAK_RE = re.compile(
    r"True peak:\s*[\r\n]+\s*Peak:\s*(?P<val>-?inf|[+-]?\d+(?:\.\d+)?)\s*dB(?:FS|TP)",
    re.IGNORECASE,
)
_SILENCE_START_RE = re.compile(r"silence_start:\s*(?P<val>[0-9.eE+-]+)")
_SILENCE_END_RE = re.compile(
    r"silence_end:\s*(?P<end>[0-9.eE+-]+)\s*\|\s*silence_duration:\s*(?P<dur>[0-9.eE+-]+)"
)


def _parse_db_token(token: str) -> Optional[float]:
    t = token.strip().lower()
    if t in ("-inf", "-infinity"):
        return -120.0
    if t in ("inf", "+inf", "infinity"):
        return None
    return _safe_float(t)


def _parse_ebur128(stderr: str) -> Dict[str, Optional[float]]:
    summary_idx = stderr.rfind("Summary:")
    section = stderr[summary_idx:] if summary_idx != -1 else stderr

    m_i = _EBU_SUMMARY_I_RE.search(section)
    m_lra = _EBU_SUMMARY_LRA_RE.search(section)
    m_peak = _EBU_SUMMARY_PEAK_RE.search(section)

    return {
        "integrated_lufs": _parse_db_token(m_i.group("val")) if m_i else None,
        "lra_lu": _parse_db_token(m_lra.group("val")) if m_lra else None,
        "true_peak_dbtp": _parse_db_token(m_peak.group("val")) if m_peak else None,
    }


def _parse_silencedetect(stderr: str, total_duration: float) -> List[Dict[str, float]]:
    segments: List[Dict[str, float]] = []
    cur_start: Optional[float] = None
    for line in stderr.splitlines():
        m_start = _SILENCE_START_RE.search(line)
        if m_start:
            cur_start = _safe_float(m_start.group("val"))
            continue
        m_end = _SILENCE_END_RE.search(line)
        if m_end:
            en = _safe_float(m_end.group("end"))
            dur = _safe_float(m_end.group("dur"))
            if en is not None:
                st = cur_start if cur_start is not None else max(0.0, en - (dur or 0.0))
                d = dur if dur is not None else max(0.0, en - st)
                segments.append({"start": round(st, 3), "end": round(en, 3), "duration": round(d, 3)})
            cur_start = None
    if cur_start is not None and total_duration > cur_start:
        d = max(0.0, total_duration - cur_start)
        if d >= SILENCE_DETECT_MIN_DUR - 0.05:
            segments.append(
                {"start": round(cur_start, 3), "end": round(total_duration, 3), "duration": round(d, 3)}
            )
    return segments


def _check_audio_loudness(
    mp4_path: Path,
    ffmpeg_bin: str,
    probe_summary: Dict[str, Any],
) -> Dict[str, Any]:
    warnings: List[str] = []
    failures: List[str] = []

    if not probe_summary.get("has_audio"):
        msg = "ماكو مسار صوتي بالملف؛ ما قدرنا نقيس مستوى الصوت (LUFS) والذروة."
        return {
            "name": "audio_loudness",
            "status": "fail",
            "details": {
                "integrated_lufs": None,
                "lra_lu": None,
                "true_peak_dbtp": None,
                "silence_segments": [],
                "has_audio": False,
            },
            "warnings": warnings,
            "failures": [msg],
            "message_ar": msg,
        }

    af = f"ebur128=peak=true,silencedetect=n={SILENCE_DETECT_NOISE_DB:g}dB:d={SILENCE_DETECT_MIN_DUR}"
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-nostats",
        "-i",
        str(mp4_path),
        "-vn",
        "-sn",
        "-dn",
        "-af",
        af,
        "-f",
        "null",
        "-",
    ]
    try:
        proc = _run_subprocess(cmd, timeout=300.0, text=True)
    except (OSError, subprocess.TimeoutExpired) as exc:
        msg = f"تعذّر تحليل الصوت عبر FFmpeg: {exc}"
        return {
            "name": "audio_loudness",
            "status": "fail",
            "details": {"error": str(exc)},
            "warnings": warnings,
            "failures": [msg],
            "message_ar": msg,
        }

    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or "").strip().splitlines()[-3:])
        msg = f"فشل فك ترميز مسار الصوت: {tail or f'exit {proc.returncode}'}"
        return {
            "name": "audio_loudness",
            "status": "fail",
            "details": {"error": tail},
            "warnings": warnings,
            "failures": [msg],
            "message_ar": msg,
        }

    stderr = proc.stderr or ""
    ebu = _parse_ebur128(stderr)
    video_dur = float(probe_summary.get("video_duration") or probe_summary.get("duration") or 0.0)
    audio_dur = float(probe_summary.get("audio_duration") or video_dur)
    ref_dur = max(video_dur, audio_dur)
    silences = _parse_silencedetect(stderr, ref_dur)

    integrated = ebu["integrated_lufs"]
    true_peak = ebu["true_peak_dbtp"]
    lra = ebu["lra_lu"]

    # 1. Completely silent audio check (guarding <0.45s clips where EBU R128 gating returns -70 LUFS)
    short_unmeasurable = (
        audio_dur < 0.45
        and integrated is not None
        and integrated <= LOUDNESS_SILENT_FAIL_LUFS
        and true_peak is not None
        and true_peak > SILENCE_DETECT_NOISE_DB
    )
    if short_unmeasurable:
        warnings.append(
            f"مدة الصوت قصيرة جداً ({audio_dur:.2f}s) لقياس Integrated LUFS بدقة؛ الذروة {true_peak:+.1f} dBTP."
        )
    elif integrated is None or integrated <= LOUDNESS_SILENT_FAIL_LUFS:
        failures.append(
            f"الصوت صامت تقريباً أو غير مسموع (Integrated: {integrated if integrated is not None else 'N/A'} LUFS)."
        )
    else:
        if integrated < LOUDNESS_MIN_LUFS:
            warnings.append(
                f"مستوى الصوت ناصي جداً ({integrated:.1f} LUFS؛ أقل من {LOUDNESS_MIN_LUFS:g} LUFS، المثالي بين -16 و -12 LUFS)."
            )
        elif integrated > LOUDNESS_MAX_LUFS:
            warnings.append(
                f"مستوى الصوت عالي ومضغوط زيادة ({integrated:.1f} LUFS؛ أعلى من {LOUDNESS_MAX_LUFS:g} LUFS، المثالي بين -16 و -12 LUFS)."
            )

    # 2. True peak clipping check
    clipping_detected = False
    if true_peak is not None:
        if true_peak > TRUE_PEAK_FAIL_DBTP:
            clipping_detected = True
            failures.append(
                f"تشويه/كليبنگ واضح بالصوت: الذروة الحقيقية {true_peak:+.2f} dBTP (تتجاوز 0.0 dBTP؛ الحد الآمن <= -0.3 dBTP)."
            )
        elif true_peak > TRUE_PEAK_WARN_DBTP:
            clipping_detected = True
            warnings.append(
                f"ذروة الصوت قريبة من الكليبنگ ({true_peak:+.2f} dBTP؛ أعلى من {TRUE_PEAK_WARN_DBTP:g} dBTP)."
            )

    # 3. Trailing abrupt audio cut & mid-reel dead silence
    trailing_audio_cut = False
    if video_dur > 0.0 and audio_dur > 0.0 and (video_dur - audio_dur) > AUDIO_TRUNCATION_WARN_SEC:
        trailing_audio_cut = True
        warnings.append(
            f"مسار الصوت يخلص قبل الفيديو بـ {video_dur - audio_dur:.2f} ثانية (انقطاع صوت بنهاية المقطع)."
        )

    long_silences: List[Dict[str, Any]] = []
    for seg in silences:
        st, en, dur = seg["start"], seg["end"], seg["duration"]
        is_trailing = ref_dur > 0.0 and en >= ref_dur - 0.15 and st > 0.2
        if is_trailing and dur >= SILENCE_TAIL_WARN_SEC:
            trailing_audio_cut = True
            long_silences.append({**seg, "kind": "trailing_silence"})
            warnings.append(
                f"انقطاع صوت وصمت طويل بنهاية الفيديو ({dur:.2f} ثانية من {st:.2f}s إلى {en:.2f}s)."
            )
        elif dur > SILENCE_MID_WARN_SEC:
            long_silences.append({**seg, "kind": "mid_reel_silence"})
            warnings.append(
                f"صمت ميت طويل داخل الفيديو ({dur:.2f} ثانية من {st:.2f}s إلى {en:.2f}s)."
            )

    status = "fail" if failures else ("warn" if warnings else "pass")
    if status == "pass":
        msg_ar = (
            f"الصوت متوازن وسليم ({integrated:.1f} LUFS، ذروة {true_peak:+.1f} dBTP، بدون صمت طويل أو كليبنگ)."
            if (integrated is not None and true_peak is not None)
            else "فحص الصوت سليم."
        )
    elif status == "warn":
        msg_ar = "ملاحظات على الصوت: " + " ".join(warnings)
    else:
        msg_ar = "فشل فحص جودة الصوت: " + " ".join(failures)

    return {
        "name": "audio_loudness",
        "status": status,
        "details": {
            "integrated_lufs": round(integrated, 2) if integrated is not None else None,
            "lra_lu": round(lra, 2) if lra is not None else None,
            "true_peak_dbtp": round(true_peak, 2) if true_peak is not None else None,
            "ideal_lufs_range": [LOUDNESS_IDEAL_MIN_LUFS, LOUDNESS_IDEAL_MAX_LUFS],
            "clipping_detected": clipping_detected,
            "trailing_audio_cut": trailing_audio_cut,
            "video_duration": round(video_dur, 3),
            "audio_duration": round(audio_dur, 3),
            "silence_segments": silences,
            "flagged_silences": long_silences,
        },
        "warnings": warnings,
        "failures": failures,
        "message_ar": msg_ar,
    }


# ---------------------------------------------------------------------------
# Check 5: Source Color Fidelity Check (Pure-Stdlib + Optional NumPy)
# ---------------------------------------------------------------------------

def _rgb24_channel_stats_stdlib(raw_rgb24: bytes) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    """Compute exact per-channel (mean, median) over packed RGB24 bytes using 256-bin histograms."""
    total_bytes = len(raw_rgb24) - (len(raw_rgb24) % 3)
    if total_bytes <= 0:
        raise ValueError("Empty RGB24 buffer")
    view = raw_rgb24[:total_bytes]
    means: List[float] = []
    medians: List[float] = []
    for ch in range(3):
        counts = Counter(view[ch::3])
        n = sum(counts.values())
        mean_v = sum(val * cnt for val, cnt in counts.items()) / float(n)
        idx1 = (n - 1) // 2
        idx2 = n // 2
        acc = 0
        m1: Optional[int] = None
        m2: Optional[int] = None
        for val in range(256):
            c = counts.get(val, 0)
            if not c:
                continue
            acc += c
            if m1 is None and acc > idx1:
                m1 = val
            if acc > idx2:
                m2 = val
                break
        med_v = ((m1 if m1 is not None else 0) + (m2 if m2 is not None else 0)) / 2.0
        means.append(mean_v)
        medians.append(med_v)
    return (means[0], means[1], means[2]), (medians[0], medians[1], medians[2])


def _rgb24_channel_stats(
    raw_rgb24: bytes,
    use_numpy: bool = True,
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    if use_numpy and _np is not None:
        total_bytes = len(raw_rgb24) - (len(raw_rgb24) % 3)
        if total_bytes <= 0:
            raise ValueError("Empty RGB24 buffer")
        arr = _np.frombuffer(raw_rgb24[:total_bytes], dtype=_np.uint8).reshape((-1, 3))
        means = tuple(float(x) for x in arr.mean(axis=0))
        medians = tuple(float(x) for x in _np.median(arr, axis=0))
        return (means[0], means[1], means[2]), (medians[0], medians[1], medians[2])
    return _rgb24_channel_stats_stdlib(raw_rgb24)


def _extract_cropped_rgb24_frame(
    media_path: Path,
    timestamp: float,
    ffmpeg_bin: str,
    ffprobe_bin: str,
    crop_margin: float = COLOR_DEFAULT_CROP_MARGIN,
    max_width: int = 640,
) -> Tuple[Optional[bytes], float, Optional[str]]:
    """Extract a single read-only cropped central RGB24 frame from a video or image."""
    margin = max(0.0, min(0.45, float(crop_margin)))
    keep = max(0.1, 1.0 - 2.0 * margin)

    # Probe duration to safely clamp seek timestamp (and handle still images cleanly)
    probe_data, _ = _probe_media(media_path, ffprobe_bin)
    dur: Optional[float] = None
    if probe_data:
        dur = _safe_float((probe_data.get("format") or {}).get("duration"))
        if dur is None:
            for s in probe_data.get("streams") or []:
                if isinstance(s, dict) and s.get("codec_type") == "video":
                    dur = _safe_float(s.get("duration"))
                    if dur is not None:
                        break

    eff_t = max(0.0, float(timestamp))
    if dur is not None and dur > 0.0:
        eff_t = min(eff_t, max(0.0, dur - 0.05))
    elif _is_image_path(media_path):
        eff_t = 0.0

    crop_expr = (
        f"crop=max(2\\,trunc(iw*{keep:.4f}/2)*2):max(2\\,trunc(ih*{keep:.4f}/2)*2):"
        f"trunc(iw*{margin:.4f}/2)*2:trunc(ih*{margin:.4f}/2)*2"
    )
    vf_parts = [crop_expr]
    if max_width and max_width > 0:
        vf_parts.append(f"scale='min({int(max_width)},iw)':-2:flags=area")
    vf_parts.append("format=rgb24")
    vf = ",".join(vf_parts)

    def _run_grab(seek_t: float) -> Tuple[bytes, int, str]:
        cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "error"]
        if seek_t > 0.0:
            cmd += ["-ss", f"{seek_t:.4f}"]
        cmd += [
            "-i",
            str(media_path),
            "-frames:v",
            "1",
            "-vf",
            vf,
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ]
        proc = _run_subprocess(cmd, timeout=30.0, text=False)
        err_txt = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        return proc.stdout or b"", proc.returncode, err_txt

    try:
        raw, rc, err_txt = _run_grab(eff_t)
        if (rc != 0 or len(raw) < 3) and eff_t > 0.0:
            # Fallback to first decodable frame if seek landed past EOF
            eff_t = 0.0
            raw, rc, err_txt = _run_grab(0.0)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, eff_t, str(exc)

    if rc != 0 or len(raw) < 3:
        return None, eff_t, err_txt or "فشل استخراج فريم RGB24 للمقارنة"
    return raw, eff_t, None


def check_color_fidelity(
    source_sample_path: str | Path,
    export_mp4_path: str | Path,
    source_t: float = 0.5,
    export_t: float = 0.5,
    crop_margin: float = COLOR_DEFAULT_CROP_MARGIN,
    warn_delta: float = COLOR_WARN_DELTA,
    fail_delta: float = COLOR_FAIL_DELTA,
    ffmpeg_bin: Optional[str] = None,
    ffprobe_bin: Optional[str] = None,
) -> Dict[str, Any]:
    """Compare uncompressed central RGB24 frames between source clip and exported MP4."""
    src_path = Path(source_sample_path)
    exp_path = Path(export_mp4_path)
    ffm = ffmpeg_bin or _resolve_binary("ffmpeg")
    ffp = ffprobe_bin or _resolve_binary("ffprobe")

    warnings: List[str] = []
    failures: List[str] = []

    if not src_path.is_file():
        msg = f"ملف العينة الأصلية غير موجود: {src_path}"
        return {
            "name": "color_fidelity",
            "status": "fail",
            "details": {"error": "source_not_found", "source_path": str(src_path)},
            "warnings": warnings,
            "failures": [msg],
            "message_ar": msg,
        }
    if not exp_path.is_file():
        msg = f"ملف التصدير غير موجود: {exp_path}"
        return {
            "name": "color_fidelity",
            "status": "fail",
            "details": {"error": "export_not_found", "export_path": str(exp_path)},
            "warnings": warnings,
            "failures": [msg],
            "message_ar": msg,
        }

    src_raw, src_eff_t, src_err = _extract_cropped_rgb24_frame(
        src_path, source_t, ffm, ffp, crop_margin=crop_margin
    )
    if src_err or not src_raw:
        msg = f"فشل استخراج فريم من الملف الأصلي: {src_err}"
        return {
            "name": "color_fidelity",
            "status": "fail",
            "details": {"error": src_err},
            "warnings": warnings,
            "failures": [msg],
            "message_ar": msg,
        }

    exp_raw, exp_eff_t, exp_err = _extract_cropped_rgb24_frame(
        exp_path, export_t, ffm, ffp, crop_margin=crop_margin
    )
    if exp_err or not exp_raw:
        msg = f"فشل استخراج فريم من ملف التصدير: {exp_err}"
        return {
            "name": "color_fidelity",
            "status": "fail",
            "details": {"error": exp_err},
            "warnings": warnings,
            "failures": [msg],
            "message_ar": msg,
        }

    src_mean, src_med = _rgb24_channel_stats(src_raw)
    exp_mean, exp_med = _rgb24_channel_stats(exp_raw)

    delta_mean = {
        "r": round(exp_mean[0] - src_mean[0], 2),
        "g": round(exp_mean[1] - src_mean[1], 2),
        "b": round(exp_mean[2] - src_mean[2], 2),
    }
    delta_median = {
        "r": round(exp_med[0] - src_med[0], 2),
        "g": round(exp_med[1] - src_med[1], 2),
        "b": round(exp_med[2] - src_med[2], 2),
    }

    max_mean_delta = max(abs(v) for v in delta_mean.values())
    max_median_delta = max(abs(v) for v in delta_median.values())
    # Primary metric uses mean RGB shift (stable even on sharp high-contrast edges),
    # while reporting median deltas alongside it for full diagnostic transparency.
    effective_delta = round(max_mean_delta, 2)

    red_shift = delta_mean["r"]
    red_cooling_note = ""
    if red_shift < -warn_delta:
        red_cooling_note = f" (برودة/فقدان بقناة الأحمر ΔR={red_shift:+.2f}/255)"
    elif red_shift > warn_delta:
        red_cooling_note = f" (احمرار/إزاحة بقناة الأحمر ΔR={red_shift:+.2f}/255)"

    if effective_delta > fail_delta:
        failures.append(
            f"انحراف ألوان كبير بين الأصل والتصدير: أقصى فرق {effective_delta:.2f}/255 "
            f"(ΔR={delta_mean['r']:+.2f}, ΔG={delta_mean['g']:+.2f}, ΔB={delta_mean['b']:+.2f}){red_cooling_note}."
        )
    elif effective_delta > warn_delta:
        warnings.append(
            f"تغيّر ألوان ملحوظ بين الأصل والتصدير: أقصى فرق {effective_delta:.2f}/255 "
            f"(ΔR={delta_mean['r']:+.2f}, ΔG={delta_mean['g']:+.2f}, ΔB={delta_mean['b']:+.2f}){red_cooling_note}."
        )

    status = "fail" if failures else ("warn" if warnings else "pass")
    if status == "pass":
        msg_ar = (
            f"مطابقة الألوان ممتازة مع الأصل (ΔR={delta_mean['r']:+.2f}, ΔG={delta_mean['g']:+.2f}, "
            f"ΔB={delta_mean['b']:+.2f} من 255)."
        )
    elif status == "warn":
        msg_ar = warnings[0]
    else:
        msg_ar = failures[0]

    return {
        "name": "color_fidelity",
        "status": status,
        "details": {
            "source_path": str(src_path),
            "export_path": str(exp_path),
            "source_t": round(src_eff_t, 3),
            "export_t": round(exp_eff_t, 3),
            "crop_margin": round(crop_margin, 3),
            "source_mean_rgb": [round(x, 2) for x in src_mean],
            "export_mean_rgb": [round(x, 2) for x in exp_mean],
            "source_median_rgb": [round(x, 2) for x in src_med],
            "export_median_rgb": [round(x, 2) for x in exp_med],
            "delta_mean_rgb": delta_mean,
            "delta_median_rgb": delta_median,
            "max_mean_abs_delta": round(max_mean_delta, 2),
            "max_median_abs_delta": round(max_median_delta, 2),
            "warn_threshold": warn_delta,
            "fail_threshold": fail_delta,
        },
        "warnings": warnings,
        "failures": failures,
        "message_ar": msg_ar,
    }


# ---------------------------------------------------------------------------
# Unified Final Export QA Gate
# ---------------------------------------------------------------------------

def inspect_export(
    mp4_path: str | Path,
    expected_width: Optional[int] = None,
    expected_height: Optional[int] = None,
    expected_fps: Optional[float] = None,
    source_sample_path: Optional[str | Path] = None,
    source_t: float = 0.5,
    export_t: float = 0.5,
    work: Optional[Dict[str, Any]] = None,
    *,
    max_dead_frames: int = DEAD_FRAME_MAX_RUN,
    max_end_hold_sec: float = END_HOLD_MAX_SEC,
    max_end_hold_ratio: float = END_HOLD_MAX_RATIO,
    frame_diff_eps: float = MOTION_FRAME_DIFF_EPS,
    dead_diff_eps: Optional[float] = None,
) -> Dict[str, Any]:
    """Run all 5 deterministic local QA checks plus motion-craft gates (strictly read-only)."""
    t0 = time.perf_counter()
    target = Path(mp4_path)
    ffmpeg_bin = _resolve_binary("ffmpeg")
    ffprobe_bin = _resolve_binary("ffprobe")

    checks: List[Dict[str, Any]] = []

    # Check 1: Stream, Container & BT.709 Color Metadata
    meta_check, probe_summary = _check_stream_metadata(
        target,
        ffprobe_bin=ffprobe_bin,
        expected_width=expected_width,
        expected_height=expected_height,
        expected_fps=expected_fps,
    )
    checks.append(meta_check)

    # Checks 2 & 3: Black frames + Frozen frames (+ v0.25.0 motion-craft dead-frame / end-hold gate)
    if probe_summary.get("has_video"):
        vid_dur = float(probe_summary.get("video_duration") or probe_summary.get("duration") or 0.0)
        black_check, freeze_check = _check_video_black_and_freeze(
            target,
            ffmpeg_bin=ffmpeg_bin,
            video_duration=vid_dur,
            work=work,
        )
        motion_craft = check_motion_craft(
            target,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            video_duration=vid_dur,
            fps=probe_summary.get("fps"),
            work=work,
            max_dead_frames=max_dead_frames,
            diff_eps=frame_diff_eps,
            dead_diff_eps=dead_diff_eps,
            max_end_hold_sec=max_end_hold_sec,
            max_end_hold_ratio=max_end_hold_ratio,
        )
        # Attach motion-craft metrics inside frozen_frames details (preserving exact 5 check names)
        mc_details = motion_craft.get("details") or {}
        freeze_check.setdefault("details", {}).update(
            {
                "dead_frame_runs": motion_craft.get("dead_frame_runs", []),
                "max_dead_run_frames": mc_details.get("max_dead_run_frames", 0),
                "dead_frame_threshold": mc_details.get("dead_frame_threshold", int(max_dead_frames)),
                "end_hold_sec": motion_craft.get("end_hold_sec", 0.0),
                "end_hold_ratio": motion_craft.get("end_hold_ratio", 0.0),
                "end_hold_frames": motion_craft.get("end_hold_frames", 0),
                "motion_craft_status": motion_craft.get("status", "pass"),
            }
        )
        if motion_craft.get("warnings"):
            freeze_check.setdefault("warnings", []).extend(motion_craft["warnings"])
            if freeze_check.get("status") == "pass":
                freeze_check["status"] = "warn"
                freeze_check["message_ar"] = motion_craft.get("message_ar") or freeze_check.get("message_ar", "")
    else:
        skip_reason = "تخطّي فحص فريمات الفيديو لعدم وجود مسار فيديو قابل للقراءة."
        black_check = {
            "name": "black_frames",
            "status": "skipped",
            "details": {"reason": "no_video_stream", "segments": []},
            "warnings": [],
            "failures": [],
            "message_ar": skip_reason,
        }
        freeze_check = {
            "name": "frozen_frames",
            "status": "skipped",
            "details": {
                "reason": "no_video_stream",
                "segments": [],
                "dead_frame_runs": [],
                "end_hold_sec": 0.0,
                "end_hold_ratio": 0.0,
                "end_hold_frames": 0,
                "motion_craft_status": "skipped",
            },
            "warnings": [],
            "failures": [],
            "message_ar": skip_reason,
        }
        motion_craft = {
            "name": "motion_craft",
            "status": "skipped",
            "dead_frame_runs": [],
            "end_hold_sec": 0.0,
            "end_hold_ratio": 0.0,
            "end_hold_frames": 0,
            "details": {"reason": "no_video_stream", "dead_frame_runs": [], "end_hold_sec": 0.0, "end_hold_ratio": 0.0},
            "warnings": [],
            "failures": [],
            "message_ar": skip_reason,
        }
    checks.append(black_check)
    checks.append(freeze_check)

    # Check 4: Audio Loudness, Clipping & Silence
    if probe_summary.get("exists") and probe_summary.get("file_size_bytes", 0) > 0:
        audio_check = _check_audio_loudness(target, ffmpeg_bin=ffmpeg_bin, probe_summary=probe_summary)
    else:
        audio_check = {
            "name": "audio_loudness",
            "status": "skipped",
            "details": {"reason": "unreadable_file"},
            "warnings": [],
            "failures": [],
            "message_ar": "تخطّي فحص الصوت لأن الملف غير موجود أو فارغ.",
        }
    checks.append(audio_check)

    # Check 5: Source Color Fidelity (when source_sample_path provided)
    if source_sample_path is not None and str(source_sample_path).strip():
        if probe_summary.get("has_video"):
            color_check = check_color_fidelity(
                source_sample_path=source_sample_path,
                export_mp4_path=target,
                source_t=source_t,
                export_t=export_t,
                ffmpeg_bin=ffmpeg_bin,
                ffprobe_bin=ffprobe_bin,
            )
        else:
            color_check = {
                "name": "color_fidelity",
                "status": "skipped",
                "details": {"reason": "no_video_stream"},
                "warnings": [],
                "failures": [],
                "message_ar": "تخطّي فحص مطابقة الألوان لعدم وجود مسار فيديو.",
            }
    else:
        color_check = {
            "name": "color_fidelity",
            "status": "skipped",
            "details": {"reason": "no_source_sample_provided"},
            "warnings": [],
            "failures": [],
            "message_ar": "فحص مطابقة الألوان متخطّى (ما انطيت ملف عينة أصلية للمقارنة).",
        }
    checks.append(color_check)

    warnings: List[str] = []
    failures: List[str] = []
    for chk in checks:
        for w in chk.get("warnings") or []:
            warnings.append(f"[{chk['name']}] {w}")
        for f in chk.get("failures") or []:
            failures.append(f"[{chk['name']}] {f}")

    overall = _worst_status(chk["status"] for chk in checks)
    passed = overall != "fail"

    if overall == "pass":
        summary_ar = "التصدير نجح بكل فحوصات الجودة التقنية وجاهز للمراجعة والتسليم."
    elif overall == "warn":
        summary_ar = (
            f"التصدير قابل للتسليم لكن بيه {len(warnings)} ملاحظة تقنية يُفضّل تراجعها قبل النشر."
        )
    else:
        summary_ar = (
            f"التصدير فشل بفحص الجودة ({len(failures)} مشكلة حرجة"
            + (f" و {len(warnings)} ملاحظة" if warnings else "")
            + ")؛ راجع الأخطاء قبل التسليم."
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "status": overall,
        "passed": passed,
        "mp4_path": str(target),
        "checks": checks,
        "motion_craft": motion_craft,
        "warnings": warnings,
        "failures": failures,
        "summary_ar": summary_ar,
        "elapsed_ms": elapsed_ms,
    }


# ---------------------------------------------------------------------------
# Whisper Transcript Hallucination & Alignment Auditor (Zero Fabrication!)
# ---------------------------------------------------------------------------

_ARABIC_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_ARABIC_NORM_TABLE = str.maketrans("أإآٱىةؤئ", "اااايهوي")
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _normalize_text(text: str) -> str:
    s = unicodedata.normalize("NFKC", str(text or "")).casefold()
    s = _ARABIC_DIACRITICS_RE.sub("", s)
    s = s.translate(_ARABIC_NORM_TABLE)
    return " ".join(_TOKEN_RE.findall(s))


def _tokenize_norm(text: str) -> List[str]:
    norm = _normalize_text(text)
    return norm.split() if norm else []


def _segment_is_low_energy_or_weak(seg: Dict[str, Any]) -> bool:
    if seg.get("low_energy") is True or seg.get("lowEnergy") is True:
        return True
    for key in ("energy_db", "mean_energy_db", "rms_db", "avg_energy_db"):
        val = _safe_float(seg.get(key))
        if val is not None and val < -35.0:
            return True
    prosody = seg.get("prosody")
    if isinstance(prosody, dict):
        for key in ("mean_energy_db", "energy_db", "rms_db"):
            val = _safe_float(prosody.get(key))
            if val is not None and val < -35.0:
                return True
    asr_q = seg.get("asr_quality")
    if isinstance(asr_q, dict):
        nsp = _safe_float(asr_q.get("no_speech_prob"))
        alp = _safe_float(asr_q.get("avg_logprob"))
        cr = _safe_float(asr_q.get("compression_ratio"))
        if (nsp is not None and nsp > 0.4) or (alp is not None and alp < -0.7) or (cr is not None and cr > 2.0):
            return True
    return False


def _find_ngram_loops(
    tokens: Sequence[str],
    min_n: int = 2,
    max_n: int = 5,
    min_repeats: int = 3,
) -> List[Tuple[int, int, int, str]]:
    """Return non-overlapping (start_idx, end_idx, repeat_count, phrase) for consecutive n-gram loops."""
    n_tok = len(tokens)
    covered = [False] * n_tok
    found: List[Tuple[int, int, int, str]] = []

    for n in range(min_n, min(max_n, n_tok // min_repeats) + 1):
        i = 0
        while i + min_repeats * n <= n_tok:
            if any(covered[i : i + n]):
                i += 1
                continue
            unit = tokens[i : i + n]
            k = 1
            while i + (k + 1) * n <= n_tok and tokens[i + k * n : i + (k + 1) * n] == unit:
                k += 1
            if k >= min_repeats:
                end_idx = i + k * n
                if not any(covered[i:end_idx]):
                    for idx in range(i, end_idx):
                        covered[idx] = True
                    found.append((i, end_idx, k, " ".join(unit)))
                i = end_idx
            else:
                i += 1
    found.sort(key=lambda item: item[0])
    return found


def audit_transcript_quality(transcript_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Audit a Whisper transcript for hallucinations, repetition loops, and timestamp anomalies.

    Strictly read-only diagnostic: never invents or fabricates replacement spoken text.
    """
    issues: List[Dict[str, Any]] = []

    if not isinstance(transcript_dict, dict):
        issues.append(
            {
                "type": "invalid_transcript",
                "severity": "fail",
                "start": 0.0,
                "end": 0.0,
                "text": "",
                "suggestion_ar": "بيانات التفريغ غير صالحة (لازم تكون قاموس JSON يحتوي segments).",
            }
        )
        return {
            "status": "fail",
            "issues": issues,
            "clean_suggestions_count": len(issues),
            "metrics": {
                "segment_count": 0,
                "word_count": 0,
                "needs_review_words": 0,
                "needs_review_ratio": 0.0,
                "collapsed_words": 0,
            },
            "summary_ar": "بيانات التفريغ غير صالحة.",
        }

    raw_segments = transcript_dict.get("segments")
    if raw_segments is None:
        raw_segments = transcript_dict.get("phrases")
    segments = [s for s in (raw_segments or []) if isinstance(s, dict)]

    # Determine total duration for tail/isolation detection
    total_duration = _safe_float(transcript_dict.get("duration")) or 0.0
    for seg in segments:
        en = _safe_float(seg.get("end"))
        if en is not None and en > total_duration:
            total_duration = en

    total_words = 0
    needs_review_words = 0
    collapsed_words_total = 0

    # Collect cross-segment token stream to also catch repetition loops split across adjacent segments
    flat_tokens: List[str] = []
    flat_token_meta: List[Tuple[int, float, float, str]] = []  # (seg_idx, start, end, raw_seg_text)
    within_seg_loop_ranges: List[Tuple[int, int]] = []

    prev_valid_end: Optional[float] = None

    for seg_idx, seg in enumerate(segments):
        seg_text = str(seg.get("text") or "").strip()
        st = _safe_float(seg.get("start"))
        en = _safe_float(seg.get("end"))
        safe_st = round(st, 3) if st is not None else 0.0
        safe_en = round(en, 3) if en is not None else safe_st

        # 1. Segment-level timestamp sanity
        seg_dur_valid = False
        seg_dur = 0.0
        if st is None or en is None or st < 0.0 or en < 0.0 or en <= st:
            issues.append(
                {
                    "type": "timestamp_invalid",
                    "severity": "fail",
                    "start": safe_st,
                    "end": safe_en,
                    "text": seg_text,
                    "suggestion_ar": "توقيت هالجملة غير منطقي (سالب أو النهاية قبل البداية)؛ راجع التوقيت الأصلي بالصوت أو أعد المحاذاة.",
                }
            )
        else:
            seg_dur_valid = True
            seg_dur = en - st
            if prev_valid_end is not None and st < prev_valid_end - 0.15:
                issues.append(
                    {
                        "type": "timestamp_overlap",
                        "severity": "warn",
                        "start": safe_st,
                        "end": safe_en,
                        "text": seg_text,
                        "suggestion_ar": "توقيت هالجملة متداخل للخلف مع الجملة القبلها؛ راجع حدود القص قبل التعديل.",
                    }
                )
            prev_valid_end = en

        # Determine isolation / tail / low-energy context for boilerplate severity
        is_last = seg_idx == len(segments) - 1
        prev_gap = (
            (st - (_safe_float(segments[seg_idx - 1].get("end")) or st))
            if (seg_idx > 0 and st is not None)
            else 0.0
        )
        next_gap = (
            ((_safe_float(segments[seg_idx + 1].get("start")) or en) - en)
            if (seg_idx + 1 < len(segments) and en is not None)
            else 0.0
        )
        is_tail = (
            is_last
            and st is not None
            and (
                (total_duration > 0.0 and st >= total_duration * 0.78)
                or prev_gap >= 0.8
                or len(segments) == 1
            )
        )
        is_isolated = prev_gap >= 0.8 and (is_last or next_gap >= 0.8)
        is_low_energy = _segment_is_low_energy_or_weak(seg)

        # 2. Whisper hallucination boilerplate phrases
        norm_seg = _normalize_text(seg_text)
        seg_tokens = norm_seg.split() if norm_seg else []

        matched_phrase: Optional[str] = None
        is_hard_credit = False
        for phrase in HARD_CREDIT_BOILERPLATE:
            if f" {phrase} " in f" {norm_seg} ":
                matched_phrase = phrase
                is_hard_credit = True
                break
        if matched_phrase is None:
            for phrase in COMMON_BOILERPLATE_PHRASES:
                if f" {phrase} " in f" {norm_seg} ":
                    matched_phrase = phrase
                    break
        if matched_phrase is None and 1 <= len(seg_tokens) <= 3:
            for tok in seg_tokens:
                if tok in STANDALONE_BOILERPLATE_WORDS:
                    matched_phrase = tok
                    break

        if matched_phrase is not None:
            phrase_tok_count = len(matched_phrase.split())
            mostly_boilerplate = len(seg_tokens) > 0 and (phrase_tok_count / len(seg_tokens)) >= 0.55
            sev = (
                "fail"
                if (is_hard_credit or mostly_boilerplate or is_low_energy or is_tail or is_isolated)
                else "warn"
            )
            issues.append(
                {
                    "type": "hallucination_boilerplate",
                    "severity": sev,
                    "start": safe_st,
                    "end": safe_en,
                    "text": seg_text,
                    "suggestion_ar": (
                        "عبارة متكررة بهلوسات Whisper (احتمال كبير ما انكالت فعلياً بالصوت). "
                        "اسمع هالتوقيت بالمقطع الأصلي، وإذا ماكو كلام حقيقي احذفها بدون ما تخترع نص بديل."
                    ),
                }
            )

        # 3. Stuck repetition loops within the segment (2–5 word n-gram repeated >= 3x)
        seg_start_flat = len(flat_tokens)
        if seg_tokens:
            loops = _find_ngram_loops(seg_tokens, min_n=2, max_n=5, min_repeats=3)
            for l_start, l_end, rep_count, phrase in loops:
                within_seg_loop_ranges.append((seg_start_flat + l_start, seg_start_flat + l_end))
                issues.append(
                    {
                        "type": "repetition_loop",
                        "severity": "fail",
                        "start": safe_st,
                        "end": safe_en,
                        "text": seg_text,
                        "suggestion_ar": (
                            f"تكرار عالق بالتفريغ (العبارة «{phrase}» تكررت {rep_count} مرات متتالية) — "
                            "غالباً هلوسة Whisper. اسمع الصوت الأصلي وحدّث التفريغ على الكلام الحقيقي فقط."
                        ),
                    }
                )
            for tok in seg_tokens:
                flat_tokens.append(tok)
                flat_token_meta.append((seg_idx, safe_st, safe_en, seg_text))

        # 4. Word-level timestamp sanity, collapsed words, needs_review tracking
        words = seg.get("words") if isinstance(seg.get("words"), list) else []
        seg_collapsed_texts: List[str] = []
        seg_collapsed_start: Optional[float] = None
        seg_collapsed_end: Optional[float] = None
        valid_word_spans: List[Tuple[float, float, str]] = []

        for w in words:
            if not isinstance(w, dict):
                continue
            w_text = str(w.get("text") if w.get("text") is not None else w.get("word") or "").strip()
            total_words += 1
            if w.get("needs_review") is True:
                needs_review_words += 1

            ws = _safe_float(w.get("start"))
            we = _safe_float(w.get("end"))
            if ws is None or we is None or ws < 0.0 or we < 0.0 or we < ws:
                issues.append(
                    {
                        "type": "timestamp_invalid",
                        "severity": "fail",
                        "start": round(ws, 3) if ws is not None else safe_st,
                        "end": round(we, 3) if we is not None else safe_en,
                        "text": w_text or seg_text,
                        "suggestion_ar": "توقيت كلمة غير صالح (سالب أو مقلوب)؛ راجع توقيت الكلمة قبل عرض الكابشن.",
                    }
                )
                continue

            w_dur = we - ws
            if w_dur <= COLLAPSED_WORD_MAX_DUR_SEC:
                collapsed_words_total += 1
                seg_collapsed_texts.append(w_text or "?")
                if seg_collapsed_start is None or ws < seg_collapsed_start:
                    seg_collapsed_start = ws
                if seg_collapsed_end is None or we > seg_collapsed_end:
                    seg_collapsed_end = we
            else:
                valid_word_spans.append((ws, we, w_text))

        if seg_collapsed_texts:
            sev = "fail" if (len(seg_collapsed_texts) >= 3 or (words and len(seg_collapsed_texts) / len(words) >= 0.25)) else "warn"
            sample = " ".join(seg_collapsed_texts[:8])
            issues.append(
                {
                    "type": "collapsed_word_timestamps",
                    "severity": sev,
                    "start": round(seg_collapsed_start if seg_collapsed_start is not None else safe_st, 3),
                    "end": round(seg_collapsed_end if seg_collapsed_end is not None else safe_en, 3),
                    "text": sample,
                    "suggestion_ar": (
                        f"اكو {len(seg_collapsed_texts)} كلمة بتوقيت مضغوط/صفري (<= {COLLAPSED_WORD_MAX_DUR_SEC:g}s) — "
                        "توقيت الكابشن ممكن يتلخبط بهالجزء؛ راجع المحاذاة أو اسمع الصوت."
                    ),
                }
            )

        # 5. Impossible speech burst (> 9 words/sec over > 1s)
        seg_word_count = len(words) if words else len(seg_tokens)
        burst_reported_for_seg = False
        if seg_dur_valid and seg_dur > SPEECH_BURST_MIN_DUR_SEC and seg_word_count > 0:
            wps = seg_word_count / seg_dur
            if wps > MAX_SPEECH_WORDS_PER_SEC:
                burst_reported_for_seg = True
                sev = "fail" if wps > FAIL_SPEECH_WORDS_PER_SEC else "warn"
                issues.append(
                    {
                        "type": "impossible_speech_rate",
                        "severity": sev,
                        "start": safe_st,
                        "end": safe_en,
                        "text": seg_text,
                        "suggestion_ar": (
                            f"سرعة كلام غير منطقية بالتفريغ ({wps:.1f} كلمة/ثانية خلال {seg_dur:.2f}s) — "
                            "غالباً تكدّس كلمات أو هلوسة توقيت؛ اسمع المقطع وتأكد من النص الفعلي."
                        ),
                    }
                )

        # Also catch localized > 1s speech bursts inside a longer segment using word timestamps
        if not burst_reported_for_seg and len(valid_word_spans) >= 10:
            best_burst: Optional[Tuple[float, float, float, str]] = None
            j = 0
            for i in range(len(valid_word_spans)):
                while j < len(valid_word_spans) and (valid_word_spans[j][1] - valid_word_spans[i][0]) <= SPEECH_BURST_MIN_DUR_SEC:
                    j += 1
                if j < len(valid_word_spans):
                    span = valid_word_spans[j][1] - valid_word_spans[i][0]
                    count = j - i + 1
                    wps = count / span
                    if wps > MAX_SPEECH_WORDS_PER_SEC:
                        if best_burst is None or wps > best_burst[0]:
                            snippet = " ".join(x[2] for x in valid_word_spans[i : j + 1])
                            best_burst = (wps, valid_word_spans[i][0], valid_word_spans[j][1], snippet)
            if best_burst is not None:
                wps, b_st, b_en, snippet = best_burst
                sev = "fail" if wps > FAIL_SPEECH_WORDS_PER_SEC else "warn"
                issues.append(
                    {
                        "type": "impossible_speech_rate",
                        "severity": sev,
                        "start": round(b_st, 3),
                        "end": round(b_en, 3),
                        "text": snippet,
                        "suggestion_ar": (
                            f"تكدّس كلمات غير طبيعي ({wps:.1f} كلمة/ثانية) داخل هالمقطع؛ "
                            "راجع الصوت الأصلي وتحقق من المحاذاة."
                        ),
                    }
                )

    # 6. Cross-segment repetition loops (e.g., identical 2–5 word phrase repeated across >= 3 consecutive segments)
    if flat_tokens:
        cross_loops = _find_ngram_loops(flat_tokens, min_n=2, max_n=5, min_repeats=3)
        for l_start, l_end, rep_count, phrase in cross_loops:
            # Skip if already fully covered by a within-segment loop
            already_reported = any(a <= l_start and l_end <= b for a, b in within_seg_loop_ranges)
            if already_reported:
                continue
            spanned_segs = {flat_token_meta[idx][0] for idx in range(l_start, l_end)}
            if len(spanned_segs) < 2:
                continue
            loop_st = flat_token_meta[l_start][1]
            loop_en = flat_token_meta[l_end - 1][2]
            seen_seg_ids: List[int] = []
            parts: List[str] = []
            for idx in range(l_start, l_end):
                sid = flat_token_meta[idx][0]
                if sid not in seen_seg_ids:
                    seen_seg_ids.append(sid)
                    parts.append(flat_token_meta[idx][3])
            issues.append(
                {
                    "type": "repetition_loop",
                    "severity": "fail",
                    "start": round(loop_st, 3),
                    "end": round(loop_en, 3),
                    "text": " / ".join(parts[:6]),
                    "suggestion_ar": (
                        f"تكرار عالق عبر مقاطع متتالية (العبارة «{phrase}» تكررت {rep_count} مرات) — "
                        "اسمع الصوت الأصلي واحذف المقاطع المكررة الوهمية بدون اختلاق بديل."
                    ),
                }
            )

    # 7. High ratio of needs_review: true words
    needs_review_ratio = (needs_review_words / float(total_words)) if total_words > 0 else 0.0
    if total_words >= 3 and needs_review_ratio >= NEEDS_REVIEW_WARN_RATIO:
        sev = "fail" if needs_review_ratio >= NEEDS_REVIEW_FAIL_RATIO else "warn"
        pct = round(needs_review_ratio * 100.0, 1)
        issues.append(
            {
                "type": "high_needs_review_ratio",
                "severity": sev,
                "start": 0.0,
                "end": round(total_duration, 3),
                "text": f"{needs_review_words}/{total_words} words marked needs_review ({pct}%)",
                "suggestion_ar": (
                    f"نسبة عالية من الكلمات ({pct}%) مؤشّرة إنها تحتاج مراجعة (needs_review)؛ "
                    "اسمع المقطع وتأكد من الكابشن قبل الاعتماد والتصدير."
                ),
            }
        )

    status = _worst_status(i["severity"] for i in issues) if issues else "pass"
    if status == "pass":
        summary_ar = "التفريغ سليم وما بيه هلوسات أو خلل توقيت ظاهر."
    elif status == "warn":
        summary_ar = f"التفريغ بيه {len(issues)} ملاحظة تستحق المراجعة السمعية قبل التصدير."
    else:
        fail_cnt = sum(1 for i in issues if i["severity"] == "fail")
        summary_ar = f"تم رصد {fail_cnt} مشكلة حرجة بالتفريغ (هلوسة أو خلل توقيت) من أصل {len(issues)} ملاحظة؛ راجع الصوت الأصلي."

    return {
        "status": status,
        "issues": issues,
        "clean_suggestions_count": len(issues),
        "metrics": {
            "segment_count": len(segments),
            "word_count": total_words,
            "needs_review_words": needs_review_words,
            "needs_review_ratio": round(needs_review_ratio, 4),
            "collapsed_words": collapsed_words_total,
        },
        "summary_ar": summary_ar,
    }


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def _format_human_report(report: Dict[str, Any], transcript_report: Optional[Dict[str, Any]] = None) -> str:
    badges = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "skipped": "SKIP"}
    lines = [
        f"=== Sadeq Studio Export QA [{badges.get(report['status'], report['status'].upper())}] "
        f"({report['elapsed_ms']:.1f} ms) ===",
        f"File: {report['mp4_path']}",
        f"Summary: {report['summary_ar']}",
        "",
    ]
    for chk in report.get("checks", []):
        b = badges.get(chk["status"], chk["status"].upper())
        lines.append(f"  [{b}] {chk['name']}: {chk.get('message_ar', '')}")
    mc = report.get("motion_craft")
    if isinstance(mc, dict):
        mb = badges.get(mc.get("status", "pass"), str(mc.get("status", "PASS")).upper())
        lines.append(
            f"  [{mb}] motion_craft: dead_runs={len(mc.get('dead_frame_runs') or [])}, "
            f"end_hold={mc.get('end_hold_sec', 0.0):.2f}s ({round(float(mc.get('end_hold_ratio', 0.0)) * 100.0, 1)}%)"
        )
    if transcript_report is not None:
        tb = badges.get(transcript_report["status"], transcript_report["status"].upper())
        lines.append("")
        lines.append(f"=== Transcript Audit [{tb}] ===")
        lines.append(f"  Summary: {transcript_report.get('summary_ar', '')}")
        for issue in transcript_report.get("issues", []):
            lines.append(
                f"  - [{issue['severity'].upper()}] {issue['type']} ({issue['start']:.2f}s–{issue['end']:.2f}s): "
                f"{issue['suggestion_ar']}"
            )
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Automated Final Export QA Gate & Whisper Hallucination Auditor for Sadeq Studio."
    )
    parser.add_argument("mp4", help="Path to exported MP4 file to inspect (read-only).")
    parser.add_argument("--source", dest="source", default=None, help="Optional source clip for color fidelity check.")
    parser.add_argument("--source-t", dest="source_t", type=float, default=0.5, help="Source timestamp (sec) for color check.")
    parser.add_argument("--export-t", dest="export_t", type=float, default=0.5, help="Export timestamp (sec) for color check.")
    parser.add_argument("--width", type=int, default=None, help="Expected display width in pixels.")
    parser.add_argument("--height", type=int, default=None, help="Expected display height in pixels.")
    parser.add_argument("--fps", type=float, default=None, help="Expected frames per second.")
    parser.add_argument("--work", dest="work_json", default=None, help="Optional work JSON file (still-clip exemptions).")
    parser.add_argument("--transcript", dest="transcript_json", default=None, help="Optional transcript JSON file to audit.")
    parser.add_argument("--max-dead-frames", dest="max_dead_frames", type=int, default=DEAD_FRAME_MAX_RUN, help="Max consecutive dead/flat frames allowed mid-video (default 3).")
    parser.add_argument("--max-end-hold-sec", dest="max_end_hold_sec", type=float, default=END_HOLD_MAX_SEC, help="Max trailing static end-hold duration in seconds (default 1.4).")
    parser.add_argument("--max-end-hold-ratio", dest="max_end_hold_ratio", type=float, default=END_HOLD_MAX_RATIO, help="Max trailing static end-hold ratio of video duration (default 0.25).")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Emit JSON output to stdout.")

    args = parser.parse_args(argv)

    work_obj: Optional[Dict[str, Any]] = None
    if args.work_json:
        work_obj = json.loads(Path(args.work_json).read_text(encoding="utf-8"))

    report = inspect_export(
        mp4_path=args.mp4,
        expected_width=args.width,
        expected_height=args.height,
        expected_fps=args.fps,
        source_sample_path=args.source,
        source_t=args.source_t,
        export_t=args.export_t,
        work=work_obj,
        max_dead_frames=args.max_dead_frames,
        max_end_hold_sec=args.max_end_hold_sec,
        max_end_hold_ratio=args.max_end_hold_ratio,
    )

    transcript_report: Optional[Dict[str, Any]] = None
    if args.transcript_json:
        t_data = json.loads(Path(args.transcript_json).read_text(encoding="utf-8"))
        transcript_report = audit_transcript_quality(t_data)

    if args.as_json:
        payload: Dict[str, Any] = dict(report)
        if transcript_report is not None:
            payload["transcript_audit"] = transcript_report
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_format_human_report(report, transcript_report))

    overall_fail = (not report["passed"]) or (
        transcript_report is not None and transcript_report["status"] == "fail"
    )
    return 1 if overall_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
