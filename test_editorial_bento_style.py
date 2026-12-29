"""Unit tests for Sadeq Studio's Editorial Bento Kit, Dot/Graph Tactile Surfaces & 4-Question Style Interview."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

import memory_documents as md
import style_interview as si
import style_packs as sp


class EditorialBentoAndStyleInterviewTests(unittest.TestCase):
    def test_js_syntax_and_all_macros_render_rtl_and_ltr(self) -> None:
        for fname in ('studio_textures.js', 'editorial_bento_kit.js'):
            p = REPO_ROOT / fname
            self.assertTrue(p.is_file(), f'Missing {fname}')
            chk = subprocess.run(['node', '--check', str(p)], capture_output=True, text=True, timeout=10)
            self.assertEqual(chk.returncode, 0, msg=f'node --check failed on {fname}: {chk.stderr}')

        harness = r"""
const path = require('path');
const root = process.argv[1];

// Minimal deterministic Canvas 2D mock supporting document.createElement('canvas')
let drawCalls = 0;
function makeMockCtx() {
  const grad = { addColorStop() {} };
  return new Proxy({
    measureText(s) { return { width: String(s || '').length * 24 }; },
    createImageData(w, h) { return { width: w, height: h, data: new Uint8ClampedArray(w * h * 4) }; },
    createLinearGradient() { return grad; },
    createRadialGradient() { return grad; },
    putImageData() { drawCalls++; },
    drawImage() { drawCalls++; },
    fillRect() { drawCalls++; },
    fillText() { drawCalls++; },
    stroke() { drawCalls++; },
    fill() { drawCalls++; },
    arc() { drawCalls++; },
    rect() {},
    beginPath() {},
    closePath() {},
    moveTo() {},
    lineTo() {},
    quadraticCurveTo() {},
    clip() {},
    save() {},
    restore() {},
    translate() {},
    rotate() {},
    scale() {},
    setLineDash() {},
    clearRect() {},
  }, {
    get(target, prop) { return prop in target ? target[prop] : undefined; },
    set(target, prop, val) { target[prop] = val; return true; },
  });
}

global.document = {
  createElement() {
    return { width: 1080, height: 1920, getContext: () => makeMockCtx() };
  },
};

require(path.join(root, 'ae_motion_kit.js'));
const textures = require(path.join(root, 'studio_textures.js'));
const kit = require(path.join(root, 'editorial_bento_kit.js'));

const ctx = makeMockCtx();
const mockImg = { width: 900, height: 1600 };

