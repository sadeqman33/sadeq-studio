"""Unit tests for Sadeq Studio Interactive Scene Inspector (`scene_inspector.py`)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import scene_inspector as si

ROOT = Path(__file__).resolve().parent
LIVE_DATA_DIR = Path(
    "/Users/sadeq002/.codex/.chatgpt-projects/g-p-69a0e1ec4ce0819197a54c1d82652cc8/majed-studio/data"
)


class TestSceneInspector(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write(self, rel: str, content: str) -> Path:
        target = self.data_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def test_discover_project_scenes_pairs_ai_spatial_and_ignores_remotion_bundle(self) -> None:
        media_dir = self.data_dir / "studio-media" / "ai_motion_spatial_v2"
        self._write(
            "studio-media/ai_motion_spatial_v2/ai_spatial_v2_60fps.html",
            """<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><title>AI Motion Masterclass v2 — Spatial 60fps</title></head>
<body><canvas id="c" width="1080" height="1920"></canvas>
<script type="module">const W = 1080; const H = 1920; const DURATION = 29.20; window.__setTime = (t) => {};</script>
</body></html>""",
        )
        self._write(
            "92493df82366/project.json",
            json.dumps(
                {
                    "id": "92493df82366",
                    "name": "الذكاء الاصطناعي — موشن الكانفاس اللانهائي v2",
                    "source": str(media_dir),
                    "active_work_id": "27bcd13ac328",
                    "video_works": [{"id": "27bcd13ac328", "title": "النسخة النهائية v2"}],
                    "exports": [{"work_id": "27bcd13ac328", "version": "v2ph", "duration": 29.2, "fps": 60.0}],
                },
                ensure_ascii=False,
            ),
        )
        # Another project scene + export composition + ignored remotion bundle + ignored studio-memory
        self._write(
            "abc12345/project.json",
            json.dumps(
                {
                    "id": "abc12345",
                    "name": "مشروع تجريبي",
                    "active_work_id": "work_main",
                    "exports": [{"work_id": "work_exp", "version": "20261230-01", "duration": 18.5, "fps": 30.0}],
                },
                ensure_ascii=False,
            ),
        )
        self._write(
            "abc12345/exports/20261230-01/composition/index.html",
            '<html><head><title>Composition Export</title></head><body><div id="stage" data-duration="18.5" data-fps="30"></div></body></html>',
        )
        self._write(
            "abc12345/exports/20261230-01/remotion/bundle/index.html",
            "<html><head><title>Ignored Remotion Bundle</title></head><body></body></html>",
        )
        self._write(
            "abc12345/.render-cache/remotion-bundle/index.html",
            "<html><head><title>Ignored Cache</title></head><body></body></html>",
        )
        self._write(
            "studio-memory/learned_tricks_catalog.html",
            "<html><head><title>Ignored Memory Catalog</title></head><body></body></html>",
        )
        self._write(
            "studio-media/unlinked_demo/demo_scene.html",
            "<html><head><title>Standalone Demo</title></head><body><script>const DURATION = 12.5;</script></body></html>",
        )

        scenes = si.discover_project_scenes(self.data_dir)
        rels = [s["rel_path"] for s in scenes]

        self.assertIn("studio-media/ai_motion_spatial_v2/ai_spatial_v2_60fps.html", rels)
        self.assertIn("studio-media/unlinked_demo/demo_scene.html", rels)
        self.assertIn("abc12345/exports/20261230-01/composition/index.html", rels)
        self.assertNotIn("abc12345/exports/20261230-01/remotion/bundle/index.html", rels)
        self.assertNotIn("abc12345/.render-cache/remotion-bundle/index.html", rels)
        self.assertNotIn("studio-memory/learned_tricks_catalog.html", rels)

        by_rel = {s["rel_path"]: s for s in scenes}
        ai_scene = by_rel["studio-media/ai_motion_spatial_v2/ai_spatial_v2_60fps.html"]
        self.assertEqual(ai_scene["project_id"], "92493df82366")
        self.assertEqual(ai_scene["work_id"], "27bcd13ac328")
        self.assertEqual(ai_scene["project_name"], "الذكاء الاصطناعي — موشن الكانفاس اللانهائي v2")
        self.assertAlmostEqual(ai_scene["duration"], 29.2, places=2)
        self.assertAlmostEqual(ai_scene["fps"], 60.0, places=2)
        self.assertEqual(ai_scene["title"], "AI Motion Masterclass v2 — Spatial 60fps")
        self.assertFalse(ai_scene["has_overrides"])

        exp_scene = by_rel["abc12345/exports/20261230-01/composition/index.html"]
        self.assertEqual(exp_scene["project_id"], "abc12345")
        self.assertEqual(exp_scene["work_id"], "work_exp")
        self.assertAlmostEqual(exp_scene["fps"], 30.0, places=2)

        # Filter by pid returns only matching project's scenes (including paired studio-media)
        filtered = si.discover_project_scenes(self.data_dir, pid="92493df82366")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["rel_path"], "studio-media/ai_motion_spatial_v2/ai_spatial_v2_60fps.html")

        # Once overrides are saved, has_overrides flips True
        si.save_scene_overrides(self.data_dir, "92493df82366", "27bcd13ac328", {"camera": {"panX": 15}})
        filtered_after = si.discover_project_scenes(self.data_dir, pid="92493df82366")
        self.assertTrue(filtered_after[0]["has_overrides"])

    def test_path_traversal_and_id_guards(self) -> None:
        valid_file = self._write("studio-media/safe/scene.html", "<html><body>ok</body></html>")
        resolved = si.resolve_scene_html_path(self.data_dir, "studio-media/safe/scene.html", must_exist=True)
        self.assertEqual(resolved, valid_file.resolve())

        bad_paths = [
            "",
            "   ",
            "../evil.html",
            "studio-media/../../etc/passwd.html",
            "/etc/passwd.html",
            "studio-media\\safe\\scene.html",
            "studio-media/safe/scene.html\x00.png",
            "studio-media/safe/project.json",
            "studio-media/safe/.env",
        ]
        for bad in bad_paths:
            with self.subTest(bad_path=bad):
                with self.assertRaises(ValueError):
                    si.resolve_scene_html_path(self.data_dir, bad)

        # Symlink escaping data_dir must also be blocked
        with tempfile.TemporaryDirectory() as outside_tmp:
            outside_html = Path(outside_tmp) / "outside.html"
            outside_html.write_text("<html><body>outside</body></html>", encoding="utf-8")
            link_path = self.data_dir / "studio-media" / "escape.html"
            link_path.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(outside_html, link_path)
            with self.assertRaises(ValueError):
                si.resolve_scene_html_path(self.data_dir, "studio-media/escape.html")

        bad_ids = ["", "../etc", "a/b", "a..b", "bad id", "x.json", "a" * 65, "valid\n", "pid\\sub"]
        for bad_id in bad_ids:
            with self.subTest(bad_id=bad_id):
                with self.assertRaises(ValueError):
                    si.load_scene_overrides(self.data_dir, bad_id, "work_1")
                with self.assertRaises(ValueError):
                    si.save_scene_overrides(self.data_dir, "proj_1", bad_id, {})
                with self.assertRaises(ValueError):
                    si.discover_project_scenes(self.data_dir, pid=bad_id)

    def test_load_save_overrides_roundtrip_and_validation(self) -> None:
        default_ov = si.load_scene_overrides(self.data_dir, "92493df82366", "27bcd13ac328")
        self.assertEqual(default_ov["schema"], "sadeq.scene_overrides.v1")
        self.assertEqual(default_ov["project_id"], "92493df82366")
        self.assertEqual(default_ov["work_id"], "27bcd13ac328")
        self.assertEqual(default_ov["camera"], {"zoomOffset": 0.0, "panX": 0.0, "panY": 0.0, "rollDeg": 0.0})
        self.assertEqual(default_ov["nodes"], {})
        self.assertTrue(default_ov["updated_at"].endswith("Z"))

        payload = {
            "camera": {"zoomOffset": 0.15, "panX": -42.5, "panY": 88.0, "rollDeg": -2.5},
            "nodes": {
                "title_s1": {
                    "label": "العنوان الافتتاحي",
                    "dx": 24.0,
                    "dy": -120.5,
                    "scale": 1.25,
                    "rotDeg": -4.0,
                    "text": "هذا الموشن كلّه بالذكاء الاصطناعي",
                    "color": "#FF7A45",
                    "visible": True,
                },
                "hidden_badge": {
                    "label": "شارة مخفية",
                    "dx": 0,
                    "dy": 0,
                    "scale": 1.0,
                    "rotDeg": 0,
                    "text": None,
                    "color": None,
                    "visible": False,
                },
            },
        }
        saved = si.save_scene_overrides(self.data_dir, "92493df82366", "27bcd13ac328", payload)
        expected_file = self.data_dir / "92493df82366" / "scene_overrides_27bcd13ac328.json"
        self.assertTrue(expected_file.is_file())
        raw_text = expected_file.read_text(encoding="utf-8")
        self.assertIn("هذا الموشن كلّه بالذكاء الاصطناعي", raw_text)

        reloaded = si.load_scene_overrides(self.data_dir, "92493df82366", "27bcd13ac328")
        self.assertEqual(reloaded, saved)
        self.assertEqual(reloaded["camera"]["panX"], -42.5)
        self.assertEqual(reloaded["nodes"]["title_s1"]["color"], "#FF7A45")
        self.assertIsNone(reloaded["nodes"]["hidden_badge"]["text"])
        self.assertIsNone(reloaded["nodes"]["hidden_badge"]["color"])
        self.assertFalse(reloaded["nodes"]["hidden_badge"]["visible"])

        # Reject invalid payloads
        with self.assertRaises(ValueError):
            si.save_scene_overrides(self.data_dir, "92493df82366", "27bcd13ac328", {"camera": {"panX": float("nan")}})
        with self.assertRaises(ValueError):
            si.save_scene_overrides(self.data_dir, "92493df82366", "27bcd13ac328", {"camera": {"panX": True}})
        with self.assertRaises(ValueError):
            si.save_scene_overrides(self.data_dir, "92493df82366", "27bcd13ac328", {"nodes": "not-a-dict"})

    def test_inject_inspector_bridge_html_preserves_scripts_and_injects_base_and_overrides(self) -> None:
        src_html = """<!doctype html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8">
  <title>Test Spatial Scene</title>
  <script src="/studio/ae_motion_kit.js"></script>
