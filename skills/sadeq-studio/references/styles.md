# Sadeq style library, 9 Built-in + Custom Style Packs & Arabic RTL rules

Use precedence strictly: (1) current user direction, (2) exact project's pinned identity (`PROJECT.md`/`STYLE.md`) and approved references, (3) learned observations (`LEARNINGS.md`), (4) the chosen Sadeq Studio Style Pack defaults. A reference can guide aesthetics without proving factual offers. **Never mix palettes, voices, objectives, or offers across projects** (e.g., across different brands or product lines). When a project has no saved brand colors yet, Style Packs fall back to a neutral stone monochrome palette (`#F4F2ED` / `#D6D1C7`) so zero cross-brand bleed occurs.

## 9 Built-in Sadeq Studio Arabic + English Style Packs

Query `list_style_packs(project_id=...)` (`GET /api/style-packs?project=<pid>`) to inspect font resolution, project-bound colors, and any saved custom packs:

| Style Pack ID | Arabic Name | Vibe & Best For | Default Caption Theme | Signature Macros | Default Transition & Finish |
|---|---|---|---|---|---|
| `studio-wall-depth` | عمق الجدار | Bold geometric display masked behind the speaker + quiet chest captions + 3% handheld drift (`founder_intro`, `talking_head_hook`, `personal_brand`) | `one_loud_word` | `depth_hook_title`, `camera_punch_in`, `calloutFrame` | `rackFocus` · subtle grain `0.14`, halation `0.12` |
| `editorial-spotlight` | تغطية تحريرية | Refined hairline focus frames, light/heavy weight contrast, warm optical flashes (`brand_story`, `documentary_hook`, `architecture_promo`, `luxury_editorial`) | `chest_whisper` | `editorial_callout`, `depth_hook_title`, `paper_quote` | `lightLeak` · `warm_editorial`, grain `0.16`, halation `0.18` |
| `podcast-rhythm` | إيقاع البودكاست | Depth stat hooks, eye-line punch-in alternation, RTL lower-third credentials, J-cut bridges (`podcast_clip`, `interview_excerpt`, `educational_iraqi`) | `two_tone_stack` | `depth_hook_title`, `camera_punch_in`, `lower_third`, `paper_quote` | clean `cut` + `220 ms` J-cuts · `podcast_amber`, grain `0.12` |
| `glass-clarity` | بطاقات زجاجية | True frosted-glass KPI counters (`tabular-nums`), RTL checklists, stacking tags, PiP shifts (`service_ad`, `saas_explainer`, `clinic_business_ad`) | `frosted_pill` | `glass_stat_card`, `rtl_checklist`, `stack_tags`, `pip_mode` | `whipRight` + directional blur · `clean_commercial`, grain `0.10` |
| `lounge-prestige` | فخامة داكنة | Dark studio atmosphere, tall behind-subject translucent glass arch, high-contrast type (`luxury_offer`, `high_ticket_b2b`, `hospitality_perfume`) | `soft_glow` | `glass_arch`, `glass_stat_card`, `depth_hook_title` | `dissolve` · `moody_lounge`, grain `0.18`, halation `0.24` |
| `tactile-story` | قصة ورقية | Warm tactile paper cards with physical shadows, directional shutter blur, single-keyword focus (`voiceover_explainer`, `product_story`, `faceless_reel`) | `one_loud_word` | `paper_quote`, `editorial_callout`, `stack_tags`, `rtl_checklist` | `whipRight` (`paper_flick`) · `tactile_warm`, grain `0.20` |
| `hairline-editorial` | خط شعرة تحريري | Ultra-clean 1px geometric hairline frames with corner registration ticks, whisper chest captions, restrained settle timing (`editorial_essay`, `founder_thought_leadership`, `design_studio`, `minimal_brand_story`) | `chest_whisper` | `hairline_frame`, `editorial_callout`, `paper_quote`, `depth_hook_title` | `dissolve` · `warm_editorial`, grain `0.17`, halation `0.14` |
| `documentary-depth` | وثائقي عميق | Cinematic rack-focus depth pulls, Smart Arabic Kashida `headGap` (`head_gap_kashida: true`) behind-subject `depthTitle`, subtle 0.3% handheld drift, J/L audio bridges (`mini_documentary`, `founder_story`, `field_report`, `craft_profile`) | `one_loud_word` | `depth_hook_title`, `lower_third`, `paper_quote`, `camera_punch_in` | `rackFocus` + `240 ms` J-cut / `180 ms` L-cut · `warm_editorial`, grain `0.18` |
| `device-showcase` | عرض تطبيقات | Crisp 3D-tilted CSS phone/laptop `deviceMockup` cards, frosted `glassStat` counters, velocity-driven subtle UI SFX (`velocity_sfx: true`), adaptive dark/light backdrop (`app_demo`, `saas_launch`, `digital_product`, `ui_walkthrough`) | `frosted_pill` | `device_mockup`, `glass_stat_card`, `rtl_checklist`, `pip_mode` | `whipRight` + directional blur · `crisp_tech`, grain `0.08` |

## Custom Extracted Style Packs (`extract_style_pack`)

