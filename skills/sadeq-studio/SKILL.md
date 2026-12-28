---
name: sadeq-studio
description: "Create an editable video for a saved Sadeq Studio project from a chat brief; route analysis, style, speech, text, timeline and export through the packaged workflows."
---

# Studio workflow

You are the creative agent in this chat; the Studio is the local executor and manual finishing editor. Read [execution.md](references/execution.md) first. Use the user's project, requested feeling and actual assets. Reuse saved knowledge rather than learn the project from scratch every time.

For a motion bank request, read [motion-bank.md](references/motion-bank.md). For universal vertical editing craft (3 luxury/walk-and-talk/speed-ramp archetypes, 70/20/10 transition budget, 3-plane Z-depth headroom, Arabic/Iraqi RTL anti-defect rules, and anti-AI realism checklist), read [craft-playbook.md](references/craft-playbook.md).

## Fast 2–3 turn AI workflow (MCP `mcp_server.py` or `workflow.py`)

Prefer the local loopback MCP server (`python3 mcp_server.py`, strictly bound to `http://127.0.0.1:8794`, 28 typed tools) or the matching `workflow.py` commands so every edit stays fast, deterministic, and 100% manually editable in Studio:

1. **Discover context, Sadeq's Taste Memory, style DNA & transcript audit (Turn 1):**
   - Resolve the project (`list_projects`), search footage across filenames/transcripts/prosody/visual notes (`search_media`), and inspect available Style Packs (`list_style_packs` tailored to `project_id`, returning all 12 built-in packs, all saved custom/Pinterest packs under `<SADEQ_DATA_DIR>/style-packs/`, AND Sadeq's permanent feedback ledger `sadeq_taste_rules` from `studio_taste_memory.py`!) and locally installed fonts (`list_fonts`). Always read `sadeq_taste_rules` (or `workflow.py taste-show`) before designing, and whenever Sadeq gives new critique or approval, permanently record it via `workflow.py taste-add --kind rejected|approved --category <cat> --quote "..." --rule "..."`.
   - **Fast Reference Link Reverse-Engineering Gateway & Closed-Loop Parity:** When the user shares a public reference video URL (Pinterest `pin.it`/`pinterest.com/pin/`, YouTube/Shorts, Vimeo, direct `.mp4`/`.mov`) or local clip / project asset to match its editing style, call `analyze_reference_link` (`POST /api/reference-gateway/analyze`, ALWAYS pass `keep_video: true` when replicating or verifying parity) to run the 7-layer forensic pipeline → **watch the cached `source_ref.mp4` frames & audio** AND visually inspect `hook_strip_path` & `contact_sheet_path` (never design from metadata alone!) → for footage timelines compile via `apply_reference_style`, or for full 3D/motion brand showcase films use Sadeq Studio's permanent 3D/AE kit (`ae_motion_kit.js` + `studio_3d_kit.mjs` real PBR Titanium iPhone 16 Pro + `render_shutter_3d.mjs` 180° optical shutter blur) → verify via `verify_reference_parity` (`>= 76% PASS`, `REF | CLONE | DIFF` proof sheet) → `qa_check_export` (`0` warnings/failures). For lightweight color/cut extraction only, `extract_style_pack` remains available.
   - Call `get_work_context` for the selected assets (up to 12) to fetch all 4 conflict tokens (`work_id`, `memory_revision`, `base_fingerprint`, `asset_fingerprints`), saved brand identity, prosody-annotated transcripts, and face/chest safe zones (`y = 56..70%`, `x < 85%`). Run `audit_transcript` when cached Whisper speech shows suspect repetitions, boilerplate hallucinations, or collapsed timestamps (strictly diagnostic; never fabricate replacement speech).
2. **Compile compact Edit Spec & visually preflight (Turn 2):**
   - Choose one of the 12 built-in Arabic+English Style Packs (`studio-wall-depth`, `editorial-spotlight`, `podcast-rhythm`, `glass-clarity`, `lounge-prestige`, `tactile-story`, `hairline-editorial`, `documentary-depth`, `device-showcase`, `realestate-speedramp`, `walktalk-gold-depth`, `luxury-serif-authority`) or a saved custom pack (`custom-<slug>`) and author a compact ~50-line `sadeq.edit_spec.v1` JSON beat sheet grounded strictly in real source ranges and aligned transcripts (never fabricate speech or claims). Follow [craft-playbook.md](references/craft-playbook.md) for the 70/20/10 transition budget, Smart Arabic Kashida `headGap` on behind-subject `depthTitle`, `<bdi dir="ltr">` + `tabular-nums`, `hairlineFrame`, 3D-tilted CSS `deviceMockup`, Disney motion timing, and velocity-driven SFX (`autoVelocitySfx`).
   - Optionally dry-run check via `validate_spec` (returns pinpointed `{field, item_id, message}` + pacing warnings), then call `compile_edit_spec` (or `apply_reference_style` when applying a `ref_id` from `analyze_reference_link`), enforcing all 4 conflict tokens and preserving manual `locked: true` layers to produce an editable Timeline v2 work in `<50 ms`.
   - Call `render_preflight_sheet` (`<2 s` labeled PNG contact sheet) and visually inspect hook, captions, cards, transitions, and face clearance before rendering.
   - If a beat needs adjustment, use surgical `patch_beat` (e.g., `delay`, `headline`, `size_scale`, `placement`) instead of rewriting the whole timeline.
3. **Export, QA & Timestamped Review Loop (Turn 3+):**
   - Call `export_work(renderer="hybrid", wait=True)` for the fast Apple Silicon Split-Plane Hybrid render (or `remotion`/`hyperframes` when requested; `generate_vision_matte` caches 1080p/4K Apple Vision alpha mattes with border decontamination & face/head-box detection for behind-subject depth titles).
   - Verify delivery quality with `qa_check_export` (BT.709 color & faststart metadata, black/frozen frames, dead-frame/end-hold motion gates, `-14 LUFS` loudness/clipping, and source-to-export color fidelity), use `search_sfx_library` (`workflow.py sfx-search`) to pick real 48kHz/24-bit CC0/studio Foley with exact `sync_at` placement & `avoid_for` rules, and run `audit_audio_with_ears` (`workflow.py audio-ears`) so Earshot AI Ears verify realness, cut-to-SFX alignment, and mix critique before delivery. Always share BOTH `editor_url` (`/?project=<pid>&work=<wid>`) AND the timestamped Review Page link `review_url` (`http://127.0.0.1:8794/review/<pid>/<wid>`) so Sadeq can watch, compare versions side-by-side, pin `(x%, y%)` notes, or approve/download locally.
   - **Global Video Hub & Timestamped/Voice Review Loop:** Call `list_all_videos` (`GET /api/hub`, UI at `http://127.0.0.1:8794/hub`) to see every video across all local projects sorted by pipeline status (`needs_review` — set automatically after every export, `in_progress`, `pending_send`, `ready`, `complete`), and use `set_work_status` to update workflow status or link `source_chat`. When Sadeq records voice or pinned timestamped notes on `/review/<pid>/<wid>` and asks to apply them, run `get_review_notes` (returns open notes with exact active clip/`source_t`/beat/caption context + `agent_brief`) → apply surgical `patch_beat` or `compile_edit_spec` (preserving all 4 conflict tokens & `locked: true` layers) → `render_preflight_sheet` → `export_work` → `qa_check_export` → `resolve_review_notes(note_ids=..., resolution=...)` (auto-saving approved preferences to `LEARNINGS.md`) → share the same `review_url` & `/hub`.
   - For an explicit DaVinci Resolve request, use `export_otio` to write a verified OpenTimelineIO `.otio` file under `<SADEQ_DATA_DIR>/<project_id>/exports/` for honest manual import (never claim a live DaVinci scripting bridge).

## Direct Studio creation

When the user wants to choose options and launch the agent inside Studio, open the **فيديو بالإيجنت** wizard. Its final user-triggered button launches the existing structured agent (or fast Style-Pack compilation when a Style Pack is selected), creates an independent editable work, and optionally exports locally. Never start that workflow merely on opening the wizard or to demonstrate the UI on real project media. Chat-initiated work still uses the calling-chat workflow above.

## Route only what this request needs

| Task | Packaged skill |
|---|---|
| New project, identity, purpose, lasting style | [project-memory](../project-memory/SKILL.md) |
| Analyze videos, speech and visible text, find useful shots | [video-analysis](../video-analysis/SKILL.md) |
| Choose coherent best takes, repeats and mistakes | [speech-edit](../speech-edit/SKILL.md) |
| Arabic overlay copy, font, placement, motion | [arabic-product-video](../arabic-product-video/SKILL.md) |
| Talking/product reel or ad | [video-ad-editor](../video-ad-editor/SKILL.md) |
| Silent/ambient footage montage | [montage-video](../montage-video/SKILL.md) |
| Text motion or an explainer brief | [motion-video](../motion-video/SKILL.md) |
| Reverse-engineer reference style & closed-loop parity | [motion-reconstruct](../motion-reconstruct/SKILL.md) |
| Episode/interview excerpts | [podcast-video](../podcast-video/SKILL.md) |
| Requested cover/thumbnail | [thumbnail-video](../thumbnail-video/SKILL.md) |
| Explicit DaVinci / OTIO handoff request | [davinci-video](../davinci-video/SKILL.md) |
| Distinct Meta concepts or testing | [meta-ads-diversity](../meta-ads-diversity/SKILL.md) |
| Iraqi audience/hook review or outcome learning | [iraqi-video-review](../iraqi-video-review/SKILL.md) |
| Build/revise the exact independent timeline | [timeline-edit](../timeline-edit/SKILL.md) |
| Voice-over/VoiceStudio | [voiceover](../voiceover/SKILL.md) |
| Requested MP4 and delivery checks | [export-video](../export-video/SKILL.md) |

The normal path is saved identity → current source evidence → coherent idea/takes → Style Pack + compact `sadeq.edit_spec.v1` (or Fast Reference Link Gateway `analyze_reference_link` → `apply_reference_style`) → compiled editable Timeline v2 (with decoupled `caption_track`, independent layers, and safe placement) → `<2 s` preflight sheet review → requested render (`hybrid` / `remotion` / `hyperframes`) → `qa_check_export` → manual finishing. Select applicable skills; don't load every mode or force advertising onto an emotional/noncommercial film. Read [styles.md](references/styles.md), [craft-playbook.md](references/craft-playbook.md), and [capabilities.json](references/capabilities.json) as needed. These are shared instructions, not permission to invoke missing tools.

For a requested video, finish the supported executable path through actual export; don't stop at a script/plan. If the exact brief requires an unconnected capability, disclose the specific gap instead of silently substituting another kind of deliverable. New plugin skills may require a new chat/app refresh to appear in the picker. Invocation is `$sadeq-studio` or the Sadeq Studio plugin.
