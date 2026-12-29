#!/usr/bin/env python3
"""Unit tests for Sadeq Studio Closed-Loop Visual-Trick Self-Training Gym & StudioTricks mount."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

import launch_local
import visual_trick_trainer as vtt

ROOT = Path(__file__).resolve().parent


def _make_synthetic_clip(
    out_mp4: Path,
    *,
    card_top_y: int = 1230,
    with_head_popout: bool = True,
    upper_rgb: tuple[int, int, int] = (246, 239, 200),
    lower_rgb: tuple[int, int, int] = (229, 168, 110),
    frames: int = 24,
    fps: int = 24,
) -> Path:
    """Create a tiny fast deterministic 180x320 synthetic MP4 with optional head pop-out."""
    w, h = 180, 320
    cy = int(round((card_top_y / 1920.0) * h))
    with tempfile.TemporaryDirectory(prefix="vtt_synth_") as td:
        for i in range(frames):
            im = Image.new("RGB", (w, h), upper_rgb)
            dr = ImageDraw.Draw(im)
            # Animated upper editorial bar (ensures non-frozen motion)
            bar_x = 18 + int((i / max(1, frames - 1)) * 90)
            dr.rectangle((18, 70, bar_x + 40, 96), fill=(61, 81, 54))
            dr.rectangle((18, 110, 162, 128), fill=(183, 190, 159))
            # Lower warm peach rounded card
            dr.rounded_rectangle((8, cy, w - 8, h - 6), radius=10, fill=lower_rgb)
            # Speaker torso inside lower card
            dr.ellipse((46, cy + 12, 134, h - 8), fill=(26, 24, 22))
            if with_head_popout:
                # Head & hair crown breaking cleanly ~24px above `cy`!
                dr.ellipse((62, cy - 26, 118, cy + 28), fill=(36, 24, 20))
                dr.ellipse((72, cy - 12, 108, cy + 20), fill=(214, 166, 132))
            else:
                # Flawed v1: head clipped flat below `cy`
                dr.ellipse((66, cy + 4, 114, cy + 44), fill=(214, 166, 132))
            im.save(Path(td) / f"f_{i:04d}.png")
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-framerate", str(fps), "-i", str(Path(td) / "f_%04d.png"),
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                str(out_mp4),
            ],
            check=True,
        )
    return out_mp4


class TestVisualTrickTrainer(unittest.TestCase):
    def test_studio_tricks_kit_mounted_and_watched(self) -> None:
        self.assertTrue((ROOT / "studio_tricks_kit.js").is_file())
        self.assertIn("studio_tricks_kit.js", launch_local.WATCHED_BACKEND_FILES)
        self.assertIn("visual_trick_trainer.py", launch_local.WATCHED_BACKEND_FILES)
        renderer_src = (ROOT / "render_shutter_3d.mjs").read_text(encoding="utf-8")
        self.assertIn("studio/studio_tricks_kit.js", renderer_src)
        kit_src = (ROOT / "studio_tricks_kit.js").read_text(encoding="utf-8")
        for fn in (
            "drawCylinder3DCardCarousel",
            "drawHeadPopoutSplitStage",
            "drawLiveMiniNLETimeline",
            "drawDotRingBurstTypography",
            "drawLivePromptRestyleChat",
            "drawTornPaperRansomCollage",
            "createHelical3DRibbonRig",
            "drawHelical3DRibbonWrap",
            "draw3DPocketFolderClipDrop",
            "drawBrandSkillBento2x2",
            "create3DTabletsRig",
            "draw3DRawVsEditedTablets",
        ):
            self.assertIn(fn, kit_src)

    def test_critic_catches_v1_head_popout_error_and_passes_v2_fix(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vtt_test_") as td:
            td_p = Path(td)
            ref_mp4 = _make_synthetic_clip(td_p / "ref.mp4", card_top_y=1230, with_head_popout=True)
            v1_bad = _make_synthetic_clip(
                td_p / "v1_bad.mp4",
                card_top_y=1020,
                with_head_popout=False,
                upper_rgb=(90, 95, 110),
            )
            v2_fixed = _make_synthetic_clip(td_p / "v2_fixed.mp4", card_top_y=1230, with_head_popout=True)

            spec = {
                "trick_id": "trick_02_head_popout_nle",
                "category": "split_stage_head_popout",
                "has_head_popout": True,
                "fn_name": "drawHeadPopoutSplitStage",
            }
            rep_v1 = vtt.evaluate_trick_attempt(ref_mp4, v1_bad, trick_spec=spec, iteration=1, data_dir=td_p, out_dir=td_p / "eval")
            rep_v2 = vtt.evaluate_trick_attempt(ref_mp4, v2_fixed, trick_spec=spec, iteration=2, data_dir=td_p, out_dir=td_p / "eval")

            # v1 must catch the clipped head & wrong cardTopY and score lower than v2
            v1_codes = {m["code"] for m in rep_v1["diagnosed_mistakes"]}
            self.assertIn("card_top_y_mismatch", v1_codes)
            self.assertIn("head_popout_clipped", v1_codes)
            self.assertFalse(rep_v1["passed"])

            # v2 must pass cleanly with huge score gain and generate forensic diff sheet
            self.assertTrue(rep_v2["passed"], f"Expected v2 PASS >= 88%, got {rep_v2['overall_score']}")
            self.assertGreater(rep_v2["overall_score"], rep_v1["overall_score"] + 15.0)
            self.assertTrue(Path(rep_v1["diff_sheet_path"]).is_file())
            self.assertTrue(Path(rep_v2["diff_sheet_path"]).is_file())

            # Catalog persistence & HTML generation
            vtt.save_learned_trick_to_catalog(rep_v1, data_dir=td_p, title_ar="بطاقة بروز الرأس", title_en="Head Pop-Out")
            cat = vtt.save_learned_trick_to_catalog(rep_v2, data_dir=td_p, title_ar="بطاقة بروز الرأس", title_en="Head Pop-Out")
            self.assertEqual(cat["mastered_count"], 1)
            self.assertEqual(len(cat["tricks"][0]["history"]), 2)
            html_out = vtt.render_learned_tricks_html(data_dir=td_p)
            self.assertTrue(Path(html_out).is_file())
            html_txt = Path(html_out).read_text(encoding="utf-8")
            self.assertIn("drawHeadPopoutSplitStage", html_txt)
            self.assertIn("MASTERED", html_txt)


if __name__ == "__main__":
    unittest.main()
