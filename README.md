# Sadeq Studio · صادق ستوديو

**By Sadeq Ammar (`sadeqman33`) · v0.24.0**

A standalone, local-first, project-aware AI video production studio and Arabic/English RTL timeline editor for macOS (Apple Silicon optimized).

Describe the project, style, reference link, and feeling in chat — or work directly in the local browser editor — and Sadeq Studio compiles your **real local footage** and **saved brand knowledge** into a 100% manually editable **Timeline v2** work, verifies motion/audio parity and broadcast QA, opens a timestamped Review Page, and exports 1080p/4K MP4 or `.otio` timelines for DaVinci Resolve.

> **Raw & Clean Distribution Guarantee:** This repository ships **zero private projects, footage, transcripts, personal recordings, fonts, model weights, API keys, or exports**. Source media stays strictly read-only; all project data and renders live in your local `SADEQ_DATA_DIR`.

---

## شلون يشتغل صادق ستوديو؟ · How It Works

```text
1. Link Local Folder / Project Media (Read-Only)
        │
        ▼
2. Project Memory & Evidence (PROJECT.md / STYLE.md / LEARNINGS.md + Stills + Local ASR + Apache-2.0 Word Alignment)
        │
        ├──▶ Pick 1 of 12 Built-in Style Packs (style_packs.py + craft-playbook.md)
        └──▶ OR Paste a Reference Video Link (Fast Reference Gateway — 7-Layer Forensic Dissection)
        │
        ▼
3. Compile Compact Beat Sheet (sadeq.edit_spec.v1, 14 Macros, <50ms) ──▶ Independent Editable Timeline v2
   (4 optimistic conflict tokens enforced · manual `locked: true` layers preserved · strict brand-color precedence)
        │
        ▼
4. Fast Visual Preflight (<2s labeled contact sheet) & Manual Finishing in Browser Editor (http://127.0.0.1:8794)
        │
        ▼
5. Hardware-Accelerated 1080p / 4K Export (Split-Plane Hybrid Apple Silicon · Remotion · Hyperframes · Basic)
        │
        ▼
6. Automated Verification:
   • Closed-Loop Motion, Easing & Audio/SFX Parity (`REF | CLONE | DIFF` heatmap + ms timing lag + surgical `patch_beat`)
   • 5-Check Export QA (BT.709/faststart, black/frozen frames, EBU R128 -14 LUFS, RGB24 color fidelity)
        │
        ▼
7. Timestamped Review Page (`/review/<project>/<work>` Before/After compare + `(x%, y%)` pins) OR DaVinci `.otio` Handoff
```

---

## شنو يحتوي صادق ستوديو؟ · System Architecture & Capabilities

### 1. Fast Reference Link Reverse-Engineering Gateway — بوابة تقليد الروابط
Modules: `reference_gateway.py`, `vision_ocr.swift`, `vision_ocr.py`, `audio_forensics.py`, `style_extractor.py`

Paste any public unauthenticated video URL (Pinterest `pin.it`/`pinterest.com/pin/` via official public oEmbed, YouTube/Shorts/Vimeo via `--no-cookies` `yt-dlp`, or direct `.mp4`/`.mov` ≤ 250 MB), a read-only local clip, or a project asset to run a parallel **7-layer forensic pipeline**:
1. **Pacing & Cuts:** `ffprobe` + `scdet=t=12` cut cadence, ASL, hook ASL (`0–6 s`), climax min shot, and in-shot motion energy.
2. **Visual Sheets & Color Mood:** `hook_strip.png` (`0–6 s @ 2 fps`) + 12-frame `contact_sheet.png`, `p5`/`p95`/surface/accent hexes, mood classification, and upper-35% headroom depth score.
3. **Native macOS Apple Vision OCR (`vision_ocr.swift` / `vision_ocr.py`):** On-demand compiled Swift helper recognizing Arabic (`ar-SA`) + English (`en-US`) on-screen text with bounding boxes, placement zones (`upper_depth`, `chest_caption`, `lower_third`, `side`), and hero scale contrast.
4. **Local Audio Forensics (`audio_forensics.py`):** Single-pass read-only FFmpeg pipe (NumPy accelerated with pure-Python stdlib fallback) extracting integrated EBU R128 LUFS, true peak, music bed, bass drops, tempo BPM & beat grid, cut-to-beat sync ratio, and canonical SFX transients (`thump_soft`, `whoosh_soft`, `pop_subtle`, `tick_muted`, `riser_soft`).
5. **Optional Local Speech & Prosody:** Local Whisper ASR (`speech_worker.py` via `.venv-asr`).
6. **Custom Style Pack Synthesis:** Auto-classifies archetype and saves a reusable `custom-<slug>` Style Pack (`origin: "reference_gateway"`) under `<SADEQ_DATA_DIR>/style-packs/`.
7. **Grounded Compilation (`apply_reference_style`):** Compiles the reference's rhythm, transitions, camera moves, film finish, and palette (respecting project brand memory by default) strictly onto the user's **own** real footage and aligned transcripts — never copying reference footage, speech, or commercial claims, and never bypassing logins/paywalls/CAPTCHAs.

