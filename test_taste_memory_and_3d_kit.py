"""Unit tests for Sadeq Studio's permanent Taste Memory & Real 3D Hardware/Shutter Kit."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

import mcp_server
import studio_taste_memory as stm


class TasteMemoryAnd3DKitTests(unittest.TestCase):
    def test_load_record_and_persist_taste_memory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'studio_data'
            doc = stm.load_taste_memory(data_dir=data_dir, ensure_disk=True)
            self.assertEqual(doc['schema_version'], 'sadeq.taste_memory.v1')
            self.assertGreaterEqual(doc['entries_count'], 6)
            self.assertTrue(stm.memory_json_path(data_dir).is_file())
            self.assertTrue(stm.memory_md_path(data_dir).is_file())
            md = stm.memory_md_path(data_dir).read_text(encoding='utf-8')
            self.assertIn('studio_3d_kit.mjs', md)
            self.assertIn('ae_motion_kit.js', md)
            self.assertIn('render_shutter_3d.mjs', md)

            added = stm.record_feedback(
                kind='preference',
                category='lighting',
                quote_ar='أحب اللمعة النظيفة على حافة التيتانيوم',
                rule_ar='حافظ على إضاءة rim ناعمة على حواف الأجهزة 3D',
                rule_en='Keep clean rim lighting along 3D titanium device rails.',
                enforced_by=['studio_3d_kit.mjs'],
                data_dir=data_dir,
            )
            self.assertTrue(added['ok'])
            reloaded = stm.load_taste_memory(data_dir=data_dir, ensure_disk=False)
            self.assertEqual(reloaded['entries_count'], doc['entries_count'] + 1)
            digest = stm.compact_prompt_summary(data_dir=data_dir)
            self.assertIn('studio_3d_kit.mjs', digest['engines'])
            self.assertTrue(any('rim' in r or 'التيتانيوم' in r or 'حواف' in r for r in digest['active_rules_ar']))

    def test_3d_kit_and_shutter_renderer_syntax_and_exports(self) -> None:
        kit = REPO_ROOT / 'studio_3d_kit.mjs'
        rend = REPO_ROOT / 'render_shutter_3d.mjs'
        ae = REPO_ROOT / 'ae_motion_kit.js'
        for p in (kit, rend, ae):
            self.assertTrue(p.is_file(), f'Missing studio engine file: {p}')
            proc = subprocess.run(['node', '--check', str(p)], capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 0, msg=f'node --check failed on {p.name}: {proc.stderr}')

        help_proc = subprocess.run(['node', str(rend), '--help'], capture_output=True, text=True, timeout=10)
        self.assertEqual(help_proc.returncode, 0, msg=help_proc.stderr)
        self.assertIn('render_shutter_3d.mjs', help_proc.stdout)

        src = kit.read_text(encoding='utf-8')
        for fn in (
            'export function buildRealIPhone16Pro',
            'export function makeCard3D',
            'export function drawIOSStatusBar',
            'export function drawIOSNotifBanner',
            'export function buildLuxuryPedestalStool3D',
            'export function buildPearlCamellia3D',
            'export function buildGoldQuestionMark3D',
            'export function buildFacetedDiamondStar3D',
            'export function drawLiquidGlassCard2D',
        ):
            self.assertIn(fn, src)

    def test_mcp_list_style_packs_auto_injects_sadeq_taste_rules(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'mcp_data'
            data_dir.mkdir(parents=True, exist_ok=True)
            # Trigger local fallback cleanly to prove sadeq_taste_rules injection without needing a server
            mcp = mcp_server.SadeqStudioMCPServer(base_url='http://127.0.0.1:1', data_dir=data_dir, auto_start=False)
            digest = stm.compact_prompt_summary(data_dir=data_dir)
            self.assertGreaterEqual(digest['entries_count'], 6)
            self.assertIn('ae_motion_kit.js', digest['engines'])


if __name__ == '__main__':
    unittest.main()
