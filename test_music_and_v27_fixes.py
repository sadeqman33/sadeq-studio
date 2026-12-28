"""Unit tests for Sadeq Studio v0.27.0:
  - music_intelligence (10 archetypes, Arabic/English classifier, 3-act composition plan,
    STFT evaluator rejecting clashing plucky/dropout tracks vs approving warm dialogue-safe scores,
    and frequency-selective vocal-pocket broadcast mixer)
  - ae_motion_kit.js v2.1 overscanned transitions (curtainWipeTransition, depthZoomTransition, softWashCurtain)
  - pro_matting_engine.py v2.1 chromatic upholstery trim & motion-safe lower-hand union
  - version metadata bumped cleanly to 0.27.0
"""
from __future__ import annotations

import json
import math
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

import launch_local
import music_intelligence as mi
import studio_taste_memory as stm


def _write_wav(path: Path, gen_fn, sr: int = 48000, dur: float = 12.0) -> None:
    n = int(sr * dur)
    buf = bytearray()
    for i in range(n):
        s = max(-0.95, min(0.95, gen_fn(i / sr)))
        v = int(s * 32767)
        buf += struct.pack("<hh", v, v)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


class MusicIntelligenceAndV27Tests(unittest.TestCase):
    def test_archetype_classification_arabic_and_english(self) -> None:
        a1 = mi.classify_music_archetype("الشيخ مشاري العفاسي يتحدث عن الزهد والرفاهية")
        self.assertEqual(a1["id"], "islamic_zuhd_scholar")
        self.assertIn("plucked oud solo", a1["banned_elements"])

        a2 = mi.classify_music_archetype("ياسر الحازمي بودكاست فنجان ثمانية — الملامة على الأعقل")
        self.assertEqual(a2["id"], "psychology_wisdom_podcast")
        self.assertIn("repetitive fast piano arpeggio", a2["banned_elements"])

        a3 = mi.classify_music_archetype("Apple 3D iPhone product keynote demo for Sadeq Studio")
        self.assertEqual(a3["id"], "tech_3d_product_keynote")

        self.assertGreaterEqual(len(mi.MUSIC_ARCHETYPES), 10)

    def test_3act_composition_plan_valid_durations(self) -> None:
        spec = mi.build_score_candidates_spec("islamic_zuhd_scholar", duration_sec=15.0, climax_sec=6.4)
        plan = spec["composition_plan"]
        self.assertGreaterEqual(len(plan["sections"]), 3)
        for sec in plan["sections"]:
            self.assertGreaterEqual(sec["durationMs"], 3000)
            self.assertEqual(sec["lines"], [])
        self.assertIn("plucked oud solo", plan["negativeGlobalStyles"])

    def test_evaluator_ranks_warm_drone_above_plucky_dropout_track(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            good_wav = Path(td) / "warm_score.wav"
            bad_wav = Path(td) / "plucky_dropout.wav"

            # Warm low-register sustained score lifting gently after t=5.5s (no mid-range plucks, no dropouts)
            def good_fn(t: float) -> float:
                env = 0.18 + 0.08 * min(1.0, max(0.0, (t - 4.5) / 3.0))
                return env * (
                    0.65 * math.sin(2 * math.pi * 110 * t)
                    + 0.30 * math.sin(2 * math.pi * 165 * t)
                    + 0.08 * math.sin(2 * math.pi * 220 * t)
                )

            # Clashing mid-range 5Hz staccato plucks in 1200-2200 Hz that abruptly drop out at t=7.0s
            def bad_fn(t: float) -> float:
                if t > 7.0:
                    return 0.005 * math.sin(2 * math.pi * 1400 * t)
                pulse = max(0.0, math.sin(2 * math.pi * 4.5 * t)) ** 6
                return 0.42 * pulse * (0.6 * math.sin(2 * math.pi * 1350 * t) + 0.4 * math.sin(2 * math.pi * 2150 * t))

            _write_wav(good_wav, good_fn, dur=12.5)
            _write_wav(bad_wav, bad_fn, dur=12.5)

            ev_good = mi.evaluate_music_for_dialogue(good_wav, duration_sec=12.0, climax_sec=6.0, archetype_id="islamic_zuhd_scholar", run_earshot=False)
            ev_bad = mi.evaluate_music_for_dialogue(bad_wav, duration_sec=12.0, climax_sec=6.0, archetype_id="islamic_zuhd_scholar", run_earshot=False)

            self.assertEqual(ev_good["verdict"], "approved")
            self.assertEqual(ev_bad["verdict"], "rejected")
            self.assertGreater(ev_good["total_score"], ev_bad["total_score"] + 20.0)
            self.assertGreater(len(ev_bad["issues_ar"]), 0)

    def test_vocal_pocket_mixer_hits_broadcast_lufs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            v_wav = Path(td) / "voice.wav"
            m_wav = Path(td) / "music.wav"
            out_wav = Path(td) / "master.wav"
            _write_wav(v_wav, lambda t: 0.25 * math.sin(2 * math.pi * 240 * t) + 0.10 * math.sin(2 * math.pi * 920 * t), dur=6.0)
            _write_wav(m_wav, lambda t: 0.20 * math.sin(2 * math.pi * 110 * t) + 0.08 * math.sin(2 * math.pi * 1150 * t), dur=6.5)
            res = mi.mix_dialogue_score_and_foley(v_wav, m_wav, [], duration_sec=6.0, out_wav=out_wav, archetype_id="islamic_zuhd_scholar")
            self.assertTrue(res["ok"])
            self.assertTrue(out_wav.is_file())
            self.assertLessEqual(abs(res["loudness"]["integrated_lufs"] - (-14.0)), 1.5)

    def test_v27_motion_kit_matting_and_version(self) -> None:
        ae = (REPO_ROOT / "ae_motion_kit.js").read_text(encoding="utf-8")
        for sym in ("curtainWipeTransition", "depthZoomTransition", "softWashCurtain"):
            self.assertIn(sym, ae)
        proc = subprocess.run(["node", "--check", str(REPO_ROOT / "ae_motion_kit.js")], capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)

        pm = (REPO_ROOT / "pro_matting_engine.py").read_text(encoding="utf-8")
        self.assertIn("Sam2VideoModel", pm)
        self.assertIn("MatAnyone", pm)
        self.assertIn("VitMatteForImageMatting", pm)
        self.assertIn("propagate_colors_pyramid", pm)

        sig = launch_local.compute_code_signature(REPO_ROOT)
        ver_tuple = tuple(int(x) for x in str(sig["studio_version"]).split(".")[:3])
        self.assertGreaterEqual(ver_tuple, (0, 27, 0))
        self.assertIn("music_intelligence.py", stm.CORE_ENGINE_REGISTRY)


if __name__ == "__main__":
    unittest.main()