### 2. Closed-Loop Motion, Easing & Audio/SFX Parity Engine
Modules: `motion_parity.py`, `skills/motion-reconstruct/`

Verifies any rendered Sadeq Studio export against its reference video (zero Bun, pure Python + FFmpeg + Pillow + optional NumPy):
- Extracts `10 fps` temporal motion-activity curves, luminance trajectories, and burst easing/spring signatures (`snap_cut`, `easeOutCubic_decel`, `easeInCubic_accel`, `easeInOut_bell`, `spring_overshoot`, `sustained_motion`).
- Computes sub-frame cross-correlation timing lag in milliseconds (`motion_timing_lag_ms`), `100 ms` audio/SFX envelope sync (`audio_sync_pct`, `audio_timing_lag_ms`), luminance-arc match, and content-agnostic blurred structural similarity (`blurred_structure_pct`).
- Renders a labeled 3-row **`REF | CLONE | DIFF HEATMAP`** proof sheet PNG (`parity_diff_sheet.png`) plus **Adaptive High-FPS Frame Window** strips (`extract_adaptive_window` / `--inspect-at <sec>`, focusing 2–8 fps around any drift timestamp without wasting tokens on the full clip) under `<SADEQ_DATA_DIR>/.render-cache/`, and outputs up to 5 pinpointed Arabic drift fixes (`global_timing_offset`, `motion_energy_gap`, `tone_exposure_gap`, `audio_sfx_gap`) for surgical iteration with `patch_beat`.

### 3. 12 Built-in Arabic + English Style Packs & Universal Craft Playbook
Modules: `style_packs.py`, `style_compiler.py`, `skills/sadeq-studio/references/craft-playbook.md`

Ships ready out of the box with **12 original built-in Style Packs** (plus unlimited custom packs under `<SADEQ_DATA_DIR>/style-packs/`):

| Category | Style Pack IDs |
|---|---|
| **Editorial & Depth** | `studio-wall-depth`, `editorial-spotlight`, `hairline-editorial`, `documentary-depth` |
| **Prestige, Lounge & Tactile** | `glass-clarity`, `lounge-prestige`, `tactile-story`, `device-showcase` |
| **Podcast & Social Reels** | `podcast-rhythm` |
| **High-Converting Luxury & Speed-Ramp** | `realestate-speedramp`, `walktalk-gold-depth`, `luxury-serif-authority` |

Backed by `craft-playbook.md` encoding the **70/20/10 Transition Budget**, **3-Plane Z-Depth & Upper-35% Headroom Rule**, **Arabic/Iraqi RTL Anti-Defect Rules** (`isolation: isolate`, `<bdi dir="ltr">` + `tabular-nums` for numbers/prices/units), and the **Anti-AI Realism Checklist**.

### 4. 3-Tier AI Style DSL, Timeline v2 & Rich Visual System
Modules: `timeline_v2.py`, `layers.py`, `captions.py`, `motion_math.py`, `motion_bank.py`, `typography.py`, `vision_cutout.swift`, `vision_cutout.py`

