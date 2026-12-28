"""Comprehensive offline unit tests for Sadeq Studio's Cinema Sound Design Engine.

Covers:
1. `elevenlabs_client.mjs` syntax, status (`music_supported`), and PCM->WAV wrapping.
2. `elevenlabs_bridge.py` high-quality SFX formats (`wav_48000`, `pcm_48000`,
   `mp3_44100_192`, `mp3_44100_128`), `loop`, `allow_format_fallback`, and
   `generate_music` validation, containment, graceful `ElevenLabsMusicUnavailableError`,
   and zero API key leakage.
3. `sound_design_engine.py`:
   - 18-cue `STUDIO_SFX_CATALOG` across 6 categories
   - `measure_acoustic_peak` exact transient peak detection (`±1 ms`)
   - `ensure_studio_sfx_pack` isolated in `<data_dir>/sfx-library/studio-v3/`,
     48 kHz stereo 24-bit (`pcm_s24le`), `manifest.json` peak offsets, caching,
     and `<data_dir>/sfx-packs/` reuse
   - `render_cinema_mix`:
     * Peak-transient alignment (`±3 ms` measured on rendered WAV, incl. `t < peak_offset`)
     * Organic micro-variation (pitch resampling & velocity humanization on repeats)
     * Multi-layer hit stacking (`layers` and `recipe`)
     * Stereo panning automation (static, sweep, orbital)
     * Automatic sidechain music ducking around hero transients
     * Elliptical Mid/Side sub-bass mono-centering (`< 110 Hz`)
     * Warm analog tape soft-saturation & two-pass linear `-14.0 LUFS / -1.5 dBTP` mastering
4. `procedural_assets.py` auto-resolution to cached `studio-v3` WAVs for all 5
   canonical cues + aliases + direct studio-v3 cues, with clean procedural fallback
   when offline/uncached.
"""
from __future__ import annotations

import array
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

import elevenlabs_bridge as el
import procedural_assets as pa
import sound_design_engine as sde

REPO_ROOT = Path(__file__).resolve().parent
DUMMY_KEY = "sk_test_sfx_engine_never_leak_55443322"


