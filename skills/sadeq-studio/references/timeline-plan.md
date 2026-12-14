# Executable timeline (`sadeq.edit_spec.v1` & Timeline v2)

## Preferred Path: Tier-3 Compact Edit Spec (`sadeq.edit_spec.v1` → `compile_edit_spec`)

Instead of hand-authoring hundreds of raw keyframes and caption boxes, author a compact ~50-line `sadeq.edit_spec.v1` JSON spec and compile it deterministically (`<50 ms`) via MCP `compile_edit_spec` (`POST /api/compile-spec` / `workflow.py compile-spec`) into a 100% manually editable Timeline v2 (`sadeq.timeline.v2`) work.

### Compact `sadeq.edit_spec.v1` example

```json
{
  "schema_version": "sadeq.edit_spec.v1",
  "style_pack": "studio-wall-depth",
  "aspect": "9:16",
  "renderer": "hybrid",
  "clips": [
    {
      "id": "c1",
      "asset": "ASSET_A",
      "start": 1.2,
      "end": 7.8,
      "role": "a_roll",
      "tighten_silences": true,
      "transition_out": {"type": "lightLeak", "duration": 0.32, "sfx": "whoosh_soft"}
    },
    {
      "id": "c2",
      "asset": "ASSET_A",
      "start": 10.4,
      "end": 18.0,
      "role": "a_roll",
      "j_cut_ms": 200
    }
  ],
  "v2_clips": [
    {"id": "b1", "asset": "ASSET_B", "start": 0.5, "end": 3.0, "at_clip": "c2", "offset": 1.2, "mode": "cutaway", "mute": true}
  ],
  "captions": {
    "enabled": true,
    "source": "aligned_transcript",
    "y": 63,
    "emphasis_words": ["النتيجة", "3x", "بغداد"]
  },
  "beats": [
    {"id": "hook", "macro": "depth_hook_title", "at_clip": "c1", "offset": 0.1, "duration": 2.4, "headline": "ليش يفرق التصميم؟", "behind_subject": true},
    {"id": "punch1", "macro": "camera_punch_in", "at_clip": "c1", "offset": 2.6, "scale": 1.12, "hold": 2.2},
    {"id": "kpi1", "macro": "glass_stat_card", "at_clip": "c2", "offset": 0.6, "duration": 2.8, "value": "80%", "label": "وقت أقل بالمونتاج"}
  ]
}
```

### Supported `beats[]` macros (14 total)

| Macro | Compiles to | Required / Key fields |
|---|---|---|
| `depth_hook_title` | `depthTitle` (`zPlane: "behind_subject"` default) | `headline` (or `text`), optional `kicker`, `behind_subject`, `head_gap` (`headGap`: Smart Arabic Kashida spacing around Vision-detected head), `accent_dot`, `duration` |
| `camera_punch_in` | Clip `camera` patch (eye-line anchor) | `mode` (`punchIn`/`pushIn`/`pullOut`/`handheld`), `scale` (`1.0..1.5`), `hold` |
| `glass_stat_card` | `glassStat` frosted KPI card (`tabular-nums`) | `value` (or `toValue`), `label`, optional `delta`, `fromValue`, `unit`, `placement` |
| `editorial_callout` | `calloutFrame` editorial highlight card | `title` / `text` / `bullets`, optional `frame_style`, `placement` |
| `hairline_frame` | `hairlineFrame` 1px geometric frame + corner ticks | `headline` (or `title`/`text`), optional `kicker`, `subtitle`, `corner_ticks`, `line_width`, `border_color`, `frame_style`, `placement` |
| `device_mockup` | `deviceMockup` 3D-tilted CSS phone/laptop card | `device` (`phone`\|`laptop`) + authorized local `image_path`/`asset` OR verified `title`/`headline`/`value`/`label`, optional `rotate_y`, `rotate_x`, `perspective`, `theme` (`dark`\|`light`\|`auto`), `sheen` |
| `rtl_checklist` | `rtlChecklist` right-aligned staggered list | `items` (non-empty list of strings or `{text, checked, revealAt}`), optional `title` |
| `lower_third` | `lowerThird` RTL speaker credential bar | `speaker_name` (or `name`), optional `role`, `badge` (`accent_bar`/`verified`/`dot`/`none`) |
| `stack_tags` | `stackTag` staggered tag pills | `tags` (or `items`/`text`), optional `align` |
| `paper_quote` | `paperQuote` tactile paper card | `quote` (or `text`), optional `attribution`, `kicker`, `paper_tone` |
| `glass_arch` | `glassArch` behind-subject translucent arch | `headline` (or `text`), optional `kicker`, `badge`, `behind_subject`, `arch_radius` |
| `pip_mode` | `v2_clips[]` entry (`mode: "pip"`) | `asset`, `source_start`, `source_end`, optional `pip_rect` (`x,y,width,height,borderRadius`) |
| `music` | `audio_tracks.music` (ducked bed) | `asset` or `path`, `volume_db`, `duck_db`, `fade_in`, `fade_out`, `start_offset` |
| `voiceover` | `audio_tracks.voiceover` | `asset` or `path`, `gain`, `volume_db`, `trim_start`, `trim_end`, `offset` |

