"""Unit tests for Sadeq Studio v0.29.0 style_curator & visual gallery assets."""
from __future__ import annotations

import ast
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path

import style_curator
import style_packs

ROOT = Path(__file__).resolve().parent
HEX_RE = re.compile(r"^#[0-9A-F]{6}$")


def _make_custom_pack(pack_id: str, **extra) -> dict:
    base = {
        "id": pack_id,
        "name_ar": f"ستايل {pack_id}",
        "name_en": f"Style {pack_id}",
        "summary_ar": f"وصف تجريبي لستايل {pack_id}",
        "origin": "reference_gateway",
        "best_for": ["reel", "editorial"],
        "signature_macros": ["depth_hook_title", "editorial_callout"],
        "font_chains": {
            "display": ["Alexandria", "Cairo"],
            "caption": ["Alexandria"],
            "latin": ["Montserrat"],
        },
        "typography": {"display_weight": 800, "caption_weight": 400},
        "surface": {"mode": "hairline_editorial", "tint": "rgba(18,18,22,0.72)"},
        "motion": {"default_transition": {"type": "whipLeft", "duration": 0.28}},
        "extracted_palette": {
            "p5_hex": "#101218",
            "primary_accent": "#E6A15C",
            "p95_hex": "#F4EFE6",
            "ink": "#F6F3EC",
            "surface": "rgba(28,32,42,0.78)",
        },
        "extracted_metrics": {"asl_sec": 2.15, "fps": 60, "mood": "editorial"},
        "source_info": {"platform": "pinterest", "url": f"https://www.pinterest.com/pin/{pack_id}/"},
    }
    base.update(extra)
    return base


def _seed_full_temp_studio(root: Path) -> None:
    packs_dir = root / "style-packs"
    mem_dir = root / "studio-memory"
    packs_dir.mkdir(parents=True, exist_ok=True)
    mem_dir.mkdir(parents=True, exist_ok=True)

    # 5 executable custom kits
    for pid in sorted(style_curator.EXECUTABLE_CUSTOM_PACKS):
        (packs_dir / f"{pid}.json").write_text(
            json.dumps(_make_custom_pack(pid, origin="sadeq_studio_custom"), ensure_ascii=False),
            encoding="utf-8",
        )

    # 35 pulled LoRA / Pinterest / IG styles awaiting approval
    for idx in range(1, 36):
        pid = f"custom-pin-pulled-{idx:02d}"
        # Deliberately omit extracted_palette on item 1 to verify fallback palette resilience
        extra = {"extracted_palette": {}} if idx == 1 else {}
        (packs_dir / f"{pid}.json").write_text(
            json.dumps(_make_custom_pack(pid, **extra), ensure_ascii=False),
            encoding="utf-8",
        )

    # 6 learned visual tricks
    tricks = [
        {
            "trick_id": f"trick_{i:02d}_demo",
            "title_ar": f"خدعة بصرية {i}",
            "title_en": f"Visual Trick {i}",
            "category": "3d_z_occlusion",
            "fn_name": f"drawTrick{i}A + drawTrick{i}B",
            "source_ref": "https://www.instagram.com/reel/demo/",
            "best_score": 90.0 + i * 0.5,
        }
        for i in range(1, 7)
    ]
    (mem_dir / "learned_tricks_catalog.json").write_text(
        json.dumps({"schema_version": "1.0.0", "kit_module": "studio_tricks_kit.js", "tricks": tricks}, ensure_ascii=False),
        encoding="utf-8",
    )


