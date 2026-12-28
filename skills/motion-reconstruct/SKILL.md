---
name: motion-reconstruct
description: "Reverse-engineer any reference video's pacing, easing curves, lighting arc, and audio/SFX rhythm into an editable Sadeq Studio timeline, then verify and surgically iterate via closed-loop motion & visual diff parity."
---

# Closed-loop motion & style reconstruction

Use this skill when the user wants to dissect and faithfully replicate the editing rhythm, motion feel, easing/spring curves, visual cadence, or audio/SFX timing of a reference video inside Sadeq Studio — and prove the match quantitatively and visually instead of guessing.

Read `../sadeq-studio/references/execution.md` and `../sadeq-studio/references/craft-playbook.md` first. Keep source media strictly read-only, persist all outputs inside the configured local data directory, and **never** copy reference speech, reference footage, or commercial claims onto a user's project.

## The 5-step closed-loop workflow

### 1. Forensically dissect the reference (keep & WATCH the actual reference video!)
Call `analyze_reference_link` (`POST /api/reference-gateway/analyze` or `workflow.py analyze-link --keep-video`) on the public unauthenticated URL, read-only local clip, or project asset:
- **MANDATORY:** Pass `keep_video: true` so `source_ref.mp4` stays cached read-only under `<SADEQ_DATA_DIR>/.render-cache/reference-gateway/<ref_id>/`, AND **watch the actual `source_ref.mp4` frames & audio** alongside `hook_strip_path` & `contact_sheet_path`. Never design a clone purely from palette/FPS JSON metadata!
- Check Sadeq's permanent taste ledger (`workflow.py taste-show`) before building: if the source features a real 3D smartphone/device, environmental billboard, or floating 3D card universe, build genuine Three.js PBR hardware (`studio_3d_kit.mjs`) + `ae_motion_kit.js` Easy-In/Out keyframes + `render_shutter_3d.mjs` (180° shutter blur) — NEVER flat 2D rounded-rectangle mockups!
- Extract the concrete editing DNA:
  - **Pacing & cuts:** ASL, hook ASL, climax min shot, hold ratio.
  - **Easing & motion physics:** distinguish `snap_cut`, `easeOutCubic_decel` (fast entry + crisp settle), `easeInCubic_accel` (whip build-up), `easeInOut_bell`, `spring_overshoot` (elastic bounce), and `sustained_motion`.
  - **Visual framing & tone arc:** dark/warm/light mood, contrast arc across hook → body → CTA, upper-35% headroom for behind-subject depth titles, and OCR text placement zones.
  - **Audio/SFX envelope:** integrated LUFS, BPM, beat-sync ratio, bass drops, and canonical SFX transient moments (`thump_soft`, `whoosh_soft`, `pop_subtle`, `tick_muted`, `riser_soft`).

### 2. Reconstruct on the user's OWN real footage
- Fetch `get_work_context` for the user's selected assets (up to 12) to obtain all 4 optimistic conflict tokens (`work_id`, `memory_revision`, `base_fingerprint`, `asset_fingerprints`), brand palette memory, prosody-annotated transcripts, and face/chest safe zones.
- Compile the reconstructed style onto the user's own footage via `apply_reference_style` (passing `ref_id` or the synthesized `custom-<slug>` pack) or author a precision `sadeq.edit_spec.v1` and compile via `compile_edit_spec`.
- Always preserve manual `locked: true` layers and per-project brand palette precedence (`respect_brand_memory: true` unless the user explicitly asks to adopt the reference palette).

### 3. Fast visual preflight & export
- Call `render_preflight_sheet` (`<2 s`) to verify Arabic RTL shaping, `<bdi dir="ltr">` numerals, chest safe zone (`y = 56..70%`, `x < 85%`), and subject clearance before committing to a full render.
- Export via `export_work(renderer="hybrid", wait=True)` (or `remotion`/`hyperframes` when requested).

### 4. Prove fidelity with `verify_reference_parity`
Run Sadeq Studio's native closed-loop Motion, Easing & Audio/SFX Parity verifier:
- MCP tool: `verify_reference_parity(ref_id=..., project_id=..., work_id=...)` (or pass explicit `reference_path` / `clone_path`).
- HTTP endpoint: `POST /api/reference-gateway/verify-parity`.
- CLI: `python3 workflow.py verify-parity --ref-id <ref_id> --project <project_id> --work <work_id>`.

Inspect BOTH the structured metrics AND the generated 3-row visual proof sheet (`diff_sheet_path` showing **REF | CLONE | DIFF HEATMAP**):
- **`scores.overall_parity_pct`:** `>= 76%` → `verdict: "pass"`; `54–75.9%` → `iterate`; `< 54%` → `needs_rework`.
- **`scores.motion_timing_lag_ms`:** aim for `|lag| <= 140 ms` (positive = clone is late, pull beats earlier; negative = clone is early, delay beats).
- **`scores.audio_sync_pct` & `audio_timing_lag_ms`:** verify SFX hits and beat transients lock tightly to the reference's rhythmic impulses.
- **`reference.bursts` vs `clone.bursts`:** confirm burst count, timestamps, and dominant easing profiles match (e.g., don't substitute a sluggish linear slide for a `snap_cut` or `easeOutCubic_decel`).
- **`scores.luma_arc_parity_pct` & `blurred_structure_pct`:** confirm dark/light transitions and visual composition flow match even when the subject/text is completely different.

### 5. Surgical iteration loop (max 3 passes)
If `verdict != "pass"` or `drifts` reports high/medium deviations:
1. Read each pinpoint drift (`t_sec`, `kind`, `delta`, `suggestion_ar`):
   - `global_timing_offset` → shift beat start delays / cut timings by `-delta ms` via `patch_beat`.
   - `motion_energy_gap` → tighten cut cadence, camera punch/whip, or spring/easing curve at `t_sec`.
   - `tone_exposure_gap` → align flash/dark-out/backdrop transition at `t_sec`.
   - `audio_sfx_gap` → add, trim, or re-align SFX transient or music drop at `t_sec`.
2. Re-export and re-run `verify_reference_parity`.
3. Once `verdict == "pass"`, run `qa_check_export` (BT.709, faststart, `-14 LUFS`, zero black/frozen defects) and return the actual MP4, `editor_url`, `review_url`, parity scores, and the `parity_diff_sheet.png` proof image.