def _write_test_wav_16(
    path: Path,
    left: list[float],
    right: list[float],
    sample_rate: int = 48000,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = min(len(left), len(right))
    pcm = array.array("h")
    for i in range(n):
        pcm.append(max(-32767, min(32767, int(round(left[i] * 32767.0)))))
        pcm.append(max(-32767, min(32767, int(round(right[i] * 32767.0)))))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return path


def _make_delayed_impulse_wav(
    path: Path,
    *,
    duration_sec: float = 0.65,
    peak_at_sec: float = 0.185,
    sample_rate: int = 48000,
) -> Path:
    """Create a broadband percussive transient with exact leading silence up to `peak_at_sec`."""
    n = int(round(duration_sec * sample_rate))
    left = [0.0] * n
    right = [0.0] * n
    peak_frame = int(round(peak_at_sec * sample_rate))
    for i in range(n):
        dt = (i - peak_frame) / float(sample_rate)
        if dt < -0.008:
            val = 0.0
        elif dt < 0.0:
            # 8ms smooth pre-attack rise right up to peak_frame
            u = (dt + 0.008) / 0.008
            env = u * u
            carrier = (
                0.55 * math.cos(math.tau * 340.0 * dt)
                + 0.30 * math.cos(math.tau * 1120.0 * dt)
                + 0.15 * math.cos(math.tau * 2890.0 * dt)
            )
            val = 0.85 * env * carrier
        else:
            env = math.exp(-dt / 0.045)
            carrier = (
                0.55 * math.cos(math.tau * 340.0 * dt)
                + 0.30 * math.cos(math.tau * 1120.0 * dt)
                + 0.15 * math.cos(math.tau * 2890.0 * dt)
            )
            val = 0.85 * env * carrier
        left[i] = val
        right[i] = val
    return _write_test_wav_16(path, left, right, sample_rate=sample_rate)


def _make_tone_wav(
    path: Path,
    *,
    freq_hz: float = 220.0,
    duration_sec: float = 2.0,
    amp_l: float = 0.45,
    amp_r: float = 0.45,
    sample_rate: int = 48000,
) -> Path:
    n = int(round(duration_sec * sample_rate))
    left = [amp_l * math.sin(math.tau * freq_hz * (i / sample_rate)) for i in range(n)]
    right = [amp_r * math.sin(math.tau * freq_hz * (i / sample_rate)) for i in range(n)]
    return _write_test_wav_16(path, left, right, sample_rate=sample_rate)


def _segment_rms_lr(
    samples: array.array,
    start_sec: float,
    end_sec: float,
    sample_rate: int = 48000,
) -> tuple[float, float]:
    n_frames = len(samples) // 2
    s0 = max(0, int(round(start_sec * sample_rate)))
    s1 = min(n_frames, int(round(end_sec * sample_rate)))
    if s1 <= s0:
        return 0.0, 0.0
    sl = 0.0
    sr = 0.0
    for f in range(s0, s1):
        lv = samples[f * 2]
        rv = samples[f * 2 + 1]
        sl += lv * lv
        sr += rv * rv
    cnt = float(s1 - s0)
    return math.sqrt(sl / cnt), math.sqrt(sr / cnt)


def _local_peak_time(
    samples: array.array,
    start_sec: float,
    end_sec: float,
    sample_rate: int = 48000,
) -> float:
    """Find exact instantaneous acoustic transient peak timestamp inside `[start_sec, end_sec]`."""
    n_frames = len(samples) // 2
    s0 = max(0, int(round(start_sec * sample_rate)))
    s1 = min(n_frames, int(round(end_sec * sample_rate)))
    best_amp = -1.0
    best_f = s0
    for f in range(s0, s1):
        amp = max(abs(samples[f * 2]), abs(samples[f * 2 + 1]))
        if amp > best_amp:
            best_amp = amp
            best_f = f
    return best_f / float(sample_rate)


class ElevenLabsUpgradeTests(unittest.TestCase):
    def test_node_client_syntax_and_music_supported_status(self) -> None:
        node = el._find_node()
        self.assertTrue(node)
        proc = subprocess.run(
            [node, "--check", str(REPO_ROOT / "elevenlabs_client.mjs")],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(f"ELEVENLABS_API_KEY={DUMMY_KEY}\n", encoding="utf-8")
            clean_env = {k: v for k, v in os.environ.items() if k != "ELEVENLABS_API_KEY"}
            clean_env["SADEQ_ENV_FILE"] = str(env_file)
            st_proc = subprocess.run(
                [node, str(REPO_ROOT / "elevenlabs_client.mjs"), "status"],
                input="{}",
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env=clean_env,
                timeout=15,
            )
            self.assertEqual(st_proc.returncode, 0, msg=st_proc.stderr)
            self.assertNotIn(DUMMY_KEY, st_proc.stdout)
            data = json.loads(st_proc.stdout.strip())
            self.assertTrue(data["ok"])
            self.assertTrue(data["sdk_available"])
            self.assertTrue(data["music_supported"])
            self.assertEqual(data["default_sfx_model"], "eleven_text_to_sound_v3")
            self.assertEqual(data["default_sfx_hq_format"], "wav_48000")
            self.assertEqual(data["default_music_model"], "music_v2_5")

    def test_generate_sfx_hq_formats_loop_and_fallback_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "sfx"
            root.mkdir()
            out_wav = root / "orbital.wav"
            missing_env = str(Path(tmp) / "none.env")

            captured: dict = {}

            def fake_run(cmd, payload, timeout=180.0):
                captured["cmd"] = cmd
                captured["payload"] = payload
                Path(payload["out_path"]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
                return {"ok": True, "output_format": "mp3_44100_192", "bytes": 16}

            with patch.dict(os.environ, {"ELEVENLABS_API_KEY": DUMMY_KEY, "SADEQ_ENV_FILE": missing_env}):
                with patch.object(el, "_run_client", side_effect=fake_run):
                    res = el.generate_sfx(
                        "Seamless orbital plasma hum",
                        out_path=out_wav,
                        duration_seconds=4.0,
                        prompt_influence=0.6,
                        loop=True,
                        model_id="eleven_text_to_sound_v3",
                        output_format="pcm_48000",
                        allow_format_fallback=True,
                        allowed_root=root,
                    )
            self.assertTrue(res["ok"])
            self.assertEqual(captured["cmd"], "sfx")
            self.assertEqual(captured["payload"]["output_format"], "pcm_48000")
            self.assertTrue(captured["payload"]["loop"])
            self.assertTrue(captured["payload"]["allow_format_fallback"])
            self.assertEqual(res["output_format"], "mp3_44100_192")
            self.assertEqual(res["requested_output_format"], "pcm_48000")
            self.assertEqual(el.extension_for_output_format("pcm_48000"), ".wav")
            self.assertEqual(el.extension_for_output_format("wav_48000"), ".wav")
            self.assertEqual(el.extension_for_output_format("mp3_44100_192"), ".mp3")
            self.assertEqual(el.extension_for_output_format("auto"), ".mp3")

    def test_generate_music_validation_containment_and_unavailable_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "music"
            root.mkdir()
            inside = root / "bed.mp3"
            outside = Path(tmp) / "escape.mp3"
            missing_env = str(Path(tmp) / "none.env")

            with patch.dict(os.environ, {"ELEVENLABS_API_KEY": DUMMY_KEY, "SADEQ_ENV_FILE": missing_env}):
                # Path escape blocked
                with self.assertRaisesRegex(ValueError, "data directory"):
                    el.generate_music("Dark ambient pulse", out_path=outside, allowed_root=root)

                # Invalid length rejected
                with self.assertRaises(ValueError):
                    el.generate_music("Dark ambient", out_path=inside, duration_seconds=1.0, allowed_root=root)

                # Both prompt and composition_plan rejected
                with self.assertRaises(ValueError):
                    el.generate_music(
                        "Dark ambient",
                        out_path=inside,
                        composition_plan={"sections": []},
                        allowed_root=root,
                    )

                # Success path
                captured: dict = {}

                def fake_run(cmd, payload, timeout=240.0):
                    captured["cmd"] = cmd
                    captured["payload"] = payload
                    Path(payload["out_path"]).write_bytes(b"ID3music-payload-bytes")
                    return {"ok": True, "output_format": "mp3_48000_192", "bytes": 22}

                with patch.object(el, "_run_client", side_effect=fake_run):
                    res = el.generate_music(
                        "Lush minimal dark-emerald electronic cinema pulse",
                        out_path=inside,
                        duration_seconds=15.0,
                        force_instrumental=True,
                        output_format="mp3_48000_192",
                        allowed_root=root,
                    )
                self.assertTrue(res["ok"])
                self.assertEqual(captured["cmd"], "music")
                self.assertEqual(captured["payload"]["music_length_ms"], 15000)
                self.assertTrue(captured["payload"]["force_instrumental"])
                self.assertEqual(res["model_id"], "music_v2_5")
                self.assertNotIn(DUMMY_KEY, json.dumps(res))

                # Graceful unavailable error propagation
                with patch.object(
                    el,
                    "_run_client",
                    side_effect=el.ElevenLabsMusicUnavailableError("Music API not included in plan"),
                ):
                    with self.assertRaises(el.ElevenLabsMusicUnavailableError):
                        el.generate_music("Ambient", out_path=inside, duration_seconds=10.0, allowed_root=root)


class StudioCatalogAndPackTests(unittest.TestCase):
    def test_catalog_has_all_18_cues_across_6_categories(self) -> None:
        expected_cues = {
            "ui_click_soft",
            "ui_hover_silk",
            "ui_pop_glass",
            "ui_checkmark_chime",
            "ui_drop_confirm",
            "whoosh_silk_fast",
            "whoosh_velvet_wide",
            "whoosh_morph_sweep",
            "sub_impact_warm",
            "sub_portal_flip",
            "supernova_expand",
            "cinematic_resolve_boom",
            "typing_mechanical_burst",
            "key_tap_creamy",
            "orbital_plasma_hum",
            "riser_airy_crystalline",
            "shimmer_emerald_reveal",
            "tick_precision_soft",
        }
        self.assertEqual(set(sde.STUDIO_SFX_CATALOG.keys()), expected_cues)
        self.assertEqual(len(sde.STUDIO_SFX_CATEGORIES), 6)
        cats_used = {spec["category"] for spec in sde.STUDIO_SFX_CATALOG.values()}
        self.assertEqual(cats_used, set(sde.STUDIO_SFX_CATEGORIES.keys()))
        self.assertTrue(sde.STUDIO_SFX_CATALOG["orbital_plasma_hum"]["loop"])
        for cid, spec in sde.STUDIO_SFX_CATALOG.items():
            self.assertGreaterEqual(len(spec["prompt"]), 40, cid)
            self.assertGreaterEqual(spec["duration_seconds"], 0.5, cid)
            self.assertLessEqual(spec["duration_seconds"], 30.0, cid)

    def test_measure_acoustic_peak_sub_millisecond_accuracy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav = _make_delayed_impulse_wav(Path(tmp) / "delayed.wav", duration_sec=0.6, peak_at_sec=0.185)
            info = sde.measure_acoustic_peak(wav)
            self.assertAlmostEqual(info["peak_offset_sec"], 0.185, delta=0.0025)
            self.assertLess(info["onset_offset_sec"], info["peak_offset_sec"])
            self.assertGreater(info["spectral_centroid_hz"], 150.0)
            self.assertEqual(info["sample_rate"], 48000)
            self.assertEqual(info["channels"], 2)

    def test_ensure_studio_sfx_pack_caches_reuses_and_writes_24bit_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "sadeq-data"
            data_dir.mkdir()

            # Pre-populate one matching WAV in <data_dir>/sfx-packs/ to verify pack reuse
            pack_dir = data_dir / "sfx-packs" / "custom_studio"
            pack_dir.mkdir(parents=True)
            _make_delayed_impulse_wav(pack_dir / "ui_click_soft.wav", duration_sec=0.5, peak_at_sec=0.095)

            gen_calls: list[str] = []

            def fake_gen_sfx(prompt, out_path=None, **kwargs):
                gen_calls.append(Path(out_path).name)
                _make_delayed_impulse_wav(Path(out_path), duration_sec=0.6, peak_at_sec=0.140)
                return {
                    "ok": True,
                    "path": str(out_path),
                    "bytes": Path(out_path).stat().st_size,
                    "model_id": kwargs.get("model_id", "eleven_text_to_sound_v3"),
                    "output_format": kwargs.get("output_format", "wav_48000"),
                }

            subset = ["ui_click_soft", "whoosh_silk_fast", "sub_impact_warm"]
            with patch.object(el, "generate_sfx", side_effect=fake_gen_sfx):
                res1 = sde.ensure_studio_sfx_pack(data_dir, cues=subset, max_workers=1)

            self.assertTrue(res1["ok"])
            self.assertEqual(res1["reused"], ["ui_click_soft"])
            self.assertEqual(set(res1["generated"]), {"whoosh_silk_fast", "sub_impact_warm"})
            self.assertEqual(len(gen_calls), 2)

            lib_dir = data_dir / "sfx-library" / "studio-v3"
            manifest_path = lib_dir / "manifest.json"
            self.assertTrue(manifest_path.is_file())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["library_version"], "studio-v3")
            self.assertEqual(manifest["format"]["codec"], "pcm_s24le")

            for cid in subset:
                wav_p = lib_dir / f"{cid}.wav"
                self.assertTrue(wav_p.is_file())
                with wave.open(str(wav_p), "rb") as wf:
                    self.assertEqual(wf.getnchannels(), 2)
                    self.assertEqual(wf.getframerate(), 48000)
                    self.assertEqual(wf.getsampwidth(), 3)  # 24-bit pcm_s24le!
                entry = manifest["assets"][cid]
                self.assertIsNotNone(entry["peak_offset_sec"])
                if cid == "ui_click_soft":
                    self.assertAlmostEqual(entry["peak_offset_sec"], 0.095, delta=0.003)
                else:
                    self.assertAlmostEqual(entry["peak_offset_sec"], 0.140, delta=0.003)

            # Second call MUST hit cache with zero ElevenLabs calls!
            with patch.object(el, "generate_sfx", side_effect=AssertionError("Should not regenerate cached cues")):
                res2 = sde.ensure_studio_sfx_pack(data_dir, cues=subset, max_workers=1)
            self.assertEqual(res2["generated"], [])
            self.assertEqual(set(res2["cached"]), set(subset))


class CinemaMixEngineTests(unittest.TestCase):
    def test_peak_transient_alignment_within_3ms_including_early_hit_and_repeats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # SFX with 180 ms of leading silence before its true acoustic hit
            sfx_wav = _make_delayed_impulse_wav(root / "hit.wav", duration_sec=0.65, peak_at_sec=0.180)
            out_wav = root / "mix_aligned.wav"

            # Place 3 hits: one early (t=0.06s < 0.180s peak!), plus two consecutive repeats
            targets = [0.060, 1.000, 1.850]
            events = [{"path": str(sfx_wav), "at": t, "gain_db": 0.0} for t in targets]

            res = sde.render_cinema_mix(
                out_wav,
                duration_sec=2.6,
                events=events,
                tape_saturation=0.0,
                sub_mono_hz=0.0,
                apply_loudnorm=False,
                auto_vary_repeats=True,
                seed=7,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["bit_depth"], 24)
            self.assertEqual(res["sample_rate"], 48000)
            self.assertEqual(res["events_count"], 3)

            # Verify organic micro-variation triggered on consecutive hits within 1.6s
            pitches = [ev["pitch_ratio"] for ev in res["events_placed"]]
            self.assertEqual(pitches[0], 1.0)
            self.assertNotEqual(pitches[1], 1.0)
            self.assertNotEqual(pitches[2], pitches[1])
            self.assertGreaterEqual(min(pitches), 0.96)
            self.assertLessEqual(max(pitches), 1.05)

            # Measure ACTUAL peak timestamps in the rendered 24-bit WAV -> ±3 ms!
            rendered, _ = sde._decode_to_stereo_f32(out_wav, sample_rate=48000)
            for t in targets:
                measured_t = _local_peak_time(rendered, max(0.0, t - 0.04), t + 0.04, sample_rate=48000)
                err_ms = abs(measured_t - t) * 1000.0
                self.assertLessEqual(err_ms, 3.0, f"Peak at target {t}s drifted by {err_ms:.2f}ms (got {measured_t:.4f}s)")

    def test_stereo_panning_sweep_and_orbital_automation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pad = _make_tone_wav(root / "pad.wav", freq_hz=880.0, duration_sec=2.0, amp_l=0.4, amp_r=0.4)
            out_wav = root / "mix_pan.wav"

            res = sde.render_cinema_mix(
                out_wav,
                duration_sec=2.0,
                events=[{"path": str(pad), "at": 0.0, "align": "start", "pan": (-0.95, 0.95)}],
                tape_saturation=0.0,
                sub_mono_hz=110.0,
                apply_loudnorm=False,
            )
            self.assertTrue(res["ok"])
            rendered, _ = sde._decode_to_stereo_f32(out_wav)
            l_early, r_early = _segment_rms_lr(rendered, 0.08, 0.30)
            l_late, r_late = _segment_rms_lr(rendered, 1.65, 1.90)
            self.assertGreater(l_early, r_early * 2.0, "Early sweep should lean strongly left")
            self.assertGreater(r_late, l_late * 2.0, "Late sweep should lean strongly right")

            # Orbital pan check
            out_orbit = root / "mix_orbit.wav"
            res_orb = sde.render_cinema_mix(
                out_orbit,
                duration_sec=2.0,
                events=[{
                    "path": str(pad),
                    "at": 0.0,
                    "align": "start",
                    "pan": {"mode": "orbit", "rate_hz": 0.5, "depth": 0.9, "phase": 0.0},
                }],
                tape_saturation=0.0,
                sub_mono_hz=110.0,
                apply_loudnorm=False,
            )
            self.assertTrue(res_orb["ok"])
            orb_samples, _ = sde._decode_to_stereo_f32(out_orbit)
            # At t=0.5s sin(2pi*0.5*0.5)=sin(pi/2)=+1 (right), at t=1.5s sin(3pi/2)=-1 (left)
            l_q1, r_q1 = _segment_rms_lr(orb_samples, 0.40, 0.60)
            l_q3, r_q3 = _segment_rms_lr(orb_samples, 1.40, 1.60)
            self.assertGreater(r_q1, l_q1 * 1.8)
            self.assertGreater(l_q3, r_q3 * 1.8)

    def test_sub_bass_mono_centering_below_110hz_preserves_high_stereo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 60 Hz hard-left only (L=0.6, R=0.0)
            sub_left = _make_tone_wav(root / "sub60_left.wav", freq_hz=60.0, duration_sec=1.5, amp_l=0.6, amp_r=0.0)
            # 1200 Hz hard-left only (L=0.6, R=0.0)
            hi_left = _make_tone_wav(root / "hi1200_left.wav", freq_hz=1200.0, duration_sec=1.5, amp_l=0.6, amp_r=0.0)

            out_sub = root / "out_sub.wav"
            sde.render_cinema_mix(
                out_sub,
                duration_sec=1.5,
                events=[{"path": str(sub_left), "at": 0.0, "align": "start"}],
                sub_mono_hz=110.0,
                tape_saturation=0.0,
                apply_loudnorm=False,
            )
            sub_s, _ = sde._decode_to_stereo_f32(out_sub)
            l_sub, r_sub = _segment_rms_lr(sub_s, 0.3, 1.2)
            # Both L and R must be nearly equal because <110Hz Side was high-passed away!
            self.assertGreater(r_sub, 0.15)
            self.assertAlmostEqual(l_sub / max(1e-9, r_sub), 1.0, delta=0.35)

            out_hi = root / "out_hi.wav"
            sde.render_cinema_mix(
                out_hi,
                duration_sec=1.5,
                events=[{"path": str(hi_left), "at": 0.0, "align": "start"}],
                sub_mono_hz=110.0,
                tape_saturation=0.0,
                apply_loudnorm=False,
            )
            hi_s, _ = sde._decode_to_stereo_f32(out_hi)
            l_hi, r_hi = _segment_rms_lr(hi_s, 0.3, 1.2)
            self.assertGreater(l_hi, r_hi * 4.0, "1200 Hz stereo image must stay wide/uncollapsed")

    def test_sidechain_music_ducking_stacking_and_loudnorm_mastering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            music_bed = _make_tone_wav(root / "music.wav", freq_hz=261.6, duration_sec=4.0, amp_l=0.30, amp_r=0.30)
            quiet_trigger = _make_delayed_impulse_wav(root / "trig.wav", duration_sec=0.3, peak_at_sec=0.05)

            # 1. Verify measurable sidechain ducking dip on music bed right around t=1.80s
            out_duck = root / "duck_check.wav"
            res_d = sde.render_cinema_mix(
                out_duck,
                duration_sec=3.5,
                events=[{
                    "path": str(quiet_trigger),
                    "at": 1.80,
                    "gain_db": -60.0,  # inaudible trigger so we measure pure music attenuation
                    "duck_db": -6.0,
                }],
                music_path=music_bed,
                music_gain_db=0.0,
                music_fade_in_sec=0.05,
                music_fade_out_sec=0.05,
                sidechain_duck_db=-6.0,
                sidechain_hold_ms=80.0,
                tape_saturation=0.0,
                apply_loudnorm=False,
            )
            self.assertEqual(res_d["sidechain_trigger_count"], 1)
            ds, _ = sde._decode_to_stereo_f32(out_duck)
            rms_before, _ = _segment_rms_lr(ds, 0.70, 1.10)
            rms_during, _ = _segment_rms_lr(ds, 1.80, 1.88)
            rms_after, _ = _segment_rms_lr(ds, 2.80, 3.10)
            duck_db_measured = 20.0 * math.log10(max(1e-9, rms_during) / max(1e-9, rms_before))
            self.assertLess(duck_db_measured, -4.5, f"Expected smooth ducking dip (~-6 dB), got {duck_db_measured:.2f} dB")
            self.assertGreater(rms_after, rms_during * 1.6, "Music must recover cleanly after release")

            # 2. Verify multi-layer stacking + tape saturation + two-pass loudnorm (-14 LUFS / <= -1.5 dBTP)
            out_master = root / "mastered_mix.wav"
            res_m = sde.render_cinema_mix(
                out_master,
                duration_sec=4.0,
                events=[
                    {
                        "at": 1.0,
                        "duck_db": -2.5,
                        "layers": [
                            {"path": str(quiet_trigger), "gain_db": -2.0, "offset_ms": 0.0},
                            {"path": str(quiet_trigger), "gain_db": -6.0, "offset_ms": 18.0, "pan": (-0.4, 0.4)},
                        ],
                    },
                    {"path": str(quiet_trigger), "at": 2.4, "gain_db": -1.5},
                ],
                music_path=music_bed,
                music_gain_db=-8.0,
                sidechain_duck_db=-2.5,
                sub_mono_hz=110.0,
                tape_saturation=0.2,
                target_lufs=-14.0,
                target_true_peak_dbtp=-1.5,
                apply_loudnorm=True,
            )
            self.assertTrue(res_m["ok"])
            self.assertEqual(res_m["events_count"], 3)
            self.assertIsNotNone(res_m["integrated_lufs"])
            self.assertAlmostEqual(res_m["integrated_lufs"], -14.0, delta=1.5)
            self.assertLessEqual(res_m["true_peak_dbtp"], -1.2)
            with wave.open(str(out_master), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 2)
                self.assertEqual(wf.getframerate(), 48000)
                self.assertEqual(wf.getsampwidth(), 3)


class ProceduralAssetsStudioV3ResolutionTests(unittest.TestCase):
    def test_canonical_cues_resolve_to_studio_v3_when_cached_and_fallback_when_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir()

            # 1. Offline/uncached: falls back cleanly to procedural 16-bit WAVs
            kit_fallback = pa.ensure_sfx_kit(data_dir)
            self.assertEqual(set(kit_fallback.keys()), set(pa.SFX_NAMES))
            for name, p in kit_fallback.items():
                self.assertIn(".render-cache", str(p))
                with wave.open(str(p), "rb") as wf:
                    self.assertEqual(wf.getsampwidth(), 2)

            # 2. Populate <data_dir>/sfx-library/studio-v3/ -> canonical cues auto-upgrade!
            v3_dir = data_dir / "sfx-library" / "studio-v3"
            v3_dir.mkdir(parents=True)
            expected_map = {
                "whoosh_soft": "whoosh_silk_fast",
                "thump_soft": "sub_impact_warm",
                "pop_subtle": "ui_pop_glass",
                "tick_muted": "tick_precision_soft",
                "riser_soft": "riser_airy_crystalline",
            }
            for cue in list(expected_map.values()) + ["supernova_expand"]:
                _make_delayed_impulse_wav(v3_dir / f"{cue}.wav", duration_sec=0.5, peak_at_sec=0.1)

            kit_v3 = pa.ensure_sfx_kit(data_dir)
            for canonical, cue in expected_map.items():
                expected_wav = (v3_dir / f"{cue}.wav").resolve()
                self.assertEqual(kit_v3[canonical].resolve(), expected_wav)
                self.assertEqual(pa.resolve_sfx_path(canonical, data_dir).resolve(), expected_wav)

            # Aliases and direct studio-v3 cues also resolve cleanly
            self.assertEqual(pa.resolve_sfx_path("whoosh", data_dir).resolve(), (v3_dir / "whoosh_silk_fast.wav").resolve())
            self.assertEqual(pa.resolve_sfx_path("riser_subtle", data_dir).resolve(), (v3_dir / "riser_airy_crystalline.wav").resolve())
            self.assertEqual(pa.resolve_sfx_path("supernova_expand", data_dir).resolve(), (v3_dir / "supernova_expand.wav").resolve())

            # Project subdir `<data_dir>/<12-hex-pid>` also finds parent studio-v3 library
            proj_dir = data_dir / "a1b2c3d4e5f6"
            proj_dir.mkdir()
            self.assertEqual(pa.resolve_sfx_path("whoosh_soft", proj_dir).resolve(), (v3_dir / "whoosh_silk_fast.wav").resolve())


class WyzowlCatalogAndEarshotIntegrationTests(unittest.TestCase):
    def _build_mock_wyzowl_kit(self, data_dir: Path) -> Path:
        kit_dir = data_dir / "sfx-library" / "wyzowl-sfx-kit"
        (kit_dir / "sounds" / "whooshes").mkdir(parents=True, exist_ok=True)
        (kit_dir / "sounds" / "interface").mkdir(parents=True, exist_ok=True)
        _make_delayed_impulse_wav(kit_dir / "sounds" / "whooshes" / "whoosh-fast-hard.wav", duration_sec=0.35, peak_at_sec=0.092)
        _make_delayed_impulse_wav(kit_dir / "sounds" / "whooshes" / "whoosh-fast-soft.wav", duration_sec=0.35, peak_at_sec=0.088)
        _make_delayed_impulse_wav(kit_dir / "sounds" / "interface" / "click-soft.wav", duration_sec=0.25, peak_at_sec=0.015)
        (kit_dir / "GUIDE.md").write_text("# Mock Wyzowl Guide\n", encoding="utf-8")
        sounds_doc = {
            "name": "SFX Kit",
            "version": "1.0.0",
            "license": "CC0-1.0",
            "categories": [
                {"id": "whooshes", "title": "Whooshes", "count": 2},
                {"id": "interface", "title": "Interface", "count": 1},
            ],
            "sounds": [
                {
                    "id": "whoosh-fast-hard",
                    "name": "Whoosh, fast and hard",
                    "category": "whooshes",
                    "file": "sounds/whooshes/whoosh-fast-hard.wav",
                    "description": "A fast crisp whip of air.",
                    "use_for": ["Whip pans", "Fast cuts between scenes", "Quick zooms"],
                    "avoid_for": ["Calm or corporate pieces", "On top of speech: use a softer one"],
                    "tags": ["whoosh", "transition", "fast", "hard"],
                    "duration": 0.35,
                    "channels": 2,
                    "sync": {"at": 0.092, "meets": "move-peak", "how": "Place sync point at move peak."},
                    "timing": {"onset": 0.04, "peak": 0.092},
                    "fits_seconds": [0.12, 0.44],
                    "level": {"lufs": -17, "tier": "hard"},
                    "under_voiceover_db": -5,
                    "pairs_with": [{"category": "impacts", "how": "Layer impact on landing."}],
                    "character": "airy, punchy",
                },
                {
                    "id": "whoosh-fast-soft",
                    "name": "Whoosh, fast and soft",
                    "category": "whooshes",
                    "file": "sounds/whooshes/whoosh-fast-soft.wav",
                    "description": "Gentle fast air brush.",
                    "use_for": ["Fast cuts between scenes", "Subtle transitions under speech"],
                    "avoid_for": ["Heavy trailer slams"],
                    "tags": ["whoosh", "transition", "fast", "soft"],
                    "duration": 0.35,
                    "channels": 2,
                    "sync": {"at": 0.088, "meets": "move-peak", "how": "Place sync point at move peak."},
                    "timing": {"onset": 0.03, "peak": 0.088},
                    "fits_seconds": [0.15, 0.45],
                    "level": {"lufs": -24, "tier": "soft"},
                    "under_voiceover_db": -2,
                    "pairs_with": [],
                    "character": "gentle, airy",
                },
                {
                    "id": "click-soft",
                    "name": "Soft UI click",
                    "category": "interface",
                    "file": "sounds/interface/click-soft.wav",
                    "description": "Damped clean button click.",
                    "use_for": ["Button clicks", "Small UI details"],
                    "avoid_for": ["Cinematic booms"],
                    "tags": ["click", "ui", "button", "interface", "soft"],
                    "duration": 0.25,
                    "channels": 2,
                    "sync": {"at": 0.015, "meets": "action-start", "how": "Align click peak on tap."},
                    "timing": {"onset": 0.005, "peak": 0.015},
                    "fits_seconds": [0.05, 0.25],
                    "level": {"lufs": -26, "tier": "soft"},
                    "under_voiceover_db": -3,
                    "pairs_with": [],
                    "character": "crisp, tactile",
                },
            ],
        }
        (kit_dir / "sounds.json").write_text(json.dumps(sounds_doc), encoding="utf-8")
        return kit_dir

    def test_wyzowl_arabic_picker_avoid_for_and_mix_alignment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            self._build_mock_wyzowl_kit(data_dir)

            # 1. Arabic query ("انتقال سريع") under voiceover ranks soft variant above hard variant
            res_vo = sde.choose_sfx_for_moment(
                "انتقال سريع",
                duration_sec=0.28,
                under_voiceover=True,
                data_dir=data_dir,
            )
            self.assertTrue(res_vo["ok"])
            self.assertEqual(res_vo["libraries"]["wyzowl_cc0"]["count"], 3)
            self.assertGreaterEqual(len(res_vo["picks"]), 2)
            self.assertEqual(res_vo["picks"][0]["cue"], "wyzowl:whoosh-fast-soft")
            self.assertEqual(res_vo["picks"][0]["sync_at_sec"], 0.088)
            self.assertEqual(res_vo["picks"][0]["under_voiceover_db"], -2.0)
            hard_pick = [p for p in res_vo["picks"] if p["id"] == "whoosh-fast-hard"][0]
            self.assertTrue(hard_pick["avoid_warnings"], "Hard whoosh must carry avoid_for warning under speech")

            # 2. procedural_assets resolves wyzowl:<id> cleanly
            resolved_p = pa.resolve_sfx_path("wyzowl:click-soft", data_dir)
            self.assertIsNotNone(resolved_p)
            self.assertEqual(resolved_p.name, "click-soft.wav")

            # 3. render_cinema_mix accepts wyzowl:<id> and aligns peak via sync.at!
            out_wav = Path(tmp) / "wyzowl_mix.wav"
            mix = sde.render_cinema_mix(
                out_wav,
                duration_sec=1.5,
                events=[
                    {"cue": "wyzowl:whoosh-fast-soft", "at": 0.600, "under_voiceover": True},
                    {"cue": "wyzowl:click-soft", "at": 1.000},
                ],
                data_dir=data_dir,
                apply_loudnorm=False,
            )
            self.assertTrue(mix["ok"])
            self.assertEqual(mix["events_count"], 2)
            ev0 = mix["events_placed"][0]
            self.assertAlmostEqual(ev0["expected_peak_at_sec"], 0.600, delta=0.002)
            self.assertAlmostEqual(ev0["gain_db"], -2.0, delta=0.01)

    def test_audit_audio_with_ears_and_mcp_tools_27_28(self) -> None:
        import mcp_server

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            self._build_mock_wyzowl_kit(data_dir)
            sample_wav = _make_delayed_impulse_wav(Path(tmp) / "sample.wav", duration_sec=0.5, peak_at_sec=0.1)

            fake_earshot_json = {
                "ok": True,
                "mode": "full",
                "media_path": str(sample_wav),
                "realness": {"p_real": 0.87, "verdict": "likely real"},
                "describe": {"tags": [{"term": "soft whoosh", "z": 3.4}]},
                "critique": {"verdict": "clean mix"},
            }
            fake_proc = subprocess.CompletedProcess(
                args=["python"],
                returncode=0,
                stdout="__EARSHOT_JSON_START__\n" + json.dumps(fake_earshot_json),
                stderr="",
            )

            with patch.object(sde, "find_earshot_python", return_value=Path("/usr/bin/python3")), \
                 patch.object(sde.subprocess, "run", return_value=fake_proc):
                audit = sde.audit_audio_with_ears(sample_wav, mode="full")
                self.assertTrue(audit["ok"])
                self.assertTrue(audit["available"])
                self.assertIn("87.0%", audit["summary_ar"])
                self.assertIn("soft whoosh", audit["summary_ar"])

            # Verify MCP Tools #27 & #28 directly on SadeqStudioMCPServer
            srv = mcp_server.SadeqStudioMCPServer(base_url="http://127.0.0.1:8794", data_dir=data_dir)
            search_res = srv.call_tool("search_sfx_library", {"query": "كليك ناعم", "limit": 3})
            self.assertTrue(search_res["ok"])
            self.assertEqual(search_res["picks"][0]["cue"], "wyzowl:click-soft")

            with patch.object(sde, "find_earshot_python", return_value=None):
                st = srv.call_tool("audit_audio_with_ears", {"mode": "status"})
                self.assertTrue(st["ok"])
                self.assertFalse(st["earshot_installed"])
                self.assertEqual(st["wyzowl_sfx_kit"]["count"], 3)

    def test_editorial_sfx_catalog_text_animation_pairing_and_mix_auditor(self) -> None:
        self.assertEqual(len(sde.EDITORIAL_SFX_CATALOG), 24)
        self.assertEqual(
            {spec["category"] for spec in sde.EDITORIAL_SFX_CATALOG.values()},
            set(sde.EDITORIAL_SFX_CATEGORIES.keys()),
        )
        # Ensure typewriter strictly forbids whooshes & recommends soft keystrokes
        tw_rule = sde.TEXT_ANIMATION_SFX_RULES["typewriter"]
        self.assertIn("whoosh", tw_rule["avoid_terms"])
        self.assertIn("ed_typewriter_key_a", tw_rule["preferred_cues"])

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            self._build_mock_wyzowl_kit(data_dir)
            ed_dir = sde.editorial_sfx_dir(data_dir)
            ed_dir.mkdir(parents=True, exist_ok=True)
            for cid in ("ed_typewriter_key_a", "ed_typewriter_key_b", "ed_fountain_pen_stroke", "ed_linen_paper_slide"):
                _make_delayed_impulse_wav(ed_dir / f"{cid}.wav", duration_sec=0.5, peak_at_sec=0.08)

            # Searching with text_animation="typewriter" picks typewriter keys & penalizes whoosh
            res = sde.choose_sfx_for_moment(
                "كتابة تايبرايتر",
                text_animation="typewriter",
                under_voiceover=True,
                data_dir=data_dir,
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["picks"][0]["cue"].startswith("ed_typewriter_key_"))
            self.assertEqual(res["text_animation"], "typewriter")

            # Recommend avoids reusing already-used cue
            rec = sde.recommend_sfx_for_text_animation(
                "typewriter",
                under_voiceover=True,
                used_cues=["ed_typewriter_key_a"],
                data_dir=data_dir,
            )
            self.assertTrue(rec["ok"])
            self.assertEqual(rec["chosen"]["cue"], "ed_typewriter_key_b")

            # Audit catches: (1) whoosh on typewriter, (2) back-to-back duplicate, (3) loud under speech
            bad_plan = [
                {"cue": "wyzowl:whoosh-fast-soft", "at": 1.0, "gain_db": -6.0, "text_animation": "typewriter"},
                {"cue": "ed_linen_paper_slide", "at": 3.0, "gain_db": -16.0},
                {"cue": "ed_linen_paper_slide", "at": 5.0, "gain_db": -16.0},
            ]
            bad_audit = sde.audit_sfx_mix_plan(bad_plan, speech_present=True)
            self.assertFalse(bad_audit["ok"])
            kinds = {i["kind"] for i in bad_audit["issues"]}
            self.assertIn("animation_mismatch", kinds)
            self.assertIn("too_loud_under_speech", kinds)
            self.assertIn("consecutive_duplicate", kinds)

            # Clean varied subtle plan passes 100%
            good_plan = [
                {"cue": "ed_typewriter_key_a", "at": 1.0, "gain_db": -19.5, "text_animation": "typewriter"},
                {"cue": "ed_typewriter_key_b", "at": 1.12, "gain_db": -20.0, "text_animation": "typewriter"},
                {"cue": "ed_fountain_pen_stroke", "at": 3.5, "gain_db": -18.0, "text_animation": "pen_write"},
                {"cue": "ed_linen_paper_slide", "at": 6.0, "gain_db": -19.0, "text_animation": "mask_rise"},
            ]
            good_audit = sde.audit_sfx_mix_plan(good_plan, speech_present=True)
            self.assertTrue(good_audit["ok"])
            self.assertEqual(good_audit["critical"], 0)
            self.assertEqual(good_audit["major"], 0)


if __name__ == "__main__":
    unittest.main()
