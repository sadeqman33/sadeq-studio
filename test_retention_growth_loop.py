"""Unit tests for retention_growth_loop.py (Sadeq Studio v0.29.0)."""
from __future__ import annotations

import copy
import json
import re
import tempfile
import unittest
from pathlib import Path

import retention_growth_loop as rgl


class TestABCHookVariantGenerator(unittest.TestCase):
    def test_generates_three_distinct_iraqi_variants_and_tags_modeled(self) -> None:
        res = rgl.generate_abc_hook_variants(
            "إعلانات Meta بالذكاء الاصطناعي",
            style_pack="custom-infinite-spatial-3d-canvas",
            offer_or_cta="اكتب AI بالتعليقات",
            core_benefit="تضاعف مبيعاتك بدون حرق ميزانية",
        )
        self.assertEqual(res["data_tag"], "[Modeled]")
        self.assertEqual(res["hook_window_sec"], [0.0, 2.8])
        variants = res["variants"]
        self.assertEqual(
            list(variants.keys()),
            ["A_contrarian_shock", "B_result_proof_first", "C_iraqi_pain_question"],
        )
        titles = {v["hook_title_ar"] for v in variants.values()}
        openers = {v["spoken_opener_ar"] for v in variants.values()}
        cameras = {v["timeline_patches"]["camera_override"]["mode"] for v in variants.values()}
        self.assertEqual(len(titles), 3)
        self.assertEqual(len(openers), 3)
        self.assertEqual(cameras, {"punchIn", "pushIn", "handheld"})
        for code, key in (("A", "A_contrarian_shock"), ("B", "B_result_proof_first"), ("C", "C_iraqi_pain_question")):
            v = variants[key]
            self.assertEqual(v["variant_code"], code)
            self.assertEqual(v["work_label"], f"Work {code}")
            self.assertEqual(v["data_tag"], "[Modeled]")
            self.assertEqual(v["cta_ar"], "اكتب AI بالتعليقات")

    def test_multi_placement_safe_zone_math_prevents_ui_chrome_clipping(self) -> None:
        res = rgl.generate_abc_hook_variants("باور بانك GaN سريع", core_benefit="شحن كامل بنص ساعة")
        placements = res["placements"]
        self.assertEqual(set(placements.keys()), {"9:16", "4:5", "1:1"})

        dims = {k: (v["width"], v["height"]) for k, v in placements.items()}
        self.assertEqual(dims, {"9:16": (1080, 1920), "4:5": (1080, 1350), "1:1": (1080, 1080)})

        # Caption y, fontSize, and maxWidth must adapt cleanly per placement.
        y_916 = placements["9:16"]["caption"]["y"]
        y_45 = placements["4:5"]["caption"]["y"]
        y_11 = placements["1:1"]["caption"]["y"]
        self.assertTrue(56.0 <= y_916 <= 70.0)
        self.assertLess(y_916, y_45)
        self.assertLess(y_45, y_11)
        self.assertLess(placements["9:16"]["caption"]["maxWidth"], placements["4:5"]["caption"]["maxWidth"])
        self.assertGreater(placements["9:16"]["caption"]["fontSize"], placements["1:1"]["caption"]["fontSize"])

        for pl, spec in placements.items():
            self.assertFalse(spec["clips_ui_chrome"], f"{pl} must not clip UI chrome")
            sz = spec["safe_zone"]
            for box_key in ("caption", "hook_title"):
                box = spec[box_key]
                left_edge = box["x"] - box["maxWidthPct"] / 2.0
                right_edge = box["x"] + box["maxWidthPct"] / 2.0
                self.assertGreaterEqual(left_edge, sz["left_pct"], f"{pl}.{box_key} clips left chrome")
                self.assertLessEqual(right_edge, sz["right_pct"], f"{pl}.{box_key} clips right chrome")
                self.assertGreaterEqual(box["y"], sz["top_pct"], f"{pl}.{box_key} clips top chrome")
                self.assertLessEqual(box["y"], sz["bottom_pct"], f"{pl}.{box_key} clips bottom chrome")
            if pl == "9:16":
                # Reels right engagement icons live at x >= 85%
                self.assertLess(spec["caption"]["x"] + spec["caption"]["maxWidthPct"] / 2.0, 85.0)

    def test_long_arabic_text_scales_font_size_to_avoid_overflow(self) -> None:
        short_res = rgl.generate_abc_hook_variants("شاحن سريع")
        long_res = rgl.generate_abc_hook_variants(
            "منظومة أتمتة إعلانات ميتا والتجارة الإلكترونية والدفع عند الاستلام بكل محافظات العراق"
        )
        self.assertLess(
            long_res["placements"]["9:16"]["hook_title"]["fontSize"],
            short_res["placements"]["9:16"]["hook_title"]["fontSize"],
        )

    def test_base_layers_merged_without_collision_or_mutation(self) -> None:
        base_layers = [
            {"id": "aaaa1111bbbb", "type": "text", "track": "title", "text": "قديم", "start": 0.0, "end": 2.4},
            {"id": "cccc2222dddd", "type": "text", "track": "caption", "text": "مستمر", "start": 1.0, "end": 6.5},
            {"id": "eeee3333ffff", "type": "image", "asset": "logo1", "start": 0.0, "end": 12.0},
            {"id": "99994444aaaa", "type": "text", "track": "caption", "text": "بعد الهوك", "start": 4.0, "end": 7.0},
        ]
        snapshot = copy.deepcopy(base_layers)
        res = rgl.generate_abc_hook_variants(
            "بروجكتر منزلي 4K",
            placements=["9:16", "4:5"],
            base_layers=base_layers,
        )
        # Caller input must not be mutated
        self.assertEqual(base_layers, snapshot)

        patch = res["variants"]["A_contrarian_shock"]["timeline_patches"]
        self.assertEqual(patch["replaced_layer_ids"], ["aaaa1111bbbb"])
        merged = patch["merged_layers"]
        ids = [ly["id"] for ly in merged]
        self.assertNotIn("aaaa1111bbbb", ids)
        self.assertIn("eeee3333ffff", ids)
        self.assertIn("99994444aaaa", ids)

        trimmed = next(ly for ly in merged if ly["id"] == "cccc2222dddd")
        self.assertEqual(trimmed["start"], 2.8)
        self.assertEqual(trimmed["end"], 6.5)

        # Generated hook layers match Sadeq Studio hex ID and timing bounds
        for ly in patch["hook_layers"]:
            self.assertRegex(ly["id"], re.compile(r"^[a-f0-9]{12}$"))
            self.assertLessEqual(ly["end"], 2.8)
            self.assertGreaterEqual(ly["start"], 0.0)

        # Placement-specific patch recalculates coordinates for 4:5
        patch_45 = patch["by_placement"]["4:5"]
        self.assertEqual(patch_45["work_spawn_spec"]["ratio"], "4:5")
        self.assertEqual(patch_45["hook_layers"][1]["y"], 74.0)

    def test_validation_errors_on_empty_topic_or_bad_placement(self) -> None:
        with self.assertRaises(ValueError):
            rgl.generate_abc_hook_variants("   ")
        with self.assertRaises(ValueError):
            rgl.generate_abc_hook_variants("إضاءة LED", placements=["16:9"])


