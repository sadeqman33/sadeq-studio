#!/usr/bin/env python3
"""End-to-end verification tests for Sadeq Studio v0.23.0 upgrades:
1. Review-to-LEARNINGS.md automatic project memory persistence & deduplication.
2. Deterministic Anti-AI-Slop craft linter inside validate_edit_spec / compile_edit_spec.
3. Original Arabic-RTL chatMessage & dataChart structured cards (schema, compiler, Chromium sprite bake).
4. Adaptive high-FPS frame window extraction & safe HTTP serving in motion_parity.py / server.py.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import motion_parity as mp
import project_memory as pm
import server
import style_compiler as sc
import timeline_v2 as tv2
import typography


def _ffmpeg_bin() -> str:
    return shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"


def _make_short_mp4(path: Path, dur: float = 4.0) -> Path:
    cmd = [
        _ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"color=c=0x16181f:s=270x480:r=30:d={dur:.2f}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur:.2f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(res.stderr)
    return path


class AntiAiSlopAndNewCardsUnitTests(unittest.TestCase):
    def test_anti_ai_slop_clean_spec_scores_100_polished(self) -> None:
        spec = {
            "schema_version": sc.EDIT_SPEC_VERSION,
            "style_pack": "studio-wall-depth",
            "aspect": "9:16",
            "clips": [{"id": "c1", "asset": "a1", "start": 0.0, "end": 12.0}],
            "captions": {"enabled": True, "source": "aligned_transcript", "y": 63},
            "beats": [
                {"id": "b_hook", "macro": "depth_hook_title", "at": 0.2, "duration": 2.2, "headline": "سر المونتاج السريع"},
                {
                    "id": "b_chat",
                    "macro": "chat_message",
                    "at": 3.0,
                    "duration": 3.2,
                    "header": "سادق ستوديو",
                    "messages": [
                        {"sender": "them", "text": "شكد مدة التصدير؟", "time": "09:40"},
                        {"sender": "me", "text": "أقل من 15 ثانية بدقة 4K", "time": "09:41", "status": "read"},
                    ],
                },
                {
                    "id": "b_chart",
                    "macro": "data_chart",
                    "at": 7.5,
                    "duration": 3.2,
                    "kicker": "مقارنة الأداء",
                    "title": "نسبة إكمال المشاهدة",
                    "bars": [
                        {"label": "تقليدي", "value": 28, "unit": "%"},
                        {"label": "ستايل سادق", "value": 84, "unit": "%", "highlight": True},
                    ],
                },
            ],
        }
        res = sc.validate_edit_spec(spec)
        self.assertTrue(res["ok"])
        self.assertEqual(res["craft_score"], 100)
        self.assertEqual(res["craft_grade"], "polished")
        self.assertEqual(res["slop_warnings"], [])

    def test_anti_ai_slop_catches_neon_low_contrast_bloat_robotic_glass_and_overload(self) -> None:
        spec = {
            "schema_version": sc.EDIT_SPEC_VERSION,
            "style_pack": "glass-clarity",
            "aspect": "9:16",
            "clips": [{"id": "c1", "asset": "a1", "start": 0.0, "end": 8.0}],
            "beats": [
                {
                    "id": "b1",
                    "macro": "depth_hook_title",
                    "at": 0.1,
                    "duration": 2.0,
                    "headline": "هذا عنوان طويل جداً فيه كلمات كثيرة ومملة للموبايل",
                    "color": "#8B5CF6",
                },
                {
                    "id": "b2",
                    "macro": "glass_stat_card",
                    "at": 1.0,
                    "duration": 1.5,
                    "value": "+40%",
                    "label": "نمو",
                    "color": "#555555",
                    "background": "#444444",
                    "motion": "plain",
                    "spring": "none",
                },
                {"id": "b3", "macro": "glass_stat_card", "at": 2.5, "duration": 1.5, "value": "2x", "label": "سرعة"},
                {"id": "b4", "macro": "glass_stat_card", "at": 4.0, "duration": 1.5, "value": "99%", "label": "دقة"},
                {"id": "b5", "macro": "glass_stat_card", "at": 5.5, "duration": 1.5, "value": "4K", "label": "جودة"},
                {"id": "b6", "macro": "editorial_callout", "at": 6.5, "duration": 1.2, "title": "ميزة خامسة"},
            ],
        }
        res = sc.validate_edit_spec(spec)
        self.assertTrue(res["ok"])  # Advisory craft linter never breaks valid schema
        self.assertEqual(res["craft_grade"], "slop_risk")
        self.assertLess(res["craft_score"], 50)
        codes = {w["code"] for w in res["slop_warnings"]}
        self.assertIn("anti_ai_slop_neon_palette", codes)
        self.assertIn("anti_ai_slop_low_contrast", codes)
        self.assertIn("anti_ai_slop_copy_bloat", codes)
        self.assertIn("anti_ai_slop_robotic_motion", codes)
        self.assertIn("anti_ai_slop_card_overload", codes)
        self.assertIn("anti_ai_slop_glass_overuse", codes)

    def test_compile_chat_message_and_data_chart_and_chromium_bake(self) -> None:
        spec = {
            "schema_version": sc.EDIT_SPEC_VERSION,
            "style_pack": "editorial-spotlight",
            "aspect": "9:16",
            "clips": [{"id": "c1", "asset": "a1", "start": 0.0, "end": 10.0}],
            "captions": {"enabled": False, "source": "none"},
            "beats": [
                {
                    "id": "b_chat",
                    "macro": "chat_message",
                    "at": 0.5,
                    "duration": 3.0,
                    "header": "استشارة سادق",
                    "subtitle": "متصل الآن",
                    "messages": [
                        {"sender": "them", "text": "هل يدعم 4K 60fps؟", "time": "10:12"},
                        {"sender": "me", "text": "أكيد وبسرعة +3x على Apple Silicon", "time": "10:13", "status": "read"},
                    ],
                },
                {
                    "id": "b_chart",
                    "macro": "data_chart",
                    "at": 5.0,
                    "duration": 3.5,
                    "kicker": "بيانات حقيقية",
                    "title": "تطور الاحتفاظ بالمشاهد",
                    "bars": [
                        {"label": "بدون هوك", "value": 22, "unit": "%"},
                        {"label": "هوك + SFX", "value": 79, "unit": "%"},
                    ],
                },
            ],
        }
        compiled = sc.compile_edit_spec(spec)
        self.assertEqual(compiled["craft_grade"], "polished")
        by_type = {l["type"]: l for l in compiled["layers"]}
        self.assertIn("chatMessage", by_type)
        self.assertIn("dataChart", by_type)

        chat_l = by_type["chatMessage"]
        self.assertEqual(len(chat_l["messages"]), 2)
        self.assertIn('<bdi dir="ltr">', chat_l["messages"][0]["bidiText"])

        chart_l = by_type["dataChart"]
        self.assertEqual(chart_l["maxValue"], 100.0)  # Percentage chart auto-scales to 100%
        self.assertTrue(chart_l["bars"][1]["highlight"])  # Peak bar auto-highlighted

        # Real Chromium HarfBuzz sprite bake verification
        with tempfile.TemporaryDirectory(prefix="sadeq_v23_bake_") as tmp:
            out_dir = Path(tmp)
            manifest = {
                "width": 1080,
                "height": 1920,
                "dpr": 1,
                "fontCss": typography.css_font_faces(["Alexandria", "Cairo", "Hacen Beirut"]),
                "sprites": [chat_l, chart_l],
            }
            mpath = out_dir / "manifest.json"
            mpath.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                ["node", str(Path(__file__).resolve().parent / "sprite_baker.cjs"), str(mpath), str(out_dir)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((out_dir / f"{chat_l['id']}.png").is_file())
            self.assertTrue((out_dir / f"{chat_l['id']}_mask.png").is_file())
            self.assertTrue((out_dir / f"{chart_l['id']}.png").is_file())
            self.assertTrue((out_dir / f"{chart_l['id']}_mask.png").is_file())


class ReviewAutoLearningAndAdaptiveWindowHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="sadeq_v23_http_")
        self.tmp_root = Path(self._tmp.name)
        self.orig_data = server.DATA
        server.DATA = (self.tmp_root / "data").resolve()
        server.DATA.mkdir(parents=True, exist_ok=True)

        self.media_dir = self.tmp_root / "media"
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.vid_path = _make_short_mp4(self.media_dir / "clip.mp4", dur=4.0)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        server.DATA = self.orig_data
        self._tmp.cleanup()

    def _http(self, method: str, path: str, body: dict | None = None):
        url = self.base_url + path
        headers = {"Origin": self.base_url}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            return resp.status, (json.loads(raw.decode("utf-8")) if "json" in ctype else raw)

    def test_resolve_review_note_auto_records_into_learnings_md_and_deduplicates(self) -> None:
        code, proj = self._http("POST", "/api/create", {"name": "مشروع التعلم", "source": str(self.media_dir)})
        self.assertEqual(code, 200)
        pid = proj["id"]
        code_w, work_res = self._http("POST", "/api/work-new", {"id": pid, "title": "فيديو اختبار المراجعة"})
        self.assertEqual(code_w, 200)
        wid = server.project(pid)["active_work_id"]
        self.assertTrue(wid)
        rev_before = pm.memory(server.project(pid))["revision"]

        # Add a timestamped review note
        code, added = self._http(
            "POST",
            f"/api/review/{pid}/{wid}/note",
            {"t": 1.2, "text": "خفّف حجم الكابشن وخليه أهدأ", "category": "caption", "x": 50, "y": 64},
        )
        self.assertEqual(code, 200)
        nid = added["note"]["id"]

        # Resolve with default save_to_learnings=True -> persists into LEARNINGS.md
        code, resolved = self._http(
            "POST",
            f"/api/review/{pid}/{wid}/resolve",
            {"note_ids": [nid], "resolution": "تم تقليل حجم الكابشن إلى 44px"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(len(resolved["learnings_recorded"]), 1)
        self.assertGreater(resolved["memory_revision"], rev_before)

        learnings_md = (server.DATA / pid / "LEARNINGS.md").read_text(encoding="utf-8")
        self.assertIn("[مراجعة · كابشن]", learnings_md)
        self.assertIn("خفّف حجم الكابشن وخليه أهدأ", learnings_md)
        self.assertIn("تم تقليل حجم الكابشن إلى 44px", learnings_md)

        # Re-resolving the same note deduplicates cleanly without inflating LEARNINGS.md
        rev_mid = resolved["memory_revision"]
        code, resolved2 = self._http(
            "POST",
            f"/api/review/{pid}/{wid}/resolve",
            {"note_ids": [nid], "resolution": "تم تقليل حجم الكابشن إلى 44px"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(resolved2["learnings_recorded"], [])
        self.assertEqual(resolved2["memory_revision"], rev_mid)

        # Reopening never appends to learnings
        code, reopened = self._http(
            "POST",
            f"/api/review/{pid}/{wid}/resolve",
            {"note_ids": [nid], "reopen": True, "status": "open"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(reopened["learnings_recorded"], [])

    def test_adaptive_window_extract_and_safe_http_route(self) -> None:
        win = mp.extract_adaptive_window(
            self.vid_path,
            center_sec=2.0,
            data_dir=server.DATA,
            window_sec=1.6,
            fps=4.0,
        )
        self.assertTrue(str(win["run_id"]).startswith("window-"))
        self.assertGreaterEqual(win["frame_count"], 5)
        self.assertTrue(Path(win["strip_path"]).is_file())
        self.assertTrue(Path(win["strip_path"]).resolve().is_relative_to((server.DATA / ".render-cache").resolve()))

        # Serves cleanly over loopback HTTP
        sc_png, png_bytes = self._http("GET", f"/motion-parity/{win['run_id']}/adaptive_window.png")
        self.assertEqual(sc_png, 200)
        self.assertTrue(png_bytes.startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