</head>
<body>
  <canvas id="c" width="1080" height="1920"></canvas>
  <script type="module">
    const DURATION = 14.5;
    window.__setTime = (t) => { window.__lastT = t; };
  </script>
</body>
</html>"""
        overrides = {
            "schema": "sadeq.scene_overrides.v1",
            "project_id": "92493df82366",
            "work_id": "27bcd13ac328",
            "camera": {"zoomOffset": 0.1, "panX": 12.0, "panY": -8.0, "rollDeg": 1.5},
            "nodes": {
                "n1": {
                    "label": "عنوان",
                    "dx": 5.0,
                    "dy": -10.0,
                    "scale": 1.1,
                    "rotDeg": 0.0,
                    "text": "نص آمن </script><!--xss-->",
                    "color": "#22F28A",
                    "visible": True,
                }
            },
        }
        injected = si.inject_inspector_bridge_html(
            src_html,
            overrides,
            base_href="/api/scene-inspector/asset/studio-media/ai_motion_spatial_v2/",
        )
        # Base tag inserted inside <head>
        head_idx = injected.index("<head>")
        base_idx = injected.index('<base href="/api/scene-inspector/asset/studio-media/ai_motion_spatial_v2/">')
        head_end_idx = injected.index("</head>")
        self.assertTrue(head_idx < base_idx < head_end_idx)

        # Existing scripts preserved intact
        self.assertIn('<script src="/studio/ae_motion_kit.js"></script>', injected)
        self.assertIn("const DURATION = 14.5;", injected)
        self.assertIn("window.__setTime = (t) => { window.__lastT = t; };", injected)

        # Bridge script placed right before </body> and exposes overrides + message commands
        bridge_idx = injected.index('<script id="sadeq-inspector-bridge">')
        body_end_idx = injected.index("</body>")
        self.assertTrue(bridge_idx < body_end_idx)
        self.assertIn("window.__SADEQ_OVERRIDES", injected)
        self.assertIn("setTime", injected)
        self.assertIn("setOverrides", injected)
        self.assertIn("getMeta", injected)
        self.assertNotIn("نص آمن </script>", injected)
        self.assertIn(r"<\/script>", injected)

        # Without base_href, no <base> tag is added
        no_base = si.inject_inspector_bridge_html(src_html, overrides)
        self.assertNotIn("<base ", no_base)

    def test_live_data_dir_discovery_when_available(self) -> None:
        if not (LIVE_DATA_DIR / "studio-media" / "ai_motion_spatial_v2" / "ai_spatial_v2_60fps.html").is_file():
            self.skipTest("Live DATA_DIR scene not present on this machine")
        scenes = si.discover_project_scenes(LIVE_DATA_DIR)
        match = next(
            (s for s in scenes if s["rel_path"] == "studio-media/ai_motion_spatial_v2/ai_spatial_v2_60fps.html"),
            None,
        )
        self.assertIsNotNone(match)
        self.assertEqual(match["project_id"], "92493df82366")
        self.assertEqual(match["work_id"], "27bcd13ac328")
        self.assertAlmostEqual(match["duration"], 29.2, places=1)
        self.assertAlmostEqual(match["fps"], 60.0, places=1)

    def test_frontend_files_present_and_syntax_valid(self) -> None:
        html_text = (ROOT / "scene_inspector.html").read_text(encoding="utf-8")
        css_text = (ROOT / "scene_inspector.css").read_text(encoding="utf-8")
        js_text = (ROOT / "scene_inspector.js").read_text(encoding="utf-8")

        self.assertIn('dir="rtl"', html_text)
        self.assertIn('href="/hub"', html_text)
        self.assertIn('href="/styles"', html_text)
        self.assertIn("حفظ التعديلات فوراً", html_text)
        self.assertIn("رندر مسودة سريع", html_text)
        self.assertIn("#0b0e14", css_text)
        self.assertIn("#FF7A45", css_text)
        self.assertIn("#22F28A", css_text)
        self.assertIn("/api/scene-inspector/scenes", js_text)
        self.assertIn("/api/scene-inspector/render-html", js_text)
        self.assertIn("/api/scene-overrides", js_text)
        self.assertIn("/api/scene-preview-render", js_text)

        if shutil.which("node"):
            check = subprocess.run(
                ["node", "--check", str(ROOT / "scene_inspector.js")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(check.returncode, 0, msg=check.stderr)


if __name__ == "__main__":
    unittest.main()
