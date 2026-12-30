"""Sadeq Studio v0.30.0 — Hardware-Balanced Parallel Turbo Pipeline Scheduler.

Pure Python 3.13 stdlib scheduler orchestrating 4-stage upstream-chained SHA-256
video generation across Light CPU/Audio slots (default 3) and a strict single
Metal/MPS GPU render slot (default 1), with atomic per-job stage caching,
interactive draft steering, cooperative cancellation, and API rate pacing.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import copy, datetime, hashlib, json, os, shutil, subprocess, threading, time, uuid
from pathlib import Path
from typing import Any, Callable, Iterator

VERSION = "turbo-scheduler-0.30.0"
DEFAULT_LIGHT_SLOTS, DEFAULT_GPU_SLOTS, MAX_BATCH_SIZE = 3, 1, 12
STAGE_ORDER = ("1_script_asr", "2_parallel_audio", "3_scene_compile", "4a_draft_preview", "4b_master_60fps")
STAGE_PROGRESS = {"1_script_asr": 15, "2_parallel_audio": 35, "3_scene_compile": 55, "4a_draft_preview": 75, "4b_master_60fps": 100}
_CONTROL_KEYS = frozenset({"project_id", "work_id", "batch_id", "job_id", "pause_at_draft", "auto_master", "force_clean", "brief"})
_NON_VISUAL_KEYS = frozenset({
    "script_ar", "script", "brief_text", "duration_sec", "persona", "pace", "project_terms", "custom_lexicon",
    "audio_path", "voiceover_path", "music_archetype", "music_mood", "music_path", "music_vol",
    "voice_purify", "foley_enabled", "text_animation", "target_lufs", "use_external_tts", "pause_at_draft", "auto_master", "force_clean",
})
_PROJECT_LOCKS_GUARD, _PROJECT_LOCKS = threading.Lock(), {}
_SINGLETON_LOCK, _SINGLETONS = threading.Lock(), {}


class JobCancelledError(RuntimeError):
    """Raised internally when a Turbo job is cancelled cooperatively."""


def get_project_lock(pid: str) -> threading.RLock:
    """Return a fine-grained per-project reentrant lock."""
    key = str(pid or "default").strip() or "default"
    with _PROJECT_LOCKS_GUARD:
        lock = _PROJECT_LOCKS.get(key)
        if lock is None:
            lock = _PROJECT_LOCKS[key] = threading.RLock()
        return lock


class ExternalAPIPacer:
    """Thread-safe slot-reservation spacer protecting external TTS/Image APIs from 429s."""

    def __init__(self, min_interval_sec: float = 0.45) -> None:
        self.min_interval_sec, self._lock, self._next_allowed = max(0.0, float(min_interval_sec)), threading.Lock(), 0.0

    def wait(self, cancel_event: threading.Event | None = None) -> float:
        with self._lock:
            now = time.monotonic()
            scheduled = max(now, self._next_allowed)
            self._next_allowed = scheduled + self.min_interval_sec
            delay = max(0.0, scheduled - now)
        if delay > 0.0:
            if cancel_event is not None and cancel_event.wait(delay): raise JobCancelledError("Cancelled during API pacing")
            if cancel_event is None: time.sleep(delay)
        return round(delay, 4)


def _utc_iso() -> str: return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
def _sha256_json(payload: Any) -> str: return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (patch or {}).items(): out[k] = _deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out
def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{threading.get_ident()}.{uuid.uuid4().hex[:6]}.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    os.replace(tmp, path)
def _read_json(path: Path, default: Any) -> Any:
    try: return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default
    except Exception: return default
def _rel_scene_url(data_dir: Path, target: str | Path | None) -> tuple[str, str]:
    if not target: return "", ""
    try:
        rel = Path(target).expanduser().resolve().relative_to(data_dir.resolve()).as_posix()
        return rel, f"/scene-assets/{rel}"
    except Exception: return "", ""
def _terminate_proc(proc: subprocess.Popen[Any] | None) -> None:
    if proc is None or proc.poll() is not None: return
    try: proc.terminate(); proc.wait(timeout=0.5)
    except Exception:
        try: proc.kill()
        except Exception: pass
def _normalize_brief(brief: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(brief)
    out["mode"] = "hero" if str(out.get("mode") or "turbo").strip().lower() == "hero" else "turbo"
    out["duration_sec"] = round(max(2.0, min(300.0, float(out.get("duration_sec") or 12.0))), 3)
    return out
def _extract_brief(spec: dict[str, Any]) -> dict[str, Any]:
    brief = copy.deepcopy(spec["brief"]) if isinstance(spec.get("brief"), dict) else {}
    for k, v in spec.items():
        if k not in _CONTROL_KEYS and k not in brief: brief[k] = copy.deepcopy(v)
    return _normalize_brief(brief)
def _fallback_compile_scene(brief: dict[str, Any], job_dir: Path) -> dict[str, Any]:
    job_dir.mkdir(parents=True, exist_ok=True)
    out, pal = job_dir / "scene.html", (brief.get("palette") if isinstance(brief.get("palette"), dict) else {})
    out.write_text(
        f"<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'><style>body{{margin:0;background:{pal.get('bg', '#0f172a')};color:#fff;font-family:sans-serif;display:grid;place-items:center;height:100vh}}h1{{color:{pal.get('accent', '#f59e0b')};font-size:64px}}</style></head>"
        f"<body><h1 id='h'>{brief.get('headline_ar') or brief.get('script_ar') or 'Sadeq Studio Turbo'}</h1>"
        f"<script>window.__TURBO_BRIEF__={json.dumps(brief, ensure_ascii=False)};window.__setTime=async(t)=>{{window.__t=t;}};window.__isTransitionWindow=()=>false;</script></body></html>",
        encoding="utf-8",
    )
    return {"html_path": str(out), "scene_name": out.name, "template_id": str(brief.get("template_id") or "fallback")}


class TurboScheduler:
    """Hardware-balanced parallel pipeline scheduler with upstream-chained SHA-256 stage caching."""

    def __init__(self, data_dir: str | Path, root_dir: str | Path | None = None, *, light_slots: int = DEFAULT_LIGHT_SLOTS, gpu_slots: int = DEFAULT_GPU_SLOTS, render_fn: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None, api_pacer: ExternalAPIPacer | None = None) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.root_dir = Path(root_dir).expanduser().resolve() if root_dir else Path(__file__).resolve().parent
        self.jobs_root = self.data_dir / "turbo-jobs"
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self.queue_state_path = self.jobs_root / "queue_state.json"
        self.light_slots, self.gpu_slots = max(1, int(light_slots)), max(1, int(gpu_slots))
        self._light_sem, self._gpu_sem = threading.Semaphore(self.light_slots), threading.Semaphore(self.gpu_slots)
        self._lock, self._state_write_lock = threading.RLock(), threading.Lock()
        self._light_in_use, self._gpu_in_use, self._gpu_holder_job_id = 0, 0, None
        self.api_pacer, self._render_fn = api_pacer or ExternalAPIPacer(), render_fn or self._default_render
        self._jobs: dict[str, dict[str, Any]] = {}
        self._runtime: dict[str, dict[str, Any]] = {}
        for raw in ((_read_json(self.queue_state_path, {}) or {}).get("jobs") or []):
            if isinstance(raw, dict) and raw.get("job_id"):
                if raw.get("status") in ("queued", "running"): raw["status"], raw["error"] = "failed", "Interrupted before completion"
                self._jobs[str(raw["job_id"])], self._runtime[str(raw["job_id"])] = raw, self._new_rt()

    def _new_rt(self) -> dict[str, Any]: return {"cancel_event": threading.Event(), "proc": None, "thread": None, "run_lock": threading.Lock(), "run_seq": 0}

    def _persist_queue_state(self) -> None:
        with self._lock: payload = {"version": VERSION, "updated_at": _utc_iso(), "jobs": copy.deepcopy(list(self._jobs.values()))}
        with self._state_write_lock: _atomic_write_json(self.queue_state_path, payload)

    @contextmanager
    def _acquire_slot(self, job_id: str, cancel_event: threading.Event, *, gpu: bool) -> Iterator[None]:
        sem = self._gpu_sem if gpu else self._light_sem
        while not sem.acquire(timeout=0.05):
            if cancel_event.is_set(): raise JobCancelledError("Cancelled waiting for slot")
        with self._lock:
            if gpu: self._gpu_in_use += 1; self._gpu_holder_job_id = job_id
            else: self._light_in_use += 1
        try:
            if cancel_event.is_set(): raise JobCancelledError("Job cancelled")
            yield
        finally:
            with self._lock:
                if gpu:
                    self._gpu_in_use = max(0, self._gpu_in_use - 1)
                    if self._gpu_holder_job_id == job_id: self._gpu_holder_job_id = None
                else: self._light_in_use = max(0, self._light_in_use - 1)
            sem.release()

    def _refresh_urls(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job: return
            art = job["artifacts"]
            urls = {"scene_rel_path": _rel_scene_url(self.data_dir, art.get("scene_html_path"))[0], "draft_mp4_url": _rel_scene_url(self.data_dir, art.get("draft_mp4_path"))[1], "preflight_url": _rel_scene_url(self.data_dir, art.get("preflight_path"))[1], "master_mp4_url": _rel_scene_url(self.data_dir, art.get("master_mp4_path"))[1]}
            art.update(urls); job.update(urls)

    def _launch_worker(self, job_id: str, *, rerun_from_stage: str | None, force_clean: bool, target_master: bool) -> None:
        with self._lock:
            rt = self._runtime[job_id]
            rt["run_seq"] += 1
            run_seq, ev = rt["run_seq"], threading.Event()
            rt["cancel_event"] = ev
            rt["thread"] = t = threading.Thread(target=self._run_job, name=f"turbo-{job_id}-{run_seq}", args=(job_id, run_seq, ev), kwargs={"rerun_from_stage": rerun_from_stage, "force_clean": force_clean, "target_master": target_master}, daemon=True)
        t.start()

    def submit_job(self, spec: dict[str, Any]) -> dict[str, Any]:
        brief = _extract_brief(spec or {})
        job_id = str(spec.get("job_id") or f"tb_{int(time.time() * 1000) % 1000000}_{uuid.uuid4().hex[:6]}")
        now_ts, now_iso, job_dir = time.time(), _utc_iso(), self.jobs_root / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        pause, auto_m, clean = bool(spec.get("pause_at_draft", True)), bool(spec.get("auto_master", False)), bool(spec.get("force_clean", False))
        job: dict[str, Any] = {
            "job_id": job_id, "batch_id": spec.get("batch_id"), "project_id": str(spec.get("project_id") or "default"),
            "work_id": str(spec.get("work_id") or ""), "mode": brief["mode"], "status": "queued", "current_stage": "",
            "progress": 0, "message": "Queued", "created_at": now_iso, "updated_at": now_iso, "created_ts": now_ts,
            "started_ts": None, "finished_ts": None, "pause_at_draft": pause, "auto_master": auto_m, "force_clean": clean,
            "run_count": 0, "brief": brief, "stages": {}, "error": None,
            "draft_mp4_url": "", "preflight_url": "", "master_mp4_url": "", "scene_rel_path": "",
            "artifacts": {"job_dir": str(job_dir), "scene_html_path": "", "scene_rel_path": "", "draft_mp4_path": "", "draft_mp4_url": "", "preflight_path": "", "preflight_url": "", "master_mp4_path": "", "master_mp4_url": "", "qa_report": None},
        }
        with self._lock: self._jobs[job_id], self._runtime[job_id] = job, self._new_rt()
        self._persist_queue_state()
        self._launch_worker(job_id, rerun_from_stage=None, force_clean=clean, target_master=auto_m or not pause)
        return {"ok": True, "job_id": job_id, "job": self.get_job(job_id)}

    def submit_batch(self, specs: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(specs, list) or not (1 <= len(specs) <= MAX_BATCH_SIZE):
            return {"ok": False, "error": f"Batch must contain 1..{MAX_BATCH_SIZE} specs", "count": 0, "jobs": []}
        batch_id = f"batch_{int(time.time() * 1000) % 1000000}_{uuid.uuid4().hex[:5]}"
        jobs = [self.submit_job({**s, "batch_id": batch_id})["job"] for s in specs]
        return {"ok": True, "batch_id": batch_id, "count": len(jobs), "jobs": jobs}

    def steer_job(self, job_id: str, patch: dict[str, Any], *, rerun_from_stage: str | None = None, force_clean: bool = False, auto_master: bool = False) -> dict[str, Any]:
        if rerun_from_stage is not None and rerun_from_stage not in STAGE_ORDER:
            return {"ok": False, "error": f"Invalid rerun_from_stage: {rerun_from_stage}"}
        proc_to_kill: subprocess.Popen[Any] | None = None
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None: return {"ok": False, "error": f"Unknown job_id: {job_id}"}
            rt = self._runtime[job_id]
            if job.get("status") in ("queued", "running"): rt["cancel_event"].set(); proc_to_kill = rt.get("proc")
            bpatch = patch["brief"] if isinstance(patch, dict) and isinstance(patch.get("brief"), dict) and len(patch) == 1 else (patch or {})
            merged = _normalize_brief(_deep_merge(job["brief"], bpatch))
            job.update({"brief": merged, "mode": merged["mode"], "force_clean": bool(force_clean), "pause_at_draft": not bool(auto_master), "auto_master": bool(auto_master), "status": "queued", "error": None, "message": "Re-queued after steering", "updated_at": _utc_iso()})
            target_master = bool(auto_master)
        _terminate_proc(proc_to_kill); self._persist_queue_state()
        self._launch_worker(job_id, rerun_from_stage=rerun_from_stage, force_clean=bool(force_clean), target_master=target_master)
        return {"ok": True, "job_id": job_id, "job": self.get_job(job_id)}

    def promote_to_master(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None: return {"ok": False, "error": f"Unknown job_id: {job_id}"}
            if job.get("status") in ("queued", "running"): return {"ok": False, "error": f"Job {job_id} is currently {job.get('status')}"}
            job.update({"pause_at_draft": False, "auto_master": True, "status": "queued", "error": None, "message": "Promoted to 60fps master render", "updated_at": _utc_iso()})
        self._persist_queue_state()
        self._launch_worker(job_id, rerun_from_stage=None, force_clean=False, target_master=True)
        return {"ok": True, "job_id": job_id, "job": self.get_job(job_id)}

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None: return {"ok": False, "error": f"Unknown job_id: {job_id}"}
            rt = self._runtime[job_id]
            rt["cancel_event"].set(); proc = rt.get("proc")
            job.update({"status": "cancelled", "message": "Cancelled by user", "finished_ts": time.time(), "updated_at": _utc_iso()})
        _terminate_proc(proc); self._persist_queue_state()
        return {"ok": True, "job_id": job_id, "job": self.get_job(job_id)}

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock: return copy.deepcopy(self._jobs[job_id]) if job_id in self._jobs else None

    def wait_for_job(self, job_id: str, timeout: float = 15.0) -> dict[str, Any] | None:
        deadline = time.monotonic() + max(0.05, float(timeout))
        while time.monotonic() < deadline:
            with self._lock:
                job = self._jobs.get(job_id)
                if job is None: return None
                t = self._runtime[job_id].get("thread")
                done = job.get("status") in ("draft_ready", "completed", "cancelled", "failed")
            if done and (t is None or not t.is_alive()):
                return self.get_job(job_id)
            if t is not None and t.is_alive(): t.join(timeout=min(0.05, max(0.005, deadline - time.monotonic())))
            else: time.sleep(0.01)
        return self.get_job(job_id)

    def get_queue_snapshot(self) -> dict[str, Any]:
        counts = {s: 0 for s in ("queued", "running", "draft_ready", "completed", "cancelled", "failed")}
        with self._lock:
            jobs = sorted((copy.deepcopy(j) for j in self._jobs.values()), key=lambda x: float(x.get("created_ts") or 0.0), reverse=True)
            for j in jobs: counts[str(j.get("status") or "failed")] = counts.get(str(j.get("status") or "failed"), 0) + 1
            res = {"light_capacity": self.light_slots, "light_in_use": self._light_in_use, "gpu_capacity": self.gpu_slots, "gpu_in_use": self._gpu_in_use, "gpu_holder_job_id": self._gpu_holder_job_id}
        return {"ok": True, "resources": res, "counts": counts, "jobs": jobs}

    def active_jobs_for_health(self) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock:
            return [{"project_id": j.get("project_id") or "", "work_id": j.get("work_id") or "", "job_id": j.get("job_id") or "", "kind": f"turbo:{j.get('current_stage') or j.get('status')}", "message": j.get("message") or "", "started": (st := j.get("started_ts") or j.get("created_ts")), "elapsed_sec": round(max(0.0, now - float(st)), 1) if isinstance(st, (int, float)) else 0.0, "progress": j.get("progress", 0)} for j in self._jobs.values() if j.get("status") in ("queued", "running")]

    def _resolve_hero_html(self, raw_path: str) -> Path | None:
        if not raw_path.strip(): return None
        src = Path(raw_path.strip()).expanduser()
        if not src.is_absolute(): src = (self.data_dir / src) if (self.data_dir / src).is_file() else (self.root_dir / src)
        return src.resolve() if src.is_file() else None

    def _run_stage(self, job_id: str, stage: str, stage_hash: str, cache_stages: dict[str, Any], cache_path: Path, inv_from: int, cancel_event: threading.Event, use_gpu: bool, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        if cancel_event.is_set(): raise JobCancelledError("Job cancelled")
        cached, art_key = cache_stages.get(stage), {"3_scene_compile": "scene_html_path", "4a_draft_preview": "draft_mp4_path", "4b_master_60fps": "master_mp4_path"}.get(stage)
        if STAGE_ORDER.index(stage) < inv_from and isinstance(cached, dict) and cached.get("hash") == stage_hash:
            out = copy.deepcopy(cached.get("output") or {})
            if not art_key or (out.get(art_key) and Path(out[art_key]).is_file()):
                with self._lock:
                    self._jobs[job_id]["stages"][stage] = {"hash": stage_hash, "cached": True, "elapsed_ms": 0.0, "status": "cached", "output": out, "updated_at": cached.get("updated_at") or _utc_iso()}
                    self._jobs[job_id].update({"current_stage": stage, "progress": STAGE_PROGRESS[stage], "updated_at": _utc_iso()})
                return out
        with self._lock: self._jobs[job_id].update({"current_stage": stage, "message": f"Running {stage}", "updated_at": _utc_iso()})
        with self._acquire_slot(job_id, cancel_event, gpu=use_gpu):
            t0 = time.perf_counter(); out = fn(); elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if cancel_event.is_set(): raise JobCancelledError("Job cancelled")
        now_iso = _utc_iso()
        cache_stages[stage] = {"hash": stage_hash, "output": out, "updated_at": now_iso}
        _atomic_write_json(cache_path, {"job_id": job_id, "updated_at": now_iso, "stages": cache_stages})
        with self._lock:
            self._jobs[job_id]["stages"][stage] = {"hash": stage_hash, "cached": False, "elapsed_ms": elapsed_ms, "status": "ok", "output": out, "updated_at": now_iso}
            self._jobs[job_id].update({"current_stage": stage, "progress": STAGE_PROGRESS[stage], "updated_at": now_iso})
        return out

    def _finish_status(self, job_id: str, run_seq: int, status: str, message: str, error: str | None = None) -> None:
        with self._lock:
            if self._runtime[job_id]["run_seq"] == run_seq:
                self._jobs[job_id].update({"status": status, "message": message, "error": error, "finished_ts": time.time(), "updated_at": _utc_iso()})
        self._persist_queue_state()

    def _run_job(self, job_id: str, run_seq: int, cancel_event: threading.Event, *, rerun_from_stage: str | None, force_clean: bool, target_master: bool) -> None:
        rt = self._runtime[job_id]
        with rt["run_lock"]:
            with self._lock:
                if rt["run_seq"] != run_seq or cancel_event.is_set(): return
                job = self._jobs[job_id]
                brief, pid, wid, job_dir = copy.deepcopy(job["brief"]), str(job["project_id"]), str(job["work_id"]), Path(job["artifacts"]["job_dir"])
                job.update({"status": "running", "started_ts": time.time(), "finished_ts": None, "run_count": int(job.get("run_count") or 0) + 1, "error": None, "updated_at": _utc_iso()})
            self._persist_queue_state()
            cache_path = job_dir / "stage_cache.json"
            cache_stages: dict[str, Any] = dict((_read_json(cache_path, {}) or {}).get("stages") or {})
            inv = 0 if force_clean else (STAGE_ORDER.index(rerun_from_stage) if rerun_from_stage in STAGE_ORDER else len(STAGE_ORDER))
            try:
                mode, dur = brief["mode"], float(brief["duration_sec"])
                s1 = {"mode": mode, "script_ar": str(brief.get("script_ar") or brief.get("script") or ""), "brief_text": str(brief.get("brief_text") or ""), "duration_sec": dur, "persona": str(brief.get("persona") or "confident_modern_iraqi"), "pace": str(brief.get("pace") or "balanced"), "project_terms": list(brief.get("project_terms") or []), "custom_lexicon": dict(brief.get("custom_lexicon") or {}), "audio_path": str(brief.get("audio_path") or brief.get("voiceover_path") or "")}
                h1 = _sha256_json(s1)
                out1 = self._run_stage(job_id, "1_script_asr", h1, cache_stages, cache_path, inv, cancel_event, False, lambda: self._stage1_script_asr(s1))
                ap = {"music_archetype": str(brief.get("music_archetype") or ""), "music_mood": str(brief.get("music_mood") or ""), "music_path": str(brief.get("music_path") or ""), "music_vol": brief.get("music_vol"), "voice_purify": bool(brief.get("voice_purify", True)), "foley_enabled": bool(brief.get("foley_enabled", True)), "text_animation": str(brief.get("text_animation") or "mask_rise"), "target_lufs": float(brief.get("target_lufs", -14.0)), "use_external_tts": bool(brief.get("use_external_tts", False)), "audio_path": s1["audio_path"]}
                h2 = _sha256_json({"h1": h1, "audio_params": ap})
                out2 = self._run_stage(job_id, "2_parallel_audio", h2, cache_stages, cache_path, inv, cancel_event, False, lambda: self._stage2_parallel_audio(s1, out1, ap, cancel_event))
                hero_p = self._resolve_hero_html(str(brief.get("custom_html_path") or "")) if mode == "hero" else None
                vis = {"mode": mode, "template_id": str(brief.get("template_id") or "auto"), "style_pack": str(brief.get("style_pack") or ""), "palette": brief.get("palette") or {}, "headline_ar": str(brief.get("headline_ar") or ""), "subhead_ar": str(brief.get("subhead_ar") or ""), "cta_ar": str(brief.get("cta_ar") or ""), "glb_asset": str(brief.get("glb_asset") or ""), "custom_html_path": str(brief.get("custom_html_path") or ""), "hero_fp": f"{hero_p.stat().st_size}:{int(hero_p.stat().st_mtime_ns)}" if hero_p else "", "width": int(brief.get("width") or 1080), "height": int(brief.get("height") or 1920), "extra_visual": {k: v for k, v in brief.items() if k not in _NON_VISUAL_KEYS}}
                h3 = _sha256_json({"h1": h1, "h2": h2, "visual_params": vis})
                out3 = self._run_stage(job_id, "3_scene_compile", h3, cache_stages, cache_path, inv, cancel_event, False, lambda: self._stage3_scene_compile(brief, out1, out2, job_dir))
                with self._lock: self._jobs[job_id]["artifacts"]["scene_html_path"] = out3["scene_html_path"]
                self._refresh_urls(job_id)
                h4a = _sha256_json({"h3": h3, "profile": "preview_30fps"})
                out4a = self._run_stage(job_id, "4a_draft_preview", h4a, cache_stages, cache_path, inv, cancel_event, True, lambda: self._stage4_render("preview", job_id, pid, wid, brief, job_dir, out1, out2, out3, cancel_event))
                with self._lock: self._jobs[job_id]["artifacts"].update({"draft_mp4_path": out4a.get("draft_mp4_path", ""), "preflight_path": out4a.get("preflight_path", "")})
                self._refresh_urls(job_id)
                if not target_master:
                    with get_project_lock(pid): self._finish_status(job_id, run_seq, "draft_ready", "Draft preview ready for review")
                    return
                h4b = _sha256_json({"h3": h3, "profile": "master_60fps_180deg"})
                out4b = self._run_stage(job_id, "4b_master_60fps", h4b, cache_stages, cache_path, inv, cancel_event, True, lambda: self._stage4_render("master", job_id, pid, wid, brief, job_dir, out1, out2, out3, cancel_event))
                with get_project_lock(pid):
                    with self._lock: self._jobs[job_id]["artifacts"].update({"master_mp4_path": out4b.get("master_mp4_path", ""), "qa_report": out4b.get("qa_report")})
                    self._refresh_urls(job_id)
                    self._finish_status(job_id, run_seq, "completed", "Master 60fps render completed")
            except JobCancelledError: self._finish_status(job_id, run_seq, "cancelled", "Cancelled by user")
            except Exception as exc: self._finish_status(job_id, run_seq, "failed", f"Failed: {exc}", str(exc))

    def _stage1_script_asr(self, s1: dict[str, Any]) -> dict[str, Any]:
        corrected, corr_count, ortho_score, prosody = s1["script_ar"], 0, 1.0, {"clause_count": 0, "clauses": []}
        try:
            import iraqi_asr_prosody as iap
            corr = iap.correct_iraqi_transcript(s1["script_ar"], project_terms=s1["project_terms"] or None, custom_lexicon=s1["custom_lexicon"] or None)
            corrected, corr_count, ortho_score = str(corr.get("text") or corrected), int(corr.get("correction_count") or 0), float(corr.get("iraqi_orthography_score") or 1.0)
            prosody = iap.direct_iraqi_prosody(corrected, persona=s1["persona"], pace=s1["pace"])
        except Exception: pass
        return {"mode": s1["mode"], "duration_sec": s1["duration_sec"], "corrected_script_ar": corrected, "correction_count": corr_count, "iraqi_orthography_score": ortho_score, "prosody": prosody}

    def _stage2_parallel_audio(self, s1: dict[str, Any], out1: dict[str, Any], ap: dict[str, Any], cancel_event: threading.Event) -> dict[str, Any]:
        def _vocal() -> dict[str, Any]:
            if ap["use_external_tts"]: self.api_pacer.wait(cancel_event)
            return {"voice_purify": ap["voice_purify"], "target_lufs": ap["target_lufs"], "clause_count": len((out1.get("prosody") or {}).get("clauses") or []), "audio_path": ap["audio_path"]}
        def _music() -> dict[str, Any]:
            try:
                import music_intelligence as mi
                arch = dict(mi.MUSIC_ARCHETYPES[ap["music_archetype"]]) if ap["music_archetype"] in mi.MUSIC_ARCHETYPES else mi.classify_music_archetype(s1["brief_text"] or ap["music_mood"], transcript_text=out1.get("corrected_script_ar", ""))
                spec = mi.build_score_candidates_spec(arch["id"], duration_sec=out1["duration_sec"])
                return {"archetype_id": arch["id"], "bpm_range": arch.get("bpm_range"), "target_music_vol": arch.get("target_music_vol"), "section_count": len((spec.get("composition_plan") or {}).get("sections") or [])}
            except Exception: return {"archetype_id": ap["music_archetype"] or "psychology_wisdom_podcast", "fallback": True}
        def _foley() -> dict[str, Any]:
            if not ap["foley_enabled"]: return {"enabled": False, "cue": None}
            try:
                import sound_design_engine as sde
                anim = ap["text_animation"] if ap["text_animation"] in sde.TEXT_ANIMATION_SFX_RULES else "mask_rise"
                rec = sde.recommend_sfx_for_text_animation(anim, under_voiceover=True, data_dir=self.data_dir)
                return {"enabled": True, "animation_type": anim, "chosen": rec.get("chosen"), "recommended_gain_db": rec.get("recommended_gain_db")}
            except Exception: return {"enabled": True, "animation_type": ap["text_animation"], "chosen": None, "fallback": True}
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="turbo-audio") as pool:
            fv, fm, ff = pool.submit(_vocal), pool.submit(_music), pool.submit(_foley)
            return {"vocal_plan": fv.result(), "music_plan": fm.result(), "foley_plan": ff.result(), "audio_path": ap["audio_path"]}

    def _stage3_scene_compile(self, brief: dict[str, Any], out1: dict[str, Any], out2: dict[str, Any], job_dir: Path) -> dict[str, Any]:
        job_dir.mkdir(parents=True, exist_ok=True)
        if brief["mode"] == "hero":
            resolved = self._resolve_hero_html(str(brief.get("custom_html_path") or ""))
            if resolved is None: raise FileNotFoundError(f"Hero scene HTML not found: {brief.get('custom_html_path')!r}")
            scene_html = resolved if resolved.is_relative_to(self.data_dir.resolve()) else Path(shutil.copy2(resolved, job_dir / resolved.name))
            return {"mode": "hero", "scene_html_path": str(scene_html), "scene_dir": str(scene_html.parent), "scene_name": scene_html.name}
        cbrief = {**brief, "script_ar": out1.get("corrected_script_ar") or brief.get("script_ar", ""), "music_archetype": (out2.get("music_plan") or {}).get("archetype_id", "")}
        try:
            import turbo_templates as tt
            compiled = tt.compile_turbo_scene_html(tt.normalize_turbo_brief(cbrief) if hasattr(tt, "normalize_turbo_brief") else cbrief, job_dir)
        except ImportError: compiled = _fallback_compile_scene(cbrief, job_dir)
        if isinstance(compiled, dict):
            raw = next((compiled.get(k) for k in ("html_path", "scene_html_path", "scene_path", "path", "file") if compiled.get(k)), None)
            scene_html = (Path(raw) if Path(raw).is_absolute() else job_dir / raw) if raw else (job_dir / str(compiled.get("scene_name") or "scene.html"))
            if not raw and compiled.get("html"): scene_html.write_text(str(compiled["html"]), encoding="utf-8")
            tpl_id = str(compiled.get("template_id") or brief.get("template_id") or "auto")
        elif isinstance(compiled, (str, Path)):
            s = str(compiled); scene_html = (job_dir / "scene.html") if s.lstrip().startswith("<") else Path(s)
            if s.lstrip().startswith("<"): scene_html.write_text(s, encoding="utf-8")
            tpl_id = str(brief.get("template_id") or "auto")
        else: raise RuntimeError("compile_turbo_scene_html returned unsupported type")
        return {"mode": "turbo", "template_id": tpl_id, "scene_html_path": str(scene_html.resolve()), "scene_dir": str(scene_html.resolve().parent), "scene_name": scene_html.name}

    def _stage4_render(self, kind: str, job_id: str, pid: str, wid: str, brief: dict[str, Any], job_dir: Path, out1: dict[str, Any], out2: dict[str, Any], out3: dict[str, Any], cancel_event: threading.Event) -> dict[str, Any]:
        fps, dur = (30 if kind == "preview" else 60), float(brief["duration_sec"])
        out_mp4, preflight = job_dir / ("draft_preview.mp4" if kind == "preview" else "master_60fps.mp4"), job_dir / "preflight_16.png"
        ctx = {"job_id": job_id, "project_id": pid, "work_id": wid, "kind": kind, "brief": brief, "job_dir": job_dir, "scene_dir": Path(out3["scene_dir"]), "scene_name": out3["scene_name"], "scene_html_path": Path(out3["scene_html_path"]), "out_mp4": out_mp4, "preflight_png": preflight, "audio_path": str(out2.get("audio_path") or ""), "duration_sec": dur, "fps": fps, "frames": max(1, int(round(dur * fps))), "width": int(brief.get("width") or 1080), "height": int(brief.get("height") or 1920), "cancel_event": cancel_event, "stages": {"1_script_asr": out1, "2_parallel_audio": out2, "3_scene_compile": out3}}
        res = self._render_fn(kind, ctx) or {}
        if cancel_event.is_set(): raise JobCancelledError("Cancelled during render")
        mp4 = Path(res.get("out_mp4") or res.get("draft_mp4_path" if kind == "preview" else "master_mp4_path") or out_mp4)
        if kind == "preview":
            sheet = Path(res.get("preflight_png") or res.get("preflight_path") or preflight)
            return {"draft_mp4_path": str(mp4), "preflight_path": str(sheet) if sheet.is_file() else "", "fps": 30, "meta": res}
        qa_report = None
        if mp4.is_file():
            try:
                import export_qa
                qa = export_qa.inspect_export(mp4)
                qa_report = {k: qa.get(k) for k in ("status", "passed", "warnings", "failures", "summary_ar")}
            except Exception as exc: qa_report = {"status": "error", "passed": False, "error": str(exc)}
        return {"master_mp4_path": str(mp4), "fps": 60, "qa_report": qa_report, "meta": res}

    def _default_render(self, kind: str, ctx: dict[str, Any]) -> dict[str, Any]:
        cmd = ["node", str(self.root_dir / "render_shutter_3d.mjs"), "--root", str(ctx["scene_dir"]), "--entry", str(ctx["scene_name"]), "--out", str(ctx["out_mp4"]), "--fps", str(ctx["fps"]), "--frames", str(ctx["frames"]), "--width", str(ctx["width"]), "--height", str(ctx["height"])]
        cmd += (["--sheet", str(ctx["preflight_png"]), "--preview"] if kind == "preview" else ["--shutter", "180", "--subframes", "5", "--transition-subframes", "12"])
        if ctx.get("audio_path") and Path(str(ctx["audio_path"])).is_file(): cmd += ["--audio", str(ctx["audio_path"])]
        cancel_event, rt = ctx["cancel_event"], self._runtime[ctx["job_id"]]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        with self._lock: rt["proc"] = proc
        try:
            while proc.poll() is None:
                if cancel_event.is_set(): _terminate_proc(proc); raise JobCancelledError("Render subprocess terminated")
                time.sleep(0.05)
            stdout, stderr = proc.communicate()
            if proc.returncode != 0: raise RuntimeError(f"render_shutter_3d.mjs failed ({proc.returncode}): {(stderr or stdout).strip()[:300]}")
            return {"out_mp4": str(ctx["out_mp4"]), "preflight_png": str(ctx["preflight_png"]), "returncode": 0}
        finally:
            for pipe in (proc.stdout, proc.stderr):
                if pipe is not None:
                    try: pipe.close()
                    except Exception: pass
            with self._lock:
                if rt.get("proc") is proc: rt["proc"] = None


def get_turbo_scheduler(data_dir: str | Path | None = None, root_dir: str | Path | None = None) -> TurboScheduler:
    """Return process-wide singleton TurboScheduler keyed by resolved (data_dir, root_dir)."""
    root = Path(root_dir).expanduser().resolve() if root_dir else Path(__file__).resolve().parent
    data = Path(data_dir).expanduser().resolve() if data_dir is not None else Path((_read_json(Path.home() / ".config" / "sadeq-studio" / "runtime.json", {}) or {}).get("data_dir") or os.environ.get("SADEQ_DATA_DIR") or (root / "data")).expanduser().resolve()
    key = (str(data), str(root))
    with _SINGLETON_LOCK:
        inst = _SINGLETONS.get(key)
        if inst is None: inst = _SINGLETONS[key] = TurboScheduler(data, root)
        return inst
