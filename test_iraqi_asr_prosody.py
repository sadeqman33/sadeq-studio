"""Comprehensive unittest suite for iraqi_asr_prosody.py (Sadeq Studio v0.29.0)."""
from __future__ import annotations

import copy
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import iraqi_asr_prosody as iap

VALID_ROLES = {
    "hook_interrupt",
    "pain_setup",
    "contrast_pivot",
    "authority_proof",
    "climax_emphasis",
    "warm_cta",
}
REQUIRED_CLAUSE_KEYS = {
    "index",
    "text",
    "role",
    "speed",
    "stability",
    "similarity_boost",
    "style",
    "pause_after_ms",
    "breath_hint",
    "dynamic_gain_db",
    "emphasis_words",
    "estimated_dur_sec",
}


def _make_words(tokens: list[str], step: float = 0.35, key: str = "word") -> list[dict]:
    return [
        {key: tok, "start": round(i * step, 3), "end": round((i + 1) * step - 0.02, 3)}
        for i, tok in enumerate(tokens)
    ]


class LexiconAndModuleContractTests(unittest.TestCase):
    def test_lexicon_has_over_100_curated_rules_by_category(self):
        self.assertGreaterEqual(len(iap.IRAQI_LEXICON_RULES), 100)
        self.assertGreaterEqual(len(iap.IRAQI_LEXICON_CATEGORIES), 5)
        for cat, rules in iap.IRAQI_LEXICON_CATEGORIES.items():
            self.assertGreater(len(rules), 5, f"Category {cat} unexpectedly small")
        # Core required Iraqi phoneme & colloquial rules
        expected_pairs = {
            "هيجي": "هيچي", "هيكي": "هيچي", "هيجى": "هيچي",
            "هيج": "هيچ", "هيك": "هيچ",
            "جان": "چان", "جانت": "چانت", "جانوا": "چانوا",
            "شكد": "شگد", "شقد": "شگد",
            "كبل": "گبل", "كلي": "گلي", "كولي": "گلي",
            "يكول": "يگول", "يكولون": "يگولون",
            "كاعد": "گاعد", "كدام": "گدام", "وكف": "وگف", "تكدر": "تگدر",
            "على مود": "علمود", "عالمود": "علمود",
            "هسا": "هسه", "هسة": "هسه",
            "دا يسوي": "ديسوي", "مايصير": "ميصير",
            "بايجات": "بيجات", "استورات": "ستورات",
            "صادق ستديو": "صادق ستوديو", "بريميير": "بريمير",
            "ترافيرتين": "ترافرتين", "بوتكس": "بوتوكس", "فلر": "فيلر",
            "بغدات": "بغداد", "البصره": "البصرة", "اربيل": "أربيل", "كربلا": "كربلاء",
        }
        for src, dst in expected_pairs.items():
            self.assertEqual(iap.IRAQI_LEXICON_RULES.get(src), dst, f"Missing/wrong rule: {src}")

    def test_module_line_limit_and_stdlib_only(self):
        src_path = Path(iap.__file__)
        lines = src_path.read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 430, f"iraqi_asr_prosody.py is {len(lines)} lines (limit <= 430)")
        content = "\n".join(lines)
        for forbidden in ("import numpy", "import cv2", "import torch", "import scipy"):
            self.assertNotIn(forbidden, content)