Create reusable custom Style Packs from any read-only local reference video, project asset (`project_id` + `asset_id`), or public unauthenticated http/https URL (gated/login/CAPTCHA URLs are refused; never bypasses auth or cookies):
- Call `extract_style_pack` (`POST /api/extract-style`). It runs FFmpeg `scdet` cut-cadence analysis, RGB24/Pillow color mood & contrast extraction (`p5`, `p95`, surface, vivid accent, color temperature), in-shot motion energy measurement, and renders a labeled PNG `contact_sheet_path` for agent visual inspection.
- Persists atomically under `<SADEQ_DATA_DIR>/style-packs/<pack_id>.json` (`origin: "extracted_reference"`, sanitized `custom-<slug>`, never overwriting built-in packs).
- Strictly enforces Sadeq Studio RTL craft, chest caption safe zone (`y = 56..70%`, `x < 85%`), anti-fatigue pacing guardrails, and `respect_brand_memory: true` by default so client brand colors always take precedence over reference colors.

## Mandatory Arabic RTL & anti-AI realism craft

1. **Whole-word motion only & Smart Arabic Kashida `headGap`:** Never split Arabic words into animated letters/characters. Cursive shaping and ligatures stay intact via Chromium Blink+HarfBuzz+ICU rendering. On behind-subject `depthTitle` (`head_gap: true` / `headGap: true`, default in `documentary-depth`), Apple Vision `detect_head_box` + `applyArabicHeadGap()` inserts typographically valid dual-joining Kashida (`U+0640`, strictly excluding non-joining letters `ا أ إ آ ٱ د ذ ر ز و ؤ ة ى ء`, `لا` ligatures, and diacritics) or balanced RTL word gaps around the speaker's head.
2. **Composite isolation:** Always render Arabic text/captions with `dir="rtl"`, `isolation: isolate`, optical Arabic scale `1.10×`, and `line-height: 1.42` so glyphs never clip or show alpha-overlap seams.
3. **BiDi isolation:** Wrap all Latin brand names, numbers, prices, units, and ratios in `<bdi dir="ltr">` (handled automatically by `timeline_v2.wrap_bidi_rtl`) and apply `tabular-nums` on animated counters.
4. **Chest safe zone & face avoidance:** Lock `caption_track` to `y = 56..70%` (default `63%`) and `x < 85%` (avoiding faces and right-edge Reels/TikTok controls). Use `get_work_context` safe-zone hints and always visually inspect the `<2 s` `render_preflight_sheet` PNG.
5. **"One Loud Word" & syntactic chunking:** 2–4 words per caption burst; never strand Arabic prepositions/particles (`في`, `على`, `من`, `إلى`, `حتى`, `لا`, `ما`, `هذا`, `اللي`, `بس`...) at the end of a phrase and never detach `الـ`. Emphasize at most one key word per burst.
6. **Optical realism & Disney motion craft (non-AI look):** Match graphic black floor (`p5`) and white point (`p95`) to real footage, use Disney timing curves (`enter`/`exit`/`move`/`settle`), anticipation, volume-preserving squash & stretch, follow-through, progressive 3-plane `rackFocus`, Vision matte border decontamination (`--decontaminate`), subtle post-composite 35mm film grain + warm halation + gentle vignette, clamp dead air to `180–240 ms` (never 0 ms robotic cuts), preserve breathing valleys (`>= 2.2–3.0 s` without foreground cards every `12–14 s`), enforce `2.5–3.5 s` card cooldowns, cap zoom punches at `<= 2` per `15 s`, and keep manual or velocity-driven (`autoVelocitySfx`) SFX restrained (`-24..-17 dBFS`, `±4%` pitch jitter).
7. **Commercial-safe alignment & transcript audit:** Speech alignment uses Apache-2.0 models (`jonatasgrosman/wav2vec2-large-xlsr-53-arabic`, `facebook/wav2vec2-base-960h` + BSD-2 `ctc-forced-aligner`); MMS / CC-BY-NC models are strictly blocked. Iraqi display orthography (`چ`, `گ`, `پ`, `ڤ`) is preserved verbatim. Run `audit_transcript` when cached Whisper speech shows boilerplate hallucinations, stuck repetition loops, or collapsed timestamps.

## Dynamic Local Typography

Query `list_fonts()` (`GET /api/fonts`) to use Sadeq's actual installed macOS/project fonts (`Alexandria`, `Noto Kufi Arabic`, `Noto Sans Arabic`, `Cairo`, `Almarai`, `Hacen Beirut`, `Kufam`, `Rakkas`, `29LT Bukra`, `DIN Next LT Arabic`, `Montserrat`, `Poppins`, `Gilda Display`, etc.) with automatic variable/static weight resolution. Fonts remain local licensed dependencies and are never shipped or committed.

## Legacy executable text motion presets

| Preset | Use when | Actual behavior/boundary |
|---|---|---|
| `plain` | Quiet, serious, information-led delivery | Static overlay during its visible interval |
| `kinetic` | Friendly explanation or energetic short line | Restrained phrase entrance/hold/exit |
| `paper` | Editorial card accent | Paper card treatment (use `paperQuote` in v2 for full tactile card) |
| `fade` | Warm, calm, trust or reflective feeling | Soft opacity entrance/exit |
| `pop` | Short emphasized hook or reveal | Phrase scale/opacity spring emphasis (distinct from `camera_punch_in`) |
| `blur` | Softer reveal | Text blur/opacity animation |
| `inherit` | Keep a work's saved motion style | Reads that work's mode |

When the user approves a lasting style, record the exact project, what was approved, its reference/version, and the reason in that project's `STYLE.md` or `LEARNINGS.md` with existing marker structure. A one-off copy/timing tweak stays in the work. Store private notes locally, never in distributable packages.
