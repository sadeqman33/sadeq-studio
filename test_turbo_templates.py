"""Unit tests for Sadeq Studio v0.30.0 Turbo Scene Compiler (`turbo_templates.py`)."""
from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

import turbo_templates as tt

ROOT = Path(__file__).resolve().parent
SCRIPT_TAG_RE = re.compile(r"<script(?P<attrs>[^>]*)>(?P<body>.*?)</script>", re.I | re.S)


def _extract_inline_js_blocks(html_text: str) -> list[str]:
    blocks: list[str] = []
    for m in SCRIPT_TAG_RE.finditer(html_text):
        attrs = m.group("attrs") or ""
        if re.search(r'\bsrc\s*=', attrs, re.I) or re.search(r'type\s*=\s*["\']importmap["\']', attrs, re.I):
            continue
        body = (m.group("body") or "").strip()
        if body:
            blocks.append(body)
    return blocks


class TestTurboTemplates(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_module_line_budget_and_pure_stdlib_imports(self) -> None:
        src_path = ROOT / "turbo_templates.py"
        source = src_path.read_text(encoding="utf-8")
        line_count = len(source.splitlines())
        self.assertLessEqual(line_count, 440, f"turbo_templates.py has {line_count} lines (max 440)")

        tree = ast.parse(source)
        forbidden = {"numpy", "cv2", "PIL", "Pillow", "scipy", "torch"}
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertTrue(imported.isdisjoint(forbidden), f"Forbidden non-stdlib imports: {imported & forbidden}")

    def test_supported_templates_and_style_pack_mappings(self) -> None:
        self.assertEqual(
            tt.SUPPORTED_TURBO_TEMPLATES,
            ("infinite_spatial_3d", "editorial_bento_pip", "royal_travertine_sanctuary"),
        )
        expected = {
            "custom-infinite-spatial-3d-canvas": "infinite_spatial_3d",
            "device-showcase": "infinite_spatial_3d",
            "custom-pin-driver-motion-reel": "infinite_spatial_3d",
            "custom-frameflow-ui-story": "infinite_spatial_3d",
            "custom-editorial-bento-pip": "editorial_bento_pip",
            "glass-clarity": "editorial_bento_pip",
            "editorial-spotlight": "editorial_bento_pip",
            "hairline-editorial": "editorial_bento_pip",
            "podcast-rhythm": "editorial_bento_pip",
            "custom-royal-travertine-sanctuary": "royal_travertine_sanctuary",
            "luxury-serif-authority": "royal_travertine_sanctuary",
            "walktalk-gold-depth": "royal_travertine_sanctuary",
            "lounge-prestige": "royal_travertine_sanctuary",
            "realestate-speedramp": "royal_travertine_sanctuary",
        }
        for style_id, tpl in expected.items():
            self.assertEqual(tt.STYLE_TO_TURBO_TEMPLATE.get(style_id), tpl)
            self.assertEqual(tt.resolve_turbo_template(style_pack_id=style_id), tpl)

        # template_id takes precedence over style_pack_id; unknown defaults cleanly
        self.assertEqual(
            tt.resolve_turbo_template("luxury-serif-authority", "editorial_bento_pip"),
            "editorial_bento_pip",
        )
        self.assertEqual(tt.resolve_turbo_template("unknown-pack", None), "infinite_spatial_3d")
        self.assertEqual(tt.resolve_turbo_template(None, None), "infinite_spatial_3d")

    def test_normalize_brief_auto_beats_hero_mode_and_clamping(self) -> None:
        # Auto 4 beats from empty brief with defaults
        nb = tt.normalize_turbo_brief({"topic_ar": "تصميم إعلان چاي عراقي فاخر 2026", "mode": "hero"})
        self.assertEqual(nb["mode"], "hero")
        self.assertEqual(nb["duration_sec"], 12.0)
        self.assertEqual(nb["fps"], 60)
        self.assertEqual(nb["template_id"], "infinite_spatial_3d")
        self.assertEqual(len(nb["beats"]), 4)
        self.assertEqual(nb["beats"][0]["start"], 0.0)
        self.assertEqual(nb["beats"][-1]["end"], 12.0)
        self.assertEqual(
            [b["exit_mode"] for b in nb["beats"]],
            ["whip_off", "mask_retract", "recede_blur", "occlude_hold"],
        )
        self.assertEqual(
            [b["glb_asset"] for b in nb["beats"]],
            [
                "/3d-library/neural_core_star.glb",
                "/3d-library/chess_knight_amber.glb",
                "/3d-library/hourglass_emerald.glb",
                "/3d-library/mech_keycap_obsidian.glb",
            ],
        )

        # Duration clamping, invalid mode fallback, script splitting, Iraqi گ/چ preserved
        nb_script = tt.normalize_turbo_brief({
            "title": "موشن گيمز 60fps",
            "script_ar": "شنو چنت تگول عن السرعة؟ الانتباه يضيع بلحظة. هسه الحل بعمق ثلاثي الأبعاد. جرّب صادق ستوديو اليوم",
            "style_pack": "luxury-serif-authority",
            "mode": "HERO",
            "duration_sec": 180.0,
            "fps": 60,
            "palette": {"accent": "#FFD700", "bg": "not-a-color"},
            "custom_html_path": "/tmp/custom_hero.html",
        })
        self.assertEqual(nb_script["mode"], "hero")
        self.assertEqual(nb_script["duration_sec"], 90.0)
        self.assertEqual(nb_script["template_id"], "royal_travertine_sanctuary")
        self.assertEqual(nb_script["palette"]["accent"], "#FFD700")
        self.assertEqual(nb_script["palette"]["bg"], tt.DEFAULT_PALETTES["royal_travertine_sanctuary"]["bg"])
        self.assertEqual(nb_script["custom_html_path"], "/tmp/custom_hero.html")
        self.assertEqual(len(nb_script["beats"]), 4)
        self.assertIn("چنت تگول", nb_script["beats"][0]["headline_ar"])

        # Lower duration clamp & unknown mode -> turbo
        nb_short = tt.normalize_turbo_brief({"duration_sec": 0.5, "mode": "invalid"})
        self.assertEqual(nb_short["duration_sec"], 3.0)
        self.assertEqual(nb_short["mode"], "turbo")

    def test_compile_all_three_templates_under_50ms_and_node_check(self) -> None:
        cases = [
            ("infinite_spatial_3d", "custom-infinite-spatial-3d-canvas", ("evalSpatialCam", "drawTexturedGround", "1.35")),
            ("editorial_bento_pip", "custom-editorial-bento-pip", ("editorial_bento_kit.js", "drawEditorialDotSurface", "drawGraphPaperSurface", "curtainWipeTransition")),
            ("royal_travertine_sanctuary", "custom-royal-travertine-sanctuary", ("drawVenetianArch", "24K SANCTUARY", "drawTexturedGround")),
        ]
        for tid, style_pack, markers in cases:
            with self.subTest(template=tid):
                out_dir = self.tmp_dir / tid
                brief = {
                    "title": f"اختبار {tid} بسرعة 60fps — چاي و گهوة",
                    "topic_ar": "إعلان 3D احترافي بـ 100% سلاسة",
                    "style_pack": style_pack,
                    "duration_sec": 12.0,
                    "fps": 60,
                    "cta_ar": "ابدأ هسه ويا صادق ستوديو",
                }
                res = tt.compile_turbo_scene_html(brief, out_dir)
                self.assertTrue(res["ok"])
                self.assertEqual(res["template_id"], tid)
                self.assertEqual(res["mode"], "turbo")
                self.assertEqual(res["duration_sec"], 12.0)
                self.assertEqual(res["fps"], 60)
                self.assertEqual(res["beat_count"], 4)
                self.assertLess(res["compile_ms"], 50.0, f"{tid} took {res['compile_ms']}ms (>= 50ms)")

                html_path = Path(res["html_path"])
                brief_path = Path(res["brief_path"])
                self.assertTrue(html_path.is_file())
                self.assertTrue(brief_path.is_file())

                saved_brief = json.loads(brief_path.read_text(encoding="utf-8"))
                self.assertEqual(saved_brief["template_id"], tid)

                html_text = html_path.read_text(encoding="utf-8")
                for required in (
                    'dir="rtl"',
                    '<bdi dir="ltr">60fps</bdi>',
                    "چاي",
                    "گهوة",
                    "/studio/ae_motion_kit.js",
                    "/studio/studio_textures.js",
                    "/studio/three/three.module.js",
                    "/studio/studio_glb_loader.mjs",
                    "window.__setTime",
                    "window.__isTransitionWindow",
                    "window.__ready",
                    "window.__SADEQ_OVERRIDES",
                    "StudioTextures",
                    "AEMotion",
                    "elementLifecycle",
                    *markers,
                ):
                    self.assertIn(required, html_text, f"Missing {required!r} in {tid}")

                js_blocks = _extract_inline_js_blocks(html_text)
                self.assertGreaterEqual(len(js_blocks), 1)
                for bi, js_code in enumerate(js_blocks):
                    js_file = out_dir / f"check_{bi}.js"
                    js_file.write_text(js_code, encoding="utf-8")
                    proc = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 0, f"node --check failed for {tid}: {proc.stderr}")

    def test_optional_importmap_omitted_without_glb_and_runtime_execution(self) -> None:
        # Custom beats with no glb_asset should omit Three.js importmap cleanly
        no_glb_dir = self.tmp_dir / "no_glb"
        res = tt.compile_turbo_scene_html({
            "title": "بدون مجسمات 3D",
            "template_id": "editorial_bento_pip",
            "mode": "hero",
            "duration_sec": 8.0,
            "beats": [
                {"id": "b1", "start": 0.0, "end": 4.0, "headline_ar": "أول مشهد گمر", "glb_asset": None, "exit_mode": "whip_off"},
                {"id": "b2", "start": 4.0, "end": 8.0, "headline_ar": "ثاني مشهد چبير", "glb_asset": "", "exit_mode": "recede_blur"},
            ],
        }, no_glb_dir)
        self.assertEqual(res["mode"], "hero")
        self.assertEqual(res["beat_count"], 2)
        html_text = Path(res["html_path"]).read_text(encoding="utf-8")
        self.assertNotIn('type="importmap"', html_text)

        # Execute compiled inline JS for ALL 3 templates in Node with real ae_motion_kit.js + mock Canvas2D
        ae_path = str(ROOT / "ae_motion_kit.js")
        for tid in tt.SUPPORTED_TURBO_TEMPLATES:
            out_dir = self.tmp_dir / f"exec_{tid}"
            comp = tt.compile_turbo_scene_html({"template_id": tid, "duration_sec": 10.0}, out_dir)
            js_code = _extract_inline_js_blocks(Path(comp["html_path"]).read_text(encoding="utf-8"))[0]
            js_path = out_dir / "scene_runtime.js"
            js_path.write_text(js_code, encoding="utf-8")
            harness = r"""
const fs = require('node:fs');
const vm = require('node:vm');
const calls = [];
const grad = { addColorStop() {} };
const ctx = new Proxy({
  measureText: (s) => ({ width: String(s || '').length * 24 }),
  createLinearGradient: () => grad,
  createRadialGradient: () => grad,
  fillText(txt, x, y) { calls.push({ op: 'text', txt, x, y }); },
  translate(x, y) { calls.push({ op: 'tr', x, y }); },
}, {
  get(target, prop) {
    if (prop in target) return target[prop];
    return () => {};
  },
  set(target, prop, val) { target[prop] = val; return true; },
});
const canvas = { width: 1080, height: 1920, getContext: () => ctx };
const sandbox = {
  console, Math, Number, String, Array, Object, Set, Map, Promise, setTimeout, clearTimeout,
  document: { getElementById: () => canvas, createElement: () => canvas, fonts: { ready: Promise.resolve() } },
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
sandbox.StudioTextures = {
  drawTexturedGround: (c, w, h, bg, t) => calls.push({ op: 'tex', bg, t }),
  drawEditorialDotSurface: (c, w, h, bg, t) => calls.push({ op: 'dot', bg, t }),
  drawGraphPaperSurface: (c, w, h, bg, t) => calls.push({ op: 'graph', bg, t }),
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), sandbox);
(async () => {
  const ready = await sandbox.window.__ready;
  if (ready !== true) throw new Error('__ready did not resolve true');
  const transMid = sandbox.window.__isTransitionWindow(1.0);
  const transEdge = sandbox.window.__isTransitionWindow(2.4);
  if (transMid !== false || transEdge !== true) throw new Error(`Bad transition window: mid=${transMid}, edge=${transEdge}`);
  sandbox.window.__SADEQ_OVERRIDES = {
    camera: { panX: 12, panY: -8, zoomOffset: 0.05, rollDeg: 1.0 },
    nodes: { beat_1: { dx: 15, dy: -20, scale: 1.1, rotDeg: 2, text: 'نص معدل مباشر چديد', color: '#FF7A45', visible: true } },
  };
  calls.length = 0;
  sandbox.window.__setTime(0.8);
  const snapA = JSON.stringify(calls.slice(0, 12));
  const sawOverride = calls.some((c) => c.op === 'text' && String(c.txt).includes('نص معدل مباشر چديد'));
  if (!sawOverride) throw new Error('window.__SADEQ_OVERRIDES node text was not rendered');
  calls.length = 0;
  sandbox.window.__setTime(0.8 + 1 / 60);
  const snapB = JSON.stringify(calls.slice(0, 12));
  if (snapA === snapB) throw new Error('Frozen frame detected between adjacent 60fps timestamps');
  for (const t of [0, 2.35, 2.45, 5.0, 7.6, 10.0]) sandbox.window.__setTime(t);
  console.log('OK', process.argv[3]);
})().catch((e) => { console.error(e); process.exit(1); });
"""
            proc = subprocess.run(["node", "-e", harness, ae_path, str(js_path), tid], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"Runtime check failed for {tid}:\n{proc.stderr}\n{proc.stdout}")


if __name__ == "__main__":
    unittest.main()
