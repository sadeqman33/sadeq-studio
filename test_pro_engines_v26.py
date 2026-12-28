"""Unit tests for Sadeq Studio v0.26.0 Pro Engines:
  - pro_matting_engine (model config, standalone RGBA diagnostic auditor, CLI)
  - voice_purifier (real synthetic noisy-voice purification + SNR/clarity improvement)
  - motion_smoothness_trainer (40-iteration convergence >= 97/100, subframe_gap_px <= 1.6px)
  - studio_textures.js & ae_motion_kit.js v2 & render_shutter_3d.mjs adaptive 14x shutter
  - plugin.json v0.26.0 & studio_taste_memory engine registry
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
import motion_smoothness_trainer as mst
import pro_matting_engine as pme
import studio_taste_memory as stm
import voice_purifier as vp


def _write_synthetic_noisy_voice(path: Path, sr: int = 48000, dur: float = 3.0) -> None:
    """Create a synthetic voice-like harmonic signal with pauses + background room hiss."""
    import random
    rnd = random.Random(42)
    n = int(sr * dur)
    frames = bytearray()
    for i in range(n):
        t = i / sr
        # Active speech bursts in [0.4..1.3] and [1.7..2.6], quiet room hiss elsewhere
        active = (0.4 <= t <= 1.3) or (1.7 <= t <= 2.6)
        noise = (rnd.random() - 0.5) * 0.012
        if active:
            voice = (
                0.22 * math.sin(2 * math.pi * 165 * t)
                + 0.14 * math.sin(2 * math.pi * 330 * t)
                + 0.09 * math.sin(2 * math.pi * 1150 * t)
                + 0.05 * math.sin(2 * math.pi * 3900 * t)
            )
        else:
            voice = 0.0
        s = max(-0.98, min(0.98, voice + noise))
        v = int(s * 32767)
        frames += struct.pack("<hh", v, v)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))


class ProEnginesV26Tests(unittest.TestCase):
    def test_40_iteration_smoothness_trainer_converges(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rep = mst.run_smoothness_training(iterations=40, save_report=True, data_dir=td)
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["iterations"], 40)
            self.assertEqual(rep["history_count"], 41)
            self.assertLess(rep["baseline_score"], 50.0)
            self.assertGreaterEqual(rep["final_score"], 97.0)
            self.assertLessEqual(rep["final_subframe_gap_px"], 1.6)
            self.assertFalse(rep["best_genome"]["use_boolean_pop"])
            self.assertGreaterEqual(rep["best_genome"]["transition_subframes"], 12)
            self.assertTrue(Path(rep["report_path"]).is_file())

    def test_voice_purifier_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "noisy_speech.wav"
            dst = Path(td) / "purified_speech.wav"
            _write_synthetic_noisy_voice(src)
            res = vp.purify_voice_file(src, dst, target_lufs=-16.0)
            self.assertTrue(res["ok"])
            self.assertTrue(dst.is_file())
            self.assertGreater(dst.stat().st_size, 50_000)
            self.assertGreater(res.get("snr_gain_db", 0.0), 0.0)

    def test_pro_matting_diagnose_rgba_sequence(self) -> None:
        from PIL import Image, ImageDraw
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td) / "seq"
            pdir.mkdir()
            for idx in range(3):
                im = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
                dr = ImageDraw.Draw(im)
                dr.ellipse((25, 20, 95, 110), fill=(210, 185, 160, 255))
                im.save(pdir / f"f_{idx + 1:04d}.png")
            diag = pme.diagnose_cutout_sequence(pdir)
            self.assertTrue(diag["ok"])
            self.assertEqual(diag["frame_count"], 3)
            self.assertEqual(diag["status"], "pass")

    def test_v26_js_engines_and_version_metadata(self) -> None:
        for name in ("ae_motion_kit.js", "studio_textures.js", "render_shutter_3d.mjs"):
            p = REPO_ROOT / name
            self.assertTrue(p.is_file(), f"Missing {name}")
            proc = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr)

        ae_src = (REPO_ROOT / "ae_motion_kit.js").read_text(encoding="utf-8")
        for sym in ("phrasePresence", "colorCurtain", "parallaxTransition"):
            self.assertIn(sym, ae_src)

        tex_src = (REPO_ROOT / "studio_textures.js").read_text(encoding="utf-8")
        self.assertIn("drawTexturedGround", tex_src)

        rend_src = (REPO_ROOT / "render_shutter_3d.mjs").read_text(encoding="utf-8")
        self.assertIn("studio/studio_textures.js", rend_src)
        self.assertIn("__isTransitionWindow", rend_src)
        self.assertIn("--transition-subframes", rend_src)

        # Verify plugin.json is >= 0.26.0 and watched in launch_local
        sig = launch_local.compute_code_signature(REPO_ROOT)
        ver_tuple = tuple(int(x) for x in str(sig["studio_version"]).split(".")[:3])
        self.assertGreaterEqual(ver_tuple, (0, 26, 0))
        for eng in ("pro_matting_engine.py", "voice_purifier.py", "studio_textures.js", "motion_smoothness_trainer.py"):
            self.assertIn(eng, stm.CORE_ENGINE_REGISTRY)


if __name__ == "__main__":
    unittest.main()
