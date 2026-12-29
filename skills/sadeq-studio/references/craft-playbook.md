# Sadeq Studio Universal Editing Craft Playbook

Distilled, production-ready vertical video editing craft shipped directly with Sadeq Studio. Applies to luxury property showcases, walk-and-talk authority reels, product stories, and Arabic/English bilingual edits while preserving read-only source media, strict project-memory brand precedence, and honest native vs. `.otio` finishing boundaries.

---

## 1. The 3 High-Converting Luxury & Walk-and-Talk Archetypes

Pick the built-in Style Pack whose pacing, camera energy, and typography match the subject's real footage and audience goal. All three ship natively in `style_packs.py`, enforce `respect_brand_memory: true`, and resolve locally installed fonts via `typography.py`.

| Archetype (`style_pack` ID) | Core Feel & Use Case | Target ASL (Climax) | FPS & Shutter Feel | Loudness & Mix Bus | Signature Moves & Macros |
|---|---|---|---|---|---|
| **Sub-Style A — Speed-Ramp Tour** (`realestate-speedramp`) | High-energy architectural/product showcase opening with behind-subject depth hook and accelerating beat montage | `1.5–1.8s` (tightens to `0.45s` climax burst) | `24fps` cinema (`1/50s` shutter; shoot `60fps` B-roll for `50%` landings) | **`-14.0 LUFS`** (`-1.5 dBTP`); music `-14 dB` (duck `-16 dB`); SFX `-19 dBFS` (`whoosh_soft`, `thump_soft`, `riser_soft`) | `depth_hook_title`, stepped `speed: 2.5–3.0`, `whipLeft`, `camera_punch_in`, `glass_stat_card`, `lower_third` |
| **Sub-Style B1 — Walk-and-Talk Gold Depth** (`walktalk-gold-depth`) | Warm retreating-gimbal persuasion across `3–4` sunlit architectural spaces with frosted metric pills | `2.5–3.2s` (visual interrupt every `~3s`) | `30fps` or `60fps` smooth gimbal (`1/50s` avoids `50Hz` LED flicker) | **`-14.0` to `-16.0 LUFS`**; music `-16 dB` (duck `-17 dB`); SFX `-20 dBFS` (`whoosh_soft`, `pop_subtle`, `tick_muted`, `riser_soft`) | `depth_hook_title` (`#F5E6B8` default + `headGap` Kashida), `chest_whisper` (`y=63%`), `pip_mode`, `glass_stat_card`, `whipLeft` + `lightLeak` |
| **Sub-Style B2 — Luxury Serif Authority** (`luxury-serif-authority`) | Magazine-grade multi-location executive breakdown with calm high-contrast editorial typography | `2.8–3.5s` (clause-led multi-location rhythm) | `30fps` diffused shade or balanced daylight | **`-15.0` to `-16.0 LUFS`**; music `-16.5 dB` (duck `-17.5 dB`); SFX `-21 dBFS` (`whoosh_soft`, `tick_muted`, `riser_soft`) | `depth_hook_title` (`Kufam` + `Cairo` Light + `Gilda Display`), `hairline_frame`, dual dark-glass comparison cards, `rtl_checklist`, `rackFocus` |

### Quantitative 3-Act Tension Arcs

1. **Act 1 — Opening Hook (`0.0–4.5s`):**
   - Trigger the first visual beat inside `0.0–0.3s`: a behind-subject `depthTitle` in upper headroom or an undeniable visual proof shot (never *"Hello guys, welcome back..."*).
   - Fire the first kinetic interrupt, camera cut, or proof cutaway by `1.5–3.5s` (or `5.5s` max when building to an on-set clean-plate bass drop).
2. **Act 2 — Escalating Proof & Rhythm (`4.5s` → final `6s`):**
   - *Sub-Style A:* Alternate `2.5×–3.0×` muted speed-burst transit clips with `1.0×` hero detail reveals (`camera_punch_in` + `thump_soft`), drop one mid-reel `glass_stat_card` price/spec interrupt, then tighten cuts to `0.45–0.70s` for a `<= 12s` climax burst.
   - *Sub-Style B1 / B2:* Walk across `3–5` distinct physical spaces (`~7–11s` per act) so architecture refreshes visual interest naturally; pair each act with at most one proof macro (`glass_stat_card`, `pip_mode`, `hairline_frame`, or `rtl_checklist`) separated by clean breathing valleys.
3. **Act 3 — Calm Resolution & Conversion Outro (final `3–6s`):**
   - De-escalate kinetic rhythm with one warm `lightLeak` or `rackFocus` into a calm direct-to-camera CTA + `lower_third`, resolving onto a `1.8–3.0s` blurred-frame or monogram outro carried by an L-cut music tail.

### Native Automation vs. DaVinci `.otio` Handoff Boundary

| Capability | Execution Tier | Workflow Rule |
|---|---|---|
| Behind-subject cutouts, Smart Kashida `headGap`, frosted glass cards, 1px hairline frames, RTL checklists, `whipLeft`/`lightLeak`/`rackFocus`, Metal `CIAffineTransform` camera motion, J/L audio bridges, `-14 LUFS` mix | **100% Native** | Compile via `style_compiler.compile_edit_spec()` and render via `hybrid_renderer.py`. |
| Clean-plate subject vanish, identical-axis doorway/construction match-cuts | **On-Set Capture + Native Cut** | Capture locked empty clean plate (`>= 1s`) or matched camera axis on set; cut natively with `cut` + `thump_soft`. |
| Continuous optical-flow Bezier speed curves (`300–600%`), 3D planar camera tracking, 3D satellite maps | **External VFX / `.otio` Handoff** | Approximate speed bursts natively via stepped clip speeds (`1.0 → 2.5 → 3.0 → 1.0`), OR export `.otio` via `otio_export.py` for DaVinci Resolve finishing. |

---

## 2. The 70 / 20 / 10 Transition Budget

Luxury editing hides its seams instead of spamming plugin transitions. Allocate every edit point strictly within this budget:

| Share | Transition Class | Sadeq Studio Primitives | Exact Timing & Craft Guardrail |
|---|---|---|---|
| **70%** | Clean Beat & Clause Cuts | `cut` (beat-locked or axis match-cut) | `0ms` seam; cut `0–2 frames` ahead of musical transients or spoken clause breaks; alternate shot scales (`Wide → Detail → Medium`) or match horizon within `±3%`. |
| **20%** | Directional & Optical Motion | `whipLeft`, `whipRight`, `rackFocus`, `matte` | Whip blur strictly **`130–230ms` (`4–7 frames` at `30fps`)** matching real camera pan (prefer `whipLeft` in Arabic RTL flow; never `> 300ms`). `rackFocus` `260–350ms` (`0 → 22px → 0`). `matte` `200–380ms`. |
| **10%** | Warm Optical Accents | `lightLeak` (35mm film-burn / exposure bloom) | `180–360ms` (`6–11 frames`) warm amber screen-blend flash across major act pivots or pre-outro resolution. Cap strictly at **1–2 flashes per reel**. |

