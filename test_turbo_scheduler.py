"""Unit tests for Sadeq Studio v0.30.0 Hardware-Balanced Turbo Pipeline Scheduler."""
from __future__ import annotations

import ast
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import turbo_scheduler as ts

ROOT = Path(__file__).resolve().parent


def _make_stub_render(delay_sec: float = 0.02, *, on_enter=None, on_exit=None):
    """Create a fast deterministic render_fn writing tiny stub artifacts."""
    calls: list[tuple[str, str, int]] = []
    lock = threading.Lock()

    def _render(kind: str, ctx: dict) -> dict:
        if on_enter:
            on_enter(kind, ctx)
        try:
            with lock:
                calls.append((kind, ctx["job_id"], int(ctx["fps"])))
            if delay_sec > 0:
                if ctx["cancel_event"].wait(delay_sec):
                    raise ts.JobCancelledError("Cancelled in stub render")
            ctx["out_mp4"].parent.mkdir(parents=True, exist_ok=True)
            ctx["out_mp4"].write_bytes(f"STUB-{kind}-{ctx['fps']}fps-{ctx['job_id']}".encode("utf-8"))
            if kind == "preview":
                ctx["preflight_png"].write_bytes(b"\x89PNG\r\n\x1a\nSTUB")
            return {"out_mp4": str(ctx["out_mp4"]), "preflight_png": str(ctx["preflight_png"]), "fps": ctx["fps"]}
        finally:
            if on_exit:
                on_exit(kind, ctx)

    return _render, calls


