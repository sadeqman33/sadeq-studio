"""Unit tests for Sadeq Studio's 0-Cut Infinite Spatial 3D Artboard Kit & Studio Virtual Mounts."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))


class InfiniteSpatialKitTests(unittest.TestCase):
    def test_syntax_and_shutter_renderer_virtual_mounts(self) -> None:
        kit = REPO_ROOT / 'infinite_spatial_kit.mjs'
        rend = REPO_ROOT / 'render_shutter_3d.mjs'
        for p in (kit, rend):
            self.assertTrue(p.is_file(), f'Missing {p.name}')
            chk = subprocess.run(['node', '--check', str(p)], capture_output=True, text=True, timeout=10)
            self.assertEqual(chk.returncode, 0, msg=f'node --check failed on {p.name}: {chk.stderr}')

        rend_src = rend.read_text(encoding='utf-8')
        self.assertIn("studio/infinite_spatial_kit.mjs", rend_src)
        self.assertIn("studio/editorial_bento_kit.js", rend_src)

    def test_spatial_camera_math_pbr_builders_and_2d_hud_helpers(self) -> None:
        esm_script = r"""
import { pathToFileURL } from 'node:url';
import path from 'node:path';

const root = process.argv[1];
const kit = await import(pathToFileURL(path.join(root, 'infinite_spatial_kit.mjs')).href);

// 1. Pixel-locked camera math
const camZ = kit.computePixelLockedCameraZ(1920, 120, 36);
if (!(camZ > 24.0 && camZ < 25.5)) throw new Error('Unexpected camZ: ' + camZ);

// 2. Camera whip schedule & 14x transition window
const stations = [
  { id: 'S1', x: 0, y: 0 },
  { id: 'S2', x: -1180, y: 920, whipStart: 2.40, whipDur: 0.38 },
  { id: 'S3', x: 140, y: 2180, whipStart: 5.00, whipDur: 0.38 },
];
const sched = kit.buildSpatialCameraSchedule(stations, { duration: 8.0 });
if (sched.isTransitionWindow(1.00) !== false) throw new Error('Expected hold at 1.00s');
if (sched.isTransitionWindow(2.58) !== true) throw new Error('Expected transition at 2.58s');
const midWhip = sched.getCameraState(2.59);
if (!(midWhip.zoom < 0.99)) throw new Error('Expected mid-whip optical zoom dip, got ' + midWhip.zoom);
const settled = sched.getCameraState(3.60);
if (Math.abs(settled.x - (-1180)) > 20 || Math.abs(settled.y - 920) > 20) {
  throw new Error('Settled coordinates drifted: ' + JSON.stringify(settled));
}

// 3. Lightweight THREE mock to verify all 8 3D PBR builders construct cleanly without runtime errors
class Vec3 { constructor(x=0,y=0,z=0){ this.x=x; this.y=y; this.z=z; } set(x,y,z){ this.x=x; this.y=y; this.z=z; } setScalar(s){ this.x=this.y=this.z=s; } }
class Vec2 { constructor(x=0,y=0){ this.x=x; this.y=y; } }
class Node3D { constructor(){ this.children=[]; this.position=new Vec3(); this.rotation=new Vec3(); this.scale=new Vec3(1,1,1); } add(...xs){ this.children.push(...xs); } }
class Shape { moveTo(){} lineTo(){} quadraticCurveTo(){} bezierCurveTo(){} closePath(){} getPoints(n=8){ return Array.from({length:n},(_,i)=>new Vec2(Math.cos(i),Math.sin(i))); } }
class Geo { center(){} translate(){} }
const THREE = {
  Vector2: Vec2, Vector3: Vec3, Group: Node3D, Mesh: Node3D, Shape,
  MeshPhysicalMaterial: class { constructor(o){ Object.assign(this,o); } },
  ExtrudeGeometry: Geo, TorusGeometry: Geo, SphereGeometry: Geo,
  LatheGeometry: Geo, TubeGeometry: Geo, BoxGeometry: Geo, CylinderGeometry: Geo,
  CatmullRomCurve3: class { constructor(pts){ this.pts=pts; } },
};

const wp = kit.worldPosFromStation(THREE, stations[1], 120, -240, 0.5, 120);
if (Math.abs(wp.x - (-1060/120)) > 1e-6 || Math.abs(wp.y - (-680/120)) > 1e-6) {
  throw new Error('Bad worldPosFromStation: ' + JSON.stringify(wp));
}

const mats = kit.createSpatialPBRMaterials(THREE);
const objs = [
  kit.buildFourWingPrismEmblem3D(THREE, { materials: mats }).group,
  kit.buildLiquidChromeCursor3D(THREE, { materials: mats }),
  kit.buildChessKnightAndPawn3D(THREE, { materials: mats }).group,
  kit.buildArabicQuestionMark3D(THREE, { materials: mats }),
  kit.buildGlowingSquircleIcon3D(THREE, null, { materials: mats }),
  kit.buildLiquidChromeZero3D(THREE, { materials: mats }),
  kit.buildBezierKeyframeDiamond3D(THREE, { materials: mats }),
  kit.buildShutterHourglass3D(THREE, { materials: mats }),
];
if (objs.some((o) => !o || !Array.isArray(o.children) || o.children.length === 0)) {
  throw new Error('One or more 3D prop builders returned empty group');
}

// 4. 2D HUD helpers
let draws = 0;
const grad = { addColorStop() {} };
const ctx = new Proxy({
  createRadialGradient() { return grad; },
  measureText(s) { return { width: String(s).length * 10 }; },
  beginPath() {}, closePath() {}, arc() { draws++; }, moveTo() {}, lineTo() {},
  fill() { draws++; }, stroke() { draws++; }, fillRect() { draws++; }, strokeRect() { draws++; },
  fillText() { draws++; }, save() {}, restore() {}, translate() {}, rotate() {}, setLineDash() {},
}, { set(t,k,v){ t[k]=v; return true; } });

kit.drawOrbitalRadarBackdrop2D(ctx, 540, 960, 1.5);
kit.drawAEMarqueeSelection2D(ctx, 220, 760, 640, 260, '1080x1920 · 60fps');
if (draws < 20) throw new Error('Expected 2D HUD draw calls, got ' + draws);

console.log(JSON.stringify({ ok: true, camZ: Number(camZ.toFixed(4)), draws, propsBuilt: objs.length }));
"""
        proc = subprocess.run(
            ['node', '--input-type=module', '-e', esm_script, str(REPO_ROOT)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, msg=f'infinite_spatial_kit.mjs runtime test failed:\n{proc.stderr}\n{proc.stdout}')
        payload = json.loads(proc.stdout.strip())
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['propsBuilt'], 8)
        self.assertGreater(payload['draws'], 20)


if __name__ == '__main__':
    unittest.main()