### Motion Physics & Restraint Rules
- **Mandatory Easy-In / Easy-Out Keyframes (Non-Negotiable):** Every element motion, text entrance/exit, camera move, and scene transition MUST follow clean After Effects Speed-Graph **Easy-In / Easy-Out** S-curves (`InOutQuart` `cubic-bezier(0.76, 0, 0.24, 1)`, `InOutQuint` `cubic-bezier(0.83, 0, 0.17, 1)`, or `InOutCubic` `cubic-bezier(0.65, 0, 0.35, 1)` — accelerating smoothly from `0` velocity, peaking mid-travel with velocity-proportional shutter blur, and decelerating smoothly back to `0`). Strictly **ban** linear keyframes, instant-velocity `ease-out`-only teleports (`1 - (1-t)^n` with zero ease-in), cheap rubbery `cos` bounces, and abrupt `if/else` scene cuts without overlapping outgoing ease-in → incoming ease-in/out choreography.
- **One Mechanism Per Cut:** Never stack whip blur + light leak + chromatic glitch + bass boom on a single cut. Pair **one** optical move with **one** calibrated SFX (`-24..-18 dBFS`).
- **Damped Physical Springs (`motion_math.py`):** When using springs, use true zero-initial-velocity closed-form springs (`s(0)=0, s'(0)=0`): `editorial_settle` (`<= 2%` overshoot, `260–320ms`, Sub-Style B2) or `snappy_card` (`3–5%` settle, `220–260ms`, Sub-Style B1 & frosted UI). Organize staggered follow-through keyframes cleanly; make exits `40–50%` faster than entrances.
- **Zero Amateur Traps:** Ban 3D cube spins, muddy `> 300ms` whip smears, unmotivated bounces, and stretching `24/30fps` footage below `50%` speed.

---

## 3. 3-Plane Z-Depth Compositing & Headroom Rule

Build unmistakable spatial depth across three clean Z-planes on a `1080×1920` (`9:16`) canvas:

| Z-Plane | Layer Role | Canvas Envelope | Technical & Visual Craft Spec |
|---|---|---|---|
| **Plane 1 — Background** | Base camera plate | `0–100%` | On bright outdoor skies, pull blue-sky luminance `-15%` to `-25%` so white (`#FFFFFF`) or champagne (`#F5E6B8`) depth text hits `>= 4.5:1` WCAG contrast cleanly. |
| **Plane 2 — Behind Subject** | `depthTitle`, `glassArch` | **Upper 35% Headroom** (`y = 14..36%`) | Frame presenter in lower `60–65%`. Let head/shoulders occlude `10–28%` of the display word — **never** bury `> 35%` of critical letterforms. |
| **Plane 3 — Foreground** | Subject matte + `caption_track` + proof cards | Captions **`y = 56..70%`**, **`x < 85%`** | Apple Vision matte (`vision_cutout.py`) with hair decontamination (`--decontaminate`), `1.5–3.0px` feather, `-0.5px` edge choke to kill bright-sky halos. |

### Smart Arabic Kashida `headGap` (`headGap: true` + `headBox`)
When a `behind_subject` Arabic title crosses behind the presenter's head, `vision_cutout` passes `headBox` coordinates into Chromium HarfBuzz baking before rasterization:
- **Multi-word headlines (`>= 2` words):** Inserts a balanced RTL `word_gap` around `headBox.cx` so words flank the head (`فيلا` [head] `القصر`).
- **Single-word headlines:** Inserts `2..8` Arabic Kashida glyphs (`U+0640`) strictly after a valid **dual-joining** letter (`ب ت ث ج ح خ س ش ص ض ط ظ ع غ ف ق ك ل م ن ه ي ئ پ چ گ ک ی ہ`) followed by a right-joining letter.
- **Strict Typographic Guards:** **NEVER** insert Kashida after non-left-joining letters (`ا أ إ آ ٱ د ذ ر ز ژ و ؤ ة ى ء`) and **NEVER** break `لا / لأ / لإ / لآ / لٱ` ligatures. If a single short word has no legal seam, pair it into two punchy words.

### Safe Zones, Overlay Ceiling & Face Avoidance
- **Whisper Chest Safe Zone:** Lock `caption_track` inside `y = 56..70%` (default `63%`), centered around `x = 46%` with `maxWidth <= 76%` (right edge `<= 84% < 85%`), clearing both the speaker's face (`cy ≈ 32%`) and vertical right-edge platform controls / bottom caption chrome (`y > 70%`).
- **Two-Plane Overlay Ceiling:** Show at most **2 active overlay layers** simultaneously (e.g., 1 behind-subject title OR 1 proof card + 1 quiet chest whisper); clear overlays during `< 1.2s` speed-ramp climaxes.
- **Face & Caption Clearance:** Keep foreground proof cards `>= 9.5%` vertically above chest captions and off the detected `face_box`.

---

## 4. Arabic & Iraqi RTL Anti-Defect Rules

Every Arabic or bilingual work MUST enforce these Chromium Blink + HarfBuzz + `timeline_v2` invariants:

1. **Whole-Word Motion Only (`whole_word_only: true`):** Arabic is a connected cursive script whose glyphs reshape by position (initial/medial/final/isolated). **Never** animate per-letter staggers, **never** apply positive `letter-spacing`, and **never** apply synthetic CSS `font-style: italic` to Arabic text. Create editorial contrast via **weight + family pairing** (`Kufam 800` vs `Cairo 300`, or `Alexandria 900` vs `400`).
2. **Composite & Optical Hygiene:** Render every Arabic overlay with `dir="rtl"`, `isolation: isolate`, optical Arabic scale **`1.10×`**, and **`line-height: 1.42`** so ascenders, diacritics, and stacked lines never clip or show alpha-overlap seams.
3. **Mandatory BiDi Isolation (`<bdi dir="ltr">`) + `tabular-nums`:** Mixing unisolated numbers, signs, currencies, or Latin units inside RTL copy flips visual order (turning `+79%؟` into broken `؟%79` or `2s` into `s2`). Wrap EVERY numeric/currency/unit/phone token in `<bdi dir="ltr">` (`timeline_v2.wrap_bidi_rtl`) and apply `font-variant-numeric: tabular-nums` on counters:

| Source String | Safe Isolated Output | Rule / Edge Case |
|---|---|---|
| `الدفعة الأولى 15% فقط` | `الدفعة الأولى <bdi dir="ltr">15%</bdi> فقط` | `%` stays locked to `15` inside the LTR island. |
| `الأسعار ارتفعت +79%؟` | `الأسعار ارتفعت <bdi dir="ltr">+79%</bdi>؟` | Prevents flipped `؟%79` punctuation inversion. |
| `أول 2s بدقة 4K` | `أول <bdi dir="ltr">2s</bdi> بدقة <bdi dir="ltr">4K</bdi>` | Digit+Latin unit suffixes never reverse to `s2`. |
| `المساحة 300م² صافي` | `المساحة <bdi dir="ltr">300</bdi>م² صافي` | Arabic unit `م²` naturally follows `300` in RTL. |
| `سعر المتر $980/m²` | `سعر المتر <bdi dir="ltr">$980/m²</bdi>` | **Superscript `²` rule:** write explicit `<bdi dir="ltr">$980/m²</bdi>` (idempotent) or `$980 للمتر` so `²` stays inside the LTR island. |