- **Compact `sadeq.edit_spec.v1` Beat Sheet & Anti-AI-Slop Craft Linter:** 16 high-level macros (`depth_hook_title`, `camera_punch_in`, `glass_stat_card`, `editorial_callout`, `hairline_frame`, `device_mockup`, `rtl_checklist`, `lower_third`, `stack_tags`, `paper_quote`, `glass_arch`, `chat_message`, `data_chart`, `pip_mode`, `music`, `voiceover`) compile deterministically (`<50 ms`) into **Timeline v2** (`sadeq.timeline.v2`), backed by an automatic `<1 ms` **Anti-AI-Slop Craft Audit** (`craft_score` 0–100, `craft_grade`, `slop_warnings`) catching neon AI cliché palettes, low WCAG contrast, card overcrowding, glassmorphism overuse, copy bloat, and robotic linear motion before rendering.
- **13 Structured Overlay Cards + Media Layers:** `text`, `image`, `icon`, `calloutFrame`, `hairlineFrame`, `deviceMockup` (3D-tilted CSS), `glassStat`, `rtlChecklist`, `lowerThird`, `stackTag`, `progressBar`, `depthTitle`, `glassArch`, `paperQuote`, plus **`chatMessage`** (Arabic-RTL iOS/WhatsApp message thread card) and **`dataChart`** (editorial horizontal bar chart card with proportional percentage auto-scaling & tabular `<bdi dir="ltr">` numerals) — all independently movable, trimmable, lockable (`locked: true`), and multi-selectable in the browser editor.
- **Smart Arabic Kashida `headGap` + Apple Vision 1080p/4K Cutout:** On-demand compiled macOS Swift helper (`VNGeneratePersonSegmentationRequest` + `VNDetectFaceRectanglesRequest`) delivers 1080p/4K60 alpha mattes with hair border decontamination (`--decontaminate`), progressive 3-plane `rackFocus`, and head-box-aware dual-joining Arabic Kashida behind the speaker.
- **Disney Motion Timing & Motion Bank:** Asymmetric `enter`/`exit`/`move`/`settle` curves, analytical damped springs, anticipation, volume-preserving squash & stretch, follow-through, arcs, 180° shutter directional motion blur, plus a 100-entry local Motion Bank reference catalog (16 native executable Studio layer effects).
- **Decoupled Chest-Safe Captions & Dynamic Local Font Registry:** 5 caption themes (`One Loud Word`, chest safe zone `y = 56..70%`, `x < 85%`, whole-word RTL) plus automatic local SFNT/variable font discovery across `SADEQ_FONT_DIR`, `~/Library/Fonts`, `/Library/Fonts`, and `/System/Library/Fonts`.

### 5. Four Local Rendering Engines
Modules: `hybrid_renderer.py`, `sprite_baker.cjs`, `procedural_assets.py`, `remotion_bridge.py`, `hyperframes_bridge.py`

- **Split-Plane Hybrid (`hybrid`, default on Apple Silicon):**
  - *Plane 1 (Video):* FFmpeg VideoToolbox hardware encode/decode, rotation-safe, HDR→SDR tonemapping, Apple Metal CoreImage sub-pixel camera punch/push/handheld drift, xfade/lightLeak/rackFocus/whip transitions, animated frosted glass, 3-plane Vision depth, post-composite 35mm grain/halation/vignette.
  - *Plane 2 (Audio):* J/L cuts with 15 ms click-free fades, voiceover, sidechain-ducked music, restrained procedural & velocity-driven `autoVelocitySfx` (`-24..-17 dBFS`, `±4%` pitch jitter), EBU R128 `-14 LUFS` loudnorm.
  - *Plane 3 (Overlays):* Single warm headless Chromium HarfBuzz/ICU Arabic RTL sprite baker with dirty-box RGBA piping and `<2 s` **Preflight Sheet** visual previews.
- **Remotion (`remotion`):** 1080p/4K 30/60 fps deterministic React renderer (`remotion@4.0.534`).
- **Hyperframes (`hyperframes`):** 1080p/4K GSAP/Playwright renderer (`hyperframes@0.8.143`).
- **Basic (`basic`):** Fast 720p/30 FFmpeg cut renderer.