for (const dir of ['rtl', 'ltr']) {
  for (const t of [0.10, 1.40, 2.90]) {
    textures.drawEditorialDotSurface(ctx, 1080, 1920, '#46583F', t, { dotStep: 28 });
    textures.drawGraphPaperSurface(ctx, 1080, 1920, '#F9F2CB', t, { minorStep: 36 });
    kit.drawBreakoutBottomPip(ctx, mockImg, mockImg, 64, 1116, 952, 840, t, { tIn: 0, tOut: 2.8, dir });
    kit.drawShoulderCardFan(ctx, null, 540, 1180, t, { tIn: 0, tOut: 2.8, dir });
    kit.drawExtrudedEditorialWord(ctx, dir === 'rtl' ? 'أبداً' : 'never', 540, 420, t, { tIn: 0, tOut: 2.8, dir });
    kit.drawExtrudedEditorialWord(ctx, dir === 'rtl' ? 'ستايلك.' : 'style.', 540, 560, t, { tIn: 0, tOut: 2.8, dir, climaxBrush: true });
    kit.drawRadialTeamRing(ctx, dir === 'rtl' ? 'ريل' : 'reel', 16, 540, 620, 220, t, { tIn: 0, tOut: 2.8, dir });
    kit.drawDiagonalKineticWallpaper(ctx, null, 1080, 1920, t, { tIn: 0, tOut: 2.8, dir });
    kit.drawWatermarkStepFlipBadge(ctx, dir === 'rtl' ? '١' : '1', 'الخطوة ١', 'مهارة المونتاج', 540, 640, t, { tIn: 0, tOut: 2.8, dir });
    kit.drawSimulatedChatCard(ctx, 'Sadeq Studio', null, 80, 460, 920, 460, t, { tIn: 0, tOut: 2.8, dir });
    kit.drawBentoBrandKit2x2(ctx, 80, 320, 920, 540, t, { tIn: 0, tOut: 2.8, dir });
    kit.drawAvatarCursorChecklist(ctx, 90, 420, 900, 480, t, { tIn: 0, tOut: 2.8, dir, avatarImg: mockImg });
    kit.drawThreeStageProcessEndCard(ctx, null, 72, 540, 936, 420, t, { tIn: 0, tOut: 2.8, dir });
  }
}
console.log(JSON.stringify({ ok: true, drawCalls, exports: Object.keys(kit) }));
"""
        proc = subprocess.run(['node', '-e', harness, str(REPO_ROOT)], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, msg=f'EditorialBentoKit runtime test failed:\n{proc.stderr}\n{proc.stdout}')
        payload = json.loads(proc.stdout.strip())
        self.assertTrue(payload['ok'])
        self.assertGreater(payload['drawCalls'], 50)
        for fn in (
            'drawEditorialDotSurface',
            'drawGraphPaperSurface',
            'drawBreakoutBottomPip',
            'drawShoulderCardFan',
            'drawExtrudedEditorialWord',
            'drawRadialTeamRing',
            'drawDiagonalKineticWallpaper',
            'drawWatermarkStepFlipBadge',
            'drawSimulatedChatCard',
            'drawBentoBrandKit2x2',
            'drawAvatarCursorChecklist',
            'drawThreeStageProcessEndCard',
        ):
            self.assertIn(fn, payload['exports'])

    def test_style_interview_questions_and_style_md_publish(self) -> None:
        qs = si.get_style_interview_questions()
        self.assertEqual(len(qs), 4)
        self.assertEqual([q['id'] for q in qs], ['liked_references', 'hard_bans', 'brand_assets', 'framing_and_pacing'])

        with tempfile.TemporaryDirectory() as td:
            folder = Path(td) / 'brand_proj'
            project = {'id': 'p_bento', 'name': 'مشروع اختباري', 'assets': [], 'video_analyses': {}}
            res = si.apply_style_interview(
                project,
                {
                    'liked_references': 'إيقاع سريع كل ثانيتين مع إنفوجرافيك علوي نظيف',
                    'hard_bans': 'ممنوع ألوان نيون، ممنوع انتقال دائري وراء الرأس، ممنوع تكرار نفس الوش',
                    'brand_assets': 'خط 29LT Bukra + Amiri، ألوان زيتوني وكريمي، فولي ورق خفيف',
                    'framing_and_pacing': 'عراقي قريب مع تبديل تفريغ كامل ونافذة PIP ببروز الرأس',
                },
                project_folder=folder,
            )
            self.assertTrue(res['ok'])
            self.assertEqual(res['warnings'], [])
            self.assertEqual(set(res['pinned_fields']), {'style', 'voice', 'avoid'})
            style_md = (folder / 'STYLE.md').read_text(encoding='utf-8')
            learnings_md = (folder / 'LEARNINGS.md').read_text(encoding='utf-8')
            parsed_style = md.parse('STYLE.md', style_md)
            parsed_learnings = md.parse('LEARNINGS.md', learnings_md)
            self.assertIn('29LT Bukra', parsed_style['style'])
            self.assertIn('ممنوع ألوان نيون', parsed_style['avoid'])
            self.assertIn('نافذة PIP', parsed_style['voice'])
            self.assertIn('Style Interview', parsed_learnings['notes'])

    def test_custom_editorial_bento_style_pack_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'data'
            saved = sp.save_custom_style_pack(
                data_dir,
                {
                    'id': 'custom-editorial-bento-pip',
                    'name_ar': 'بينتو تحريري ونافذة PIP ذكية',
                    'name_en': 'Editorial Bento & Breakout PIP',
                    'typography': {'display_weight': 800, 'caption_weight': 500, 'emphasis_weight': 700, 'display_size': 112, 'caption_size': 52},
                    'captions': {'theme': 'one_loud_word', 'safe_y_pct': 64.0, 'x_pct': 46.0, 'max_width_pct': 76.0},
                    'surface': {'mode': 'editorial_dot_and_graph_bento', 'depth_behind_subject': True},
                    'motion': {'spring_preset': 'snappy_card', 'default_transition': {'type': 'rackFocus', 'duration': 0.26}},
                    'extracted_palette': {'brand_primary': '#46583F', 'primary_accent': '#F9F2CB', 'ink': '#FDF9D6'},
                },
            )
            self.assertEqual(saved['id'], 'custom-editorial-bento-pip')
            resolved = sp.get_style_pack('custom-editorial-bento-pip', data_dir=data_dir)
            self.assertEqual(resolved['palette']['brand_primary'], '#46583F')
            self.assertEqual(resolved['palette']['primary_accent'], '#F9F2CB')
            self.assertTrue(resolved['surface']['depth_behind_subject'])


if __name__ == '__main__':
    unittest.main()