class TestCampaignOutcomeFeedbackLoop(unittest.TestCase):
    def test_organic_only_and_paid_cod_only_normalize_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            org = rgl.record_campaign_outcome(
                tmp,
                {
                    "project_id": "sadeq_ai",
                    "work_id": "work_a_org",
                    "style_pack": "custom-infinite-spatial-3d-canvas",
                    "hook_variant": "A_contrarian_shock",
                    "platform": "instagram_reels",
                    "views": 25000,
                    "hold_3s_pct": 48.0,
                    "watch_50_pct": 36.0,
                    "avg_watch_sec": 19.0,
                    "video_duration_sec": 28.0,
                    "comment_keyword_count": 320,
                },
            )
            self.assertEqual(org["data_tag"], "[Observed]")
            self.assertEqual(org["hook_variant"], "A")
            self.assertEqual(org["score_breakdown"]["mode"], "organic_retention_only")
            self.assertIsNotNone(org["composite_score"])
            self.assertGreater(org["composite_score"], 75.0)
            w_sum = sum(p["normalized_weight"] for p in org["score_breakdown"]["pillars"].values())
            self.assertAlmostEqual(w_sum, 1.0, places=3)

            paid_strong = rgl.record_campaign_outcome(
                tmp,
                {
                    "project_id": "iraq_store",
                    "work_id": "work_b_cod_strong",
                    "style_pack": "editorial-spotlight",
                    "hook_variant": "B",
                    "platform": "meta_ads_fb_ig",
                    "views": 18000,
                    "ctr_pct": 3.1,
                    "cpc_usd": 0.09,
                    "cpa_usd": 3.2,
                    "roas": 3.8,
                    "cod_orders_iraq": 95,
                },
            )
            paid_weak = rgl.record_campaign_outcome(
                tmp,
                {
                    "project_id": "iraq_store",
                    "work_id": "work_c_cod_weak",
                    "style_pack": "editorial-spotlight",
                    "hook_variant": "C",
                    "platform": "meta_ads_fb_ig",
                    "views": 18000,
                    "ctr_pct": 0.6,
                    "cpc_usd": 0.52,
                    "cpa_usd": 14.5,
                    "roas": 0.7,
                    "cod_orders_iraq": 4,
                },
            )
            self.assertEqual(paid_strong["score_breakdown"]["mode"], "paid_ads_only")
            self.assertEqual(paid_weak["score_breakdown"]["mode"], "paid_ads_only")
            self.assertGreater(paid_strong["composite_score"], paid_weak["composite_score"] + 50.0)

            # Verify atomic JSON file on disk and zero leftover temp files
            store = Path(tmp) / "studio-memory" / "campaign_outcomes.json"
            self.assertTrue(store.is_file())
            self.assertEqual(list(store.parent.glob("*.tmp")), [])
            saved = json.loads(store.read_text(encoding="utf-8"))
            self.assertEqual(len(saved["records"]), 3)

    def test_hybrid_full_metrics_and_insufficient_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hybrid = rgl.record_campaign_outcome(
                tmp,
                {
                    "project_id": "proj_hyb",
                    "work_id": "work_hyb",
                    "style_pack": "device-showcase",
                    "hook_variant": "B_result_proof_first",
                    "platform": "meta_ads_fb_ig",
                    "views": 40000,
                    "hold_3s_pct": 50.0,
                    "watch_50_pct": 38.0,
                    "avg_watch_sec": 21.0,
                    "video_duration_sec": 30.0,
                    "dropoff_sec": 11.5,
                    "ctr_pct": 2.9,
                    "cpc_usd": 0.11,
                    "cpa_usd": 4.0,
                    "roas": 3.4,
                    "cod_orders_iraq": 140,
                    "comment_keyword_count": 210,
                },
            )
            self.assertEqual(hybrid["score_breakdown"]["mode"], "hybrid_organic_paid")
            self.assertEqual(hybrid["score_breakdown"]["signal_coverage_pct"], 100.0)
            self.assertEqual(len(hybrid["score_breakdown"]["pillars"]), 4)

            sparse = rgl.record_campaign_outcome(
                tmp,
                {
                    "project_id": "proj_hyb",
                    "work_id": "work_views_only",
                    "style_pack": "device-showcase",
                    "hook_variant": "A",
                    "platform": "tiktok",
                    "views": 5000,
                },
            )
            self.assertIsNone(sparse["composite_score"])
            self.assertEqual(sparse["score_breakdown"]["mode"], "insufficient_metrics")

    def test_validation_rejects_bad_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                rgl.record_campaign_outcome(tmp, {"project_id": "", "work_id": "w1", "platform": "tiktok"})
            with self.assertRaises(ValueError):
                rgl.record_campaign_outcome(tmp, {"project_id": "p1", "work_id": "w1", "platform": "snapchat"})
            with self.assertRaises(ValueError):
                rgl.record_campaign_outcome(
                    tmp, {"project_id": "p1", "work_id": "w1", "platform": "tiktok", "hold_3s_pct": 120.0}
                )
            with self.assertRaises(ValueError):
                rgl.record_campaign_outcome(
                    tmp, {"project_id": "p1", "work_id": "w1", "platform": "tiktok", "views": True}
                )

    def test_learnings_md_sync_plain_and_marker_safe_and_traversal_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1) Existing LEARNINGS.md with Sadeq Studio markers
            proj_markers = root / "proj_markers"
            proj_markers.mkdir()
            learnings_m = proj_markers / "LEARNINGS.md"
            learnings_m.write_text(
                "# التعلّمات\n\n<!-- sadeq:notes -->\nملاحظة المستخدم\n<!-- /sadeq:notes -->\n\n"
                "<!-- sadeq:generated -->\n## سجل\n<!-- /sadeq:generated -->\n",
                encoding="utf-8",
            )
            out1 = rgl.record_campaign_outcome(
                root,
                {
                    "project_id": "proj_markers",
                    "work_id": "work_m1",
                    "style_pack": "studio-wall-depth",
                    "hook_variant": "A",
                    "platform": "instagram_reels",
                    "hold_3s_pct": 44.0,
                    "watch_50_pct": 31.0,
                },
                sync_learnings=True,
            )
            self.assertTrue(out1["learnings_synced"])
            txt1 = learnings_m.read_text(encoding="utf-8")
            self.assertIn("[Observed] work=work_m1", txt1)
            self.assertIn("<!-- sadeq:notes -->\nملاحظة المستخدم\n<!-- /sadeq:notes -->", txt1)
            self.assertLess(txt1.index("work=work_m1"), txt1.index("<!-- /sadeq:generated -->"))

            # 2) Existing project dir without LEARNINGS.md yet
            proj_dir_only = root / "proj_fresh"
            proj_dir_only.mkdir()
            out2 = rgl.record_campaign_outcome(
                root,
                {
                    "project_id": "proj_fresh",
                    "work_id": "work_f1",
                    "style_pack": "podcast-rhythm",
                    "hook_variant": "C",
                    "platform": "meta_ads_fb_ig",
                    "roas": 3.2,
                    "cod_orders_iraq": 25,
                },
            )
            self.assertTrue(out2["learnings_synced"])
            txt2 = (proj_dir_only / "LEARNINGS.md").read_text(encoding="utf-8")
            self.assertIn("roas=3.2x", txt2)
            self.assertIn("cod=25", txt2)

            # 3) sync_learnings=False or non-existent project dir skips file write
            out3 = rgl.record_campaign_outcome(
                root,
                {"project_id": "missing_proj", "work_id": "w3", "platform": "tiktok", "hold_3s_pct": 40.0},
            )
            self.assertFalse(out3["learnings_synced"])
            self.assertFalse((root / "missing_proj").exists())

            # 4) Path traversal project_id never writes outside data_dir
            out4 = rgl.record_campaign_outcome(
                root,
                {"project_id": "../escape_test", "work_id": "w4", "platform": "tiktok", "hold_3s_pct": 40.0},
            )
            self.assertFalse(out4["learnings_synced"])