### 6. Global Video Hub (`/hub`), Live Voice Review, Export QA & Speech Alignment
Modules: `video_hub.py`, `hub.html`, `hub.css`, `hub.js`, `review.html`, `review.js`, `review_notes.py`, `export_qa.py`, `speech_worker.py`, `prosody_align.py`, `speech_edit.py`

- **Global Video Hub (`/hub`):** Unified dashboard aggregating every independent video work across **all local projects** so videos never get lost across chat threads — featuring a per-project channel sidebar, workflow status filters (`needs_review` auto-triggered after every export, `in_progress`, `pending_send`, `ready`, `complete`), lazy cached export thumbnails (`/hub-thumb/...`), version badges, open notes counts, and one-click `Review`, `Timeline`, `Open Chat ↗`, and `Mark Complete` actions.
- **Live Voice-to-Timestamped-Notes Review & `/review/<project>/<work>`:** Record spoken Arabic/Iraqi or English feedback while watching, pausing, or scrubbing the video (`POST /api/review/<pid>/<wid>/voice-notes`); Sadeq Studio transcribes strictly locally via offline **MLX Whisper (`.venv-asr`)**, maps each spoken sentence to the exact watched/paused video second, infers its category, and lets you approve & send straight to the agent queue (`POST /api/review/<pid>/<wid>/queue-send`). Also includes version switcher, synchronized side-by-side Before/After player, click-on-video `(x%, y%)` spatial pins, frame stepping, auto-resolved clip/source_t/caption/beat context, structured Iraqi Arabic `agent_brief`, **automatic deduplicated persistence of resolved feedback into `LEARNINGS.md`**, and local approval + direct MP4 download.
- **5-Check Automated Export QA (`export_qa.py`):** Verifies stream metadata (H.264/HEVC, AAC, yuv420p, BT.709 color tags, `moov`-before-`mdat` faststart), `blackdetect`, `freezedetect` (with intentional still-clip exemptions), EBU R128 `-14 LUFS`/true-peak/silence, and RGB24 source-to-export color fidelity.
- **Local ASR, Apache-2.0 Word Alignment & Hallucination Audit:** Apple Silicon MLX Whisper + Silero VAD + commercial-safe Apache-2.0 CTC word alignment (`wav2vec2-large-xlsr-53-arabic` / `wav2vec2-base-960h`; non-commercial MMS/CC-BY-NC strictly blocked), prosody emphasis/pause extraction, take selection (`speech_edit.py`), and diagnostic `audit_transcript` (never fabricates speech).

### 7. Voice-Over, SFX & DaVinci Resolve `.otio` Handoff
Modules: `voicestudio_bridge.py`, `voiceover.py`, `env_loader.py`, `elevenlabs_client.mjs`, `elevenlabs_bridge.py`, `otio_export.py`

- **Offline VoiceStudio (`VoxCPM2-8bit`):** Default local narration service via localhost HTTP; zero cloud fallback unless explicitly requested.
- **Opt-In ElevenLabs (`@elevenlabs/elevenlabs-js`):** Server-side TTS (`eleven_v4`) and SFX (`eleven_text_to_sound_v3`) reading `ELEVENLABS_API_KEY` exclusively from local gitignored `.env` (never exposed to browser or Git), saving assets under `<SADEQ_DATA_DIR>/<project_id>/{voiceovers,sfx}/`. Includes zero-secret `elevenlabs_mcp_config.example.json` for pairing with ElevenLabs' hosted MCP.
- **DaVinci Resolve `.otio` Handoff (`otio_export.py`):** Exports validated OpenTimelineIO (`Timeline.1`) files (`V1`, `V2`, `A1–A4` with J/L cuts, Stack Markers) strictly inside `<SADEQ_DATA_DIR>/<project_id>/exports/` for manual `File → Import → Timeline` finishing (no unsupported live Resolve scripting bridge claimed).

---

## أدوات صادق ستوديو الكاملة · Complete Tools Reference