class IraqiASRCorrectorTests(unittest.TestCase):
    def test_iraqi_ch_g_p_and_colloquial_corrections(self):
        raw = (
            "هيجي جان الشغل كبل هسا شكد يكولون كاعد كدام الكاميرا وكف كلي تكدر "
            "عالمود ميصير مايصير دا يسوي خوش منتاج تايم لاين فرمات ماشن"
        )
        res = iap.correct_iraqi_transcript({"text": raw, "segments": [], "words": []})
        txt = res["text"]
        for expected in (
            "هيچي", "چان", "گبل", "هسه", "شگد", "يگولون", "گاعد", "گدام",
            "وگف", "گلي", "تگدر", "علمود", "ميصير", "ديسوي", "مونتاج", "تايملاين", "فريمات", "موشن",
        ):
            self.assertIn(expected, txt)
        self.assertEqual(res["correction_count"], len(res["corrections"]))
        self.assertGreaterEqual(res["correction_count"], 15)
        self.assertGreaterEqual(res["iraqi_orthography_score"], 0.95)
        self.assertLessEqual(res["iraqi_orthography_score"], 1.0)

    def test_contextual_proper_name_guard_for_jan(self):
        res_person = iap.correct_iraqi_transcript("أستاذ جان كال هيجي والمخرج جان وكف هنا")
        self.assertIn("أستاذ جان گال هيچي", res_person["text"])
        self.assertIn("والمخرج جان وگف", res_person["text"])
        self.assertNotIn("أستاذ چان", res_person["text"])

        res_verb = iap.correct_iraqi_transcript("جان المشروع كلش حلو وجانت النتيجة ممتازة وجانوا فرحانين")
        self.assertIn("چان المشروع", res_verb["text"])
        self.assertIn("وچانت النتيجة", res_verb["text"])
        self.assertIn("وچانوا فرحانين", res_verb["text"])

    def test_strict_timestamp_preservation_whisper_and_studio_schemas(self):
        tokens_seg1 = ["على", "مود", "هيجي", "شكد", "صادق", "ستديو", "كبل"]
        tokens_seg2 = ["دا", "يسوي", "كاش", "اون", "دليفري", "لبايجات", "بغدات"]
        seg1_words = _make_words(tokens_seg1, step=0.4, key="word")
        seg2_words = [
            {"word": tok, "start": round(3.0 + i * 0.4, 3), "end": round(3.0 + (i + 1) * 0.4 - 0.03, 3)}
            for i, tok in enumerate(tokens_seg2)
        ]
        all_words = copy.deepcopy(seg1_words + seg2_words)
        transcript = {
            "text": " ".join(tokens_seg1 + tokens_seg2),
            "segments": [
                {"id": 0, "start": 0.0, "end": 2.8, "text": " ".join(tokens_seg1), "words": copy.deepcopy(seg1_words)},
                {"id": 1, "start": 3.0, "end": 5.8, "text": " ".join(tokens_seg2), "words": copy.deepcopy(seg2_words)},
            ],
            "words": all_words,
        }
        snapshot = copy.deepcopy(transcript)
        out = iap.correct_iraqi_transcript(transcript)

        # Input must never be mutated
        self.assertEqual(transcript, snapshot)
        # Exact len(words) and exact start/end timestamps strictly preserved
        self.assertEqual(len(out["words"]), len(snapshot["words"]))
        for orig_w, new_w in zip(snapshot["words"], out["words"]):
            self.assertEqual(new_w["start"], orig_w["start"])
            self.assertEqual(new_w["end"], orig_w["end"])
        for orig_s, new_s in zip(snapshot["segments"], out["segments"]):
            self.assertEqual(len(new_s["words"]), len(orig_s["words"]))
            for ow, nw in zip(orig_s["words"], new_s["words"]):
                self.assertEqual(nw["start"], ow["start"])
                self.assertEqual(nw["end"], ow["end"])

        # Text reflects phrase & token corrections cleanly
        self.assertIn("علمود", out["text"])
        self.assertIn("هيچي", out["text"])
        self.assertIn("شگد", out["text"])
        self.assertIn("صادق ستوديو", out["text"])
        self.assertIn("ديسوي", out["text"])
        self.assertIn("الدفع عند الاستلام", out["text"])
        self.assertIn("بغداد", out["text"])

        # 3-to-3 and 2-to-2 phrase fixes also updated word items 1:1
        self.assertEqual(out["words"][4]["word"], "صادق")
        self.assertEqual(out["words"][5]["word"], "ستوديو")
        self.assertEqual(out["words"][9]["word"], "الدفع")
        self.assertEqual(out["words"][10]["word"], "عند")
        self.assertEqual(out["words"][11]["word"], "الاستلام")

        # Corrections schema integrity
        self.assertEqual(out["correction_count"], len(out["corrections"]))
        for corr in out["corrections"]:
            self.assertEqual(set(corr.keys()), {"index", "start", "end", "before", "after", "reason"})
            self.assertNotEqual(corr["before"], corr["after"])
            self.assertIsNotNone(corr["start"])
            self.assertIsNotNone(corr["end"])

        # Also test Sadeq Studio's `text` word key when only segment words are supplied
        studio_tr = {
            "text": "هيجي شكد اربيل",
            "segments": [{"start": 0.0, "end": 1.2, "text": "هيجي شكد اربيل", "words": _make_words(["هيجي", "شكد", "اربيل"], key="text")}],
        }
        studio_out = iap.correct_iraqi_transcript(studio_tr)
        self.assertEqual(len(studio_out["words"]), 3)
        self.assertEqual([w["text"] for w in studio_out["words"]], ["هيچي", "شگد", "أربيل"])
        self.assertEqual([w["start"] for w in studio_out["words"]], [0.0, 0.35, 0.7])

    def test_extract_project_terms_and_fuzzy_levenshtein_snapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            (pdir / "PROJECT.md").write_text(
                "# تعريف المشروع — كيراما بغداد\n"
                "<!-- sadeq:about -->\n"
                "متجر **ترافرتين** و«فيلاكسون» للرخام الطبيعي والأحجار.\n"
                "المنتجات: ترافرتين، `كيراما`، بوتوكس، فيلر.\n"
                "<!-- /sadeq:about -->\n"
                "<!-- sadeq:generated -->\nhttps://example.com/ignored\n<!-- /sadeq:generated -->\n",
                encoding="utf-8",
            )
            (pdir / "STYLE.md").write_text(
                "<!-- sadeq:style -->\nالخط: `Hacen Beirut` — العلامة: **صادق ستوديو**\n<!-- /sadeq:style -->\n",
                encoding="utf-8",
            )
            terms = iap.extract_project_terms(pdir)
            self.assertIn("ترافرتين", terms)
            self.assertIn("فيلاكسون", terms)
            self.assertIn("كيراما", terms)
            self.assertNotIn("https", terms)

            # Fuzzy Levenshtein distance <= 1 snapping on len >= 5 terms
            words = _make_words(["حجر", "ترافيرتين", "بالترافيرتين", "فيلاكسين", "ترافييرتينن", "قصير"])
            res = iap.correct_iraqi_transcript({"words": words}, project_terms=terms)
            self.assertEqual(res["words"][1]["word"], "ترافرتين")
            self.assertEqual(res["words"][2]["word"], "بالترافرتين")
            self.assertEqual(res["words"][3]["word"], "فيلاكسون")
            # Distance >= 2 must NOT falsely snap
            self.assertEqual(res["words"][4]["word"], "ترافييرتينن")
            fuzzy_reasons = [c["reason"] for c in res["corrections"] if c["before"] in ("ترافيرتين", "فيلاكسين")]
            self.assertEqual(fuzzy_reasons, ["project_term_fuzzy", "project_term_fuzzy"])

    def test_commercial_iraqi_terms_custom_lexicon_and_ligatures(self):
        raw = (
            "عدنة توصييل لبغدات والبصره واربيل وكربلا والنجف الاشرف، "
            "للبايجات والاستورات مع كاش عند الإستلام، وفيلار وبوتكس، لا كلام ﻻ ﷲ، والذكاء الإصطناعي."
        )
        res = iap.correct_iraqi_transcript(raw, custom_lexicon={"كودكس": "كوديكس"})
        for term in (
            "توصيل", "لبغداد", "والبصرة", "وأربيل", "وكربلاء", "والنجف الأشرف",
            "للبيجات", "والستورات", "كاش عند الاستلام", "وفيلر", "وبوتوكس",
            "لا", "كلام", "ﻻ", "ﷲ", "والذكاء الاصطناعي",
        ):
            self.assertIn(term, res["text"])

        custom_res = iap.correct_iraqi_transcript("نجرب كودكس هسا", custom_lexicon={"كودكس": "كوديكس"})
        self.assertEqual(custom_res["text"], "نجرب كوديكس هسه")
        self.assertEqual(custom_res["corrections"][0]["reason"], "custom_lexicon")

    def test_performance_under_5ms_per_transcript(self):
        tokens = (
            "هيجي جان شكد كبل يكولون كاعد كدام الكاميرا وكف عالمود هسا ترافيرتين "
            "بايجات استورات بغدات البصره اربيل كربلا صادق ستديو بريميير منتاج تايم لاين"
        ).split() * 4  # 92 words
        tr = {"words": _make_words(tokens, step=0.25)}
        terms = ["ترافرتين", "فيلاكسون", "صادق ستوديو", "كيراما"]
        # Warm-up
        iap.correct_iraqi_transcript(tr, project_terms=terms)
        t0 = time.perf_counter()
        runs = 25
        for _ in range(runs):
            iap.correct_iraqi_transcript(tr, project_terms=terms)
        avg_ms = ((time.perf_counter() - t0) / runs) * 1000.0
        self.assertLess(avg_ms, 5.0, f"Too slow: {avg_ms:.2f}ms/transcript (limit < 5ms)")