class TestRetentionDropoffDiagnosis(unittest.TestCase):
    def setUp(self) -> None:
        self.timeline = [
            {
                "id": "clip_001", "asset": "a1", "start": 0.0, "end": 3.0,
                "camera": {"mode": "static"}, "transitionOut": {"type": "cut"},
            },
            {
                "id": "clip_002", "asset": "a1", "start": 5.0, "end": 10.0,  # 5.0s static clip on timeline 3.0..8.0
                "camera": {"mode": "static"}, "transitionIn": {"type": "cut"}, "transitionOut": {"type": "cut"},
            },
            {
                "id": "clip_003", "asset": "a2", "start": 0.0, "end": 4.0,  # timeline 8.0..12.0
                "camera": {"mode": "pushIn"}, "transitionIn": {"type": "cut"}, "audioLeadMs": 0.0,
            },
        ]
        self.layers = [
            {"id": "ly_hook", "type": "text", "track": "title", "text": "أهلاً بكم في الفيديو", "start": 0.0, "end": 2.5},
            # Note: NO caption during clip_002 (3.0..8.0)
            {"id": "ly_long", "type": "text", "track": "caption", "text": "شرح طويل جداً ثابت على الشاشة لفترة طويلة", "start": 8.0, "end": 12.0},
        ]

    def test_early_hook_dropoff_pinpoints_clip_and_layer(self) -> None:
        diag = rgl.diagnose_retention_dropoff(1.4, self.timeline, self.layers, hold_3s_pct=22.0)
        self.assertEqual(diag["active_clip_id"], "clip_001")
        self.assertEqual(diag["active_layer_id"], "ly_hook")
        codes = {c["code"] for c in diag["root_causes"]}
        self.assertIn("slow_hook", codes)
        self.assertTrue(any("2.8" in a or "٢.٨" in a for a in diag["recommended_actions_ar"]))

    def test_static_hold_and_missing_caption_detected_in_mid_clip(self) -> None:
        diag = rgl.diagnose_retention_dropoff(5.6, self.timeline, self.layers, hold_3s_pct=41.0)
        self.assertEqual(diag["active_clip_id"], "clip_002")
        self.assertIsNone(diag["active_layer_id"])
        codes = {c["code"] for c in diag["root_causes"]}
        self.assertIn("static_shot_hold", codes)
        self.assertIn("missing_caption_cue", codes)
        self.assertIn("clip_002", diag["diagnosis_ar"])

    def test_weak_transition_and_stale_caption_detected(self) -> None:
        diag = rgl.diagnose_retention_dropoff(8.2, self.timeline, self.layers, hold_3s_pct=45.0)
        self.assertEqual(diag["active_clip_id"], "clip_003")
        self.assertEqual(diag["active_layer_id"], "ly_long")
        codes = {c["code"] for c in diag["root_causes"]}
        self.assertIn("weak_transition", codes)
        self.assertIn("stale_or_dense_caption", codes)

    def test_inline_clip_text_without_layers_does_not_crash(self) -> None:
        tl = [{"id": "c_inline", "timelineStart": 0.0, "timelineEnd": 4.0, "camera": {"mode": "pushIn"}, "text": "نص مضمن"}]
        diag = rgl.diagnose_retention_dropoff(3.4, tl, [])
        self.assertEqual(diag["active_clip_id"], "c_inline")
        codes = {c["code"] for c in diag["root_causes"]}
        self.assertNotIn("missing_caption_cue", codes)