### A. 26-Tool Local Loopback MCP Server (`python3 mcp_server.py`)

Pure-Python stdlib JSON-RPC 2.0 over `stdin`/`stdout`, strictly restricted to local loopback (`http://127.0.0.1:8794`), with CSRF headers and full 4-token optimistic concurrency guards.

| Group | Tool Name | Purpose |
|---|---|---|
| **Discovery & Context** | `list_projects` | List all local Sadeq Studio projects and metadata |
| | `search_media` | Search project media across filenames, transcripts, prosody & visual notes |
| | `get_work_context` | Fetch saved brand memory, assets evidence, safe zones & all 4 conflict tokens |
| | `list_style_packs` | List all 12 built-in + custom Style Packs tailored to a project's brand memory |
| | `list_fonts` | List locally installed Arabic & Latin SFNT/variable fonts |
| **Spec, Edit & Preflight** | `validate_spec` | Dry-run validate `sadeq.edit_spec.v1` with pinpointed errors & pacing warnings |
| | `compile_edit_spec` | Deterministically compile Edit Spec into Timeline v2 (`<50 ms`, preserves `locked: true`) |
| | `patch_beat` | Surgically edit a single beat (`delay`, `headline`, `placement`, etc.) |
| | `render_preflight_sheet` | Render `<2 s` labeled visual contact sheet PNG before exporting |
| | `generate_vision_matte` | Generate & cache 1080p/4K Apple Vision person alpha matte + head-box |
| **Reference Gateway & Parity** | `analyze_reference_link` | Run 7-layer forensic dissection on a public URL, local clip, or asset (`keep_video` option) |
| | `apply_reference_style` | Compile reference editing DNA onto user's own footage with 4-token conflict checks |
| | `verify_reference_parity` | Closed-loop Reference-vs-Clone motion/easing/audio parity + 3-row `REF\|CLONE\|DIFF` sheet |
| | `extract_style_pack` | Lightweight cut-cadence & color Style Pack extractor |
| **Export, QA & Handoff** | `export_work` | Export 1080p/4K MP4 (`hybrid` / `remotion` / `hyperframes` / `basic`) |
| | `qa_check_export` | Run 5-check automated delivery QA on rendered MP4 |
| | `audit_transcript` | Diagnose Whisper boilerplate hallucinations, repetition loops & collapsed timings |
| | `export_otio` | Export validated OpenTimelineIO `.otio` timeline for DaVinci Resolve |
| **Video Hub & Review** | `list_all_videos` | Aggregate all videos across all projects by status (`needs_review`, `pending_send`, `ready`, `complete`) & channel |
| | `set_work_status` | Update a work's pipeline status and/or attach its originating `source_chat` link |
| | `get_review_notes` | Read open/resolved `(x%, y%)` & voice review notes + Iraqi Arabic `agent_brief` |
| | `resolve_review_notes` | Mark addressed review notes resolved/reopened & auto-save approved preferences to `LEARNINGS.md` |
| **Opt-In ElevenLabs** | `elevenlabs_status` | Check server-side ElevenLabs configuration & SDK readiness (zero key leak) |
| | `elevenlabs_list_voices` | List/filter available ElevenLabs voices |
| | `elevenlabs_generate_voiceover` | Generate TTS (`eleven_v4`) into project `voiceovers/` & attach to work |
| | `elevenlabs_generate_sfx` | Generate SFX (`eleven_text_to_sound_v3`) into project `sfx/` & attach to Timeline v2 |

### B. 18 Packaged Agent Skills (`skills/`, synced via `sync_local_skills.py`)

| Stage / Production Mode | Packaged Skills |
|---|---|
| **Main Orchestrator & Memory** | `sadeq-studio`, `project-memory` |
| **Footage, Speech & Take Selection** | `video-analysis`, `speech-edit`, `voice-reference-review` |
| **Reference Reverse-Engineering & Parity** | `motion-reconstruct` |
| **Production Formats** | `arabic-product-video`, `video-ad-editor`, `montage-video`, `motion-video`, `podcast-video`, `thumbnail-video` |
| **Strategy & Iraqi Review** | `meta-ads-diversity`, `iraqi-video-review` |
| **Timeline, Narration & Delivery** | `timeline-edit`, `voiceover`, `export-video`, `davinci-video` |

