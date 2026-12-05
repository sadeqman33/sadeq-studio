# Export, visual preflight and observable review

## Visual preflight (`<2 s` contact sheet)

After compiling (`compile_edit_spec`) or submitting an authorized draft, run `render_preflight_sheet` (`POST /api/preflight-sheet` / `workflow.py preflight-sheet`) before committing to a full MP4 export. Inspect the generated PNG contact sheet visually to verify hook readability, Arabic RTL shaping, `<bdi dir="ltr">` numerals, chest safe-zone captions (`y = 56..70%`, `x < 85%`), face clearance, and structured card styling. For single-beat corrections, run `patch_beat` and re-check preflight before rendering.

## Rendering & completion monitoring

Use `export_work(renderer="hybrid", wait=True)` (preferred fast default) or `workflow.py export --project ID --wait`. Verify the intended active `work_id` before export. `GET /api/status/<pid>` is the lightweight source of truth for running/error/output status; preserve each prior export. Never label a work from another active ID as this result, and never report a running job as completed.

## Automated Export QA (`qa_check_export`) & Observable Review

Run `qa_check_export` (`POST /api/export-qa` / `export_qa.py`, also run automatically after `'hybrid'` exports with `qa_report.json` saved inside the export folder) to inspect the produced MP4 read-only across 5 deterministic checks:
1. **`stream_metadata`:** `ffprobe` H.264/HEVC + AAC, expected display dimensions/fps, `yuv420p`, BT.709 color tags (`color_space`/`color_primaries`/`color_transfer`), non-zero duration, and ISO BMFF `moov`-before-`mdat` (`+faststart`) verification.
2. **`black_frames`:** FFmpeg `blackdetect` (fails `>= 2.0 s` anywhere or `> 0.6 s` at `t=0`; warns shorter dark transitions).
3. **`frozen_frames`:** FFmpeg `freezedetect` (warns `>= 1.8 s`, fails `>= 3.0 s`, automatically exempting intentional still-photo/static-card clip ranges from `work`).
4. **`audio_loudness`:** FFmpeg `ebur128` integrated LUFS (`-24..-9`, ideal `-16..-12`) + true-peak clipping (`> -0.3 dBTP` warn / `> 0.0 dBTP` fail) + `silencedetect` mid-reel silence (`> 2.0 s`) / trailing audio cutoff.
5. **`color_fidelity`:** Uncompressed central-crop RGB24 delta comparing source clip vs export (warns `> 6/255`, fails `> 15/255`).

Inspect opening/hold/exit states, clip transitions, behind-subject matte edges, readable Arabic/Latin numbers, and safe placement. Review representative motion/audio segments using tools that actually support playback/listening. A still screenshot or track presence cannot prove audio intelligibility or synchronization; state any material review gap candidly. Use `audit_transcript` (`POST /api/audit-transcript`) to flag Whisper boilerplate hallucinations, stuck repetition loops, or collapsed timestamps without inventing replacement text.

Check requested feeling, coherence, identity, and complete speech, especially dropped takes and conjunctions/negation/price cuts. Inspect the export instead of claiming preview guarantees the encoded result.

## Timestamped Review & Revision Loop (`/review/<pid>/<wid>`)

Always return the actual local MP4 path, `editor_url` (`/?project=<pid>&work=<wid>`), AND `review_url` (`http://127.0.0.1:8794/review/<pid>/<wid>`). On the Review Page, Sadeq can scrub frame-by-frame, compare export versions side-by-side, pin `(x%, y%)` notes by category, approve a version locally, or download the MP4. When Sadeq asks to apply review notes:
1. Call `get_review_notes` (`GET /api/review/<pid>/<wid>`) to read open notes with auto-resolved clip/`source_t`/caption/beat/layer context and `agent_brief`.
2. Apply targeted edits via `patch_beat` or `compile_edit_spec` (using fresh conflict tokens and preserving `locked: true` layers).
3. Run `render_preflight_sheet` → `export_work` → `qa_check_export`.
4. Mark addressed notes done via `resolve_review_notes(project_id, work_id, note_ids, resolution)` and share the SAME `review_url` (auto-refreshes with the new version for Before/After comparison).

For manual DaVinci Resolve finishing when explicitly requested, also run `export_otio` to export a validated `.otio` file strictly inside `<SADEQ_DATA_DIR>/<project_id>/exports/`. Saving the editable draft, exporting `.otio`, and encoding the MP4 are separate outcomes. No publication, account mutation, media upload, or charges are implied by producing a file.

## Output settings & engines

Each independent work saves `export_settings`: resolution `1080` or `4k` and `fps` `30` or `60`. Portrait 4K is `2160×3840`; landscape UHD is `3840×2160`.

- **`hybrid` (Split-Plane Apple Silicon Compositor — fast default):** Decodes/encodes via FFmpeg 8.1 VideoToolbox (`h264_videotoolbox` / `hevc_videotoolbox`, BT.709 faststart, automatic HDR→SDR `tonemap` + `colorspace`), renders Arabic RTL captions and all 11 structured cards (including `hairlineFrame`, 3D-tilted CSS `deviceMockup`, and Smart Arabic Kashida `headGap` on `depthTitle`) once in a single warm headless Chromium sprite baker, animates with Disney timing curves, closed-form damped springs, and directional shutter blur over dirty bounding boxes, supports Apple Vision 1080p/4K behind-subject mattes with border decontamination & progressive 3-plane `rackFocus`, animated frosted glass, J/L audio fades, velocity-driven SFX (`autoVelocitySfx`), sidechain-ducked music, `-14 LUFS` `loudnorm`, post-composite 35mm grain/halation/vignette, and automatic post-export `export_qa` inspection.
- **`remotion`:** Uses persistent content-hashed Webpack bundle caching under `.render-cache/remotion-bundle/`, conservative CPU/RAM worker counts, automatic HDR→SDR tone-mapping, and Apple VideoToolbox hardware encode with CRF 18 software fallback.
- **`hyperframes`:** Supported local HTML/CSS/video compositor with HDR→SDR tone-mapping and shared motion/layer parity.
- **`basic`:** Legacy 720p/30 fallback that refuses independent layers and 4K/60.

4K/60 takes more time and storage than 1080/30. Upscaling low-resolution footage cannot recover recorded detail; rendering 60fps does not invent new camera motion from 30fps footage. No optical-flow interpolation or AI upscaler is connected. Preserve the independent editable work regardless of export engine.

All disposable caches (proxies, procedural grain/light-leak/SFX assets, Vision mattes, Remotion bundles) stay strictly under `<SADEQ_DATA_DIR>/.render-cache/` and are never written next to source media or distributed. Exports retain frozen media independently of cache cleanup. Never restart the service over a running job.