Top-level optional `style_pack` accepts any of the 12 built-in packs (`studio-wall-depth`, `editorial-spotlight`, `podcast-rhythm`, `glass-clarity`, `lounge-prestige`, `tactile-story`, `hairline-editorial`, `documentary-depth`, `device-showcase`, `realestate-speedramp`, `walktalk-gold-depth`, `luxury-serif-authority`) or a saved custom pack (`custom-<slug>` in `<SADEQ_DATA_DIR>/style-packs/`). Optional `auto_velocity_sfx` (`autoVelocitySfx`) enables velocity-driven subtle UI/whoosh SFX (`-24..-17 dBFS`, `±4%` pitch variance, default enabled on `device-showcase`, `realestate-speedramp`, and `walktalk-gold-depth`). See [craft-playbook.md](craft-playbook.md) for universal pacing, 70/20/10 transitions, Z-depth headroom, and BiDi guardrails.

### Compiler guarantees & guardrails

- **Zero fabricated captions:** `captions.source` MUST be `"aligned_transcript"` or `"none"`; inline fabricated `captions.phrases` in `edit_spec` are rejected. Captions come strictly from local cached transcripts (commercial-safe Apache-2.0 CTC alignment).
- **Arabic RTL syntactic chunking:** 2–4 word chunks; never strands bound Arabic prepositions/particles (`في`, `على`, `من`, `إلى`, `حتى`, `لا`, `ما`, `اللي`, `بس`...) at line ends and never splits `الـ`. Picks at most **One Loud Word** per chunk using `emphasis_words` + acoustic prosody.
- **Safe zones & face avoidance:** Captions are clamped/warned to the chest safe zone `y = 56..70%`, `x < 85%`. Foreground cards solve around `face_box`, active captions, right-side UI (`x < 85%`), and previously placed or `locked: true` layers.
- **Anti-fatigue pacing:** Silence tightening clamps dead air (`>550 ms`) to `180–240 ms` (preserving natural micro-breaths, never 0 ms). Validator warns on card cooldown violations (`<2.5–3.5 s`), missing breathing valleys (`<2.2–3.0 s` quiet stretch every `12–14 s`), and zoom punch overload (`>2` per `15 s`).
- **Conflict tokens & manual locks:** `compile_edit_spec` and `patch_beat` enforce all 4 optimistic conflict tokens (`work_id`, `memory_revision`, `base_fingerprint`, `asset_fingerprints`) and preserve every manual `locked: true` layer untouched!
- **Dry-run, surgical patching & review loop:** Run `validate_spec` first for pinpointed `{field, item_id, message}` feedback; inspect `<2 s` `render_preflight_sheet` PNG; tweak individual beats with `patch_beat(beat_id=..., changes={"delay": 0.35, ...})` without rebuilding the whole timeline. When acting on Sadeq's timestamped `/review/<pid>/<wid>` notes, fetch them via `get_review_notes` → apply targeted `patch_beat`/`compile_edit_spec` → `render_preflight_sheet` → `export_work` → `qa_check_export` → `resolve_review_notes`.

## Direct Timeline v2 & Legacy v1 Plans (`/api/agent-plan` / `plan.schema.json`)

The source library is evidence and available media; it is not the timeline. Select only shots needed for THIS video (1–12 unique `selected_assets`). Record the creative outline and omitted repeated takes in `reason` (max 2000 chars).

Required conflict tokens and fields: `project_id`, `memory_revision`, `base_fingerprint`, `selected_assets`, `asset_fingerprints`, `reason`, `renderer`, `ratio`, `clips`. Optional: `title` (for NEW work), `work_id` (for revising the exact already-open work), `export_settings` (`resolution: "1080"|"4k"`, `fps: 30|60`), `style_pack`, `typography`, `motion_style`, `voiceover`, `v2_clips`, `caption_track`, `layers`, `audio_tracks`, `film_finish`.