class IraqiProsodyDirectorTests(unittest.TestCase):
    def test_multi_clause_classification_all_6_roles_and_controls(self):
        script = (
            "تدرون ليش أغلب فيديوهاتكم متجيب مشاهدات؟ "
            "الناس تمل وتخسر وقتها من أول ثانيتين بدون فائدة. "
            "بس السر مو بالكاميرا الغالية، يعني الفرق الحقيقي بالإيقاع والمونتاج. "
            "إحنا بصادق ستوديو جربنا هالطريقة على 50 مشروع ببغداد والنتيجة مضمونة. "
            "تخيّل الفيديو مالتك يشد المشاهد لآخر ثانية بفرق رهيب! "
            "إذا تريد نفس النتيجة، اكتب كلمة ستوديو بالتعليقات وهسه نراسلك."
        )
        plan = iap.direct_iraqi_prosody(script, persona="confident_modern_iraqi", pace="balanced")
        clauses = plan["clauses"]
        self.assertGreaterEqual(len(clauses), 6)
        self.assertEqual(plan["clause_count"], len(clauses))
        self.assertGreater(plan["total_estimated_dur_sec"], 4.0)

        roles_seen = {c["role"] for c in clauses}
        self.assertTrue(roles_seen.issubset(VALID_ROLES))
        self.assertEqual(roles_seen, VALID_ROLES, f"Expected all 6 roles, got: {[c['role'] for c in clauses]}")
        self.assertEqual(clauses[0]["role"], "hook_interrupt")
        self.assertEqual(clauses[-1]["role"], "warm_cta")

        for idx, c in enumerate(clauses):
            self.assertEqual(set(c.keys()), REQUIRED_CLAUSE_KEYS)
            self.assertEqual(c["index"], idx)
            self.assertTrue(0.75 <= c["speed"] <= 1.20)
            self.assertTrue(0.25 <= c["stability"] <= 0.90)
            self.assertTrue(0.60 <= c["similarity_boost"] <= 0.95)
            self.assertTrue(0.10 <= c["style"] <= 0.85)
            self.assertTrue(180 <= c["pause_after_ms"] <= 340)
            self.assertTrue(isinstance(c["breath_hint"], str) and c["breath_hint"])
            self.assertTrue(isinstance(c["emphasis_words"], list))
            self.assertGreater(c["estimated_dur_sec"], 0.5)

        self.assertIn("eleven_v4", plan["elevenlabs_prompt_plan"])
        self.assertIn('<break time="', plan["elevenlabs_prompt_plan"])
        self.assertIn("VoxCPM2", plan["voxcpm_delivery_notes"])
        self.assertIn("وقفة تنفّس:", plan["voxcpm_delivery_notes"])

    def test_pause_bounds_across_all_paces_and_personas(self):
        script = "شلون تبيع أكثر بالعراق؟ بس بدون تعب، جربنا 30 بيج ببغداد. اكتب تم بالتعليقات."
        for persona in (
            "confident_modern_iraqi",
            "warm_baghdadi_storyteller",
            "energetic_commerce_closer",
            "calm_documentary_authority",
            "unknown_fallback",
        ):
            for pace in ("fast", "balanced", "slow", "deliberate"):
                plan = iap.direct_iraqi_prosody(script, persona=persona, pace=pace)
                self.assertGreaterEqual(plan["clause_count"], 3)
                for c in plan["clauses"]:
                    self.assertGreaterEqual(c["pause_after_ms"], 180)
                    self.assertLessEqual(c["pause_after_ms"], 380)
                    self.assertLessEqual(c["pause_after_ms"], 340)

    def test_does_not_split_iraqi_idioms_mo_zein_and_mo_bas(self):
        plan = iap.direct_iraqi_prosody("الشغل القديم مو زين، هذا العرض مو بس رخيص بل أصلي ومضمون.")
        for c in plan["clauses"]:
            self.assertFalse(c["text"].endswith(" مو"), f"Split broke idiom: {plan['clauses']}")
        self.assertEqual(iap.direct_iraqi_prosody("")["clause_count"], 0)