4. **Uniform Numeral Script:** Never mix Western (`0–9`) and Eastern (`٠–٩`) numerals on the same card. Use Western `0–9` for financial/commercial KPI reels and reserve Eastern `٠–٩` strictly for tactile heritage/editorial pieces.
5. **Syntactic Chunking & "One Loud Word":** Source captions strictly from `aligned_transcript` (zero fabricated words) in **2–4 word bursts** (`<= 28` chars in 9:16) with at most **1 emphasized word** per burst. Never strand prepositions/particles (`في`, `على`, `من`, `إلى`, `حتى`, `لا`, `ما`, `بس`, `اللي`, `مو`, `هاي`) at line ends and never detach `الـ` from its noun.
6. **RTL Spatial Card Mirroring & Natural Iraqi Copy:** Anchor card icons, avatars, and numbered checklist badges on the **right edge** (`rtl_checklist`, `lower_third`, `glass_stat_card`). For dual Z-plane comparisons, place the behind-shoulder label upper-right and the foreground contrast card mid-left. Preserve Iraqi orthography (`چ`, `گ`, `پ`, `ڤ`) verbatim and write crisp conversational Arabic instead of stiff translated templates; ban karaoke highlight boxes and emoji clutter.

### Verified Local Arabic + Latin Font Pairings (`typography.py`)
- **Speed-Ramp Architectural (`realestate-speedramp`):** `Noto Kufi Arabic` (`900`/`800`) + `Alexandria` (`400`) + `Montserrat`.
- **Warm Walk-and-Talk (`walktalk-gold-depth`):** `Alexandria` (`900`/`800`) + `Noto Sans Arabic` (`400`) + `Montserrat`.
- **Editorial Authority (`luxury-serif-authority`):** `Kufam` (`800`) + `Cairo` (`300` Light whisper; note `Cairo` lacks `800`, use `700`/`900`) + `Gilda Display`.

---

## 5. Anti-AI Realism Checklist

Verify every item below before approving or exporting a finished timeline:

- [ ] **Brand Precedence & Wardrobe/Room Palette Lock:** Project-memory brand colors ALWAYS override pack defaults (`respect_brand_memory: true`, zero cross-brand bleed). Only when a project has no saved brand palette, harmonize accent text to wardrobe or architectural stone (`#F5E6B8` cream-gold with beige/travertine, `#FFFFFF` over pulled-down daylight skies, `#141414` + `#D4B475` in dark stone/glass venues). Keep drywall/marble white balance within `±200K` across cuts; zero teal-and-orange LUTs or neon RGB text.
- [ ] **Matched Black Floor & Post-Composite Film Finish:** Bind graphic black floor (`p5`) and white point (`p95`) to real footage. Apply restrained post-composite 35mm film grain (`0.08–0.18`, lowest on architectural finishes so surfaces stay honest), soft highlight halation (`0.08–0.24`), and gentle vignette (`0.14–0.30`) across the final composite so graphics live inside the camera lens.
- [ ] **Natural Micro-Breaths (`180–240ms`):** Clamp dead-air silences (`> 550ms`) to **`180–240ms`** with `15ms` click-free crossfades — **never** chop speech to `0ms` robotic jump-cuts.
- [ ] **J/L Audio Bridges (`150–320ms`) & Broadcast Mix:** Lead voice `180–240ms` across visual room cuts (`audioLeadMs`) and trail ambience/music `150–320ms` (`audioLagMs`). Master to **`-14` to `-16 LUFS`** (`-1.0..-1.5 dBTP`), sidechain-duck music `-14` to `-17.5 dB` under voice, and hold SFX strictly between **`-24` and `-18 dBFS`** with `±4%` pitch jitter.
- [ ] **Anti-Fatigue Pacing & Breathing Valleys:** Maintain `2.5–3.5s` cooldowns between foreground cards, preserve `>= 2.0–3.0s` card-free breathing valleys every `12s`, and cap camera zoom punches at `<= 2` per `15s` (`<= 3` during short speed-ramp climaxes).
- [ ] **Motivated Visual Metaphors Only:** Every card, PiP cutaway, or camera push must answer a spoken noun, number, or musical beat (`±100ms` sync; max **1** active metaphor). Ban arbitrary looping zooms, unfeathered cutouts, and floating stock stickers.
- [ ] **Branded Blurred-Frame / Monogram Outro:** Never cut abruptly mid-syllable. Resolve cleanly via a warm `lightLeak` or `dissolve` onto a **`1.8–3.0s`** Gaussian-blurred final frame (`18–26px` blur, `-25%..-35%` luma) or clean monogram slate with one clear CTA and a gentle L-cut musical tail.

---

## 6. Broadcast Audio Bus & 12 Built-In Pack Selector

### Broadcast Audio Mix Bus Targets (`48kHz` Stereo)

| Mix Bus | Speed-Ramp Tour (`Sub-Style A`) | Walk-and-Talk & Authority (`Sub-Styles B1/B2`) | Processing & Guardrail |
|---|---|---|---|
| **Dialogue / VO** | `-14.0` to `-12.0 LUFS` (hook & CTA) | **`-16.0` to `-14.5 LUFS`** continuous | High-pass `80–95Hz`, gentle de-ess, `3:1` soft compression |
| **Music Bed** | `-15.5` to `-13.5 LUFS` (full B-roll swell) | **`-26.0` to `-22.0 LUFS`** under speech | Sidechain duck `-14` to `-17.5 dB` (`attack 30ms`, `release 280ms`) |
| **SFX Accents** | `-20.0` to `-18.0 dBFS` peaks | **`-24.0` to `-19.0 dBFS`** peaks | Band-limit harsh whooshes at `2.2–3.0kHz`, `±4%` pitch jitter |
| **Master Output** | **`-14.0 LUFS`**, `-1.5 dBTP` | **`-14.0` to `-16.0 LUFS`**, `-1.5 dBTP` | EBU R128 `loudnorm` (`LRA=11`); zero clipping above speech |

### All 12 Built-In Sadeq Studio Style Packs

