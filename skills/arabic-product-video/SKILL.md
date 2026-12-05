---
name: arabic-product-video
description: "Write and place readable Arabic product-video text using saved brand style, actual source speech, supported fonts and timed motion presets."
---

# Arabic text & RTL typography craft

Read [the execution contract](../sadeq-studio/references/execution.md) first to resolve the existing runtime/project and preserve independent works. Read the relevant source context before proposing edits. Read [styles.md](../sadeq-studio/references/styles.md) and [timeline-plan.md](../sadeq-studio/references/timeline-plan.md). For Iraqi-market product ads use natural wording from the current brand and audience. Separate verbatim speech captions (`caption_track`) from promotional/editorial overlays (`layers` / beat macros). Verify names, prices, units, and specifications; a reference asset or icon never proves commercial claims.

## Mandatory Arabic RTL & kinetic caption rules

1. **Whole-word motion only (never per-character):** Never animate Arabic text letter-by-letter or split cursive ligatures. All kinetic word highlights, pops, and reveals operate strictly on whole Arabic words.
2. **Composite seam isolation (`isolation: isolate`):** Every Arabic caption phrase and text/card layer renders with `dir="rtl"`, `isolation: isolate`, and `line-height: 1.42` via Blink+HarfBuzz+ICU Chromium sprite baking so cursive glyphs never show alpha overlap seams and diacritics/descenders never clip.
3. **BiDi isolation for numbers & Latin (`<bdi dir="ltr">`):** Wrap mixed Latin brand names, prices, ratios, units, and percentages (`Meta Ads`, `$120`, `9/10`, `80%`, `13% → 0%`) in `<bdi dir="ltr">` (applied automatically by `timeline_v2.wrap_bidi_rtl`) and use `font-variant-numeric: tabular-nums` on KPI counters (`glassStat`).
4. **Chest safe zone & face clearance:** Lock speech captions to the chest safe zone `y = 56..70%` (default `63%`) and `x < 85%` so captions never cover the speaker's face or collide with right-side Instagram/TikTok/Reels action icons. Place cards in face-clear zones via `get_work_context` safe-zone data and verify visually with `render_preflight_sheet` (`<2 s` PNG).
5. **"One Loud Word" hierarchy & syntactic chunking:** Group spoken Arabic captions into 2–4 word bursts without stranding bound prepositions/particles (`في`, `على`, `من`, `إلى`, `عن`, `مع`, `حتى`, `لا`, `ما`, `هذا`, `اللي`, `بس`, etc.) at the end of a chunk and without splitting `الـ` from its noun. Emphasize at most **one loud word** per chunk using weight/font contrast (`caption_weight` 300–500 vs `emphasis_weight` 700–900) and the project's brand accent color.
6. **Commercial-safe alignment & Iraqi orthography:** Ground spoken `caption_track` timing strictly in local cached transcripts aligned with commercial-safe Apache-2.0 models (`jonatasgrosman/wav2vec2-large-xlsr-53-arabic`, `facebook/wav2vec2-base-960h` + BSD-2 `ctc-forced-aligner`; MMS / CC-BY-NC models are strictly blocked). Always preserve original Iraqi/Arabic display orthography (`چ`, `گ`, `پ`, `ڤ`, natural dialect wording) and never invent speech.

## Fonts, surfaces, and assets

- Query `list_fonts(arabic_only=True)` (or `GET /api/fonts`) to inspect Sadeq's actual locally installed Arabic & Latin fonts (such as `Alexandria`, `Noto Kufi Arabic`, `Noto Sans Arabic`, `Cairo`, `Almarai`, `Hacen Beirut`, `Kufam`, `Rakkas`, `29LT Bukra`, `DIN Next LT Arabic`, `Montserrat`, `Poppins`, `Gilda Display`) with full variable/static weight support. Respect project-pinned brand fonts and never redistribute private font files.
- Prefer the 9 built-in Style Packs (`studio-wall-depth`, `editorial-spotlight`, `podcast-rhythm`, `glass-clarity`, `lounge-prestige`, `tactile-story`, `hairline-editorial`, `documentary-depth`, `device-showcase`) or custom extracted packs (`extract_style_pack`) and structured card macros (`depth_hook_title` with optional Smart Arabic Kashida `head_gap`, `glass_stat_card`, `editorial_callout`, `hairline_frame`, `device_mockup`, `rtl_checklist`, `lower_third`, `stack_tags`, `paper_quote`, `glass_arch`) over heavy generic text bars. Keep brand colors strictly scoped to the active project's memory (neutral fallback when unconfigured; zero cross-brand palette bleed).
- Keep one clear message per visible phrase and short copy readable at phone scale. Do not force a CTA onto an informational/emotional video.
- For requested static feature icons/photos, use legitimate supplied assets, import locally via `workflow.py import-image` (PNG/JPEG/WebP ≤ 8 MB), refresh context, and reference `overlay_assets` IDs as editable `image`/`icon` layers. Every text/card/photo/icon stays an independent editable timeline object, never burned into source footage.
- Inspect the `<2 s` `render_preflight_sheet` PNG before export, and verify entrance/hold/exit, Arabic shaping, and audio sync in the rendered MP4. For distinct Meta ad angles read `meta-ads-diversity`; for Iraqi audience review read `iraqi-video-review` when useful/requested.
