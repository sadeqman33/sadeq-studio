"""Unit tests for Sadeq Studio v0.28.0 SOTA VFX Video Matting Engine (`pro_matting_engine.py` v3.0):
  - Narrow adaptive trimap guarantees 100% locked solid interior core (255) & 0% hard exterior (0)
  - 6-Level Pyramid Border-Only Foreground Color Propagation removes dark-studio outlines on white
    garments over Warm Parchment AND bright-wall halos on dark hair/beards over Midnight Black
    while keeping deep interior pixels 100% untouched
  - Legacy RVM and manual OpenCV color/luma upholstery filters are permanently removed
  - Standalone RGBA sequence diagnostics, Before/After comparison sheet builder, and v0.28.0 version
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

import launch_local
import pro_matting_engine as pme
import studio_taste_memory as stm


_NUMPY_MATH_TEST_SCRIPT = r'''
import json, sys, numpy as np
sys.path.insert(0, sys.argv[1])
import pro_matting_engine as pme

H, W = 128, 128
yy, xx = np.ogrid[:H, :W]
circle = ((xx - 64) ** 2 + (yy - 64) ** 2) <= (36 ** 2)

# 1. Narrow adaptive trimap core & exterior guarantees
hair_prob = np.zeros((H, W), dtype=np.float32)
hair_prob[:48, 36:92] = 0.85  # upper crown hair zone
pan_furn = np.zeros((H, W), dtype=np.float32)
pan_furn[:, :20] = 1.0

trimap, def_fg, poss_fg = pme.build_narrow_adaptive_trimap(circle, hair_prob, pan_furn)
assert int(trimap[64, 64]) == 255, "Center core must be locked 255"
assert int(trimap[10, 10]) == 0, "Far background must be locked 0"
assert not bool(poss_fg[64, 10]), "Furniture region must stay excluded"
assert bool(np.all(trimap[def_fg] == 255))
assert bool(np.all(trimap[~poss_fg] == 0))
assert int(np.sum(trimap == 128)) > 50, "Must preserve narrow transition ribbon"

# 2. Border-only pyramid unmixing: bright white garment (0.90) filmed on dark studio room (0.06)
alpha = np.zeros((H, W), dtype=np.float32)
dist = np.sqrt((xx - 64.0) ** 2 + (yy - 64.0) ** 2)
alpha = np.clip((38.0 - dist) / 4.0, 0.0, 1.0).astype(np.float32)
fg_true = np.full((H, W, 3), 0.90, dtype=np.float32)
bg_dark = np.full((H, W, 3), 0.06, dtype=np.float32)
obs_dark = fg_true * alpha[..., None] + bg_dark * (1.0 - alpha[..., None])

fg_unmixed, a_unmixed = pme.border_only_color_unmix(obs_dark, alpha, color_grade="none")
edge_ring = (a_unmixed > 0.15) & (a_unmixed < 0.70)
raw_edge_luma = float(np.mean(obs_dark[edge_ring]))
clean_edge_luma = float(np.mean(fg_unmixed[edge_ring]))
assert clean_edge_luma > 0.82, f"Expected pure white foreground on edge (got {clean_edge_luma:.3f} vs raw {raw_edge_luma:.3f})"
# Interior pixel must stay exact 0.90
assert abs(float(fg_unmixed[64, 64, 0]) - 0.90) < 1e-4

# 3. Inverse case: dark beard/agal (0.08) filmed against bright white wall (0.95)
fg_dark = np.full((H, W, 3), 0.08, dtype=np.float32)
bg_white = np.full((H, W, 3), 0.95, dtype=np.float32)
obs_white = fg_dark * alpha[..., None] + bg_white * (1.0 - alpha[..., None])
fg_unmixed_d, a_unmixed_d = pme.border_only_color_unmix(obs_white, alpha, color_grade="none")
edge_ring_d = (a_unmixed_d > 0.15) & (a_unmixed_d < 0.70)
clean_dark_luma = float(np.mean(fg_unmixed_d[edge_ring_d]))
assert clean_dark_luma < 0.16, f"Expected pure dark foreground on edge (got {clean_dark_luma:.3f})"

print(json.dumps({"ok": True, "raw_edge_luma": round(raw_edge_luma, 3), "clean_white_edge": round(clean_edge_luma, 3), "clean_dark_edge": round(clean_dark_luma, 3)}))
'''


class SotaMattingV28Tests(unittest.TestCase):
    def test_v3_engine_bans_legacy_rvm_and_color_filters(self) -> None:
        src = (REPO_ROOT / "pro_matting_engine.py").read_text(encoding="utf-8")
        for req in ("Sam2VideoModel", "MatAnyone", "VitMatteForImageMatting", "propagate_colors_pyramid", "border_only_color_unmix", "build_narrow_adaptive_trimap"):
            self.assertIn(req, src)
        for banned in ("rvm_resnet50_fp32.torchscript", "rvm_mobilenetv3_fp32.torchscript", "garment_luma - 0.26"):
            self.assertNotIn(banned, src)

    def test_narrow_trimap_and_pyramid_border_unmix_math(self) -> None:
        py = pme.asr_python() if pme.asr_python().is_file() else Path(sys.executable)
        proc = subprocess.run([str(py), "-c", _NUMPY_MATH_TEST_SCRIPT, str(REPO_ROOT)], capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(res["ok"])
        self.assertGreater(res["clean_white_edge"], 0.82)
        self.assertLess(res["clean_dark_edge"], 0.16)

    def test_render_ab_comparison_sheet_pure_pil(self) -> None:
        from PIL import Image, ImageDraw
        with tempfile.TemporaryDirectory() as td:
            old_p = Path(td) / "old.png"
            new_p = Path(td) / "new.png"
            out_s = Path(td) / "ab.png"
            for path, col in [(old_p, (140, 140, 140, 220)), (new_p, (240, 235, 225, 255))]:
                im = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
                ImageDraw.Draw(im).ellipse((24, 24, 136, 150), fill=col)
                im.save(path)
            saved = pme.render_ab_comparison_sheet(
                [{"label": "Test", "old_png": str(old_p), "new_png": str(new_p), "zoom_box": (0.1, 0.1, 0.8, 0.8)}],
                out_s,
            )
            self.assertTrue(Path(saved).is_file())
            self.assertGreater(Path(saved).stat().st_size, 5_000)

    def test_v28_version_and_engine_registry(self) -> None:
        sig = launch_local.compute_code_signature(REPO_ROOT)
        ver_tuple = tuple(int(x) for x in str(sig["studio_version"]).split(".")[:3])
        self.assertGreaterEqual(ver_tuple, (0, 28, 0))
        desc = stm.CORE_ENGINE_REGISTRY.get("pro_matting_engine.py", "")
        self.assertIn("SAM 2.1", desc)
        self.assertIn("MatAnyone", desc)
        self.assertIn("ViTMatte", desc)


if __name__ == "__main__":
    unittest.main()