class StyleCuratorTests(unittest.TestCase):
    def setUp(self) -> None:
        style_curator.invalidate_catalog_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        style_curator.invalidate_catalog_cache()
        self.tmp.cleanup()

    def test_full_catalog_counts_and_normalized_schema(self) -> None:
        _seed_full_temp_studio(self.data_dir)
        cat = style_curator.build_styles_curation_catalog(self.data_dir)
        s = cat["summary"]

        self.assertEqual(s["builtin_count"], len(style_packs.STYLE_PACK_IDS))
        self.assertEqual(s["builtin_count"], 12)
        self.assertEqual(s["executable_custom_count"], 5)
        self.assertEqual(s["pulled_pending_code_count"], 35)
        self.assertEqual(s["total_styles"], 52)
        self.assertEqual(s["visual_tricks_count"], 6)
        self.assertEqual(s["total_items"], 58)
        self.assertEqual(s["pending_review_count"], 35)
        self.assertEqual(s["approved_for_codegen_count"], 0)
        self.assertEqual(s["rejected_count"], 0)
        self.assertEqual(cat["codegen_queue"], [])

        required_fields = (
            "id", "name_ar", "name_en", "summary_ar", "engine_tier", "family",
            "origin", "source_url", "palette", "fonts", "target_asl_sec",
            "transition", "signature_macros", "best_for", "curation_status",
            "curation_note", "decided_at",
        )
        for item in cat["items"]:
            for field in required_fields:
                self.assertIn(field, item, f"Missing {field} in {item.get('id')}")
            pal = item["palette"]
            for k in ("bg", "surface", "accent", "secondary", "ink"):
                self.assertRegex(pal[k], HEX_RE, f"Bad hex {k}={pal[k]} on {item['id']}")

    def test_kit_module_promotes_custom_pack_to_executable(self) -> None:
        packs_dir = self.data_dir / "style-packs"
        packs_dir.mkdir(parents=True, exist_ok=True)
        (packs_dir / "custom-with-kit.json").write_text(
            json.dumps(_make_custom_pack("custom-with-kit", kit_module="my_custom_kit.js")),
            encoding="utf-8",
        )
        (packs_dir / "corrupt.json").write_text("{not valid json", encoding="utf-8")

        cat = style_curator.build_styles_curation_catalog(self.data_dir)
        by_id = {it["id"]: it for it in cat["items"]}
        self.assertEqual(by_id["custom-with-kit"]["engine_tier"], "executable_custom_kit")
        self.assertEqual(by_id["custom-with-kit"]["curation_status"], "ready")
        self.assertEqual(cat["summary"]["visual_tricks_count"], 0)

    def test_mtime_cache_speed_isolation_and_invalidation(self) -> None:
        _seed_full_temp_studio(self.data_dir)
        # Warm cache
        first = style_curator.build_styles_curation_catalog(self.data_dir)
        first["items"][0]["palette"]["accent"] = "#000000"  # Mutate caller copy

        t0 = time.perf_counter()
        second = style_curator.build_styles_curation_catalog(self.data_dir)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        self.assertLess(elapsed_ms, 5.0, f"Warm cache took {elapsed_ms:.2f}ms (>= 5ms)")
        self.assertNotEqual(second["items"][0]["palette"]["accent"], "#000000")

        # Adding a new style JSON must automatically invalidate cache via mtime/size signature
        new_pack = self.data_dir / "style-packs" / "custom-pin-fresh-99.json"
        new_pack.write_text(json.dumps(_make_custom_pack("custom-pin-fresh-99")), encoding="utf-8")
        third = style_curator.build_styles_curation_catalog(self.data_dir)
        self.assertEqual(third["summary"]["pulled_pending_code_count"], 36)
        self.assertEqual(third["summary"]["total_items"], 59)

    def test_approve_reject_reset_persistence_and_queue_order(self) -> None:
        _seed_full_temp_studio(self.data_dir)

        r1 = style_curator.set_style_curation_decision(
            self.data_dir, "custom-pin-pulled-10", "approved_for_codegen",
            note="رهيب للريلز العقارية", sync_taste_memory=True,
        )
        r2 = style_curator.set_style_curation_decision(
            self.data_dir, "custom-pin-pulled-02", "approved_for_codegen",
            note="عجبني التايبوغرافي", sync_taste_memory=False,
        )
        r3 = style_curator.set_style_curation_decision(
            self.data_dir, "custom-pin-pulled-07", "rejected",
            note="مزدحم زيادة", sync_taste_memory=True,
        )
        self.assertTrue(r1["ok"] and r2["ok"] and r3["ok"])
        self.assertEqual(r3["summary"]["approved_for_codegen_count"], 2)
        self.assertEqual(r3["summary"]["rejected_count"], 1)
        self.assertEqual(r3["summary"]["pending_review_count"], 32)

        # Verify queue ordering survives full cache wipe (disk reload)
        style_curator.invalidate_catalog_cache(self.data_dir)
        queue = style_curator.get_codegen_queue(self.data_dir)
        self.assertEqual([it["id"] for it in queue], ["custom-pin-pulled-10", "custom-pin-pulled-02"])
        self.assertEqual(queue[0]["curation_note"], "رهيب للريلز العقارية")
        self.assertTrue(queue[0]["decided_at"].endswith("Z"))

        # Verify taste memory captured non-empty notes cleanly
        taste_path = self.data_dir / "studio-memory" / "sadeq_taste_memory.json"
        self.assertTrue(taste_path.is_file())
        taste_doc = json.loads(taste_path.read_text(encoding="utf-8"))
        quotes = [e.get("quote_ar") for e in taste_doc.get("entries", [])]
        self.assertIn("رهيب للريلز العقارية", quotes)
        self.assertIn("مزدحم زيادة", quotes)

        # Reset first item back to pending_review -> removed from queue
        style_curator.set_style_curation_decision(self.data_dir, "custom-pin-pulled-10", "pending_review", "")
        queue_after = style_curator.get_codegen_queue(self.data_dir)
        self.assertEqual([it["id"] for it in queue_after], ["custom-pin-pulled-02"])

        # Validation checks
        with self.assertRaises(ValueError):
            style_curator.set_style_curation_decision(self.data_dir, "custom-pin-pulled-02", "invalid_status")
        with self.assertRaises(ValueError):
            style_curator.set_style_curation_decision(self.data_dir, "", "rejected")

    def test_module_constraints_and_gallery_assets(self) -> None:
        curator_src = (ROOT / "style_curator.py").read_text(encoding="utf-8")
        self.assertLessEqual(len(curator_src.splitlines()), 420)

        # Verify pure stdlib (+ style_packs / optional studio_taste_memory), no numpy/cv2/PIL
        tree = ast.parse(curator_src)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        for forbidden in ("numpy", "cv2", "PIL", "torch", "scipy"):
            self.assertNotIn(forbidden, imported)

        # Verify gallery HTML/CSS/JS presence & essential UI hooks
        html = (ROOT / "styles_gallery.html").read_text(encoding="utf-8")
        js = (ROOT / "styles_gallery.js").read_text(encoding="utf-8")
        css = (ROOT / "styles_gallery.css").read_text(encoding="utf-8")
        for token in (
            "/hub", "/scene-inspector", "مسحوبة بانتظار موافقتك",
            "موافق عليها لبناء الكود", "محركات كود جاهزة", "الخدع البصرية",
            "قائمة الموافق عليها لبناء الكود", "styles_gallery.js", "styles_gallery.css",
        ):
            self.assertIn(token, html)
        for token in ("/api/styles/curation", "approved_for_codegen", "IntersectionObserver", "220", "340"):
            self.assertIn(token, js)
        self.assertIn("220px", css)
        self.assertIn("340px", css)

    def test_live_data_dir_readonly_smoke(self) -> None:
        live = Path("/Users/sadeq002/.codex/.chatgpt-projects/g-p-69a0e1ec4ce0819197a54c1d82652cc8/majed-studio/data")
        if not live.is_dir():
            self.skipTest("Live DATA_DIR not present")
        cat = style_curator.build_styles_curation_catalog(live)
        self.assertEqual(cat["summary"]["builtin_count"], 12)
        self.assertGreaterEqual(cat["summary"]["executable_custom_count"], 5)
        self.assertGreaterEqual(cat["summary"]["pulled_pending_code_count"], 35)
        self.assertGreaterEqual(cat["summary"]["visual_tricks_count"], 6)


if __name__ == "__main__":
    unittest.main()