- **Renderers:** `hybrid` (fast Apple Silicon Split-Plane compositor, preferred default for Timeline v2), `remotion`, `hyperframes`, or `basic` (720p/30 fallback that refuses independent layers and 4K/60).
- **Clips (`timeline[]`):** Max 200 clips (100 in legacy plans). `start`/`end` are SOURCE seconds (`0 <= start < end <= source duration`). Leave `clips.text` empty for new designs. Timeline v2 adds optional `camera` (`static`/`punchIn`/`pushIn`/`pullOut`/`handheld`), `transitionOut`/`transitionIn` (`cut`/`dissolve`/`whipLeft`/`whipRight`/`lightLeak`/`rackFocus`/`halftone`/`matte`), `speed` (`0.25..4.0`), `color` (preset + exposure/contrast/saturation/matchWhiteBalance), `audioGain`, `audioLeadMs` (J-cut), `audioLagMs` (L-cut), `role`, `sourceMacroId`.
- **V2 B-Roll / PiP (`v2_clips[]`):** Max 100 clips. Positioned at global `at` seconds with source `start`/`end`, `duration`, `mode` (`cutaway` or `pip`), optional `pipRect` (`x,y,width,height,borderRadius`, right edge `<= 85%`), `jCutMs`/`lCutMs`, `mute`, `audioGain`.
- **Decoupled `caption_track`:** Up to 2000 speech phrases decoupled from visual layers (`theme`: `chest_whisper`, `one_loud_word`, `soft_glow`, `frosted_pill`, `two_tone_stack`; `y` in `56..70%`, `x` safe `< 85%`, `lineHeight: 1.42`, `isolation: true`, automatic `<bdi dir="ltr">` wrapping).
- **Independent visual `layers[]`:** Max 100 layers with GLOBAL `start`/`end` seconds. Types: legacy `text`, `image`, `icon` + 11 structured Sadeq Studio cards (`calloutFrame`, `hairlineFrame`, `deviceMockup`, `glassStat`, `rtlChecklist`, `lowerThird`, `stackTag`, `progressBar`, `depthTitle` with optional `headGap`/`headBox`, `glassArch`, `paperQuote`). Supports any locally discovered font (`list_fonts`), `fontWeight` (`100..900`), `stroke`, `shadow`, `glass`, `background`, `spring`, `directionalBlur`, `zPlane` (`foreground`|`behind_subject`|`background`), `isolation`, `locked`, `track` (`caption`|`title`|`card`|`depth`), `bankMotion`, and `sourceMacroId`.
- **Audio bus (`audio_tracks`) & `film_finish`:** Independent `voiceover`, ducked `music`, restrained timed `sfx` + optional `autoVelocitySfx` (`-24..-17 dBFS`, `±4%` pitch jitter), `targetLufs` (`-14.0`), plus post-composite `grainOpacity`, `halationOpacity`, `vignetteStrength`, `matchWhiteBalance`, `matchBlackFloor`, and optional `lutPath`.
- **Overlay images/icons:** Import local PNG/JPEG/WebP (≤ 8 MB) via `workflow.py import-image --project ID --file /abs/photo.png --kind image|icon`, refresh context, and reference `overlay_assets` IDs. No arbitrary JSX, SVG, remote URLs, or embedded base64 in plans.

## OpenTimelineIO (`.otio`) Handoff & Cutout

- **DaVinci Resolve handoff:** Call `export_otio` (or `python3 otio_export.py --project ID`) to write a validated `.otio` (`Timeline.1`) strictly inside `<SADEQ_DATA_DIR>/<project_id>/exports/` containing V1, V2, A1 (with J/L cuts), A2 (VO), A3 (music), A4 (SFX), and Stack Markers for captions/beats/layers. Source media stays read-only.
- **Behind-subject depth matte:** Use `generate_vision_matte` (`POST /api/vision-matte`) for Apple Silicon Apple Vision 1080p/4K alpha mattes cached under `.render-cache/vision-mattes/`. Legacy 720p selfie background blur/color remains available via `workflow.py cutout`.
- **Manual editor controls:** Every compiled Timeline v2 work remains 100% editable in the Studio UI (drag, trim, split `S`, multi-select, inline copy edit, `locked=true`, undo/redo `⌘Z`/`⌘⇧Z`, save `⌘S`, local preview thumbnails/waveforms).
