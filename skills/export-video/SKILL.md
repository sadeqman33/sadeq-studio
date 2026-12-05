---
name: export-video
description: "Render a requested Sadeq Studio work to its actual MP4, inspect the output and return the exact timeline link for manual finishing without publication."
---

# Export and review

Read [the execution contract](../sadeq-studio/references/execution.md) first to resolve the existing runtime/project and preserve independent works. Read the relevant source context before proposing edits. Read [export.md](../sadeq-studio/references/export.md).

## Visual preflight before full render

Before committing to a full MP4 export on a styled or Timeline v2 edit, run `render_preflight_sheet` (`POST /api/preflight-sheet` / `workflow.py preflight-sheet`) to generate a `<2 s` labeled PNG contact sheet covering key timestamps (hook, captions, structured cards, transitions, ending). Inspect the PNG visually for face clearance, chest safe-zone captions (`y = 56..70%`, `x < 85%`), Arabic RTL shaping, BiDi numbers, and visual hierarchy. If a single beat needs a timing/copy/position fix, apply `patch_beat` and re-check preflight before rendering.

## Rendering & completion verification

Check actual available renderers and the exact intended `work_id` before rendering:
- **Fast default (`hybrid`):** Apple Silicon Split-Plane Hybrid Compositor (`export_work(renderer="hybrid", wait=True)` or `POST /api/export` with `renderer: "hybrid"`). Uses VideoToolbox hardware acceleration (`h264_videotoolbox`/`hevc_videotoolbox`), Chromium Blink+HarfBuzz Arabic RTL sprite baking (including Smart Arabic Kashida `headGap`, `hairlineFrame`, and 3D-tilted CSS `deviceMockup`), Disney motion timing, Apple Vision 1080p/4K behind-subject mattes with border decontamination & progressive 3-plane `rackFocus`, animated frosted glass, J/L audio fades, velocity-driven SFX (`autoVelocitySfx`), sidechain-ducked music, `-14 LUFS` `loudnorm`, and post-composite 35mm grain/halation.
- **Additional supported engines:** `remotion` (with persistent Webpack bundle cache) and `hyperframes` remain fully supported when explicitly requested or selected; `basic` is a 720p/30 fallback that refuses independent layers and 4K/60.
- Use `wait: true` on `export_work` (or `--wait` on `workflow.py export`) to poll `GET /api/status/<pid>` cleanly without manual sleep loops. Never report a running job as completed; preserve source media and all prior exports.

## Automated Export QA & Timestamped Review Loop

After export completes, run `qa_check_export` (`POST /api/export-qa` / `export_qa.py`, also triggered automatically after `'hybrid'` exports) to verify all 5 deterministic read-only checks: `stream_metadata` (H.264/HEVC, AAC, dims/fps, `yuv420p`, BT.709 color tags, ISO BMFF `+faststart`), `black_frames`, `frozen_frames` (exempting intentional still-photo/card ranges), `audio_loudness` (`-14 LUFS` target, true-peak clipping, mid-reel/tail silence), and `color_fidelity` (source-to-export RGB delta). Review readable Arabic, whole-word motion, `<bdi dir="ltr">` numerals, behind-subject edges, identity/feeling, coherent speech, and joins with available tools, stating any material unverified listening/motion gap candidly.

Always return the actual local MP4 path, the exact `editor_url` (`/?project=<pid>&work=<wid>`), AND the timestamped Review Page link `review_url` (`http://127.0.0.1:8794/review/<pid>/<wid>`). When Sadeq leaves timestamped review notes and asks to apply them:
1. Call `get_review_notes(project_id, work_id, status="open")` to fetch notes with exact active clip/`source_t`/beat/caption context and `agent_brief`.
2. Apply targeted edits with `patch_beat` or `compile_edit_spec` (preserving all 4 conflict tokens and `locked: true` layers).
3. Visually verify with `render_preflight_sheet` → re-render via `export_work` → verify via `qa_check_export`.
4. Mark addressed notes done via `resolve_review_notes(project_id, work_id, note_ids, resolution)` and share the same `review_url` so Sadeq can compare versions side-by-side.

For manual DaVinci Resolve finishing when explicitly requested, also run `export_otio` (see [davinci-video](../davinci-video/SKILL.md)). Publication remains a separate user action.
