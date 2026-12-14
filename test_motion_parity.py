#!/usr/bin/env python3
"""Unit & loopback HTTP/MCP integration tests for Sadeq Studio's Closed-Loop Motion Parity Engine."""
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

import mcp_server
import motion_parity as mp
try:
    import server
except ImportError:
    server = None


def _ffmpeg_bin() -> str:
    return shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"


def _make_synthetic_video(
    out_path: Path,
    *,
    shift_sec: float = 0.0,
    with_audio: bool = True,
    dark_end: bool = True,
) -> Path:
    """Create a deterministic 4.5s vertical MP4 with 2 crisp visual transitions & rhythmic audio bursts.

    When `shift_sec > 0`, transitions and audio bursts occur `shift_sec` later to test lag detection.
    """
    t1 = round(1.4 + shift_sec, 3)
    t2 = round(2.8 + shift_sec, 3)
    total = 4.5
    d1 = max(0.2, t1)
    d2 = max(0.2, t2 - t1)
    d3 = max(0.2, total - t2)
    c3 = "0x12141a" if dark_end else "0xf2efe9"

    vf = (
        f"color=c=0xf5f2ec:s=270x480:r=30:d={d1:.3f}[v0];"
        f"color=c=0xc93535:s=270x480:r=30:d={d2:.3f}[v1];"
        f"color=c={c3}:s=270x480:r=30:d={d3:.3f}[v2];"
        f"[v0][v1][v2]concat=n=3:v=1:a=0[vout]"
    )

    cmd = [_ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error"]
    if with_audio:
        # Short impulsive 660Hz + 440Hz tone bursts aligned with transitions t1 and t2
        af = (
            f"aevalsrc=exprs='"
            f"0.6*sin(2*PI*660*t)*between(t,{t1:.3f},{t1 + 0.16:.3f})"
            f"+0.65*sin(2*PI*440*t)*between(t,{t2:.3f},{t2 + 0.18:.3f})"
            f"+0.01*sin(2*PI*110*t)"
            f"':s=48000:d={total:.3f}[aout]"
        )
        cmd += [
            "-filter_complex", f"{vf};{af}",
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k",
            "-movflags", "+faststart",
            str(out_path),
        ]
    else:
        cmd += [
            "-filter_complex", vf,
            "-map", "[vout]",
            "-an",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(out_path),
        ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg synthetic fixture failed: {res.stderr}")
    return out_path


class MotionParityEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="sadeq_parity_test_")
        cls.tmp_root = Path(cls._tmp.name)
        cls.data_dir = cls.tmp_root / "data"
        cls.data_dir.mkdir(parents=True, exist_ok=True)
        cls.src_dir = cls.tmp_root / "sources"
        cls.src_dir.mkdir(parents=True, exist_ok=True)

        cls.ref_mp4 = _make_synthetic_video(cls.src_dir / "ref.mp4", shift_sec=0.0, with_audio=True)
        cls.clone_same = _make_synthetic_video(cls.src_dir / "clone_same.mp4", shift_sec=0.0, with_audio=True)
        cls.clone_late = _make_synthetic_video(cls.src_dir / "clone_late.mp4", shift_sec=0.4, with_audio=True)
        cls.clone_mute = _make_synthetic_video(cls.src_dir / "clone_mute.mp4", shift_sec=0.0, with_audio=False)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_extract_motion_curve_detects_snap_cuts_and_hold_ratio(self) -> None:
        curve = mp.extract_motion_curve(self.ref_mp4, sample_fps=10.0)
        self.assertGreaterEqual(curve["burst_count"], 2)
        self.assertGreater(curve["hold_ratio"], 0.6)
        self.assertEqual(curve["dominant_easing"], "snap_cut")
        # Transition peaks near 1.4s and 2.8s
        peaks = [b["peak_sec"] for b in curve["bursts"]]
        self.assertTrue(any(abs(p - 1.4) <= 0.3 for p in peaks), f"Expected burst near 1.4s, got {peaks}")
        self.assertTrue(any(abs(p - 2.8) <= 0.3 for p in peaks), f"Expected burst near 2.8s, got {peaks}")

    def test_identical_reference_and_clone_passes_with_zero_lag_and_writes_cache_only(self) -> None:
        before_mtime = self.ref_mp4.stat().st_mtime_ns
        res = mp.compare_reference_vs_clone(
            self.ref_mp4,
            self.clone_same,
            data_dir=self.data_dir,
            ref_id="unit-ref-identical",
            sample_fps=10.0,
            sheet_frames=6,
        )
        self.assertEqual(res["schema_version"], mp.SCHEMA_VERSION)
        self.assertEqual(res["verdict"], "pass")
        self.assertTrue(res["passed"])
        self.assertGreaterEqual(res["scores"]["overall_parity_pct"], 92.0)
        self.assertGreaterEqual(res["scores"]["motion_rhythm_pct"], 95.0)
        self.assertLessEqual(abs(res["scores"]["motion_timing_lag_ms"]), 60.0)
        self.assertGreaterEqual(res["scores"]["audio_sync_pct"], 90.0)
        self.assertGreaterEqual(res["scores"]["luma_arc_parity_pct"], 95.0)
        self.assertGreaterEqual(res["scores"]["blurred_structure_pct"], 95.0)
        self.assertEqual(len(res["frame_scores"]), 6)

        # Report & proof sheet written strictly inside data_dir/.render-cache
        report_path = Path(res["report_path"]).resolve()
        self.assertTrue(report_path.is_file())
        self.assertTrue(report_path.is_relative_to((self.data_dir / ".render-cache").resolve()))
        if mp.Image is not None:
            sheet_path = Path(res["diff_sheet_path"]).resolve()
            self.assertTrue(sheet_path.is_file())
            self.assertGreater(sheet_path.stat().st_size, 5000)
            self.assertTrue(sheet_path.is_relative_to((self.data_dir / ".render-cache").resolve()))

        # Source media strictly untouched
        self.assertEqual(self.ref_mp4.stat().st_mtime_ns, before_mtime)

    def test_time_shifted_clone_detects_400ms_lag_and_emits_arabic_drift(self) -> None:
        res = mp.compare_reference_vs_clone(
            self.ref_mp4,
            self.clone_late,
            data_dir=self.data_dir,
            sample_fps=10.0,
            sheet_frames=6,
        )
        lag = res["scores"]["motion_timing_lag_ms"]
        self.assertGreater(lag, 250.0, f"Expected ~+400ms lag, got {lag}")
        self.assertLess(lag, 550.0, f"Expected ~+400ms lag, got {lag}")
        # Global timing drift pinpointed with Arabic suggestion
        kinds = [d["kind"] for d in res["drifts"]]
        self.assertIn("global_timing_offset", kinds)
        top_drift = next(d for d in res["drifts"] if d["kind"] == "global_timing_offset")
        self.assertIn("متأخر", top_drift["suggestion_ar"])
        # Auto run_id cache path when ref_id omitted
        self.assertIsNone(res["ref_id"])
        self.assertTrue(str(res["run_id"]).startswith("parity-"))

    def test_muted_clone_handles_missing_audio_gracefully(self) -> None:
        res = mp.compare_reference_vs_clone(
            self.ref_mp4,
            self.clone_mute,
            data_dir=self.data_dir,
            sample_fps=10.0,
            sheet_frames=4,
        )
        self.assertIsNone(res["scores"]["audio_sync_pct"])
        self.assertIsNone(res["scores"]["audio_timing_lag_ms"])
        self.assertGreaterEqual(res["scores"]["overall_parity_pct"], 88.0)
        self.assertIn("بلا صوت", res["summary_ar"])


@unittest.skipIf(server is None, "server requires Pillow (not installed in minimal ASR venv)")
class MotionParityHttpAndMcpTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="sadeq_parity_http_")
        self.tmp_root = Path(self._tmp.name)
        self.orig_data = server.DATA
        server.DATA = (self.tmp_root / "data").resolve()
        server.DATA.mkdir(parents=True, exist_ok=True)

        self.ref_mp4 = _make_synthetic_video(self.tmp_root / "ref.mp4", shift_sec=0.0, with_audio=True)
        self.clone_mp4 = _make_synthetic_video(self.tmp_root / "clone.mp4", shift_sec=0.0, with_audio=True)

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

    def test_health_http_endpoint_static_sheets_csrf_and_mcp_tool_24(self) -> None:
        # 1. /api/health reports motion_parity=True
        code, health = self._http("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertTrue(health.get("motion_parity"))

        # 2. CSRF guard blocks foreign Origin with 403
        code, _ = self._http(
            "POST",
            "/api/reference-gateway/verify-parity",
            {"reference_path": str(self.ref_mp4), "clone_path": str(self.clone_mp4)},
            origin="https://evil.example",
        )
        self.assertEqual(code, 403)

        # 3. Direct paths verification -> serves /motion-parity/<run_id>/parity_diff_sheet.png
        code, res = self._http(
            "POST",
            "/api/reference-gateway/verify-parity",
            {"reference_path": str(self.ref_mp4), "clone_path": str(self.clone_mp4), "sheet_frames": 4},
        )
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["verdict"], "pass")
        if mp.Image is not None:
            self.assertTrue(str(res["diff_sheet_url"]).startswith("/motion-parity/parity-"))
            sc, png_bytes = self._http("GET", res["diff_sheet_url"])
            self.assertEqual(sc, 200)
            self.assertTrue(png_bytes.startswith(b"\x89PNG"))

        # 4. Path traversal on /motion-parity/ is blocked
        code, _ = self._http("GET", "/motion-parity/..%2F..%2Fetc/parity_diff_sheet.png")
        self.assertIn(code, (400, 403))

        # 5. ref_id kept source_ref.mp4 -> resolves automatically & serves /ref-gateway/<ref_id>/parity_diff_sheet.png
        ref_id = "test-ref-kept-01"
        ref_cache_dir = server.DATA / ".render-cache" / "reference-gateway" / ref_id
        ref_cache_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.ref_mp4, ref_cache_dir / "source_ref.mp4")

        # 6. End-to-end MCP Tool #24 (verify_reference_parity) via JSON-RPC 2.0
        mcp = mcp_server.SadeqStudioMCPServer(base_url=self.base_url, data_dir=server.DATA)
        list_resp = mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tool_names = [t["name"] for t in list_resp["result"]["tools"]]
        self.assertEqual(len(tool_names), 24)
        self.assertIn("verify_reference_parity", tool_names)

        call_resp = mcp.handle_message({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "verify_reference_parity",
                "arguments": {
                    "ref_id": ref_id,
                    "clone_path": str(self.clone_mp4),
                    "sheet_frames": 4,
                },
            },
        })
        self.assertFalse(call_resp["result"]["isError"])
        payload = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["verdict"], "pass")
        self.assertEqual(payload["ref_id"], ref_id)
        if mp.Image is not None:
            self.assertEqual(payload["diff_sheet_url"], f"/ref-gateway/{ref_id}/parity_diff_sheet.png")
            self.assertEqual(payload["diff_sheet_full_url"], f"{self.base_url}/ref-gateway/{ref_id}/parity_diff_sheet.png")
            sc2, png2 = self._http("GET", payload["diff_sheet_url"])
            self.assertEqual(sc2, 200)
            self.assertTrue(png2.startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