### C. CLI (`workflow.py`) & Loopback HTTP API (`server.py`)

```sh
# Discovery & Context
python3 workflow.py projects
python3 workflow.py search-media --project PROJECT_ID -q "كلمة"
python3 workflow.py style-packs --project PROJECT_ID
python3 workflow.py fonts --arabic-only
python3 workflow.py context --project PROJECT_ID

# Fast Reference Link Gateway & Closed-Loop Parity
python3 workflow.py analyze-link "https://..." --keep-video
python3 workflow.py apply-reference --project PROJECT_ID --ref REF_ID --asset ASSET_ID --render --wait
python3 workflow.py verify-parity --ref-id REF_ID --project PROJECT_ID --work WORK_ID

# Compile, Patch, Preflight, Export, QA & Review
python3 workflow.py validate-spec --spec-file spec.json --project PROJECT_ID
python3 workflow.py compile-spec --spec-file spec.json --project PROJECT_ID --render --renderer hybrid --wait
python3 workflow.py patch-beat --project PROJECT_ID --beat-id hook --changes-json '{"delay": 0.2}'
python3 workflow.py preflight-sheet --project PROJECT_ID
python3 workflow.py export-qa --project PROJECT_ID
python3 workflow.py review-notes --project PROJECT_ID --status open
python3 workflow.py resolve-notes --project PROJECT_ID --note-id NOTE_ID --resolution "تم التعديل"
```

Key loopback HTTP routes on `http://127.0.0.1:8794`:
- **UI:** `/` (Editor), `/hub` (Global Video Hub), `/review/<project_id>/<work_id>` (Timestamped & Voice Review Page)
- **System & Discovery:** `GET /api/health`, `/api/hub`, `/hub-thumb/<pid>/<wid>/<ver>.jpg`, `/api/projects`, `/api/project/<pid>`, `/api/search-media/<pid>`, `/api/style-packs`, `/api/fonts`, `/api/motion-bank`
- **Reference Gateway & Parity:** `POST /api/reference-gateway/{analyze,apply,verify-parity}`, `GET /api/reference-gateway/history`, `GET /ref-gateway/<ref_id>/{hook_strip,contact_sheet,parity_diff_sheet}.png`, `GET /motion-parity/<run_id>/parity_diff_sheet.png`
- **Edit, Render & QA:** `POST /api/{compile-spec,patch-beat,preflight-sheet,vision-matte,export,export-qa,audit-transcript,extract-style}`
- **Review & ElevenLabs:** `GET /api/review/<pid>/<wid>`, `POST /api/review/<pid>/<wid>/{note,resolve,delete,approve,status,voice-notes,queue-send}`, `GET /api/elevenlabs/{status,voices}`, `POST /api/elevenlabs/{tts,sfx}`

---

## Install & Run

### Requirements (macOS)
- **Python 3.10+** (tested on Python 3.13)
- **Node.js 22.12+** & `npm`
- **FFmpeg / FFprobe** on `PATH`
- **Locally installed Arabic fonts** (e.g., `Hacen Beirut`, `Alexandria`, `Cairo`, `Kufam`, `Tajawal` — font files are never bundled)
- **Optional:** Xcode Command Line Tools (`swiftc`) for native Apple Vision cutout & Arabic+English OCR; `yt-dlp` on `PATH` for public YouTube/Vimeo reference links; Codex CLI for in-Studio wizard agent launches

### Setup

```sh
git clone https://github.com/sadeqman33/sadeq-studio.git
cd sadeq-studio
python3 -m pip install -r requirements.txt
npm ci
npx playwright install chromium
```

Optional local add-ons (run once when needed):
- `./setup-transcription.command` — Apple Silicon MLX Whisper + Silero VAD + Apache-2.0 word alignment in `.venv-asr`
- `./setup-remotion.command` — Pinned Remotion `4.0.534` renderer
- `./setup-hyperframes.command` — Pinned Hyperframes `0.8.143` renderer
- `./setup-cutout.command` — Optional MediaPipe selfie cutout fallback in `.venv-cutout`
- `npx -y @elevenlabs/cli@latest onboard init` — Optional opt-in ElevenLabs API key stored in gitignored `.env`