| # | Built-In Pack ID | Arabic Name | Primary Creative Role | Default Transition & Finish |
|---|---|---|---|---|
| 1 | `studio-wall-depth` | عمق الجدار | Talking-head founder hooks with behind-subject geometric type | `rackFocus` · `natural` |
| 2 | `editorial-spotlight` | تغطية تحريرية | Brand stories & architecture promos with corner-tick frames | `lightLeak` · `warm_editorial` |
| 3 | `podcast-rhythm` | إيقاع البودكاست | Interview clips, stat hooks, RTL lower-thirds, J-cut bridges | `cut` + `220ms` J-cut · `podcast_amber` |
| 4 | `glass-clarity` | بطاقات زجاجية | Service/business explainers with frosted KPI counters & checklists | `whipRight` · `clean_commercial` |
| 5 | `lounge-prestige` | فخامة داكنة | High-ticket offers with behind-subject frosted glass arch | `dissolve` · `moody_lounge` |
| 6 | `tactile-story` | قصة ورقية | Voiceover stories & photo essays with tactile paper cards | `whipRight` · `tactile_warm` |
| 7 | `hairline-editorial` | خط شعرة تحريري | Minimalist 1px hairline essays with whisper chest captions | `dissolve` · `warm_editorial` |
| 8 | `documentary-depth` | وثائقي عميق | Mini-docs with Smart Kashida `headGap` & subtle handheld drift | `rackFocus` · `warm_editorial` |
| 9 | `device-showcase` | عرض تطبيقات | 3D-tilted phone/laptop UI demos with velocity-driven clicks | `whipRight` · `crisp_tech` |
| 10 | `realestate-speedramp` | تور عقاري سبيد-رامب | Sub-Style A: `24fps`-feel beat-synced property speed-ramp tours | `whipLeft` · `clean_commercial` |
| 11 | `walktalk-gold-depth` | مشي وحوار عمق ذهبي | Sub-Style B1: `2.5–3.2s` warm `#F5E6B8` walk-and-talk depth reels | `lightLeak` / `whipLeft` · `warm_editorial` |
| 12 | `luxury-serif-authority` | سلطة تحريرية فاخرة | Sub-Style B2: `2.8–3.5s` `Kufam`/`Cairo`/`Gilda` editorial advisory | `rackFocus` / `lightLeak` · `clean_commercial` |

> **Legacy Alias Compatibility:** References to `custom-realestate-speedramp`, `custom-walktalk-gold-depth`, and `custom-luxury-serif-authority` automatically resolve via `style_packs.get_style_pack()` / `has_style_pack()` to built-in packs #10–#12 whenever no custom override file exists in the local data directory.

### Pre-Flight Compilation & Manual-Edit Safety
- **Read-Only Media:** Never write temp caches, mattes, or exports beside original footage; persist strictly inside the configured local data directory.
- **Zero Fabricated Speech:** Keep `captions.source` locked to `"aligned_transcript"` backed by real word timestamps.
- **Editable Timelines:** Compile through `style_compiler.compile_edit_spec()` to produce an independent `sadeq.timeline.v2` work that preserves user `locked: true` layers and optimistic conflict tokens (`work_id`, `memory_revision`, `base_fingerprint`, `asset_fingerprints`), and use `patch_beat()` for surgical follow-up tweaks.

---

## 7. Text-Animation Variety & Anti-Repetition Subtle SFX Discipline (`studio-v4-editorial`)

Never repeat the same generic whoosh across every cut and never let SFX overpower spoken voice. Always match **text motion physics** 1:1 with its **organic Foley texture** from `studio-v4-editorial` (24 bespoke 48kHz/24-bit WAVs) + `wyzowl-sfx-kit` (320 CC0 WAVs) + `studio-v3` (18 keynote WAVs), and run `sound_design_engine.audit_sfx_mix_plan()` before rendering:

| Arabic Text Animation Archetype | Cursive-Safe Visual Behavior | ONLY Allowed Subtle SFX | Forbidden SFX | Under-Speech Level |
|---|---|---|---|---|
| **Typewriter (`typewriter`)** | Full HarfBuzz string revealed via stepped RTL clip mask + blinking editorial cursor `|` (zero broken ligatures!) | Round-robin `ed_typewriter_key_a/b/c` synced to ticks + optional `ed_typewriter_carriage_soft` | `whoosh`, `swish`, `impact`, `boom`, `riser` | **`-20` to `-17 dB`** |
| **Pen / Split Hairline (`pen_write` / `split_reveal`)** | Horizontal copper/olive hairline draws outward, revealing top & bottom copy cleanly | `ed_fountain_pen_stroke`, `ed_pencil_hairline_draw`, `wyzowl:writing-pen-write` | `whoosh`, `boom`, `impact`, `glitch` | **`-19` to `-16 dB`** |
| **Masked Baseline Rise (`mask_rise`)** | Whole Arabic lines glide smoothly upward from an invisible horizontal clip line | `ed_linen_paper_slide`, `ed_cloth_silk_air`, `wyzowl:foley-paper-slide` | `boom`, `hard_impact`, `keyboard` | **`-20` to `-16 dB`** |
| **RTL Word Cascade (`word_stagger`)** | Whole Arabic words enter sequentially right-to-left synced to spoken timestamps | `ed_ceramic_tick_soft`, `ed_wood_block_muted`, `ed_felt_piano_note_mid` | `whoosh`, `boom`, `hard_impact` | **`-21` to `-17 dB`** |
| **Optical Blur-to-Focus (`focus_expand`)** | Starts softly defocused (`blur(10px)`) and crystallizes into luminous focus | `ed_cello_bow_swell`, `ed_hall_air_breath_swell`, `ed_oud_harmonic_whisper` | `click`, `keyboard`, `typewriter` | **`-19` to `-15 dB`** |
| **Editorial Anchor (`editorial_anchor`)** | Decisive single word locks in with spring settle + hairline rule beneath | `ed_felt_mallet_thump`, `ed_vellum_card_settle`, `ed_camera_aperture_click` | `keyboard`, `whoosh` | **`-18` to `-15 dB`** |
| **Book / Quote Plate (`book_plate`)** | Editorial folio typography with framed margins & soft glow | `ed_book_page_turn_warm`, `ed_vellum_card_settle`, `wyzowl:props-page-turn` | `glitch`, `hard_whoosh` | **`-19` to `-16 dB`** |
| **Intimate Whisper Hold (`whisper_hold`)** | Pure slow breathing opacity with zero flashy movement | `ed_felt_piano_note_low`, `ed_hearth_embers_bed`, or **pure silence** | `whoosh`, `impact`, `click`, `keyboard` | **`-22` to `-18 dB`** |

### Mandatory Anti-Repetition & Restraint Rules
1. **Zero Back-to-Back Duplicates:** Never place the exact same non-typing SFX cue on two consecutive beats.
2. **Hard Reuse Cap:** Cap every non-typing SFX cue at `<= 2` uses per 35–60s video (`audit_sfx_mix_plan` enforces this automatically).
3. **Subtlety First:** Under interviews & voiceovers, SFX are felt subconsciously (`-22 dB` to `-14 dB` relative to full scale, always `>= 10 dB` underneath spoken dialogue). Reserve pure silence or one quiet felt-piano note for emotional climaxes.

---

## 8. After Effects Graph-Editor Keyframes, Complete Exit Choreography & 180° Shutter Motion Discipline (`ae_motion_kit.js` v2.2)

Never ship stiff/fake motion built from instant-start `1 - (1-t)^n` ramps, jittery cosine springs, abrupt `if (t < tEnd)` element disappearances, dead-still fade-outs, or simultaneous single-frame group deletions. Every animated object MUST obey these **8 Pro Motion Laws** via `ae_motion_kit.js` v2.2:

1. **Mandatory 3-Phase Complete Lifecycle (`Enter → Living Hold → Intentional Exit`):** Never draw any text, card, badge, 3D phone, lower-third, or graphic with a raw `if (t >= tIn && t < tOut)` cutoff. Drive every layer through `AEMotion.elementLifecycle(t, tIn, tOut, opts)` (or `phrasePresence` for kinetic Arabic captions) so every element enters from `v = 0`, breathes continuously while held (`frozen_frames == 0`), and executes an intentional physical exit (`~40%` faster than entrance).
2. **Asymmetric After Effects Speed-Graph Curves (`EASE`):**
   - **Entrance (Arrive & Settle):** `aeSnappy` `cubic-bezier(0.22, 0.0, 0.14, 1.0)` (`320–420ms` — `18%` Easy-In launch from `v = 0` → `86%` long magnetic Easy-Out settle to `v = 0`).
   - **On-Screen Move / Camera / Wipe (A → B):** `aeSilk` `cubic-bezier(0.76, 0.0, 0.24, 1.0)` or `aeHeroWhip` `cubic-bezier(0.85, 0.0, 0.15, 1.0)` (`360–440ms` — deep symmetrical S-curve, `v = 0` at both ends).
   - **Intentional Exit (Accelerate & Clear):** `aeWhipIn` `cubic-bezier(0.68, 0.0, 0.84, 0.0)` or `aeGentleExit` `cubic-bezier(0.52, 0.0, 0.84, 0.16)` (`180–260ms` — starts smoothly from `v = 0` and accelerates cleanly off-frame/into mask, NEVER decelerating to a dead stop on screen before vanishing!).
   - **Overshoot Budget:** `< 9%` of moves (`aeSubtlePop` `+5%` settle, max once per scene; `0%` on serious/spiritual/luxury edits).
3. **5 Authored Intentional Exit Modes (`elementLifecycle(..., { exitMode })`):**

| Exit Mode | Physics & Curve | Ideal Elements | Behavior |
|---|---|---|---|
| `'whip_off'` (default) | `aeWhipIn` (`180–240ms`) | Cards, callouts, badges, floating props | Smooth `v = 0` Easy-In launch accelerating along `(exitX, exitY)` + subtle `1.0 → 0.96` taper + motion softness + travel-locked alpha |
| `'mask_retract'` | `aeSilk` (`200–240ms`) | Lower-thirds, split-lines, editorial titles | Physically retracts behind clip baseline (`clipProgress: 1 → 0`) + `-16px` follow-through travel (zero ghost-fade in place) |
| `'recede_blur'` | `aeGentleExit` (`220–260ms`) | Background cards, focal swap layers, images | Recedes into Z-depth (`scale: 1.0 → 0.91`, `blurPx: 0 → 8.5px`, `-14px` drift) so foreground takes focus |
| `'contract_replace'` | `aeWhipIn` (`180–220ms`) | Swapping stat pills / modular containers | Container contracts (`scale: 1.0 → 0.92`, `clip: 1.0 → 0.08`) handing off space to replacement card |
| `'occlude_hold'` | Living drift (`occludeDur = 0.38s`) | Scene-end elements under full transitions | Stays alive & drifting (`alpha = 1`) until physically covered by overscanned `curtainWipeTransition` / incoming surface |

4. **Multi-Channel Motion (Never Opacity Alone):** Combine at least 2 channels on every entrance and exit (position/clip-mask + scale or optical focus blur `7–9px → 0`), using opacity strictly correlated to movement — never fading while stationary.
5. **Pre-Exit Anticipation (`anticipation: true`, `60–100ms`):** On hero cards and 3D hardware departures, add a subtle `75ms` reverse wind-up (`-16%` pull + `-1.8%` scale dip via `aeEasy`) right before accelerating out.
6. **Staggered Group Follow-Through (`AEMotion.staggerLifecycle`):** Stagger child entrances by `40–70ms` (`staggerIn: 0.055s`) AND cascade child exits by `35–60ms` (`staggerOut: 0.042s`, `'first_out'` or `'reverse'`) so multi-part cards/checklists never vanish on one frame.
7. **Overlapping Handoffs (`AEMotion.handoffOverlap`, `80–110ms`) & 1/3 Screen Restraint:** Overlap outgoing exits with incoming entrances by `80–110ms` (`0.09s` default); animate only **1 Hero** boldly per moment (`<= 1/3` of screen elements transitioning simultaneously); move multi-part UI inside one shared camera transform.
8. **180° Optical Shutter Motion Blur:** Render fast kinetic motion-graphics with adaptive temporal subframe accumulation across the 180° shutter window (`render_shutter_3d.mjs --shutter 180 --subframes 5 --transition-subframes 14` via `window.__isTransitionWindow(t)`) so peak-velocity moves carry natural optical blur while settled frames stay razor-sharp.

## 9. Real 3D Hardware, Environmental Mockups & Source-First Forensic Fidelity
Derived directly from Sadeq Ammar's production critiques:
1. **Watch the ACTUAL Source Video First:** Never rebuild a reference style from extracted hex codes or FPS JSON alone. Always run `analyze_reference_link(keep_video=True)`, watch the cached `source_ref.mp4` frames & audio, note every real-world shot transition (3D phone angles, polarity flashes, environmental billboard pullbacks, Instagram UI, 3D floating card universes), build original brand assets matching that craft level, and prove fidelity via `verify_reference_parity` (`>= 76%` overall, `|lag| <= 140 ms`, 3-row `REF | CLONE | DIFF` proof sheet).
2. **Real 3D PBR Devices Only (`studio_3d_kit.mjs`):** NEVER draw a flat 2D rounded rectangle with a stroke as a phone. Import `buildRealIPhone16Pro` and `makeCard3D` from `/studio/studio_3d_kit.mjs` (served automatically by `render_shutter_3d.mjs`) to render a genuine Brushed-Titanium iPhone 16 Pro with chamfered metallic rails, physical side buttons, antenna bands, `RoomEnvironment` softbox reflections, clearcoat glass sheen, dynamic 3D pop-off cards, and Retina `1024×2224` iOS screens (`drawIOSStatusBar`, `drawIOSNotifBanner`, `drawFlashlightGlyph`, `drawCameraGlyph`).
3. **Real Photography & Environmental Mockups:** Elevate commercial brand films with real editorial studio portraits, real architectural lightbox billboards (composited cleanly into measured frame bounds with backlit inner bevel + moving glass sheen), perspective-homography screen composites on real hands holding phones, and authentic dark/light mobile UI (real copy, zero skeleton placeholder bars).
4. **Zero Dead Frames (`export_qa: PASS, warnings: []`):** Always inspect a 16-shot preflight sheet (`render_shutter_3d.mjs --sheet-only`) BEFORE full render, keep gentle living camera/object drift right up to every cut boundary so `frozen_frames == 0`, and verify BT.709, `+faststart`, `-14 LUFS`, and `<= -1.0 dBTP`.

