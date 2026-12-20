#!/usr/bin/env python3
"""Unit & loopback HTTP/MCP tests for Sadeq Studio v0.24.0 Global Video Hub & Voice Review."""
from __future__ import annotations

import base64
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
from unittest import mock

import mcp_server
import review_notes as rn
import server
import video_hub as vh

ROOT = Path(__file__).resolve().parent


def _ffmpeg_bin() -> str:
    return shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"


def _make_mp4(path: Path, dur: float = 3.0, color: str = "0x243044") -> Path:
    cmd = [
        _ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=270x480:r=30:d={dur:.2f}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur:.2f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(res.stderr)
    return path


class VideoHubUnitTests(unittest.TestCase):
    def test_map_audio_time_to_video_time_pause_play_and_scrub(self) -> None:
        events = [
            {"audio_sec": 0.0, "video_t": 2.0, "playing": True, "rate": 1.0},
            {"audio_sec": 3.0, "video_t": 5.0, "playing": False, "rate": 1.0},  # paused at 5.0s
            {"audio_sec": 8.0, "video_t": 12.5, "playing": True, "rate": 1.5},  # scrubbed to 12.5s @ 1.5x
        ]
        # Playing linearly from 2.0s
        self.assertAlmostEqual(vh.map_audio_time_to_video_time(1.5, events), 3.5, places=2)
        # Paused at 5.0s -> speaking 4 seconds later stays locked to 5.0s!
        self.assertAlmostEqual(vh.map_audio_time_to_video_time(6.5, events), 5.0, places=2)
        # Scrubbed to 12.5s @ 1.5x -> 2 seconds later is 15.5s
        self.assertAlmostEqual(vh.map_audio_time_to_video_time(10.0, events, max_video_t=20.0), 15.5, places=2)
        # Clamped to max_video_t
        self.assertAlmostEqual(vh.map_audio_time_to_video_time(18.0, events, max_video_t=20.0), 20.0, places=2)

    def test_infer_note_category_arabic_and_english(self) -> None:
        self.assertEqual(vh.infer_note_category("كبّر حجم الكابشن هنا"), "caption")
        self.assertEqual(vh.infer_note_category("خفّف صوت الموسيقى والـ SFX"), "audio")
        self.assertEqual(vh.infer_note_category("حرّك الكارت لفوق شوية"), "card")
        self.assertEqual(vh.infer_note_category("قص هالفراغ وسوي الانتقال أسرع"), "cut")
        self.assertEqual(vh.infer_note_category("عدّل الإضاءة والألوان هنا"), "color")
        self.assertEqual(vh.infer_note_category("كلش حلو هذا الجزء"), "general")

    def test_transcribe_voice_review_maps_and_merges_segments_safely(self) -> None:
        dummy_audio = base64.b64encode(b"RIFF....WAVEfmt ").decode("ascii")
        events = [
            {"audio_sec": 0.0, "video_t": 1.8, "playing": False, "rate": 1.0},
            {"audio_sec": 5.0, "video_t": 9.4, "playing": False, "rate": 1.0},
        ]

        def fake_transcriber(_path: Path):
            return {
                "engine": "mock-mlx-whisper",
                "language": "ar",
                "duration": 8.0,
                "segments": [
                    {"start": 0.4, "end": 1.8, "text": "كبّر الكابشن هنا"},
                    {"start": 2.2, "end": 3.1, "text": "وخليه أبيض واضح"},
                    {"start": 5.5, "end": 7.2, "text": "خفف صوت الموسيقى هنا"},
                ],
            }

        with tempfile.TemporaryDirectory() as tmp:
            res = vh.transcribe_voice_review(
                "data:audio/webm;base64," + dummy_audio,
                timeline_events=events,
                data_dir=tmp,
                root_dir=ROOT,
                transcriber=fake_transcriber,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["count"], 2)  # First two merged on paused frame 1.8s
            self.assertEqual(res["draft_notes"][0]["t"], 1.8)
            self.assertEqual(res["draft_notes"][0]["category"], "caption")
            self.assertIn("أبيض واضح", res["draft_notes"][0]["text"])
            self.assertEqual(res["draft_notes"][1]["t"], 9.4)
            self.assertEqual(res["draft_notes"][1]["category"], "audio")

    def test_source_chat_rejects_unsafe_javascript_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                rn.set_workflow_status(
                    tmp, "abcdef012345", "work00000001",
                    source_chat={"label": "bad", "url": "javascript:alert(1)"},
                )

    def test_hub_frontend_static_contracts_and_zero_innerhtml(self) -> None:
        html = (ROOT / "hub.html").read_text(encoding="utf-8")
        css = (ROOT / "hub.css").read_text(encoding="utf-8")
        js = (ROOT / "hub.js").read_text(encoding="utf-8")
        for dom_id in ("hubSearch", "channelList", "statusTabs", "videoGrid", "hubEmpty"):
            self.assertIn(f'id="{dom_id}"', html)
        self.assertIn("url('/font-alexandria.ttf')", css)
        self.assertNotIn("innerHTML", js)
        chk = subprocess.run(["node", "--check", str(ROOT / "hub.js")], capture_output=True, text=True, timeout=15)
        self.assertEqual(chk.returncode, 0, chk.stderr)


class VideoHubHttpAndMcpTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="sadeq_hub_http_")
        self.tmp_root = Path(self._tmp.name)
        self.orig_data = server.DATA
        server.DATA = (self.tmp_root / "data").resolve()
        server.DATA.mkdir(parents=True, exist_ok=True)

        self.media_a = self.tmp_root / "media_a"
        self.media_b = self.tmp_root / "media_b"
        self.media_a.mkdir()
        self.media_b.mkdir()
        self.clip_a = _make_mp4(self.media_a / "a.mp4", dur=3.0, color="0x334466")
        self.clip_b = _make_mp4(self.media_b / "b.mp4", dur=3.0, color="0x663344")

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

    def _http(self, method: str, path: str, body: dict | None = None, origin: str | None = None):
        url = self.base_url + path
        headers = {"Origin": origin if origin is not None else self.base_url}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw.decode("utf-8")) if "json" in ctype else raw)
        except urllib.error.HTTPError as err:
            raw = err.read()
            try:
                return err.code, json.loads(raw.decode("utf-8"))
            except Exception:
                return err.code, raw

    def test_hub_routes_thumbnails_voice_notes_queue_send_and_mcp_tools_25_26(self) -> None:
        # 1. Health & /hub HTML static assets
        code, health = self._http("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertTrue(health.get("video_hub"))
        self.assertTrue(health.get("voice_review"))

        code, hub_html = self._http("GET", "/hub")
        self.assertEqual(code, 200)
        self.assertIn(b"SADEQ STUDIO", hub_html)

        # 2. Create 2 projects with independent works & simulate a real export on Project A
        _, p1 = self._http("POST", "/api/create", {"name": "قناة الريلز", "source": str(self.media_a)})
        _, p2 = self._http("POST", "/api/create", {"name": "قناة البودكاست", "source": str(self.media_b)})
        pid1, pid2 = p1["id"], p2["id"]
        self._http("POST", "/api/work-new", {"id": pid1, "title": "ريل العروض الجديد"})
        self._http("POST", "/api/work-new", {"id": pid2, "title": "مقطع البودكاست الأول"})
        wid1 = server.project(pid1)["active_work_id"]
        wid2 = server.project(pid2)["active_work_id"]

        # Attach a real MP4 export to wid1 and trigger mark_export_ready_for_review
        exp_dir = server.DATA / pid1 / "exports" / "v1"
        exp_dir.mkdir(parents=True, exist_ok=True)
        exp_mp4 = exp_dir / "final.mp4"
        shutil.copy2(self.clip_a, exp_mp4)
        proj1_obj = server.project(pid1)
        proj1_obj["exports"].append({
            "work_id": wid1,
            "version": "v1",
            "duration": 3.0,
            "width": 270,
            "height": 480,
            "fps": 30.0,
            "path": str(exp_mp4),
            "at": 1700000000.0,
        })
        server.save(proj1_obj)
        rn.mark_export_ready_for_review(server.DATA, pid1, wid1, "v1")

        # 3. GET /api/hub aggregates BOTH projects and returns accurate counts + thumbnail
        code, snap = self._http("GET", "/api/hub")
        self.assertEqual(code, 200)
        self.assertEqual(snap["counts"]["all"], 2)
        self.assertEqual(snap["counts"]["needs_review"], 1)
        self.assertEqual(snap["counts"]["in_progress"], 1)
        self.assertEqual(len(snap["channels"]), 2)

        vid1 = next(v for v in snap["videos"] if v["work_id"] == wid1)
        self.assertEqual(vid1["workflow_status"], "needs_review")
        self.assertEqual(vid1["thumb_url"], f"/hub-thumb/{pid1}/{wid1}/v1.jpg")
        tc, jpg_bytes = self._http("GET", vid1["thumb_url"])
        self.assertEqual(tc, 200)
        self.assertTrue(jpg_bytes.startswith(b"\xff\xd8"))

        # 4. CSRF rejects foreign origin on /status
        code, _ = self._http("POST", f"/api/review/{pid1}/{wid1}/status", {"workflow_status": "complete"}, origin="https://evil.example")
        self.assertEqual(code, 403)

        # 5. Voice notes endpoint (mocking local whisper for fast deterministic CI)
        dummy_b64 = base64.b64encode(b"RIFF....WAVEfmt ").decode("ascii")
        fake_tr = {
            "engine": "mock-mlx-whisper",
            "language": "ar",
            "duration": 2.5,
            "segments": [{"start": 0.2, "end": 1.8, "text": "كبّر خط الكابشن هنا"}],
        }
        with mock.patch.object(vh, "_run_local_whisper_on_file", return_value=fake_tr):
            code, vres = self._http(
                "POST",
                f"/api/review/{pid1}/{wid1}/voice-notes",
                {
                    "audio_b64": dummy_b64,
                    "mime_type": "audio/wav",
                    "timeline_events": [{"audio_sec": 0.0, "video_t": 1.4, "playing": False}],
                    "auto_add": True,
                },
            )
        self.assertEqual(code, 200)
        self.assertEqual(vres["count"], 1)
        self.assertEqual(len(vres["added_notes"]), 1)
        self.assertEqual(vres["added_notes"][0]["t"], 1.4)
        self.assertEqual(vres["added_notes"][0]["category"], "caption")

        # 6. Queue-send marks pending_send & sets in_progress
        code, qres = self._http("POST", f"/api/review/{pid1}/{wid1}/queue-send", {})
        self.assertEqual(code, 200)
        self.assertEqual(qres["review"]["pending_send"]["count"], 1)
        self.assertEqual(qres["review"]["workflow_status"], "in_progress")

        # 7. MCP Tools #25 (list_all_videos) & #26 (set_work_status) over JSON-RPC 2.0
        mcp = mcp_server.SadeqStudioMCPServer(base_url=self.base_url, data_dir=server.DATA)
        list_resp = mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tool_names = [t["name"] for t in list_resp["result"]["tools"]]
        self.assertEqual(len(tool_names), 26)
        self.assertIn("list_all_videos", tool_names)
        self.assertIn("set_work_status", tool_names)

        # Attach source_chat & mark ready via set_work_status
        st_resp = mcp.handle_message({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "set_work_status",
                "arguments": {
                    "project_id": pid1,
                    "work_id": wid1,
                    "workflow_status": "ready",
                    "source_chat": {
                        "tool": "Antigravity",
                        "label": "محادثة الريل",
                        "url": "conversation://demo-conv-123",
                        "conversation_id": "demo-conv-123",
                    },
                },
            },
        })
        self.assertFalse(st_resp["result"]["isError"])
        st_data = json.loads(st_resp["result"]["content"][0]["text"])
        self.assertEqual(st_data["review"]["workflow_status"], "ready")
        self.assertEqual(st_data["review"]["source_chat"]["url"], "conversation://demo-conv-123")

        # Query list_all_videos filtered by status="ready"
        hub_resp = mcp.handle_message({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "list_all_videos",
                "arguments": {"status": "ready"},
            },
        })
        self.assertFalse(hub_resp["result"]["isError"])
        hub_data = json.loads(hub_resp["result"]["content"][0]["text"])
        self.assertEqual(hub_data["total_videos"], 1)
        self.assertEqual(hub_data["videos"][0]["work_id"], wid1)
        self.assertEqual(hub_data["hub_url"], f"{self.base_url}/hub")
        self.assertEqual(hub_data["videos"][0]["source_chat"]["label"], "محادثة الريل")


if __name__ == "__main__":
    unittest.main()
