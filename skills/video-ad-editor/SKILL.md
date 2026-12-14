---
name: video-ad-editor
description: "Create a Sadeq Studio talking-head or product reel/ad from actual footage with coherent source speech, short Arabic overlays and its own editable timeline."
---

# Reels and ads

Read [the execution contract](../sadeq-studio/references/execution.md) first to resolve the existing runtime/project and preserve independent works. Read the relevant source context before proposing edits. Use `search_media` + `video-analysis` for relevant evidence and `speech-edit` for repeated takes. Read [arabic-product-video](../arabic-product-video/SKILL.md) for Arabic RTL copy/placement, [styles.md](../sadeq-studio/references/styles.md) for all 12 built-in + custom Style Packs, and [craft-playbook.md](../sadeq-studio/references/craft-playbook.md) for universal editing craft.

## Fast 2–3 turn talking-head / product reel flow

1. **Ground in real footage & brand memory:** Call `list_style_packs(project_id=...)` and `get_work_context(project_id=..., asset_ids=...)` (and `audit_transcript` if cached speech looks suspect). Start from the requested feeling and goal: choose a truthful relevant opening, visible evidence/development, and appropriate ending. Use the actual saved offer and brand palette from project memory; never invent urgency, testimonials, prices, or speech, and never leak another client's palette.
2. **Match Style Pack to the brief:**
   - Founder/talking-head hook with bold depth wall title → `studio-wall-depth`
   - Refined brand story / architecture / luxury editorial → `editorial-spotlight`
   - Ultra-clean 1px geometric hairline frames & quiet editorial essay → `hairline-editorial`
   - Mini-documentary / founder story with rack-focus & Smart Arabic Kashida `headGap` → `documentary-depth`
   - App demo / SaaS launch / UI walkthrough with 3D-tilted CSS `deviceMockup` & velocity SFX → `device-showcase`
   - Interview / expert commentary / educational Iraqi reel → `podcast-rhythm`
   - Service / clinic / SaaS / metric-led ad with frosted glass KPIs & checklists → `glass-clarity`
   - Dark luxury / hospitality / authority offer with behind-subject glass arch → `lounge-prestige`
   - Voiceover / product story / tactile paper-card essay → `tactile-story`
   - Architectural / property speed-ramp beat montage (`24fps` feel, `1.5–1.8 s` → `0.45 s` climax) → `realestate-speedramp`
   - Warm retreating-gimbal walk-and-talk with cream-gold behind-subject depth + Kashida `headGap` → `walktalk-gold-depth`
   - Multi-location luxury executive authority (`Kufam`/`Cairo`/`Gilda Display`, hairline frames & dark-glass comparisons) → `luxury-serif-authority`
   - Reference link or video match → run Fast Reference Link Gateway `analyze_reference_link` → inspect `hook_strip_path` & `contact_sheet_path` → `apply_reference_style` (or lightweight `extract_style_pack`) preserving project brand colors without copying reference speech/footage
3. **Compile & preflight:** Author a compact `sadeq.edit_spec.v1` with coherent complete spoken takes, optional `tighten_silences` (`180–240 ms` breath clamping, never 0 ms), natural J/L cuts (`audioLeadMs`/`audioLagMs`), `v2_clips` B-roll cutaways or PiP, grounded `caption_track` (`source: "aligned_transcript"`, chest safe zone `y = 56..70%`, "One Loud Word"), and paced `beats` respecting breathing valleys and card cooldowns. Validate with `validate_spec`, submit with `compile_edit_spec` (creating a named NEW work unless explicitly revising an open `work_id`), inspect the `<2 s` `render_preflight_sheet` PNG, and apply any surgical tweaks via `patch_beat`.
4. **Render, QA & Review handoff:** Continue with `export-video` (`export_work(renderer="hybrid", wait=True)` by default, or `remotion`/`hyperframes` if requested), verify via `qa_check_export`, and return the actual MP4 + BOTH exact `project+work` `editor_url` AND `review_url` (`/review/<pid>/<wid>`). When Sadeq leaves timestamped review notes, apply them via `get_review_notes` → `patch_beat` → `render_preflight_sheet` → `export_work` → `qa_check_export` → `resolve_review_notes`.

Keep original audio/colors truthful by default (only optical white-balance/black-floor graphic harmonization and subtle Style Pack film finish when fitting). Portrait (`9:16`) or landscape (`16:9`) framing preserves source aspect ratio; do not stretch faces or products and do not claim automatic active face-tracking reframing. Do not execute legacy external plugin script paths. External-editor requests route to [davinci-video](../davinci-video/SKILL.md) (`.otio` export) only when explicit.