## 10. Sadeq's Permanent Taste & Feedback Memory Loop (`studio_taste_memory.py`)
- Sadeq's permanent rules, approved benchmarks, and rejected anti-patterns live in `<SADEQ_DATA_DIR>/studio-memory/sadeq_taste_memory.json` + `SADEQ_TASTE_RULES.md` (and are auto-injected in `list_style_packs` & `get_work_context` under `sadeq_taste_rules`, plus `GET /api/taste-memory` and `workflow.py taste-show`).
- **Continuous Learning Rule:** Whenever Sadeq gives new feedback (rejection, critique, preference, or approval of a gold benchmark), immediately log it permanently via:
  ```bash
  python3 workflow.py taste-add --kind rejected|approved|preference --category motion|3d_hardware|sfx|typography|source_fidelity|matting|textures|voice --quote "<Sadeq's exact quote>" --rule "<concrete enforceable rule>"
  ```
  and verify the updated rule is applied in the very next pass.

---

## 11. Pro Neural Matting, Tactile Colored Grounds, Studio Voice Purification & Zero-Ghost 40x Smoothness (`v0.26.0`)

Upgraded directly from Sadeq Ammar's production review to permanently eliminate cutout halos/chair leaks, flat sterile backgrounds, raw podcast mic mud, and transition ghost-stamping:

1. **4-Stage Neural Ensemble Live Video Cutouts (`pro_matting_engine.py` / `workflow.py cutout-pro`):**
   - **Never** rely on raw single-model alpha masks alone (`vision_cutout` without despill leaves white/dark edge halos and grabs armchairs touching elbows; blind stationary EMA smears moving hands).
   - Run **Pass A:** `RobustVideoMatting` (`rvm_mobilenetv3_fp32.torchscript` on MPS/CPU in `.venv-asr`) for true temporal neural alpha + clean foreground RGB `fgr`.
   - Run **Pass B:** `MediaPipe` 6-class semantic human parser (`selfie_multiclass_256x256.tflite`: hair/face/skin/clothes/accessories) to reject armchairs & furniture, `cv2.DISOpticalFlow` motion-compensated temporal stabilization (zero ghost trails), `cv2.ximgproc.guidedFilter` sub-pixel hair preservation, and Closed-Form RGB Foreground Despill (`F_hat = clip((C - (1-a)*B_hat)/max(a, 0.24))`).
   - **Mandatory Diagnostic Proof:** Always inspect the generated 3-background diagnostic sheet (**Midnight Black | Warm Parchment | Chroma Emerald**) before compositing onto final films.
2. **Tactile Textured Colored Grounds (`studio_textures.js`):**
   - **NEVER** render a speaker cutout or Arabic editorial beat on a flat `ctx.fillStyle = '#hex'; ctx.fillRect(...)`.
   - Always call `window.StudioTextures.drawTexturedGround(ctx, W, H, baseHex, t, opts)` (served automatically at `/studio/studio_textures.js`), layering pre-baked cotton-linen/lime-plaster relief, drifting diagonal studio window gobo light, editorial micro-grid, figure-ground backlight halo, and deterministic 35mm optical film grain.
3. **Broadcast Studio Voice Purification (`voice_purifier.py` / `workflow.py purify-voice`):**
   - Always purify raw podcast/YouTube/mic audio through the 6-stage chain before mixing: adaptive 2048-pt STFT Wiener denoiser (with `3×3` smoothing to prevent musical noise), `85Hz` linear HPF, `315Hz` dynamic de-boxiness EQ, Arabic broadcast condenser EQ (`+1.5 dB` `135Hz` warmth, `-1.6 dB` `2.95kHz` harshness dip, `+1.8 dB` `3.85kHz` presence, `+2.0 dB` `11.2kHz` silky air), `6.4kHz` Arabic de-esser, opto leveller, and two-pass `-16.0 LUFS` isolated vocal stem.
4. **40-Iteration Smoothness-Trained Zero-Ghost Motion (`motion_smoothness_trainer.py` + `ae_motion_kit.js` v2 + `render_shutter_3d.mjs`):**
   - Replace violent `0.18s` `1080px` 5-subframe whips (which leave `~48.8 px` gaps and stamp 5 ghost copies) with silky `0.42s` `aeSilk` `AEMotion.parallaxTransition(...)` depth handoffs + `window.__isTransitionWindow(t)` triggering **14x adaptive shutter subframes** (`<= 1.5 px` inter-subframe gap!).
   - Ban 1-frame boolean `if (t < X)` text and background swaps: use `AEMotion.phrasePresence(t, tIn, tOut)` (overlapping smooth exits 42% faster than entrances) and `AEMotion.colorCurtain(t, tSwitch, 0.38)` (silky textured background floods).
   - Keep Three.js 3D rigid bodies physically grounded (real floor contact & bounce, true corner-hinged column rotation — zero hovering or mid-air clipping).
5. **Clean Code-Only GitHub Sync (`sadeqman33/sadeq-studio`):**
   - After core engine upgrades + passing tests + hot-sync, push clean code-only updates to `origin main` while strictly excluding `.env`, models, footage, transcripts, project data, and renders.

---

## 12. Intelligent Music Selection, Vocal-Pocket Scoring & Zero-Bar/Zero-Ghost Transitions (`v0.27.0`)

Upgraded directly from Sadeq Ammar's music & visual critique to eliminate clashing background tracks, uncovered transition side bars, 50/50 ghost faces, and floating ungrounded 3D elements:

1. **Persona-Aware Multi-Candidate Music Auditioning (`music_intelligence.py` / `workflow.py music-select` & `music-audit`):**
   - **NEVER** blindly attach the first generated music prompt under spoken dialogue.
   - Classify the speaker/topic into the **10-Archetype Music Matrix** (`islamic_zuhd_scholar`, `psychology_wisdom_podcast`, `luxury_architectural_tour`, `tech_3d_product_keynote`, `investigative_political_doc`, etc.):
     - **Islamic Scholars / Spiritual Reflections (`islamic_zuhd_scholar`):** Strictly ban plucked oud/guitar solo riffs, beats, and drums; use warm reverberant vocal-air / deep bowed sub-cello & dark harmonic pad leaving `500–3200 Hz` open for voice.
     - **Wisdom / Psychology Podcasts (`psychology_wisdom_podcast`):** Strictly ban mechanical 16th-note high-register piano arpeggio loops and abrupt mid-sentence energy drops; use sparse dark low-register felt piano + warm solo cello swelling gently into the emotional realization.
   - Audition multiple candidates (including section-timed ElevenLabs `music_v1` `composition_plan` + `music_v2_5` instrumental prompts), score every candidate across 6 objective STFT + Earshot axes (`speech_pocket_safety`, `calm_texture_score`, `continuity_no_dropout_score`, `arc_climax_alignment_score`, `warmth_balance_score`, `earshot_realness_score`), listen directly to the winner, and mix with **Dynamic Vocal-Pocket Spectral Carving** (`-4.2..-4.6 dB @ 1.15–1.2 kHz` + smooth sidechain ducking).
