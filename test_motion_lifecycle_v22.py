"""Unit tests for Sadeq Studio Motion Lifecycle & Complete Exit Choreography (`ae_motion_kit.js` v2.2.0):
  - Verifies true Easy-In zero-initial-velocity starts on aeSnappy, aeSilk, aeWhipIn, aeGentleExit
  - Verifies C0/C1 continuity across Enter -> Living Hold -> Anticipation -> Intentional Exit
    across all 5 exit modes (`whip_off`, `mask_retract`, `recede_blur`, `contract_replace`, `occlude_hold`)
  - Verifies living drift during hold (`dy` changes continuously, zero dead freeze)
  - Verifies `staggerLifecycle` separates child entrance & exit frames (`first_out` and `reverse`)
  - Verifies `handoffOverlap` returns exact 80-110ms overlapping exit/enter handoff windows
  - Verifies permanent taste rule `core-complete-motion-lifecycle-no-abrupt-vanish` in `studio_taste_memory.py`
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

import studio_taste_memory as stm


_NODE_LIFECYCLE_TEST = r'''
const fs = require('fs');
const vm = require('vm');
const kitPath = process.argv[1];
const code = fs.readFileSync(kitPath, 'utf8');
const sandbox = { globalThis: {} };
sandbox.window = sandbox.globalThis;
vm.runInNewContext(code, sandbox);
const M = sandbox.globalThis.AEMotion;

function assert(cond, msg) {
  if (!cond) throw new Error('ASSERTION FAILED: ' + msg);
}

// 1. Version & exports backwards compatibility
assert(M && M.version === '2.2.0', 'Expected AEMotion.version === 2.2.0, got ' + (M && M.version));
for (const sym of [
  'clamp', 'lerp', 'makeBezier', 'EASE', 'kf',
  'elementLifecycle', 'staggerLifecycle', 'handoffOverlap',
  'phrasePresence', 'colorCurtain', 'softWashCurtain',
  'curtainWipeTransition', 'depthZoomTransition', 'parallaxTransition',
]) {
  assert(sym in M, 'Missing export: ' + sym);
}
assert(typeof M.EASE.aeGentleExit === 'function', 'Missing EASE.aeGentleExit');

// 2. True Easy-In zero-initial-velocity check (compare vs broken power-out 1-(1-0.01)^3.6 = 0.0355)
const vSnappy = M.EASE.aeSnappy(0.01);
const vSilk = M.EASE.aeSilk(0.01);
const vWhipIn = M.EASE.aeWhipIn(0.01);
const vGentle = M.EASE.aeGentleExit(0.01);
assert(vSnappy < 0.008, 'aeSnappy(0.01) too steep (no Easy-In): ' + vSnappy);
assert(vSilk < 0.002, 'aeSilk(0.01) too steep: ' + vSilk);
assert(vWhipIn < 0.005, 'aeWhipIn(0.01) too steep: ' + vWhipIn);
assert(vGentle < 0.005, 'aeGentleExit(0.01) too steep: ' + vGentle);

// 3. Continuity & smoothness across all 5 exit modes at 60fps + exact boundary eps checks
const modes = ['whip_off', 'mask_retract', 'recede_blur', 'contract_replace', 'occlude_hold'];
const tIn = 1.0, tOut = 2.6, enterDur = 0.36, exitDur = 0.22, anticDur = 0.075, occludeDur = 0.38;
const modeStats = {};

for (const exitMode of modes) {
  const opts = {
    exitMode,
    enterDur,
    exitDur,
    occludeDur,
    anticipation: exitMode !== 'occlude_hold',
    anticDur,
    enterY: 32,
    exitY: exitMode === 'mask_retract' ? -16 : (exitMode === 'recede_blur' ? -14 : -36),
  };

  // Hidden before tIn
  const before = M.elementLifecycle(tIn - 0.05, tIn, tOut, opts);
  assert(!before.visible && before.phase === 'hidden' && before.alpha === 0, exitMode + ' should be hidden before tIn');

  // Living drift during hold (zero freeze!)
  const hold1 = M.elementLifecycle(1.60, tIn, tOut, opts);
  const hold2 = M.elementLifecycle(2.10, tIn, tOut, opts);
  assert(hold1.visible && hold2.visible, exitMode + ' must stay visible in hold');
  assert(hold1.phase === 'hold' && hold2.phase === 'hold', exitMode + ' phase must be hold');
  assert(Math.abs(hold2.dy - hold1.dy) > 1.0, exitMode + ' must have continuous living drift during hold');
  assert(hold2.scale > hold1.scale, exitMode + ' must have subtle living scaleCreep');

  // Exact phase seam continuity (micro-epsilon left vs right)
  const seams = [tIn + enterDur, tOut];
  if (opts.anticipation) seams.push(tOut - anticDur);
  const eps = 1e-4;
  for (const s of seams) {
    const L = M.elementLifecycle(s - eps, tIn, tOut, opts);
    const R = M.elementLifecycle(s + eps, tIn, tOut, opts);
    assert(Math.abs(R.dy - L.dy) < 0.05, `${exitMode} dy jump at seam ${s}: ${L.dy} -> ${R.dy}`);
    assert(Math.abs(R.dx - L.dx) < 0.05, `${exitMode} dx jump at seam ${s}: ${L.dx} -> ${R.dx}`);
    assert(Math.abs(R.scale - L.scale) < 0.002, `${exitMode} scale jump at seam ${s}: ${L.scale} -> ${R.scale}`);
    assert(Math.abs(R.alpha - L.alpha) < 0.01, `${exitMode} alpha jump at seam ${s}: ${L.alpha} -> ${R.alpha}`);
    assert(Math.abs(R.clipProgress - L.clipProgress) < 0.01, `${exitMode} clip jump at seam ${s}: ${L.clipProgress} -> ${R.clipProgress}`);
  }

  // 60fps sweep verifying active exit behavior
  const dt = 1 / 60;
  let exitFrames = 0;
  let anticFrames = 0;
  const endT = exitMode === 'occlude_hold' ? (tOut + occludeDur) : (tOut + exitDur);
  for (let t = tIn; t <= endT + 0.1; t += dt) {
    const st = M.elementLifecycle(t, tIn, tOut, opts);
    if (st.phase === 'anticipation') anticFrames++;
    if (st.phase === 'exit' && st.visible) exitFrames++;
  }
  assert(exitFrames >= 8, `${exitMode} exited too abruptly (only ${exitFrames} visible exit frames at 60fps)`);
  if (opts.anticipation) {
    assert(anticFrames >= 3, `${exitMode} missing anticipation frames (${anticFrames})`);
  }

  if (exitMode === 'occlude_hold') {
    const midOcc = M.elementLifecycle(tOut + 0.36, tIn, tOut, opts);
    assert(midOcc.visible && midOcc.alpha === 1, 'occlude_hold must remain alpha=1 visible during wipe coverage');
    const afterOcc = M.elementLifecycle(tOut + occludeDur + 0.02, tIn, tOut, opts);
    assert(!afterOcc.visible && afterOcc.phase === 'hidden', 'occlude_hold should hide cleanly after wipe completes');
  } else {
    const midExit = M.elementLifecycle(tOut + exitDur * 0.5, tIn, tOut, opts);
    assert(midExit.visible && midExit.phase === 'exit', `${exitMode} must remain visible mid-exit`);
    if (exitMode === 'mask_retract') {
      assert(midExit.clipProgress < 0.9 && midExit.alpha > 0.95, 'mask_retract should retract clip before tail fade');
    }
    if (exitMode === 'recede_blur') {
      assert(midExit.blurPx > 0.5 && midExit.scale < hold2.scale, 'recede_blur should increase blur & recede scale');
    }
    const afterExit = M.elementLifecycle(tOut + exitDur + 0.02, tIn, tOut, opts);
    assert(!afterExit.visible && afterExit.phase === 'hidden', `${exitMode} must be cleanly hidden after exit`);
  }
  modeStats[exitMode] = { anticFrames, exitFrames };
}

// 4. Staggered child entrances & cascading exits (children never die on the exact same frame)
const c0In = M.staggerLifecycle(1.12, 0, 4, 1.0, 2.5, { staggerIn: 0.055, staggerOut: 0.045 });
const c3In = M.staggerLifecycle(1.12, 3, 4, 1.0, 2.5, { staggerIn: 0.055, staggerOut: 0.045 });
assert(c0In.enterProgress > c3In.enterProgress, 'Child 0 must lead Child 3 on entrance');

const c0Out = M.staggerLifecycle(2.62, 0, 4, 1.0, 2.5, { staggerIn: 0.055, staggerOut: 0.045, exitOrder: 'first_out' });
const c3Out = M.staggerLifecycle(2.62, 3, 4, 1.0, 2.5, { staggerIn: 0.055, staggerOut: 0.045, exitOrder: 'first_out' });
assert(c3Out.exitProgress < c0Out.exitProgress, 'Child 3 must trail Child 0 during first_out staggered exit');

const c0Rev = M.staggerLifecycle(2.62, 0, 4, 1.0, 2.5, { staggerIn: 0.055, staggerOut: 0.045, exitOrder: 'reverse' });
const c3Rev = M.staggerLifecycle(2.62, 3, 4, 1.0, 2.5, { staggerIn: 0.055, staggerOut: 0.045, exitOrder: 'reverse' });
assert(c3Rev.exitProgress > c0Rev.exitProgress, 'Child 3 must lead Child 0 during reverse staggered exit');

// 5. Handoff overlap helper (80-110ms window)
const ho = M.handoffOverlap(3.0);
assert(Math.abs(ho.overlapSec - 0.09) < 1e-6, 'Default overlapSec should be 0.09');
assert(Math.abs(ho.exitStart - 2.91) < 1e-6, 'Default exitStart should be 2.91');
assert(Math.abs(ho.nextEnterStart - 3.0) < 1e-6, 'Default nextEnterStart should be 3.0');

console.log(JSON.stringify({ ok: true, version: M.version, vSnappy, vSilk, vWhipIn, vGentle, modeStats }));
'''


class MotionLifecycleV22Tests(unittest.TestCase):
    def test_ae_motion_kit_v22_syntax_and_lifecycle_math(self) -> None:
        kit = REPO_ROOT / "ae_motion_kit.js"
        self.assertTrue(kit.is_file())
        chk = subprocess.run(["node", "--check", str(kit)], capture_output=True, text=True, timeout=10)
        self.assertEqual(chk.returncode, 0, chk.stderr)

        run = subprocess.run(["node", "-e", _NODE_LIFECYCLE_TEST, str(kit)], capture_output=True, text=True, timeout=15)
        self.assertEqual(run.returncode, 0, run.stderr or run.stdout)
        res = json.loads(run.stdout.strip().splitlines()[-1])
        self.assertTrue(res["ok"])
        self.assertEqual(res["version"], "2.2.0")

    def test_taste_memory_enforces_complete_motion_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            doc = stm.load_taste_memory(data_dir=td, ensure_disk=True)
            ids = {e.get("id") for e in doc["entries"]}
            self.assertIn("core-complete-motion-lifecycle-no-abrupt-vanish", ids)
            self.assertIn("v2.2.0", doc["engines"].get("ae_motion_kit.js", ""))
            self.assertIn("elementLifecycle", doc["engines"].get("ae_motion_kit.js", ""))

            digest = stm.compact_prompt_summary(data_dir=td)
            joined = "\n".join(digest["active_rules_ar"])
            self.assertIn("elementLifecycle", joined)
            self.assertIn("Intentional Exit", joined)


if __name__ == "__main__":
    unittest.main()