class TestTurboScheduler(unittest.TestCase):
    def test_module_constraints_pure_stdlib_and_line_budget(self) -> None:
        src_path = ROOT / "turbo_scheduler.py"
        lines = src_path.read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 450, f"turbo_scheduler.py exceeded 450 lines: {len(lines)}")
        tree = ast.parse("\n".join(lines))
        banned = {"numpy", "cv2", "PIL", "Pillow", "torch", "scipy"}
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module.split(".")[0])
        self.assertTrue(found.isdisjoint(banned), f"Banned non-stdlib imports found: {found & banned}")

    def test_batch_4_parallel_jobs_concurrency_limits(self) -> None:
        """4 parallel jobs: strict max_concurrent_gpu == 1 AND max_concurrent_light >= 2."""
        with tempfile.TemporaryDirectory() as tmp:
            state_lock = threading.Lock()
            cur_gpu = max_gpu = cur_light = max_light = 0
            gpu_holders_seen: list[str | None] = []
            sched_holder: list[ts.TurboScheduler] = []

            def _gpu_enter(kind: str, ctx: dict) -> None:
                nonlocal cur_gpu, max_gpu
                with state_lock:
                    cur_gpu += 1
                    max_gpu = max(max_gpu, cur_gpu)
                snap = sched_holder[0].get_queue_snapshot()
                gpu_holders_seen.append(snap["resources"]["gpu_holder_job_id"])
                self.assertEqual(snap["resources"]["gpu_in_use"], 1)
                self.assertEqual(snap["resources"]["gpu_holder_job_id"], ctx["job_id"])

            def _gpu_exit(kind: str, ctx: dict) -> None:
                nonlocal cur_gpu
                with state_lock:
                    cur_gpu -= 1

            render_fn, calls = _make_stub_render(delay_sec=0.05, on_enter=_gpu_enter, on_exit=_gpu_exit)
            sched = ts.TurboScheduler(tmp, ROOT, render_fn=render_fn)
            sched_holder.append(sched)

            orig_stage2 = sched._stage2_parallel_audio

            def _instrumented_stage2(*args, **kwargs):
                nonlocal cur_light, max_light
                with state_lock:
                    cur_light += 1
                    max_light = max(max_light, cur_light)
                try:
                    time.sleep(0.08)
                    return orig_stage2(*args, **kwargs)
                finally:
                    with state_lock:
                        cur_light -= 1

            sched._stage2_parallel_audio = _instrumented_stage2  # type: ignore[method-assign]

            specs = [
                {
                    "project_id": f"proj_{i}",
                    "work_id": f"work_{i}",
                    "script_ar": f"هيجي الفيديو رقم {i} يطلع كلش رهيب ببغداد",
                    "headline_ar": f"عنوان رقم {i}",
                    "duration_sec": 8.0 + i,
                    "palette": {"bg": "#111827", "accent": f"#f59e0{i}"},
                }
                for i in range(4)
            ]
            batch = sched.submit_batch(specs)
            self.assertTrue(batch["ok"])
            self.assertEqual(batch["count"], 4)
            self.assertTrue(batch["batch_id"].startswith("batch_"))

            final_jobs = [sched.wait_for_job(j["job_id"], timeout=15.0) for j in batch["jobs"]]
            for j in final_jobs:
                self.assertIsNotNone(j)
                self.assertEqual(j["status"], "draft_ready", f"Unexpected job state: {j}")
                self.assertTrue(j["draft_mp4_url"].startswith("/scene-assets/turbo-jobs/"))
                self.assertTrue(j["preflight_url"].startswith("/scene-assets/turbo-jobs/"))
                self.assertTrue(j["scene_rel_path"].startswith("turbo-jobs/"))

            self.assertEqual(max_gpu, 1, f"GPU concurrency violated: {max_gpu}")
            self.assertGreaterEqual(max_light, 2, f"Light stages did not run in parallel: {max_light}")
            self.assertLessEqual(max_light, ts.DEFAULT_LIGHT_SLOTS)
            self.assertEqual(len(calls), 4)
            self.assertEqual(len([h for h in gpu_holders_seen if h]), 4)

            snap = sched.get_queue_snapshot()
            self.assertTrue(snap["ok"])
            self.assertEqual(snap["counts"]["draft_ready"], 4)
            self.assertEqual(snap["resources"]["gpu_capacity"], 1)
            self.assertEqual(snap["resources"]["gpu_in_use"], 0)
            self.assertIsNone(snap["resources"]["gpu_holder_job_id"])
            self.assertEqual(snap["resources"]["light_capacity"], 3)
            self.assertEqual(snap["resources"]["light_in_use"], 0)
            # Sorted newest first
            ts_list = [j["created_ts"] for j in snap["jobs"]]
            self.assertEqual(ts_list, sorted(ts_list, reverse=True))

    def test_stage3_visual_steering_hits_stage1_and_stage2_cache(self) -> None:
        """Steering palette/headline keeps h1 & h2 identical -> Stages 1 & 2 cached, 3 & 4a rerun."""
        with tempfile.TemporaryDirectory() as tmp:
            render_fn, calls = _make_stub_render(delay_sec=0.01)
            sched = ts.TurboScheduler(tmp, ROOT, render_fn=render_fn)

            sub = sched.submit_job({
                "project_id": "p_steer",
                "work_id": "w_1",
                "script_ar": "هيجي الشغل يطلع كلش رهيب ببغداد",
                "headline_ar": "العنوان الأول",
                "duration_sec": 10.0,
                "palette": {"bg": "#0f172a", "accent": "#f59e0b"},
                "style_pack": "obsidian_gold",
                "template_id": "infinite_spatial_3d",
            })
            jid = sub["job_id"]
            first = sched.wait_for_job(jid)
            self.assertEqual(first["status"], "draft_ready")
            for st in ("1_script_asr", "2_parallel_audio", "3_scene_compile", "4a_draft_preview"):
                self.assertFalse(first["stages"][st]["cached"])
            self.assertIn("هيچي", first["stages"]["1_script_asr"]["output"]["corrected_script_ar"])
            h1_first = first["stages"]["1_script_asr"]["hash"]
            h2_first = first["stages"]["2_parallel_audio"]["hash"]
            h3_first = first["stages"]["3_scene_compile"]["hash"]
            h4a_first = first["stages"]["4a_draft_preview"]["hash"]

            # Steer ONLY Stage 3 visual properties
            steered_res = sched.steer_job(jid, {"palette": {"accent": "#22d3ee"}, "headline_ar": "عنوان محدّث", "glb_asset": "/3d-library/chess_knight_amber.glb"})
            self.assertTrue(steered_res["ok"])
            second = sched.wait_for_job(jid)
            self.assertEqual(second["status"], "draft_ready")
            self.assertEqual(second["brief"]["palette"]["bg"], "#0f172a")
            self.assertEqual(second["brief"]["palette"]["accent"], "#22d3ee")

            # Stages 1 & 2 MUST hit cache with elapsed_ms == 0.0
            self.assertTrue(second["stages"]["1_script_asr"]["cached"])
            self.assertEqual(second["stages"]["1_script_asr"]["elapsed_ms"], 0.0)
            self.assertEqual(second["stages"]["1_script_asr"]["hash"], h1_first)
            self.assertTrue(second["stages"]["2_parallel_audio"]["cached"])
            self.assertEqual(second["stages"]["2_parallel_audio"]["elapsed_ms"], 0.0)
            self.assertEqual(second["stages"]["2_parallel_audio"]["hash"], h2_first)

            # Stages 3 & 4a MUST re-run with new hashes
            self.assertFalse(second["stages"]["3_scene_compile"]["cached"])
            self.assertNotEqual(second["stages"]["3_scene_compile"]["hash"], h3_first)
            self.assertFalse(second["stages"]["4a_draft_preview"]["cached"])
            self.assertNotEqual(second["stages"]["4a_draft_preview"]["hash"], h4a_first)
            self.assertEqual(len(calls), 2)

    def test_upstream_script_steering_auto_invalidates_all_stages_and_force_clean(self) -> None:
        """Changing script_ar/duration_sec changes h1 -> cascades invalidation through h2, h3, h4a."""
        with tempfile.TemporaryDirectory() as tmp:
            render_fn, calls = _make_stub_render(delay_sec=0.01)
            sched = ts.TurboScheduler(tmp, ROOT, render_fn=render_fn)

            jid = sched.submit_job({
                "project_id": "p_cascade",
                "work_id": "w_2",
                "script_ar": "شكد حلو هذا الشغل",
                "duration_sec": 9.0,
            })["job_id"]
            first = sched.wait_for_job(jid)
            self.assertEqual(first["status"], "draft_ready")
            old_hashes = {s: first["stages"][s]["hash"] for s in ("1_script_asr", "2_parallel_audio", "3_scene_compile", "4a_draft_preview")}

            # Steer upstream script_ar + duration_sec
            sched.steer_job(jid, {"script_ar": "كبل متقرر اسمع الفرق الحقيقي ببغداد!", "duration_sec": 14.0})
            second = sched.wait_for_job(jid)
            self.assertEqual(second["status"], "draft_ready")
            for s in ("1_script_asr", "2_parallel_audio", "3_scene_compile", "4a_draft_preview"):
                self.assertFalse(second["stages"][s]["cached"], f"Stage {s} should have invalidated!")
                self.assertNotEqual(second["stages"][s]["hash"], old_hashes[s], f"Hash for {s} did not change!")

            # Explicit rerun_from_stage="2_parallel_audio" keeps Stage 1 cached, re-runs 2..4a
            sched.steer_job(jid, {}, rerun_from_stage="2_parallel_audio")
            third = sched.wait_for_job(jid)
            self.assertTrue(third["stages"]["1_script_asr"]["cached"])
            for s in ("2_parallel_audio", "3_scene_compile", "4a_draft_preview"):
                self.assertFalse(third["stages"][s]["cached"])

            # force_clean=True bypasses ALL cached stages
            sched.steer_job(jid, {}, force_clean=True)
            fourth = sched.wait_for_job(jid)
            for s in ("1_script_asr", "2_parallel_audio", "3_scene_compile", "4a_draft_preview"):
                self.assertFalse(fourth["stages"][s]["cached"])
            self.assertEqual(len(calls), 4)

    def test_promote_to_master_reuses_draft_stages_and_persists_cache(self) -> None:
        """promote_to_master jumps straight into Stage 4b with Stages 1..4a cached, runs QA, marks completed."""
        with tempfile.TemporaryDirectory() as tmp:
            render_fn, calls = _make_stub_render(delay_sec=0.01)
            sched = ts.TurboScheduler(tmp, ROOT, render_fn=render_fn)

            jid = sched.submit_job({
                "project_id": "p_master",
                "work_id": "w_m1",
                "script_ar": "خوش فيديو إعلاني للبيجات والستورات",
                "duration_sec": 6.0,
            })["job_id"]
            draft = sched.wait_for_job(jid)
            self.assertEqual(draft["status"], "draft_ready")
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], "preview")

            prom = sched.promote_to_master(jid)
            self.assertTrue(prom["ok"])
            done = sched.wait_for_job(jid)
            self.assertEqual(done["status"], "completed")
            self.assertEqual(done["progress"], 100)
            self.assertTrue(done["master_mp4_url"].startswith("/scene-assets/turbo-jobs/"))
            self.assertIsInstance(done["artifacts"]["qa_report"], dict)

            # Stages 1, 2, 3, 4a all hit cache; ONLY 4b executed
            for s in ("1_script_asr", "2_parallel_audio", "3_scene_compile", "4a_draft_preview"):
                self.assertTrue(done["stages"][s]["cached"], f"Stage {s} should be cached during promote_to_master")
                self.assertEqual(done["stages"][s]["elapsed_ms"], 0.0)
            self.assertFalse(done["stages"]["4b_master_60fps"]["cached"])
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[1][0], "master")
            self.assertEqual(calls[1][2], 60)

            # Verify atomic stage_cache.json on disk & reload on fresh scheduler instance
            cache_file = Path(tmp) / "turbo-jobs" / jid / "stage_cache.json"
            self.assertTrue(cache_file.is_file())
            cache_data = json.loads(cache_file.read_text(encoding="utf-8"))
            self.assertEqual(set(cache_data["stages"].keys()), set(ts.STAGE_ORDER))

            reloaded = ts.TurboScheduler(tmp, ROOT, render_fn=render_fn)
            reloaded_job = reloaded.get_job(jid)
            self.assertIsNotNone(reloaded_job)
            self.assertEqual(reloaded_job["status"], "completed")

    def test_cancel_job_and_active_jobs_for_health_and_proc_termination(self) -> None:
        """active_jobs_for_health exposes running job; cancel_job terminates cleanly and frees GPU."""
        with tempfile.TemporaryDirectory() as tmp:
            entered_gpu = threading.Event()
            render_fn, _ = _make_stub_render(delay_sec=3.0, on_enter=lambda k, c: entered_gpu.set())
            sched = ts.TurboScheduler(tmp, ROOT, render_fn=render_fn)

            jid = sched.submit_job({
                "project_id": "p_cancel",
                "work_id": "w_cancel",
                "script_ar": "فحص الإلغاء المباشر",
                "duration_sec": 10.0,
            })["job_id"]
            self.assertTrue(entered_gpu.wait(timeout=5.0), "Job never reached GPU render stage")

            health_jobs = sched.active_jobs_for_health()
            self.assertEqual(len(health_jobs), 1)
            hj = health_jobs[0]
            for req_key in ("project_id", "work_id", "job_id", "kind", "message", "started", "elapsed_sec", "progress"):
                self.assertIn(req_key, hj)
            self.assertEqual(hj["project_id"], "p_cancel")
            self.assertEqual(hj["work_id"], "w_cancel")
            self.assertEqual(hj["job_id"], jid)
            self.assertTrue(hj["kind"].startswith("turbo:"))

            c_res = sched.cancel_job(jid)
            self.assertTrue(c_res["ok"])
            cancelled = sched.wait_for_job(jid, timeout=5.0)
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertEqual(sched.active_jobs_for_health(), [])
            snap = sched.get_queue_snapshot()
            self.assertEqual(snap["resources"]["gpu_in_use"], 0)
            self.assertIsNone(snap["resources"]["gpu_holder_job_id"])

            # Verify subprocess termination helper cleanly stops a running child process
            proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
            self.assertIsNone(proc.poll())
            ts._terminate_proc(proc)
            self.assertIsNotNone(proc.poll())

    def test_external_api_pacer_spacing_project_locks_hero_mode_and_singleton(self) -> None:
        """Verify ExternalAPIPacer rate spacing, per-project RLock, hero HTML mode, batch bounds, and singleton."""
        pacer = ts.ExternalAPIPacer(min_interval_sec=0.06)
        stamps: list[float] = []
        s_lock = threading.Lock()

        def _hit() -> None:
            pacer.wait()
            with s_lock:
                stamps.append(time.monotonic())

        threads = [threading.Thread(target=_hit) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=5.0)
        stamps.sort()
        self.assertEqual(len(stamps), 4)
        for a, b in zip(stamps, stamps[1:]):
            self.assertGreaterEqual(b - a, 0.045, f"Pacer interval too tight: {b - a:.4f}s")
        self.assertGreaterEqual(stamps[-1] - stamps[0], 0.16)

        # Per-project RLock registry
        l1 = ts.get_project_lock("proj_alpha")
        self.assertIs(l1, ts.get_project_lock("proj_alpha"))
        self.assertIsNot(l1, ts.get_project_lock("proj_beta"))
        with l1:
            with l1:  # reentrant check
                pass

        # Hero mode + batch validation + singleton
        with tempfile.TemporaryDirectory() as tmp:
            hero_file = Path(tmp) / "custom_hero.html"
            hero_file.write_text("<!doctype html><html><body>Hero</body></html>", encoding="utf-8")
            render_fn, _ = _make_stub_render(delay_sec=0.01)
            sched = ts.TurboScheduler(tmp, ROOT, render_fn=render_fn)

            self.assertFalse(sched.submit_batch([])["ok"])
            self.assertFalse(sched.submit_batch([{}] * 13)["ok"])
            self.assertFalse(sched.steer_job("nonexistent", {})["ok"])
            self.assertFalse(sched.promote_to_master("nonexistent")["ok"])
            self.assertFalse(sched.cancel_job("nonexistent")["ok"])

            hero_jid = sched.submit_job({
                "project_id": "p_hero",
                "mode": "hero",
                "custom_html_path": str(hero_file),
                "script_ar": "مشهد بطل مخصص",
            })["job_id"]
            hero_done = sched.wait_for_job(hero_jid)
            self.assertEqual(hero_done["status"], "draft_ready")
            self.assertEqual(hero_done["mode"], "hero")
            self.assertEqual(hero_done["scene_rel_path"], "custom_hero.html")

            s1 = ts.get_turbo_scheduler(tmp, ROOT)
            s2 = ts.get_turbo_scheduler(tmp, ROOT)
            self.assertIs(s1, s2)

    def test_turbo_templates_fallback_and_auto_master_and_default_render_cancel(self) -> None:
        """Verify fallback scene compile without turbo_templates, steer auto_master, and Popen cancel."""
        with tempfile.TemporaryDirectory() as tmp:
            render_fn, calls = _make_stub_render(delay_sec=0.01)
            sched = ts.TurboScheduler(tmp, ROOT, render_fn=render_fn)

            # Force ImportError on turbo_templates to exercise built-in fallback
            prev_mod = sys.modules.get("turbo_templates", ...)
            sys.modules["turbo_templates"] = None  # type: ignore[assignment]
            try:
                jid = sched.submit_job({
                    "project_id": "p_fb",
                    "script_ar": "تجربة بدون قوالب",
                    "headline_ar": "عنوان تجريبي",
                    "duration_sec": 6.0,
                })["job_id"]
                draft = sched.wait_for_job(jid)
                self.assertEqual(draft["status"], "draft_ready")
                self.assertEqual(draft["stages"]["3_scene_compile"]["output"]["scene_name"], "scene.html")
                self.assertTrue(Path(draft["artifacts"]["scene_html_path"]).is_file())

                # Steer with auto_master=True jumps to completed
                sched.steer_job(jid, {"palette": {"accent": "#10b981"}}, auto_master=True)
                done = sched.wait_for_job(jid)
                self.assertEqual(done["status"], "completed")
                self.assertEqual(calls[-1][0], "master")
            finally:
                if prev_mod is ...:
                    sys.modules.pop("turbo_templates", None)
                else:
                    sys.modules["turbo_templates"] = prev_mod

            # Verify _default_render terminates an active subprocess when cancel_job is called
            started_proc = threading.Event()
            orig_popen = subprocess.Popen

            def _fake_popen(cmd, **kwargs):
                started_proc.set()
                return orig_popen([sys.executable, "-c", "import time; time.sleep(10)"], **kwargs)

            sched_proc = ts.TurboScheduler(tmp, ROOT)
            ts.subprocess.Popen = _fake_popen  # type: ignore[assignment]
            try:
                pj = sched_proc.submit_job({"project_id": "p_sub", "script_ar": "اختبار انهاء العملية", "duration_sec": 4.0})["job_id"]
                self.assertTrue(started_proc.wait(timeout=5.0), "Subprocess never started")
                sched_proc.cancel_job(pj)
                res = sched_proc.wait_for_job(pj, timeout=5.0)
                self.assertEqual(res["status"], "cancelled")
                self.assertEqual(sched_proc.get_queue_snapshot()["resources"]["gpu_in_use"], 0)
            finally:
                ts.subprocess.Popen = orig_popen  # type: ignore[assignment]


if __name__ == "__main__":
    unittest.main()