2. **Overscanned Zero-Bar / Zero-Ghost Transitions (`ae_motion_kit.js` v2.1):**
   - **BANNED:** Shifting a `1.0x` canvas over bare background (creates ugly dark vertical side bars), 50/50 semi-transparent ghost overlays across speakers' faces, doubled persistent headers, and hard `ctx.arc` circular color discs peeking behind a speaker's head.
   - **MANDATORY:** Use `AEMotion.curtainWipeTransition` (100% edge-to-edge overscanned RTL architectural wipe with soft shadow/gold bevel) or `AEMotion.depthZoomTransition` (both layers `>= 1.00x` scale at all times), draw persistent brand marks/corner rules **ONCE on a persistent top HUD layer**, and use `AEMotion.softWashCurtain` (wide diagonal feathered sunlit wash) for intra-scene color shifts.
3. **Cohesive Grounded 3D & Motion-Safe Matting (`pro_matting_engine.py` v2.1):**
   - Never paste floating ungrounded 3D bars over a 2D photograph or float random 3D spheres next to a speaker's ear; keep 3D props in unified shadow-receiving stages with generous `>= 80px` horizontal margins.
   - Use split upper-head (`min`) vs lower-hand (`max`) portrait gating so fast moving hands are never bitten, plus outer-perimeter chromatic upholstery suppression to remove grey sofa/armchair triangles touching white sleeves, and dark-hair sheer fringe despill.

---

## 13. SOTA VFX Video Matting (`v0.28.0` — `SAM 2.1 Video` + `MatAnyone` + `ViTMatte` + Pyramid Color Unmix)

Permanently replaces legacy `RVM` and manual OpenCV color/luma clothing filters after Sadeq Ammar flagged chewed white sleeves, milky ghutra fog, and dark grey double-outlines on Warm Parchment:

1. **Strictly Banned Anti-Patterns:**
   - NEVER use legacy `RobustVideoMatting` (`RVM`) — its trimap-free alpha bleeds `10–15px` milky fog around white ghutras on white walls and softens hair wisps.
   - NEVER use manual OpenCV luma/chroma thresholds to erase armchairs/sofas — they mistake shaded garment folds for grey upholstery and chew jagged bites out of white sleeves.
   - NEVER inject lone single-part prompts onto unpropagated mid-clip frames before `SAM 2.1` video propagation (that poisons whole-person video memory).
2. **Mandatory 3-Stage VFX Pipeline (`pro_matting_engine.py` v3.0 / `workflow.py cutout-pro`):**
   - **Stage 1 (`SAM 2.1 Video` — `facebook/sam2.1-hiera-large`):** Generate geometric point prompts + bounding box from `Mask2Former` + `MediaPipe` strictly as a prompt oracle, run 5 rounds of Closed-Loop Frame-0 Self-Correction (auto-handling exposed dark hair vs. headwear/ghutra, locking face/beard/agal/drapes/collar/sleeves/hands while excluding sofas and wooden chair crests), propagate continuously across keyframes (`sam2_stride=3` = 20Hz), and warp across intermediate 60fps frames via `cv2.DISOpticalFlow`.
   - **Stage 2 (`MatAnyone` CVPR 2025 + `ViTMatte` Narrow Adaptive Trimap at Full 60fps):** Propagate `MatAnyone` (`PeiqingYang/MatAnyone`, `n_warmup=10`, `mask0 * 255.0`) across every 60fps frame, lock `definite_fg` (`erode 3px` clothing / `6px` hair) to `alpha = 1.0` and outside `possible_fg` (`dilate 2px` clothing / `13px` hair excluding furniture) to `alpha = 0.0`, refine the razor-narrow transition ribbon with `ViTMatte` (`hustvl/vitmatte-base-composition-1k`), and fuse with light motion-compensated `DISOpticalFlow` smoothing.
   - **Stage 3 (`Border-Only 6-Level Pyramid Foreground Color Propagation`):** Propagate nearest pure interior foreground RGB (`F_pure`) and exterior background RGB (`B_pure`) onto semi-transparent edge pixels ONLY (`0.004 < alpha < 0.992`), unmixing foreground color cleanly without touching interior pixels — eliminating BOTH dark double-outlines on Warm Parchment AND bright halos on Midnight Black.
3. **Mandatory Visual Verification:** Always inspect the 3-background diagnostic proof sheet (`Midnight Black | Warm Parchment | Chroma Emerald`) AND Before/After edge zooms (`render_ab_comparison_sheet`) at high resolution before compositing into final renders.

---

## 14. Raw-to-Sanctuary 9-Layer 60fps 3D Talking-Head Pipeline (`custom-royal-travertine-sanctuary`)

Reusable deterministic pipeline triggered whenever raw talking-head footage (single-take or multi-cut, standing or seated on an ordinary office chair, flat Log or phone camera) is styled with **«ملاذ الترافرتين والزجاج السائل»** (`custom-royal-travertine-sanctuary`):

1. **Cut Detection & Clean 60fps Shot Split:**
   - Extract `48kHz` mono WAV + word-level Arabic timestamps (`words.json`), trim any framing/split-screen border chrome, and split along real camera-cut boundaries (`shotA`, `shotB`, ...) at `60fps` so multi-cut reels never poison temporal video-matting memory.
2. **Per-Shot SOTA 60fps Matting & Subject Geometry Tracking:**
   - Run `pro_matting_engine.py` v3.0 (`SAM 2.1 Video` + `MatAnyone` + `ViTMatte` + 6-Level Pyramid Border-Only Color Propagation) independently on every shot so Frame-0 self-correction rejects raw office chairs/stools at `0.00%` leak.
   - Run a largest-component connected-components cleanup guard (`>= 15%` of main subject area) across all RGBA cutout PNGs to remove any isolated background islands without altering attached hair/garment edges.
   - Extract per-shot smoothed `subject_track.json` (`head_top_y`, `head_cx`, `shoulder_y`, `hip_y`, `hip_cx`, `foot_bottom_y`, `body_w`) so the virtual camera dynamically auto-centers `head_cx` inside the architectural arch across all frames and locks the Three.js PBR pedestal stool (`buildLuxuryPedestalStool3D` from `studio_3d_kit.mjs`) `1:1` to `hip_y + 4` on seated shots.
3. **Raw Log/Phone Contrast Recovery & Tactile Sanctuary Backdrop:**
   - Composite over the saved sunlit Champagne-Travertine Venetian arch plate (`<SADEQ_DATA_DIR>/style-packs/assets/royal-travertine-sanctuary/sanctuary_arch_plate.jpg` or bespoke niche variant) blended with `StudioTextures.drawTexturedGround` (zero flat RGB fills).
   - Crush raised flat/Log raw black-floors (`contrast(1.55..1.66) brightness(0.89..0.93) saturate(1.38..1.48)`) and add a tight `3.5px` warm brushed-gold rim wrap around the subject silhouette.