class TestBayesianLeaderboard(unittest.TestCase):
    def test_empty_leaderboard_returns_clean_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board = rgl.get_style_performance_leaderboard(tmp)
            self.assertEqual(board["data_tag"], "[Observed]")
            self.assertEqual(board["total_records"], 0)
            self.assertIsNone(board["best_style_pack"])
            self.assertEqual(board["style_packs"], [])

    def test_bayesian_smoothing_prefers_consistent_multi_sample_winner_over_single_fluke(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1 lucky fluke at ~95 for fluke-style
            rgl.record_campaign_outcome(
                tmp,
                {
                    "project_id": "p1", "work_id": "fluke1", "style_pack": "fluke-style", "hook_variant": "C",
                    "platform": "instagram_reels", "views": 8000, "hold_3s_pct": 53.0, "watch_50_pct": 43.0,
                },
            )
            # 5 strong consistent winners (~87 score) for spatial-3d with Hook B
            for i in range(5):
                rgl.record_campaign_outcome(
                    tmp,
                    {
                        "project_id": "p1", "work_id": f"win_{i}", "style_pack": "custom-infinite-spatial-3d-canvas",
                        "hook_variant": "B", "platform": "meta_ads_fb_ig", "views": 20000,
                        "hold_3s_pct": 50.0, "watch_50_pct": 38.0, "ctr_pct": 3.0, "roas": 3.6, "cod_orders_iraq": 85,
                    },
                )
            # 4 weak records (~25 score) for weak-style with Hook A to pull prior_mean down
            for i in range(4):
                rgl.record_campaign_outcome(
                    tmp,
                    {
                        "project_id": "p1", "work_id": f"low_{i}", "style_pack": "weak-style",
                        "hook_variant": "A", "platform": "instagram_reels", "views": 3000,
                        "hold_3s_pct": 20.0, "watch_50_pct": 14.0,
                    },
                )
            # 1 unscored record (should be counted in total_records, excluded from scoring)
            rgl.record_campaign_outcome(
                tmp, {"project_id": "p1", "work_id": "unscored", "style_pack": "weak-style", "hook_variant": "A", "platform": "tiktok", "views": 100}
            )

            board = rgl.get_style_performance_leaderboard(tmp, min_prior_weight=2.0)
            self.assertEqual(board["total_records"], 11)
            self.assertEqual(board["scored_records"], 10)
            self.assertEqual(board["best_style_pack"], "custom-infinite-spatial-3d-canvas")
            self.assertEqual(board["best_hook_variant"], "B")

            # Verify exact Bayesian shrinkage math on every row
            m = board["min_prior_weight"]
            prior = board["prior_mean_score"]
            for row in board["style_packs"]:
                expected = round((row["sample_count"] * row["raw_mean_score"] + m * prior) / (row["sample_count"] + m), 2)
                self.assertAlmostEqual(row["bayesian_score"], expected, delta=0.05)

            by_style = {r["key"]: r for r in board["style_packs"]}
            self.assertEqual(by_style["custom-infinite-spatial-3d-canvas"]["rank"], 1)
            self.assertEqual(by_style["custom-infinite-spatial-3d-canvas"]["confidence_tier"], "high")
            self.assertEqual(by_style["custom-infinite-spatial-3d-canvas"]["total_cod_orders_iraq"], 425)
            self.assertEqual(by_style["fluke-style"]["confidence_tier"], "low")
            self.assertIsNone(by_style["fluke-style"]["avg_roas"])  # Never fabricated!
            self.assertGreater(
                by_style["custom-infinite-spatial-3d-canvas"]["bayesian_score"],
                by_style["fluke-style"]["bayesian_score"],
            )


if __name__ == "__main__":
    unittest.main()