### Launch

```sh
python3 server.py --port 8794
# or double-click: Start Sadeq Studio.command (or start.command)
```

Open **http://127.0.0.1:8794** (loopback only). A fresh checkout starts clean with **no projects**.

### Decoupled Data Directory & Canonical Skill Sync

`server.py`, `launch_local.py`, and `mcp_server.py` resolve your local project storage in strict precedence order:
1. `SADEQ_DATA_DIR` environment variable
2. `~/.config/sadeq-studio/runtime.json["data_dir"]`
3. `~/.config/sadeq-studio/runtime.json["runtime_root"]/data`
4. `./data` beside `server.py`

Sync all 18 canonical skills into your agent skills directory without touching `runtime.json`:
```sh
python3 sync_local_skills.py --dry-run
python3 sync_local_skills.py --apply
```

### Environment Variables

| Variable | Purpose |
|---|---|
| `SADEQ_DATA_DIR` | Local project data & render-cache directory (overrides `runtime.json` and `./data`) |
| `SADEQ_STUDIO_URL` | Loopback URL for `mcp_server.py` / `workflow.py` (default `http://127.0.0.1:8794`) |
| `SADEQ_MEDIA_ROOT` | Optional additional root for resolving linked media folders |
| `SADEQ_FONT_DIR` | Extra local font directory (defaults also scan `~/Library/Fonts`, `/Library/Fonts`, `/System/Library/Fonts`) |
| `SADEQ_FONT_HACEN` / `SADEQ_FONT_ALEXANDRIA` | Explicit local paths for Hacen Beirut / Alexandria |
| `SADEQ_NODE` / `SADEQ_CHROME` / `SADEQ_PLAYWRIGHT` | Optional executable / Playwright overrides |
| `SADEQ_ASR_PYTHON` / `SADEQ_ASR_MODEL` | Optional local transcription venv Python & Whisper model folder |
| `SADEQ_RENDER_CONCURRENCY` | Optional Remotion render concurrency (`1..8`) |
| `ELEVENLABS_API_KEY` | Optional opt-in server-side key in gitignored `.env` (never committed or sent to browser) |

---

## Manual Editor Shortcuts

`Space` Play/Pause · `S` Split at playhead · `←/→` Step 1 frame (`Shift` = 10) · `⌘Z / Ctrl+Z` Undo · `⌘⇧Z / Ctrl+Y` Redo · `⌘S / Ctrl+S` Save · `Backspace / Delete` Delete selected clip/layers · `Shift + Click/Drag` Multi-select independent layers · `+/-` Zoom · `F` Fit timeline · `N` Toggle snapping.

---

## Validate & Build Package

```sh
python3 -m unittest discover -p 'test_*.py'
node --check app.js && node --check studio_ui.js && node --check review.js && node --check layers.js && node --check bank_motion.js && node --check sprite_baker.cjs && node --check remotion/render.cjs
python3 build_package.py
```

`build_package.py` verifies manifest parity, skill frontmatter & discovery metadata, and produces a clean distributable archive under `dist/sadeq-studio-<version>.zip` while strictly refusing `.env`, `data/`, `.render-cache/`, `models/`, or compiled binaries.

---

## Ownership & Third-Party Notices

Copyright © 2026 **Sadeq Ammar**. Original application and workflow code rights are reserved; see [COPYRIGHT](COPYRIGHT). Dependencies retain their own upstream licenses — see [third-party/NOTICE.md](third-party/NOTICE.md) and [SOURCE.json](SOURCE.json) (including Remotion's upstream license terms, Apache-2.0 Hyperframes/Playwright/wav2vec2, MIT Majed Motion Bank reference catalog, MIT `@elevenlabs/elevenlabs-js`, Unlicense optional `yt-dlp`, and separate AGPL-3.0 local VoiceStudio service).