4. **9-Layer `AEMotion v2.2.0` + `studio_3d_kit.mjs` Choreography:**
   - **L1:** Textured Travertine & Smoked-Plum Sanctuary Arch (`StudioTextures`) -> **L2:** Behind-Head 24K Gold Display Arabic (`depth_behind_subject`) -> **L3:** Seated `buildLuxuryPedestalStool3D` -> **L4:** 60fps Live Talking Cutout -> **L5:** True optical backdrop-blurred Liquid-Glass cards (`drawLiquidGlassCard2D`, `blur(18px) saturate(135%)`) -> **L6:** Three.js PBR props (`buildPearlCamellia3D`, `buildGoldQuestionMark3D`, `buildFacetedDiamondStar3D`) & visual metaphors -> **L7:** `-90°` rotated whole-word cursive-intact vertical Arabic arches -> **L8:** Chest safe-zone Iraqi RTL kinetic typography (preserving `چ`/`گ` and `<bdi dir="ltr">`) -> **L9:** Persistent hairline HUD & 35mm optical grain.
   - Drive every layer with `ae_motion_kit.js` v2.2.0 (`elementLifecycle`, `staggerLifecycle`, `handoffOverlap`, and the 5 intentional exit modes — zero abrupt cutoffs).
5. **Broadcast Voice Purification & Vocal-Pocket Audio Master:**
   - Purify raw dialogue through `voice_purifier.py` (`-16.0 LUFS`), audition & score `luxury_architectural_tour` music via `music_intelligence.py` with `-3.8..-4.2 dB` vocal-pocket carving, layer `100%` unique organic Foley cues (`audit_sfx_mix_plan`), and verify Earshot `p_real >= 0.85` at **`-14.0 LUFS / <= -1.0 dBTP`**.
6. **2-Pass 16-Shot Preflight, `180°` `5x/14x` 60fps Shutter Render, `export_qa` & Studio Registration:**
   - Visually inspect 16-shot preflight PNG (`render_shutter_3d.mjs --sheet-only`), polish layout/grade, render `1080×1920 @ 60fps` (`--shutter 180 --subframes 5 --transition-subframes 14`), verify `export_qa.py` (`PASS`, `0` warnings/failures), and register editable clips/layers + master export on Sadeq Studio.

---

## 15. Single-Camera Editorial Bento, Graph-Grid & Head-Breakout PIP (`custom-editorial-bento-pip`)

Boredom-breaking single-camera educational & strategy editing system (`~2.3s` average visual posture change, `-14.0 LUFS` tight vocal presence `LRA ~1.6 LU`) powered by `editorial_bento_kit.js`, `studio_textures.js`, and `style_interview.py`:

1. **4-Question Quick Style Interview (`style_interview.py`):** Before editing a new brand/creator project, capture 4 structured inputs (`liked_references`, `hard_bans`, `brand_assets`, `framing_and_pacing`) and pin them into `STYLE.md` & `LEARNINGS.md` so edits extract rhythm & feel from references while strictly using the creator's own fonts, palette, music, and Foley.
2. **3 Alternating Camera Postures (Every `~2.0–2.6s`):**
   - **Posture A — Full Cutout Z-Depth:** Tactile surface (`Z=0`) -> shoulder card fan, `-18°` diagonal kinetic wallpaper, or extruded display type (`Z=1`) -> live talking cutout (`Z=2`) -> chest caption (`Z=3`).
   - **Posture B — Head-Breakout Bottom Rounded PIP (`drawBreakoutBottomPip`):** Rounded bottom frame (`y = 58..100%`, `rx = 34px`, soft shadow) clipping the torso inside while the speaker's head crown breaks `40–68px` cleanly above the top border, freeing the upper `58%` as a dedicated infographic stage.
   - **Posture C — Optical Rack-Focus Blur Bridge:** Brief `0.25s` `blur(24px)` over the real studio backdrop during Bento card arrivals.
3. **Tactile Dot-Grid & Graph-Paper Grounds (`studio_textures.js`):** Alternate warm room footage (`#B07E5D`) with `drawEditorialDotSurface` (`#46583F` Forest-Sage + `28px` micro-dot matrix) and `drawGraphPaperSurface` (`#F9F2CB` Butter-Cream + `36px / 144px` engineering graph grid). Strictly replace circular `ctx.arc` head-halo wipes with `AEMotion.curtainWipeTransition` or `softWashCurtain`.
4. **10 Reusable Bento & Editorial Macros (`editorial_bento_kit.js`):** `drawBreakoutBottomPip`, `drawShoulderCardFan`, `drawExtrudedEditorialWord` (whole-word 3D drop-extruded Arabic/Serif transitioning to a single calligraphic climax word in `Amiri` / `Aref Ruqaa`), `drawRadialTeamRing` (`16` nodes), `drawDiagonalKineticWallpaper` (`-18°`), `drawWatermarkStepFlipBadge`, `drawSimulatedChatCard` (clip-mask typing), `drawBentoBrandKit2x2` (`أب/Aa` | palette | waveform | `✓` list), `drawAvatarCursorChecklist` (gliding portrait-avatar pointer), and `drawThreeStageProcessEndCard` (`raw | graphics | finished`).

---

## 16. 0-Cut Infinite Spatial 3D Artboard & Whip-Camera Motion (`custom-infinite-spatial-3d-canvas`)

Single-camera `0-cut` spatial motion-graphics architecture (`1080×1920 @ 60fps`) powered by `/studio/infinite_spatial_kit.mjs`, `ae_motion_kit.js` v2.2, `studio_textures.js`, and `render_shutter_3d.mjs`:

1. **Pixel-Locked 2D ↔ Three.js 3D Camera Rig:** Compute `BASE_CAM_Z = computePixelLockedCameraZ(1920, 120, 36)` so 1 Three.js world unit equals exactly `120px` at `z = 0`, keeping 3D PBR meshes locked pixel-for-pixel to 2D connected Arabic typography across `12,000px+` spatial artboards.
2. **Whip-Camera Inertia & `14x` Shutter Windows:** Schedule stations via `buildSpatialCameraSchedule(stations, { whipDur: 0.38 })` using `aeHeroWhip` travel, `-5.5%` mid-whip optical zoom pullback, gentle continuous orbital drift (`frozen_frames == 0`), and `window.__isTransitionWindow = sched.isTransitionWindow` so `render_shutter_3d.mjs` engages `14x` optical shutter subframes cleanly during every whip.
3. **Reusable PBR Metaphor Suite (`infinite_spatial_kit.mjs`):** `buildFourWingPrismEmblem3D` (2D-to-3D morph), `buildLiquidChromeCursor3D` + `drawAEMarqueeSelection2D`, `buildChessKnightAndPawn3D`, `buildArabicQuestionMark3D` (right-opening `؟`), `buildGlowingSquircleIcon3D`, `buildLiquidChromeZero3D`, `buildBezierKeyframeDiamond3D`, `buildShutterHourglass3D`, and `drawOrbitalRadarBackdrop2D` — paired with purified Arabic VO, `tech_3d_product_keynote` score, and unique organic Foley (`-14.0 LUFS / <= -1.0 dBTP`).