class ProsodyFFmpegFilterTests(unittest.TestCase):
    def test_empty_single_and_multi_clause_ffmpeg_filters(self):
        self.assertEqual(iap.build_prosody_ffmpeg_filter([]), "")

        single = iap.build_prosody_ffmpeg_filter([{"dynamic_gain_db": 1.2, "pause_after_ms": 250}])
        self.assertIn("[0:a]", single)
        self.assertIn("volume=+1.20dB", single)
        self.assertIn("apad=pad_dur=0.250", single)
        self.assertIn("[aout]", single)

        clauses = [
            {"dynamic_gain_db": 1.2, "pause_after_ms": 270},
            {"dynamic_gain_db": -0.3, "pause_after_ms": 220},
            {"dynamic_gain_db": 0.4, "pause_after_ms": 200},
        ]
        fc = iap.build_prosody_ffmpeg_filter(clauses)
        self.assertIn("volume=+1.20dB", fc)
        self.assertIn("volume=-0.30dB", fc)
        self.assertIn("volume=+0.40dB", fc)
        self.assertEqual(fc.count("acrossfade=d=0.015"), 2)
        self.assertIn("apad=pad_dur=0.285", fc)  # 270ms + 15ms crossfade overlap
        self.assertIn("apad=pad_dur=0.235", fc)  # 220ms + 15ms crossfade overlap
        self.assertIn("apad=pad_dur=0.200", fc)  # tail clause
        self.assertIn("[c0][c1]acrossfade=d=0.015", fc)
        self.assertIn("[m1][c2]acrossfade=d=0.015", fc)
        self.assertTrue(fc.endswith("[aout]"))

    def test_ffmpeg_filter_runs_cleanly_in_real_ffmpeg_if_installed(self):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg not installed on PATH")
        plan = iap.direct_iraqi_prosody("تدرون ليش؟ بس السر بسيط. اكتب تم بالتعليقات.")
        fc = iap.build_prosody_ffmpeg_filter(plan["clauses"])
        cmd = [ffmpeg, "-v", "error"]
        for i in range(len(plan["clauses"])):
            cmd += ["-f", "lavfi", "-i", f"sine=frequency={260 + i * 60}:duration=0.30"]
        cmd += ["-filter_complex", fc, "-map", "[aout]", "-f", "null", "-"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"FFmpeg rejected filter_complex:\n{fc}\nstderr: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
