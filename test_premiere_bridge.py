#!/usr/bin/env python3
"""Unit test suite for premiere_bridge.py (Sadeq Studio v0.29.0)."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
import unittest
import urllib.parse
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

from premiere_bridge import AE_CURVES, _db_to_linear, _path_to_fcp7_url, export_premiere_bundle


def _write_silent_wav(path: Path, duration_sec: float = 0.5, sr: int = 48000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    nframes = int(round(duration_sec * sr))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x00\x00\x00\x00" * nframes)


def _seed_project(
    root: Path,
    pid: str = "abc123def456",
    *,
    fps: int = 60,
    ratio: str = "9:16",
    resolution: str = "1080",
    extra_project: dict | None = None,
) -> tuple[Path, Path]:
    pdir = root / pid
    pdir.mkdir(parents=True, exist_ok=True)
    media_dir = root / "source_footage" / "فديوات صفحه جديد "
    media_dir.mkdir(parents=True, exist_ok=True)
    v1_path = media_dir / "فيديو عربي (نسخة 1).mp4"
    broll_path = media_dir / "بي رول 3D.mp4"
    vo_path = media_dir / "صوت عراقي نقي.wav"
    music_path = media_dir / "موسيقى هادئة & خلفية.mp3"
    sfx1_path = media_dir / "ضربة انتقال 1.wav"
    sfx2_path = media_dir / "نقرة فولي 2.wav"

    v1_path.write_bytes(b"fake-video-read-only")
    broll_path.write_bytes(b"fake-broll-read-only")
    _write_silent_wav(vo_path, duration_sec=3.0)
    music_path.write_bytes(b"fake-music-read-only")
    _write_silent_wav(sfx1_path, duration_sec=0.6)
    _write_silent_wav(sfx2_path, duration_sec=0.5)

    project = {
        "id": pid,
        "name": "حملة صادق ستوديو 3D",
        "ratio": ratio,
        "active_work_id": "111122223333",
        "video_works": [{"id": "111122223333", "title": "نسخة الماستر — AI 60fps"}],
        "export_settings": {"resolution": resolution, "fps": fps},
        "exports": [{"work_id": "111122223333", "version": "20261230-v1", "fps": fps}],
        "assets": [
            {"id": "a_main", "name": v1_path.name, "path": str(v1_path), "duration": 10.0, "fps": fps},
            {"id": "a_broll", "name": broll_path.name, "path": str(broll_path), "duration": 5.0, "fps": fps},
        ],
        "voiceover_assets": [
            {"id": "vo_1", "name": vo_path.name, "path": str(vo_path), "duration": 3.0, "kind": "voiceover"},
        ],
        "timeline": [
            {"id": "c1", "asset": "a_main", "start": 0.0, "end": 1.5, "mute": True},
            {"id": "c2", "asset": "a_main", "start": 2.0, "end": 4.75, "mute": True},
        ],
        "v2_clips": [
            {"id": "ov1", "asset": "a_broll", "at": 1.0, "start": 0.5, "end": 2.0, "duration": 1.5, "mode": "cutaway"},
        ],
        "layers": [
            {
                "id": "l1", "type": "text", "name": "العنوان الرئيسي",
                "start": 0.5, "end": 2.25, "x": 50.0, "y": 78.0,
                "font": "29LT Bukra", "fontSize": 56.0, "fontWeight": 800,
                "color": "#FF7A45", "dir": "rtl", "motion": "pop",
                "text": "الموشن هذا انبنى بالذكاء الاصطناعي",
                "bidiText": "الموشن هذا انبنى بالذكاء الاصطناعي",
            },
            {
                "id": "l2", "type": "text", "name": "الجملة الثانية",
                "start": 2.5, "end": 4.0, "x": 50.0, "y": 72.0,
                "font": "Hacen Beirut", "fontSize": 48.0, "fontWeight": 700,
                "color": "#FFFFFF", "dir": "rtl", "motion": "blur",
                "text": "جودة سينمائية بدقائق",
            },
        ],
        "audio_tracks": {
            "voiceover": {"enabled": True, "asset": "vo_1", "offset": 0.25, "volumeDb": 0.0},
            "music": {"enabled": True, "path": str(music_path), "volume_db": -18.0, "duck_db": -10.0, "fade_in": 0.4, "fade_out": 0.8},
            "sfx": [
                {"id": "s1", "preset": "whoosh_clean", "path": str(sfx1_path), "at": 1.0, "duration": 0.6, "volumeDb": -6.0},
                {"id": "s2", "preset": "click_ui", "path": str(sfx2_path), "at": 1.25, "duration": 0.5, "volumeDb": -12.0},
                {"id": "s3", "preset": "impact_hit", "path": str(sfx1_path), "at": 2.0, "duration": 0.4, "volumeDb": -20.0},
            ],
        },
    }
    if extra_project:
        project.update(extra_project)
    (pdir / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    return pdir, media_dir


class PremiereBridgeTests(unittest.TestCase):
    def test_fcp7_xml_schema_elementtree_and_tracks_60fps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdir, media_dir = _seed_project(root, fps=60, ratio="9:16")
            before_source_files = sorted(p.name for p in media_dir.iterdir())

            res = export_premiere_bundle(root, "abc123def456")

            # Summary dict contract
            for key in ("ok", "bundle_dir", "xml_path", "jsx_path", "manifest_path",
                        "tracks_summary", "clips_count", "sfx_count", "layers_count", "fps", "width", "height"):
                self.assertIn(key, res)
            self.assertTrue(res["ok"])
            self.assertEqual(res["fps"], 60)
            self.assertEqual((res["width"], res["height"]), (1080, 1920))
            self.assertEqual(res["sfx_count"], 3)
            self.assertEqual(res["layers_count"], 2)

            # Bundle strictly under <data_dir>/<pid>/exports/<version>-premiere/
            bundle_dir = Path(res["bundle_dir"]).resolve()
            exports_dir = (pdir / "exports").resolve()
            bundle_dir.relative_to(exports_dir)
            self.assertTrue(bundle_dir.name.endswith("-premiere"))

            # Source media strictly untouched (read-only invariant)
            self.assertEqual(sorted(p.name for p in media_dir.iterdir()), before_source_files)

            # Raw XML header & DOCTYPE + ElementTree parsing
            xml_text = Path(res["xml_path"]).read_text(encoding="utf-8")
            self.assertTrue(xml_text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n'))
            tree = ET.fromstring(xml_text)
            self.assertEqual(tree.tag, "xmeml")
            self.assertEqual(tree.attrib.get("version"), "4")

            seq = tree.find("sequence")
            self.assertIsNotNone(seq)
            self.assertEqual(seq.findtext("rate/timebase"), "60")
            self.assertEqual(seq.findtext("rate/ntsc"), "FALSE")
            self.assertEqual(seq.findtext("media/video/format/samplecharacteristics/width"), "1080")
            self.assertEqual(seq.findtext("media/video/format/samplecharacteristics/height"), "1920")

            # Exact 60fps frame math on V1_Base:
            # c1: 0.0-1.5s => start=0, end=90, in=0, out=90
            # c2: 2.0-4.75s (dur 2.75s = 165f) => start=90, end=255, in=120, out=285
            v1_track = seq.find("media/video/track[@id='V1_Base']")
            self.assertIsNotNone(v1_track)
            v1_clips = v1_track.findall("clipitem")
            self.assertEqual(len(v1_clips), 2)
            self.assertEqual((v1_clips[0].findtext("start"), v1_clips[0].findtext("end"), v1_clips[0].findtext("in"), v1_clips[0].findtext("out")),
                             ("0", "90", "0", "90"))
            self.assertEqual((v1_clips[1].findtext("start"), v1_clips[1].findtext("end"), v1_clips[1].findtext("in"), v1_clips[1].findtext("out")),
                             ("90", "255", "120", "285"))

            # V3_Overlays at 1.0s dur 1.5s => 60..150, source in=30..120
            v3_clips = seq.findall("media/video/track[@id='V3_Overlays']/clipitem")
            self.assertEqual(len(v3_clips), 1)
            self.assertEqual((v3_clips[0].findtext("start"), v3_clips[0].findtext("end"), v3_clips[0].findtext("in"), v3_clips[0].findtext("out")),
                             ("60", "150", "30", "120"))

            # V4_Arabic_Titles generator items & sequence markers
            v4_gens = seq.findall("media/video/track[@id='V4_Arabic_Titles']/generatoritem")
            self.assertEqual(len(v4_gens), 2)
            self.assertEqual((v4_gens[0].findtext("start"), v4_gens[0].findtext("end")), ("30", "135"))
            params0 = {p.findtext("parameterid"): p.findtext("value") for p in v4_gens[0].findall("effect/parameter")}
            self.assertEqual(params0["str"], "الموشن هذا انبنى بالذكاء الاصطناعي")
            self.assertEqual(params0["fontname"], "29LT Bukra")
            self.assertEqual(params0["rtl"], "TRUE")

            markers = seq.findall("marker")
            self.assertEqual(len(markers), 2)
            self.assertEqual((markers[0].findtext("in"), markers[0].findtext("out")), ("30", "135"))
            self.assertIn("RTL=True", markers[0].findtext("comment") or "")
            self.assertIn("aeSnappy", markers[0].findtext("comment") or "")
            self.assertIn("aeSilk", markers[1].findtext("comment") or "")

            # Audio Basic Levels filter checks
            a2_clip = seq.find("media/audio/track[@id='A2_Music_Bed']/clipitem")
            self.assertIsNotNone(a2_clip)
            self.assertEqual(a2_clip.findtext("filter/effect/effectid"), "audiolevels")
            self.assertEqual(a2_clip.findtext("filter/effect/name"), "Basic Levels")
            level_val = float(a2_clip.findtext("filter/effect/parameter/value"))
            self.assertAlmostEqual(level_val, _db_to_linear(-18.0), places=5)

            # Dialogue WAV staged inside bundle stems/
            a1_url = seq.findtext("media/audio/track[@id='A1_Dialogue_VO']/clipitem/file/pathurl") or ""
            self.assertIn("/stems/", a1_url)
            self.assertTrue((bundle_dir / "stems" / "صوت عراقي نقي.wav").is_file())

    def test_exact_frame_math_30fps_and_16x9_4k(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_project(root, fps=30, ratio="16:9", resolution="4k")
            res = export_premiere_bundle(root, "abc123def456")

            self.assertEqual(res["fps"], 30)
            self.assertEqual((res["width"], res["height"]), (3840, 2160))

            seq = ET.parse(res["xml_path"]).getroot().find("sequence")
            self.assertEqual(seq.findtext("rate/timebase"), "30")
            self.assertEqual(seq.findtext("rate/ntsc"), "FALSE")
            self.assertEqual(seq.findtext("media/video/format/samplecharacteristics/width"), "3840")
            self.assertEqual(seq.findtext("media/video/format/samplecharacteristics/height"), "2160")

            # At 30fps: c1 0.0-1.5s => 0..45; c2 2.0-4.75s (60..142 = 82f) => 45..127
            v1_clips = seq.findall("media/video/track[@id='V1_Base']/clipitem")
            self.assertEqual((v1_clips[0].findtext("start"), v1_clips[0].findtext("end")), ("0", "45"))
            self.assertEqual((v1_clips[1].findtext("start"), v1_clips[1].findtext("end")), ("45", "127"))

            # Title 1: 0.5-2.25s at 30fps => 15..68
            markers = seq.findall("marker")
            self.assertEqual((markers[0].findtext("in"), markers[0].findtext("out")), ("15", "68"))

    def test_overlapping_foley_auto_lane_routing_zero_collisions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sfx_dir = root / "sfx_src"
            sfx_dir.mkdir()
            wavs = [sfx_dir / f"hit_{i}.wav" for i in range(4)]
            for w in wavs:
                _write_silent_wav(w, duration_sec=0.5)

            _seed_project(root, fps=60, extra_project={
                "audio_tracks": {
                    "sfx": [
                        # 3 overlapping cues around 1.0s + 1 later cue that should reuse A3
                        {"id": "f1", "preset": "whoosh_a", "path": str(wavs[0]), "at": 1.0, "duration": 0.6, "volumeDb": -6.0},
                        {"id": "f2", "preset": "pop_b", "path": str(wavs[1]), "at": 1.1, "duration": 0.5, "volumeDb": -10.0},
                        {"id": "f3", "preset": "thud_c", "path": str(wavs[2]), "at": 1.2, "duration": 0.4, "volumeDb": -14.0},
                        {"id": "f4", "preset": "chime_d", "path": str(wavs[3]), "at": 1.6, "duration": 0.3, "volumeDb": -20.0},
                    ],
                },
            })
            res = export_premiere_bundle(root, "abc123def456")
            self.assertEqual(res["sfx_count"], 4)
            self.assertIn("A3_SFX_Foley", res["tracks_summary"])
            self.assertIn("A4_SFX_Foley_2", res["tracks_summary"])
            self.assertIn("A5_SFX_Foley_3", res["tracks_summary"])
            self.assertEqual(res["tracks_summary"]["A3_SFX_Foley"]["clips"], 2)  # f1 + f4 reused lane
            self.assertEqual(res["tracks_summary"]["A4_SFX_Foley_2"]["clips"], 1)  # f2
            self.assertEqual(res["tracks_summary"]["A5_SFX_Foley_3"]["clips"], 1)  # f3

            seq = ET.parse(res["xml_path"]).getroot().find("sequence")
            for tname in ("A3_SFX_Foley", "A4_SFX_Foley_2", "A5_SFX_Foley_3"):
                trk = seq.find(f"media/audio/track[@id='{tname}']")
                self.assertIsNotNone(trk)
                clips = trk.findall("clipitem")
                prev_end = -1
                for ci in clips:
                    st, en = int(ci.findtext("start")), int(ci.findtext("end"))
                    self.assertGreater(en, st)
                    self.assertGreaterEqual(st, prev_end, f"Collision on {tname}: {st} < {prev_end}")
                    prev_end = en
                    # Every discrete Foley cue must have Basic Levels dB gain filter
                    self.assertEqual(ci.findtext("filter/effect/effectid"), "audiolevels")
                    lv = float(ci.findtext("filter/effect/parameter/value"))
                    self.assertGreater(lv, 0.0)
                    self.assertLessEqual(lv, 1.0)

            # Verify -6 dB ≈ 0.501187 and -20 dB == 0.100000 on A3_SFX_Foley
            a3_clips = seq.findall("media/audio/track[@id='A3_SFX_Foley']/clipitem")
            self.assertAlmostEqual(float(a3_clips[0].findtext("filter/effect/parameter/value")), math.pow(10, -6.0 / 20.0), places=5)
            self.assertAlmostEqual(float(a3_clips[1].findtext("filter/effect/parameter/value")), 0.1, places=5)

    def test_url_percent_encoding_arabic_and_spaces(self) -> None:
        raw_path = "/Users/sadeq/فديوات صفحه جديد /فيديو عربي (نسخة 1) & #2.mp4"
        encoded = _path_to_fcp7_url(raw_path)
        self.assertTrue(encoded.startswith("file://localhost/"))
        self.assertNotIn(" ", encoded)
        self.assertNotIn("#", encoded)
        self.assertNotIn("&", encoded)
        self.assertTrue(encoded.isascii())
        decoded = urllib.parse.unquote(encoded.removeprefix("file://localhost"))
        self.assertEqual(decoded, raw_path)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_project(root, fps=60)
            res = export_premiere_bundle(root, "abc123def456")
            seq = ET.parse(res["xml_path"]).getroot().find("sequence")
            urls = [el.text for el in seq.findall(".//pathurl") if el.text]
            self.assertGreaterEqual(len(urls), 4)
            for u in urls:
                self.assertTrue(u.startswith("file://localhost/"), f"Bad URL: {u}")
                self.assertTrue(u.isascii(), f"Non-ASCII left unencoded in pathurl: {u}")
                self.assertNotIn(" ", u, f"Space left unencoded in pathurl: {u}")
                unquoted = urllib.parse.unquote(u.removeprefix("file://localhost"))
                self.assertTrue(unquoted.startswith("/"))

    def test_extendscript_jsx_and_sadeq_flow_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_project(root, fps=60)
            res = export_premiere_bundle(root, "abc123def456")

            # Verify ExtendScript (.jsx)
            jsx = Path(res["jsx_path"]).read_text(encoding="utf-8")
            self.assertIn("Sadeq Studio — نسخة الماستر — AI 60fps", jsx)
            self.assertIn("root.createBin(binName)", jsx)
            self.assertIn("app.project.importFiles(importPaths", jsx)
            self.assertIn("seq.markers.createMarker", jsx)
            self.assertIn("setColorByIndex", jsx)
            self.assertIn("الموشن هذا انبنى بالذكاء الاصطناعي", jsx)
            self.assertIn("SFX: whoosh_clean", jsx)
            # Strictly ES3-compatible (no const/let/=>)
            self.assertNotRegex(jsx, r"\b(const|let)\b|=>")

            # Verify sadeq_flow_manifest.json
            manifest = json.loads(Path(res["manifest_path"]).read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema"], "sadeq.premiere.bridge.v1")
            self.assertEqual(manifest["plugin"], "sadeq-premiere-director")
            self.assertEqual(manifest["plugin_name_ar"], "صادق فلو")
            self.assertTrue(manifest["source_media_read_only"])
            self.assertEqual(manifest["sequence"]["fps"], 60)
            self.assertEqual(manifest["sequence"]["timebase"], 60)
            self.assertFalse(manifest["sequence"]["ntsc"])

            # Verify stems & tracks
            self.assertEqual(len(manifest["stems"]["base_video"]), 2)
            self.assertEqual(len(manifest["stems"]["overlays"]), 1)
            self.assertIsNotNone(manifest["stems"]["dialogue_vo"])
            self.assertIsNotNone(manifest["stems"]["music_bed"])
            self.assertEqual(len(manifest["stems"]["sfx_foley"]), 3)
            self.assertIn("V4_Arabic_Titles", manifest["tracks"])
            self.assertIn("A4_SFX_Foley_2", manifest["tracks"])

            # Verify Arabic RTL title metadata + AE easing presets
            titles = manifest["arabic_titles"]
            self.assertEqual(len(titles), 2)
            self.assertTrue(titles[0]["rtl"])
            self.assertEqual(titles[0]["ae_easing_preset"], "aeSnappy")
            self.assertEqual(titles[0]["ae_easing_curve"], AE_CURVES["aeSnappy"])
            self.assertEqual(titles[1]["ae_easing_preset"], "aeSilk")
            self.assertEqual(titles[1]["ae_easing_curve"], AE_CURVES["aeSilk"])

            # Iraqi Arabic import instructions
            inst = manifest["import_instructions_ar"]
            self.assertIsInstance(inst, list)
            self.assertGreaterEqual(len(inst), 3)
            self.assertTrue(any("صادق فلو" in line for line in inst))

    def test_prores_4444_alpha_conversion_from_png_sequence(self) -> None:
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("PIL not installed")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_project(root, fps=30)
            png_dir = root / "cutout_rgba_frames"
            png_dir.mkdir()
            for i in range(4):
                img = Image.new("RGBA", (64, 64), (255, 120, 60, 0))
                for y in range(16, 48):
                    for x in range(16, 48):
                        img.putpixel((x, y), (255, 120, 60, 220))
                img.save(png_dir / f"frame_{i:04d}.png")

            before_pngs = sorted(p.name for p in png_dir.iterdir())
            res = export_premiere_bundle(
                root, "abc123def456",
                render_prores_alpha=True,
                extra_stems={"cutout_alpha": str(png_dir)},
            )
            alpha_mov = Path(res["bundle_dir"]) / "stems" / "subject_alpha_4444.mov"
            self.assertTrue(alpha_mov.is_file(), "Expected ProRes 4444 MOV in bundle stems/")
            self.assertGreater(alpha_mov.stat().st_size, 0)
            # Source PNG folder untouched
            self.assertEqual(sorted(p.name for p in png_dir.iterdir()), before_pngs)

            # Verify V2_Subject_Alpha points to subject_alpha_4444.mov
            seq = ET.parse(res["xml_path"]).getroot().find("sequence")
            v2_url = seq.findtext("media/video/track[@id='V2_Subject_Alpha']/clipitem/file/pathurl") or ""
            self.assertTrue(v2_url.endswith("/stems/subject_alpha_4444.mov"))
            manifest = json.loads(Path(res["manifest_path"]).read_text(encoding="utf-8"))
            self.assertTrue(manifest["stems"]["cutout_alpha"]["prores_4444"])

            # Verify pixel format & codec with ffprobe if present
            if shutil.which("ffprobe"):
                probe = subprocess.run(
                    ["ffprobe", "-v", "error", "-select_streams", "v:0",
                     "-show_entries", "stream=codec_name,profile,pix_fmt", "-of", "csv=p=0", str(alpha_mov)],
                    capture_output=True, text=True, check=True,
                )
                self.assertIn("prores", probe.stdout)
                self.assertIn("4444", probe.stdout)
                self.assertIn("yuva444p", probe.stdout)

    def test_work_selection_and_path_traversal_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdir, _ = _seed_project(root, fps=60)
            alt_wid = "999988887777"
            alt_dir = pdir / "works" / alt_wid
            alt_dir.mkdir(parents=True)
            alt_edit = {
                "export_settings": {"resolution": "1080", "fps": 30},
                "ratio": "16:9",
                "timeline": [{"id": "alt_c1", "asset": "a_main", "start": 1.0, "end": 3.0, "mute": False}],
                "layers": [{"id": "alt_l1", "type": "text", "start": 0.0, "end": 1.5, "text": "نسخة بديلة", "dir": "rtl"}],
                "audio_tracks": {"sfx": []},
            }
            (alt_dir / "edit.json").write_text(json.dumps(alt_edit, ensure_ascii=False), encoding="utf-8")

            res = export_premiere_bundle(root, "abc123def456", wid=alt_wid)
            self.assertEqual(res["fps"], 30)
            self.assertEqual((res["width"], res["height"]), (1920, 1080))
            self.assertEqual(res["layers_count"], 1)
            self.assertEqual(res["tracks_summary"]["A1_Dialogue_VO"]["clips"], 1)  # fallback unmuted V1 audio

            # Path traversal must fail safely
            with self.assertRaises(ValueError):
                export_premiere_bundle(root, "../escape")
            with self.assertRaises(ValueError):
                export_premiere_bundle(root, "abc123def456", wid="../evil")


if __name__ == "__main__":
    unittest.main()
